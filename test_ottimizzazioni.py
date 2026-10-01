"""
test_ottimizzazioni.py
-----------------------
Le prove delle ottimizzazioni del branch "optimization": che ognuna faccia
quello che dice, e che non si porti via niente di quello che c'era.

I numeri (quanto si guadagna) stanno in bench/; qui ci sono i
comportamenti, quelli che una modifica futura potrebbe rompere senza che
nessuno se ne accorga.

Uso:
    python test_ottimizzazioni.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Prima di tutto: la configurazione di queste prove sta in una cartella
# temporanea, per l'intera suite. Qui dentro si prova anche chi SCRIVE la
# configurazione (la schermata iniziale, i segreti in .env), e il
# 2026-09-18 una versione intermedia di questa prova, che dirottava solo
# un percorso di ui.py, ha scritto una chiave finta nel .env vero.
import tempfile as _tempfile  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

import config as _config_vero  # noqa: E402

_CONFIG_DI_PROVA = _Path(_tempfile.mkdtemp(prefix="void-prove-")) / "config" / "api_keys.json"
_CONFIG_DI_PROVA.parent.mkdir(parents=True)
_config_vero._CONFIG_PATH = _CONFIG_DI_PROVA
_config_vero._dimentica_cache()

# Anche il registro degli strumenti, e per la stessa ragione. Qui sotto si
# fa partire il dispatch VERO dei tool di main.py (`_prova_tool`), che
# registra ogni chiamata: senza questo dirottamento, ogni esecuzione della
# suite lasciava due righe finte — un `dev_agent` riuscito e un
# `system_status` fallito — nel registro di produzione. Sono le righe da cui
# si decide quali capacita' servono davvero e quali falliscono di continuo:
# contarci dentro le prove vuol dire decidere su dati inventati.
from core import registro_tool as _RT  # noqa: E402

_RT._registro = _RT.RegistroTool(_CONFIG_DI_PROVA.parent / "registro_prova.db")

# E il database dei ricordi. Qui sotto si prova il ponte MCP vero, con una
# `memory_search`, e il server risponde da `get_shared_db()`: senza questo
# apriva i ricordi veri. Solo in lettura, e per questo il controllo di
# run_tests non se ne accorgeva — finche' aprire il database vero non ha
# cominciato a riscrivere anche la nota nel vault Obsidian
# (memory/vault_obsidian.py), che e' sincronizzata sul server.
import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_CONFIG_DI_PROVA.parent / "memoria_prova.db")

from PySide6.QtWidgets import QApplication  # noqa: E402

from core.console import assicura_utf8  # noqa: E402

assicura_utf8()

app = QApplication.instance() or QApplication(sys.argv)

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# ══════════════════════════════════════════════════════════════════════
print("\nStato dell'HUD: si manda solo quando cambia")
# ══════════════════════════════════════════════════════════════════════
import ui as U  # noqa: E402

win = U.MainWindow()
emessi: list[str] = []
win._state_sig.connect(lambda s: emessi.append(s))

for st in ["SPEAKING"] * 20:
    win.chiedi_stato(st)
check("venti SPEAKING di fila diventano un segnale solo", emessi == ["SPEAKING"], str(emessi))

emessi.clear()
for st in ["SPEAKING", "THINKING", "SPEAKING", "LISTENING", "LISTENING"]:
    win.chiedi_stato(st)
check("i cambi veri passano tutti, in ordine",
      emessi == ["THINKING", "SPEAKING", "LISTENING"], str(emessi))

# Il caso che confrontare con lo stato APPLICATO sbaglierebbe: il segnale
# per SPEAKING e' in coda, e intanto si chiede di nuovo LISTENING.
emessi.clear()
win._stato_chiesto = "LISTENING"
win._state = "LISTENING"
win.chiedi_stato("SPEAKING")
win.chiedi_stato("LISTENING")
check("uno stato in coda non fa saltare quello dopo",
      emessi == ["SPEAKING", "LISTENING"], str(emessi))

# _on_setup_done applica LISTENING direttamente, senza segnale: deve
# lasciare lo stato chiesto allineato, o il SPEAKING dopo verrebbe saltato.
# Scrive la configurazione: la si manda in una cartella temporanea.
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

import config as CFG  # noqa: E402

_tmp = Path(tempfile.mkdtemp())
(_tmp / "config").mkdir()
_vero_percorso = CFG._CONFIG_PATH
CFG._CONFIG_PATH = _tmp / "config" / "api_keys.json"
CFG._dimentica_cache()
try:
    win.chiedi_stato("SPEAKING")
    win._on_setup_done("chiave-finta", "windows")
    emessi.clear()
    win.chiedi_stato("SPEAKING")
    check("dopo la schermata iniziale SPEAKING passa ancora", emessi == ["SPEAKING"], str(emessi))
    check("la chiave della schermata iniziale va in .env",
          "GEMINI_API_KEY" in (_tmp / ".env").read_text(encoding="utf-8"))
finally:
    CFG._CONFIG_PATH = _vero_percorso
    CFG._dimentica_cache()

# Lo stato arriva davvero alla finestra (la facciata passa da chiedi_stato).
vui = U.VoidUI.__new__(U.VoidUI)
vui._win = win
win._state = "?"
vui.set_state("THINKING")
app.processEvents()
check("VoidUI.set_state arriva a _apply_state", win._state == "THINKING", win._state)


# ══════════════════════════════════════════════════════════════════════
print("\nInterruzione da Qt: la esegue il ciclo asyncio")
# ══════════════════════════════════════════════════════════════════════
import main as M  # noqa: E402

void = M.VoidLive.__new__(M.VoidLive)
eseguita_su: list[str] = []
void.interrompi_voce = lambda: eseguita_su.append(threading.current_thread().name)  # type: ignore[method-assign]


async def _giro() -> None:
    void._loop = asyncio.get_running_loop()
    t = threading.Thread(target=void._interrupt_da_ui, name="finto-Qt")
    t.start()
    t.join()
    await asyncio.sleep(0.05)

asyncio.run(_giro())
check("interrompi_voce() gira sul thread del ciclo, non su quello di Qt",
      eseguita_su == ["MainThread"], str(eseguita_su))

void._loop = None
eseguita_su.clear()
void._interrupt_da_ui()
check("senza ciclo (prima della connessione) si interrompe subito", eseguita_su == ["MainThread"])


# ══════════════════════════════════════════════════════════════════════
print("\nweb_search: nessuna chiamata a Gemini senza limite di tempo")
# ══════════════════════════════════════════════════════════════════════
import time  # noqa: E402

import actions.web_search as W  # noqa: E402

check("attesa di una chiamata normale", W._attesa_ms("medio", None) == 20_000)
check("attesa ragionata piu' lunga", W._attesa_ms("alto", None) == 45_000)
check("l'attesa non supera il tempo che resta alla ricerca",
      W._attesa_ms("medio", time.monotonic() + 5) <= 5_000)
try:
    W._attesa_ms("medio", time.monotonic() + 0.5)
    check("a tempo finito non si prova un altro modello", False)
except W._TempoScaduto:
    check("a tempo finito non si prova un altro modello", True)
check("riconosce il timeout di httpx", W._e_timeout(Exception("The read operation timed out")))
check("riconosce TimeoutError", W._e_timeout(TimeoutError()))
check("un 429 non e' un timeout", not W._e_timeout(Exception("429 RESOURCE_EXHAUSTED")))


class _ModelliFinti:
    """Ogni modello risponde dopo troppo tempo: si annota l'attesa chiesta."""

    def __init__(self) -> None:
        self.attese: list[int | None] = []

    def generate_content(self, *, model, contents, config=None):  # type: ignore[no-untyped-def]
        opzioni = getattr(config, "http_options", None)
        self.attese.append(getattr(opzioni, "timeout", None))
        raise TimeoutError("The read operation timed out")


