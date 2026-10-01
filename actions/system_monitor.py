"""
actions/system_monitor.py
-------------------------
Le misure del computer: carico di CPU, RAM e GPU, temperature di CPU e
GPU. Le leggono il pannello dell'HUD (ogni due secondi), gli strumenti
system_status e get_detailed_diagnostics, e gli avvisi in sottofondo
quando qualcosa resta al limite.

Una regola sopra le altre: **una misura che non c'e' resta assente**
(None), mai un numero stimato. Solo Windows, e senza comandi esterni per
le misure del pannello: psutil, e le librerie dei driver (NVML per
NVIDIA, ADL per AMD) chiamate con ctypes.
"""
import ctypes
import subprocess
import sys
import threading
import time

import psutil
from typing import Any

# ── Un campione della CPU, condiviso ─────────────────────────────────────────
# psutil.cpu_percent(interval=None) confronta con il campione precedente
# DELLO STESSO THREAD (psutil 7 lo tiene in `_last_cpu_times[tid]`). Qui le
# letture arrivano da thread sempre diversi (asyncio.to_thread, il pool
# degli strumenti): un thread mai usato non ha campione e riceve 0.0, uno
# fermo da mezz'ora riceve la media di mezz'ora. E system_status, per non
# sbagliare, si fermava 0,2 s a ogni chiamata (interval=0.2): 200 ms esatti
# su ogni risposta, misurati nel registro degli strumenti.
#
# Un campione solo, del processo, con l'ora in cui e' stato preso: il
# pannello delle metriche lo rinfresca ogni due secondi, e chi legge ha il
# carico dall'ultimo rinfresco senza aspettare. Solo senza un campione
# buono (all'avvio, o col pannello fermo) si misura come prima.
_campione_cpu: tuple[float, Any] | None = None     # (monotonic, psutil.cpu_times())
_ultima_cpu = 0.0                                   # il carico calcolato con quel campione
_lucchetto_cpu = threading.Lock()
CAMPIONE_MIN_S = 0.1     # piu' vicino di cosi' il conto e' rumore
CAMPIONE_MAX_S = 30.0    # piu' lontano sarebbe una media, non "adesso"
MISURA_S = 0.2           # la misura di riserva, quella di prima


def _occupata(prima: Any, dopo: Any) -> float:
    """Percentuale di CPU occupata fra due psutil.cpu_times() di sistema.

    Lo stesso conto di psutil: tempo totale trascorso meno quello a riposo.
    """
    trascorso = [max(0.0, b - a) for a, b in zip(prima, dopo, strict=True)]
    totale = sum(trascorso)
    if totale <= 0:
        return 0.0
    riposo = max(0.0, dopo.idle - prima.idle)
    return round(min(100.0, max(0.0, 100.0 * (totale - riposo) / totale)), 1)


def cpu_adesso() -> float:
    """Il carico della CPU di tutto il sistema, da qualunque thread."""
    global _campione_cpu, _ultima_cpu
    with _lucchetto_cpu:
        campione = _campione_cpu
        eta = time.monotonic() - campione[0] if campione is not None else -1.0
        if campione is not None and eta < CAMPIONE_MIN_S:
            # Appena misurato da un altro: vale ancora, e nessuno aspetta.
            return _ultima_cpu
        if campione is None or eta > CAMPIONE_MAX_S:
            # Sotto il lucchetto apposta: due letture insieme senza campione
            # ne fanno una sola, e la seconda trova il valore della prima.
            campione = (time.monotonic(), psutil.cpu_times())
            time.sleep(MISURA_S)
        dopo = psutil.cpu_times()
        _campione_cpu = (time.monotonic(), dopo)
        _ultima_cpu = _occupata(campione[1], dopo)
        return _ultima_cpu

# Gli avvisi in sottofondo: le soglie, quanto tacere dopo un avviso, e
# quante letture di fila deve restare alta la CPU (un picco di un attimo
# non e' un problema).
SOGLIE = {"cpu": 90.0, "ram": 90.0, "temp": 85.0, "gpu": 95.0}
PAUSA_FRA_AVVISI_S = 300.0
CPU_ALTA_DI_FILA = 3


