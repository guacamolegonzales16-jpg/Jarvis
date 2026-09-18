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

from PyQt6.QtWidgets import QApplication  # noqa: E402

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

_tmp = Path(tempfile.mkdtemp())
_veri = U.CONFIG_DIR, U.API_FILE
U.CONFIG_DIR, U.API_FILE = _tmp, _tmp / "api_keys.json"
try:
    win.chiedi_stato("SPEAKING")
    win._on_setup_done("chiave-finta", "windows")
    emessi.clear()
    win.chiedi_stato("SPEAKING")
    check("dopo la schermata iniziale SPEAKING passa ancora", emessi == ["SPEAKING"], str(emessi))
finally:
    U.CONFIG_DIR, U.API_FILE = _veri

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
void.interrupt = lambda: eseguita_su.append(threading.current_thread().name)  # type: ignore[method-assign]


async def _giro() -> None:
    void._loop = asyncio.get_running_loop()
    t = threading.Thread(target=void._interrupt_da_ui, name="finto-Qt")
    t.start()
    t.join()
    await asyncio.sleep(0.05)

asyncio.run(_giro())
check("interrupt() gira sul thread del ciclo, non su quello di Qt",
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
    return str((r.response or {}).get("result", "")), time.monotonic() - t0

testo, durata = asyncio.run(_prova_tool("system_status"))
check("un tool che non torna riceve una risposta al limite",
      "non ha risposto" in testo and durata < 0.35, f"{durata:.2f}s")
check("e l'HUD torna in ascolto", ui_finta.stati[-1:] == ["LISTENING"], str(ui_finta.stati))
testo, durata = asyncio.run(_prova_tool("dev_agent"))
check("chi lavora a lungo ha un limite piu' largo", testo == "fatto", f"{durata:.2f}s")


# ══════════════════════════════════════════════════════════════════════
print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
