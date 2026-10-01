"""
test_ricezione.py
-----------------
Quello che Gemini manda su una connessione, messaggio per messaggio
(_ricevi e _un_messaggio in main.py), senza rete. Le parti grosse — la
finestra d'ascolto, gli strumenti, le interruzioni con Esc — le prova
test_conversazione_lunga.py; qui le cose piccole che nessuno guardava:

  1. la trascrizione di V.O.I.D. arriva a pezzi ripetuti: nel registro
     la frase si scrive una volta;
  2. quello che dice l'utente e' l'unico posto da cui nasce un sì a voce;
  3. una domanda scritta (Discord) riceve come risposta la frase del turno;
  4. la fine di un turno interrotto si porta via il resto del messaggio,
     anche una chiamata di strumento;
  5. si tiene solo una ripresa che il server dichiara riprendibile;
  6. go_away: la connessione si chiude in una pausa, una volta sola;
  7. la foto della vista parte a fine turno, e la telecamera si richiude
     dopo la risposta;
  8. Gemini che interrompe la risposta svuota la coda della voce;
  9. una ricezione rotta arriva a run(), che riapre la connessione; per
     lo spegnimento invece si chiude in silenzio.

Uso:
    python test_ricezione.py
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Prima di importare main: configurazione, ricordi, diario, registro degli
# strumenti e delle conferme in una cartella usa e getta.
import config as _config_vero  # noqa: E402

_PROVE = Path(tempfile.mkdtemp(prefix="void-ricezione-"))
(_PROVE / "config").mkdir()
_config_vero._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
_config_vero._dimentica_cache()

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria_prova.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario_prova.db")

from core import registro_tool as _RT  # noqa: E402

_RT._registro = _RT.RegistroTool(_PROVE / "registro_prova.db")

from core import conferma as _conferma  # noqa: E402

_conferma.REGISTRO = _PROVE / "conferme.log"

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
        self.camera_chiusa = 0

    def set_state(self, s: str) -> None:
        self.stati.append(s)

    def write_log(self, t: str) -> None:
        self.righe.append(t)

    def silence_voice(self) -> None: ...

    def stop_camera_stream(self) -> None:
        self.camera_chiusa += 1


class _Sentinella:
    def inizio_risposta(self, _t: float) -> None: ...

    def fine_risposta(self) -> None: ...


class _Sessione:
    """Manda i messaggi in ordine, poi tace; annota quello che riceve."""

    def __init__(self, messaggi: list[Any], rotta: BaseException | None = None) -> None:
        self._msg = list(messaggi)
        self.rotta = rotta
        self.mandati: list[tuple[str, Any]] = []

    async def receive(self):  # type: ignore[no-untyped-def]
        for m in self._msg:
            yield m
        self._msg = []
        if self.rotta is not None:
            raise self.rotta
        await asyncio.sleep(3600)

    async def send_realtime_input(self, **kw: Any) -> None:
        (chiave, valore), = kw.items()
        self.mandati.append((chiave, valore))


def nuovo_void() -> Any:
    v: Any = M.VoidLive.__new__(M.VoidLive)
    v.ui = _UI()  # type: ignore[assignment]
    v.session = None
    v._lucchetto_parla = threading.Lock()
    v._sta_parlando = False
    v._sentinella = _Sentinella()  # type: ignore[assignment]
    v._scansione_attiva = False
    v._umano = False
    v._wake = None
    v._armed_until = 0.0
    v._scambio_aperto = False
    v._interrotto = False
    v._turno_in_corso = False
    v._turno_fermo_sul_tool = False
    v._attesa_fino = 0.0
    v._domanda_da = 0.0
    v._turno_finito = asyncio.Event()
    v.coda_voce = asyncio.Queue()
    v._ascoltato_ora = ""
    v._ultima_voce_utente = 0.0
    v._dashboard = None
    v._risposta_testo = None
    v._vista_in_attesa = None
    v._chiudi_camera_dopo = False
    v._camera_per_la_vista = False
    v._vista_occupata = False
    v._ultima_vista = 0.0
    v._tool_in_volo = set()
    v._tool_annullati = set()
    v._handle_ripresa = None
    v._go_away = False
    v._spegnendo = False
    v._passi_di_fila = 0
    v._autonomous_context = False
    v.annotate = []
    v._annota = lambda chi, testo: v.annotate.append((chi, testo))  # type: ignore[method-assign]
    v.strumenti = []
    v._avvia_tool = lambda chiamate, detto=None: v.strumenti.append([c.name for c in chiamate])  # type: ignore[method-assign]
    v.chiusure = []

    async def chiudi_quando_libero(sessione: Any, secondi: float) -> None:
        v.chiusure.append((sessione, secondi))

    v._chiudi_quando_libero = chiudi_quando_libero  # type: ignore[method-assign]
    return v


def contenuto(**kw: Any) -> T.LiveServerMessage:
    return T.LiveServerMessage(server_content=T.LiveServerContent(**kw))


def detto(testo: str) -> T.LiveServerMessage:
    return contenuto(output_transcription=T.Transcription(text=testo))


def sentito(testo: str) -> T.LiveServerMessage:
    return contenuto(input_transcription=T.Transcription(text=testo))


FINE_TURNO = contenuto(turn_complete=True)
CHIAMATA = T.LiveServerToolCall(function_calls=[T.FunctionCall(id="c1", name="meteo", args={})])


async def ricevi(v: Any, messaggi: list[Any], secondi: float = 0.2, rotta: BaseException | None = None) -> Any:
    """Fa girare _ricevi sui messaggi; torna l'eccezione con cui e' finita, o None."""
    v.session = _Sessione(messaggi, rotta)
    compito = asyncio.create_task(v._receive_audio())
    await asyncio.sleep(secondi)
    if not compito.done():
        compito.cancel()
        return None
    return compito.exception()


# ══════════════════════════════════════════════════════════════════════
print("--- 1. la trascrizione di V.O.I.D. a pezzi ripetuti ---")
# ══════════════════════════════════════════════════════════════════════


async def prova_trascrizione() -> Any:
    v = nuovo_void()
    await ricevi(v, [detto("Sono"), detto("Sono"), detto("le dieci."), FINE_TURNO])
    return v


v = asyncio.run(prova_trascrizione())
check("nel registro la frase una volta sola", "V.O.I.D.: Sono le dieci." in v.ui.righe, str(v.ui.righe))
check("e nel diario uguale", ("void", "Sono le dieci.") in v.annotate, str(v.annotate))

# ══════════════════════════════════════════════════════════════════════
print("--- 2. il sì a voce nasce solo da quello che dice l'utente ---")
# ══════════════════════════════════════════════════════════════════════
concessi: list[tuple[str, str]] = []
_concedi_vero = _conferma.concedi
_conferma.concedi = lambda testo, origine: concessi.append((testo, origine)) or False  # type: ignore[assignment]


async def prova_si() -> Any:
    v = nuovo_void()
    await ricevi(v, [detto("Vuoi che chiuda Discord?"), sentito("Sì."), FINE_TURNO])
    return v


try:
    v = asyncio.run(prova_si())
finally:
    _conferma.concedi = _concedi_vero  # type: ignore[assignment]
check("la frase dell'utente va alla conferma, come voce", concessi == [("Sì.", "voce")], str(concessi))
check("quella di V.O.I.D. no", all("Discord" not in t for t, _ in concessi))
check("e l'utente finisce nel registro e nel diario",
      "You: Sì." in v.ui.righe and ("utente", "Sì.") in v.annotate, str(v.ui.righe))

# ══════════════════════════════════════════════════════════════════════
print("--- 3. una domanda scritta riceve la frase del turno ---")
# ══════════════════════════════════════════════════════════════════════


async def prova_scritta() -> tuple[Any, Any]:
    v = nuovo_void()
    attesa = asyncio.get_running_loop().create_future()
    v._risposta_testo = attesa
    await ricevi(v, [detto("Domani piove."), FINE_TURNO])
    return v, attesa


v, attesa = asyncio.run(prova_scritta())
check("la risposta scritta e' la frase detta", attesa.done() and attesa.result() == "Domani piove.",
      repr(attesa.result() if attesa.done() else None))

# ══════════════════════════════════════════════════════════════════════
print("--- 4. la fine di un turno interrotto ---")
# ══════════════════════════════════════════════════════════════════════


async def prova_interrotto(interrotto: bool) -> Any:
    v = nuovo_void()
    v._interrotto = interrotto
    await ricevi(v, [T.LiveServerMessage(server_content=T.LiveServerContent(turn_complete=True), tool_call=CHIAMATA)])
    return v


v = asyncio.run(prova_interrotto(True))
check("lo strumento chiamato nello stesso messaggio non parte", v.strumenti == [], str(v.strumenti))
check("niente diario per la risposta interrotta", v.annotate == [], str(v.annotate))
check("e la bandiera si riabbassa", v._interrotto is False)
v = asyncio.run(prova_interrotto(False))
check("senza interruzione lo stesso messaggio avvia lo strumento", v.strumenti == [["meteo"]], str(v.strumenti))

# ══════════════════════════════════════════════════════════════════════
print("--- 5. la ripresa ---")
# ══════════════════════════════════════════════════════════════════════


def ripresa(handle: str, riprendibile: bool) -> T.LiveServerMessage:
    return T.LiveServerMessage(session_resumption_update=T.LiveServerSessionResumptionUpdate(
        new_handle=handle, resumable=riprendibile))


async def prova_ripresa(messaggi: list[Any]) -> Any:
    v = nuovo_void()
    await ricevi(v, messaggi)
    return v


v = asyncio.run(prova_ripresa([ripresa("h1", True)]))
check("una ripresa riprendibile si tiene", v._handle_ripresa == "h1", repr(v._handle_ripresa))
v = asyncio.run(prova_ripresa([ripresa("h1", True), ripresa("h2", False)]))
check("una che non lo e' no: resta l'ultima buona", v._handle_ripresa == "h1", repr(v._handle_ripresa))

# ══════════════════════════════════════════════════════════════════════
print("--- 6. go_away ---")
# ══════════════════════════════════════════════════════════════════════
GO_AWAY = T.LiveServerMessage(go_away=T.LiveServerGoAway(time_left="30s"))


async def prova_go_away() -> Any:
    v = nuovo_void()
    await ricevi(v, [GO_AWAY, GO_AWAY])
    return v


v = asyncio.run(prova_go_away())
check("e' una fine normale", v._go_away is True)
check("la si chiude noi, in una pausa, una volta sola", len(v.chiusure) == 1, str(v.chiusure))
check("su questa connessione, col tempo che resta",
      bool(v.chiusure) and v.chiusure[0][0] is v.session and v.chiusure[0][1] == 30.0, str(v.chiusure))

# ══════════════════════════════════════════════════════════════════════
print("--- 7. la foto della vista e la telecamera ---")
# ══════════════════════════════════════════════════════════════════════


async def prova_vista(angolo: str) -> Any:
    v = nuovo_void()
    v._vista_in_attesa = (b"jpeg", "image/jpeg", "Cosa vedi?", angolo)
    v._vista_occupata = True
    v._camera_per_la_vista = angolo == "camera"
    await ricevi(v, [FINE_TURNO])
    v.dopo_la_foto = list(v.session.mandati)
    if angolo == "camera":
        v.aperta_dopo_la_foto = v._chiudi_camera_dopo and v._vista_occupata
        await ricevi(v, [FINE_TURNO], secondi=2.4)
    return v


v = asyncio.run(prova_vista("screen"))
tipi = [k for k, _ in v.dopo_la_foto]
check("finito il turno partono la foto e la domanda", tipi == ["video", "text"]
      and v.dopo_la_foto[1][1] == "Cosa vedi?", str(tipi))
check("la foto e' quella scattata", bool(v.dopo_la_foto) and v.dopo_la_foto[0][1].data == b"jpeg")
check("una sola volta", v._vista_in_attesa is None)
check("lo schermo non ha telecamere da chiudere: la vista e' libera", v._vista_occupata is False)
v = asyncio.run(prova_vista("camera"))
check("con la telecamera la vista resta occupata fino alla risposta", v.aperta_dopo_la_foto is True)
check("dopo la risposta la telecamera si chiude", v.ui.camera_chiusa == 1 and v._vista_occupata is False,
      f"({v.ui.camera_chiusa})")

# ══════════════════════════════════════════════════════════════════════
print("--- 8. Gemini interrompe la risposta ---")
# ══════════════════════════════════════════════════════════════════════
async def prova_interruzione() -> Any:
    v = nuovo_void()
    for _ in range(5):
        v.coda_voce.put_nowait(b"\x00" * 10)
    v._sta_parlando = True
    await ricevi(v, [contenuto(interrupted=True)])
    return v


v = asyncio.run(prova_interruzione())
check("la coda della voce si svuota", v.coda_voce.empty(), f"({v.coda_voce.qsize()})")
check("V.O.I.D. smette di parlare", v._sta_parlando is False)


# ══════════════════════════════════════════════════════════════════════
print("--- 9. una ricezione che si rompe ---")
# ══════════════════════════════════════════════════════════════════════


async def prova_rotta(spegnendo: bool) -> Any:
    v = nuovo_void()
    v._spegnendo = spegnendo
    return await ricevi(v, [], rotta=ConnectionError("rotta"))


errore = asyncio.run(prova_rotta(False))
check("il guasto arriva a chi ha aperto la connessione", isinstance(errore, ConnectionError), repr(errore))
errore = asyncio.run(prova_rotta(True))
check("durante lo spegnimento no: si chiude in silenzio", errore is None, repr(errore))

print(f"\n{ok} superati, {fail} falliti")
raise SystemExit(1 if fail else 0)