class _ClientFinto:
    def __init__(self) -> None:
        self.models = _ModelliFinti()


_finto = _ClientFinto()
_vero = W.client_genai
W.client_genai = lambda timeout_ms=None: _finto  # type: ignore[assignment]
W._EXHAUSTED.clear()
try:
    try:
        W._synthesize("domanda", "materiale", "medio", time.monotonic() + 30)
    except Exception:
        pass
    check("ogni richiesta porta il suo timeout",
          bool(_finto.models.attese) and all(a is not None and a <= 20_000 for a in _finto.models.attese),
          str(_finto.models.attese))
    check("un modello che non risponde va in pausa come uno senza quota",
          all(not W._usable(f"synth:{m}") for m in W.SEARCH_MODELS))
    _finto.models.attese.clear()
    try:
        W._synthesize("domanda", "materiale", "medio", time.monotonic() + 30)
    except Exception:
        pass
    check("la sintesi successiva riprova i modelli una volta, non all'infinito",
          len(_finto.models.attese) == len(W.SEARCH_MODELS), str(_finto.models.attese))
finally:
    W.client_genai = _vero  # type: ignore[assignment]
    W._EXHAUSTED.clear()


# ══════════════════════════════════════════════════════════════════════
print("\nTool: nessuno puo' tenere ferma la conversazione per sempre")
# ══════════════════════════════════════════════════════════════════════
from google.genai import types as _gt  # noqa: E402


