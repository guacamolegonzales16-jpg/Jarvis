"""
test_errori_tool.py
-------------------
Un tool che si rompe non si porta dietro la sessione, l'HUD o gli altri tool.

  1. la tassonomia: quali errori si riprovano e quali no (core/errori_tool.py);
  2. un tool che solleva, lungo la strada vera (_tool_al_sicuro ->
     _execute_tool): risposta strutturata, riprove solo dove sono innocue,
     niente dettagli interni a Gemini o all'HUD, traceback completo nel log;
  3. le azioni pericolose: mai ripetute, e i controlli di conferma restano;
  4. la sessione Live resta viva: il ciclo di ricezione continua a leggere,
     gli altri tool del turno rispondono, send_tool_response parte;
  5. l'HUD vero (PySide6, fuori schermo) non cade e torna a riposo.

Che Gemini, ricevuto l'errore, risponda in modo sensato si vede solo col
modello vero: tests/verifica_live_errori_tool.py, da lanciare a mano.

    python test_errori_tool.py
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Prima di importare main: configurazione, ricordi, diario e registro dei
# tool in una cartella usa e getta. Qui si chiamano tool finti che falliscono,
# e il registro vero se li ricorderebbe come chiamate vere.
import config as _config_vero  # noqa: E402

_PROVE = Path(tempfile.mkdtemp(prefix="void-errori-tool-"))
(_PROVE / "config").mkdir()
_config_vero._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
_config_vero._dimentica_cache()

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria_prova.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario_prova.db")

from core import registro_tool as _RT  # noqa: E402

_RT._registro = _RT.RegistroTool(_PROVE / "registro_prova.db")

from google.genai import errors as genai_errors  # noqa: E402
from google.genai import types as T  # noqa: E402

import core.console as C  # noqa: E402
import main as M  # noqa: E402
from core import azioni_irreversibili as AI  # noqa: E402
from core import conferma as CF  # noqa: E402
from core import errori_tool as E  # noqa: E402

C.assicura_utf8()

# Le conferme chieste qui vanno nel registro usa e getta, e la finestra
# "in primo piano" e' finta: quella vera cambierebbe fra una chiamata e
# l'altra, e la conferma di un Alt+F4 e' legata proprio a lei.
CF.REGISTRO = _PROVE / "conferme.log"
AI._davanti = lambda: (42, "notepad.exe", "appunti.txt - Blocco note")

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# Un dettaglio interno che non deve mai arrivare a Gemini ne' all'HUD.
SEGRETO = r"C:\Users\utente\AppData\segreto token=sk-prova-123456"


# ══════════════════════════════════════════════════════════════════════
print("\n1. La tassonomia")
# ══════════════════════════════════════════════════════════════════════


class _ConStato(Exception):
    """Un errore di una libreria qualsiasi con lo stato HTTP nella risposta."""

    def __init__(self, stato: int) -> None:
        super().__init__(f"HTTP {stato}")
        self.response = type("R", (), {"status_code": stato})()


class _WebsocketChiuso(Exception):
    code = 1011          # un codice di chiusura, non uno stato HTTP


def _avvolto() -> RuntimeError:
    try:
        try:
            raise TimeoutError("lettura scaduta")
        except TimeoutError as e:
            raise RuntimeError("ricerca non riuscita") from e
    except RuntimeError as fuori:
        return fuori


def _gemini(classe: type, codice: int, stato: str) -> Exception:
    return classe(codice, {"error": {"code": codice, "message": "prova", "status": stato}})


casi: list[tuple[str, BaseException, str]] = [
    ("TimeoutError", TimeoutError("scaduto"), E.TIMEOUT),
    ("ConnectionResetError", ConnectionResetError(10054, "reset"), E.RETE),
    ("DNS che non risponde", socket.gaierror(11001, "getaddrinfo failed"), E.RETE),
    ("urllib con il DNS dentro", urllib.error.URLError(socket.gaierror(11001, "x")), E.RETE),
    ("urllib HTTP 503", urllib.error.HTTPError("http://x", 503, "Unavailable", {}, None),  # type: ignore[arg-type]
     E.SERVIZIO),
    ("Gemini 429 (quota)", _gemini(genai_errors.ClientError, 429, "RESOURCE_EXHAUSTED"), E.RATE_LIMIT),
    ("Gemini 503", _gemini(genai_errors.ServerError, 503, "UNAVAILABLE"), E.SERVIZIO),
    ("Gemini 400", _gemini(genai_errors.ClientError, 400, "INVALID_ARGUMENT"), E.ARGOMENTI),
    ("Gemini 403", _gemini(genai_errors.ClientError, 403, "PERMISSION_DENIED"), E.PERMESSO),
    ("una libreria qualsiasi con response.status_code 429", _ConStato(429), E.RATE_LIMIT),
    ("idem con 502", _ConStato(502), E.SERVIZIO),
    ("un websocket chiuso con 1011 non e' un 5xx", _WebsocketChiuso("chiuso"), E.INTERNO),
    ("un timeout avvolto in un errore generico (raise from)", _avvolto(), E.TIMEOUT),
    ("ValueError", ValueError("valore strano"), E.ARGOMENTI),
    ("FileNotFoundError", FileNotFoundError(2, "manca"), E.ARGOMENTI),
    ("PermissionError", PermissionError(13, "negato"), E.PERMESSO),
    ("tool inesistente", E.ToolInesistente("boh"), E.INESISTENTE),
    ("KeyError nel codice del tool", KeyError("x"), E.INTERNO),
    ("ZeroDivisionError", ZeroDivisionError(), E.INTERNO),
    ("JSON rotto", json.JSONDecodeError("x", "doc", 0), E.INTERNO),
]
try:
    import requests

    casi += [("requests ReadTimeout", requests.exceptions.ReadTimeout(), E.TIMEOUT),
             ("requests ConnectionError", requests.exceptions.ConnectionError(), E.RETE)]
except ImportError:
    pass
try:
    import httpx

    casi += [("httpx ConnectError", httpx.ConnectError("x"), E.RETE),
             ("httpx ReadTimeout", httpx.ReadTimeout("x"), E.TIMEOUT)]
except ImportError:
    pass

sbagliati = [(nome, E.classifica(e), atteso) for nome, e, atteso in casi if E.classifica(e) != atteso]
check(f"{len(casi)} errori veri classificati", not sbagliati, str(sbagliati))
check("recuperabili: timeout, limite, rete, servizio fuori uso",
      E.RECUPERABILI == {E.TIMEOUT, E.RATE_LIMIT, E.RETE, E.SERVIZIO})
check("riprove brevi: al massimo 2, e poco tempo",
      E.RIPROVE_MAX == 2 and max(E.ATTESE_S) <= 2 and sum(E.ATTESE_LIMITE_S) <= 6)

ripetibili = {
    ("web_search", "{}"): True,
    ("classeviva", "{}"): True,
    ("gmail", '{"action": "inbox"}'): True,
    ("gmail", '{"action": "send"}'): False,
    ("gmail", '{"action": "read", "mark_read": true}'): False,
    ("calendar", '{"action": "list"}'): True,
    ("calendar", '{"action": "delete"}'): False,
    ("computer_control", '{"action": "click"}'): False,
    ("send_message", "{}"): False,
    ("open_app", "{}"): False,
    ("weather_report", "{}"): True,
    ("apri_sito_web", "{}"): False,
    ("un_tool_nuovo", "{}"): False,
}
sbagliati_r = [k for k, atteso in ripetibili.items() if E.ripetibile(k[0], json.loads(k[1])) != atteso]
check("si riprova solo chi legge e basta (e un tool nuovo no)", not sbagliati_r, str(sbagliati_r))

payload = E.risposta_di_errore("web_search", E.RETE, 3, {})
check("il payload ha la forma giusta",
      set(payload) == {"error", "type", "message", "retryable", "attempts"} and payload["error"] is True
      and payload["type"] == "network" and payload["attempts"] == 3, str(payload)[:90])
check("e si serializza in JSON", bool(json.dumps(payload)))

# Da qui le attese fra le riprove si accorciano: si prova la logica, non l'orologio.
E.ATTESE_S = (0.01, 0.02)
E.ATTESE_LIMITE_S = (0.01, 0.02)


# ── Controfigure ─────────────────────────────────────────────────────────


class _UI:
    muted = False

    def __init__(self) -> None:
        self.stati: list[str] = []
        self.righe: list[str] = []

    def set_state(self, s: str) -> None:
        self.stati.append(s)

    def write_log(self, t: str) -> None:
        self.righe.append(t)

    def silence_voice(self) -> None: ...

    def show_content(self, *_a) -> None: ...  # type: ignore[no-untyped-def]

    def wake_ack(self) -> None: ...

    def start_camera_stream(self) -> None: ...


class _PonteFinto:
    declarations: list = []
    tool_names: set = set()

    def handles(self, _nome: str) -> bool:
        return False


class _Guasto:
    """Un tool finto: solleva gli errori in `errori`, uno per chiamata, poi risponde."""

    def __init__(self, *errori: BaseException, poi: str = "fatto", dorme: float = 0.0) -> None:
        self.errori = list(errori)
        self.poi = poi
        self.dorme = dorme
        self.chiamate = 0

    def __call__(self, *_a: Any, **_k: Any) -> str:
        self.chiamate += 1
        if self.dorme:
            time.sleep(self.dorme)
        if self.errori:
            raise self.errori.pop(0)
        return self.poi


def void_per_strumenti(ui: Any = None) -> Any:
    """Un VoidLive senza __init__, con quello che serve a eseguire un tool."""
    v: Any = M.VoidLive.__new__(M.VoidLive)
    v.ui = ui if ui is not None else _UI()
    v.session = None
    v._memory_bridge = _PonteFinto()
    v._autonomous_context = False
    v._passi_di_fila = 0
    v._corsie = {}
    v._scansione_attiva = False
    v._tool_in_volo = set()
    v._tool_annullati = set()
    v._spegnendo = False
    v._ascoltato_ora = ""
    v._vista_in_attesa = None
    v._vista_occupata = False
    v._ultima_vista = 0.0
    v._camera_per_la_vista = False
    v._chiudi_camera_dopo = False
    return v


def prova(v: Any, nome: str, args: dict | None = None, i: str = "c1") -> tuple[dict, str]:
    """Una tool_call lungo la strada vera. Restituisce il payload e il log del server."""
    v._passi_di_fila = 0
    log = io.StringIO()
    with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
        r = asyncio.run(v._tool_al_sicuro(T.FunctionCall(id=i, name=nome, args=args or {})))
    return dict(r.response or {}), log.getvalue()


def pulito(testo: str) -> bool:
    """Niente del testo dell'eccezione, niente traceback."""
    return SEGRETO not in testo and "sk-prova" not in testo and "Traceback" not in testo


