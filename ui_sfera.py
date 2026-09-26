"""
ui_sfera.py — la sfera nell'angolo, quando l'HUD non si vede
--------------------------------------------------------------
"Ok void" detto mentre si usa un'altra app: l'HUD e' dietro, o ridotto a
icona, e di V.O.I.D. non si vedeva niente. Adesso nell'angolo in alto a
sinistra dello schermo compare la sfera — la stessa dell'HUD, che respira
con la stessa voce — e sparisce quando V.O.I.D. torna dormiente.

LA STESSA SFERA, NON UNA COPIA
Come il volto della modalita' umana (ui_volto.py), questa finestra non ha
una sfera sua: chiede a FlowMesh di disegnarsi qui (disegna_sfera). Il
timer della massa gira anche con l'HUD dietro o ridotto a icona, quindi
rotazione, energia e inviluppo della voce sono quelli di sempre.

SENZA SFONDO
La finestra e' trasparente pixel per pixel (WA_TranslucentBackground):
restano solo le linee. La scia che nell'HUD si fa ricoprendo ogni
fotogramma di nero semitrasparente qui si fa togliendo opacita' al
fotogramma prima (CompositionMode_DestinationIn): stesso residuo, niente
nero. E le linee bianche, sopra una pagina bianca, sparirebbero: sotto
ognuna ce n'e' una scura e un po' piu' larga (disegna_sfera con ombra),
un contorno, non uno sfondo.

NON DEVE DISTURBARE L'APP DAVANTI
Provato il 2026-09-26 su Windows 11, con un gioco in finestra ingrandita davanti:
- non prende il primo piano (Qt.Tool, WA_ShowWithoutActivating,
  WindowDoesNotAcceptFocus): il gioco resta la finestra attiva;
- i clic la attraversano (WindowTransparentForInput: WS_EX_TRANSPARENT),
  e anche WindowFromPoint la salta — conta, perche' il lettore dei libri
  (actions/lettore_libri.py) guarda chi c'e' sotto un punto prima di ogni
  clic, e la casetta di HUB Young sta proprio in quell'angolo;
- non e' nelle fotografie dello schermo (SetWindowDisplayAffinity con
  WDA_EXCLUDEFROMCAPTURE): V.O.I.D. fotografa lo schermo per i libri e
  per "cosa vedi?", e li' la sfera non deve comparire. Per il lettore e'
  anche peggio di cosi': aspetta che le pagine stiano ferme, e una sfera
  che si muove nella fotografia non starebbe mai ferma;
- con un gioco a schermo intero esclusivo non compare: li' una finestra
  sempre in primo piano puo' far ridurre a icona il gioco.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Any

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPaintEvent, QScreen
from PyQt6.QtWidgets import QWidget

# Il lato della finestra e la distanza dall'angolo, in pixel logici. Il
# raggio a riposo e' il 27% del lato, come nell'HUD: con il respiro e
# l'increspatura della voce la massa arriva al 46%, e resta dentro.
LATO = 200
MARGINE = 12
RAGGIO_SUL_LATO = 0.27
# Quanto ci mette ad apparire e a sparire.
DISSOLVENZA_MS = 220.0
FOTOGRAMMA_MS = 22
# SetWindowDisplayAffinity: fuori dalle catture dello schermo (Windows 10 2004+).
WDA_EXCLUDEFROMCAPTURE = 0x11
# SHQueryUserNotificationState: un'app Direct3D a schermo intero esclusivo.
QUNS_RUNNING_D3D_FULL_SCREEN = 3


def schermo_intero_esclusivo() -> bool:
    """Vero se davanti c'e' un gioco a schermo intero esclusivo (non in finestra)."""
    if sys.platform != "win32":
        return False
    stato = ctypes.c_int(0)
    try:
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(stato)) != 0:
            return False
    except (AttributeError, OSError):
        return False
    return stato.value == QUNS_RUNNING_D3D_FULL_SCREEN


def schermo_davanti() -> QScreen | None:
    """Lo schermo della finestra in primo piano: e' li' che l'utente guarda.

    Con due monitor l'angolo "in alto a sinistra" e' quello dello schermo
    dove si sta lavorando, non sempre del principale. Il monitor si
    riconosce dal nome del dispositivo (\\\\.\\DISPLAY1), che Windows e Qt
    scrivono uguale: le coordinate no, Windows le da' in pixel veri e Qt
    in pixel logici.
    """
    if sys.platform == "win32" and QGuiApplication.platformName() == "windows":
        try:
            import win32api
            import win32con
            import win32gui

            davanti = win32gui.GetForegroundWindow()
            if davanti:
                monitor = win32api.MonitorFromWindow(davanti, win32con.MONITOR_DEFAULTTOPRIMARY)
                nome = win32api.GetMonitorInfo(monitor).get("Device", "")
                for schermo in QGuiApplication.screens():
                    if schermo.name() == nome:
                        return schermo
        except Exception as e:  # noqa: BLE001 — pywin32 solleva pywintypes.error
            print(f"[Sfera] schermo davanti non trovato: {e}")
    return QGuiApplication.primaryScreen()


class SferaAngolo(QWidget):
    """La sfera dell'HUD, da sola, nell'angolo in alto a sinistra dello schermo."""

    def __init__(self, massa: Any) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setWindowTitle("V.O.I.D.")
        self.resize(LATO, LATO)
        self._massa = massa
        self._forza = 0.0          # l'opacita' di adesso, da 0 a 1
        self._verso = 0.0          # +1 appare, -1 sparisce, 0 fermo
        self._buffer: QImage | None = None
        self._disegnato: tuple[Any, ...] | None = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._passo)

    # ---------------------------------------------------------------- API

    @property
    def in_vista(self) -> bool:
        """Vero se e' a schermo e non sta sparendo."""
        return self.isVisible() and self._verso >= 0

    def appari(self) -> bool:
        """Si mostra nell'angolo, senza prendere il primo piano. Falso se non si puo'."""
        if schermo_intero_esclusivo():
            print("[Sfera] gioco a schermo intero esclusivo davanti: la sfera non compare")
            return False
        schermo = schermo_davanti()
        if schermo is not None:
            area = schermo.availableGeometry()
            self.move(area.left() + MARGINE, area.top() + MARGINE)
        self._verso = 1.0
        if not self.isVisible():
            self._forza = 0.0
            self._buffer = None
            self.show()
        self._timer.start(FOTOGRAMMA_MS)
        return True

    def sparisci(self) -> None:
        """Si spegne in dissolvenza; a dissolvenza finita si nasconde e il timer si ferma."""
        if self.isVisible():
            self._verso = -1.0

    # ------------------------------------------------------------- ciclo

    def showEvent(self, a0: Any) -> None:
        super().showEvent(a0)
        self._fuori_dalle_catture()

    def _fuori_dalle_catture(self) -> None:
        """Niente sfera nelle fotografie dello schermo (vedi il docstring del modulo)."""
        if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
            return
        try:
            if not ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()), WDA_EXCLUDEFROMCAPTURE):
                print("[Sfera] SetWindowDisplayAffinity non riuscita: la sfera comparira' nelle catture")
        except (AttributeError, OSError) as e:
            print(f"[Sfera] SetWindowDisplayAffinity non disponibile: {e}")

    def _passo(self) -> None:
        if self._verso:
            self._forza = max(0.0, min(1.0, self._forza + self._verso * FOTOGRAMMA_MS / DISSOLVENZA_MS))
            if self._forza >= 1.0:
                self._verso = 0.0
        if self._verso < 0 and self._forza <= 0.0:
            self._verso = 0.0
            self._timer.stop()
            self.hide()
            return
        self.update()

    def paintEvent(self, a0: QPaintEvent | None) -> None:
        w, h = self.width(), self.height()
        dpr = self.devicePixelRatioF()
        buf = self._buffer
        if buf is None or buf.width() != int(w * dpr) or buf.height() != int(h * dpr):
            buf = QImage(int(w * dpr), int(h * dpr), QImage.Format.Format_ARGB32_Premultiplied)
            buf.setDevicePixelRatio(dpr)
            buf.fill(Qt.GlobalColor.transparent)
            self._buffer, self._disegnato = buf, None
        # Un fotogramma nuovo solo se la massa si e' mossa o l'opacita' e'
        # cambiata, come nell'HUD: da ferma la massa ruota a 24 fotogrammi
        # al secondo, e ridisegnarla a 45 sarebbe lavoro buttato.
        chiave = (*self._massa.stato, self._forza)
        if chiave != self._disegnato:
            self._disegnato = chiave
            bp = QPainter(buf)
            bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            # La scia senza nero: il fotogramma prima perde opacita', invece
            # di essere coperto da un velo scuro.
            bp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            bp.fillRect(0, 0, w, h, QColor(0, 0, 0, 255 - self._massa.velo_scia()))
            bp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            raggio = min(w, h) * RAGGIO_SUL_LATO
            self._massa.disegna_sfera(bp, w / 2.0, h / 2.0, raggio, self._forza, ombra=True)
            self._massa.disegna_sfera(bp, w / 2.0, h / 2.0, raggio, self._forza)
            bp.end()
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.drawImage(0, 0, buf)
        p.end()