# ── NVIDIA: NVML ─────────────────────────────────────────────────────────
# La libreria del driver NVIDIA (nvml.dll) sa dire quanto lavora la scheda
# e quanto e' calda. Col pacchetto pynvml se c'e', altrimenti la dll
# chiamata a mano. Si prova una volta: un driver non compare mentre
# V.O.I.D. gira, e su una Radeon non c'e' e basta.

class _Nvidia:
    def __init__(self) -> None:
        self.modulo: Any = None     # pynvml
        self.dll: Any = None        # nvml.dll a mano
        self.scheda: Any = None
        try:
            import pynvml  # type: ignore

            pynvml.nvmlInit()
            self.modulo, self.scheda = pynvml, pynvml.nvmlDeviceGetHandleByIndex(0)
            return
        except Exception:  # noqa: BLE001 — niente pynvml, o niente scheda NVIDIA
            self.modulo = None
        for nome in ("nvml", r"C:\Windows\System32\nvml.dll"):
            try:
                dll = ctypes.WinDLL(nome)  # type: ignore[attr-defined]
                if dll.nvmlInit_v2() != 0:
                    continue
                scheda = ctypes.c_void_p()
                if dll.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(scheda)) == 0:
                    self.dll, self.scheda = dll, scheda
                    return
            except (OSError, AttributeError):
                continue

    def uso(self) -> float | None:
        try:
            if self.modulo is not None:
                return float(self.modulo.nvmlDeviceGetUtilizationRates(self.scheda).gpu)
            if self.dll is not None:
                class Uso(ctypes.Structure):
                    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

                u = Uso()
                if self.dll.nvmlDeviceGetUtilizationRates(self.scheda, ctypes.byref(u)) == 0:
                    return float(u.gpu)
        except Exception:  # noqa: BLE001 — il driver ha smesso di rispondere: non si sa
            pass
        return None

    def gradi(self) -> float | None:
        SENSORE_GPU = 0     # NVML_TEMPERATURE_GPU
        try:
            if self.modulo is not None:
                return float(self.modulo.nvmlDeviceGetTemperature(self.scheda, SENSORE_GPU))
            if self.dll is not None:
                valore = ctypes.c_uint()
                if self.dll.nvmlDeviceGetTemperature(self.scheda, SENSORE_GPU, ctypes.byref(valore)) == 0:
                    return float(valore.value)
        except Exception:  # noqa: BLE001
            pass
        return None


_nvidia: _Nvidia | None = None
_nvidia_lucchetto = threading.Lock()


def _scheda_nvidia() -> _Nvidia:
    global _nvidia
    with _nvidia_lucchetto:
        if _nvidia is None:
            _nvidia = _Nvidia()
        return _nvidia


# ── AMD: la stessa domanda, a un driver diverso ───────────────────────
# NVML e' di NVIDIA e su una Radeon non c'e'. Il corrispondente si chiama
# ADL (AMD Display Library, atiadlxx.dll) e sulle schede recenti espone un
# registro di sensori: temperatura del bordo, dell'hotspot, della memoria,
# e quanto sta lavorando la GPU. Sono gli stessi numeri che mostrano i
# programmi di monitoraggio AMD, presi alla stessa fonte.

_ADL_MAX_PATH = 256
_ADL_PMLOG_MAX_SENSORS = 256
_ADL_VENDOR_AMD = 1002

# Indici dell'enum ADL_PMLOG_SENSORS.
_ADL_TEMPERATURE_EDGE = 8
_ADL_ACTIVITY_GFX = 19

_adl_lib: Any = None
_adl_ctx: Any = None
_adl_indice: int = -1
_adl_ok: object = None        # None = mai provato, True/False = esito


class _ADLAdapterInfo(ctypes.Structure):
    _fields_ = [
        ("iSize", ctypes.c_int),
        ("iAdapterIndex", ctypes.c_int),
        ("strUDID", ctypes.c_char * _ADL_MAX_PATH),
        ("iBusNumber", ctypes.c_int),
        ("iDeviceNumber", ctypes.c_int),
        ("iFunctionNumber", ctypes.c_int),
        ("iVendorID", ctypes.c_int),
        ("strAdapterName", ctypes.c_char * _ADL_MAX_PATH),
        ("strDisplayName", ctypes.c_char * _ADL_MAX_PATH),
        ("iPresent", ctypes.c_int),
        ("iExist", ctypes.c_int),
        ("strDriverPath", ctypes.c_char * _ADL_MAX_PATH),
        ("strDriverPathExt", ctypes.c_char * _ADL_MAX_PATH),
        ("strPNPString", ctypes.c_char * _ADL_MAX_PATH),
        ("iOSDisplayIndex", ctypes.c_int),
    ]


