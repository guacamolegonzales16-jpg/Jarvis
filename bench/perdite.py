"""
bench/perdite.py
-----------------
Una sessione lunga, accelerata e senza rete: si cercano le perdite.

Una perdita di memoria non si vede in cinque minuti di conversazione vera:
e' una retta che sale piano. Per vederla servono centinaia di turni e
parecchie riconnessioni, cioe' ore d'uso, e con la Live API vera
costerebbero ore e quota. Qui la sessione Gemini e' FINTA: risponde da
sola ogni 1,5 secondi con audio, trascrizioni, a volte un tool vero
(translate_text, set_timer, save_memory, conversazioni, system_status) o
un'interruzione, e ogni 25 turni manda go_away e chiude la connessione —
come fa la Live API vera quando la connessione scade. Tutto il resto e'
il programma vero: VoidLive, il ciclo di riconnessione di run(), la
finestra (fuori schermo), la dashboard, il diario e la memoria (copie).

Si misura:
  - RSS e memoria privata nel tempo, con la pendenza in MB al minuto;
  - thread, handle e compiti asyncio dopo ogni riconnessione: se crescono
    a ogni giro, qualcosa non viene chiuso;
  - tracemalloc fra l'inizio (dopo il riscaldamento) e la fine, per riga
    di codice: dice DOVE cresce.

Uso:
    .venv\\Scripts\\python.exe bench\\perdite.py [--minuti 10] [--visibile]
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import sys
import threading
import time
import tracemalloc
from types import SimpleNamespace
from typing import Any

import numpy as np

from _comune import RADICE, CampionatoreRisorse, CopieDatiPersonali, riassunto, salva, stampa_tabella

PERIODO_TURNO_S = 1.5
TURNI_PER_CONNESSIONE = 25
BLOCCHI_AUDIO = 12              # 12 x 80 ms: un secondo di risposta
STATO: dict[str, Any] = {"turni": 0, "connessioni": 0, "tool": 0, "invii": 0,
                         "dopo_riconnessione": []}


def _audio() -> bytes:
    rng = np.random.default_rng()
    return rng.normal(0, 2500, 1920).astype(np.int16).tobytes()     # 80 ms a 24 kHz


TOOL_A_ROTAZIONE = [
    ("translate_text", {"text": "buongiorno", "target_language": "inglese"}),
    ("set_timer", {"seconds": 2, "label": "prova"}),
    ("save_memory", {"category": "notes", "key": "banco_perdite", "value": "valore di prova"}),
    ("conversazioni", {"azione": "recenti"}),
    ("system_status", {}),
]


class SessioneFinta:
    """Quello che fa la Live API vista da _receive_audio, senza la rete."""

    def __init__(self) -> None:
        from google.genai import types
        self.t = types
        self._coda: asyncio.Queue[Any] = asyncio.Queue()
        self._tool_ok = asyncio.Event()
        self._server = asyncio.get_running_loop().create_task(self._parla())

    async def send_realtime_input(self, **_: Any) -> None:
        STATO["invii"] += 1

    async def send_tool_response(self, **_: Any) -> None:
        self._tool_ok.set()

    async def receive(self):  # type: ignore[no-untyped-def]
        while True:
            msg = await self._coda.get()
            if isinstance(msg, BaseException):
                raise msg
            yield msg
            if msg.server_content and msg.server_content.turn_complete:
                return

    def chiudi(self) -> None:
        self._server.cancel()

    def _contenuto(self, **kw: Any) -> Any:
        return self.t.LiveServerMessage(server_content=self.t.LiveServerContent(**kw))

    async def _parla(self) -> None:
        t = self.t
        n_qui = 0
        while True:
            await asyncio.sleep(PERIODO_TURNO_S)
            STATO["turni"] += 1
            n, n_qui = STATO["turni"], n_qui + 1
            put = self._coda.put_nowait
            put(self._contenuto(input_transcription=t.Transcription(text=f"domanda numero {n}")))
            if n % 4 == 0:
                nome, arg = TOOL_A_ROTAZIONE[(n // 4) % len(TOOL_A_ROTAZIONE)]
                STATO["tool"] += 1
                put(t.LiveServerMessage(tool_call=t.LiveServerToolCall(
                    function_calls=[t.FunctionCall(id=f"c{n}", name=nome, args=arg)])))
                self._tool_ok.clear()
                await self._tool_ok.wait()
            for k in range(BLOCCHI_AUDIO):
                put(self._contenuto(model_turn=t.Content(parts=[t.Part(
                    inline_data=t.Blob(data=_audio(), mime_type="audio/pcm;rate=24000"))])))
                if k == 0:
                    put(self._contenuto(output_transcription=t.Transcription(text=f"risposta {n} " * 8)))
                await asyncio.sleep(0.01)
            if n % 9 == 0:
                put(self._contenuto(interrupted=True))
            put(self._contenuto(turn_complete=True))
            if n_qui >= TURNI_PER_CONNESSIONE:
                put(t.LiveServerMessage(go_away=t.LiveServerGoAway(time_left="5s")))
                await asyncio.sleep(0.3)
                from google.genai import errors
                try:
                    errors.APIError.raise_error(1000, {"error": {"message": "fine connessione (finta)"}}, None)
                except errors.APIError as e:
                    put(e)
                return


class ClientFinto:
    def __init__(self, **_: Any) -> None:
        self.aio = SimpleNamespace(live=SimpleNamespace(connect=self._connect))

    @contextlib.asynccontextmanager
    async def _connect(self, **_: Any):  # type: ignore[no-untyped-def]
        STATO["connessioni"] += 1
        s = SessioneFinta()
        try:
            yield s
        finally:
            s.chiudi()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minuti", type=float, default=10.0)
    ap.add_argument("--visibile", action="store_true")
    args = ap.parse_args()
    if not args.visibile:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.chdir(RADICE)
    sys.path.insert(0, str(RADICE / "bench"))

    with CopieDatiPersonali():
        import conversazione as C

        import main as M

        class UscitaVeloce(C.UscitaFinta):
            """Suona all'istante: la sessione finta e' accelerata."""
            def __call__(self, **kw: Any) -> UscitaVeloce:
                return UscitaVeloce()

            def write(self, dati: bytes) -> None:
                return None

        M.sd.InputStream = C.MicFinto()  # type: ignore[assignment]
        M.sd.RawOutputStream = UscitaVeloce()  # type: ignore[assignment]
        M.genai.Client = ClientFinto  # type: ignore[assignment,misc]

        from PyQt6.QtCore import QObject, pyqtSignal
        from PyQt6.QtWidgets import QApplication

        ui = M.VoidUI("face.png")
        app = QApplication.instance()
        assert app is not None
        void = M.VoidLive(ui)
        compiti: list[tuple[float, int, int]] = []

        def corridore() -> None:
            async def con_sonde() -> None:
                from core.background import quante_vive

                async def conta() -> None:
                    ultima = 0
                    while True:
                        await asyncio.sleep(2)
                        compiti.append((time.monotonic(), len(asyncio.all_tasks()), quante_vive()))
                        if STATO["connessioni"] != ultima:
                            ultima = STATO["connessioni"]
                            await asyncio.sleep(1.0)
                            STATO["dopo_riconnessione"].append({
                                "connessione": ultima,
                                "thread": threading.active_count(),
                                "compiti_asyncio": len(asyncio.all_tasks()),
                                "in_sottofondo": quante_vive(),
                            })

                asyncio.get_running_loop().create_task(conta())
                await void.run()
            asyncio.run(con_sonde())

        threading.Thread(target=corridore, daemon=True, name="voidlive").start()
        camp = CampionatoreRisorse(ogni_s=2.0).avvia()

        class Ponte(QObject):
            fine = pyqtSignal()

        ponte = Ponte()
        ponte.fine.connect(app.quit)
        note: dict[str, Any] = {}

        def guida() -> None:
            time.sleep(45)                     # riscaldamento: import pigri, prime cache
            tracemalloc.start(3)
            t0 = tracemalloc.take_snapshot()
            note["rss_dopo_riscaldamento_mb"] = camp.campioni[-1]["rss_mb"] if camp.campioni else None
            note["t_riscaldamento"] = camp.campioni[-1]["t"] if camp.campioni else 45
            fine = time.monotonic() + args.minuti * 60
            while time.monotonic() < fine:
                time.sleep(5)
                print(f"[perdite] turni {STATO['turni']}  connessioni {STATO['connessioni']}  "
                      f"RSS {camp.campioni[-1]['rss_mb']:.1f} MB  thread {camp.campioni[-1]['thread']}",
                      flush=True)
            t1 = tracemalloc.take_snapshot()
            filtro = [tracemalloc.Filter(False, tracemalloc.__file__)]
            diff = t1.filter_traces(filtro).compare_to(t0.filter_traces(filtro), "traceback")
            note["tracemalloc_top"] = [
                {"kb": round(d.size_diff / 1024, 1), "blocchi": d.count_diff,
                 "dove": " <- ".join(str(f) for f in d.traceback)}
                for d in diff[:15]]
            per_file = t1.compare_to(t0, "filename")
            note["tracemalloc_per_file"] = [
                {"kb": round(d.size_diff / 1024, 1), "file": str(d.traceback[0].filename).replace(str(RADICE), ".")}
                for d in per_file[:12]]
            tracemalloc.stop()
            note["code"] = {"audio_in_queue": void.audio_in_queue.qsize(), "out_queue": void.out_queue.qsize(),
                            "registro_ui": len(getattr(ui._win._log, "_righe", []) or []),
                            "storia_dashboard": len(void._dashboard._history) if void._dashboard else None}
            ponte.fine.emit()

        threading.Thread(target=guida, daemon=True).start()
        app.exec()
        camp.ferma()

    risultato = {
        "minuti": args.minuti,
        "turni": STATO["turni"], "connessioni": STATO["connessioni"], "tool": STATO["tool"],
        "risorse_dopo_riscaldamento": camp.riassumi(dal_s=note.get("t_riscaldamento", 45)),
        "dopo_ogni_riconnessione": STATO["dopo_riconnessione"],
        "compiti_asyncio": riassunto([c[1] for c in compiti], 0),
        "in_sottofondo": riassunto([c[2] for c in compiti], 0),
        **note,
    }
    percorso = salva("perdite", risultato)
    stampa_tabella("Sessione lunga accelerata", [
        ("turni / connessioni / tool", f"{STATO['turni']} / {STATO['connessioni']} / {STATO['tool']}"),
        *[(k, v) for k, v in risultato["risorse_dopo_riscaldamento"].items()],
        ("dopo le riconnessioni", STATO["dopo_riconnessione"][-4:]),
    ])
    print("\ntracemalloc, dove cresce:")
    for r in note.get("tracemalloc_top", [])[:10]:
        print(f"  {r['kb']:>9} KB  {r['blocchi']:>6}  {r['dove'][:150]}")
    print(f"\nRisultati: {percorso}")
    os._exit(0)


if __name__ == "__main__":
    main()