# ══════════════════════════════════════════════════════════════════════
print("\n2. Un tool che solleva, lungo la strada vera")
# ══════════════════════════════════════════════════════════════════════
v = void_per_strumenti()

M.web_search_action = cerca = _Guasto(ConnectionError(SEGRETO), ConnectionError(SEGRETO), poi="risultato")
r, log = prova(v, "web_search", {"query": "meteo"})
check("un errore di rete passeggero: si riprova e la risposta arriva",
      r.get("result") == "risultato" and cerca.chiamate == 3, f"({cerca.chiamate} tentativi)")
check("mentre riprova, l'HUD lo dice", any("riprovo" in x for x in v.ui.righe))

v.ui = _UI()
M.web_search_action = cerca = _Guasto(*(ConnectionError(SEGRETO) for _ in range(5)))
r, log = prova(v, "web_search", {"query": "meteo"})
check("se non passa: errore strutturato, tipo 'network'",
      r.get("error") is True and r.get("type") == E.RETE, str(r)[:100])
check("dopo 1 tentativo + 2 riprove, non di piu'", cerca.chiamate == 3 and r.get("attempts") == 3,
      f"({cerca.chiamate})")
check("Gemini puo' riproporlo piu' tardi (retryable)", r.get("retryable") is True)
check("il testo dell'eccezione non arriva a Gemini", pulito(json.dumps(r, ensure_ascii=False)))
check("ne' all'HUD", all(pulito(x) for x in v.ui.righe) and any("ERR: web_search" in x for x in v.ui.righe),
      str(v.ui.righe[-1:]))