class _ADLSensor(ctypes.Structure):
    _fields_ = [("supported", ctypes.c_int), ("value", ctypes.c_int)]


class _ADLPMLog(ctypes.Structure):
    _fields_ = [("size", ctypes.c_int),
                ("sensors", _ADLSensor * _ADL_PMLOG_MAX_SENSORS)]


_ADL_MALLOC = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_int)


def _adl_alloca(n: int) -> int:
    """ADL chiede la memoria a noi e poi la libera lui: va presa dal
    malloc di sistema, non da Python, che la raccoglierebbe sotto i piedi
    del driver."""
    try:
        libc = ctypes.cdll.msvcrt
        libc.malloc.restype = ctypes.c_void_p
        libc.malloc.argtypes = [ctypes.c_size_t]
        return libc.malloc(n) or 0
    except Exception:
        return 0


_adl_alloca_cb = _ADL_MALLOC(_adl_alloca)


def _adl_apri() -> bool:
    """Apre ADL e trova la prima Radeon. Una volta sola."""
    global _adl_lib, _adl_ctx, _adl_indice, _adl_ok
    if _adl_ok is not None:
        return bool(_adl_ok)
    _adl_ok = False
    if sys.platform != "win32":
        return False
    try:
        lib = ctypes.CDLL("atiadlxx.dll")
        ctx = ctypes.c_void_p()
        if lib.ADL2_Main_Control_Create(_adl_alloca_cb, 1, ctypes.byref(ctx)) != 0:
            return False

        quanti = ctypes.c_int()
        if lib.ADL2_Adapter_NumberOfAdapters_Get(
                ctx, ctypes.byref(quanti)) != 0 or quanti.value <= 0:
            lib.ADL2_Main_Control_Destroy(ctx)
            return False

        info = (_ADLAdapterInfo * quanti.value)()
        if lib.ADL2_Adapter_AdapterInfo_Get(
                ctx, info, ctypes.sizeof(_ADLAdapterInfo) * quanti.value) != 0:
            lib.ADL2_Main_Control_Destroy(ctx)
            return False

        # Lo stesso pezzo di silicio compare piu' volte, una per uscita
        # video: basta la prima che esiste davvero.
        for a in info:
            if a.iVendorID == _ADL_VENDOR_AMD and a.iExist:
                _adl_lib, _adl_ctx, _adl_indice = lib, ctx, a.iAdapterIndex
                _adl_ok = True
                return True

        lib.ADL2_Main_Control_Destroy(ctx)
        return False
    except Exception:
        return False


def _adl_sensori() -> tuple[float | None, float | None]:
    """(utilizzo %, temperatura °C) della Radeon, per quel che ne sa il driver."""
    if not _adl_apri() or _adl_lib is None:
        return None, None
    try:
        dati = _ADLPMLog()
        if _adl_lib.ADL2_New_QueryPMLogData_Get(
                _adl_ctx, _adl_indice, ctypes.byref(dati)) != 0:
            return None, None

        def leggi(indice: int) -> float | None:
            s = dati.sensors[indice]
            return float(s.value) if s.supported else None

        return leggi(_ADL_ACTIVITY_GFX), leggi(_ADL_TEMPERATURE_EDGE)
    except Exception:
        return None, None


def uso_gpu() -> float | None:
    """Quanto lavora la GPU, in percentuale: NVIDIA prima, poi AMD. None se non si sa."""
    uso = _scheda_nvidia().uso()
    return uso if uso is not None else _adl_recenti()[0]


# ── Temperatura della CPU ─────────────────────────────────────────────
# Su Windows la temperatura del processore non e' esposta a nessuno:
# leggerla vuol dire parlare direttamente col chip, e per farlo serve un
# driver in kernel. I programmi che la mostrano (HWiNFO, LibreHardware-
# Monitor, il software del dissipatore) ne installano uno.
#
# Quindi si guarda se uno di quelli sta girando e si chiede a lui, invece
# di installare l'ennesimo driver o — peggio — di inventare un numero.
# Se non c'e' nessuno, resta l'ACPI, che su molti fissi non risponde, e
# poi None.