class _UIFinta:
    muted = False

    def __init__(self) -> None:
        self.stati: list[str] = []

    def write_log(self, _t: str) -> None: ...

    def set_state(self, s: str) -> None:
        self.stati.append(s)


v2 = M.VoidLive.__new__(M.VoidLive)
ui_finta = _UIFinta()
v2.ui = ui_finta  # type: ignore[assignment]
v2.ATTESA_TOOL_S = 0.2
v2.ATTESA_TOOL_LUNGO_S = 0.6


async def _lento(fc):  # type: ignore[no-untyped-def]
    await asyncio.sleep(0.4)
    return _gt.FunctionResponse(id=fc.id, name=fc.name, response={"result": "fatto"})

v2._execute_tool = _lento  # type: ignore[method-assign]


async def _prova_tool(nome: str) -> tuple[str, float]:
    t0 = time.monotonic()
    r = await v2._tool_al_sicuro(_gt.FunctionCall(id="x", name=nome, args={}))
    # Un tool che non torna risponde con un errore strutturato ("message"),
    # uno che finisce con "result".
    contenuto = r.response or {}
    return str(contenuto.get("result") or contenuto.get("message", "")), time.monotonic() - t0

testo, durata = asyncio.run(_prova_tool("system_status"))
check("un tool che non torna riceve una risposta al limite",
      "non ha risposto" in testo and durata < 0.35, f"{durata:.2f}s")
check("e l'HUD torna in ascolto", ui_finta.stati[-1:] == ["LISTENING"], str(ui_finta.stati))
testo, durata = asyncio.run(_prova_tool("dev_agent"))
check("chi lavora a lungo ha un limite piu' largo", testo == "fatto", f"{durata:.2f}s")


# ══════════════════════════════════════════════════════════════════════
print("\nTool fuori dal ciclo di ricezione: mentre girano si continua ad ascoltare")
# ══════════════════════════════════════════════════════════════════════


class _SessioneFinta:
    """Manda i messaggi in ordine; un float e' una pausa in secondi."""

    def __init__(self, messaggi: list) -> None:
        self._msg = list(messaggi)
        self.risposte: list[tuple[float, list]] = []
        self.letti: list[tuple[float, str]] = []

    async def receive(self):  # type: ignore[no-untyped-def]
        while self._msg:
            m = self._msg.pop(0)
            if isinstance(m, float):
                await asyncio.sleep(m)
                continue
            sc = m.server_content
            testo = sc.input_transcription.text if sc and sc.input_transcription else ""
            self.letti.append((time.monotonic(), testo))
            yield m
        await asyncio.sleep(3600)

    async def send_tool_response(self, function_responses):  # type: ignore[no-untyped-def]
        self.risposte.append((time.monotonic(), [r.id for r in function_responses]))


class _UIRicezione(_UIFinta):
    def silence_voice(self) -> None: ...

    def show_content(self, *_a) -> None: ...  # type: ignore[no-untyped-def]


def _void_in_ascolto(sessione: _SessioneFinta):  # type: ignore[no-untyped-def]
    v = M.VoidLive.__new__(M.VoidLive)
    v.ui = _UIRicezione()  # type: ignore[assignment]
    v.session = sessione
    v._interrotto = False
    v._turno_finito = None
    v.coda_voce = asyncio.Queue()
    v._ascoltato_ora = ""
    v._ultima_voce_utente = 0.0
    v._dashboard = None
    v._risposta_testo = None
    v._vista_in_attesa = None
    v._chiudi_camera_dopo = False
    v._camera_per_la_vista = False
    v._tool_in_volo = set()
    v._tool_annullati = set()
    v._annota = lambda *_a: None  # type: ignore[method-assign]

    async def _tool(fc):  # type: ignore[no-untyped-def]
        await asyncio.sleep(0.5)
        return _gt.FunctionResponse(id=fc.id, name=fc.name, response={"result": "ok"})
    v._tool_in_corsia = _tool  # type: ignore[method-assign]
    return v