check("il log del server ha il traceback completo, con il dettaglio",
      "Traceback (most recent call last)" in log and SEGRETO in log and "ConnectionError" in log)
check("e l'HUD torna a riposo", v.ui.stati[-1:] == ["LISTENING"], str(v.ui.stati[-3:]))

M.web_search_action = cerca = _Guasto(ValueError(SEGRETO))
r, _ = prova(v, "web_search", {"query": "x"})
check("un errore non recuperabile non si riprova",
      r.get("type") == E.ARGOMENTI and cerca.chiamate == 1 and r.get("retryable") is False, str(r)[:90])

M.web_search_action = cerca = _Guasto(KeyError("campo"))
r, _ = prova(v, "web_search", {"query": "x"})
check("un'eccezione nel codice del tool: internal_error, una volta sola",
      r.get("type") == E.INTERNO and cerca.chiamate == 1)

r, _ = prova(v, "tool_che_non_esiste")
check("un tool inesistente e' un errore, non un risultato",
      r.get("error") is True and r.get("type") == E.INESISTENTE and "result" not in r, str(r)[:90])

_entro_vero = E.RIPROVA_ENTRO_S
E.RIPROVA_ENTRO_S = 0.05
M.web_search_action = cerca = _Guasto(ConnectionError("x"), ConnectionError("x"), dorme=0.1)
r, _ = prova(v, "web_search", {"query": "x"})
E.RIPROVA_ENTRO_S = _entro_vero
check("un tentativo gia' lento non si ripete: il silenzio raddoppierebbe",
      r.get("type") == E.RETE and cerca.chiamate == 1, f"({cerca.chiamate})")