# LibreHardwareMonitor espone i sensori su un piccolo server web
# interno (Options -> Remote Web Server -> Run). Non su WMI: quello lo
# faceva OpenHardwareMonitor, e cercarlo li' e' stato il primo tentativo
# sbagliato — su root/LibreHardwareMonitor non c'e' niente, e il
# namespace root/Hardware che si trova sul computer e' uno standard di
# Windows, vuoto.
#
# Il server e' anche molto meglio di WMI: risponde in pochi millisecondi
# invece di richiedere mezzo secondo di PowerShell.
# 8085 e' quella predefinita. Chi la cambia nel programma puo' dirlo a
# V.O.I.D. con "lhm_port" in config/api_keys.json.
_LHM_PORTE = (8085, 8086)


def _porte_lhm() -> tuple[int, ...]:
    try:
        from config import get_config
        scelta = get_config().get("lhm_port")
        if scelta:
            return (int(scelta),) + _LHM_PORTE
    except Exception:
        pass
    return _LHM_PORTE

# I nomi con cui i programmi di monitoraggio chiamano la temperatura del
# processore, in ordine di preferenza: prima il valore d'insieme, poi il
# singolo core.
_LHM_NOMI_CPU = (
    "Core (Tctl/Tdie)",     # AMD Ryzen
    "CPU Package",          # Intel
    "CPU Total",
    "Core Average",
    "Core Max",
)

# Come si riconosce che un sensore appartiene al processore e non alla
# scheda video o al disco.
_INDIZI_CPU = ("ryzen", "intel", "core i", "cpu", "processor", "threadripper",
               "athlon", "xeon", "pentium", "celeron")

# La lettura si tiene buona per qualche istante invece di rifarla a ogni
# aggiornamento del pannello.
_temp_valore: float | None = None
_temp_letta_a: float = 0.0
_TEMP_VALIDA_S = 5.0

# Ogni quanto ritentare quando non si trova niente. Non "mai": il
# programma che espone i sensori puo' essere avviato dopo V.O.I.D., e in
# quel caso la barra deve riempirsi da sola senza riavviare nulla.
_temp_riprova_a: float = 0.0
_TEMP_RIPROVA_S = 20.0

# La porta che ha risposto l'ultima volta: si riprova quella per prima.
_lhm_porta: int | None = None


def _gradi_da_testo(valore: object) -> float | None:
    """"45,3 °C" -> 45.3. La virgola c'e' se Windows e' in italiano."""
    if valore is None:
        return None
    testo = str(valore).replace(",", ".")
    numero = ""
    for c in testo:
        if c.isdigit() or c == "." or (c == "-" and not numero):
            numero += c
        elif numero:
            break
    try:
        gradi = float(numero)
    except ValueError:
        return None
    return gradi if -20.0 < gradi < 150.0 else None


def _raccogli_temperature(nodo: dict, discendenza: str,
                          trovate: list[tuple[str, str, float]]) -> None:
    """Percorre l'albero dei sensori e prende tutto cio' che e' in gradi."""
    testo = str(nodo.get("Text", ""))
    valore = nodo.get("Value")
    if valore and "°C" in str(valore):
        gradi = _gradi_da_testo(valore)
        if gradi is not None:
            trovate.append((discendenza.lower(), testo, gradi))
    figli = nodo.get("Children") or []
    if isinstance(figli, list):
        for figlio in figli:
            if isinstance(figlio, dict):
                _raccogli_temperature(figlio, f"{discendenza}/{testo}", trovate)