def _chiamata(i: str):  # type: ignore[no-untyped-def]
    return _gt.LiveServerMessage(tool_call=_gt.LiveServerToolCall(
        function_calls=[_gt.FunctionCall(id=i, name="system_status", args={})]))


def _sentito(t: str):  # type: ignore[no-untyped-def]
    return _gt.LiveServerMessage(server_content=_gt.LiveServerContent(
        input_transcription=_gt.Transcription(text=t)))


async def _ascolta(v, secondi: float) -> float:  # type: ignore[no-untyped-def]
    t0 = time.monotonic()
    try:
        await asyncio.wait_for(v._receive_audio(), timeout=secondi)
    except TimeoutError:
        pass
    return t0

s1 = _SessioneFinta([_chiamata("t1"), 0.1, _sentito("ci sei?")])
v3 = _void_in_ascolto(s1)
t0 = asyncio.run(_ascolta(v3, 1.2))
letto = next((t for t, testo in s1.letti if testo == "ci sei?"), None)
check("una frase detta a tool in corso si legge subito",
      letto is not None and letto - t0 < 0.3, f"{(letto or 0) - t0:.2f}s")
check("e l'ascolto la registra", v3._ascoltato_ora == "ci sei?", v3._ascoltato_ora)
check("la risposta al tool parte quando il tool finisce",
      len(s1.risposte) == 1 and s1.risposte[0][1] == ["t1"] and s1.risposte[0][0] - t0 >= 0.45,
      str([(round(t - t0, 2), ids) for t, ids in s1.risposte]))

s2 = _SessioneFinta([_chiamata("t2"), 0.1, _gt.LiveServerMessage(
    tool_call_cancellation=_gt.LiveServerToolCallCancellation(ids=["t2"]))])
v4 = _void_in_ascolto(s2)
asyncio.run(_ascolta(v4, 1.2))
check("a una chiamata annullata da Gemini non si risponde", s2.risposte == [], str(s2.risposte))
check("e non resta niente in sospeso", not v4._tool_in_volo and not v4._tool_annullati)

s3 = _SessioneFinta([_chiamata("t3")])
v5 = _void_in_ascolto(s3)


async def _cambia_sessione() -> None:
    async def _dopo() -> None:
        await asyncio.sleep(0.2)
        v5.session = _SessioneFinta([])
    asyncio.get_running_loop().create_task(_dopo())
    await _ascolta(v5, 1.0)

asyncio.run(_cambia_sessione())
check("se la connessione cambia, la risposta non va alla sessione nuova", s3.risposte == [])


# ══════════════════════════════════════════════════════════════════════
print("\nRiconnessione e ripresa della sessione")
# ══════════════════════════════════════════════════════════════════════


def _aggiornamento(handle: str, riprendibile: bool):  # type: ignore[no-untyped-def]
    return _gt.LiveServerMessage(session_resumption_update=_gt.LiveServerSessionResumptionUpdate(
        new_handle=handle, resumable=riprendibile))

s4 = _SessioneFinta([_aggiornamento("h1", True), _aggiornamento("h2", False)])
v6 = _void_in_ascolto(s4)
v6._handle_ripresa = None
v6._go_away = False
asyncio.run(_ascolta(v6, 0.3))
check("si tiene l'handle riprendibile, non quello che non lo e'", v6._handle_ripresa == "h1",
      str(v6._handle_ripresa))

v7 = M.VoidLive.__new__(M.VoidLive)
v7._handle_ripresa = "abc"
v7._vocab_cache = ""


class _PonteFinto:
    declarations: list = []
    tool_names: set = set()

v7._memory_bridge = _PonteFinto()  # type: ignore[assignment]
cfg = M.VoidLive._configurazione_live(v7)
check("la connessione nuova porta l'handle",
      cfg.session_resumption is not None and cfg.session_resumption.handle == "abc")

v8 = M.VoidLive.__new__(M.VoidLive)
v8._go_away = False
v8._riprese_fallite = 0
v8._handle_ripresa = "abc"
v8._conn_backoff = 24
check("fine normale (connessione durata): si riparte subito e il backoff torna a 3",
      v8._attesa_prima_di_riconnettersi(600.0, True) == 0.0 and v8._conn_backoff == 3)
check("un guasto appena connessi aspetta il backoff",
      v8._attesa_prima_di_riconnettersi(None, False) == 3)
