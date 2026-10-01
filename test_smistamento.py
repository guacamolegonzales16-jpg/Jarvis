"""
test_smistamento.py
-------------------
Come main.py esegue una chiamata di Gemini (_execute_tool), senza rete e
senza HUD vero: le funzioni degli strumenti sono finte, sostituite nel
modulo come fanno le altre prove.

Qui si prova che:
- ogni strumento dichiarato a Gemini ha chi lo esegue, e nessuno in piu';
- uno strumento semplice gira in un thread, con i suoi argomenti, e una
  risposta vuota diventa «Fatto.»; file_processor prende l'ultimo allegato;
  le risposte lunghe finiscono anche nel riquadro dei contenuti;
- uno strumento che non esiste solleva ToolInesistente (a Gemini arriva come
  errore strutturato, lo prova test_errori_tool);
- save_memory scrive nella memoria e risponde muto;
- dopo PASSI_DI_FILA_MAX strumenti di fila V.O.I.D. si ferma e chiede;
- la vista: foto subito, immagine dopo; la webcam per i compiti; niente vista
  se l'utente ha detto solo il richiamo; una seconda chiamata a vista in corso
  non scatta di nuovo;
- il timer: fra secondi, a un'ora (domani se e' passata), e allo scadere un
  messaggio [TIMER];
- traduzione, telecamera chiusa, annunci muti (basta_annunciarlo).

Uso:
    python test_smistamento.py
"""

from __future__ import annotations

import ast
import asyncio
import sys
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import memory_db
from core import azioni_irreversibili, conferma

# Mai i file veri: la memoria e il registro delle conferme in una cartella usa e getta.
_PROVE = Path(tempfile.mkdtemp(prefix="void_test_smistamento_"))
memory_db._shared_db = memory_db.MemoryDB(_PROVE / "memoria.db")
conferma.REGISTRO = _PROVE / "conferme.log"
# Le conferme le prova test_conferma_azioni; qui conta solo chi esegue cosa. Senza
# questo, digita_testo con Discord davanti chiederebbe un si' invece di scrivere.
azioni_irreversibili.trova = lambda *a, **k: None  # type: ignore[assignment]

import main as M  # noqa: E402
from core import errori_tool  # noqa: E402
from core.console import assicura_utf8  # noqa: E402
from google.genai import types as T  # noqa: E402

assicura_utf8()

ok = fail = 0


