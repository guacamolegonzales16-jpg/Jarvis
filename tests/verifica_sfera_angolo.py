"""
tests/verifica_sfera_angolo.py
-------------------------------
La sfera nell'angolo (ui_sfera.py) su Windows vero: quello che fuori
schermo non si puo' vedere. Va lanciata a mano: per un paio di secondi la
sfera compare in alto a sinistra, sopra l'app che hai davanti.

Controlla che:
- compaia anche con la finestra principale ridotta a icona;
- l'app davanti resti in primo piano (la sfera non lo prende);
- sia sempre sopra, fuori dalla barra delle applicazioni, e i clic la
  attraversino (WS_EX_TRANSPARENT), anche per WindowFromPoint, che il
  lettore dei libri usa prima di ogni clic;
- Windows la tenga fuori dalle catture dello schermo (le fotografie che
  V.O.I.D. fa per i libri e per "cosa vedi?").

Il 2026-09-26, con un gioco in finestra ingrandita davanti: tutto vero.

Uso:
    venv\\Scripts\\python.exe tests\\verifica_sfera_angolo.py
"""

from __future__ import annotations

import ctypes
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from core.console import assicura_utf8  # noqa: E402

assicura_utf8()

import win32gui  # noqa: E402

import ui as U  # noqa: E402
import ui_sfera as SF  # noqa: E402


def attendi(app: QApplication, secondi: float) -> None:
    fine = time.monotonic() + secondi
    while time.monotonic() < fine:
        app.processEvents()
        time.sleep(0.01)


def main() -> int:
    app = QApplication(sys.argv)
    esiti: list[tuple[str, bool, str]] = []
    principale = QWidget()
    principale.setWindowTitle("HUD finto")
    principale.resize(300, 200)
    principale.show()
    attendi(app, 0.2)
    principale.showMinimized()
    attendi(app, 0.3)
    davanti = win32gui.GetForegroundWindow()

    massa = U.FlowMesh()
    massa.resize(400, 400)
    sfera = SF.SferaAngolo(massa)
    esiti.append(("compare", sfera.appari(), ""))
    attendi(app, 1.2)
    h = int(sfera.winId())
    esteso = win32gui.GetWindowLong(h, -20)
    esiti.append(("visibile con la finestra principale ridotta a icona", bool(win32gui.IsWindowVisible(h)), ""))
    esiti.append(("l'app davanti resta in primo piano", win32gui.GetForegroundWindow() == davanti,
                  win32gui.GetWindowText(win32gui.GetForegroundWindow())[:40]))
    esiti.append(("sempre sopra, fuori dalla barra, trasparente ai clic",
                  bool(esteso & 0x8) and bool(esteso & 0x80) and bool(esteso & 0x20) and bool(esteso & 0x80000),
                  hex(esteso)))
    x, y = sfera.pos().x() + SF.LATO // 2, sfera.pos().y() + SF.LATO // 2
    sotto = win32gui.GetAncestor(win32gui.WindowFromPoint((x, y)), 2)
    esiti.append(("WindowFromPoint la salta", sotto != h, win32gui.GetWindowText(sotto)[:40]))
    affinita = ctypes.c_uint(0)
    ctypes.windll.user32.GetWindowDisplayAffinity(h, ctypes.byref(affinita))
    esiti.append(("fuori dalle catture dello schermo", affinita.value == SF.WDA_EXCLUDEFROMCAPTURE,
                  hex(affinita.value)))
    sfera.sparisci()
    attendi(app, 0.6)
    esiti.append(("e se ne va", not sfera.isVisible(), ""))
    principale.close()

    for nome, vero, extra in esiti:
        print(f"  {'OK  ' if vero else 'FAIL'} {nome} {f'({extra})' if extra else ''}".rstrip())
    return 0 if all(vero for _, vero, _ in esiti) else 1


if __name__ == "__main__":
    raise SystemExit(main())