v8._go_away = True
check("dopo go_away si riparte subito anche se la connessione era breve",
      v8._attesa_prima_di_riconnettersi(2.0, False) == 0.0)
v8._go_away = False
v8._attesa_prima_di_riconnettersi(None, True)
check("una ripresa che cade subito si riprova una volta, con lo stesso handle",
      v8._handle_ripresa == "abc")
v8._attesa_prima_di_riconnettersi(None, True)
check("alla seconda si butta l'handle e si riparte da capo", v8._handle_ripresa is None)


# ══════════════════════════════════════════════════════════════════════
print("\nAvvio: i nomi di Spotify arrivano in parallelo")
# ══════════════════════════════════════════════════════════════════════
from concurrent.futures import Future  # noqa: E402

_vera_memoria = M.load_memory
M.load_memory = lambda: {}  # type: ignore[assignment]
try:
    v9 = M.VoidLive.__new__(M.VoidLive)
    v9._vocab_cache = None
    pronti: Future[list[str]] = Future()
    pronti.set_result(["Måneskin", "Wais"])
    v9._nomi_spotify = pronti
    testo = v9._vocabulary_hint()
    check("i nomi gia' arrivati entrano nel prompt", "Måneskin" in testo and "Wais" in testo)
    check("e restano in cache", v9._vocab_cache == testo)

    v10 = M.VoidLive.__new__(M.VoidLive)
    v10._vocab_cache = None
    v10._nomi_spotify = Future()          # non arriveranno mai
    _attesa_vera = Future.result
    Future.result = lambda self, timeout=None: _attesa_vera(self, timeout=0.05)  # type: ignore[method-assign]
    try:
        testo = v10._vocabulary_hint()
    finally:
        Future.result = _attesa_vera  # type: ignore[method-assign]
    check("se Spotify e' in ritardo si parte senza i suoi nomi", "Måneskin" not in testo)
    check("e la cache resta vuota, cosi' la prossima connessione li riprova", v10._vocab_cache is None)
finally:
    M.load_memory = _vera_memoria  # type: ignore[assignment]


# ══════════════════════════════════════════════════════════════════════
print("\nMemoria: dichiarazioni in cache, client aperto in sottofondo")
# ══════════════════════════════════════════════════════════════════════
import json as _json  # noqa: E402

import memory_bridge as B  # noqa: E402

_cache_vera = B._CACHE
B._CACHE = Path(tempfile.mkdtemp()) / "memoria_mcp.json"
try:
    async def _freddo_poi_cache() -> None:
        b1 = B.MemoryMCPBridge()
        check("a freddo start() elenca i tool", await b1.start() and len(b1.tool_names) == 4)
        check("e scrive la cache", B._CACHE.exists())
        await b1.stop()

        b2 = B.MemoryMCPBridge()
        t0 = time.perf_counter()
        ok = await b2.start()
        durata = time.perf_counter() - t0
        check("dalla cache start() riesce subito, senza aspettare il client", ok is True and durata < 0.5,
              f"({durata * 1000:.0f} ms)")
        check("con gli stessi tool", b2.tool_names == {"memory_set", "memory_get", "memory_search", "memory_delete"})
        r = await b2.call("memory_search", {"query": "zzz-nessun-ricordo-cosi"})
        check("il client si apre da solo e la chiamata risponde", "result" in r, str(r)[:60])
        await b2.stop()

        dati = _json.loads(B._CACHE.read_text(encoding="utf-8"))
        dati["impronta"] = "vecchia"
        B._CACHE.write_text(_json.dumps(dati), encoding="utf-8")
        check("una cache di un'altra versione non vale", B._leggi_cache() == ([], {}))
        B._CACHE.write_text("{rotto", encoding="utf-8")
        check("una cache rovinata non vale, e non rompe niente", B._leggi_cache() == ([], {}))

    asyncio.run(_freddo_poi_cache())
finally:
    B._CACHE = _cache_vera


# ══════════════════════════════════════════════════════════════════════
print("\nRichiamo caricato in parallelo: nel frattempo V.O.I.D. dorme")
# ══════════════════════════════════════════════════════════════════════
v11 = M.VoidLive.__new__(M.VoidLive)
v11._umano = False
v11._wake = None
v11._armed_until = 0.0
v11._richiamo_pronto = threading.Event()
check("richiamo in caricamento: dormiente, non 'sempre aperto'", v11._is_armed() is False)
v11._umano = True
check("in modalita' umana l'ascolto resta aperto comunque", v11._is_armed() is True)
v11._umano = False
v11._richiamo_pronto.set()
check("richiamo non disponibile (caricamento finito, niente modello): sempre aperto come prima",
      v11._is_armed() is True)
