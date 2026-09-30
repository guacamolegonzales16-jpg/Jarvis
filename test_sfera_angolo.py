"""
test_sfera_angolo.py
---------------------
La sfera nell'angolo (ui_sfera.py) con l'HUD vero, fuori schermo.

"Ok void" detto con l'HUD dietro fa comparire la sfera in alto a sinistra;
qui si prova che:
- compare solo se l'HUD non e' davanti, e non da muto;
- resta per tutto lo scambio (in ascolto, elaborazione, risposta) e se ne
  va quando V.O.I.D. torna dormiente o sospeso, quando si mette il muto e
  quando si torna sull'HUD — in dissolvenza, e poi il timer si ferma;
- la finestra non prende il primo piano, ne' i clic, e non va nella barra
  delle applicazioni;
- non ha sfondo: gli angoli sono trasparenti, e sotto le linee bianche c'e'
  il contorno scuro che la fa leggere sul bianco;
- sta nell'angolo in alto a sinistra dello schermo, dentro l'area utile;
- chiede di restare fuori dalle fotografie dello schermo;
- con un gioco a schermo intero esclusivo non compare;
- non ridisegna la massa se la massa non si e' mossa.

Quello che solo Windows vero puo' dire (primo piano, clic, catture) lo
prova a mano tests/verifica_sfera_angolo.py.

Uso:
    python test_sfera_angolo.py
"""

from __future__ import annotations

import os
import sys
import time
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.console import assicura_utf8  # noqa: E402

assicura_utf8()

import ui as U  # noqa: E402
import ui_sfera as SF  # noqa: E402

# Lo stato vero di Windows dipende da cosa c'e' sullo schermo mentre gira la
# prova: con un gioco a schermo intero aperto la sfera non compare mai, e
# meta' della suite falliva. Qui e' sempre "niente gioco"; il caso del
# gioco si prova piu' sotto, forzandolo.
SF.schermo_intero_esclusivo = lambda: False  # type: ignore[assignment]

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def aspetta(condizione: Any, entro: float = 2.0) -> bool:
    limite = time.monotonic() + entro
    while not condizione() and time.monotonic() < limite:
        QTest.qWait(10)
    return bool(condizione())


app = QApplication.instance() or QApplication(sys.argv)
win: Any = U.MainWindow("")
win.resize(1180, 820)
win.show()
app.processEvents()
sfera: SF.SferaAngolo = win._sfera_angolo
davanti = {"hud": False}
win.in_primo_piano = lambda: davanti["hud"]


def richiamo() -> None:
    win.wake_ack()
    app.processEvents()


def spenta() -> bool:
    return not sfera.isVisible() and not sfera._timer.isActive()


print("\n── La finestra ──")
flag = sfera.windowFlags()
check("senza cornice, sempre sopra, fuori dalla barra delle applicazioni",
      bool(flag & Qt.WindowType.FramelessWindowHint) and bool(flag & Qt.WindowType.WindowStaysOnTopHint)
      and bool(flag & Qt.WindowType.Tool))
