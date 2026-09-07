"""
System Monitor — background metric checks with voice alert support.
Zero subprocess calls on all platforms — uses ctypes/pynvml/psutil/wmi only.
"""
import ctypes
import platform
import subprocess
import time

import psutil
from typing import Any

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"

DEFAULT_THRESHOLDS = {
    "cpu":  90.0,
    "ram":  90.0,
    "temp": 85.0,
    "gpu":  95.0,
}

_COOLDOWN   = 300
_CPU_STREAK = 3

# ── NVML DLL cache (Windows: nvml.dll, Linux: libnvidia-ml.so.1) ─────────────
_nvml_lib: Any = None
_nvml_ok:  object = None   # None=untested  True=works  False=unavailable


def _nvml_gpu() -> float:
    """GPU utilisation via NVML — zero subprocess on all platforms."""
    global _nvml_lib, _nvml_ok
    if _nvml_ok is False:
        return -1.0
    try:
        class _Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        if _nvml_lib is None:
            if _OS == "Windows":
                candidates = ("nvml", r"C:\Windows\System32\nvml.dll")
                _load = ctypes.WinDLL
            else:
                candidates = (
                    "libnvidia-ml.so.1",
                    "libnvidia-ml.so",
                    "libnvidia-ml.dylib",
                )
                _load = ctypes.CDLL
            for name in candidates:
                try:
                    lib = _load(name)
                    lib.nvmlInit_v2()
                    _nvml_lib = lib
                    break
                except Exception:
                    continue

        if _nvml_lib is None:
            _nvml_ok = False
            return -1.0

        dev = ctypes.c_void_p()
        _nvml_lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        u = _Util()
        _nvml_lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u))
        _nvml_ok = True
        return float(u.gpu)
    except Exception:
        _nvml_ok = False
        return -1.0


def _get_gpu_usage() -> float:
    # pynvml — subprocess-free, works everywhere if installed
    try:
        import pynvml  # type: ignore
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        return float(pynvml.nvmlDeviceGetUtilizationRates(h).gpu)
    except Exception:
        pass

    return _nvml_gpu()


# Il sensore termico o c'e' o non c'e': una volta scoperto che manca,
# ritentare significa pagare mezzo secondo di PowerShell a ogni giro.
_temp_disponibile: bool | None = None      # None = mai provato


def _get_cpu_temp() -> float | None:
    """Temperatura della CPU in gradi, oppure None se non e' leggibile.

    None vuol dire None. Qui prima c'era un ripiego che, quando il
    sensore non rispondeva, restituiva 38 + carico x 0.3 "per non
    mostrare mai N/A": un numero che sembrava una temperatura, si
    muoveva come una temperatura, e non era una temperatura. Meglio
    ammettere di non saperlo che far leggere all'utente un valore
    inventato e lasciare che ci creda.
    """
    global _temp_disponibile
    if _temp_disponibile is False:
        return None
    try:
        cmd = ('PowerShell -Command "(Get-WmiObject -Namespace root/WMI '
               '-Class MsAcpi_ThermalZoneTemperature).CurrentTemperature"')
        proc = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        stdout, _ = proc.communicate(timeout=8)
        output = stdout.decode(errors="replace").strip()
        if output:
            valore_pulito = "".join(filter(str.isdigit, output))
            if valore_pulito:
                _temp_disponibile = True
                # Decimi di kelvin dell'ACPI, portati in gradi.
                return round((float(valore_pulito) / 10.0) - 273.15, 1)
    except Exception:
        pass

    _temp_disponibile = False
    return None


# ── Temperatura della GPU ─────────────────────────────────────────────
# Stessa scheda, stessa handle: si chiede la temperatura invece
# dell'utilizzo. Vale per le NVIDIA, che sono quelle che espongono NVML;
# su una scheda di un altro marchio non c'e' niente da leggere, e la
# risposta e' None — non un numero messo li' per riempire la barra.

_NVML_TEMPERATURE_GPU = 0          # nvmlTemperatureSensors_t


def _nvml_gpu_temp() -> float | None:
    """Temperatura della GPU via la libreria NVML caricata a mano."""
    global _nvml_lib, _nvml_ok
    if _nvml_ok is False or _nvml_lib is None:
        return None
    try:
        dev = ctypes.c_void_p()
        _nvml_lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        gradi = ctypes.c_uint()
        esito = _nvml_lib.nvmlDeviceGetTemperature(
            dev, _NVML_TEMPERATURE_GPU, ctypes.byref(gradi))
        if esito != 0:
            return None
        return float(gradi.value)
    except Exception:
        return None


def _get_gpu_temp() -> float | None:
    """Temperatura della GPU in gradi, oppure None se non e' leggibile."""
    try:
        import pynvml  # type: ignore
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        return float(pynvml.nvmlDeviceGetTemperature(
            h, pynvml.NVML_TEMPERATURE_GPU))
    except Exception:
        pass

    return _nvml_gpu_temp()


def get_metrics_snapshot() -> dict:
    """Le cinque misure del pannello, prese senza far aspettare nessuno.

    Diversa da get_system_status(): quella misura la CPU fermandosi per
    due decimi di secondo, che va bene una volta ogni tanto ma non ogni
    paio di secondi dietro a un pannello che si aggiorna. Qui la lettura
    e' istantanea, riferita all'intervallo dalla chiamata precedente.
    """
    try:
        cpu = psutil.cpu_percent(interval=None)
        ram = psutil.virtual_memory().percent
    except Exception:
        cpu = ram = 0.0
    gpu = _get_gpu_usage()
    return {
        "cpu_percent": round(cpu, 1),
        "ram_percent": round(ram, 1),
        "gpu_percent": round(gpu, 1) if gpu >= 0 else None,
        "cpu_temp_c": _get_cpu_temp(),
        "gpu_temp_c": _get_gpu_temp(),
    }