v12 = M.VoidLive.__new__(M.VoidLive)
v12._umano = False
v12._wake = None
v12._armed_until = 0.0
check("senza l'evento (VoidLive costruito dalle prove) vale il comportamento di prima", v12._is_armed() is True)


# ══════════════════════════════════════════════════════════════════════
print("\nRichiamo: reset() da un altro thread non entra nel riconoscitore")
# ══════════════════════════════════════════════════════════════════════
from core.wake_word import WakeWordDetector, model_present  # noqa: E402

if model_present():
    import numpy as _np

    wd = WakeWordDetector(16000)
    _rng = _np.random.default_rng(0)
    _blocchi = [_rng.normal(0, 800, 512).astype(_np.int16).tobytes() for _ in range(32)]
    _ferma = threading.Event()
    _errori: list[str] = []
    _conti = {"feed": 0, "reset": 0}

    def _microfono() -> None:
        i = 0
        while not _ferma.is_set():
            try:
                wd.feed(_blocchi[i % 32])
            except Exception as e:  # noqa: BLE001
                _errori.append(repr(e))
                return
            _conti["feed"] += 1
            i += 1

    def _ciclo() -> None:
        while not _ferma.is_set():
            wd.reset()
            _conti["reset"] += 1
            time.sleep(0.002)

    _thr = [threading.Thread(target=_microfono), threading.Thread(target=_ciclo)]
    for _t in _thr:
        _t.start()
    time.sleep(3)
    _ferma.set()
    for _t in _thr:
        _t.join()
    check("feed e reset da due thread per 3 s, senza errori",
          not _errori and _conti["feed"] > 1000 and _conti["reset"] > 500, f"{_conti} {_errori[:1]}")

    wd2 = WakeWordDetector(16000)
    wd2._parziale = "okay"
    wd2.reset()
    check("reset() dimentica subito l'ipotesi", wd2._parziale == "" and wd2.last_text == "")
    check("e lascia l'azzeramento vero a feed()", wd2._da_azzerare)
    wd2.feed(_blocchi[0])
    check("che lo esegue al blocco successivo", not wd2._da_azzerare)
else:
    print("  (modello vosk assente: prove del richiamo saltate)")


# ══════════════════════════════════════════════════════════════════════
print("\nSegreti in .env, impostazioni in api_keys.json")
# ══════════════════════════════════════════════════════════════════════
import os as _os  # noqa: E402

_cartella = Path(tempfile.mkdtemp())
(_cartella / "config").mkdir()
_json_finto = _cartella / "config" / "api_keys.json"
_json_finto.write_text(_json.dumps({
    "gemini_api_key": "AIza-vecchia", "gmail_app_password": "abcd efgh ijkl mnop",
    "os_system": "windows", "camera_index": 1, "gmail_address": "a@gmail.com"}), encoding="utf-8")