v._tool_annullati = {"annullata"}
M.web_search_action = cerca = _Guasto(ConnectionError("x"), ConnectionError("x"))
r, _ = prova(v, "web_search", {"query": "x"}, i="annullata")
v._tool_annullati = set()
check("una chiamata che Gemini ha annullato non si riprova", cerca.chiamate == 1)

v.ATTESA_TOOL_S = 0.3
M.web_search_action = cerca = _Guasto(dorme=1.0)
r, _ = prova(v, "web_search", {"query": "x"})
del v.ATTESA_TOOL_S
check("il limite di tempo di V.O.I.D.: errore 'timeout', da non richiamare",
      r.get("type") == E.TIMEOUT and r.get("retryable") is False
      and "potrebbe essere ancora in corso" in str(r.get("message")), str(r)[:100])

M.foto_schermo = _Guasto(OSError(SEGRETO))
v.ui = _UI()
r, _ = prova(v, "screen_process", {"angle": "screen"})
check("una cattura dello schermo fallita libera la vista",
      r.get("error") is True and not v._vista_occupata and not v._scansione_attiva and v._vista_in_attesa is None)
check("e l'HUD non resta su SCANNING", v.ui.stati[-1:] == ["LISTENING"], str(v.ui.stati[-3:]))


# ══════════════════════════════════════════════════════════════════════
print("\n3. Le azioni pericolose")
# ══════════════════════════════════════════════════════════════════════
def confermata(nome: str, args: dict) -> tuple[dict, str]:
    """Un'azione irreversibile: prima la domanda, poi il sì a voce, poi la chiamata vera."""
    r, _ = prova(v, nome, args)
    assert "NON L'HO FATTO" in str(r.get("result")), r
    CF.voce_in_arrivo()
    CF.voce_finita()
    CF.concedi("sì", "voce")
    return prova(v, nome, args)


mail = {"action": "send", "to": "a@b.it", "subject": "x", "body": "y"}
M.gmail_control = posta = _Guasto(TimeoutError(SEGRETO), poi="inviata")
r, _ = confermata("gmail", mail)
check("una mail andata in timeout NON si rimanda da sola (potrebbe essere partita)",
      posta.chiamate == 1 and r.get("type") == E.TIMEOUT and r.get("retryable") is False)