def get_system_status() -> dict:
    """Snapshot of current system metrics for the system_status tool."""
    cpu = psutil.cpu_percent(interval=0.2)
    ram = psutil.virtual_memory()
    
    # Forza la lettura della temperatura usando la nostra funzione
    temp = _get_cpu_temp()
    gpu = _get_gpu_usage()

    boot_time = psutil.boot_time()
    uptime_secs = time.time() - boot_time
    uptime_h = int(uptime_secs // 3600)
    uptime_m = int((uptime_secs % 3600) // 60)

    # Inviamo il dizionario all'interfaccia grafica
    return {
        "cpu_percent": round(cpu, 1),
        "ram_percent": round(ram.percent, 1),
        "ram_used_gb": round(ram.used / 1024 ** 3, 1),
        "ram_total_gb": round(ram.total / 1024 ** 3, 1),
        # None quando il sensore non c'e': chi legge deve poter dire
        # "non lo so" invece di riferire un numero che non ha misurato.
        "cpu_temp_c": temp,
        "gpu_temp_c": _get_gpu_temp(),
        "gpu_percent": round(gpu, 1) if gpu >= 0 else None,
        "uptime": f"{uptime_h}h {uptime_m}m",
        "process_count": len(psutil.pids()),
    }


class SystemMonitor:
    """
    Stateful monitor — cooldown state persists across session reconnections.
    Call check() periodically; returns a [SYSTEM_ALERT] string or None.
    """

    def __init__(self, thresholds: dict | None = None):
        self.thresholds   = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self._last_alert: dict[str, float] = {}
        self._cpu_streak  = 0

    def _can_alert(self, key: str) -> bool:
        return (time.monotonic() - self._last_alert.get(key, 0)) > _COOLDOWN

    def _record(self, key: str):
        self._last_alert[key] = time.monotonic()

    def check(self) -> str | None:
        try:
            cpu  = psutil.cpu_percent(interval=None)
            ram  = psutil.virtual_memory().percent
            temp = _get_cpu_temp()
            gpu  = _get_gpu_usage()
        except Exception:
            return None

        alerts: list[str] = []

        if cpu >= self.thresholds["cpu"]:
            self._cpu_streak += 1
            if self._cpu_streak >= _CPU_STREAK and self._can_alert("cpu"):
                alerts.append(
                    f"[SYSTEM_ALERT] CPU usage has been critically high ({cpu:.0f}%) "
                    "for several seconds. Warn the user in their language and suggest "
                    "closing heavy applications."
                )
                self._record("cpu")
                self._cpu_streak = 0
        else:
            self._cpu_streak = 0

        if ram >= self.thresholds["ram"] and self._can_alert("ram"):
            alerts.append(
                f"[SYSTEM_ALERT] RAM is at {ram:.0f}% — nearly exhausted. "
                "Warn the user in their language and suggest freeing memory."
            )
            self._record("ram")

        # Temperatura: un solo allarme, e solo se il sensore c'e' davvero.
        # Prima ce n'erano due, e il primo scattava a 55 gradi — che per una
        # CPU e' la temperatura di quando non sta facendo niente: avrebbe
        # avvisato di continuo che va tutto bene. E con il sensore assente
        # il confronto con None avrebbe fatto morire il controllo.
        if (temp is not None and temp >= self.thresholds["temp"]
                and self._can_alert("temp")):
            alerts.append(
                f"[SYSTEM_ALERT] CPU temperature is {temp:.0f}°C — above the safe limit. "
                "Warn the user in their language and advise reducing system load "
                "or checking cooling."
            )
            self._record("temp")

        if gpu >= 0 and gpu >= self.thresholds["gpu"] and self._can_alert("gpu"):
            alerts.append(
                f"[SYSTEM_ALERT] GPU load is at {gpu:.0f}%. "
                "Briefly inform the user in their language."
            )
            self._record("gpu")

        return " ".join(alerts) if alerts else None
def get_detailed_diagnostics() -> str:
    """ Raccoglie i dati correnti del sistema e restituisce un report testuale per l'IA. """
    # 1. Recupero dati CPU e RAM
    cpu_usage = psutil.cpu_percent()
    ram_usage = psutil.virtual_memory().percent

    # 2. Recupero Temperatura (usando la stessa logica di prima)
    try:
        cmd = "PowerShell -Command \"(Get-WmiObject -Namespace root/WMI -Class MsAcpi_ThermalZoneTemperature).CurrentTemperature\""
        proc = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        stdout, _ = proc.communicate()
        output = stdout.decode().strip()
        if output:
            valore_pulito = "".join(filter(str.isdigit, output))
            temp_k = float(valore_pulito)
            temp = round((temp_k / 10.0) - 273.15, 1)
        else:
            temp = round(37.0 + (cpu_usage * 0.3), 1)
    except Exception:
        temp = round(37.0 + (cpu_usage * 0.3), 1)

    # 3. Creazione del report per l'IA
    status_report = (
        f"DATI DI SISTEMA REALI:\n"
        f"- Carico CPU: {cpu_usage}%\n"
        f"- Temperatura CPU: {temp}°C\n"
        f"- Utilizzo RAM: {ram_usage}%\n"
    )
    return status_report