_vero_percorso = CFG._CONFIG_PATH
CFG._CONFIG_PATH = _json_finto
CFG._dimentica_cache()
_env_prima = {v: _os.environ.pop(v) for v in CFG.SEGRETI.values() if v in _os.environ}
try:
    check("una configurazione vecchia funziona ancora (segreti nel JSON)",
          CFG.get_config().get("gemini_api_key") == "AIza-vecchia")
    spostati = CFG.migra_segreti()
    check("la migrazione sposta i segreti", sorted(spostati) == ["gemini_api_key", "gmail_app_password"],
          str(spostati))
    rimasto = _json.loads(_json_finto.read_text(encoding="utf-8"))
    check("nel JSON non resta nessun segreto", not set(rimasto) & set(CFG.SEGRETI), str(sorted(rimasto)))
    check("e le impostazioni restano", rimasto.get("camera_index") == 1 and rimasto.get("os_system") == "windows")
    check("prima si fa una copia del JSON com'era",
          (_cartella / "config" / "api_keys.json.prima-del-env").exists())
    env_testo = (_cartella / ".env").read_text(encoding="utf-8")
    check("i segreti sono in .env", "GEMINI_API_KEY" in env_testo and "GMAIL_APP_PASSWORD" in env_testo)
    cfg = CFG.get_config()
    check("chi legge vede gli stessi nomi di prima",
          cfg.get("gemini_api_key") == "AIza-vecchia" and cfg.get("gmail_app_password") == "abcd efgh ijkl mnop")
    check("la migrazione non si ripete", CFG.migra_segreti() == [])
    CFG.salva_impostazioni({"timezone": "Europe/Rome"})
    check("salvare un'impostazione non tocca le altre",
          CFG.get_config().get("gmail_address") == "a@gmail.com"
          and CFG.get_config().get("timezone") == "Europe/Rome")
    CFG.salva_impostazioni({"calendar_bridge_url": "https://script.google.com/segreto"})
    check("un segreto passato alle impostazioni finisce comunque in .env",
          "calendar_bridge_url" not in _json.loads(_json_finto.read_text(encoding="utf-8"))
          and CFG.get_config().get("calendar_bridge_url") == "https://script.google.com/segreto")
    _os.environ["GEMINI_API_KEY"] = "da-ambiente"
    check("una variabile d'ambiente vera vince", CFG.get_config().get("gemini_api_key") == "da-ambiente")

    # ── api_keys.json non si puo' trovare a meta' ──────────────────────
    # `write_text` troncava il file e poi ci scriveva: nel mezzo era vuoto.
    # Adesso si scrive un .tmp accanto e si rimpiazza con os.replace, che
    # e' atomico. La prova fa fallire la scrittura a meta' e guarda se il
    # file vecchio e' ancora tutto li'.
    prima = _json_finto.read_bytes()
    _vero_replace = _os.replace

    def _replace_rotto(*a: object, **k: object) -> None:
        raise OSError("disco pieno")

    _os.replace = _replace_rotto            # type: ignore[assignment]
    try:
        CFG.salva_impostazioni({"timezone": "Europe/Berlin"})
        check("una scrittura che va male si fa sentire", False)
    except OSError:
        check("una scrittura che va male si fa sentire", True)
    finally:
        _os.replace = _vero_replace         # type: ignore[assignment]
    check("e il file di prima è intatto", _json_finto.read_bytes() == prima)
    check("nessun .tmp lasciato in giro",
          not list(_json_finto.parent.glob("api_keys.json.*.tmp")))

    # Dieci thread che salvano insieme: nessuno deve perdere la sua riga,
    # perche' il lucchetto copre leggi-unisci-scrivi e non solo la
    # scrittura. E il lucchetto e' rientrante: salva_impostazioni chiama
    # salva_segreto, che scrive anche lui.
    import threading as _th  # noqa: E402

    fili = [_th.Thread(target=CFG.salva_impostazioni, args=({f"prova_{i}": i},)) for i in range(10)]
    for f in fili:
        f.start()
    for f in fili:
        f.join(10)
    finale = _json.loads(_json_finto.read_text(encoding="utf-8"))
    check("dieci salvataggi insieme: nessuno perde la sua impostazione",
          all(finale.get(f"prova_{i}") == i for i in range(10)),
          str(sorted(k for k in finale if k.startswith("prova_"))))
    check("e le impostazioni di prima ci sono ancora", finale.get("camera_index") == 1)
finally:
    _os.environ.pop("GEMINI_API_KEY", None)
    _os.environ.update(_env_prima)
    CFG._CONFIG_PATH = _vero_percorso
    CFG._dimentica_cache()


# ══════════════════════════════════════════════════════════════════════
print("\nAvvio: quello che non serve per parlare aspetta la prima connessione")
# ══════════════════════════════════════════════════════════════════════
# Indice dei programmi, dashboard e client della memoria partivano insieme
# alla connessione e le rubavano la CPU (sul server Live finto, il
# 2026-09-23: da 633 a 264 ms la fase di connessione). Qui l'ordine, non
# il tempo: il tempo sta nel banco.
partiti: list[str] = []
_indicizza_vera = M.avvia_indicizzazione
_immagini_vere = M.avvia_lettura_immagini
_rinvio_vero = M.VoidLive.RINVIO_MASSIMO_S
M.avvia_indicizzazione = lambda: partiti.append("indice")  # type: ignore[assignment]
# Il lettore del testo delle immagini (trova_file) leggerebbe le immagini vere
# nel .cache/testo_immagini.db vero: il 2026-09-30, prima di questa riga, per
# i 24 s della suite. run_tests.py l'ha segnata SPORCA.
M.avvia_lettura_immagini = lambda: partiti.append("immagini")  # type: ignore[assignment]


