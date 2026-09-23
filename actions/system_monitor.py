"""
System Monitor — background metric checks with voice alert support.
Zero subprocess calls on all platforms — uses ctypes/pynvml/psutil/wmi only.
"""
import ctypes
import platform
import subprocess
import threading
import time

import psutil
from typing import Any

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"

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

# None = mai provato. Dopo il primo tentativo si sa, e non si ritenta:
# un pacchetto non si installa da solo mentre il programma gira.
_pynvml: Any = None
_pynvml_provato: bool = False


def _prendi_pynvml() -> Any:
    """Il modulo NVIDIA, se c'e'. Il tentativo si fa una volta sola."""
    global _pynvml, _pynvml_provato
    if _pynvml_provato:
        return _pynvml
    _pynvml_provato = True
    try:
        import pynvml  # type: ignore
        pynvml.nvmlInit()
        _pynvml = pynvml
    except Exception:
        _pynvml = None
    return _pynvml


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
    if _OS != "Windows":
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


def _get_gpu_usage() -> float:
    """Utilizzo della GPU in percentuale, -1 se non si riesce a saperlo."""
    # NVIDIA, per prima: pynvml se installato, altrimenti NVML a mano.
    nv = _prendi_pynvml()
    if nv is not None:
        try:
            h = nv.nvmlDeviceGetHandleByIndex(0)
            return float(nv.nvmlDeviceGetUtilizationRates(h).gpu)
        except Exception:
            pass

    da_nvml = _nvml_gpu()
    if da_nvml >= 0:
        return da_nvml

    # AMD: stessa domanda, driver diverso.
    uso, _ = _adl_recenti()
    return uso if uso is not None else -1.0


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
    nv = _prendi_pynvml()
    if nv is not None:
        try:
            h = nv.nvmlDeviceGetHandleByIndex(0)
            return float(nv.nvmlDeviceGetTemperature(
                h, nv.NVML_TEMPERATURE_GPU))
        except Exception:
            pass

    da_nvml = _nvml_gpu_temp()
    if da_nvml is not None:
        return da_nvml

    _, gradi = _adl_recenti()
    return gradi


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
    """Le cinque misure del pannello, prese senza far aspettare nessuno.

    La CPU e' riferita all'intervallo dalla lettura precedente (vedi
    cpu_adesso): chiamata ogni due secondi, tiene fresco il campione da cui
    anche get_system_status() legge senza fermarsi.
    """
    try:
        cpu = cpu_adesso()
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
    cpu = cpu_adesso()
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
            cpu  = cpu_adesso()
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
    cpu_usage = cpu_adesso()
    ram_usage = psutil.virtual_memory().percent

    # 2. Recupero Temperatura
    # Se il sensore non risponde, QUI NON SI INVENTA NIENTE. Prima c'era
    # `37.0 + carico * 0.3`, e finiva sotto l'intestazione "DATI DI SISTEMA
    # REALI": un numero che sembrava una temperatura, saliva col carico
    # come una temperatura, e non era una temperatura. V.O.I.D. lo leggeva
    # all'utente come misurato, e l'utente poteva deciderci sopra ("il
    # computer sta bene, sono 41 gradi"). Lo stesso ripiego era gia' stato
    # tolto da `_get_cpu_temp`: questa funzione era rimasta indietro.
    #
    # La lettura la fa `_get_cpu_temp()`, che e' l'unica strada del modulo:
    # LibreHardwareMonitor se c'e', altrimenti la zona ACPI ma solo dopo
    # averla vista muoversi, con la cache e il "riprova fra un po'". Qui
    # prima c'era una copia sua, peggiore in tre modi: leggeva la zona
    # senza giudicarla, chiedeva i privilegi di amministratore (che V.O.I.D.
    # non ha, quindi rispondeva "Accesso negato" e finiva nel ripiego), e
    # soprattutto girava con `Popen(...).communicate()` **senza tetto di
    # tempo**. Quel tetto non lo dava nessuno: il timeout globale di 180 s
    # messo in main.py copre `subprocess.run` e `check_output`, non `Popen`.
    # Un PowerShell che non tornava teneva fermo un thread del pool degli
    # strumenti per sempre. `_powershell()` usa `subprocess.run` con
    # `timeout`, che e' il modo in cui i comandi di sistema si lanciano qui.
    temp = _get_cpu_temp()

    # 3. Creazione del report per l'IA
    gradi = f"{temp}°C" if temp is not None else f"non disponibile ({sorgente_temperatura()})"
    status_report = (
        f"DATI DI SISTEMA REALI:\n"
        f"- Carico CPU: {cpu_usage}%\n"
        f"- Temperatura CPU: {gradi}\n"
        f"- Utilizzo RAM: {ram_usage}%\n"
    )
    return status_report
