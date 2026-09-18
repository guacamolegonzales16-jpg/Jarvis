"""
bench/hud.py
-------------
Fluidita' dell'HUD: fotogrammi al secondo, tempo per fotogramma, e quanto
il thread di Qt resta libero di rispondere.

Si apre la finestra vera (VoidUI, 1180x820 come all'avvio) e la si fa
lavorare in cinque situazioni, qualche secondo ciascuna:

  riposo          DORMANT, nessuna voce
  ascolto         LISTENING
  parlato         la voce di V.O.I.D.: tre valori d'inviluppo ogni 50 ms
                  da un thread a parte, e un set_state("SPEAKING") a ogni
                  blocco — esattamente come fa oggi _play_audio
  parlato_1stato  la stessa voce, ma lo stato detto una volta sola: la
                  differenza con "parlato" e' il costo dei segnali ripetuti
  volto           modalita' umana accesa (trasformazione compresa), con voce

Per ognuna: fotogrammi al secondo davvero disegnati, durata di paintEvent
(sfera o volto), durata di _apply_state, ritardo di un timer da 10 ms sul
thread di Qt (se il thread e' occupato, il timer arriva tardi: e' il
"freeze" che si vede), CPU del processo.

Niente rete, niente audio. La finestra compare sullo schermo per circa
40 secondi: e' voluto, disegnare fuori schermo costerebbe un'altra cosa.

Uso:
    .venv\\Scripts\\python.exe bench\\hud.py [--secondi 8]
"""

from __future__ import annotations

import os
import sys
import threading
import time
from typing import Any

import psutil

from _comune import RADICE, riassunto, salva, stampa_tabella

adesso = time.perf_counter


def main() -> int:
    secondi = 8.0
    if "--secondi" in sys.argv:
        secondi = float(sys.argv[sys.argv.index("--secondi") + 1])
    os.chdir(RADICE)

    from PyQt6.QtCore import QObject, QTimer, pyqtSignal
    from PyQt6.QtWidgets import QApplication

    import ui as U

    vui = U.VoidUI("face.png")
    win = vui._win
    app = QApplication.instance()
    assert app is not None

    misure: dict[str, list[float]] = {"paint_sfera": [], "paint_volto": [], "stato": [], "qt": []}
    conteggi = {"paint_sfera": 0, "paint_volto": 0}

    def cronometra(obj: Any, nome_metodo: str, chiave: str) -> None:
        originale = getattr(obj, nome_metodo)

        def avvolto(*a: Any) -> Any:
            t0 = adesso()
            try:
                return originale(*a)
            finally:
                misure[chiave].append((adesso() - t0) * 1000)
                if chiave in conteggi:
                    conteggi[chiave] += 1

        setattr(obj, nome_metodo, avvolto)

    cronometra(win._mesh, "paintEvent", "paint_sfera")
    cronometra(win._volto, "paintEvent", "paint_volto")
    # _apply_state e' gia' collegato al segnale: si ricollega la versione
    # cronometrata al posto dell'originale.
    win._state_sig.disconnect()
    cronometra(win, "_apply_state", "stato")
    win._state_sig.connect(win._apply_state)

    ultimo = {"t": adesso()}

    def tic() -> None:
        t = adesso()
        misure["qt"].append((t - ultimo["t"] - 0.010) * 1000)
        ultimo["t"] = t

    timer = QTimer()
    timer.timeout.connect(tic)
    timer.start(10)

    proc = psutil.Process()
    risultati: dict[str, Any] = {}

    class Ponte(QObject):
        fine = pyqtSignal()

    ponte = Ponte()
    ponte.fine.connect(app.quit)

    voce_attiva = threading.Event()
    spam_stato = threading.Event()

    def voce() -> None:
        """Il thread di _play_audio: un blocco ogni 50 ms."""
        import math
        k = 0
        while True:
            if not voce_attiva.is_set():
                time.sleep(0.01)
                continue
            k += 1
            livelli = [0.05 + 0.04 * math.sin(k * 0.7 + j) ** 2 for j in range(3)]
            vui.push_voice_envelope(livelli)
            if spam_stato.is_set():
                vui.set_state("SPEAKING")
            time.sleep(0.05)

    threading.Thread(target=voce, daemon=True).start()

    def scenario(nome: str, prepara: Any) -> None:
        prepara()
        time.sleep(1.0)                      # si assesta (e la trasformazione del volto)
        for v in misure.values():
            v.clear()
        for k in conteggi:
            conteggi[k] = 0
        proc.cpu_percent(None)
        t0 = adesso()
        time.sleep(secondi)
        durata = adesso() - t0
        cpu = proc.cpu_percent(None)
        risultati[nome] = {
            "fps_sfera": round(conteggi["paint_sfera"] / durata, 1),
            "fps_volto": round(conteggi["paint_volto"] / durata, 1),
            "paint_sfera_ms": riassunto(misure["paint_sfera"], 2),
            "paint_volto_ms": riassunto(misure["paint_volto"], 2),
            "apply_state": {"volte_al_s": round(len(misure["stato"]) / durata, 1),
                            **riassunto(misure["stato"], 3)},
            "ritardo_timer_qt_ms": {**riassunto(misure["qt"], 2),
                                    "sopra_16ms": sum(1 for x in misure["qt"] if x > 16)},
            "cpu_percento_un_core": round(cpu, 1),
        }
        print(f"  {nome:<15} sfera {risultati[nome]['fps_sfera']:>5} fps  "
              f"volto {risultati[nome]['fps_volto']:>5} fps  CPU {cpu:5.1f}%", flush=True)

    def copione() -> None:
        time.sleep(1.5)
        scenario("riposo", lambda: vui.set_state("DORMANT"))
        scenario("ascolto", lambda: vui.set_state("LISTENING"))

        def parla(spam: bool) -> None:
            vui.set_state("SPEAKING")
            (spam_stato.set if spam else spam_stato.clear)()
            voce_attiva.set()

        scenario("parlato", lambda: parla(True))
        scenario("parlato_1stato", lambda: parla(False))
        voce_attiva.clear()
        spam_stato.clear()

        def volto() -> None:
            vui.mostra_volto(True)
            time.sleep(2.5)                  # trasformazione della sfera nel busto
            parla(True)

        scenario("volto", volto)
        voce_attiva.clear()
        ponte.fine.emit()

    print(f"Finestra vera, {secondi:.0f} s per situazione...")
    threading.Thread(target=copione, daemon=True).start()
    app.exec()

    geometria = win.geometry()
    percorso = salva("hud", {"finestra": [geometria.width(), geometria.height()],
                             "secondi_per_situazione": secondi, "situazioni": risultati})
    stampa_tabella("HUD (mediana / p95 in ms)", [
        (n, f"sfera {r['fps_sfera']} fps, paint {r['paint_sfera_ms'].get('mediana')}/"
            f"{r['paint_sfera_ms'].get('p95')} · volto {r['fps_volto']} fps, paint "
            f"{r['paint_volto_ms'].get('mediana')}/{r['paint_volto_ms'].get('p95')} · "
            f"stato {r['apply_state']['volte_al_s']}/s · timer Qt p95 "
            f"{r['ritardo_timer_qt_ms'].get('p95')} max {r['ritardo_timer_qt_ms'].get('max')} · "
            f"CPU {r['cpu_percento_un_core']}%")
        for n, r in risultati.items()
    ])
    print(f"\nRisultati: {percorso}")
    os._exit(0)


if __name__ == "__main__":
    main()