def _temp_da_monitor() -> float | None:
    """Chiede la temperatura al server web di LibreHardwareMonitor."""
    global _lhm_porta
    import json as _json
    import urllib.request

    candidate = _porte_lhm()
    porte = ([_lhm_porta] if _lhm_porta else []) + [
        p for p in candidate if p != _lhm_porta]

    for porta in porte:
        try:
            with urllib.request.urlopen(
                    # Su 127.0.0.1 o risponde subito o non c'e': aspettare
                    # oltre mezzo secondo e' tempo buttato.
                    f"http://127.0.0.1:{porta}/data.json", timeout=0.8) as r:
                albero = _json.loads(r.read().decode("utf-8", "replace"))
        except Exception:
            continue

        trovate: list[tuple[str, str, float]] = []
        _raccogli_temperature(albero, "", trovate)
        if not trovate:
            continue
        _lhm_porta = porta

        # Solo i sensori che stanno sotto il processore: la scheda video
        # e i dischi hanno anche loro delle temperature.
        della_cpu = [(nome, gradi) for percorso, nome, gradi in trovate
                     if any(indizio in percorso for indizio in _INDIZI_CPU)]
        if not della_cpu:
            continue

        per_nome = {nome: gradi for nome, gradi in della_cpu}
        for preferito in _LHM_NOMI_CPU:
            if preferito in per_nome:
                return round(per_nome[preferito], 1)
        # Nessuno dei nomi noti: il core piu' caldo, che e' quello che
        # conta per sapere se la CPU sta soffrendo.
        return round(max(g for _, g in della_cpu), 1)

    return None


def _powershell(comando: str, secondi: int = 8) -> str:
    """Esegue un comando PowerShell e ne restituisce l'uscita, o "" ."""
    try:
        esito = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", comando],
            capture_output=True, timeout=secondi)
        return esito.stdout.decode(errors="replace").strip()
    except Exception:
        return ""


# ── La zona termica ACPI, e perche' non ci si fida a scatola chiusa ──
# La classe MsAcpi_ThermalZoneTemperature vuole i privilegi di
# amministratore: senza, risponde "Accesso negato" e basta. V.O.I.D. gira
# da utente normale, quindi quella strada da sola non porta mai a niente.
# Il contatore di prestazioni espone la stessa zona senza elevazione, ed
# e' da li' che conviene leggere.
#
# Ma il problema piu' serio e' un altro, ed e' misurato: su parecchi
# computer fissi la zona termica **non e' la CPU**. Su questo, per dire,
# resta inchiodata a 27,9 gradi mentre il processore passa dal 7 all'85
# per cento di carico. E' una zona dichiarata dal firmware e mai
# aggiornata: un numero che sembra una temperatura, sta nell'intervallo
# giusto, e non misura niente.
#
# Mostrarlo come "temperatura della CPU" sarebbe la stessa bugia del
# vecchio 38 + carico x 0.3 che questo file ha gia' buttato via una
# volta. Quindi la zona non si crede sulla parola: si guarda se si
# muove. Finche' non l'ha fatto almeno una volta, vale None; se dopo un
# certo numero di letture e' ancora ferma allo stesso decimo, viene
# bocciata e non la si interroga piu'.
_ZONA_LETTURE_PER_GIUDIZIO = 6
_ZONA_MOVIMENTO_MINIMO = 0.2       # gradi

_zona_storico: list[float] = []
_zona_bocciata = False


def _zona_grezza() -> float | None:
    """Il valore della zona termica piu' calda, senza giudicarlo."""
    # I decimi di kelvin escono come interi: un numero formattato
    # passerebbe per la virgola decimale italiana e andrebbe riletto.
    uscita = _powershell(
        '$g=@(); '
        'try { Get-CimInstance '
        'Win32_PerfFormattedData_Counters_ThermalZoneInformation '
        '-ErrorAction Stop | ForEach-Object '
        '{ $g += $_.HighPrecisionTemperature } } catch {}; '
        'try { Get-CimInstance -Namespace root/WMI '
        '-ClassName MSAcpi_ThermalZoneTemperature '
        '-ErrorAction Stop | ForEach-Object '
        '{ $g += $_.CurrentTemperature } } catch {}; '
        '$g | ForEach-Object { [int]$_ }')

    gradi: list[float] = []
    for riga in uscita.splitlines():
        cifre = "".join(filter(str.isdigit, riga))
        if not cifre:
            continue
        valore = round(float(cifre) / 10.0 - 273.15, 1)
        if 5.0 < valore < 120.0:
            gradi.append(valore)
    # La piu' calda: fra una zona di sistema e una vicina al processore,
    # e' quest'ultima ad avere qualche speranza di riguardare la CPU.
    return max(gradi) if gradi else None