check("e a Gemini si dice di non ripeterla senza l'utente", "non ripeterla da solo" in str(r.get("message")))
r, _ = prova(v, "gmail", mail)
check("e se Gemini la richiama, la conferma si richiede da capo",
      posta.chiamate == 1 and "NON L'HO FATTO" in str(r.get("result")))
CF.annulla()

M.gmail_control = posta = _Guasto(TimeoutError("x"), poi="3 mail")
r, _ = prova(v, "gmail", {"action": "inbox"})
check("leggere la posta invece si riprova", posta.chiamate == 2 and r.get("result") == "3 mail")

M.computer_control = tastiera = _Guasto(RuntimeError(SEGRETO))
r, _ = prova(v, "computer_control", {"action": "type", "text": "ciao"})
check("tastiera e mouse: errore isolato, una volta sola",
      tastiera.chiamate == 1 and r.get("type") == E.INTERNO and pulito(json.dumps(r, ensure_ascii=False)))

M.computer_control = tastiera = _Guasto(ConnectionResetError("x"))
r, _ = confermata("computer_control", {"action": "hotkey", "keys": "alt+f4"})
check("chiudere un'app: nemmeno un errore di rete la fa ripetere", tastiera.chiamate == 1)

# La conferma non dipende piu' dalla modalita' autonoma: si chiede sempre.
for autonoma in (True, False):
    v._autonomous_context = autonoma
    M.send_message = messaggio = _Guasto(ConnectionError("x"))
    r, _ = prova(v, "send_message", {"receiver": "Marco", "message_text": "ciao", "platform": "WhatsApp"})
    check(f"un messaggio non parte senza il sì dell'utente ({'in' if autonoma else 'fuori'} modalità autonoma)",
          messaggio.chiamate == 0 and "NON L'HO FATTO" in str(r.get("result")), str(r)[:80])
    CF.annulla()
v._autonomous_context = True
prima = tastiera.chiamate
r, _ = prova(v, "computer_control", {"action": "hotkey", "keys": "alt+f4"})
check("e nemmeno un Alt+F4", tastiera.chiamate == prima and "NON L'HO FATTO" in str(r.get("result")))
v._autonomous_context = False
CF.annulla()


# ══════════════════════════════════════════════════════════════════════
print("\n4. La sessione Live resta viva")
# ══════════════════════════════════════════════════════════════════════


class _Sessione:
    """Manda i messaggi in ordine (un float e' una pausa) e annota cosa riceve."""

    def __init__(self, messaggi: list) -> None:
        self._msg = list(messaggi)
        self.risposte: list[tuple[float, list[T.FunctionResponse]]] = []
        self.letti: list[tuple[float, str]] = []
        self.chiusa = False

    async def receive(self):  # type: ignore[no-untyped-def]
        while self._msg:
            m = self._msg.pop(0)
            if isinstance(m, float):
                await asyncio.sleep(m)
                continue
            sc = m.server_content
            self.letti.append((time.monotonic(),
                               sc.input_transcription.text if sc and sc.input_transcription else "tool_call"))
            yield m
        await asyncio.sleep(3600)

    async def send_tool_response(self, function_responses):  # type: ignore[no-untyped-def]
        self.risposte.append((time.monotonic(), list(function_responses)))

    async def send_realtime_input(self, **_k) -> None:  # type: ignore[no-untyped-def]
        pass

    async def close(self) -> None:
        self.chiusa = True


class _Richiamo:
    last_wake_at = 0.0

    def reset(self) -> None: ...


class _Sentinella:
    def inizio_risposta(self, _t: float) -> None: ...

    def fine_risposta(self) -> None: ...


