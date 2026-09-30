"""
tests/verifica_digitazione.py
------------------------------
core/tastiera.scrivi davanti a una finestra vera: le lettere accentate
arrivano, e quanto ci mette rispetto a pyautogui.

PRENDE LA TASTIERA per un paio di secondi: si lancia a mano, da un
terminale, senza toccare niente finche' non ha finito.

    .venv\\Scripts\\python.exe tests\\verifica_digitazione.py

Apre una SUA finestrella con un campo di testo (nessuna app esterna, nessun
documento dell'utente), e scrive solo se quella finestra e' davvero in
primo piano: se Windows le nega il primo piano, si ferma senza premere
niente. Poi rilegge il campo e lo confronta con la frase mandata. Per
questo non si chiama test_* e run_tests.py non la lancia.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QTextEdit  # noqa: E402

import core.tastiera as T  # noqa: E402
from core.console import assicura_utf8  # noqa: E402

assicura_utf8()
FRASE = "Perché è così? Più o meno: 5 € — città, però, lunedì.\nSeconda riga: àèéìòù ÀÈÉÌÒÙ ç ñ ß"

app = QApplication(sys.argv)
campo = QTextEdit()
campo.setWindowTitle("V.O.I.D. — verifica digitazione")
campo.resize(700, 200)
campo.show()
esito: dict[str, object] = {}


def prova() -> None:
    campo.raise_()
    campo.activateWindow()
    campo.setFocus()
    app.processEvents()
    hwnd = int(campo.winId())
    user32 = ctypes.windll.user32
    if user32.GetForegroundWindow() != hwnd:
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.3)
        app.processEvents()
    if user32.GetForegroundWindow() != hwnd:
        esito["fermo"] = "Windows non ha dato il primo piano alla finestra di prova: non ho premuto niente."
        app.quit()
        return
    t0 = time.perf_counter()
    T.scrivi(FRASE)
    esito["ms"] = (time.perf_counter() - t0) * 1000
    QTimer.singleShot(500, fine)            # la finestra riceve gli eventi dal suo ciclo


def fine() -> None:
    esito["letto"] = campo.toPlainText()
    app.quit()


QTimer.singleShot(600, prova)
app.exec()

if "fermo" in esito:
    print(esito["fermo"])
    sys.exit(2)
letto = str(esito.get("letto", ""))
print(f"mandato: {FRASE!r}")
print(f"letto  : {letto!r}")
print(f"scrivi(): {esito.get('ms', 0):.0f} ms per {len(FRASE)} caratteri "
      f"(pyautogui a 50 ms per carattere ne avrebbe impiegati {len(FRASE) * 50}, e senza gli accenti)")
if letto == FRASE:
    print("OK - ogni carattere e' arrivato")
    sys.exit(0)
print("DIVERSO - vedi sopra")
sys.exit(1)