check("i clic la attraversano e non prende il primo piano",
      bool(flag & Qt.WindowType.WindowTransparentForInput) and bool(flag & Qt.WindowType.WindowDoesNotAcceptFocus)
      and sfera.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
check("senza sfondo", sfera.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
check("una finestra a parte: resta anche con l'HUD ridotto a icona", sfera.parent() is None)
check("all'avvio non c'è, e non consuma", spenta())

print("\n── Quando compare, quando se ne va ──")
davanti["hud"] = True
richiamo()
check("chiamato con l'HUD davanti: niente sfera nell'angolo", spenta())
davanti["hud"] = False
richiamo()
check("chiamato con l'HUD dietro: la sfera compare", sfera.isVisible() and sfera._timer.isActive())
principale = QGuiApplication.primaryScreen()
assert principale is not None
area = principale.availableGeometry()
check("nell'angolo in alto a sinistra, dentro l'area utile", sfera.pos().x() == area.left() + SF.MARGINE
      and sfera.pos().y() == area.top() + SF.MARGINE and sfera.width() == SF.LATO, f"({sfera.pos()}, {area})")
check("e appare in dissolvenza", aspetta(lambda: sfera._forza >= 1.0) and sfera._verso == 0.0)
for stato in ("LISTENING", "THINKING", "SPEAKING", "RECONNECTING", "LISTENING"):
    win.chiedi_stato(stato)
    app.processEvents()
check("resta per tutto lo scambio", sfera.in_vista)
win.chiedi_stato("DORMANT")
app.processEvents()
check("dormiente: comincia a sparire", sfera.isVisible() and not sfera.in_vista)
check("e sparita, il timer si ferma", aspetta(spenta), f"({sfera._forza})")

richiamo()
win.chiedi_stato("SLEEPING")
app.processEvents()
check("sospeso: se ne va anche lì", aspetta(spenta))

win.chiedi_stato("LISTENING")
richiamo()
check("richiamata, ricompare", sfera.in_vista)
davanti["hud"] = True
win.changeEvent(QEvent(QEvent.Type.ActivationChange))
check("tornati sull'HUD: se ne va", aspetta(spenta))
davanti["hud"] = False
win.changeEvent(QEvent(QEvent.Type.ActivationChange))
check("e un'altra app davanti non la fa tornare da sola", spenta())

richiamo()
win._toggle_mute()
check("muto: se ne va (da muto DORMANT non arriva)", aspetta(spenta))
richiamo()
check("e da muto il richiamo non la accende", spenta())
win._toggle_mute()

SF.schermo_intero_esclusivo = lambda: True  # type: ignore[assignment]
try:
    richiamo()
    check("un gioco a schermo intero esclusivo: non compare", spenta())
finally:
    SF.schermo_intero_esclusivo = lambda: False  # type: ignore[assignment]

print("\n── Il disegno ──")
massa = win._mesh
massa.push_voice([0.3] * 4)
richiamo()
aspetta(lambda: sfera._forza >= 1.0)
for _ in range(6):
    massa._tick()
    sfera.grab()
img = sfera.grab().toImage()
angoli = [img.pixelColor(x, y).alpha() for x, y in ((1, 1), (img.width() - 2, 1), (1, img.height() - 2),
                                                     (img.width() - 2, img.height() - 2))]
check("gli angoli sono trasparenti: nessuno sfondo", angoli == [0, 0, 0, 0], f"({angoli})")
colori = [img.pixelColor(x, y) for x in range(0, img.width(), 2) for y in range(0, img.height(), 2)]
bianchi = sum(c.alpha() > 150 and c.red() > 200 for c in colori)
scuri = sum(c.alpha() > 40 and c.red() < 60 for c in colori)
trasparenti = sum(c.alpha() == 0 for c in colori)
check("le linee bianche ci sono", bianchi > 50, f"({bianchi})")
check("e il contorno scuro, per il bianco sotto", scuri > 50, f"({scuri})")
check("quasi tutta la finestra è vuota", trasparenti > len(colori) * 0.5, f"({trasparenti}/{len(colori)})")

disegni: list[bool] = []
vera_disegna = massa.disegna_sfera


def conta(p: Any, cx: float, cy: float, raggio: float, forza: float = 1.0, *, ombra: bool = False) -> None:
    disegni.append(ombra)
    vera_disegna(p, cx, cy, raggio, forza, ombra=ombra)


massa.disegna_sfera = conta
try:
    massa._tick()
    sfera.grab()
    check("un fotogramma: contorno e poi linee bianche", disegni == [True, False], f"({disegni})")
    disegni.clear()
    sfera.grab()
    sfera.grab()
    check("la massa ferma non si ridisegna", disegni == [], f"({disegni})")
finally:
    massa.disegna_sfera = vera_disegna

print("\n── Fuori dalle fotografie dello schermo ──")
chiamate: list[tuple[int, int]] = []


class Finto:
    @staticmethod
    def platformName() -> str:
        return "windows"


class User32:
    @staticmethod
    def SetWindowDisplayAffinity(h: int, valore: int) -> int:
        chiamate.append((h, valore))
        return 1


class Windll:
    user32 = User32


vero_qgui, vero_ctypes_windll = SF.QGuiApplication, getattr(SF.ctypes, "windll", None)
SF.QGuiApplication = Finto  # type: ignore[assignment,misc]
SF.ctypes.windll = Windll  # type: ignore[attr-defined]
try:
    sfera._fuori_dalle_catture()
    check("chiede a Windows di restare fuori dalle catture", chiamate == [(int(sfera.winId()),
                                                                           SF.WDA_EXCLUDEFROMCAPTURE)]
          and SF.WDA_EXCLUDEFROMCAPTURE == 0x11, f"({chiamate})")
finally:
    SF.QGuiApplication = vero_qgui  # type: ignore[misc]
    SF.ctypes.windll = vero_ctypes_windll  # type: ignore[attr-defined]

win.chiedi_stato("DORMANT")
aspetta(spenta)
win.close()
print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
