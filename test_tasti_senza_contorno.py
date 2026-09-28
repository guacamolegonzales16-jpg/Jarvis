"""
test_tasti_senza_contorno.py
----------------------------
I tasti dell'HUD senza contorno: di ognuno si vede solo la scritta (o il
disegno, per l'ingranaggio e il fumetto della chat). Chiesto dall'utente il
2026-09-28, prima per l'ingranaggio e la chat, poi per tutti.

L'HUD vero (PyQt6, fuori schermo). Ogni tasto si fotografa con grab() in
tutti i suoi stati — a riposo e sotto il mouse, spento e acceso, il
riquadro degli allegati vuoto e con un file — e si guarda l'anello di
pixel sul bordo: dev'essere tutto spento, mentre dentro la scritta c'e'.
Sotto il mouse il contorno era il piu' chiaro (alpha 120), quindi si prova
anche che il "sotto il mouse" sia stato davvero disegnato: la scritta si
schiarisce. Poi il primo fotogramma del tasto CONTROLLO REMOTO che si apre
nel suo riquadro, che il contorno lo ridisegnava a mano.

Provata anche col ui.py di prima, quello con i contorni: 17 prove fallite,
una per ogni tasto e stato.

Uso:
    python test_tasti_senza_contorno.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Prima di tutto: nessun file vero (vedi CLAUDE.md, "un test non scrive mai...").
import config as CFG  # noqa: E402

_PROVE = Path(tempfile.mkdtemp(prefix="void-tasti-"))
(_PROVE / "config").mkdir()
CFG._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
CFG._dimentica_cache()

from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402

from core.console import assicura_utf8  # noqa: E402

assicura_utf8()

import ui as U  # noqa: E402

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def luce(c: QColor) -> float:
    """Quanto e' chiaro un pixel sul nero della finestra: un bianco al 15%
    (il vecchio filo) vale 38, il nero pieno e il trasparente 0."""
    return c.lightness() * c.alpha() / 255


def foto(wdg: QWidget) -> QImage:
    QApplication.processEvents()
    return wdg.grab().toImage()


def anello(img: QImage, x0: int = 0, y0: int = 0, w: int | None = None, h: int | None = None) -> float:
    """Il pixel piu' chiaro sul bordo del rettangolo (di tutta la foto, se
    non lo si dice)."""
    w = img.width() - x0 if w is None else w
    h = img.height() - y0 if h is None else h
    punti = [(x, y) for x in range(x0, x0 + w) for y in (y0, y0 + h - 1)]
    punti += [(x, y) for y in range(y0, y0 + h) for x in (x0, x0 + w - 1)]
    return max(luce(img.pixelColor(x, y)) for x, y in punti)


def dentro(img: QImage) -> float:
    """Il pixel piu' chiaro all'interno, due pixel lontano dal bordo."""
    return max(luce(img.pixelColor(x, y))
               for x in range(2, img.width() - 2) for y in range(2, img.height() - 2))


def sotto_il_mouse(wdg: QWidget, si: bool) -> None:
    # Il cursore vero (fuori schermo lo muove QTest): il :hover dei fogli di
    # stile non si accende con il solo WA_UnderMouse, ne' mandando a mano
    # gli eventi di ingresso — provati tutti e due, la scritta restava com'era.
    # Per uscire lo si porta in alto al centro, sotto l'orologio: lontano
    # dai tasti e sopra la configurazione iniziale, dove sta AVVIA.
    if si:
        QTest.mouseMove(wdg, wdg.rect().center())  # pyright: ignore[reportCallIssue, reportArgumentType]
    else:
        QTest.mouseMove(cw, QPoint(cw.width() // 2, cw.height() // 8))  # pyright: ignore[reportCallIssue, reportArgumentType]
    QApplication.processEvents()


def prova(nome: str, wdg: QWidget) -> None:
    """Il tasto com'e' adesso, a riposo e sotto il mouse."""
    sotto_il_mouse(wdg, False)
    riposo = foto(wdg)
    sotto_il_mouse(wdg, True)
    sopra = foto(wdg)
    sotto_il_mouse(wdg, False)
    check(f"{nome}: nessun contorno a riposo", anello(riposo) < 4, f"(bordo {anello(riposo):.0f})")
    check(f"{nome}: nessun contorno sotto il mouse", anello(sopra) < 4, f"(bordo {anello(sopra):.0f})")
    check(f"{nome}: la scritta si vede", dentro(riposo) > 60, f"({dentro(riposo):.0f})")
    check(f"{nome}: sotto il mouse la scritta si schiarisce", dentro(sopra) > dentro(riposo),
          f"({dentro(riposo):.0f} → {dentro(sopra):.0f})")


app = QApplication.instance() or QApplication(sys.argv)
win: Any = U.MainWindow("")
win.resize(1180, 820)
win.show()
app.processEvents()
cw: Any = win.centralWidget()
# Senza chiave (config usa e getta) l'HUD apre da se' la configurazione
# iniziale dopo 120 ms: la si fa comparire subito, cosi' non arriva a meta'.
win._show_setup()
app.processEvents()

# ══════════════════════════════════════════════════════════════════════
print("--- 1. i tasti degli angoli ---")
prova("CONTROLLO REMOTO", win._remote_btn)
prova("CREA COLLEGAMENTO", win._desktop_btn)
# Accesi hanno il foglio di stile da collegati (scritta piu' chiara).
for tasto, testo in ((win._remote_btn, win.TASTO_REMOTO[True]), (win._desktop_btn, win.TASTO_DESKTOP[True])):
    tasto.setText(testo)
    tasto.setStyleSheet(win._stile_tasto_remoto(True))
prova("SCOLLEGA REMOTO", win._remote_btn)
prova("SUL DESKTOP", win._desktop_btn)
for tasto, testo in ((win._remote_btn, win.TASTO_REMOTO[False]), (win._desktop_btn, win.TASTO_DESKTOP[False])):
    tasto.setText(testo)
    tasto.setStyleSheet(win._stile_tasto_remoto(False))

# ══════════════════════════════════════════════════════════════════════
print("--- 2. il riquadro degli allegati ---")
riq = win._riquadro_allegati
prova("ALLEGA FILE (vuoto)", riq)
riq.mostra("pronto", ["compito.pdf"])
prova("un file allegato", riq)
riq.mostra("analisi", ["a.pdf", "b.png"])
prova("due file in analisi", riq)
riq.mostra("vuoto")

# ══════════════════════════════════════════════════════════════════════
print("--- 3. ingranaggio e chat ---")
prova("ingranaggio", win._tasto_impostazioni)
prova("tasto della chat, chiusa", win._tasto_chat)
win._tasto_chat.setChecked(True)          # solo il disegno: la chat non si apre
prova("tasto della chat, aperta", win._tasto_chat)
win._tasto_chat.setChecked(False)

# ══════════════════════════════════════════════════════════════════════
print("--- 4. AVVIA, al primo avvio ---")
avvia = win._setup_veil._go
check("la configurazione iniziale e' aperta", avvia.isVisible())
prova("AVVIA", avvia)

# ══════════════════════════════════════════════════════════════════════
print("--- 5. il controllo remoto che si apre ---")
# Il primo fotogramma dell'espansione e' il tasto stesso, ridisegnato a
# mano: il contorno che il tasto non ha piu' non deve comparire li'.
esp = win._espansione
esp._partenza = esp._aspetto_tasto()
esp._m = esp._q = 0.0
esp._entra()
img = foto(esp)
r = win._remote_btn.geometry().translated(-esp.pos())
check("primo fotogramma: niente contorno dove stava il tasto",
      anello(img, r.x(), r.y(), r.width(), r.height()) < 4,
      f"(bordo {anello(img, r.x(), r.y(), r.width(), r.height()):.0f})")
esp._esci()
check("e il tasto torna al suo posto", not win._remote_btn.isHidden() and esp.isHidden())

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