def void_in_ascolto(sessione: _Sessione) -> Any:
    """Come in test_conversazione_lunga.py, piu' quello che serve ai tool veri."""
    v = void_per_strumenti()
    v.session = sessione
    v._lucchetto_parla = threading.Lock()
    v._sta_parlando = False
    v._sentinella = _Sentinella()
    v._umano = False
    v._richiamo_pronto = threading.Event()
    v._richiamo_pronto.set()
    v._wake = _Richiamo()
    v._armed_until = time.monotonic() + 60
    v._scambio_aperto = True
    v._recupero_fino = 0.0
    v._preroll = M.PreRoll(M.HZ_MICROFONO, block_samples=M.CHUNK_SIZE)
    v._interrotto = False
    v._turno_in_corso = False
    v._attesa_fino = 0.0
    v._domanda_da = 0.0
    v._turno_finito = asyncio.Event()
    v.coda_voce = asyncio.Queue()
    v.coda_verso_gemini = asyncio.Queue(maxsize=200)
    v._ultima_voce_utente = 0.0
    v._dashboard = None
    v._risposta_testo = None
    v._annota = lambda *_a: None
    v._handle_ripresa = None
    v._go_away = False
    v._telefono_attivo = False
    v._mic_ultimo_blocco = 0.0
    return v


def sentito(testo: str) -> T.LiveServerMessage:
    return T.LiveServerMessage(server_content=T.LiveServerContent(
        input_transcription=T.Transcription(text=testo)))


async def _turno_con_guasto() -> dict[str, Any]:
    # Due tool nello stesso turno: il primo si rompe, il secondo no. Poi
    # l'utente dice ancora qualcosa, dopo che l'errore e' gia' partito.
    turno = T.LiveServerMessage(tool_call=T.LiveServerToolCall(function_calls=[
        T.FunctionCall(id="rotto", name="web_search", args={"query": "x"}),
        T.FunctionCall(id="sano", name="system_status", args={}),
    ]))
    sessione = _Sessione([turno, 0.6, sentito("e adesso?"), 0.2, sentito("ci sei ancora?")])
    v = void_in_ascolto(sessione)
    ricevi = asyncio.create_task(v._ricevi())
    await asyncio.sleep(1.2)
    esito = {"sessione": sessione, "ricevi_vivo": not ricevi.done()}
    if ricevi.done() and ricevi.exception() is not None:
        esito["eccezione"] = repr(ricevi.exception())
    ricevi.cancel()
    return esito


M.web_search_action = _Guasto(ValueError(SEGRETO))
M.get_system_status = lambda: "CPU 12%, RAM 40%"
_log = io.StringIO()
with contextlib.redirect_stdout(_log), contextlib.redirect_stderr(_log):
    esito = asyncio.run(_turno_con_guasto())
sessione = esito["sessione"]
check("il ciclo di ricezione non e' caduto", esito["ricevi_vivo"], esito.get("eccezione", ""))
check("la sessione non e' stata chiusa", not sessione.chiusa)
check("send_tool_response e' partita una volta, con le due risposte in ordine",
      len(sessione.risposte) == 1 and [r.id for r in sessione.risposte[0][1]] == ["rotto", "sano"],
      str([[r.id for r in x[1]] for x in sessione.risposte]))
if sessione.risposte:
    rotto, sano = (dict(r.response or {}) for r in sessione.risposte[0][1])
    check("il tool rotto risponde con l'errore strutturato", rotto.get("error") is True
          and rotto.get("type") == E.ARGOMENTI and pulito(json.dumps(rotto, ensure_ascii=False)))
    check("quello sano con il suo risultato", sano.get("result") == "CPU 12%, RAM 40%")
    t_risposta = sessione.risposte[0][0]
    dopo = [t for t, testo in sessione.letti if t > t_risposta]
    check("e dopo l'errore la sessione continua a leggere cosa dice l'utente", len(dopo) == 2,
          f"({len(dopo)} messaggi letti dopo)")


async def _guasto_intorno_al_tool() -> _Sessione:
    # Un guasto che sfugge a _tool_al_sicuro (qui simulato sostituendo
    # _tool_in_corsia): prima il gather perdeva le risposte di tutto il turno.
    sessione = _Sessione([])
    v = void_in_ascolto(sessione)

    async def _in_corsia(fc):  # type: ignore[no-untyped-def]
        if fc.id == "rotto":
            raise RuntimeError(SEGRETO)
        return T.FunctionResponse(id=fc.id, name=fc.name, response={"result": "ok"})
    v._tool_in_corsia = _in_corsia
    await v._rispondi_ai_tool(sessione, [T.FunctionCall(id="rotto", name="web_search", args={}),
                                         T.FunctionCall(id="sano", name="system_status", args={})])
    return sessione