def check(label: str, cond: object, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


class UIFinta:
    muted = False

    def __init__(self) -> None:
        self.stati: list[str] = []
        self.riquadro: list[tuple[str, str]] = []
        self.camera: list[str] = []
        self.current_file = ""
        self.registro: list[str] = []

    def set_state(self, s: str) -> None:
        self.stati.append(s)

    def show_content(self, titolo: str, testo: str) -> None:
        self.riquadro.append((titolo, testo))

    def start_camera_stream(self) -> None:
        self.camera.append("apri")

    def stop_camera_stream(self) -> None:
        self.camera.append("chiudi")

    def write_log(self, testo: str) -> None:
        self.registro.append(testo)


class PonteFinto:
    def handles(self, nome: str) -> bool:
        return nome.startswith("memory_")

    async def call(self, nome: str, args: dict) -> dict:
        return {"result": f"memoria {nome}"}


def nuovo() -> Any:
    v: Any = M.VoidLive.__new__(M.VoidLive)
    v.ui = UIFinta()
    v._memory_bridge = PonteFinto()
    v._vista_in_attesa = None
    v._vista_occupata = False
    v._camera_per_la_vista = False
    v._chiudi_camera_dopo = False
    v._ultima_vista = 0.0
    v._scansione_attiva = False
    v._ascoltato_ora = "che cosa c'e' sullo schermo"
    v._passi_di_fila = 0
    v._armed_until = 0.0
    v._wake = object()          # un riconoscitore c'e': a riposo V.O.I.D. e' dormiente
    v._umano = False
    v._richiamo_pronto = None
    v._autonomous_context = False
    messaggi: list[tuple[str, str]] = []

    async def manda(testo: str, cosa: str, attesa_s: float = 20.0) -> bool:
        messaggi.append((testo, cosa))
        return True

    v._manda_al_modello = manda
    v.messaggi = messaggi
    return v


def esegui(v: Any, nome: str, args: dict | None = None) -> dict:
    risposta = asyncio.run(v._execute_tool(T.FunctionCall(id="c1", name=nome, args=args or {})))
    return dict(risposta.response or {})


print("--- 1. chi esegue cosa ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
elenco = next(n for n in ast.parse(sorgente).body if isinstance(n, ast.Assign)
              and getattr(n.targets[0], "id", "") == "TOOL_DECLARATIONS")
dichiarati = {d["name"] for d in ast.literal_eval(elenco.value)} | {"impara"}
eseguiti = M.VoidLive.strumenti_eseguiti()
check("ogni strumento dichiarato ha chi lo esegue", dichiarati <= eseguiti, str(sorted(dichiarati - eseguiti)))
check("e nessuno eseguito senza essere dichiarato", eseguiti <= dichiarati, str(sorted(eseguiti - dichiarati)))

print("--- 2. gli strumenti semplici ---")
chiamate: list[tuple[str, Any, str]] = []


def finto(nome: str, risposta: Any = "fatto davvero") -> Any:
    def f(*a: Any, **k: Any) -> Any:
        chiamate.append((nome, a[0] if a else k.get("parameters"), threading.current_thread().name))
        return risposta
    return f


M.apri_programma = finto("apri_programma")
v = nuovo()
r = esegui(v, "open_app", {"app_name": "Spotify"})
check("la funzione giusta, con i suoi argomenti", chiamate[-1][:2] == ("apri_programma", {"app_name": "Spotify"}))
check("in un thread, non nel ciclo", chiamate[-1][2] != threading.main_thread().name, chiamate[-1][2])
check("la sua risposta", r == {"result": "fatto davvero"}, str(r))
check("e l'HUD torna a riposo", v.ui.stati[0] == "THINKING" and v.ui.stati[-1] == "DORMANT", str(v.ui.stati))
M.trova_file = finto("trova_file", None)
check("una risposta vuota: «Fatto.»", esegui(v, "trova_file", {"query": "x"}) == {"result": "Fatto."})
M.file_processor = finto("file_processor")
v.ui.current_file = "C:/allegato.pdf"
esegui(v, "file_processor", {"action": "summarize"})
check("file_processor senza file: l'ultimo allegato", chiamate[-1][1] == {"action": "summarize", "file_path": "C:/allegato.pdf"})
esegui(v, "file_processor", {"action": "info", "file_path": "D:/altro.txt"})
check("con un file: quello", chiamate[-1][1]["file_path"] == "D:/altro.txt")
M.web_search_action = finto("web_search", "Il litio e' un metallo.")
esegui(v, "web_search", {"query": "litio"})
check("una ricerca anche nel riquadro, col titolo della domanda", v.ui.riquadro[-1] == ("litio", "Il litio e' un metallo."))
M.deep_investigation = finto("deep_investigation", "Il resoconto [1].\nFonti:\n- https://x.it")
r = esegui(v, "deep_investigation", {"topic": "sodio"})
check("l'indagine ripulita dalle fonti, e nel riquadro", r["result"] == "Il resoconto." and v.ui.riquadro[-1][0].startswith("INDAGINE"),
      str(r))
M.get_system_status = lambda: {"cpu_percent": 12}  # type: ignore[assignment]
check("system_status: il dizionario come testo", esegui(v, "system_status")["result"] == "{'cpu_percent': 12}")
M.digita_testo = finto("digita_testo")
esegui(v, "digita_testo", {"testo": "ciao"})
check("digita_testo: il testo", chiamate[-1][1] == "ciao")
try:
    asyncio.run(nuovo()._esegui("strumento_inventato", {}))
    check("uno strumento che non esiste solleva", False)
except errori_tool.ToolInesistente:
    check("uno strumento che non esiste solleva", True)

print("--- 3. memoria e passaggi ---")
scritti: list[dict] = []
M.update_memory = lambda d: scritti.append(d) or {}  # type: ignore[assignment]
v = nuovo()
r = esegui(v, "save_memory", {"category": "preferences", "key": "music", "value": "rock"})
check("save_memory scrive e risponde muto", scritti == [{"preferences": {"music": "rock"}}]
      and r == {"result": "ok", "silent": True}, str(r))
esegui(v, "save_memory", {"category": "", "key": "x", "value": "y"})
check("senza gruppo: notes", scritti[-1] == {"notes": {"x": "y"}})
esegui(v, "save_memory", {"category": "notes", "key": "", "value": "y"})
check("senza chiave non scrive", len(scritti) == 2)
check("i tool della memoria vanno al ponte", esegui(v, "memory_get", {"key": "x"}) == {"result": "memoria memory_get"})
v = nuovo()
M.apri_programma = finto("apri_programma")
risposte = [esegui(v, "open_app", {"app_name": "x"}) for _ in range(M.VoidLive.PASSI_DI_FILA_MAX + 1)]
check(f"{M.VoidLive.PASSI_DI_FILA_MAX} di fila si', il successivo si ferma e chiede",
      all(r == {"result": "fatto davvero"} for r in risposte[:-1]) and "Fermati" in risposte[-1]["result"],
      str(risposte[-1]))
check("e poi si riparte da capo", esegui(v, "open_app", {"app_name": "x"}) == {"result": "fatto davvero"})

print("--- 4. la vista ---")
M.foto_schermo = lambda: (b"schermo", "image/jpeg")  # type: ignore[assignment]
M.foto_webcam = lambda: (b"webcam", "image/jpeg")  # type: ignore[assignment]
v = nuovo()
r = esegui(v, "screen_process", {"angle": "screen", "text": "che finestra e'?"})
check("lo schermo: la foto aspetta il turno dopo", v._vista_in_attesa == (b"schermo", "image/jpeg", "che finestra e'?", "screen"))
check("e la risposta lo annuncia, senza descrivere", r["result"].startswith("[VISTA]") and "prossimo messaggio" in r["result"])
check("l'HUD resta su SCANNING", v.ui.stati[-1] == "SCANNING" and v._scansione_attiva and v._vista_occupata)
r = esegui(v, "screen_process", {"text": "di nuovo"})
check("una seconda chiamata a vista in corso non scatta", "Non richiamare" in r["result"]
      and v._vista_in_attesa[2] == "che finestra e'?")
v = nuovo()
esegui(v, "screen_process", {})
check("senza domanda: «Cosa vedi?»", v._vista_in_attesa[2] == "Cosa vedi?" and v.ui.camera == [])
v = nuovo()
esegui(v, "screen_process", {"angle": "CAMERA", "text": "come sto?"})
check("la webcam: si apre e si richiudera'", v._vista_in_attesa[0] == b"webcam" and v.ui.camera == ["apri"]
      and v._camera_per_la_vista)
v = nuovo()
r = esegui(v, "homework_help", {"subject": "latino"})
check("i compiti: sempre la webcam, con la materia", v._vista_in_attesa[0] == b"webcam" and "latino" in v._vista_in_attesa[2]
      and v._vista_in_attesa[3] == "camera" and "incoraggiante" in r["result"])
v = nuovo()
v._ascoltato_ora = "ok void"
r = esegui(v, "screen_process", {"text": "x"})
check("solo il richiamo: niente vista", v._vista_in_attesa is None and "parola di richiamo" in r["result"]
      and not v._vista_occupata)
v = nuovo()
v._ultima_vista = M.time.monotonic()
r = esegui(v, "screen_process", {"text": "x"})
check("subito dopo un'altra vista: si aspetta", v._vista_in_attesa is None and "Non richiamare" in r["result"])
v = nuovo()


def rotta() -> tuple[bytes, str]:
    raise OSError("nessuno schermo")


M.foto_schermo = rotta  # type: ignore[assignment]
try:
    esegui(v, "screen_process", {"text": "x"})
except OSError:
    pass
check("una foto che non si fa libera la vista", not v._vista_occupata and not v._scansione_attiva)
v = nuovo()
check("chiudere la telecamera", esegui(v, "close_camera") == {"result": "Telecamera chiusa."} and v.ui.camera == ["chiudi"])

print("--- 5. il timer ---")
avviati: list[tuple[Any, str]] = []
M.in_sottofondo = lambda coro, nome="": avviati.append((coro, nome))  # type: ignore[assignment]
v = nuovo()
r = esegui(v, "set_timer", {"seconds": 600, "label": "pasta"})
check("fra dieci minuti", r == {"result": "Timer impostato: pasta, fra 600 secondi."} and avviati[-1][1] == "timer:pasta", str(r))
attese: list[float] = []
vero_sleep = asyncio.sleep


async def dormi(s: float) -> None:
    attese.append(s)


M.asyncio.sleep = dormi  # type: ignore[assignment]
try:
    asyncio.run(avviati[-1][0])
finally:
    M.asyncio.sleep = vero_sleep  # type: ignore[assignment]
check("allo scadere: [TIMER] a Gemini, dopo il tempo giusto", attese == [600.0]
      and v.messaggi[-1][0].startswith("[TIMER] È scaduto: pasta"), str(v.messaggi))
passata = datetime.now() - timedelta(hours=1)
r = esegui(v, "set_timer", {"hour": passata.hour, "minute": passata.minute, "label": "sveglia"})
check("a un'ora", r["result"] == f"Timer impostato: sveglia, alle {passata.hour:02d}:{passata.minute:02d}.", r["result"])
attese.clear()
M.asyncio.sleep = dormi  # type: ignore[assignment]
try:
    asyncio.run(avviati[-1][0])
finally:
    M.asyncio.sleep = vero_sleep  # type: ignore[assignment]
check("un'ora gia' passata: domani", attese and 22.5 * 3600 < attese[0] <= 23 * 3600 + 60, str(attese))
r = esegui(v, "set_timer", {"label": "boh"})
check("senza tempo: fra un minuto", r["result"] == "Timer impostato: boh, fra un minuto.")
for coro, _ in avviati:
    if asyncio.iscoroutine(coro):
        coro.close()

print("--- 6. il resto ---")
v = nuovo()
r = esegui(v, "translate_text", {"text": "buongiorno", "target_language": "spagnolo"})
check("tradurre: lo fa la voce", "spagnolo" in r["result"] and "«buongiorno»" in r["result"])
v._modalita_umana = lambda attiva: f"umana {attiva}"
check("un annuncio parte muto se gia' detto", esegui(v, "human_mode", {"attiva": False})
      == {"result": "umana False", "basta_annunciarlo": True})

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
