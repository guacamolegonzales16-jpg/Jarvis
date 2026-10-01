"""
test_conversazione_lunga.py
----------------------------
"Dopo un po' di domande e risposte V.O.I.D. non mi risponde piu'."

Il 2026-09-22 la causa si e' vista su sessioni vere: la Live API chiude
una connessione ogni ~188 s quando non riceve audio (dodici volte su
dodici), e a ogni connessione nuova V.O.I.D. tornava dormiente con l'HUD
su IN ASCOLTO; la finestra d'ascolto scadeva anche mentre lui preparava la
risposta; una risposta di uno strumento finito dopo il ricollegamento si
buttava; e con la ripresa il contesto cresceva tutto il giorno fino a
finire la quota al minuto, con il server muto per ~43 s. Qui si prova,
senza rete, che ognuna di queste cose non succede piu':

  1. la configurazione: compressione del contesto, trascrizione in italiano,
     uno spegnimento che "grazie" non fa scattare;
  2. la finestra d'ascolto non scade mentre l'utente parla o V.O.I.D. lavora,
     e scade ancora quando non succede niente;
  3. l'HUD dice IN ASCOLTO solo quando il microfono arriva a Gemini;
  4. una connessione nuova non chiude lo scambio aperto;
  5. la voce finisce la frase anche se la connessione si chiude, e non
     resta "sta parlando" per sempre; un'uscita audio rotta si riapre;
  6. Esc su una frase gia' generata non butta la risposta dopo;
  7. il risultato di uno strumento finito dopo il ricollegamento arriva
     alla connessione nuova, come testo;
  8. i messaggi di sottofondo aspettano la connessione invece di sparire;
  9. dopo go_away si chiude in una pausa, non a meta' di una frase;
 10. gli errori di fine connessione si riconoscono, e un Gemini muto si dice;
 11. un microfono che smette di mandare blocchi si riapre;
 12. sotto pythonw le print finiscono in un file;
 13. quello che V.O.I.D. ha detto chiamando uno strumento va nella risposta
     dello strumento, e un annuncio gia' fatto parte muto (SILENT), perche'
     non lo ridica (il 2026-09-24 «Certamente, signore.» due volte di fila,
     e l'avviso di mouse e tastiera a ogni compito).

Uso:
    python test_conversazione_lunga.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Prima di tutto, e prima di importare main: configurazione, ricordi e
# diario in una cartella usa e getta. main legge la configurazione gia'
# all'import (LINGUA_ASCOLTO), e _build_config apre memoria e diario: senza
# questo si aprirebbero quelli veri (e con la memoria la nota nel vault).
import config as _config_vero  # noqa: E402

_PROVE = Path(tempfile.mkdtemp(prefix="void-conversazione-"))
(_PROVE / "config").mkdir()
_config_vero._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
_config_vero._dimentica_cache()

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria_prova.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario_prova.db")

from core import registro_tool as _RT  # noqa: E402

_RT._registro = _RT.RegistroTool(_PROVE / "registro_prova.db")

from google.genai import types as T  # noqa: E402

import core.console as C  # noqa: E402
import main as M  # noqa: E402

C.assicura_utf8()

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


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


class _Richiamo:
    last_wake_at = 0.0

    def reset(self) -> None: ...


class _Sentinella:
    def inizio_risposta(self, _t: float) -> None: ...

    def fine_risposta(self) -> None: ...


def nuovo_void() -> Any:
    """Un VoidLive senza __init__ (che caricherebbe vosk e chiamerebbe Spotify).

    Va costruito dentro il ciclo asyncio che lo usa: le code si legano al
    primo ciclo che le tocca.
    """
    v = M.VoidLive.__new__(M.VoidLive)
    v.ui = _UI()  # type: ignore[assignment]
    v.session = None
    v._speaking_lock = threading.Lock()
    v._is_speaking = False
    v._sentinella = _Sentinella()  # type: ignore[assignment]
    v._scanning_active = False
    v._umano = False
    v._richiamo_pronto = threading.Event()
    v._richiamo_pronto.set()
    v._wake = _Richiamo()  # type: ignore[assignment]
    v._armed_until = 0.0
    v._scambio_aperto = False
    v._recupero_fino = 0.0
    v._preroll = M.PreRoll(M.HZ_MICROFONO, block_samples=M.CHUNK_SIZE)
    v._interrupted = False
    v._turno_in_corso = False
    v._attesa_fino = 0.0
    v._domanda_da = 0.0
    v._turn_done_event = asyncio.Event()
    v.audio_in_queue = asyncio.Queue()
    v.out_queue = asyncio.Queue(maxsize=200)
    v._ascoltato_ora = ""
    v._last_user_speech = 0.0
    v._dashboard = None
    v._risposta_testo = None
    v._pending_vision = None
    v._vision_close_pending = False
    v._vision_cam_active = False
    v._vision_busy = False
    v._vision_last_time = 0.0
    v._tool_in_volo = set()
    v._tool_annullati = set()
    v._annota = lambda *_a: None  # type: ignore[method-assign]
    v._handle_ripresa = None
    v._go_away = False
    v._spegnendo = False
    v._phone_active = False
    v._mic_ultimo_blocco = 0.0
    v._auto_step_count = 0
    v._autonomous_context = False
    return v


class _Sessione:
    """Manda i messaggi in ordine (un float e' una pausa) e annota cosa riceve."""

    def __init__(self, messaggi: list | None = None, rotta: bool = False) -> None:
        self._msg = list(messaggi or [])
        self.rotta = rotta
        self.risposte: list[list[str]] = []
        self.contenuti: list[dict] = []      # la `response` di ogni risposta, in ordine
        self.programmate: list = []          # e il suo scheduling (SILENT: il modello non parla)
        self.testi: list[str] = []
        self.chiusa = False

    async def receive(self):  # type: ignore[no-untyped-def]
        while self._msg:
            m = self._msg.pop(0)
            if isinstance(m, float):
                await asyncio.sleep(m)
                continue
            yield m
        await asyncio.sleep(3600)

    async def send_tool_response(self, function_responses):  # type: ignore[no-untyped-def]
        if self.rotta:
            raise ConnectionError("connessione morta")
        self.risposte.append([r.id for r in function_responses])
        self.contenuti.extend(dict(r.response or {}) for r in function_responses)
        self.programmate.extend(r.scheduling for r in function_responses)

    async def send_realtime_input(self, text: str = "", **_k) -> None:  # type: ignore[no-untyped-def]
        if self.rotta:
            raise ConnectionError("connessione morta")
        self.testi.append(text)

    async def close(self) -> None:
        self.chiusa = True


def voce(tipo: T.VoiceActivityType) -> T.LiveServerMessage:
    return T.LiveServerMessage(voice_activity=T.VoiceActivity(voice_activity_type=tipo))


INIZIO = voce(T.VoiceActivityType.ACTIVITY_START)
FINE = voce(T.VoiceActivityType.ACTIVITY_END)
FINE_TURNO = T.LiveServerMessage(server_content=T.LiveServerContent(turn_complete=True))


def audio(n: int = 1) -> T.LiveServerMessage:
    """n blocchi da 50 ms di voce (2400 byte l'uno, come li taglia _receive_audio)."""
    return T.LiveServerMessage(server_content=T.LiveServerContent(model_turn=T.Content(parts=[
        T.Part(inline_data=T.Blob(data=b"\x10\x00" * 1200 * n, mime_type="audio/pcm;rate=24000"))])))


def detto(testo: str) -> T.LiveServerMessage:
    """La trascrizione di quello che V.O.I.D. sta dicendo."""
    return T.LiveServerMessage(server_content=T.LiveServerContent(
        output_transcription=T.Transcription(text=testo)))


def chiamata(i: str, nome: str = "system_status") -> T.LiveServerMessage:
    return T.LiveServerMessage(tool_call=T.LiveServerToolCall(
        function_calls=[T.FunctionCall(id=i, name=nome, args={})]))


def chiamata_e_fine(i: str, nome: str = "system_status") -> T.LiveServerMessage:
    """La chiamata e la fine del turno nello stesso messaggio (vedi la 13)."""
    return T.LiveServerMessage(
        tool_call=T.LiveServerToolCall(function_calls=[T.FunctionCall(id=i, name=nome, args={})]),
        server_content=T.LiveServerContent(turn_complete=True))


async def _per(coro, secondi: float) -> None:  # type: ignore[no-untyped-def]
    try:
        await asyncio.wait_for(coro, timeout=secondi)
    except TimeoutError:
        pass


# ══════════════════════════════════════════════════════════════════════
print("\n1. Configurazione della sessione")
# ══════════════════════════════════════════════════════════════════════


class _PonteFinto:
    declarations: list = []
    tool_names: set = set()


vc = M.VoidLive.__new__(M.VoidLive)
vc._handle_ripresa = None
vc._vocab_cache = ""
vc._memory_bridge = _PonteFinto()  # type: ignore[assignment]
cfg = M.VoidLive._build_config(vc)
comp = cfg.context_window_compression
check("la compressione del contesto e' accesa",
      comp is not None and comp.sliding_window is not None)
check("con il tetto e l'obiettivo scelti, e l'obiettivo sotto il tetto",
      comp is not None and comp.trigger_tokens == M.CONTESTO_MASSIMO_TOKEN
      and comp.sliding_window is not None and comp.sliding_window.target_tokens == M.CONTESTO_DOPO_TOKEN
      and M.CONTESTO_DOPO_TOKEN < M.CONTESTO_MASSIMO_TOKEN,
      f"({M.CONTESTO_MASSIMO_TOKEN} -> {M.CONTESTO_DOPO_TOKEN})")
check("il tetto sta sopra il prompt da solo (18 000 gettoni misurati), con margine",
      M.CONTESTO_DOPO_TOKEN >= 25_000)
trascr = cfg.input_audio_transcription
check("la trascrizione e' in italiano, non a indovinare",
      trascr is not None and trascr.language_codes == ["it-IT"], str(trascr))
check("la ripresa della sessione c'e' ancora", cfg.session_resumption is not None)

_config_vero.salva_impostazioni({"lingua_ascolto": ""})
check("lingua_ascolto vuota torna al riconoscimento automatico", M._lingua_ascolto() == [])
_config_vero.salva_impostazioni({"lingua_ascolto": "en-US"})
check("e si puo' cambiare lingua", M._lingua_ascolto() == ["en-US"])
_config_vero.salva_impostazioni({"lingua_ascolto": "it-IT"})

spegni = next(d for d in M.TOOL_DECLARATIONS if d["name"] == "shutdown_void")
desc = str(spegni["description"]).lower()
check("spegnersi solo se lo si chiede esplicitamente", "only" in desc and "explicitly" in desc)
check("e 'grazie' non e' una richiesta di spegnimento",
      "'grazie'" in desc and "'no grazie'" in desc and "not a shutdown request" in desc)
check("dire addio non basta piu'", "say goodbye" not in desc)


# ══════════════════════════════════════════════════════════════════════
print("\n2. La finestra d'ascolto non scade mentre V.O.I.D. lavora")
# ══════════════════════════════════════════════════════════════════════
_finestra_vera = M.LISTEN_WINDOW_S
M.LISTEN_WINDOW_S = 0.3


async def _scambio_con_strumento() -> dict[str, bool]:
    v = nuovo_void()
    v._scambio_aperto = True
    v._armed_until = time.monotonic() + 0.3          # la finestra scade fra 0,3 s
    # L'utente parla per mezzo secondo, poi Gemini chiama uno strumento che
    # lavora un secondo, e solo allora risponde.
    v.session = _Sessione([INIZIO, 0.5, FINE, 0.4, chiamata("t1"), 1.5, FINE_TURNO])

    async def _strumento(fc):  # type: ignore[no-untyped-def]
        await asyncio.sleep(1.0)
        return T.FunctionResponse(id=fc.id, name=fc.name, response={"result": "fatto"})
    v._tool_in_corsia = _strumento  # type: ignore[method-assign]

    esito: dict[str, bool] = {}
    ricevi = asyncio.create_task(v._receive_audio())
    guarda = asyncio.create_task(v._watch_listen_window())
    await asyncio.sleep(2.2)                             # strumento finito, risposta non ancora
    esito["aperto_mentre_lavora"] = v._scambio_aperto and v._armed_until > 0
    await asyncio.sleep(0.4)                             # turn_complete arrivato
    esito["turno_chiude_l_attesa"] = v._attesa_fino == 0.0
    v._riapri_dopo_risposta()                            # come a fine frase, da _play_audio
    await asyncio.sleep(1.0)
    esito["poi_scade_come_sempre"] = not v._scambio_aperto and v.ui.stati[-1:] == ["DORMANT"]
    ricevi.cancel()
    guarda.cancel()
    return esito

e = asyncio.run(_scambio_con_strumento())
check("la finestra non scade mentre l'utente parla e lo strumento lavora",
      e["aperto_mentre_lavora"], "(finestra da 0,3 s, risposta dopo 2,6 s)")
check("il turn_complete chiude l'attesa", e["turno_chiude_l_attesa"])
check("dopo la risposta la finestra scade come prima", e["poi_scade_come_sempre"])


async def _turno_chiuso_sul_tool() -> dict[str, bool]:
    """gemini-3.8-live: tool_call, turn_complete SUBITO, e la voce in un turno nuovo.

    Con 3.1 il turno restava aperto fino alla risposta. Con 3.8 (misurato il
    2026-09-23) il turn_complete arriva un attimo dopo la tool_call, prima
    che lo strumento finisca: preso per buono, _play_audio decideva che
    V.O.I.D. aveva finito di parlare e la finestra scadeva a strumento in
    corso.
    """
    v = nuovo_void()
    v._scambio_aperto = True
    v._armed_until = time.monotonic() + 0.3
    v.session = _Sessione([INIZIO, 0.3, FINE, 0.2, chiamata("t1"), FINE_TURNO, 1.5, audio(2), FINE_TURNO])

    async def _strumento(fc):  # type: ignore[no-untyped-def]
        await asyncio.sleep(1.0)
        return T.FunctionResponse(id=fc.id, name=fc.name, response={"result": "fatto"})
    v._tool_in_corsia = _strumento  # type: ignore[method-assign]

    esito: dict[str, bool] = {}
    ricevi = asyncio.create_task(v._receive_audio())
    guarda = asyncio.create_task(v._watch_listen_window())
    await asyncio.sleep(0.9)                  # turno chiuso sulla tool_call, strumento al lavoro
    esito["voce_non_finita"] = not v._turn_done_event.is_set()
    esito["turno_aperto"] = v._turno_in_corso and v._attesa_fino > time.monotonic()
    await asyncio.sleep(0.8)                  # la finestra da 0,3 s e' passata da un pezzo
    esito["finestra_aperta"] = v._scambio_aperto
    await asyncio.sleep(1.0)                  # voce e secondo turn_complete arrivati
    esito["fine_vera"] = (v._turn_done_event.is_set() and v._attesa_fino == 0.0
                          and not v._turno_in_corso and v.session.risposte == [["t1"]])
    ricevi.cancel()
    guarda.cancel()
    return esito


async def _turno_chiuso_e(annullato: bool) -> bool:
    """Il turn_complete chiude il turno se lo strumento e' annullato, o se dopo ha parlato."""
    v = nuovo_void()
    v._scambio_aperto = True
    v._armed_until = time.monotonic() + 5
    dopo = ([T.LiveServerMessage(tool_call_cancellation=T.LiveServerToolCallCancellation(ids=["t2"]))]
            if annullato else [audio(1)])
    v.session = _Sessione([chiamata("t2"), *dopo, FINE_TURNO])

    async def _strumento(fc):  # type: ignore[no-untyped-def]
        await asyncio.sleep(2.0)
        return T.FunctionResponse(id=fc.id, name=fc.name, response={"result": "fatto"})
    v._tool_in_corsia = _strumento  # type: ignore[method-assign]
    ricevi = asyncio.create_task(v._receive_audio())
    await asyncio.sleep(0.3)
    chiuso = v._turn_done_event.is_set() and not v._turno_in_corso
    ricevi.cancel()
    return chiuso


e = asyncio.run(_turno_chiuso_sul_tool())
check("3.8: un turn_complete subito dopo la tool_call non fa finire la risposta",
      e["voce_non_finita"] and e["turno_aperto"])
check("e la finestra non scade mentre lo strumento lavora", e["finestra_aperta"])
check("il turno si chiude con la risposta vera, a strumento finito", e["fine_vera"])
check("uno strumento annullato non tiene aperto il turno", asyncio.run(_turno_chiuso_e(annullato=True)))
check("e nemmeno uno dopo cui Gemini ha gia' parlato", asyncio.run(_turno_chiuso_e(annullato=False)))


async def _niente() -> bool:
    v = nuovo_void()
    v._scambio_aperto = True
    v._armed_until = time.monotonic() + 0.3
    guarda = asyncio.create_task(v._watch_listen_window())
    await asyncio.sleep(1.0)
    guarda.cancel()
    return not v._scambio_aperto

check("quando non succede niente la finestra scade in tempo", asyncio.run(_niente()))


async def _televisione() -> bool:
    """Gemini sente "qualcuno" parlare e non finisce mai: la TV accesa."""
    v = nuovo_void()
    v.ATTESA_PARLATO_S = 0.6
    v._scambio_aperto = True
    v._armed_until = time.monotonic() + 0.3
    v.session = _Sessione([INIZIO])
    ricevi = asyncio.create_task(v._receive_audio())
    guarda = asyncio.create_task(v._watch_listen_window())
    await asyncio.sleep(1.5)
    ricevi.cancel()
    guarda.cancel()
    return not v._scambio_aperto

check("una voce che non finisce mai non tiene aperto per sempre", asyncio.run(_televisione()))
M.LISTEN_WINDOW_S = _finestra_vera


# ══════════════════════════════════════════════════════════════════════
print("\n3. L'HUD dice IN ASCOLTO solo quando ascolta")
# ══════════════════════════════════════════════════════════════════════


async def _stati() -> dict[str, str]:
    v = nuovo_void()
    esiti: dict[str, str] = {}
    v._is_speaking = True
    v.set_speaking(False)
    esiti["dormiente"] = v.ui.stati[-1]
    v._armed_until = time.monotonic() + 5
    v.set_speaking(False)
    esiti["sveglio"] = v.ui.stati[-1]
    v._armed_until = 0.0
    v._wake = None
    v.set_speaking(False)
    esiti["senza_richiamo"] = v.ui.stati[-1]
    v._wake = _Richiamo()  # type: ignore[assignment]
    v._richiamo_pronto.clear()
    v.set_speaking(False)
    esiti["richiamo_in_caricamento"] = v.ui.stati[-1]
    return esiti

s = asyncio.run(_stati())
check("finita una frase da dormiente, l'HUD dice DORMIENTE", s["dormiente"] == "DORMANT", s["dormiente"])
check("dentro uno scambio dice IN ASCOLTO", s["sveglio"] == "LISTENING", s["sveglio"])
check("senza richiamo (sempre in ascolto) dice IN ASCOLTO", s["senza_richiamo"] == "LISTENING")
check("col richiamo ancora in caricamento dice DORMIENTE", s["richiamo_in_caricamento"] == "DORMANT")


# ══════════════════════════════════════════════════════════════════════
print("\n4. Una connessione nuova non chiude lo scambio aperto")
# ══════════════════════════════════════════════════════════════════════


async def _connessioni() -> dict[str, object]:
    esiti: dict[str, object] = {}
    v = nuovo_void()
    v._scambio_aperto = True
    v._armed_until = time.monotonic() + 0.1              # stava per scadere
    v._interrupted = True
    v._apri_connessione(ripresa=True, silenziosa=True)
    esiti["ascolta"] = v._is_armed()
    esiti["finestra"] = v._armed_until - time.monotonic()
    esiti["stato"] = v.ui.stati[-1]
    esiti["zitto"] = not any("online" in r for r in v.ui.righe)
    esiti["interruzione_azzerata"] = v._interrupted is False

    w = nuovo_void()
    w._armed_until = time.monotonic() + 3                 # non in uno scambio
    w._apri_connessione(ripresa=False, silenziosa=False)
    esiti["dorme"] = not w._is_armed()
    esiti["stato_dorme"] = w.ui.stati[-1]
    esiti["online_detto"] = any("online" in r for r in w.ui.righe)

    p = nuovo_void()
    p._is_speaking = True
    p._apri_connessione(ripresa=True, silenziosa=True)
    esiti["parla_resta"] = p.ui.stati == []

    # Online: quello che run() aveva rimandato (indice, dashboard, client
    # della memoria) riceve il via.
    r = nuovo_void()
    r._prima_connessione = asyncio.Event()
    r._memoria_via = threading.Event()
    r._apri_connessione(ripresa=False, silenziosa=False)
    esiti["via_rimandati"] = r._prima_connessione.is_set() and r._memoria_via.is_set()
    return esiti

c = asyncio.run(_connessioni())
check("uno scambio aperto resta aperto dopo il ricollegamento", c["ascolta"] is True)
check("con una finestra intera davanti", float(c["finestra"]) > M.LISTEN_WINDOW_S - 0.1,  # type: ignore[arg-type]
      f"({float(c['finestra']):.1f} s)")  # type: ignore[arg-type]
check("e l'HUD lo dice", c["stato"] == "LISTENING", str(c["stato"]))
check("un ricollegamento normale non scrive 'online' nell'HUD", c["zitto"] is True)
check("un'interruzione della connessione di prima non passa a quella nuova", c["interruzione_azzerata"] is True)
check("fuori da uno scambio resta dormiente", c["dorme"] is True)
check("e l'HUD dice DORMIENTE, non IN ASCOLTO", c["stato_dorme"] == "DORMANT", str(c["stato_dorme"]))
check("dopo un guasto 'online' si dice ancora", c["online_detto"] is True)
check("se sta finendo una frase, l'HUD resta su SPEAKING", c["parla_resta"] is True)
check("connessa, parte quello che l'avvio aveva rimandato", c["via_rimandati"] is True)


# ══════════════════════════════════════════════════════════════════════
print("\n5. La voce sopravvive alla connessione")
# ══════════════════════════════════════════════════════════════════════


class _Uscita:
    aperte = 0
    scritti: list[bytes] = []
    rompi_una_volta = False

    def __init__(self, **_k) -> None:  # type: ignore[no-untyped-def]
        type(self).aperte += 1

    def start(self) -> None: ...

    def write(self, b: bytes) -> None:
        if type(self).rompi_una_volta:
            type(self).rompi_una_volta = False
            raise OSError("cuffia staccata")
        type(self).scritti.append(b)
        time.sleep(0.005)

    def stop(self) -> None: ...

    def close(self) -> None: ...


_uscita_vera = M.sd.RawOutputStream
M.sd.RawOutputStream = _Uscita  # type: ignore[assignment,misc]


async def _voce_attraverso_la_chiusura() -> dict[str, object]:
    v = nuovo_void()
    v._uscita_audio = ThreadPoolExecutor(max_workers=1)
    v._send_voice_envelope = lambda _c: None  # type: ignore[method-assign]
    riaperture: list[float] = []
    v._riapri_dopo_risposta = lambda: riaperture.append(time.monotonic())  # type: ignore[method-assign]
    for _ in range(5):
        v.audio_in_queue.put_nowait(b"\x10\x00" * 1200)
    suona = asyncio.create_task(v._play_audio())
    await asyncio.sleep(0.02)
    v._chiudi_connessione()          # la connessione muore a meta' frase
    await asyncio.sleep(0.6)
    esiti: dict[str, object] = {
        "scritti": len(_Uscita.scritti),
        "non_parla": v._is_speaking is False,
        "riaperto": bool(riaperture),
    }
    # La connessione nuova manda la sua risposta: la stessa voce la dice.
    v.audio_in_queue.put_nowait(b"\x20\x00" * 1200)
    v._turn_done_event.set()
    await asyncio.sleep(0.4)
    esiti["dopo"] = len(_Uscita.scritti)
    esiti["viva"] = not suona.done()
    # Una cuffia staccata: l'uscita si riapre e la voce continua.
    _Uscita.rompi_una_volta = True
    v.audio_in_queue.put_nowait(b"\x30\x00" * 1200)
    v.audio_in_queue.put_nowait(b"\x40\x00" * 1200)
    await asyncio.sleep(1.6)
    esiti["aperte"] = _Uscita.aperte
    esiti["dopo_guasto"] = _Uscita.scritti[-1:] == [b"\x40\x00" * 1200]
    suona.cancel()
    v._uscita_audio.shutdown(wait=False)
    return esiti

try:
    p = asyncio.run(_voce_attraverso_la_chiusura())
finally:
    M.sd.RawOutputStream = _uscita_vera  # type: ignore[assignment,misc]
check("la frase gia' arrivata si dice fino in fondo", p["scritti"] == 5, str(p["scritti"]))
check("e poi V.O.I.D. non resta 'sta parlando' (col microfono chiuso)", p["non_parla"] is True)
check("e la finestra si riapre come a fine frase", p["riaperto"] is True)
check("la stessa voce dice la risposta della connessione nuova", p["dopo"] == 6 and p["viva"] is True)
check("un'uscita audio rotta si riapre", p["aperte"] == 2, str(p["aperte"]))
check("e la voce riprende", p["dopo_guasto"] is True)


async def _chiusura_a_meta_turno() -> tuple[bool, bool]:
    """Gemini si era fermato a meta' turno (coda vuota, nessun turn_complete)."""
    v = nuovo_void()
    v._uscita_audio = ThreadPoolExecutor(max_workers=1)
    v._send_voice_envelope = lambda _c: None  # type: ignore[method-assign]
    v._riapri_dopo_risposta = lambda: None  # type: ignore[method-assign]
    suona = asyncio.create_task(v._play_audio())
    v.audio_in_queue.put_nowait(b"\x10\x00" * 1200)
    await asyncio.sleep(0.4)
    prima = v._is_speaking          # senza turn_complete resta alzato: e' giusto
    v._chiudi_connessione()
    await asyncio.sleep(0.4)
    suona.cancel()
    v._uscita_audio.shutdown(wait=False)
    return prima, v._is_speaking

M.sd.RawOutputStream = _Uscita  # type: ignore[assignment,misc]
try:
    prima, dopo = asyncio.run(_chiusura_a_meta_turno())
finally:
    M.sd.RawOutputStream = _uscita_vera  # type: ignore[assignment,misc]
check("una connessione chiusa a meta' turno non lascia V.O.I.D. 'sta parlando'",
      prima is True and dopo is False, f"(prima {prima}, dopo {dopo})")


async def _chiusura_a_riposo() -> list[str]:
    v = nuovo_void()
    v._chiudi_connessione()
    return v.ui.stati

check("a riposo la chiusura rimette l'HUD com'e' davvero", asyncio.run(_chiusura_a_riposo()) == ["DORMANT"])


# ══════════════════════════════════════════════════════════════════════
print("\n6. Esc su una frase gia' generata non butta la risposta dopo")
# ══════════════════════════════════════════════════════════════════════


async def _esc(durante: bool) -> tuple[int, bool]:
    v = nuovo_void()
    if durante:
        # Esc mentre Gemini sta ancora mandando: il resto si scarta, fino
        # al turn_complete; la risposta dopo si sente.
        v.session = _Sessione([audio(), 0.3, audio(), 0.1, FINE_TURNO, 0.2, audio(2), FINE_TURNO])
        ricevi = asyncio.create_task(v._receive_audio())
        await asyncio.sleep(0.1)
    else:
        # Frase tutta arrivata (turn_complete), ancora in coda: Esc.
        v.session = _Sessione([audio(3), FINE_TURNO, 0.3, audio(2), FINE_TURNO])
        ricevi = asyncio.create_task(v._receive_audio())
        await asyncio.sleep(0.1)
    v.interrupt()
    await asyncio.sleep(0.7)
    ricevi.cancel()
    return v.audio_in_queue.qsize(), v._interrupted

n, bandiera = asyncio.run(_esc(durante=False))
check("Esc a turno chiuso: la risposta dopo arriva intera", n == 2 and not bandiera, f"({n} blocchi)")
n, bandiera = asyncio.run(_esc(durante=True))
check("Esc a turno aperto: il resto si scarta, la risposta dopo si sente", n == 2 and not bandiera,
      f"({n} blocchi)")


# ══════════════════════════════════════════════════════════════════════
print("\n7. Uno strumento finito dopo il ricollegamento")
# ══════════════════════════════════════════════════════════════════════
METEO = T.FunctionCall(id="m1", name="weather_report", args={"city": "Roma"})


async def _strumento_lento(fc):  # type: ignore[no-untyped-def]
    await asyncio.sleep(0.2)
    if fc.name == "save_memory":
        return T.FunctionResponse(id=fc.id, name=fc.name, response={"result": "ok", "silent": True})
    return T.FunctionResponse(id=fc.id, name=fc.name, response={"result": "Roma: 23 gradi, sereno"})


async def _dopo_il_cambio() -> tuple[_Sessione, _Sessione]:
    v = nuovo_void()
    vecchia, nuova = _Sessione(), _Sessione()
    v.session = vecchia
    v._tool_in_corsia = _strumento_lento  # type: ignore[method-assign]
    lavoro = asyncio.create_task(v._rispondi_ai_tool(vecchia, [METEO]))
    await asyncio.sleep(0.05)
    v.session = None                 # la connessione si sta riaprendo
    await asyncio.sleep(0.4)
    v.session = nuova
    await lavoro
    return vecchia, nuova

vecchia, nuova = asyncio.run(_dopo_il_cambio())
check("alla connessione vecchia non si risponde", vecchia.risposte == [])
check("la connessione nuova riceve il risultato, come testo [RISULTATO]",
      len(nuova.testi) == 1 and nuova.testi[0].startswith("[RISULTATO]"), str(nuova.testi)[:120])
check("con lo strumento, la richiesta e l'esito",
      bool(nuova.testi) and "weather_report" in nuova.testi[0] and "Roma" in nuova.testi[0]
      and "23 gradi" in nuova.testi[0])


async def _connessione_morta() -> _Sessione:
    v = nuovo_void()
    morente, nuova = _Sessione(rotta=True), _Sessione()
    v.session = morente
    v._tool_in_corsia = _strumento_lento  # type: ignore[method-assign]
    lavoro = asyncio.create_task(v._rispondi_ai_tool(morente, [METEO]))
    await asyncio.sleep(0.5)
    v.session = nuova
    await lavoro
    return nuova

nuova = asyncio.run(_connessione_morta())
check("se la risposta non parte, va alla connessione dopo",
      len(nuova.testi) == 1 and "23 gradi" in nuova.testi[0], str(nuova.testi)[:120])


async def _silenziosa() -> _Sessione:
    v = nuovo_void()
    nuova = _Sessione()
    v.session = _Sessione()
    v._tool_in_corsia = _strumento_lento  # type: ignore[method-assign]
    lavoro = asyncio.create_task(v._rispondi_ai_tool(v.session, [
        T.FunctionCall(id="s1", name="save_memory", args={"key": "k", "value": "v"})]))
    await asyncio.sleep(0.05)
    v.session = nuova
    await lavoro
    return nuova

check("un salvataggio silenzioso non diventa un messaggio", asyncio.run(_silenziosa()).testi == [])


# ══════════════════════════════════════════════════════════════════════
print("\n8. I messaggi di sottofondo aspettano la connessione")
# ══════════════════════════════════════════════════════════════════════


async def _messaggi() -> dict[str, object]:
    esiti: dict[str, object] = {}
    v = nuovo_void()
    arriva = _Sessione()

    async def _dopo() -> None:
        await asyncio.sleep(0.3)
        v.session = arriva
    asyncio.get_running_loop().create_task(_dopo())
    esiti["consegnato"] = await v._manda_al_modello("[COMPITI] fatti", "compiti", attesa_s=2.0)
    esiti["testi"] = list(arriva.testi)

    w = nuovo_void()
    t0 = time.monotonic()
    esiti["perso"] = await w._manda_al_modello("[TIMER] suona", "timer", attesa_s=0.3)
    esiti["attesa"] = time.monotonic() - t0
    return esiti

m = asyncio.run(_messaggi())
check("un risultato a connessione in cambio arriva a quella nuova",
      m["consegnato"] is True and m["testi"] == ["[COMPITI] fatti"], str(m["testi"]))
check("senza connessione per troppo tempo si rinuncia, dicendolo",
      m["perso"] is False and float(m["attesa"]) < 1.0)  # type: ignore[arg-type]

righe_main = Path(M.__file__).read_text(encoding="utf-8").splitlines()
for etichetta in ("[COMPITI]", "[STUDIO]", "[RIASSUNTO]", "[ANALITICHE]", "[TIMER]"):
    i = next((k for k, r in enumerate(righe_main) if f'f"{etichetta}' in r), -1)
    # La chiamata puo' stare sulla riga del messaggio o su quella sopra.
    intorno = " ".join(righe_main[max(0, i - 1):i + 1]) if i >= 0 else ""
    check(f"{etichetta} passa da _manda_al_modello", "_manda_al_modello" in intorno)


# ══════════════════════════════════════════════════════════════════════
print("\n9. Dopo go_away si chiude in una pausa")
# ══════════════════════════════════════════════════════════════════════
check("'50s' sono 50 secondi", M._secondi("50s") == 50.0)
check("'1.5s' sono 1,5 secondi", M._secondi("1.5s") == 1.5)
check("una durata che non si legge vale 30 secondi", M._secondi(None) == 30.0 and M._secondi("?") == 30.0)


async def _go_away() -> dict[str, bool]:
    esiti: dict[str, bool] = {}
    v = nuovo_void()
    s = _Sessione()
    v.session = s
    v._is_speaking = True
    chiudi = asyncio.create_task(v._chiudi_quando_libero(s, 30.0))
    await asyncio.sleep(0.4)
    esiti["aspetta_la_frase"] = not s.chiusa
    v._is_speaking = False
    await asyncio.sleep(0.4)
    esiti["chiude_in_pausa"] = s.chiusa
    await chiudi

    w = nuovo_void()
    s2 = _Sessione()
    w.session = s2
    w._is_speaking = True                         # non smette mai
    t0 = time.monotonic()
    await w._chiudi_quando_libero(s2, w.MARGINE_GO_AWAY_S + 0.3)
    esiti["alla_scadenza_comunque"] = s2.chiusa and time.monotonic() - t0 < 1.0

    x = nuovo_void()
    s3 = _Sessione()
    x.session = _Sessione()                       # e' gia' un'altra
    await x._chiudi_quando_libero(s3, 1.0)
    esiti["non_chiude_quella_nuova"] = not s3.chiusa and not x.session.chiusa  # type: ignore[union-attr]
    return esiti

g = asyncio.run(_go_away())
check("non chiude a meta' di una frase", g["aspetta_la_frase"])
check("chiude appena V.O.I.D. ha finito", g["chiude_in_pausa"])
check("e comunque prima che chiuda il server", g["alla_scadenza_comunque"])
check("una connessione gia' sostituita non si tocca", g["non_chiude_quella_nuova"])


async def _rinnovo(sveglio: bool, parla: bool) -> tuple[bool, bool]:
    """Nessun audio da RINNOVO_A_RIPOSO_S: la si rinnova, ma solo a riposo."""
    v = nuovo_void()
    v.RINNOVO_A_RIPOSO_S = 0.3
    v._ultimo_audio_inviato = time.monotonic()
    v._armed_until = time.monotonic() + 30 if sveglio else 0.0
    v._is_speaking = parla
    s = _Sessione()
    v.session = s
    rinnova = asyncio.create_task(v._rinnova_a_riposo(s))
    await asyncio.sleep(1.6)
    rinnova.cancel()
    return s.chiusa, v._go_away

chiusa, voluta = asyncio.run(_rinnovo(sveglio=False, parla=False))
check("da dormiente e ferma, la connessione si rinnova prima che la chiuda il server", chiusa)
check("e conta come fine voluta: si riapre subito, in silenzio", voluta)
check("dentro uno scambio non si rinnova", not asyncio.run(_rinnovo(sveglio=True, parla=False))[0])
check("mentre V.O.I.D. parla non si rinnova", not asyncio.run(_rinnovo(sveglio=False, parla=True))[0])


# ══════════════════════════════════════════════════════════════════════
print("\n10. Fine connessione, quota, e un Gemini che tace")
# ══════════════════════════════════════════════════════════════════════
visti = [
    "ConnectionClosedError: received 1008 (policy violation) The operation was aborted.; "
    "then sent 1008 (policy violation) The operation was aborted.",
    "APIError: 1008 None. The operation was aborted.",
    "APIError: 1008 None. Connection aborted because the client failed to close the connection "
    "after receiving a GoAway signal",
    "APIError: 1000 None. ",
]
check("le chiusure di fine vita misurate si riconoscono tutte", all(M._chiusura_normale(t) for t in visti))
quota = "APIError: 1011 None. You exceeded your current quota, please check your plan and billing details."
check("la quota finita si riconosce", M._quota_finita(quota))
check("e non passa per una fine normale", not M._chiusura_normale(quota))
check("un guasto vero non passa per una fine normale",
      not M._chiusura_normale("APIError: 1007 API key not valid"))
gruppo = BaseExceptionGroup("unhandled errors in a TaskGroup", [ValueError("uno"), KeyError("due")])
testo = M._testo_errore(gruppo)
check("dentro un gruppo del TaskGroup si legge l'errore vero",
      "ValueError: uno" in testo and "KeyError" in testo and "TaskGroup" not in testo, testo)


async def _tace() -> dict[str, object]:
    v = nuovo_void()
    v.SILENZIO_SOSPETTO_S = 0.4
    v.session = _Sessione([FINE])            # l'utente ha finito, e poi niente
    ricevi = asyncio.create_task(v._receive_audio())
    guarda = asyncio.create_task(v._watch_listen_window())
    await asyncio.sleep(1.4)
    righe = [r for r in v.ui.righe if "non risponde" in r]

    w = nuovo_void()
    w.SILENZIO_SOSPETTO_S = 0.4
    w.session = _Sessione([FINE, 0.1, audio(), FINE_TURNO])
    ricevi2 = asyncio.create_task(w._receive_audio())
    guarda2 = asyncio.create_task(w._watch_listen_window())
    await asyncio.sleep(1.4)
    for t in (ricevi, guarda, ricevi2, guarda2):
        t.cancel()
    return {"avvisi": len(righe), "falsi": [r for r in w.ui.righe if "non risponde" in r]}

t = asyncio.run(_tace())
check("se Gemini tace dopo una domanda, l'HUD lo dice (una volta)", t["avvisi"] == 1, str(t["avvisi"]))
check("se risponde, non si dice niente", t["falsi"] == [])


# ══════════════════════════════════════════════════════════════════════
print("\n11. Il microfono che smette di mandare blocchi si riapre")
# ══════════════════════════════════════════════════════════════════════


class _Mic:
    aperture = 0
    vivo = False
    rotto = False

    def __init__(self, callback=None, **_k) -> None:  # type: ignore[no-untyped-def]
        type(self).aperture += 1
        if type(self).rotto:
            raise OSError("nessun dispositivo")
        self._cb: Any = callback
        self._basta = threading.Event()

    def __enter__(self):  # type: ignore[no-untyped-def]
        if type(self).vivo:
            threading.Thread(target=self._scorri, daemon=True).start()
        return self

    def _scorri(self) -> None:
        import numpy as np
        blocco = np.zeros((512, 1), dtype=np.int16)
        while not self._basta.is_set():
            self._cb(blocco, 512, None, None)
            time.sleep(0.032)

    def __exit__(self, *_a) -> bool:  # type: ignore[no-untyped-def]
        self._basta.set()
        return False


_mic_vero = M.sd.InputStream
M.sd.InputStream = _Mic  # type: ignore[assignment,misc]


async def _microfono(vivo: bool, rotto: bool, secondi: float) -> int:
    _Mic.aperture, _Mic.vivo, _Mic.rotto = 0, vivo, rotto
    v = nuovo_void()
    v.MIC_MUTO_S = 0.3
    v.ui.muted = True              # i blocchi arrivano e si scartano: conta solo che arrivino
    ascolta = asyncio.create_task(v._listen_audio())
    await asyncio.sleep(secondi)
    ascolta.cancel()
    await asyncio.sleep(0.05)
    return _Mic.aperture

try:
    muto = asyncio.run(_microfono(vivo=False, rotto=False, secondi=2.2))
    vivo = asyncio.run(_microfono(vivo=True, rotto=False, secondi=1.5))
    rotto = asyncio.run(_microfono(vivo=False, rotto=True, secondi=1.5))
finally:
    M.sd.InputStream = _mic_vero  # type: ignore[assignment,misc]
check("un microfono che non manda niente si riapre", muto >= 2, f"({muto} aperture)")
check("uno che funziona si apre una volta sola", vivo == 1, f"({vivo} aperture)")
check("uno che non si apre si riprova, invece di arrendersi per sempre", rotto >= 2, f"({rotto} aperture)")


# ══════════════════════════════════════════════════════════════════════
print("\n12. Sotto pythonw le print vanno in un file")
# ══════════════════════════════════════════════════════════════════════
registro = _PROVE / "logs" / "void.log"
check("con una console vera non si apre nessun file",
      C.registro_se_senza_console(registro) is None and not registro.exists())

_out, _err = sys.stdout, sys.stderr
sys.stdout = None  # type: ignore[assignment]
sys.stderr = None  # type: ignore[assignment]
try:
    aperto = C.registro_se_senza_console(registro)
    print("[VOID] riga di prova")
    print("errore di prova", file=sys.stderr)
    finto: Any = sys.stdout
finally:
    sys.stdout, sys.stderr = _out, _err
finto.close()
contenuto = registro.read_text(encoding="utf-8")
check("senza console le print finiscono nel registro",
      aperto == registro and "riga di prova" in contenuto and "errore di prova" in contenuto)

registro.write_text("x" * (C.REGISTRO_MASSIMO_BYTE + 10), encoding="utf-8")
sys.stdout = None  # type: ignore[assignment]
try:
    C.registro_se_senza_console(registro)
    finto = sys.stdout
finally:
    sys.stdout = _out
finto.close()
vecchio = registro.with_name("void.log.1")
check("un registro troppo grande passa a .1 e si ricomincia",
      vecchio.exists() and registro.stat().st_size < 1000, f"({registro.stat().st_size} byte)")


# ══════════════════════════════════════════════════════════════════════
print("\n13. Detto una volta sola")
# ══════════════════════════════════════════════════════════════════════
# gemini-3.8-live dice una frase, chiama lo strumento e chiude il turno; alla
# risposta ne apre uno nuovo e ridiceva la stessa frase. La risposta dello
# strumento adesso porta quello che l'utente ha gia' sentito.


async def _detto_e_chiamato(messaggi: list, lento: float = 0.05,
                            risultato: dict | None = None) -> tuple[Any, _Sessione]:
    v = nuovo_void()
    v._scambio_aperto = True
    v._armed_until = time.monotonic() + 5
    sessione = v.session = _Sessione(messaggi)

    async def _strumento(fc):  # type: ignore[no-untyped-def]
        await asyncio.sleep(lento)
        return T.FunctionResponse(id=fc.id, name=fc.name,
                                  response=dict(risultato or {"result": "Modalita' umana attiva."}))
    v._tool_in_corsia = _strumento  # type: ignore[method-assign]
    ricevi = asyncio.create_task(v._receive_audio())
    await asyncio.sleep(lento + 0.4)
    ricevi.cancel()
    return v, sessione


v, s13 = asyncio.run(_detto_e_chiamato([detto("Certamente,"), detto(" signore."), audio(2),
                                         chiamata("h1", "human_mode"), FINE_TURNO]))
nota = s13.contenuti[0].get("gia_detto_all_utente", "") if s13.contenuti else ""
check("la frase detta chiamando lo strumento va nella sua risposta",
      "Certamente, signore." in nota and "Non ripeterlo" in nota, repr(nota[:90]))
check("e il risultato resta quello dello strumento, che fa parlare il modello",
      bool(s13.contenuti) and s13.contenuti[0].get("result") == "Modalita' umana attiva."
      and s13.programmate == [None])
check("finita la risposta non resta niente in sospeso", v._detto_ai_tool == [])

_, s13 = asyncio.run(_detto_e_chiamato([chiamata("h2", "human_mode"), FINE_TURNO]))
check("senza una frase alla chiamata la risposta va com'e'",
      s13.contenuti == [{"result": "Modalita' umana attiva."}], str(s13.contenuti))

# Frase, chiamata e fine del turno in UN SOLO messaggio. main.py legge la
# parte server_content (e azzera out_buf) prima della tool_call: senza
# serbare la frase da parte, proprio qui andava persa — e con lei la nota.
_, s13 = asyncio.run(_detto_e_chiamato([detto("Certamente, signore."), audio(2),
                                        chiamata_e_fine("h5", "human_mode")]))
nota = s13.contenuti[0].get("gia_detto_all_utente", "") if s13.contenuti else ""
check("frase e tool_call nello stesso messaggio: la frase non si perde",
      "Certamente, signore." in nota, repr(nota[:90]))

# Uno strumento lento, e intanto V.O.I.D. risponde a un'altra domanda: anche
# quella l'utente l'ha sentita (il 2026-09-25 "ho ripulito i file temporanei"
# detto a una domanda, e poi di nuovo al risultato di pc_tweaks).
_, s13 = asyncio.run(_detto_e_chiamato([detto("Applico le modifiche."), chiamata("p1", "pc_tweaks"), FINE_TURNO,
                                         0.2, detto("Ho pulito i file temporanei."), audio(1), FINE_TURNO],
                                        lento=0.6))
nota = s13.contenuti[0].get("gia_detto_all_utente", "") if s13.contenuti else ""
check("anche quello detto mentre lo strumento lavora",
      "Applico le modifiche." in nota and "Ho pulito i file temporanei." in nota, repr(nota[:120]))

# Un risultato che e' solo un annuncio, gia' fatto: la risposta parte muta.
# E' qui che nasceva il secondo «Certamente, signore.».
ANNUNCIO = {"result": "Modalita' umana attiva.", "basta_annunciarlo": True}
_, s13 = asyncio.run(_detto_e_chiamato([detto("Certamente, signore."), chiamata("h3", "human_mode"), FINE_TURNO],
                                        risultato=ANNUNCIO))
check("un annuncio gia' detto: la risposta parte SILENT",
      s13.programmate == [T.FunctionResponseScheduling.SILENT], str(s13.programmate))
_, s13 = asyncio.run(_detto_e_chiamato([chiamata("h4", "human_mode"), FINE_TURNO], risultato=ANNUNCIO))
check("un annuncio non ancora detto: il modello lo dice, una volta",
      s13.programmate == [None] and s13.contenuti == [ANNUNCIO], str(s13.programmate))

silenziosa = T.FunctionResponse(id="s", name="save_memory", response={"result": "ok", "silent": True})
domanda = T.FunctionResponse(id="c", name="compiti_libro", response={"result": "Con quale modello?"})
dopo = M._con_gia_detto([silenziosa, domanda], ["Me lo segno, e faccio i compiti."])
check("save_memory dopo una frase tace, una domanda dello strumento no",
      [r.scheduling for r in dopo] == [T.FunctionResponseScheduling.SILENT, None]
      and all("gia_detto_all_utente" in (r.response or {}) for r in dopo))
check("senza niente di detto le risposte restano le stesse", M._con_gia_detto([silenziosa], []) == [silenziosa])


async def _umano_vero() -> dict:
    """human_mode passando dal vero _execute_tool: il risultato e' segnato come annuncio."""
    v = nuovo_void()
    v._memory_bridge = type("P", (), {"handles": lambda self, n: False})()
    v._modalita_umana = lambda acceso: "Modalita' umana attiva."  # type: ignore[method-assign]
    r = await v._execute_tool(T.FunctionCall(id="u", name="human_mode", args={"attiva": True}))
    return dict(r.response or {})

check("human_mode risponde con un annuncio", asyncio.run(_umano_vero()).get("basta_annunciarlo") is True)
lunga = M._gia_detto(["parola"] * 400)
check("una nota lunga si accorcia", len(lunga) < M.GIA_DETTO_MASSIMO + 250, f"({len(lunga)} caratteri)")

check("il segnaposto di un turno muto non e' una frase",
      M.ripulisci_trascrizione("<no speech>{pause}") == "" and M.ripulisci_trascrizione("Fatto.<ctrl46>") == "Fatto.")


async def _turno_muto() -> tuple[list[str], bool]:
    v = nuovo_void()
    attesa: asyncio.Future = asyncio.get_running_loop().create_future()
    v._risposta_testo = attesa
    v.session = _Sessione([detto("..."), audio(1), FINE_TURNO])
    ricevi = asyncio.create_task(v._receive_audio())
    await asyncio.sleep(0.2)
    ricevi.cancel()
    return v.ui.righe, attesa.done()

righe, risposto = asyncio.run(_turno_muto())
check("un turno muto non scrive «V.O.I.D.: ...» e non fa da risposta scritta",
      not any(r.startswith("V.O.I.D.") for r in righe) and not risposto, str(righe))

# Le risposte immediate degli strumenti in due tempi: la frase si dice una
# volta sola. Prima dicevano "Di' subito UNA frase breve", e 3.8, che l'aveva
# gia' detta chiamandoli (come chiede la descrizione), la ridiceva.
avvii = [M._avvio_compiti("Claude Sonnet", 3, "matematica", "", "pag 1 n 1"),
         M._avvio_studio("Gemini", "1-2", "italiano"), M._avvio_riassunto("il video", ""),
         M._avvio_analitiche("Apro TikTok Studio.")]
check("le risposte in due tempi non chiedono una seconda frase",
      all("una volta sola" in a and "non ripeterla" in a and "Di' subito" not in a for a in avvii))


# ══════════════════════════════════════════════════════════════════════
print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