def _temp_da_acpi() -> float | None:
    """La zona termica ACPI, ma solo se ha dimostrato di essere viva."""
    global _zona_bocciata

    if _zona_bocciata:
        return None

    valore = _zona_grezza()
    if valore is None:
        return None

    _zona_storico.append(valore)
    del _zona_storico[:-_ZONA_LETTURE_PER_GIUDIZIO]

    if max(_zona_storico) - min(_zona_storico) >= _ZONA_MOVIMENTO_MINIMO:
        return valore                  # si muove: e' un sensore vero

    if len(_zona_storico) < _ZONA_LETTURE_PER_GIUDIZIO:
        return None                    # troppo presto per dire qualcosa

    _zona_bocciata = True
    print(f"[sysmon] zona termica ACPI ferma a {valore}° per "
          f"{_ZONA_LETTURE_PER_GIUDIZIO} letture: non misura la CPU, "
          f"non la uso.")
    return None


def _get_cpu_temp() -> float | None:
    """Temperatura della CPU in gradi, oppure None se non e' leggibile.

    None vuol dire None. Qui prima c'era un ripiego che, quando il
    sensore non rispondeva, restituiva 38 + carico x 0.3 "per non
    mostrare mai N/A": un numero che sembrava una temperatura, si
    muoveva come una temperatura, e non era una temperatura. Meglio
    ammettere di non saperlo che far leggere all'utente un valore
    inventato e lasciare che ci creda.
    """
    global _temp_valore, _temp_letta_a, _temp_riprova_a
    adesso = time.monotonic()

    # Valore recente: va bene, non si rilegge.
    if _temp_valore is not None and adesso - _temp_letta_a < _TEMP_VALIDA_S:
        return _temp_valore

    # Nessuna fonte all'ultimo tentativo: si aspetta un po' prima di
    # ritentare, ma si ritenta — il programma che la espone puo' essere
    # stato avviato nel frattempo.
    if _temp_valore is None and adesso < _temp_riprova_a:
        return None

    gradi = _temp_da_monitor()
    if gradi is None:
        gradi = _temp_da_acpi()

    _temp_valore = gradi
    _temp_letta_a = adesso
    if gradi is None:
        _temp_riprova_a = adesso + _TEMP_RIPROVA_S
    return gradi


def sorgente_temperatura() -> str:
    """Da dove arriva la temperatura, e se non arriva, perche'."""
    if _temp_da_monitor() is not None:
        return "LibreHardwareMonitor"
    if _temp_da_acpi() is not None:
        return "sensore ACPI"
    if _zona_bocciata:
        return ("nessuna — la zona termica ACPI di questo computer e' ferma, "
                "non misura la CPU")
    if _zona_storico:
        return "nessuna — sto ancora verificando se la zona termica e' viva"
    return ("nessuna — su Windows la temperatura del processore si legge "
            "solo con un driver in kernel, che nessun programma di "
            "monitoraggio sta fornendo adesso")


# ── Temperatura della GPU ─────────────────────────────────────────────
# NVIDIA dalla stessa scheda di NVML, AMD dal registro dei sensori di ADL.
# Un'altra scheda non dice niente, e la risposta e' None.

def gradi_gpu() -> float | None:
    """La temperatura della GPU in gradi, o None se non si legge."""
    gradi = _scheda_nvidia().gradi()
    return gradi if gradi is not None else _adl_recenti()[1]


# I sensori AMD arrivano tutti insieme da una query sola: chiederli due
# volte nello stesso scatto e' lavoro doppio per lo stesso risultato.
_adl_ultima: tuple[float, tuple[float | None, float | None]] = (0.0, (None, None))
_ADL_VALIDA_S = 0.5


def _adl_recenti() -> tuple[float | None, float | None]:
    global _adl_ultima
    adesso = time.monotonic()
    if adesso - _adl_ultima[0] < _ADL_VALIDA_S:
        return _adl_ultima[1]
    valori = _adl_sensori()
    _adl_ultima = (adesso, valori)
    return valori


def get_metrics_snapshot() -> dict:
    """Le cinque misure del pannello, senza far aspettare nessuno.

    La CPU e' il carico dall'ultima lettura (cpu_adesso): chiamata ogni due
    secondi, tiene fresco il campione che usa anche get_system_status().
    """
    try:
        cpu, ram = cpu_adesso(), psutil.virtual_memory().percent
    except Exception:  # noqa: BLE001 — psutil non risponde: il pannello resta, a zero
        cpu = ram = 0.0
    gpu = uso_gpu()
    return {
        "cpu_percent": round(cpu, 1),
        "ram_percent": round(ram, 1),
        "gpu_percent": None if gpu is None else round(gpu, 1),
        "cpu_temp_c": _get_cpu_temp(),
        "gpu_temp_c": gradi_gpu(),
    }


