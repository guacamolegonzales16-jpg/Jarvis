"""
bench/profilo.py
-----------------
Il costo dei percorsi che girano di continuo, misurati uno per uno.

  microfono   la callback di _ascolta_microfono da dormiente: guadagno
              automatico, pre-rullo, riconoscitore del richiamo (vosk).
              Gira nel thread di PortAudio ogni 32 ms: se un blocco ci
              mette di piu', il blocco dopo arriva tardi e la scheda
              perde audio. Misurata su un minuto di voce e fruscio.
  inviluppo   _send_voice_envelope: un blocco da 50 ms di risposta.
  metriche    get_metrics_snapshot, ogni 2 s in un thread.
  config      _configurazione_live, a ogni connessione (vocabolario gia' in cache).
  sfera       FlowMesh.disegna_sfera su un'immagine, senza finestra.

Per ognuno: tempo per chiamata (mediana, p99, massimo) e le funzioni piu'
pesanti secondo cProfile. Niente rete, niente audio vero, niente quota.

Uso:
    .venv\\Scripts\\python.exe bench\\profilo.py
"""

from __future__ import annotations

import cProfile
import io
import os
import pstats
import sys
import time
from typing import Any, Callable

import numpy as np

from _comune import RADICE, RISULTATI, CopieDatiPersonali, riassunto, salva, stampa_tabella

adesso = time.perf_counter


def cronometra(fn: Callable[[], Any], volte: int) -> tuple[list[float], str]:
    """Tempi in ms di `volte` chiamate, piu' il profilo cProfile di tutte."""
    tempi: list[float] = []
    prof = cProfile.Profile()
    for _ in range(volte):
        t0 = adesso()
        prof.enable()
        fn()
        prof.disable()
        tempi.append((adesso() - t0) * 1000)
    testo = io.StringIO()
    pstats.Stats(prof, stream=testo).sort_stats("tottime").print_stats(8)
    righe = [r for r in testo.getvalue().splitlines() if r.strip()]
    inizio = next((i for i, r in enumerate(righe) if "ncalls" in r), 0)
    return tempi, "\n".join(righe[inizio:inizio + 9])


def nastro_microfono(secondi: float = 60.0) -> np.ndarray:
    """Un minuto di stanza: fruscio, con frasi e richiami in mezzo."""
    sys.path.insert(0, str(RADICE / "bench"))
    import conversazione as C
    rng = np.random.default_rng(5)
    pezzi = []
    frasi = ["Ciao, come stai oggi?", "Quanto fa dodici per sette?",
             "Consigliami un libro da leggere, in una frase."]
    while sum(len(p) for p in pezzi) < secondi * 16000:
        pezzi.append(rng.normal(0, 0.002, int(16000 * rng.uniform(1.0, 3.0))).astype(np.float32))
        v = C.voce(frasi[len(pezzi) % len(frasi)])
        pezzi.append((v / (np.abs(v).max() + 1e-9) * 0.3).astype(np.float32))
    x = np.concatenate(pezzi)[: int(secondi * 16000)]
    return (x * 32767).astype(np.int16)


def main() -> int:
    os.chdir(RADICE)
    risultati: dict[str, Any] = {}
    profili: list[str] = []

    with CopieDatiPersonali():
        import main as M
        from core.mic_preprocess import AutoGain, PreRoll
        from core.wake_word import WakeWordDetector

        # ── microfono ──────────────────────────────────────────────────
        pcm = nastro_microfono()
        blocchi = [pcm[i:i + M.CHUNK_SIZE].tobytes()
                   for i in range(0, len(pcm) - M.CHUNK_SIZE, M.CHUNK_SIZE)]
        gain, preroll = AutoGain(), PreRoll(M.HZ_MICROFONO, block_samples=M.CHUNK_SIZE)
        wake = WakeWordDetector(M.HZ_MICROFONO)
        it = iter(blocchi)

        def blocco_mic() -> None:
            data = next(it)
            t = time.monotonic()
            udito = gain.process(data)
            preroll.push(udito, t)
            wake.feed(udito, now=t)

        tempi, top = cronometra(blocco_mic, len(blocchi))
        budget = M.CHUNK_SIZE / M.HZ_MICROFONO * 1000
        risultati["microfono_per_blocco_ms"] = {**riassunto(tempi, 3), "p99": round(sorted(tempi)[int(len(tempi) * 0.99)], 3),
                                                "budget_ms": budget,
                                                "cpu_percento_un_core": round(sum(tempi) / (len(tempi) * budget) * 100, 1)}
        profili.append(f"== microfono (per blocco da {budget:.0f} ms)\n{top}")

        # ── inviluppo ─────────────────────────────────────────────────
        class UIFinta:
            def push_voice_envelope(self, livelli: Any) -> None: ...

        void = object.__new__(M.VoidLive)
        void.ui = UIFinta()  # type: ignore[assignment]
        from core.ascolto_continuo import SentinellaVoce
        void._sentinella = SentinellaVoce()
        chunk = (np.random.default_rng(1).normal(0, 3000, 1200)).astype(np.int16).tobytes()
        tempi, top = cronometra(lambda: M.VoidLive._send_voice_envelope(void, chunk), 2000)
        risultati["inviluppo_per_chunk_ms"] = riassunto(tempi, 4)
        profili.append(f"== inviluppo (per blocco da 50 ms)\n{top}")

        # ── metriche ──────────────────────────────────────────────────
        from actions.system_monitor import get_metrics_snapshot
        get_metrics_snapshot()
        tempi, top = cronometra(get_metrics_snapshot, 30)
        risultati["metriche_per_lettura_ms"] = riassunto(tempi, 2)
        profili.append(f"== get_metrics_snapshot\n{top}")

        # ── config ────────────────────────────────────────────────────
        import asyncio

        from memory_bridge import MemoryMCPBridge
        void2 = object.__new__(M.VoidLive)
        void2._vocab_cache = ""              # niente rete: il vocabolario e' a parte (avvio.py)
        void2._memory_bridge = MemoryMCPBridge()
        asyncio.run(void2._memory_bridge.start())
        tempi, top = cronometra(lambda: M.VoidLive._configurazione_live(void2), 20)
        risultati["build_config_ms"] = riassunto(tempi, 1)
        profili.append(f"== _configurazione_live (vocabolario in cache)\n{top}")

        # ── sfera ─────────────────────────────────────────────────────
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtWidgets import QApplication

        import ui as U
        _app = QApplication.instance() or QApplication(sys.argv)
        mesh = U.FlowMesh()
        mesh.resize(508, 508)
        img = QImage(508, 508, QImage.Format.Format_RGB32)

        def sfera() -> None:
            mesh._tick()
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            mesh.disegna_sfera(p, 254, 254, mesh.raggio_disegnato())
            p.end()

        tempi, top = cronometra(sfera, 300)
        risultati["sfera_per_fotogramma_ms"] = riassunto(tempi, 2)
        profili.append(f"== sfera (508x508, offscreen)\n{top}")
        del _app

    (RISULTATI / "profilo-top.txt").parent.mkdir(parents=True, exist_ok=True)
    (RISULTATI / "profilo-top.txt").write_text("\n\n".join(profili), encoding="utf-8")
    percorso = salva("profilo", risultati)
    stampa_tabella("Percorsi caldi (ms per chiamata)", [(k, v) for k, v in risultati.items()])
    print("\n" + "\n\n".join(profili))
    print(f"\nRisultati: {percorso}")
    os._exit(0)


if __name__ == "__main__":
    main()