async def _rinvio(connessa: bool) -> tuple[list[str], bool, list[str], bool]:
    v = M.VoidLive.__new__(M.VoidLive)

    async def _dashboard_finta() -> None:
        partiti.append("dashboard")

    v._avvia_dashboard = _dashboard_finta  # type: ignore[method-assign]
    v._prima_connessione = asyncio.Event()
    v._memoria_via = threading.Event()
    partiti.clear()
    compito = asyncio.create_task(v._dopo_la_prima_connessione())
    await asyncio.sleep(0.2)
    prima, memoria_prima = list(partiti), v._memoria_via.is_set()
    if connessa:
        v._prima_connessione.set()                 # come fa _apri_connessione
    await asyncio.wait_for(compito, timeout=5)
    return prima, memoria_prima, list(partiti), v._memoria_via.is_set()


try:
    prima, memoria_prima, dopo, memoria_dopo = asyncio.run(_rinvio(connessa=True))
    check("prima della connessione non parte niente", prima == [] and not memoria_prima, str(prima))
    check("connessa, partono indice, lettore delle immagini e dashboard",
          dopo == ["indice", "immagini", "dashboard"], str(dopo))
    check("e il client della memoria", memoria_dopo)
    M.VoidLive.RINVIO_MASSIMO_S = 0.5
    _, _, dopo, memoria_dopo = asyncio.run(_rinvio(connessa=False))
    check("senza connessione partono lo stesso, dopo il tetto",
          dopo == ["indice", "immagini", "dashboard"] and memoria_dopo, str(dopo))
finally:
    M.avvia_indicizzazione = _indicizza_vera  # type: ignore[assignment]
    M.avvia_lettura_immagini = _immagini_vere  # type: ignore[assignment]
    M.VoidLive.RINVIO_MASSIMO_S = _rinvio_vero


# ══════════════════════════════════════════════════════════════════════
print("\nConnessioni HTTPS: una ferma da qualche secondo si riusa")
# ══════════════════════════════════════════════════════════════════════
# httpx chiude una connessione ferma dopo 5 s, e ogni strumento rifaceva la
# stretta di mano TLS (115 ms contro 46 verso Gemini, 189 contro ~90 verso
# ClasseViva). Qui i client VERI, contro un server locale che conta le
# connessioni: due richieste a 6 s di distanza devono usarne una sola.
import http.server as _hs  # noqa: E402
import socketserver as _ss  # noqa: E402

connessioni: list[int] = []


class _Risponde(_hs.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self) -> None:
        connessioni.append(1)
        super().setup()

    def do_GET(self) -> None:  # noqa: N802 — nome imposto da http.server
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, format: str, *args: object) -> None: ...  # noqa: A002


class _Server(_ss.ThreadingMixIn, _hs.HTTPServer):
    daemon_threads = True


_srv = _Server(("127.0.0.1", 0), _Risponde)
threading.Thread(target=_srv.serve_forever, daemon=True).start()
_url = f"http://127.0.0.1:{_srv.server_address[1]}/"

from core import client_ia as _CIA  # noqa: E402
import actions.classeviva_control as _CV  # noqa: E402

# La configurazione di questa suite e' finta e senza chiave: ne basta una
# qualunque, la richiesta va al server locale.
_chiave_prima = os.environ.get("GEMINI_API_KEY")
os.environ["GEMINI_API_KEY"] = "chiave-finta-di-prova"
_config_vero._dimentica_cache()
_CIA.dimentica()
_client_gemini = _CIA.client_genai(20_000)._api_client._httpx_client
_trasporto_cv = _CV._trasporto
_CV._trasporto = None                                # il trasporto vero, non quello delle prove
try:
    for nome, cliente in (("Gemini", _client_gemini), ("ClasseViva", _CV._client())):
        connessioni.clear()
        cliente.get(_url)
        time.sleep(6.0)
        cliente.get(_url)
        check(f"{nome}: dopo 6 s ferma la connessione si riusa", len(connessioni) == 1,
              f"({len(connessioni)} connessioni)")
finally:
    _CV._trasporto = _trasporto_cv
    _CIA.dimentica()
    if _chiave_prima is None:
        os.environ.pop("GEMINI_API_KEY", None)
    else:
        os.environ["GEMINI_API_KEY"] = _chiave_prima
    _config_vero._dimentica_cache()
    _srv.shutdown()


# ══════════════════════════════════════════════════════════════════════
print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