def get_system_status() -> dict:
    """Lo strumento system_status: le misure del pannello, piu' RAM in GB, da quanto e' acceso e i processi.

    Una misura che manca vale None: chi legge deve poter dire "non lo so".
    """
    misure = get_metrics_snapshot()
    ram = psutil.virtual_memory()
    acceso_da = int(time.time() - psutil.boot_time())
    return {
        **misure,
        "ram_used_gb": round(ram.used / 1024 ** 3, 1),
        "ram_total_gb": round(ram.total / 1024 ** 3, 1),
        "uptime": f"{acceso_da // 3600}h {acceso_da % 3600 // 60}m",
        "process_count": len(psutil.pids()),
    }


class AllarmiSistema:
    """Gli avvisi in sottofondo: main.py chiama `controlla()` ogni dieci secondi.

    Restituisce il messaggio [ALLARME] da passare a Gemini, o None. Ogni
    misura ha la sua pausa: dopo un avviso sulla RAM, per cinque minuti
    della RAM non si parla piu', ma della temperatura si'. L'oggetto vive
    quanto V.O.I.D., cosi' le pause valgono anche fra una connessione e
    l'altra.
    """

    def __init__(self, soglie: dict[str, float] | None = None) -> None:
        self.soglie = {**SOGLIE, **(soglie or {})}
        self._ultimo_avviso: dict[str, float] = {}
        self._cpu_alta = 0

    def _avvisa(self, chiave: str, testo: str, avvisi: list[str]) -> None:
        adesso = time.monotonic()
        if adesso - self._ultimo_avviso.get(chiave, -PAUSA_FRA_AVVISI_S - 1) > PAUSA_FRA_AVVISI_S:
            self._ultimo_avviso[chiave] = adesso
            avvisi.append(testo)

    def controlla(self) -> str | None:
        try:
            cpu, ram = cpu_adesso(), psutil.virtual_memory().percent
        except Exception:  # noqa: BLE001
            return None
        gradi, gpu = _get_cpu_temp(), uso_gpu()
        avvisi: list[str] = []
        self._cpu_alta = self._cpu_alta + 1 if cpu >= self.soglie["cpu"] else 0
        if self._cpu_alta >= CPU_ALTA_DI_FILA:
            self._avvisa("cpu", f"la CPU e' al {cpu:.0f}% da almeno trenta secondi: suggerisci di chiudere "
                                "i programmi pesanti", avvisi)
            self._cpu_alta = 0
        if ram >= self.soglie["ram"]:
            self._avvisa("ram", f"la RAM e' al {ram:.0f}%, quasi piena: suggerisci di liberarne un po'", avvisi)
        # Solo una temperatura misurata: None vuol dire "non si sa", non "fresca".
        if gradi is not None and gradi >= self.soglie["temp"]:
            self._avvisa("temp", f"la CPU e' a {gradi:.0f} gradi, oltre il limite sicuro: suggerisci di "
                                 "alleggerire il carico o di controllare il raffreddamento", avvisi)
        if gpu is not None and gpu >= self.soglie["gpu"]:
            self._avvisa("gpu", f"la GPU lavora al {gpu:.0f}%: dillo in breve", avvisi)
        return "[ALLARME] " + "; ".join(avvisi) + "." if avvisi else None


def get_detailed_diagnostics() -> str:
    """Lo strumento get_detailed_diagnostics: carico, temperatura e RAM in tre righe.

    La temperatura viene da _get_cpu_temp(), l'unica strada; se non c'e' si
    dice "non disponibile" con il perche'. Un tempo qui c'era una
    temperatura calcolata dal carico, che V.O.I.D. leggeva come misurata.
    """
    gradi = _get_cpu_temp()
    temperatura = f"{gradi}°C" if gradi is not None else f"non disponibile ({sorgente_temperatura()})"
    return ("DATI DI SISTEMA REALI:\n"
            f"- Carico CPU: {cpu_adesso()}%\n"
            f"- Temperatura CPU: {temperatura}\n"
            f"- Utilizzo RAM: {psutil.virtual_memory().percent}%\n")