with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    sessione = asyncio.run(_guasto_intorno_al_tool())
risposte = sessione.risposte[0][1] if sessione.risposte else []
check("un guasto fuori dal tool non si porta via le risposte degli altri",
      [r.id for r in risposte] == ["rotto", "sano"]
      and dict(risposte[0].response or {}).get("error") is True
      and dict(risposte[1].response or {}).get("result") == "ok")


async def _dopo_ricollegamento() -> list[str]:
    # Il risultato di un tool finito a connessione cambiata va come testo:
    # un errore strutturato deve arrivare come errore, non come "True".
    v = void_in_ascolto(_Sessione([]))
    detti: list[str] = []

    async def _manda(testo: str, _cosa: str, **_k: Any) -> bool:
        detti.append(testo)
        return True
    v._manda_al_modello = _manda
    fc = T.FunctionCall(id="x", name="web_search", args={"query": "meteo"})
    errore = T.FunctionResponse(id="x", name="web_search", response=E.risposta_di_errore("web_search", E.RETE, 3, {}))
    await v._riferisci_dopo_ricollegamento([fc], [errore])
    return detti


detti = asyncio.run(_dopo_ricollegamento())
check("dopo un ricollegamento l'errore arriva come errore",
      bool(detti) and "ERRORE (network)" in detti[0] and ": True" not in detti[0], str(detti)[:120])


# ══════════════════════════════════════════════════════════════════════
print("\n5. L'HUD vero non cade")
# ══════════════════════════════════════════════════════════════════════
from PySide6.QtCore import QTimer  # noqa: E402

import ui as U  # noqa: E402

jui = U.VoidUI()
app, win = jui._app, jui._win
win.resize(1000, 760)
app.processEvents()

# Come in V.O.I.D.: il tool gira nel thread di asyncio, l'HUD nel principale.
v = void_per_strumenti(ui=jui)
v._armed_until = time.monotonic() + 60
M.web_search_action = cerca = _Guasto(*(ConnectionError(SEGRETO) for _ in range(5)))
fatto: dict[str, Any] = {}
# Si parte da uno stato diverso da quello di riposo, cosi' "e' tornato in
# ascolto" vuol dire che ci e' tornato davvero.
jui.set_state("SPEAKING")
app.processEvents()
stato_prima = win._state


def _nel_thread_di_asyncio() -> None:
    try:
        fatto["risposta"], _ = prova(v, "web_search", {"query": "meteo"})
    except BaseException as e:  # noqa: BLE001 - qui si vuole sapere tutto
        fatto["eccezione"] = e


battiti = [0]
orologio = QTimer()
orologio.timeout.connect(lambda: battiti.__setitem__(0, battiti[0] + 1))
orologio.start(20)
lavoro = threading.Thread(target=_nel_thread_di_asyncio, name="asyncio-finto")
lavoro.start()
fine = time.monotonic() + 15
while lavoro.is_alive() and time.monotonic() < fine:
    app.processEvents()
    time.sleep(0.01)
for _ in range(30):                    # i segnali arrivati alla fine
    app.processEvents()
    time.sleep(0.01)
orologio.stop()

r = fatto.get("risposta", {})
check("il tool fallisce senza eccezioni fuori", "eccezione" not in fatto and r.get("error") is True,
      repr(fatto.get("eccezione", "")))
check("la finestra e' ancora li'", win.isVisible())
check("e Qt ha continuato a girare mentre il tool falliva e riprovava", battiti[0] >= 5, f"({battiti[0]} battiti)")
righe_hud = [testo for testo, _ in win._log._voci]
check("il registro dell'HUD dice cosa e' successo, senza dettagli interni",
      any("ERR: web_search" in x for x in righe_hud) and all(pulito(x) for x in righe_hud),
      str([x for x in righe_hud if "web_search" in x][-2:]))
check("e l'HUD e' tornato in ascolto", stato_prima == "SPEAKING" and win._state == "LISTENING",
      f"({stato_prima} -> {win._state})")

win.close()
app.processEvents()
_RT._registro.chiudi()

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
