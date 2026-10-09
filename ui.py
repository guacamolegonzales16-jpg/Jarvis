"""
ui.py — V.O.I.D.
Interfaccia desktop di Abyss VII: nera, monospazio, senza cornici.

Composizione:
  - al centro una mesh wireframe (sfera deformata da rumore) che ruota e
    pulsa di continuo, e accelera quando l'utente scrive;
  - in alto un orologio testuale e il marchio;
  - in basso un prompt senza bordo (`>` + testo + cursore a blocco) e una
    riga di stato; nell'angolo in basso a sinistra il tasto del controllo
    remoto, che si apre nel riquadro con chiave e QR e ci rientra
    (EspansioneRemota); in quello a destra il tasto che crea il
    collegamento sul desktop (core/collegamento.py);
  - a destra, a meta' altezza, un tasto quadrato che fa scendere a
    tendina la chat di lato (PannelloChat): registro e prompt lasciano il
    fondo e ci entrano, e ci tornano quando si richiude;
  - in alto a destra l'ingranaggio delle impostazioni: il suo menu
    (MenuImpostazioni) ha gli indici INTERFACCIA, che toglie e rimette
    sfera, statistiche, allegati, i due tasti degli angoli e il tasto della
    chat, e COLLEGAMENTI, che dice quali servizi rispondono adesso
    (core/stato_collegamenti.py);
  - tutto il resto (log, contenuti, camera, chiave remota, primo setup)
    compare come strato effimero sul vuoto e sparisce quando non serve.

main.py vede l'HUD solo attraverso VoidUI, in fondo al file: quasi tutto
passa dai segnali di Qt, e si puo' chiamare da qualunque thread.

Scorciatoie:  F2 chiave remota · F3 modalità umana · F4 muto
              F11 schermo intero · Esc interrompi
Comandi:      /remote  /mute  /clear  /umano
"""

from __future__ import annotations

import ctypes
import math
import sys
import textwrap
import threading
import time
from collections import deque
from typing import Any
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import shiboken6
from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPointF,
    QRect,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QFontMetricsF,
    QHelpEvent,
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
    QShortcut,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from core import stato_collegamenti
from core.stato_collegamenti import COLLEGAMENTI, Esito
from ui_sfera import SferaAngolo
from ui_volto import VoltoUmano

# ══════════════════════════════════════════════════════════════════════
#  Palette — una sola scala: bianco ad alpha su nero puro.
# ══════════════════════════════════════════════════════════════════════
class C:
    VOID  = QColor(0, 0, 0)
    TEXT  = QColor(255, 255, 255, 235)
    DIM   = QColor(255, 255, 255, 97)
    GHOST = QColor(255, 255, 255, 41)
    RULE  = QColor(255, 255, 255, 26)

    @staticmethod
    def white(alpha: float) -> QColor:
        """Bianco con alpha 0..1."""
        return QColor(255, 255, 255, max(0, min(255, int(alpha * 255))))


_MONO_CACHE: str | None = None


def _mono_family() -> str:
    """La prima monospaziata decente presente sul sistema.

    L'ultima risorsa non è la stringa "monospace" (che su Windows non è una
    famiglia reale e produce quadratini) ma il font a spaziatura fissa che
    Qt garantisce sempre.
    """
    global _MONO_CACHE
    if _MONO_CACHE is not None:
        return _MONO_CACHE

    families = set(QFontDatabase.families())
    for name in ("JetBrains Mono", "Cascadia Mono", "Consolas",
                 "DejaVu Sans Mono", "Menlo", "Courier New"):
        if name in families:
            _MONO_CACHE = name
            return name

    _MONO_CACHE = QFontDatabase.systemFont(
        QFontDatabase.SystemFont.FixedFont
    ).family()
    return _MONO_CACHE


def mono(size: int, weight: int = QFont.Weight.Light,
         spacing: float = 0.0) -> QFont:
    f = QFont(_mono_family(), size)
    # Se la famiglia scelta non fosse disponibile, Qt ripiega comunque su
    # una monospaziata invece che su un font proporzionale.
    f.setStyleHint(QFont.StyleHint.Monospace, QFont.StyleStrategy.PreferMatch)
    f.setWeight(QFont.Weight(weight))
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return f


# ══════════════════════════════════════════════════════════════════════
#  FlowMesh — il nucleo
#  Sfera wireframe deformata da rumore. La matematica è vettorizzata con
#  numpy: a ogni frame si calcolano ~1500 punti senza cicli Python.
# ══════════════════════════════════════════════════════════════════════
NLAT = 30
NLON = 50

# Griglia della sfera unitaria, calcolata una sola volta all'import.
_THETA = np.linspace(0.0, np.pi, NLAT + 1).reshape(-1, 1)
_PHI   = np.linspace(0.0, 2.0 * np.pi, NLON, endpoint=False).reshape(1, -1)
_BX = np.sin(_THETA) * np.cos(_PHI)
_BY = np.broadcast_to(np.cos(_THETA), (NLAT + 1, NLON)).copy()
_BZ = np.sin(_THETA) * np.sin(_PHI)

# Coordinate pre-scalate per il rumore (non cambiano mai).
_NX, _NY, _NZ = _BX * 2.2, _BY * 2.2, _BZ * 2.2


def _noise(t: float) -> np.ndarray:
    """Rumore economico: somma di seni sfasati, nessuna libreria esterna."""
    return (
        np.sin(_NX * 1.7 + t * 0.6) * 0.35
        + np.sin(_NY * 2.3 - t * 0.5 + _NX) * 0.30
        + np.sin(_NZ * 1.9 + t * 0.4 + _NY) * 0.25
        + np.sin((_NX + _NY + _NZ) * 1.1 - t * 0.7) * 0.20
    )


# I paralleli disegnati: uno sì e uno no, senza i due vicini ai poli.
_RIGHE_PARALLELI = tuple(range(2, NLAT - 1, 2))


def _poligono(n: int) -> tuple[QPolygonF, np.ndarray]:
    """Un poligono di n punti e una vista numpy (n, 2) sulla sua memoria.

    QPolygonF tiene i punti come coppie di double contigue: scrivere nella
    vista cambia il poligono, senza copie e senza passare da Python punto
    per punto. Il poligono deve restare vivo quanto la vista, per questo
    si tengono sempre insieme.

    PySide6 non da' la memoria come oggetto: data() restituisce il primo
    punto, e shiboken6 ne dice l'indirizzo, da cui ctypes fa il buffer.
    Alla nascita si controlla che vista e poligono vedano la stessa
    memoria: se un Qt futuro la tenesse in un altro modo, meglio un errore
    subito che una sfera disegnata con punti a caso.
    """
    m = max(1, n)
    poly = QPolygonF()
    poly.resize(m)
    indirizzo = shiboken6.getCppPointer(poly.data())[0]
    vista = np.ctypeslib.as_array((ctypes.c_double * (2 * m)).from_address(indirizzo)).reshape(m, 2)
    vista[m - 1] = (1.5, -2.5)
    ultimo = poly.at(m - 1)
    if (ultimo.x(), ultimo.y()) != (1.5, -2.5):
        raise RuntimeError("QPolygonF non tiene i punti in memoria contigua")
    return poly, vista


# Il contorno scuro della sfera senza sfondo (ui_sfera.py): quanto e' opaco
# rispetto alla linea bianca che accompagna, e quanti pixel in piu' e' largo.
OMBRA_ALFA = 0.55
OMBRA_SPESSORE = 1.6


class FlowMesh(QWidget):
    """Widget quadrato centrato che disegna la mesh, con scia di movimento.

    Due sorgenti di movimento, indipendenti:
      - `energy`, che sale quando l'utente scrive e poi decade;
      - `voice`, che segue l'ampiezza reale dell'audio mentre V.O.I.D. parla,
        così la massa pulsa a tempo con la voce invece di agitarsi a caso.
    """

    # Quanta energia aggiunge un tasto, e quanto decade a ogni frame.
    KEY_BUMP   = 0.22
    DECAY      = 0.965

    # Due cadenze. Quando V.O.I.D. parla o l'utente scrive la massa si
    # muove davvero e serve tutta la fluidita'; quando non succede niente
    # ruota lentissima, e disegnarla quarantacinque volte al secondo
    # significa bruciare piu' di un terzo di un core per un movimento che
    # a ventiquattro si vede identico.
    # Perche' si veda identico, pero', il movimento deve dipendere dal
    # TEMPO e non dal numero di fotogrammi: e' il senso di _tick qui sotto.
    FRAME_MS       = 22      # ~45 al secondo, mentre succede qualcosa
    FRAME_MS_CALMO = 42      # ~24 al secondo, da fermi
    RIFERIMENTO_MS = 22.0    # la cadenza su cui sono tarati i numeri

    # Inviluppo vocale: quanti campioni al massimo si accodano prima di
    # scartare i più vecchi. Oltre questa soglia l'immagine resterebbe
    # indietro rispetto a ciò che si sente.
    VOICE_MAX_LAG = 4
    VOICE_GAIN    = 3.4      # il parlato ha RMS basso: va amplificato
    VOICE_CURVE   = 0.65     # curva percettiva: rende visibili i passaggi piani

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._t = 0.0
        self._rot_y = 0.0
        self._rot_x = 0.3
        self._energy = 0.0
        self._floor = 0.0        # energia minima imposta dallo stato
        self._gain = 1.0         # luminosità complessiva (SLEEPING la abbassa)
        self._buffer: QImage | None = None
        # Lo stato dell'ultimo fotogramma messo nel buffer: vedi paintEvent.
        self._disegnato: tuple[float, ...] | None = None

        # deque è thread-safe per append/popleft: l'inviluppo arriva dal
        # thread audio, viene consumato da quello Qt, senza lock.
        self._voice_q: deque[float] = deque()
        self._voice = 0.0

        # Le linee e i nodi, allocati una volta e poi solo riscritti. Ogni
        # poligono ha accanto una vista numpy sulla sua memoria: le
        # coordinate ci entrano con un'assegnazione sola, invece che punto
        # per punto da Python (setX/setY su 1.550 punti a fotogramma, piu'
        # le liste per costruire i poligoni: un quinto del costo del
        # disegno, misurato, e il risultato identico al pixel).
        self._meridiani = [_poligono(NLAT + 1) for _ in range(NLON)]
        self._paralleli = [_poligono(NLON + 1) for _ in _RIGHE_PARALLELI]
        self._nodi = [_poligono(1) for _ in range(5)]
        # Le penne per opacita' (gia' arrotondata a 0..255, come fa
        # C.white): i valori possibili sono pochi, e crearne sessantanove
        # nuove a ogni fotogramma era lavoro buttato.
        self._penne: dict[tuple[int, int], QPen] = {}

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(self.FRAME_MS)

    # ---------------------------------------------------------------- API

    def bump(self, amount: float | None = None) -> None:
        """L'utente ha digitato: la mesh assimila."""
        self._energy = min(1.0, self._energy + (amount or self.KEY_BUMP))

    def surge(self) -> None:
        """Comando inviato: picco pieno."""
        self._energy = 1.0

    @property
    def stato(self) -> tuple[float, ...]:
        """Tutto quello che decide un fotogramma: se non cambia, il disegno e' lo stesso.

        Lo usa anche la sfera nell'angolo (ui_sfera.py), che disegna questa
        stessa massa in un'altra finestra e salta i fotogrammi uguali.
        """
        return (self._t, self._rot_x, self._rot_y, self._energy, self._voice, self._gain)

    def raggio_disegnato(self) -> float:
        """Il raggio della sfera a schermo, in pixel.

        Lo chiede il volto della modalità umana: per trasformarsi nella
        figura deve partire dalla sfera esattamente dov'è e grande
        quanto è, e ricopiare qui la formula avrebbe voluto dire vederle
        divergere al primo ritocco.
        """
        return max(58.0, min(self.width(), self.height()) * 0.27)

    def set_mood(self, floor: float, gain: float = 1.0) -> None:
        """Energia di fondo e luminosità legate allo stato applicativo."""
        self._floor = max(0.0, min(1.0, floor))
        self._gain = gain

    def push_voice(self, levels: Sequence[float]) -> None:
        """Inviluppo di ampiezza dell'audio che sta per essere riprodotto.

        Chiamato dal thread audio con un valore RMS (0..1) per finestra di
        ~21 ms, cioè circa uno per frame della UI.
        """
        q = self._voice_q
        q.extend(levels)
        while len(q) > self.VOICE_MAX_LAG:
            q.popleft()

    def silence_voice(self) -> None:
        """Fine del turno: la voce si spegne e la massa torna a respirare."""
        self._voice_q.clear()

    # ------------------------------------------------------------- ciclo

    def _tick(self) -> None:
        # Quanto e' passato davvero, in multipli della cadenza di
        # riferimento: cosi' rallentare il timer rallenta il consumo, non
        # l'animazione.
        passo = self._timer.interval() / self.RIFERIMENTO_MS

        self._energy = max(self._floor, self._energy * self.DECAY ** passo)

        # Un campione di inviluppo per frame: è così che il movimento
        # resta agganciato al ritmo del parlato. Da fermi la coda è
        # vuota e non cambia nulla.
        raw = self._voice_q.popleft() if self._voice_q else 0.0
        target = min(1.0, (raw * self.VOICE_GAIN) ** self.VOICE_CURVE) if raw > 0 else 0.0
        # Attacco rapido sulle sillabe, rilascio morbido sulle pause.
        k = min(1.0, (0.55 if target > self._voice else 0.16) * passo)
        self._voice += (target - self._voice) * k

        e = self._energy
        self._t += (0.012 + e * 0.022 + self._voice * 0.030) * passo
        self._rot_y += (0.0022 + e * 0.010) * passo
        self._scegli_cadenza()
        self.update()

    def _scegli_cadenza(self) -> None:
        """Piena quando c'e' movimento, ridotta quando non ce n'e'."""
        in_movimento = (self._voice > 0.01 or bool(self._voice_q)
                        or self._energy > self._floor + 0.01)
        voluta = self.FRAME_MS if in_movimento else self.FRAME_MS_CALMO
        if self._timer.interval() != voluta:
            self._timer.setInterval(voluta)

    def resizeEvent(self, a0: QResizeEvent) -> None:
        self._buffer = None      # il buffer si ricrea alla misura giusta
        super().resizeEvent(a0)

    # ----------------------------------------------------------- disegno

    def paintEvent(self, a0: QPaintEvent) -> None:
        w, h = self.width(), self.height()
        if w <= 2 or h <= 2:
            return

        dpr = self.devicePixelRatioF()
        need = (
            self._buffer is None
            or self._buffer.width() != int(w * dpr)
            or self._buffer.height() != int(h * dpr)
        )
        if need:
            buf = QImage(int(w * dpr), int(h * dpr), QImage.Format.Format_RGB32)
            buf.setDevicePixelRatio(dpr)
            buf.fill(C.VOID)
            self._buffer = buf
        else:
            buf = self._buffer
        assert buf is not None

        # Un fotogramma nuovo solo se e' cambiato qualcosa da disegnare. Si
        # ridipinge anche quando un widget che le passa sopra si sposta (il
        # riquadro del controllo remoto che si apre, sessanta volte al
        # secondo): ridisegnarla ogni volta costava una sfera intera per
        # evento, e ogni passata in piu' del velo accorciava la scia proprio
        # mentre l'animazione andava.
        chiave = self.stato
        if need or chiave != self._disegnato:
            self._disegnato = chiave
            bp = QPainter(buf)
            bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)

            # Scia: il nero semitrasparente lascia un residuo di ~250 ms.
            # Con meno fotogrammi al secondo ne servono di piu' opachi, o la
            # scia durerebbe il doppio e si vedrebbe la differenza.
            bp.fillRect(QRectF(0, 0, w, h), QColor(0, 0, 0, self.velo_scia()))

            self._draw_mesh(bp, w, h)
            bp.end()

        p = QPainter(self)
        p.drawImage(0, 0, buf)
        p.end()

    def velo_scia(self) -> int:
        """Opacita' del velo nero, tarata sulla cadenza attuale.

        Pubblica perche' la usa anche la sfera nell'angolo (ui_sfera.py), per
        una scia lunga uguale.

        La quantita' di scia che resta dopo un secondo e' (1-a) elevato al
        numero di fotogrammi: per tenerla uguale cambiando cadenza, `a`
        va ricalcolato invece che lasciato fisso.
        """
        base = 82 / 255.0
        passo = self._timer.interval() / self.RIFERIMENTO_MS
        return max(1, min(255, round((1.0 - (1.0 - base) ** passo) * 255)))

    def _draw_mesh(self, p: QPainter, w: int, h: int) -> None:
        self.disegna_sfera(p, w / 2.0, h / 2.0, self.raggio_disegnato())

    @property
    def tempo(self) -> float:
        """Il tempo dell'animazione: la fase del rumore che la deforma."""
        return self._t

    def disegna_sfera(self, p: QPainter, cx: float, cy: float, raggio: float,
                      forza: float = 1.0, *, ombra: bool = False) -> None:
        """La sfera, con il suo stato di adesso, dove e grande quanto si vuole.

        Normalmente la disegna questo widget al proprio centro. Il volto
        della modalità umana la chiama per disegnarla altrove: durante
        la trasformazione è QUESTA sfera — stessa rotazione, stessa
        deformazione, stessa voce, stesso codice — a scendere e a
        sciogliersi nelle particelle, non una copia fatta apposta. Il
        widget intanto è nascosto ma il suo timer continua a girare, così
        lo stato resta vivo e al ritorno lo riprende da dove è.

        `raggio` è quello a riposo, senza il respiro della voce, che si
        aggiunge qui; `forza` moltiplica tutte le opacità, per sfumarla.
        `ombra` la disegna scura e un po' piu' spessa: sotto quella bianca
        fa da contorno, e la sfera nell'angolo (ui_sfera.py), che non ha
        sfondo, si legge anche sopra una pagina bianca.
        """
        e = self._energy
        v = self._voice

        # La voce agisce su due fronti: la massa si dilata a ogni sillaba
        # (respiro) e la superficie si increspa di più (increspatura).
        #
        # Il coefficiente 0.27 non è arbitrario: al massimo di respiro (1.13)
        # e increspatura (fino a ~1.50 col rumore al picco) la massa arriva a
        # ~0.46 del lato, quindi resta dentro il widget anche sulle sillabe
        # più forti invece di venire tagliata ai bordi.
        radius = raggio * (1.0 + v * 0.13)
        amp = 0.22 + e * 0.16 + v * 0.22

        # --- deformazione + rotazione + prospettiva, tutto vettorizzato ---
        rr = radius * (1.0 + _noise(self._t) * amp)
        x, y, z = _BX * rr, _BY * rr, _BZ * rr

        cos_y, sin_y = np.cos(self._rot_y), np.sin(self._rot_y)
        cos_x, sin_x = np.cos(self._rot_x), np.sin(self._rot_x)

        rx = x * cos_y - z * sin_y
        rz = x * sin_y + z * cos_y
        ry = y * cos_x - rz * sin_x
        rz = y * sin_x + rz * cos_x

        persp = 480.0 / (480.0 + rz)
        sx = cx + rx * persp
        sy = cy + ry * persp
        depth = np.clip((rz + radius) / (2.0 * radius), 0.0, 1.0)

        xy = np.stack((sx, sy), axis=-1)             # (NLAT+1, NLON, 2)
        g = self._gain * forza

        # --- meridiani ---
        mid = NLAT // 2
        alfa_meridiani = ((0.05 + depth[mid] * 0.28) * g).tolist()
        for j, (poly, vista) in enumerate(self._meridiani):
            vista[:] = xy[:, j]
            p.setPen(self._penna(alfa_meridiani[j], ombra=ombra))
            p.drawPolyline(poly)

        # --- paralleli (uno sì uno no, per non affollare) ---
        for (poly, vista), i in zip(self._paralleli, _RIGHE_PARALLELI, strict=True):
            vista[:NLON] = xy[i]
            vista[NLON] = xy[i, 0]
            p.setPen(self._penna((0.04 + float(depth[i, 0]) * 0.20) * g, ombra=ombra))
            p.drawPolyline(poly)

        # --- nodi, raggruppati in fasce di profondità ---
        # Cinque chiamate invece di 1500: stesso effetto, una frazione del costo.
        glow = e * 0.18 + v * 0.25
        bands = np.clip((depth * 5.0).astype(int), 0, 4)
        for band in range(5):
            # Stesso ordine dei punti di prima (riga per riga): conta,
            # perche' dove due nodi si sovrappongono vince l'ultimo.
            scelti = xy[bands == band]
            if scelti.shape[0] == 0:
                continue
            poly, vista = self._nodi[band]
            if vista.shape[0] != scelti.shape[0]:
                self._nodi[band] = poly, vista = _poligono(scelti.shape[0])
            vista[:] = scelti
            d = (band + 0.5) / 5.0
            p.setPen(self._penna((0.10 + d * 0.60 + glow) * g, band + 1, ombra=ombra))
            p.drawPoints(poly)

    def _penna(self, alpha: float, fascia: int = 0, ombra: bool = False) -> QPen:
        """La penna bianca con quell'opacita' (o quella scura del contorno).

        `fascia` 0 e' la linea sottile della griglia; da 1 a 5 il nodo
        rotondo della fascia di profondita' corrispondente.
        """
        chiave = (fascia + 10 * ombra, max(0, min(255, int(alpha * (OMBRA_ALFA if ombra else 1.0) * 255))))
        penna = self._penne.get(chiave)
        if penna is None:
            colore = QColor(0, 0, 0, chiave[1]) if ombra else QColor(255, 255, 255, chiave[1])
            spessore = 0.8 if fascia == 0 else 0.8 + (fascia - 0.5) / 5.0 * 3.0
            penna = QPen(colore, spessore + (OMBRA_SPESSORE if ombra else 0.0))
            if fascia:
                penna.setCapStyle(Qt.PenCapStyle.RoundCap)
            self._penne[chiave] = penna
        return penna


# ══════════════════════════════════════════════════════════════════════
#  SYS MONITOR — cinque misure, una riga ciascuna
#  Nessun bordo, nessuno sfondo, nessun colore: etichetta, numero, e una
#  riga bianca che si riempie. Sta a sinistra in alto e deve poter essere
#  ignorata — chi guarda V.O.I.D. guarda la massa al centro, non questo.
# ══════════════════════════════════════════════════════════════════════

class MetricBar(QWidget):
    """Una misura: etichetta, valore, e la riga che si riempie.

    Il valore mostrato insegue quello vero invece di saltarci sopra. Non
    e' decorazione: una barra che scatta fra 12% e 78% e ritorno rende
    illeggibile proprio quello che dovrebbe mostrare, mentre una che
    scorre lascia vedere da dove viene e dove sta andando.

    Un valore che non si puo' misurare NON e' zero: la riga resta vuota e
    al posto del numero c'e' N/A. Riempire la barra con una stima sarebbe
    il modo piu' rapido di rendere inutile tutto il pannello.
    """

    # Misure alla scala 1. A schermo intero vengono moltiplicate: vedi
    # riscala(), piu' sotto.
    ALTEZZA   = 30
    SPESSORE  = 2           # la riga e' sottile: e' un dato, non un grafico
    CORPO     = 10          # corpo del testo
    INSEGUE   = 0.16        # quanto si avvicina al vero a ogni fotogramma
    PASSO_MS  = 33          # ~30 al secondo, fluido quanto basta

    def __init__(self, etichetta: str, parent=None):
        super().__init__(parent)
        self.etichetta = etichetta
        self._k = 1.0
        self._bersaglio = 0.0        # dove deve arrivare (0..100)
        self._mostrato = 0.0         # dove si trova adesso
        self._testo = "N/A"
        self._noto = False           # False = misura non disponibile
        self.setFixedHeight(int(self.ALTEZZA))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        # Il timer parte solo quando c'e' da muoversi e si ferma appena la
        # barra e' arrivata: un pannello fermo non deve costare nulla.
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._avanza)

    def riscala(self, k: float) -> None:
        """Ingrandisce tutto insieme: altezza, testo, spessore della riga."""
        self._k = k
        self.setFixedHeight(int(self.ALTEZZA * k))
        self.update()

    # ------------------------------------------------------------------

    def set_value(self, percento: float | None, testo: str | None = None) -> None:
        """Nuova misura. `None` vuol dire "non lo so", e si vede."""
        self._noto = percento is not None
        if self._noto:
            self._bersaglio = max(0.0, min(100.0, float(percento or 0.0)))
            self._testo = (testo if testo is not None
                           else f"{self._bersaglio:.0f}")
        else:
            self._bersaglio = 0.0
            self._testo = "N/A"
        if not self._timer.isActive():
            self._timer.start(self.PASSO_MS)

    def _avanza(self) -> None:
        distanza = self._bersaglio - self._mostrato
        if abs(distanza) < 0.15:
            self._mostrato = self._bersaglio
            self._timer.stop()
        else:
            self._mostrato += distanza * self.INSEGUE
        self.update()

    # ------------------------------------------------------------------

    def paintEvent(self, a0: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        k = self._k

        # Riga di testo: etichetta a sinistra, misura a destra. Entrambe
        # devono leggersi da lontano — e' un pannello che si guarda di
        # sfuggita, non un documento.
        alta = h - self.SPESSORE * k - 6 * k
        p.setFont(mono(max(7, int(self.CORPO * k)), QFont.Weight.Normal, 1.4 * k))
        p.setPen(C.white(0.62))
        p.drawText(QRectF(0, 0, w, alta),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.etichetta)
        # Il numero e' il dato: piu' acceso dell'etichetta. Un N/A invece
        # resta smorzato — non deve attirare l'occhio piu' di una misura.
        p.setFont(mono(max(7, int(self.CORPO * k)),
                       QFont.Weight.Normal if self._noto else QFont.Weight.Light,
                       0.8 * k))
        p.setPen(C.white(0.92) if self._noto else C.white(0.34))
        # Un filo di respiro a destra: allineato al pixel del bordo il
        # numero sembra tagliato, e su una cifra tonda lo e' davvero.
        p.drawText(QRectF(0, 0, w - 2 * k, alta),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   self._testo)

        # La riga: binario spento, e sopra la parte piena.
        spessore = max(2.0, self.SPESSORE * k)
        y = h - spessore - 3 * k
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(C.RULE)
        p.drawRect(QRectF(0, y, w, spessore))
        if self._noto and self._mostrato > 0.05:
            p.setBrush(C.white(0.86))
            p.drawRect(QRectF(0, y, w * self._mostrato / 100.0, spessore))


# ══════════════════════════════════════════════════════════════════════
#  Prompt — testo che fluttua nel vuoto
#  Widget dipinto a mano: nessun QLineEdit, quindi nessun bordo, sfondo
#  o outline al focus da combattere via stylesheet.
# ══════════════════════════════════════════════════════════════════════
class VoidPrompt(QWidget):
    submitted = Signal(str)
    typed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setFixedHeight(30)

        self._text = ""
        self._k = 1.0
        self._font = mono(13, QFont.Weight.Light)
        # In basso al centro la riga cresce dal centro; nella chat di lato
        # parte da sinistra, come in qualunque chat (PannelloChat).
        self._di_lato = False
        self._caret_on = True
        self._history: list[str] = []
        self._hist_idx = 0

        self._blink = QTimer(self)
        self._blink.timeout.connect(self._toggle_caret)
        self._blink.start(530)

    def riscala(self, k: float) -> None:
        """Il testo digitato cresce con la finestra come tutto il resto."""
        self._k = k
        self._font = mono(max(9, int(13 * k)), QFont.Weight.Light)
        self.setFixedHeight(int(30 * k))
        self.update()

    def metti_di_lato(self, di_lato: bool) -> None:
        self._di_lato = di_lato
        self.update()

    # ---------------------------------------------------------------- API

    def text(self) -> str:
        return self._text

    def clear_text(self) -> None:
        self._text = ""
        self.update()

    # ------------------------------------------------------------ input

    def _toggle_caret(self) -> None:
        self._caret_on = not self._caret_on
        self.update()

    def keyPressEvent(self, a0: QKeyEvent) -> None:
        if a0 is None:
            return
        key = a0.key()

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            line = self._text.strip()
            if line:
                self._history.append(line)
                self._hist_idx = len(self._history)
                self.submitted.emit(line)
            self._text = ""
        elif key == Qt.Key.Key_Backspace:
            self._text = self._text[:-1]
        elif key == Qt.Key.Key_Up and self._history:
            self._hist_idx = max(0, self._hist_idx - 1)
            self._text = self._history[self._hist_idx]
        elif key == Qt.Key.Key_Down and self._history:
            self._hist_idx = min(len(self._history), self._hist_idx + 1)
            self._text = ("" if self._hist_idx >= len(self._history)
                          else self._history[self._hist_idx])
        elif a0.matches(QKeySequence.StandardKey.Paste):
            clip = QApplication.clipboard()
            if clip is not None:
                self._text += clip.text().replace("\n", " ")
        elif a0.text() and a0.text().isprintable():
            self._text += a0.text()
        else:
            super().keyPressEvent(a0)
            return

        self._caret_on = True
        self.typed.emit()
        self.update()

    def mousePressEvent(self, a0):
        self.setFocus()

    # ---------------------------------------------------------- disegno

    def paintEvent(self, a0: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setFont(self._font)
        fm = p.fontMetrics()

        ch = fm.horizontalAdvance("M") or 8
        gap = ch * 0.7
        baseline = (self.height() + fm.ascent() - fm.descent()) / 2.0

        # La riga cresce dal centro: prompt + testo + cursore, nient'altro.
        caret_w = ch * 0.62
        text_w = fm.horizontalAdvance(self._text)
        total = ch + gap + text_w + gap * 0.4 + caret_w
        if self._di_lato:
            # Il pannello e' stretto: quando la riga non ci sta piu' scorre
            # a sinistra, e il cursore resta in vista invece di uscire.
            x = min(0.0, self.width() - total)
        else:
            x = (self.width() - total) / 2.0

        p.setPen(C.DIM)
        p.drawText(QPointF(x, baseline), ">")
        x += ch + gap

        p.setPen(C.TEXT)
        p.drawText(QPointF(x, baseline), self._text)
        x += text_w + gap * 0.4

        # Il blocco è anche l'indicatore di focus: pieno se il campo ha il
        # fuoco, appena accennato e fermo se non ce l'ha.
        if self.hasFocus():
            if self._caret_on:
                p.fillRect(
                    QRectF(x, baseline - fm.ascent() + 2, caret_w, fm.height() - 3),
                    C.TEXT,
                )
        else:
            p.fillRect(
                QRectF(x, baseline - fm.ascent() + 2, caret_w, fm.height() - 3),
                C.GHOST,
            )
        p.end()


# ══════════════════════════════════════════════════════════════════════
#  Registro — la chat in basso, che si puo' scorrere
# ══════════════════════════════════════════════════════════════════════

# Le battute tenute in memoria. Cinquecento sono ore di conversazione, e
# il costo e' zero: si disegnano solo le righe visibili. Per quello che
# e' stato detto ieri c'e' il diario (core/diario.py), non questo.
REGISTRO_MASSIMO = 500

# Quanto e' larga la colonna di testo, al massimo, sulla finestra di
# riferimento. Una risposta di V.O.I.D. spezzata sull'intera larghezza di
# un monitor diventa una riga da duecento caratteri che l'occhio perde a
# meta'; una colonna si legge.
REGISTRO_COLONNA_PX = 780

# A riposo le righe piu' vecchie sbiadiscono: la memoria si dissolve nel
# vuoto, come prima. Questa e' l'opacita' della riga in fondo e quanto se
# ne perde a ogni riga piu' in su.
REGISTRO_ALPHA_FONDO = 0.38
REGISTRO_CALO = 0.72
REGISTRO_ALPHA_MINIMA = 0.05

# Mentre si scorre invece non sbiadisce niente: chi torna indietro sta
# leggendo, e una risposta vecchia quasi invisibile non servirebbe a
# nessuno.
REGISTRO_ALPHA_LETTURA = 0.60

# Uno scatto di rotella (120 unita') sposta tre righe. I touchpad mandano
# frazioni di scatto: si accumulano, invece di arrotondare ognuna a una
# riga intera e far correre il testo.
REGISTRO_UNITA_PER_RIGA = 40


def spezza(testo: str, colonne: int) -> list[str]:
    """Una battuta a righe della larghezza data. Mai una lista vuota."""
    testo = " ".join((testo or "").split())
    if not testo:
        return [""]
    return textwrap.wrap(testo, width=max(8, colonne),
                         break_long_words=True, break_on_hyphens=False) or [""]


def finestra(totale: int, visibili: int, indietro: int) -> tuple[int, int, int]:
    """Quali righe si vedono: (inizio, fine, indietro corretto).

    `indietro` e' quante righe si e' risaliti dal fondo. Si corregge qui
    e non a chi lo chiede: dopo un ridimensionamento o una pulizia il
    numero puo' essere diventato impossibile, e deve tornare nei limiti
    senza che nessuno debba ricordarsene.
    """
    visibili = max(1, visibili)
    indietro = max(0, min(indietro, totale - visibili))
    fine = totale - indietro
    return max(0, fine - visibili), fine, indietro


def alpha_a_riposo(dal_fondo: int) -> float:
    """Opacita' di una riga a riposo, contando da quella in fondo (0)."""
    return max(REGISTRO_ALPHA_MINIMA,
               REGISTRO_ALPHA_FONDO * REGISTRO_CALO ** dal_fondo)


class Registro(QWidget):
    """Quello che vi siete detti in questa accensione, e si puo' rileggere.

    A riposo e' la striscia di sempre: le ultime righe in fondo, le piu'
    vecchie che sbiadiscono. Con la rotella del mouse sopra, o con PagSu e
    PagGiu', si torna indietro; li' le righe smettono di sbiadire e in
    fondo compare quanto manca per tornare giu'.

    Prima era un'etichetta con le ultime quattro righe tagliate a 110
    caratteri: una risposta di V.O.I.D. arrivava mozzata e, dopo quattro
    battute, spariva del tutto. Adesso le risposte si tengono intere e si
    vanno a capo sulla larghezza della colonna.

    Se arriva qualcosa mentre si sta leggendo indietro, la vista non
    salta in fondo — sarebbe il modo piu' sicuro di perdere il segno — ma
    l'avviso in basso dice che ci sono messaggi nuovi.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        # Il fuoco resta al prompt: cliccare qui per scorrere non deve
        # interrompere quello che si sta scrivendo.
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        # Ogni battuta con le sue righe gia' spezzate: si rispezzano solo
        # quando cambia la larghezza, non a ogni disegno.
        self._voci: deque[tuple[str, list[str]]] = deque(maxlen=REGISTRO_MASSIMO)
        self._colonne = 80
        self._k = 1.0
        self._indietro = 0
        self._nuove = 0
        self._resto_rotella = 0
        self._font = mono(9, QFont.Weight.Light)
        self._font_avviso = mono(8, QFont.Weight.Normal, 2.2)
        # Nella chat di lato: righe a sinistra e niente sbiadire.
        self._di_lato = False

    # ────────────────────────────────────────────────────────────── API

    def aggiungi(self, testo: str) -> None:
        pezzi = spezza(testo, self._colonne)
        self._voci.append((testo.strip(), pezzi))
        if self._indietro > 0:
            # Si sta leggendo piu' su: la vista resta ferma dov'e'. Le
            # righe nuove si aggiungono sotto, quindi la distanza dal fondo
            # cresce di altrettanto.
            self._indietro += len(pezzi)
            self._nuove += 1
        self.update()

    def pulisci(self) -> None:
        self._voci.clear()
        self._indietro = 0
        self._nuove = 0
        self.update()

    def scorri(self, righe: int) -> None:
        """Positivo risale verso il passato, negativo scende verso adesso."""
        voluto = self._indietro + righe
        # Il limite si calcola con le righe della vista in cui si arriva:
        # leggendo indietro una riga va all'avviso, e con quella di riposo
        # la prima battuta in cima non si raggiungerebbe mai.
        _, _, self._indietro = finestra(self._totale(),
                                        self._visibili(voluto > 0), voluto)
        if self._indietro == 0:
            self._nuove = 0
        self.update()

    def scorri_pagina(self, verso: int) -> None:
        """PagSu (+1) e PagGiu' (-1): quasi una schermata, una riga in comune."""
        self.scorri(verso * max(1, self._visibili(True) - 1))

    def in_fondo(self) -> None:
        self._indietro = 0
        self._nuove = 0
        self.update()

    @property
    def indietro(self) -> int:
        return self._indietro

    def riscala(self, k: float) -> None:
        self._k = k
        self._font = mono(max(7, int(9 * k)), QFont.Weight.Light)
        self._font_avviso = mono(max(7, int(8 * k)), QFont.Weight.Normal, 2.2 * k)
        self._rispezza()

    def metti_di_lato(self, di_lato: bool) -> None:
        """Nella chat di lato si legge come in una chat: righe allineate a
        sinistra, sulla larghezza del pannello, e tutte leggibili. Lo
        sbiadire a riposo e' fatto per la striscia sotto la massa, che deve
        lasciarla in vista; il pannello invece c'e' apposta per leggere."""
        self._di_lato = di_lato
        self._rispezza()

    # ─────────────────────────────────────────────────────────── misure

    def _passo_riga(self) -> int:
        return max(10, QFontMetrics(self._font).lineSpacing())

    def _larghezza_colonna(self) -> int:
        if self._di_lato:
            # I margini li ha gia' il pannello.
            return max(120, self.width())
        return max(120, min(self.width() - int(40 * self._k),
                            int(REGISTRO_COLONNA_PX * self._k)))

    def _visibili(self, in_lettura: bool) -> int:
        """Righe di testo che ci stanno. Mentre si legge indietro una va
        all'avviso, altrimenti l'avviso coprirebbe l'ultima riga."""
        n = max(1, self.height() // self._passo_riga())
        return max(1, n - 1) if in_lettura else n

    def _totale(self) -> int:
        return sum(len(pezzi) for _, pezzi in self._voci)

    def _rispezza(self) -> None:
        # Il carattere e' monospazio: quante colonne ci stanno si sa con
        # una divisione, senza misurare parola per parola.
        avanzo = max(1, QFontMetrics(self._font).horizontalAdvance("M"))
        colonne = max(8, self._larghezza_colonna() // avanzo)
        if colonne != self._colonne:
            self._colonne = colonne
            self._voci = deque(((t, spezza(t, colonne)) for t, _ in self._voci),
                               maxlen=REGISTRO_MASSIMO)
        self.update()

    def resizeEvent(self, a0: QResizeEvent) -> None:
        super().resizeEvent(a0)
        self._rispezza()

    # ─────────────────────────────────────────────────────────── eventi

    def wheelEvent(self, a0: QWheelEvent) -> None:
        if a0 is None:
            return
        self._resto_rotella += a0.angleDelta().y()
        righe = int(self._resto_rotella / REGISTRO_UNITA_PER_RIGA)
        if righe:
            self._resto_rotella -= righe * REGISTRO_UNITA_PER_RIGA
            self.scorri(righe)
        a0.accept()

    # ─────────────────────────────────────────────────────────── disegno

    def paintEvent(self, a0: QPaintEvent) -> None:
        if not self._voci:
            return
        righe = [r for _, pezzi in self._voci for r in pezzi]
        visibili = self._visibili(self._indietro > 0)
        inizio, fine, self._indietro = finestra(len(righe), visibili, self._indietro)
        if self._indietro == 0 and visibili != self._visibili(False):
            # La correzione ha riportato in fondo (la finestra si e'
            # allargata, o la chat e' stata pulita): l'avviso non serve
            # piu' e la sua riga torna al testo.
            visibili = self._visibili(False)
            inizio, fine, _ = finestra(len(righe), visibili, 0)
        mostrate = righe[inizio:fine]

        p = QPainter(self)
        p.setFont(self._font)
        passo = self._passo_riga()
        w = self.width()

        # Le righe stanno appoggiate al fondo dello spazio del testo, come
        # prima: con poche battute la chat parte da sotto, non da sopra.
        base = visibili * passo - len(mostrate) * passo
        in_lettura = self._indietro > 0
        allinea = (Qt.AlignmentFlag.AlignLeft if self._di_lato
                   else Qt.AlignmentFlag.AlignHCenter) | Qt.AlignmentFlag.AlignVCenter
        for i, riga in enumerate(mostrate):
            dal_fondo = len(mostrate) - 1 - i
            alpha = (REGISTRO_ALPHA_LETTURA if in_lettura or self._di_lato
                     else alpha_a_riposo(dal_fondo))
            p.setPen(C.white(alpha))
            p.drawText(QRectF(0, base + i * passo, w, passo), allinea, riga)

        if in_lettura:
            if self._nuove:
                avviso = (f"\u2193  {self._nuove} "
                          f"{'MESSAGGIO NUOVO' if self._nuove == 1 else 'MESSAGGI NUOVI'}"
                          "  \u00b7  PAG GI\u00d9")
            else:
                avviso = f"\u2193  ALTRE {self._indietro} RIGHE  \u00b7  PAG GI\u00d9"
            p.setFont(self._font_avviso)
            p.setPen(C.white(0.34))
            p.drawText(QRectF(0, visibili * passo, w, passo), allinea, avviso)
        p.end()


# ══════════════════════════════════════════════════════════════════════
#  Strati effimeri
# ══════════════════════════════════════════════════════════════════════
class Veil(QWidget):
    """Pannello che compare sul vuoto: nero pieno, filo bianco, niente altro."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            "Veil { background: #000000; border: 1px solid rgba(255,255,255,38); }"
        )
        self.hide()


class ContentVeil(Veil):
    """show_content(): un blocco di testo lungo, richiudibile con Esc."""

    # Attributo di CLASSE, non di istanza: Veil.__init__ chiama hide(),
    # quindi hideEvent scatta prima della fine del costruttore e deve
    # trovare qualcosa. La finestra ci aggancia il ricalcolo della colonna
    # in basso, che altrimenti finirebbe sotto a questo riquadro.
    on_visibility: object = None

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 20, 26, 20)
        lay.setSpacing(12)

        self._title = QLabel("")
        self._title.setFont(mono(9, QFont.Weight.Normal, 2.4))
        self._title.setStyleSheet("color: rgba(255,255,255,97);")

        self._body = QTextEdit()
        self._body.setReadOnly(True)
        self._body.setFrameStyle(0)
        self._body.setFont(mono(11, QFont.Weight.Light))
        self._body.setStyleSheet(
            "QTextEdit { background: transparent; border: 0;"
            " color: rgba(255,255,255,220); }"
            "QScrollBar:vertical { background: transparent; width: 3px; }"
            "QScrollBar::handle:vertical { background: rgba(255,255,255,50); }"
            "QScrollBar::add-line, QScrollBar::sub-line { height: 0; }"
        )

        hint = QLabel("ESC PER CHIUDERE")
        hint.setFont(mono(8, QFont.Weight.Normal, 2.2))
        hint.setStyleSheet("color: rgba(255,255,255,41);")
        hint.setAlignment(Qt.AlignmentFlag.AlignRight)

        lay.addWidget(self._title)
        lay.addWidget(self._body, 1)
        lay.addWidget(hint)

    def showEvent(self, a0):
        super().showEvent(a0)
        if callable(self.on_visibility):
            self.on_visibility()

    def hideEvent(self, a0):
        super().hideEvent(a0)
        if callable(self.on_visibility):
            self.on_visibility()

    def show_content(self, title: str, text: str) -> None:
        self._title.setText(title.upper())
        self._body.setPlainText(text)
        bar = self._body.verticalScrollBar()
        if bar is not None:
            bar.setValue(0)
        self.show()
        self.raise_()


class RemoteVeil(Veil):
    """Chiave e QR per la dashboard mobile."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 22, 26, 22)
        lay.setSpacing(14)
        lay.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self._head = QLabel("CONTROLLO REMOTO")
        self._head.setFont(mono(9, QFont.Weight.Normal, 2.4))
        self._head.setStyleSheet("color: rgba(255,255,255,97);")
        self._head.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._qr = QLabel()
        self._qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr.setFixedSize(LATO_QR, LATO_QR)

        self._info = QLabel("")
        self._info.setFont(mono(10, QFont.Weight.Light))
        self._info.setStyleSheet("color: rgba(255,255,255,200);")
        self._info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._info.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        hint = QLabel("ESC PER CHIUDERE")
        hint.setFont(mono(8, QFont.Weight.Normal, 2.2))
        hint.setStyleSheet("color: rgba(255,255,255,41);")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)

        for wdg in (self._head, self._qr, self._info, hint):
            lay.addWidget(wdg)

    # Come li disegna il foglio di stile: il filo di Veil e il titolo qui
    # sopra. L'espansione dal tasto li ridisegna uguali.
    FILO_ALFA = 38 / 255
    TITOLO_ALFA = 97 / 255

    def prepara(self, key: str, auto_url: str, manual_url: str) -> None:
        """Chiave e QR al loro posto, senza mostrare niente.

        Lo mostra EspansioneRemota, che lo fa uscire dal tasto. Se e' gia'
        aperto (F2 col riquadro davanti) si aggiorna li' dov'e'.
        """
        self._info.setText(f"{manual_url}\n\nCHIAVE   {key}")
        self._qr.setPixmap(self._make_qr(auto_url))
        lay = self.layout()
        if lay is not None:
            lay.activate()          # le posizioni servono anche da nascosto

    def titolo(self) -> tuple[str, QFont, QPointF]:
        """Il titolo: testo, carattere, e centro nelle coordinate del genitore."""
        centro = QRectF(self._head.geometry()).center() + QPointF(self.pos())
        return self._head.text(), self._head.font(), centro

    def inizio_contenuto(self) -> int:
        """Dove finisce il titolo e comincia il resto (QR, chiave), in pixel dall'alto."""
        return self._head.geometry().bottom() + 1

    @staticmethod
    def _make_qr(data: str) -> QPixmap:
        """Il QR, bianco su nero. Se qrcode manca, il pannello resta senza codice."""
        try:
            return disegna_qr(moduli_qr(data), LATO_QR)
        except Exception as e:
            print(f"[UI] QR non disponibile: {e}")
            return QPixmap()


# Il lato del QR nel riquadro del controllo remoto, in pixel.
LATO_QR = 190


def moduli_qr(testo: str) -> list[list[bool]]:
    """I moduli del QR di `testo`, riga per riga (True = modulo scuro), con due moduli di margine."""
    import qrcode

    codice = qrcode.QRCode(border=2)
    codice.add_data(testo)
    codice.make(fit=True)
    return codice.get_matrix()


def disegna_qr(moduli: list[list[bool]], lato: int) -> QPixmap:
    """Il QR disegnato da Qt: moduli bianchi su nero, che riempiono il riquadro.

    Prima passava da un PNG di Pillow ingrandito con lo smussamento, che
    sfumava i bordi dei moduli. Qui ogni modulo va da un pixel intero
    all'altro (5 o 6 px su 190): netto, e il codice resta grande quanto prima.
    """
    bordi = [round(i * lato / max(1, len(moduli))) for i in range(len(moduli) + 1)]
    bianco = QColor(255, 255, 255)
    immagine = QPixmap(lato, lato)
    immagine.fill(QColor(0, 0, 0))
    p = QPainter(immagine)
    for riga, fila in enumerate(moduli):
        alto, basso = bordi[riga], bordi[riga + 1]
        for colonna, scuro in enumerate(fila):
            if scuro:
                p.fillRect(bordi[colonna], alto, bordi[colonna + 1] - bordi[colonna], basso - alto, bianco)
    p.end()
    return immagine


# ══════════════════════════════════════════════════════════════════════
#  Il tasto che diventa il riquadro
# ══════════════════════════════════════════════════════════════════════

# Il tasto del controllo remoto: alpha (su 255) della scritta, da scollegato
# e da collegato, e sotto il mouse. Li usa il foglio di stile del tasto, e
# l'espansione li ridisegna uguali. Un filo non c'e' piu': dei tasti
# dell'HUD si vede solo la scritta (chiesto dall'utente il 2026-09-28), e
# gli altri tasti prendono gli stessi alpha.
TASTO_REMOTO_ALFA = {False: 97, True: 200}
TASTO_REMOTO_SOPRA = 255


def _curva(x1: float, y1: float, x2: float, y2: float) -> QEasingCurve:
    """Una cubic-bezier, come quelle dei CSS."""
    c = QEasingCurve(QEasingCurve.Type.BezierSpline)
    c.addCubicBezierSegment(QPointF(x1, y1), QPointF(x2, y2), QPointF(1.0, 1.0))
    return c


def _tra(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _morbido(da: float, a: float, x: float) -> float:
    """0 prima di `da`, 1 dopo `a`, e in mezzo una S senza scatti."""
    t = max(0.0, min(1.0, (x - da) / (a - da)))
    return t * t * (3.0 - 2.0 * t)


def _bianco(alfa: float) -> QColor:
    # Arrotondato, non troncato come C.white: 97/255 deve tornare 97, o
    # nello scambio col widget vero la scritta cambierebbe di un gradino.
    return QColor(255, 255, 255, max(0, min(255, round(alfa * 255))))


def _scritta(p: QPainter, testo: str, font: QFont, centro: QPointF,
             largo: float, alfa: float) -> None:
    """`testo` centrato su `centro`, ingrandito o rimpicciolito fino a `largo`.

    Scalato col pennello invece di cambiare corpo al carattere: i corpi
    frazionari scattano da un fotogramma all'altro, la scala no.
    """
    if alfa <= 0.004 or not testo:
        return
    fm = QFontMetricsF(font)
    naturale = fm.horizontalAdvance(testo)
    if naturale <= 0:
        return
    alto = fm.height()
    p.save()
    p.translate(centro)
    p.scale(largo / naturale, largo / naturale)
    p.setFont(font)
    p.setPen(_bianco(alfa))
    p.drawText(QRectF(-naturale / 2 - 2, -alto / 2, naturale + 4, alto),
               Qt.AlignmentFlag.AlignCenter, testo)
    p.restore()


def _filo(p: QPainter, r: QRectF, alfa: float) -> None:
    """Il filo di un pixel sul bordo di `r`, come lo disegna il foglio di
    stile: senza antialiasing, un pixel pieno per lato, e gli angoli due
    volte. Il foglio di stile ci passa sopra con due lati, e col bianco
    trasparente si sommano (38 diventa 70): rifatto uguale, il riquadro
    si scambia con lo strato senza cambiare un pixel.
    """
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    colore = _bianco(alfa)
    x, y, w, h = int(r.x()), int(r.y()), int(r.width()), int(r.height())
    p.fillRect(x, y, w, 1, colore)
    p.fillRect(x, y + h - 1, w, 1, colore)
    p.fillRect(x, y + 1, 1, h - 2, colore)
    p.fillRect(x + w - 1, y + 1, 1, h - 2, colore)
    for ax, ay in ((x, y), (x + w - 1, y), (x, y + h - 1), (x + w - 1, y + h - 1)):
        p.fillRect(ax, ay, 1, 1, colore)
    p.restore()


class EspansioneRemota(QWidget):
    """Il tasto CONTROLLO REMOTO che si apre nel suo riquadro, e ci ritorna.

    Aprendo, dal posto del tasto parte una cornice che cresce e vola fino
    al riquadro (il tasto un filo non ce l'ha: si accende per strada), la
    sua scritta sale e diventa il titolo, e alla fine si accendono QR e chiave;
    intanto al posto del tasto riappare il tasto nuovo, SCOLLEGA REMOTO.
    Chiudendo, tutto al contrario: il riquadro torna a essere il tasto.

    Ne' il tasto ne' il riquadro veri si muovono. Il riquadro ha un layout,
    che non lo lascerebbe stringere fino al tasto e ridisporrebbe QR e
    scritte a ogni fotogramma. Disegna tutto questo strato trasparente,
    grande quanto il tragitto e non di piu', che ridipinge solo la zona che
    cambia: cornice e scritte a mano, il contenuto da una foto del riquadro
    fatta una volta. Alla fine la foto copre il riquadro pixel per pixel, e
    lo scambio con quello vero non si vede.

    Il tempo lo tengono due QVariantAnimation, la cornice e il contenuto:
    ogni fotogramma chiede dove si e' arrivati in base al tempo passato,
    quindi un fotogramma perso non rallenta niente. Un'inversione a meta'
    (Esc mentre si apre) riparte dal punto in cui si e', senza salti.
    """

    # Aprendo la cornice parte svelta e si posa piano (l'"emphasized
    # decelerate" di Material): risponde subito al clic, e arriva morbida.
    # Chiudendo la curva standard, che rallenta anche lei all'arrivo: il
    # riquadro si posa sul tasto, non ci sbatte contro.
    APRI_MS = 460
    CHIUDI_MS = 360
    ACCENDI_MS = 240          # il contenuto che compare
    SPEGNI_MS = 110           # e che se ne va, prima che la cornice riparta
    # Il contenuto comincia ad accendersi quando la cornice ha fatto questa
    # parte del suo tempo: con quella curva ha gia' fatto il 97% della
    # strada, e il QR si posa al suo posto invece di comparire di colpo.
    ATTACCO = 0.55
    DECELERA = _curva(0.05, 0.7, 0.1, 1.0)
    STANDARD = _curva(0.2, 0.0, 0.0, 1.0)

    def __init__(self, tasto: QPushButton, velo: RemoteVeil,
                 collegato: Callable[[], bool], parent: QWidget | None = None):
        super().__init__(parent)
        # Solo un disegno: i clic passano a quello che c'e' sotto.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._tasto = tasto
        self._velo = velo
        self._collegato = collegato
        # Il tasto tolto dalle impostazioni: F2 apre lo stesso il riquadro
        # (dal suo angolo), ma alla fine il tasto non si rimette, e mentre
        # la cornice vola via al suo posto non si ridisegna.
        self.tasto_spento = False
        self._m = 0.0             # cornice: 0 sul tasto, 1 sul riquadro
        self._q = 0.0             # contenuto: 0 spento, 1 acceso
        self._apre = False
        self._foto = QPixmap()
        # Il tasto com'era al clic: si apre da li', anche se intanto e'
        # diventato SCOLLEGA REMOTO (e piu' stretto).
        self._partenza: tuple[QRectF, str, QFont, float] | None = None
        self._zona = QRect()      # dove si e' disegnato l'ultima volta

        self._cornice = QVariantAnimation(self)
        self._cornice.valueChanged.connect(self._su_cornice)
        self._cornice.finished.connect(self._forse_finito)
        self._contenuto = QVariantAnimation(self)
        self._contenuto.valueChanged.connect(self._su_contenuto)
        self._contenuto.finished.connect(self._forse_finito)
        # La seconda animazione di ogni verso parte in ritardo sulla prima.
        self._attesa = QTimer(self)
        self._attesa.setSingleShot(True)
        self._attesa.timeout.connect(self._secondo_tempo)
        self._poi: Callable[[], None] | None = None
        self.hide()

    # ---------------------------------------------------------------- API

    @property
    def in_vista(self) -> bool:
        """Il riquadro e' aperto, o si sta aprendo."""
        return self._velo.isVisible() or (self.isVisible() and self._apre)

    def apri(self) -> None:
        """Dal tasto al riquadro. Il riquadro dev'essere gia' preparato."""
        if self._velo.isVisible():
            return                # gia' aperto: la chiave nuova e' gia' li'
        self._foto = self._velo.grab()
        if self.isVisible() and self._apre:
            self._aggiorna()      # si sta gia' aprendo: basta la foto nuova
            return
        self._partenza = self._aspetto_tasto()
        if not self.isVisible():
            self._m = self._q = 0.0
            self._entra()
        self._apre = True
        self._ferma()
        self._anima(self._cornice, 1.0, self.APRI_MS * max(0.3, 1.0 - self._m), self.DECELERA)
        self._dopo(self.APRI_MS * self.ATTACCO * (1.0 - self._m),
                   lambda: self._anima(self._contenuto, 1.0, self.ACCENDI_MS * max(0.3, 1.0 - self._q),
                                       QEasingCurve(QEasingCurve.Type.OutCubic)))

    def chiudi(self) -> None:
        """Dal riquadro al tasto: a quello di adesso, che se il remoto e'
        stato scollegato e' tornato CONTROLLO REMOTO."""
        if self._velo.isVisible():
            self._foto = self._velo.grab()
            self._m = self._q = 1.0
            self._entra()         # prima lo strato, poi via il riquadro: nessun buco
            self._velo.hide()
        elif not (self.isVisible() and self._apre):
            return                # gia' chiuso, o si sta gia' chiudendo
        self._apre = False
        self._partenza = None
        self._ferma()
        self._anima(self._contenuto, 0.0, self.SPEGNI_MS * max(0.3, self._q),
                    QEasingCurve(QEasingCurve.Type.InQuad))
        self._dopo(self.SPEGNI_MS * 0.5 * self._q,
                   lambda: self._anima(self._cornice, 0.0, self.CHIUDI_MS * max(0.3, self._m), self.STANDARD))

    # ------------------------------------------------------------- tempo

    def _anima(self, anim: QVariantAnimation, verso: float, ms: float, curva: QEasingCurve) -> None:
        da = self._m if anim is self._cornice else self._q
        anim.stop()
        if abs(verso - da) < 1e-6:
            self._forse_finito()
            return
        anim.setStartValue(float(da))
        anim.setEndValue(float(verso))
        anim.setDuration(max(1, int(ms)))
        anim.setEasingCurve(curva)
        anim.start()

    def _dopo(self, ms: float, cosa: Callable[[], None]) -> None:
        self._poi = cosa
        self._attesa.start(max(0, int(ms)))

    def _secondo_tempo(self) -> None:
        cosa, self._poi = self._poi, None
        if cosa is not None:
            cosa()

    def _ferma(self) -> None:
        # stop() non emette finished: nessuna fine a meta' strada.
        self._cornice.stop()
        self._contenuto.stop()
        self._attesa.stop()
        self._poi = None

    def _su_cornice(self, valore: Any) -> None:
        self._m = float(valore)
        self._aggiorna()

    def _su_contenuto(self, valore: Any) -> None:
        self._q = float(valore)
        self._aggiorna()

    def _forse_finito(self) -> None:
        in_corso = QVariantAnimation.State.Running
        if (self._cornice.state() == in_corso or self._contenuto.state() == in_corso
                or self._attesa.isActive()):
            return
        if self._apre and self._m >= 1.0 and self._q >= 1.0:
            # La foto copre gia' il riquadro: mostrarlo non cambia un pixel.
            self._velo.show()
            self._velo.raise_()
            self._esci()
        elif not self._apre and self._m <= 0.0 and self._q <= 0.0:
            self._esci()

    def _entra(self) -> None:
        self._zona = QRect()
        self._aggiorna()
        self.show()
        self.raise_()
        # Il tasto lo disegna lo strato finche' dura: la cornice che parte
        # e' lui, e quello nuovo compare da se' mentre lei se ne va.
        self._tasto.hide()

    def _esci(self) -> None:
        if not self.tasto_spento:
            self._tasto.show()
        self.hide()
        self._partenza = None
        self._foto = QPixmap()

    # ----------------------------------------------------------- disegno

    def _aspetto_tasto(self) -> tuple[QRectF, str, QFont, float]:
        """Il tasto di adesso: posto, scritta, carattere, alpha della scritta."""
        t = self._tasto
        # Nascosto non sa se il mouse gli sta sopra, ma quando riappare lo
        # sapra' subito (Qt gli manda l'ingresso): si guarda il cursore.
        sopra = t.rect().contains(t.mapFromGlobal(QCursor.pos()))
        testo = TASTO_REMOTO_SOPRA if sopra else TASTO_REMOTO_ALFA[bool(self._collegato())]
        return QRectF(t.geometry()), t.text(), t.font(), testo / 255

    def _cornice_a(self, m: float, da: QRectF) -> QRectF:
        """La cornice a questo punto della strada: sempre su pixel interi,
        perche' il filo di un pixel resti netto invece di sfocarsi su due."""
        a = QRectF(self._velo.geometry())
        return QRectF(round(_tra(da.x(), a.x(), m)), round(_tra(da.y(), a.y(), m)),
                      round(_tra(da.width(), a.width(), m)), round(_tra(da.height(), a.height(), m)))

    def _aggiorna(self) -> None:
        """Ridipinge solo cio' che cambia: la cornice di prima e quella di adesso."""
        via = self._partenza or self._aspetto_tasto()
        tasto = self._tasto.geometry()
        tragitto = (via[0].toAlignedRect().united(tasto).united(self._velo.geometry())
                    .adjusted(-2, -2, 2, 2))
        if tragitto != self.geometry():
            self.setGeometry(tragitto)      # la finestra ha cambiato misura
            self._zona = QRect()
            self.update()
            return
        zona = (self._cornice_a(self._m, via[0]).toAlignedRect()
                .united(via[0].toAlignedRect()).united(tasto).adjusted(-2, -2, 2, 2))
        self.update(zona.united(self._zona).translated(-self.pos()))
        self._zona = zona

    def paintEvent(self, a0: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.translate(-QPointF(self.pos()))   # coordinate della finestra
        m, q = self._m, self._q
        ora = self._aspetto_tasto()
        via = self._partenza or ora
        r_tasto, testo_tasto, font_tasto, alfa_testo = via
        titolo, font_titolo, centro_titolo = self._velo.titolo()
        r = self._cornice_a(m, r_tasto)

        # 1. Il tasto di adesso, al suo posto, mentre la cornice se ne va (e
        #    che sparisce mentre torna, prima che ci si posi sopra).
        g = _morbido(0.35, 0.95, m)
        if g > 0.0 and not self.tasto_spento:
            rt, testo, font, a_testo = ora
            p.setFont(font)
            p.setPen(_bianco(a_testo * g))
            p.drawText(rt, Qt.AlignmentFlag.AlignCenter, testo)

        # 2. La cornice: nero pieno e il filo, che il tasto non ha e si
        #    accende per strada fino a quello del riquadro.
        p.fillRect(r, C.VOID)
        _filo(p, r, RemoteVeil.FILO_ALFA * m)

        # 3. La scritta del tasto che sale e diventa il titolo: viaggiano
        #    insieme, larghe uguali, e per strada l'una sfuma nell'altra.
        #    Anche quando e' la stessa parola (CONTROLLO REMOTO): tasto e
        #    titolo hanno corpi diversi, e cosi' ai due capi la scritta e'
        #    proprio quella del widget vero, e lo scambio non si vede.
        p.save()
        p.setClipRect(r.adjusted(1, 1, -1, -1))
        largo = _tra(QFontMetricsF(font_tasto).horizontalAdvance(testo_tasto),
                     QFontMetricsF(font_titolo).horizontalAdvance(titolo), m)
        centro = r_tasto.center() + (centro_titolo - r_tasto.center()) * m
        f = _morbido(0.1, 0.8, m)
        _scritta(p, testo_tasto, font_tasto, centro, largo, alfa_testo * (1.0 - f))
        _scritta(p, titolo, font_titolo, centro, largo, RemoteVeil.TITOLO_ALFA * f)
        p.restore()

        # 4. QR e chiave, dalla foto del riquadro: solo quello che sta sotto
        #    il titolo e dentro il filo. Filo e titolo li ha gia' disegnati lo
        #    strato: con quelli della foto sopra, durante la dissolvenza si
        #    vedeva il titolo doppio, quello che vola e quello gia' fermo.
        if q > 0.0 and not self._foto.isNull():
            dpr = self._foto.devicePixelRatio() or 1.0
            fw, fh = self._foto.width() / dpr, self._foto.height() / dpr
            sotto = self._velo.inizio_contenuto()
            x0 = round(r.center().x() - fw / 2)     # dove sarebbe la foto intera,
            y0 = round(r.center().y() - fh / 2)     # centrata nella cornice
            pezzo = QRectF(1, sotto, fw - 2, fh - 1 - sotto)
            p.save()
            p.setClipRect(r.adjusted(1, 1, -1, -1))
            p.setOpacity(q)
            p.drawPixmap(pezzo.translated(x0, y0), self._foto,
                         QRectF(pezzo.x() * dpr, pezzo.y() * dpr, pezzo.width() * dpr, pezzo.height() * dpr))
            p.restore()
        p.end()


def _scalda_qr() -> None:
    """Un QR fatto e buttato in un thread: al primo clic sul controllo remoto qrcode e' gia' caricato."""
    try:
        moduli_qr("void")
    except Exception:
        pass                     # al clic lo dira' _make_qr, se non va


# ══════════════════════════════════════════════════════════════════════
#  La chat di lato
# ══════════════════════════════════════════════════════════════════════

class TastoChat(QPushButton):
    """Il quadrato a meta' altezza sul lato destro: apre e chiude la chat.

    Disegnato a mano: in un quadrato di trenta pixel una parola non ci
    sta, e un "‹" in monospazio esce piccolo e fuori centro. Chiuso mostra
    un fumetto, aperto una freccia verso destra, cioe' da che parte se ne
    andra' il pannello. Senza contorno (chiesto dall'utente il 2026-09-28):
    c'e' solo il disegno, con gli alpha della scritta del tasto del
    controllo remoto (spento, acceso, sotto il mouse).
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        # Come il tasto del remoto: cliccarlo non toglie il cursore al prompt.
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def paintEvent(self, a0: QPaintEvent) -> None:
        p = QPainter(self)
        r = QRectF(self.rect())
        testo = TASTO_REMOTO_SOPRA if self.underMouse() else TASTO_REMOTO_ALFA[self.isChecked()]
        # Nero pieno sotto: col volto acceso il tasto gli sta sopra, e
        # trasparente ci si vedrebbero passare dentro i suoi punti.
        p.fillRect(r, C.VOID)
        if self.isDown():
            p.fillRect(r, QColor(255, 255, 255, 20))

        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        penna = QPen(_bianco(testo / 255))
        penna.setWidthF(1.0)
        penna.setCosmetic(True)
        p.setPen(penna)
        s = r.width()

        def a(x: float, y: float) -> QPointF:
            # Sul mezzo pixel: una linea di un pixel resta netta.
            return QPointF(round(x * s) + 0.5, round(y * s) + 0.5)

        if self.isChecked():
            p.drawPolyline(QPolygonF([a(0.42, 0.32), a(0.58, 0.50), a(0.42, 0.68)]))
        else:
            # Il fumetto: un rettangolo, la sua punta, due righe di testo.
            p.drawPolyline(QPolygonF([a(0.40, 0.64), a(0.27, 0.64), a(0.27, 0.30),
                                      a(0.73, 0.30), a(0.73, 0.64), a(0.50, 0.64),
                                      a(0.36, 0.75), a(0.40, 0.64)]))
            p.drawLine(a(0.36, 0.42), a(0.64, 0.42))
            p.drawLine(a(0.36, 0.52), a(0.55, 0.52))
        p.end()


class RiquadroAllegati(QWidget):
    """Il riquadro in basso a sinistra, sopra il tasto del remoto: allega i file.

    Si clicca per sceglierli, o ci si trascinano sopra. Come gli altri
    tasti non ha contorno (chiesto dall'utente il 2026-09-28): due righe di
    scritta, e la seconda dice cosa fare o come va l'analisi. Un file
    trascinato sopra lo schiarisce tutto, cosi' si vede dove lasciarlo. La
    × in alto a destra li toglie. Chi legge i file e' V.O.I.D.
    (actions/allegati.py): qui si mostra soltanto.
    """

    scegli = Signal()
    lasciati = Signal(list)      # i percorsi trascinati sopra
    tolti = Signal()

    # Cosa dice la seconda riga, e quanto e' chiara (alpha).
    STATI = {"vuoto": ("TRASCINA QUI O CLICCA", 41), "analisi": ("ANALIZZO…", 150),
             "pronto": ("CHIEDIMI PURE", 97), "errore": ("NON LETTO", 150)}

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.stato = "vuoto"
        self.nomi: list[str] = []
        self._sopra = False              # un file trascinato ci sta passando sopra
        self._k = 1.0

    def riscala(self, k: float) -> None:
        self._k = k
        self.update()

    def mostra(self, stato: str, nomi: list[str] | None = None, perche: str = "") -> None:
        self.stato = stato if stato in self.STATI else "vuoto"
        if nomi is not None:
            self.nomi = list(nomi)
        if self.stato == "vuoto":
            self.nomi = []
        suggerimento = "\n".join(self.nomi)
        if perche:
            suggerimento = f"{suggerimento}\n{perche}".strip()
        self.setToolTip(suggerimento or "Allega un file: V.O.I.D. lo legge e risponde alle domande su di lui")
        self.update()

    def _zona_togli(self) -> QRectF:
        s = 16 * self._k
        return QRectF(self.width() - s - 2, 2, s, s)

    def paintEvent(self, a0: QPaintEvent) -> None:
        p = QPainter(self)
        r = QRectF(self.rect())
        p.fillRect(r, C.VOID)
        testo_alfa = TASTO_REMOTO_SOPRA if self.underMouse() or self._sopra else TASTO_REMOTO_ALFA[False]
        if self._sopra:
            p.fillRect(r, QColor(255, 255, 255, 14))

        k = self._k
        seconda = mono(max(6, int(7 * k)), QFont.Weight.Light, 1.2 * k)
        margine = 8 * k
        largo = r.width() - 2 * margine
        if self.stato == "vuoto":
            riga = "+  ALLEGA FILE"
        elif len(self.nomi) == 1:
            riga = self.nomi[0]
        else:
            riga = f"{len(self.nomi)} FILE"
        # Le scritte di servizio larghe come quella del tasto sotto; un nome
        # di file stretto, o in 150 pixel ne resterebbero sei lettere.
        nome = self.stato != "vuoto" and len(self.nomi) == 1
        prima = mono(max(7, int(8 * k)), QFont.Weight.Normal, (0.4 if nome else 2.2) * k)
        riga = QFontMetrics(prima).elidedText(riga, Qt.TextElideMode.ElideMiddle,
                                              int(largo - (18 * k if self.stato != "vuoto" else 0)))
        detto, alfa = self.STATI[self.stato]
        p.setFont(prima)
        p.setPen(_bianco(testo_alfa / 255))
        p.drawText(QRectF(margine, r.height() * 0.14, largo, r.height() * 0.44),
                   Qt.AlignmentFlag.AlignCenter, riga)
        p.setFont(seconda)
        p.setPen(_bianco(alfa / 255))
        p.drawText(QRectF(margine, r.height() * 0.54, largo, r.height() * 0.36),
                   Qt.AlignmentFlag.AlignCenter, detto)
        if self.stato != "vuoto":
            # La × per togliere gli allegati.
            z = self._zona_togli()
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            penna = QPen(_bianco((200 if z.contains(QPointF(self.mapFromGlobal(QCursor.pos()))) else 97) / 255))
            penna.setWidthF(1.0)
            penna.setCosmetic(True)
            p.setPen(penna)
            m = z.width() * 0.3
            p.drawLine(QPointF(z.left() + m, z.top() + m), QPointF(z.right() - m, z.bottom() - m))
            p.drawLine(QPointF(z.right() - m, z.top() + m), QPointF(z.left() + m, z.bottom() - m))
        p.end()

    def event(self, a0: QEvent) -> bool:
        # Entrando e uscendo col mouse cambia la scritta; muovendosi, la ×.
        if a0 is not None and a0.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave,
                                             QEvent.Type.HoverMove):
            self.update()
        return super().event(a0)

    def mouseReleaseEvent(self, a0: Any) -> None:
        if a0 is None or a0.button() != Qt.MouseButton.LeftButton:
            return
        if self.stato != "vuoto" and self._zona_togli().contains(a0.position()):
            self.tolti.emit()
            return
        self.scegli.emit()

    def dragEnterEvent(self, a0: QDragEnterEvent) -> None:
        mime = a0.mimeData() if a0 is not None else None
        if a0 is not None and mime is not None and mime.hasUrls():
            a0.acceptProposedAction()
            self._sopra = True
            self.update()

    def dragLeaveEvent(self, a0: Any) -> None:
        self._sopra = False
        self.update()

    def dropEvent(self, a0: QDropEvent) -> None:
        self._sopra = False
        self.update()
        mime = a0.mimeData() if a0 is not None else None
        percorsi = [u.toLocalFile() for u in (mime.urls() if mime is not None else []) if u.isLocalFile()]
        if percorsi:
            self.lasciati.emit(percorsi)


class PannelloChat(Veil):
    """La chat di lato: la stessa di sotto, portata qui dentro.

    Non e' una copia. Registro e prompt sono gli stessi widget che stanno
    in basso al centro: si spostano qui quando il pannello si apre e
    tornano giu' quando si e' chiuso. Una chat sola vuol dire una storia
    sola, lo stesso punto a cui si era scorso, e il testo scritto a meta'
    che non si perde nel passaggio. Con due copie ogni riga andava scritta
    in due posti, ogni comando (Invio, /clear, PagSu) andava mandato a
    quella giusta, e prima o poi le due avrebbero detto cose diverse.

    Il filo e il nero sono quelli di Veil; dentro, il titolo come quello
    degli altri riquadri e due righe sottili che separano la chat dal
    titolo e dal prompt.
    """

    TITOLO = "CHAT"

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._k = 1.0
        self._titolo = QLabel(self.TITOLO, self)
        self._titolo.setStyleSheet("color: rgba(255,255,255,97);")
        self._log: Registro | None = None
        self._prompt: VoidPrompt | None = None
        # Dove passano le due righe sottili, in pixel dall'alto.
        self._righe = (0, 0)
        self.riscala(1.0)

    def riscala(self, k: float) -> None:
        self._k = k
        self._titolo.setFont(mono(max(7, int(9 * k)), QFont.Weight.Normal, 2.4 * k))
        self._disponi()

    def ospita(self, log: Registro, prompt: VoidPrompt) -> None:
        """Prende registro e prompt dal fondo della finestra."""
        self._log, self._prompt = log, prompt
        for wdg in (log, prompt):
            wdg.setParent(self)     # setParent nasconde: si rimostra
            wdg.metti_di_lato(True)
            wdg.show()
        self._disponi()

    def restituisci(self, dove: QWidget) -> tuple[Registro, VoidPrompt] | None:
        """Li rimette in `dove`. Finiscono in cima agli altri figli (un
        widget adottato va sopra ai fratelli): a rimetterli nella pila
        giusta ci pensa chi li riprende, che sa cosa c'e' intorno."""
        if self._log is None or self._prompt is None:
            return None
        coppia = (self._log, self._prompt)
        self._log = self._prompt = None
        for wdg in coppia:
            wdg.setParent(dove)
            wdg.metti_di_lato(False)
            wdg.show()
        return coppia

    def resizeEvent(self, a0: QResizeEvent) -> None:
        super().resizeEvent(a0)
        self._disponi()

    def _disponi(self) -> None:
        k = self._k
        w, h = self.width(), self.height()
        margine = int(20 * k)
        largo = max(1, w - 2 * margine)
        alto_titolo = int(16 * k)
        self._titolo.setGeometry(margine, margine, largo, alto_titolo)
        sopra = margine + alto_titolo + int(10 * k)
        sotto = h - margine - int(30 * k) - int(8 * k)
        if self._prompt is not None:
            alto = self._prompt.height()
            self._prompt.setGeometry(margine, h - margine - alto, largo, alto)
            sotto = h - margine - alto - int(8 * k)
        if self._log is not None:
            cima = sopra + int(12 * k)
            self._log.setGeometry(margine, cima, largo, max(1, sotto - int(10 * k) - cima))
        self._righe = (sopra, sotto)
        self.update()

    def paintEvent(self, a0: QPaintEvent) -> None:
        # Nero e filo li disegna il foglio di stile, prima di arrivare qui.
        p = QPainter(self)
        margine = int(20 * self._k)
        for y in self._righe:
            p.fillRect(margine, y, max(0, self.width() - 2 * margine), 1, C.RULE)
        p.end()


# ══════════════════════════════════════════════════════════════════════
#  Le impostazioni: l'ingranaggio in alto a destra e il suo menu
# ══════════════════════════════════════════════════════════════════════

# Le parti dell'HUD che l'indice INTERFACCIA toglie e rimette, nell'ordine
# del menu: la chiave con cui si salvano in api_keys.json, e il nome.
PARTI_INTERFACCIA = (
    ("sfera", "SFERA"),
    ("statistiche", "STATISTICHE"),
    ("allegati", "CARICA FILE"),
    ("remoto", "CONTROLLO REMOTO"),
    ("collegamento", "COLLEGAMENTO SUL DESKTOP"),
    ("chat", "CHAT"),
)

# Gli indici del menu. Un indice nuovo e' una voce qui e le sue righe in
# MenuImpostazioni._righe(). Le righe di COLLEGAMENTI sono COLLEGAMENTI di
# core/stato_collegamenti.py: chi aggiunge un servizio lo aggiunge li'.
INDICI_IMPOSTAZIONI = (("interfaccia", "INTERFACCIA"), ("collegamenti", "COLLEGAMENTI"))

# Gli unici colori dell'HUD, chiesti dall'utente il 2026-10-09: la spunta
# verde di un collegamento che risponde, la x rossa di uno che no.
VERDE_COLLEGATO = QColor(72, 214, 120)
ROSSO_SCOLLEGATO = QColor(236, 74, 74)


def leggi_interfaccia() -> dict[str, bool]:
    """Le parti dell'HUD accese e spente, come le ha lasciate l'utente.

    Stanno in api_keys.json sotto "interfaccia". Una parte che manca, o
    che non vale proprio false, e' accesa: una voce scritta male non deve
    far sparire un pezzo dell'HUD senza che l'utente l'abbia chiesto.
    """
    try:
        from config import get_config
        salvate = get_config().get("interfaccia")
    except Exception:
        salvate = None
    if not isinstance(salvate, dict):
        salvate = {}
    return {chiave: salvate.get(chiave) is not False for chiave, _ in PARTI_INTERFACCIA}


# L'ultima scelta ancora da scrivere, e chi la scrive. Vedi salva_interfaccia.
_interfaccia_da_scrivere: dict[str, bool] | None = None
_lucchetto_interfaccia = threading.Lock()


def salva_interfaccia(valori: dict[str, bool]) -> threading.Thread:
    """Scrive le parti accese e spente in api_keys.json, in un thread.

    Non nel ciclo di Qt: la scrittura e' atomica, con fsync, e al clic
    l'interruttore deve scattare subito. Con due clic svelti partono due
    thread, e l'ordine in cui arrivano al disco non e' detto: quindi ognuno
    scrive l'ULTIMA scelta, non quella del suo clic, e tenendo il lucchetto
    per tutta la scrittura. Chi arriva dopo e la trova gia' scritta non fa
    niente. Restituisce il thread, per chi deve aspettarlo (le prove).
    """
    global _interfaccia_da_scrivere
    with _lucchetto_interfaccia:
        _interfaccia_da_scrivere = {chiave: bool(valori.get(chiave, True)) for chiave, _ in PARTI_INTERFACCIA}
    lavoro = threading.Thread(target=_scrivi_interfaccia, name="salva-interfaccia", daemon=True)
    lavoro.start()
    return lavoro


def _scrivi_interfaccia() -> None:
    global _interfaccia_da_scrivere
    with _lucchetto_interfaccia:
        voluti, _interfaccia_da_scrivere = _interfaccia_da_scrivere, None
        if voluti is None:
            return
        try:
            from config import salva_impostazioni
            salva_impostazioni({"interfaccia": voluti})
        except Exception as e:
            print(f"[UI] ⚠️  Impostazioni dell'interfaccia non salvate: {e}")


class TastoImpostazioni(QPushButton):
    """L'ingranaggio in alto a destra: apre e chiude il menu delle impostazioni.

    Della famiglia del tasto della chat, che gli sta sotto sulla stessa
    colonna: stesso quadrato, disegnato a mano allo stesso modo, e come lui
    senza contorno (chiesto dall'utente il 2026-09-28). Sta sotto la chat
    di lato, che aperta arriva nel suo angolo e lo copre (vedi MainWindow).
    Mentre il menu scende l'ingranaggio gira di un dente (`giro`, in gradi,
    lo tiene la finestra): con sei denti sessanta gradi lo lasciano
    identico a prima, e chiudendo torna indietro.
    """

    DENTI = 6

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        # Come gli altri tasti: cliccarlo non toglie il cursore al prompt.
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip("Impostazioni")
        self.giro = 0.0

    def paintEvent(self, a0: QPaintEvent) -> None:
        p = QPainter(self)
        r = QRectF(self.rect())
        testo = TASTO_REMOTO_SOPRA if self.underMouse() else TASTO_REMOTO_ALFA[self.isChecked()]
        if self.isDown():
            p.fillRect(r, QColor(255, 255, 255, 20))

        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        penna = QPen(_bianco(testo / 255))
        penna.setWidthF(1.0)
        penna.setCosmetic(True)
        p.setPen(penna)
        s = r.width()
        p.translate(s / 2.0, s / 2.0)
        p.rotate(self.giro)
        # La corona: per ogni dente la base larga sul cerchio di dentro e la
        # cima piu' stretta su quello di fuori, come si ricava da una ruota.
        fuori, dentro = s * 0.32, s * 0.22
        passo = 360.0 / self.DENTI
        punti = []
        for i in range(self.DENTI):
            a = i * passo
            for gradi, raggio in ((a - 17, dentro), (a - 9, fuori), (a + 9, fuori), (a + 17, dentro)):
                rad = math.radians(gradi)
                punti.append(QPointF(raggio * math.cos(rad), raggio * math.sin(rad)))
        p.drawPolygon(QPolygonF(punti))
        p.drawEllipse(QPointF(0.0, 0.0), s * 0.09, s * 0.09)
        p.end()


class MenuImpostazioni(QWidget):
    """Il menu che scende dall'ingranaggio: gli indici, e dentro ognuno le sue voci.

    Gli indici sono due. INTERFACCIA: le sei parti dell'HUD, ognuna con il
    suo interruttore ovale che la toglie e la rimette; tutta la riga e'
    cliccabile, non solo l'interruttore, che e' largo trenta pixel.
    COLLEGAMENTI: i servizi di V.O.I.D. (core/stato_collegamenti.py), ognuno
    con una spunta verde se risponde e una x rossa se no. Ogni volta che la
    pagina si apre si controllano tutti di nuovo, per davvero e fuori dal
    ciclo di Qt: finche' un esito non arriva al suo posto gira un cerchio
    grigio, perche' ne' la spunta ne' la x sarebbero vere. Il perche' di
    ognuno lo dice il suggerimento, col mouse sopra la riga.

    Disegnato a mano, con il filo e il nero degli altri riquadri (e' un
    pannello, non un tasto: il filo gli resta). Scende dall'alto come la chat di lato (stessa
    curva), si apre sempre dagli indici, e cambiando pagina si allunga o si
    accorcia invece di saltare. Cosa accendere lo decide la finestra
    (MainWindow.mostra_parte): qui si mostra lo stato e si dice cosa e'
    stato cliccato.
    """

    cambiata = Signal(str, bool)     # una parte dell'interfaccia, accesa o spenta
    scorre = Signal(float)           # quanto e' aperto, da 0 a 1: l'ingranaggio gira con lui
    # L'esito di un collegamento, dal thread del suo controllo a quello di Qt.
    _esito_sig = Signal(str, object)

    APRI_MS = 240
    CHIUDI_MS = 180
    PAGINA_MS = 200
    POMELLO_MS = 140          # l'interruttore che scatta da una parte all'altra
    APRI = _curva(0.05, 0.7, 0.1, 1.0)
    CHIUDI = _curva(0.3, 0.0, 0.8, 0.15)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self._k = 1.0
        self.pagina = ""                  # "" sono gli indici; se no, l'indice aperto
        self.valori = {chiave: True for chiave, _ in PARTI_INTERFACCIA}
        # Dove sta disegnato il pomello di ogni interruttore: 0 a sinistra
        # (spento), 1 a destra (acceso). Insegue `valori`.
        self._pomelli = {chiave: 1.0 for chiave, _ in PARTI_INTERFACCIA}
        # L'esito di ogni collegamento; None finche' il controllo e' in corso.
        self.collegamenti: dict[str, Esito | None] = {chiave: None for chiave, _ in COLLEGAMENTI}
        self._esito_sig.connect(self.segna_collegamento)
        # Il cerchio che gira mentre si controlla: solo finche' serve.
        self._attesa = QTimer(self)
        self._attesa.setInterval(33)
        self._attesa.timeout.connect(self._gira_attesa)
        self._sopra = -1                  # la riga sotto il mouse: 0 la testata, -1 nessuna
        self._ancora: tuple[int, int] | None = None   # l'angolo in alto a destra
        self._largo = 0
        self._m = 0.0                     # 0 chiuso, 1 aperto
        self._verso = 0.0                 # dove sta andando _m
        self._alto_pagina = 0.0

        self._apertura = QVariantAnimation(self)
        self._apertura.valueChanged.connect(self._su_apertura)
        self._apertura.finished.connect(self._fine_apertura)
        self._allunga = QVariantAnimation(self)
        self._allunga.valueChanged.connect(self._su_allunga)
        self._corsa = QTimer(self)
        self._corsa.setInterval(16)
        self._corsa.timeout.connect(self._muovi_pomelli)
        self._ultimo = 0.0
        self.riscala(1.0)
        self.hide()

    # ---------------------------------------------------------------- API

    @property
    def aperto(self) -> bool:
        """Aperto, o si sta aprendo."""
        return self._verso > 0.0

    def riscala(self, k: float) -> None:
        self._k = k
        self._font_titolo = mono(max(7, int(9 * k)), QFont.Weight.Normal, 2.4 * k)
        self._font_riga = mono(max(7, int(8 * k)), QFont.Weight.Normal, 2.2 * k)
        margine, _, _, _ = self._misure()
        # Largo quanto serve alla voce piu' lunga di TUTTE le pagine: un
        # menu che cambia larghezza fra una pagina e l'altra sembra un altro.
        fm = QFontMetricsF(self._font_riga)
        voci = max(fm.horizontalAdvance(nome) for _, nome in PARTI_INTERFACCIA + INDICI_IMPOSTAZIONI + COLLEGAMENTI)
        titolo = QFontMetricsF(self._font_titolo).horizontalAdvance("IMPOSTAZIONI")
        self._largo = round(max(voci + 18 * k + self._interruttore_largo(), titolo + 30 * k,
                                220 * k) + 2 * margine)
        self._allunga.stop()
        self._alto_pagina = self._alto_di(self.pagina)
        self._metti()

    def ancora(self, destra: int, cima: int) -> None:
        """Dove si appende: il suo angolo in alto a destra."""
        self._ancora = (destra, cima)
        self._metti()

    def segna(self, chiave: str, acceso: bool) -> None:
        """Lo stato di una parte deciso da fuori: il pomello salta, non scorre."""
        if chiave in self.valori and self.valori[chiave] != acceso:
            self.valori[chiave] = acceso
            self._pomelli[chiave] = 1.0 if acceso else 0.0
            self.update()

    def apri(self) -> None:
        if self._verso == 1.0:
            return
        if self._m <= 0.0:
            # Chiuso del tutto: si riparte dagli indici. A meta' chiusura
            # invece si torna indietro da dov'e', con la pagina che c'era.
            self.pagina = ""
            self._allunga.stop()
            self._alto_pagina = self._alto_di("")
        self._verso = 1.0
        self.show()
        self.raise_()
        self._anima(1.0, self.APRI_MS, self.APRI)

    def chiudi(self) -> None:
        if self._verso == 0.0:
            return
        self._verso = 0.0
        self._anima(0.0, self.CHIUDI_MS, self.CHIUDI)

    def apri_pagina(self, pagina: str) -> None:
        """Da un indice alle sue voci, o ("") di nuovo agli indici."""
        self.pagina = pagina
        self._allunga.stop()
        self._allunga.setStartValue(float(self._alto_pagina))
        self._allunga.setEndValue(float(self._alto_di(pagina)))
        self._allunga.setDuration(self.PAGINA_MS)
        self._allunga.setEasingCurve(QEasingCurve(QEasingCurve.Type.OutCubic))
        self._allunga.start()
        # Sotto il mouse adesso c'e' un'altra riga.
        self._segna_sopra(self._riga_a(self.mapFromGlobal(QCursor.pos()).y()) if self.underMouse() else -1)
        if pagina == "collegamenti":
            self.controlla_collegamenti()
        self.update()

    def controlla_collegamenti(self) -> None:
        """Tutti i collegamenti di nuovo in verifica, e i controlli veri in sottofondo.

        Gli esiti arrivano uno alla volta, appena ognuno risponde, e si
        mettono al loro posto (segna_collegamento). Quello di prima non
        resta mentre si aspetta: potrebbe non essere piu' vero.
        """
        for chiave in self.collegamenti:
            self.collegamenti[chiave] = None
        self._attesa.start()
        stato_collegamenti.verifica_tutti(self._esito_sig.emit)
        self.update()

    def segna_collegamento(self, chiave: str, esito: Esito) -> None:
        """L'esito di un controllo: la spunta o la x, al posto del cerchio che gira."""
        if chiave not in self.collegamenti or not isinstance(esito, Esito):
            return
        self.collegamenti[chiave] = esito
        if all(e is not None for e in self.collegamenti.values()):
            self._attesa.stop()
        if self.pagina == "collegamenti" and self._sopra > 0 and QToolTip.isVisible():
            # Col suggerimento aperto su "sto controllando": ora si sa.
            QToolTip.showText(QCursor.pos(), self.perche_di(self._sopra - 1), self,
                              self._riga_rect(self._sopra - 1).toRect())
        self.update()

    def cambia(self, chiave: str) -> None:
        """Il clic su una parte: l'interruttore scatta, e la finestra lo sa."""
        acceso = not self.valori[chiave]
        self.valori[chiave] = acceso
        self._ultimo = time.monotonic()
        self._corsa.start()
        self.cambiata.emit(chiave, acceso)

    # ------------------------------------------------------------- misure

    def _misure(self) -> tuple[float, float, float, float]:
        """Margine ai lati, altezza della testata, di una riga, e il vuoto
        sopra e sotto le righe."""
        k = self._k
        return 14 * k, 34 * k, 30 * k, 6 * k

    def _interruttore_largo(self) -> float:
        return 28 * self._k

    def _righe(self, pagina: str | None = None) -> list[tuple[str, str, str]]:
        """(tipo, chiave, nome) delle righe di una pagina."""
        pagina = self.pagina if pagina is None else pagina
        if pagina == "interfaccia":
            return [("parte", chiave, nome) for chiave, nome in PARTI_INTERFACCIA]
        if pagina == "collegamenti":
            return [("collegamento", chiave, nome) for chiave, nome in COLLEGAMENTI]
        return [("indice", chiave, nome) for chiave, nome in INDICI_IMPOSTAZIONI]

    def _alto_di(self, pagina: str) -> float:
        _, testata, riga, vuoto = self._misure()
        return testata + 2 * vuoto + len(self._righe(pagina)) * riga

    def _riga_rect(self, i: int) -> QRectF:
        """La riga i (da 0), in coordinate del menu."""
        _, testata, riga, vuoto = self._misure()
        return QRectF(1, testata + vuoto + i * riga, self.width() - 2, riga)

    def _riga_a(self, y: float) -> int:
        """Cosa c'e' all'altezza y: 0 la testata, 1.. le righe, -1 niente."""
        _, testata, riga, vuoto = self._misure()
        if y < 0:
            return -1
        if y < testata:
            return 0
        i = math.floor((y - testata - vuoto) / riga)
        return i + 1 if 0 <= i < len(self._righe()) else -1

    def zona_riga(self, i: int) -> QRectF:
        """Per le prove: la riga i (da 0) della pagina aperta."""
        return self._riga_rect(i)

    def zona_interruttore(self, i: int) -> QRectF:
        """L'interruttore della riga i, in coordinate del menu."""
        rr = self._riga_rect(i)
        margine, _, _, _ = self._misure()
        w, h = self._interruttore_largo(), 14 * self._k
        return QRectF(rr.right() - margine - w + 1, rr.center().y() - h / 2, w, h)

    def zona_segno(self, i: int) -> QRectF:
        """La spunta o la x della riga i, in coordinate del menu: un cerchio
        alto quanto l'interruttore, allineato al suo bordo destro."""
        z = self.zona_interruttore(i)
        lato = z.height() + 2 * self._k
        return QRectF(z.right() - lato, z.center().y() - lato / 2, lato, lato)

    def perche_di(self, i: int) -> str:
        """Il suggerimento della riga i di COLLEGAMENTI: cosa dice il controllo."""
        righe = self._righe()
        if self.pagina != "collegamenti" or not 0 <= i < len(righe):
            return ""
        esito = self.collegamenti.get(righe[i][1])
        if esito is None:
            return "Sto controllando…"
        testo = esito.perche[:1].upper() + esito.perche[1:]
        return textwrap.fill(testo, 64)

    # -------------------------------------------------------------- tempo

    def _anima(self, verso: float, ms: int, curva: QEasingCurve) -> None:
        self._apertura.stop()     # stop() non emette finished
        if abs(verso - self._m) < 1e-6:
            self._fine_apertura()
            return
        self._apertura.setStartValue(float(self._m))
        self._apertura.setEndValue(verso)
        # Da meta' strada ci vuole meno: la velocita' resta quella.
        self._apertura.setDuration(max(1, int(ms * max(0.3, abs(verso - self._m)))))
        self._apertura.setEasingCurve(curva)
        self._apertura.start()

    def _su_apertura(self, valore: Any) -> None:
        self._m = float(valore)
        self._metti()
        self.scorre.emit(self._m)

    def _fine_apertura(self) -> None:
        if self._verso == 0.0 and self._m <= 0.0:
            self._sopra = -1
            self._attesa.stop()
            self.hide()

    def _gira_attesa(self) -> None:
        """Il cerchio che gira, finche' c'e' un controllo in corso da far vedere."""
        if self.pagina != "collegamenti" or self.isHidden() \
                or all(e is not None for e in self.collegamenti.values()):
            self._attesa.stop()
        self.update()

    def _su_allunga(self, valore: Any) -> None:
        self._alto_pagina = float(valore)
        self._metti()

    def _muovi_pomelli(self) -> None:
        """I pomelli verso il loro lato, a velocita' costante nel tempo."""
        ora = time.monotonic()
        passo = (ora - self._ultimo) * 1000.0 / self.POMELLO_MS
        self._ultimo = ora
        fermi = True
        for chiave, t in self._pomelli.items():
            voluto = 1.0 if self.valori[chiave] else 0.0
            if t != voluto:
                t = min(voluto, t + passo) if voluto > t else max(voluto, t - passo)
                self._pomelli[chiave] = t
                fermi = fermi and t == voluto
        if fermi:
            self._corsa.stop()
        self.update()

    def _metti(self) -> None:
        if self._ancora is None:
            return
        destra, cima = self._ancora
        alto = max(1, round(self._m * self._alto_pagina))
        self.setGeometry(destra - self._largo, cima, self._largo, alto)
        self.update()

    # ------------------------------------------------------------- disegno

    def paintEvent(self, a0: QPaintEvent) -> None:
        p = QPainter(self)
        r = QRectF(self.rect())
        k = self._k
        margine, testata, _, _ = self._misure()
        p.fillRect(r, C.VOID)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        # La testata: IMPOSTAZIONI fra gli indici; dentro un indice la
        # freccia per tornare indietro, e il suo nome.
        zona = QRectF(margine, 0, r.width() - 2 * margine, testata)
        if self.pagina:
            alfa = TASTO_REMOTO_SOPRA if self._sopra == 0 else TASTO_REMOTO_ALFA[True]
            self._freccia(p, QPointF(margine + 3 * k, testata / 2), -1, alfa)
            zona.adjust(16 * k, 0, 0, 0)
            nome = dict(INDICI_IMPOSTAZIONI).get(self.pagina, self.pagina.upper())
        else:
            alfa, nome = 97, "IMPOSTAZIONI"
        p.setFont(self._font_titolo)
        p.setPen(_bianco(alfa / 255))
        p.drawText(zona, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, nome)
        p.fillRect(QRectF(margine, testata, r.width() - 2 * margine, 1), C.RULE)

        p.setFont(self._font_riga)
        for i, (tipo, chiave, nome) in enumerate(self._righe()):
            rr = self._riga_rect(i)
            if rr.top() >= r.height():
                break                 # sotto il bordo della tendina
            sopra = self._sopra == i + 1
            if sopra:
                p.fillRect(rr, QColor(255, 255, 255, 12))
            if tipo == "parte":
                t = _morbido(0.0, 1.0, self._pomelli[chiave])
                alfa = TASTO_REMOTO_SOPRA if sopra else _tra(97, 200, t)
            else:
                t = 0.0
                alfa = TASTO_REMOTO_SOPRA if sopra else TASTO_REMOTO_ALFA[True]
            p.setPen(_bianco(alfa / 255))
            p.drawText(QRectF(margine, rr.y(), rr.width() - 2 * margine, rr.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, nome)
            if tipo == "parte":
                self._interruttore(p, self.zona_interruttore(i), t, sopra)
            elif tipo == "collegamento":
                self._segno(p, self.zona_segno(i), self.collegamenti.get(chiave))
            else:
                self._freccia(p, QPointF(rr.right() - margine - 3 * k, rr.center().y()), +1, alfa)

        # Il filo per ultimo: mentre la tendina scende, il bordo basso e' li'.
        _filo(p, r, 38 / 255)
        p.end()

    def _freccia(self, p: QPainter, punta: QPointF, verso: int, alfa: float) -> None:
        """Una freccia sottile: verso destra (+1) per entrare, sinistra (-1) per tornare."""
        k = self._k
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        penna = QPen(_bianco(alfa / 255))
        penna.setWidthF(1.0)
        penna.setCosmetic(True)
        p.setPen(penna)
        dx, dy = 3.5 * k * verso, 5.0 * k
        p.drawPolyline(QPolygonF([QPointF(punta.x() - dx, punta.y() - dy), punta,
                                  QPointF(punta.x() - dx, punta.y() + dy)]))
        p.restore()

    def _interruttore(self, p: QPainter, z: QRectF, t: float, sopra: bool) -> None:
        """L'interruttore ovale: spento vuoto col pomello a sinistra, acceso
        pieno col pomello a destra e piu' chiaro. `t` e' dove sta il
        pomello: mentre scatta anche i colori stanno a meta'."""
        k = self._k
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        raggio = z.height() / 2
        penna = QPen(_bianco(min(255.0, _tra(70, 170, t) + (50 if sopra else 0)) / 255))
        penna.setWidthF(1.0)
        penna.setCosmetic(True)
        p.setPen(penna)
        p.setBrush(_bianco(_tra(0, 46, t) / 255))
        p.drawRoundedRect(z.adjusted(0.5, 0.5, -0.5, -0.5), raggio, raggio)
        d = z.height() - 6 * k
        cx = _tra(z.left() + raggio, z.right() - raggio, t)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_bianco(_tra(97, 235, t) / 255))
        p.drawEllipse(QPointF(cx, z.center().y()), d / 2, d / 2)
        p.restore()

    def _segno(self, p: QPainter, z: QRectF, esito: Esito | None) -> None:
        """Lo stato di un collegamento: la spunta verde in un cerchio se
        risponde, la x rossa se no, e un cerchio grigio con un arco che gira
        mentre il controllo e' in corso."""
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        centro = z.center()
        raggio = z.height() / 2 - 0.5
        cerchio = QRectF(centro.x() - raggio, centro.y() - raggio, 2 * raggio, 2 * raggio)
        penna = QPen()
        penna.setWidthF(1.0)
        penna.setCosmetic(True)
        if esito is None:
            penna.setColor(_bianco(50 / 255))
            p.setPen(penna)
            p.drawEllipse(cerchio)
            penna.setColor(_bianco(190 / 255))
            p.setPen(penna)
            # Un giro ogni 0,9 s, in senso orario (Qt conta gli angoli al contrario).
            inizio = -(time.monotonic() / 0.9 * 360.0) % 360.0
            p.drawArc(cerchio, round(inizio * 16), 100 * 16)
            p.restore()
            return

        colore = VERDE_COLLEGATO if esito.collegato else ROSSO_SCOLLEGATO
        fondo = QColor(colore)
        fondo.setAlpha(46)
        penna.setColor(colore)
        p.setPen(penna)
        p.setBrush(fondo)
        p.drawEllipse(cerchio)
        segno = QPen(colore)
        segno.setWidthF(max(1.4, 1.6 * self._k))
        segno.setCapStyle(Qt.PenCapStyle.RoundCap)
        segno.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(segno)
        p.setBrush(Qt.BrushStyle.NoBrush)
        x, y, r = centro.x(), centro.y(), raggio
        if esito.collegato:
            p.drawPolyline(QPolygonF([QPointF(x - 0.45 * r, y + 0.02 * r), QPointF(x - 0.12 * r, y + 0.36 * r),
                                      QPointF(x + 0.47 * r, y - 0.34 * r)]))
        else:
            d = 0.36 * r
            p.drawLine(QPointF(x - d, y - d), QPointF(x + d, y + d))
            p.drawLine(QPointF(x - d, y + d), QPointF(x + d, y - d))
        p.restore()

    # ------------------------------------------------------------- mouse

    def _segna_sopra(self, i: int) -> None:
        if i == self._sopra:
            return
        self._sopra = i
        # La mano solo dove un clic fa qualcosa: la testata degli indici no,
        # e i collegamenti nemmeno (si guardano, col perche' nel suggerimento).
        cliccabile = (i > 0 and self.pagina != "collegamenti") or (i == 0 and bool(self.pagina))
        self.setCursor(Qt.CursorShape.PointingHandCursor if cliccabile else Qt.CursorShape.ArrowCursor)
        if self.pagina == "collegamenti" and QToolTip.isVisible():
            # Il suggerimento aperto e' di un'altra riga: si cambia con lei.
            if i > 0:
                QToolTip.showText(QCursor.pos(), self.perche_di(i - 1), self, self._riga_rect(i - 1).toRect())
            else:
                QToolTip.hideText()
        self.update()

    def event(self, e: QEvent) -> bool:
        """Il suggerimento di una riga di COLLEGAMENTI: perche' e' verde o rossa."""
        if e.type() == QEvent.Type.ToolTip and isinstance(e, QHelpEvent):
            i = self._riga_a(e.pos().y())
            testo = self.perche_di(i - 1) if i > 0 else ""
            if testo:
                QToolTip.showText(e.globalPos(), testo, self, self._riga_rect(i - 1).toRect())
            else:
                QToolTip.hideText()
                e.ignore()
            return True
        return super().event(e)

    def mouseMoveEvent(self, a0: QMouseEvent) -> None:
        if a0 is not None:
            self._segna_sopra(self._riga_a(a0.position().y()))

    def leaveEvent(self, a0: QEvent) -> None:
        self._segna_sopra(-1)
        super().leaveEvent(a0)

    def mousePressEvent(self, a0: QMouseEvent) -> None:
        if a0 is not None:
            a0.accept()               # il clic e' del menu, non di chi gli sta sotto

    def mouseReleaseEvent(self, a0: QMouseEvent) -> None:
        if a0 is None or a0.button() != Qt.MouseButton.LeftButton:
            return
        i = self._riga_a(a0.position().y())
        if i == 0 and self.pagina:
            self.apri_pagina("")
            return
        righe = self._righe()
        if 1 <= i <= len(righe):
            tipo, chiave, _ = righe[i - 1]
            if tipo == "indice":
                self.apri_pagina(chiave)
            elif tipo == "parte":
                self.cambia(chiave)


class SetupVeil(Veil):
    """Primo avvio: la chiave API di Gemini.

    Chiedeva anche il sistema operativo; V.O.I.D. gira solo su Windows, e
    la domanda non serviva piu' a niente.
    """

    done = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        colonna = QVBoxLayout(self)
        colonna.setContentsMargins(30, 26, 30, 26)
        colonna.setSpacing(12)

        titolo = QLabel("CONFIGURAZIONE INIZIALE")
        titolo.setFont(mono(9, QFont.Weight.Normal, 2.4))
        titolo.setStyleSheet("color: rgba(255,255,255,97);")

        spiegazione = QLabel("Incolla la chiave API di Google Gemini.")
        spiegazione.setFont(mono(10, QFont.Weight.Light))
        spiegazione.setStyleSheet("color: rgba(255,255,255,150);")

        self._key = QLineEdit()
        self._key.setFont(mono(11, QFont.Weight.Light))
        self._key.setStyleSheet("QLineEdit { background: transparent; border: 0;"
                                " border-bottom: 1px solid rgba(255,255,255,38);"
                                " color: rgba(255,255,255,235); padding: 6px 0; }")
        self._key.setPlaceholderText("AIza...")
        self._key.returnPressed.connect(self._submit)

        self._go = QPushButton("AVVIA")
        self._go.setFont(mono(9, QFont.Weight.Normal, 2.4))
        self._go.setCursor(Qt.CursorShape.PointingHandCursor)
        # Senza contorno, come i tasti dell'HUD: solo la scritta.
        self._go.setStyleSheet(
            "QPushButton { background: transparent; border: none;"
            " color: rgba(255,255,255,220); padding: 9px 0; }"
            "QPushButton:hover { color: #ffffff; }"
        )
        self._go.clicked.connect(self._submit)

        self._err = QLabel("")
        self._err.setFont(mono(9, QFont.Weight.Light))
        self._err.setStyleSheet("color: rgba(255,255,255,150);")

        for parte in (titolo, spiegazione, self._key, self._go, self._err):
            colonna.addWidget(parte)

    # Le chiavi di Gemini sono lunghe 39 caratteri: sotto i 20 e' un incollato a meta'.
    CHIAVE_MINIMA = 20

    def _submit(self) -> None:
        chiave = self._key.text().strip()
        if len(chiave) < self.CHIAVE_MINIMA:
            self._err.setText("Chiave troppo corta — controlla e riprova.")
        else:
            self.done.emit(chiave)


# ══════════════════════════════════════════════════════════════════════
#  Finestra
# ══════════════════════════════════════════════════════════════════════
class MainWindow(QMainWindow):
    # Tutti i segnali servono a passare dal thread di VoidLive a quello Qt.
    _state_sig      = Signal(str)
    _log_sig        = Signal(str)
    _content_sig    = Signal(str, str)
    _reconfig_sig   = Signal()
    _camera_sig     = Signal(QImage)
    _cam_stream_sig = Signal(bool)
    _phone_sig      = Signal()
    _metrics_sig    = Signal(dict)
    _wake_sig       = Signal()
    _volto_sig      = Signal(bool)
    _desktop_sig    = Signal(bool, str)
    _allegati_sig   = Signal(str, list, str)

    # Etichette di stato: come V.O.I.D. si presenta all'utente.
    # In RISPOSTA l'energia di fondo resta bassa di proposito: il movimento
    # deve venire dall'inviluppo della voce, non da un'agitazione costante.
    STATES = {
        "DORMANT":   ("DI' OK VOID",  0.00, 0.40),
        "LISTENING": ("IN ASCOLTO",   0.00, 1.00),
        "THINKING":  ("ELABORAZIONE", 0.28, 1.00),
        "SPEAKING":  ("RISPOSTA",     0.08, 1.00),
        "SCANNING":  ("SCANSIONE",    0.70, 1.15),
        "SLEEPING":  ("SOSPESO",      0.00, 0.45),
        # Solo per le riconnessioni VERE: un guasto, o un'attesa che cresce.
        # Il rinnovo di fine vita (la Live API chiude ogni ~188 s) si riapre
        # subito e non si mostra: vedi `silenziosa` in main.py/run(). Senza
        # questa distinzione un guasto e un riposo si vedevano uguali.
        "RECONNECTING": ("RICONNESSIONE", 0.20, 0.75),
    }

    # La finestra su cui sono state scelte tutte le misure. Da qui in poi
    # e' solo una proporzione: a schermo intero non si aggiunge spazio
    # vuoto intorno a scritte rimaste piccole, cresce tutto insieme.
    LARGA_BASE = 1180
    ALTA_BASE  = 820

    # La scritta del tasto in basso a sinistra: scollegato, collegato.
    TASTO_REMOTO = {False: "CONTROLLO REMOTO", True: "SCOLLEGA REMOTO"}
    # E quella del tasto in basso a destra: il collegamento sul desktop che
    # avvia V.O.I.D. senza VS Code (core/collegamento.py). Manca, c'e'.
    TASTO_DESKTOP = {False: "CREA COLLEGAMENTO", True: "SUL DESKTOP"}

    # La chat di lato scende come una tendina: svelta a partire, piano ad
    # arrivare (la stessa curva dell'espansione del remoto). Chiudendo
    # accelera verso il bordo, come qualcosa che se ne va.
    CHAT_APRI_MS = 320
    CHAT_CHIUDI_MS = 240
    CHAT_APRI = _curva(0.05, 0.7, 0.1, 1.0)
    CHAT_CHIUDI = _curva(0.3, 0.0, 0.8, 0.15)

    @staticmethod
    def _stile_tasto_remoto(collegato: bool) -> str:
        """Spento come le altre scritte di servizio; acceso piu' chiaro, cosi'
        si vede a colpo d'occhio che il telefono puo' entrare. Senza
        contorno: si vede solo la scritta. `border: none` va scritto lo
        stesso, o Qt torna al tasto di sistema, cornice compresa."""
        return ("QPushButton { background: transparent; border: none;"
                f" color: rgba(255,255,255,{TASTO_REMOTO_ALFA[collegato]}); padding: 0; }}"
                f"QPushButton:hover {{ color: rgba(255,255,255,{TASTO_REMOTO_SOPRA}); }}"
                "QPushButton:pressed { background: rgba(255,255,255,20); }")

    def __init__(self) -> None:
        super().__init__()
        self._k = 1.0
        self.setWindowTitle("V.O.I.D. — ABYSS VII")
        self.setMinimumSize(720, 560)
        self.resize(1180, 820)
        self.setAcceptDrops(True)
        self.setStyleSheet("QMainWindow { background: #000000; }")

        # --- callback verso VoidLive -------------------------------
        self.on_text_command = None
        self.on_remote_clicked = None
        # Scollegare il controllo remoto: VoidLive spegne Tailscale.
        self.on_remote_disconnect = None
        self.on_interrupt = None
        # Chi accende e spegne la modalità umana: il tasto F3 e il comando
        # scritto passano da qui, la voce passa dal tool human_mode.
        self.on_human_mode = None
        # I file allegati nel riquadro in basso a sinistra: VoidLive li fa
        # leggere (actions/allegati.py). Una lista di percorsi; e il clic
        # sulla × che li toglie.
        self.on_allegati = None
        self.on_allegati_tolti = None
        # Una parte dell'HUD tolta o rimessa dal menu delle impostazioni:
        # riceve tutte le parti, {chiave: accesa}. La collega
        # VoidUI.carica_interfaccia, che le salva.
        self.on_interfaccia: Callable[[dict[str, bool]], object] | None = None
        # Le parti accese, che si vedono (PARTI_INTERFACCIA). Si parte
        # tutte accese: quelle scelte dall'utente arrivano dopo, da fuori.
        self._parti = {chiave: True for chiave, _ in PARTI_INTERFACCIA}

        self._muted = False
        self._state = "LISTENING"
        self._current_file: str | None = None

        root = QWidget()
        root.setStyleSheet("background: #000000;")
        self.setCentralWidget(root)

        # --- nucleo ---------------------------------------------------
        self._mesh = FlowMesh(root)
        # La stessa massa, da sola nell'angolo dello schermo, quando si
        # chiama V.O.I.D. con l'HUD dietro (ui_sfera.py). E' una finestra a
        # parte, senza genitore: resta visibile anche con l'HUD ridotto a icona.
        self._sfera_angolo = SferaAngolo(self._mesh)

        # --- il volto della modalità umana ---------------------------
        # Sta sopra la mesh e la copre: i due non si vedono mai insieme.
        self._volto = VoltoUmano(root)

        # --- alto: orologio e marchio ---------------------------------
        self._clock = QLabel("--:--:--", root)
        # I corpi di base: riapplicati a ogni ridimensionamento in _riscala().
        self._clock.setFont(mono(19, QFont.Weight.ExtraLight, 7.0))
        self._clock.setStyleSheet("color: rgba(255,255,255,97);")
        self._clock.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._mark = QLabel("V.O.I.D.", root)
        self._mark.setFont(mono(8, QFont.Weight.Normal, 7.4))
        self._mark.setStyleSheet("color: rgba(255,255,255,41);")
        self._mark.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # --- basso: prompt, stato, log --------------------------------
        self._prompt = VoidPrompt(root)
        self._prompt.submitted.connect(self._on_submit)
        self._prompt.typed.connect(self._mesh.bump)

        self._status = QLabel("", root)
        self._status.setFont(mono(8, QFont.Weight.Normal, 3.4))
        self._status.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._log = Registro(root)

        # --- monitor di sistema ---------------------------------------
        self._left_panel = self._build_left_panel(root)

        # --- camera ---------------------------------------------------
        self._cam = QLabel(root)
        self._cam.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cam.setStyleSheet("border: 1px solid rgba(255,255,255,38);")
        self._cam.hide()
        self._cam_stop = threading.Event()

        # --- controllo remoto -----------------------------------------
        # La prima interfaccia aveva un tasto; la riscrittura aveva
        # lasciato solo F2 e /remote, che chi non li conosce non trova.
        # In basso a sinistra: a destra, a meta' altezza, c'e' il tasto
        # della chat, e in basso a destra il riquadro dei contenuti.
        # Niente fuoco: cliccarlo non deve togliere il cursore al prompt.
        # E' un interruttore: collega il controllo remoto (e Tailscale con
        # lui), e lo stesso tasto, che allora dice SCOLLEGA, lo scollega.
        self._remoto_collegato = False
        self._remote_btn = QPushButton(self.TASTO_REMOTO[False], root)
        self._remote_btn.setFont(mono(8, QFont.Weight.Normal, 2.2))
        self._remote_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._remote_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remote_btn.setStyleSheet(self._stile_tasto_remoto(False))
        self._remote_btn.clicked.connect(self._toggle_remote)

        # --- collegamento sul desktop ---------------------------------
        # Nell'angolo in basso a destra, gemello di quello del remoto.
        # Prima della chat di lato: quando si apre, il pannello lo copre.
        self._collegamento_in_corso = False
        self._desktop_btn = QPushButton(self.TASTO_DESKTOP[False], root)
        self._desktop_btn.setFont(mono(8, QFont.Weight.Normal, 2.2))
        self._desktop_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._desktop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._desktop_btn.setStyleSheet(self._stile_tasto_remoto(False))
        self._desktop_btn.clicked.connect(self._crea_collegamento)

        # --- allegati -------------------------------------------------
        # Sopra il tasto del remoto: si clicca per scegliere i file, o ce li
        # si trascina (vanno bene anche in un punto qualunque della
        # finestra). Prima c'era solo il trascinamento sulla finestra, che
        # nessuno sapeva, e un nome in mezzo allo schermo; e V.O.I.D. non ne
        # sapeva niente finche' non glielo si diceva.
        self._riquadro_allegati = RiquadroAllegati(root)
        self._riquadro_allegati.scegli.connect(self._scegli_allegati)
        self._riquadro_allegati.lasciati.connect(self._allega)
        self._riquadro_allegati.tolti.connect(self._togli_allegati)
        self._riquadro_allegati.mostra("vuoto")

        # --- chat di lato ---------------------------------------------
        # Prima dei riquadri: il controllo remoto e il primo setup, che
        # stanno al centro, in una finestra stretta devono starle sopra.
        self._chat_aperta = False     # dove si sta andando
        self._chat_di_lato = False    # dove stanno davvero registro e prompt
        self._chat_m = 0.0            # 0 fuori dalla finestra, 1 al suo posto
        self._pannello_chat = PannelloChat(root)
        self._tasto_chat = TastoChat(root)
        self._tasto_chat.clicked.connect(self._toggle_chat)
        self._scorri_chat = QVariantAnimation(self)
        self._scorri_chat.valueChanged.connect(self._su_scorri_chat)
        self._scorri_chat.finished.connect(self._fine_scorri_chat)

        # --- strati effimeri ------------------------------------------
        self._content_veil = ContentVeil(root)
        self._content_veil.on_visibility = self._layout_bottom
        self._remote_veil = RemoteVeil(root)
        self._setup_veil = SetupVeil(root)
        self._setup_veil.done.connect(self._on_setup_done)
        # Il riquadro del controllo remoto esce dal tasto e ci rientra.
        # Costruito per ultimo: mentre si muove sta sopra a tutto.
        self._espansione = EspansioneRemota(self._remote_btn, self._remote_veil,
                                            lambda: self._remoto_collegato, root)
        # Il primo QR costava 57 ms, quasi tutti per importare qrcode e
        # Pillow: fermi sul clic, prima che l'animazione parta. Si importano
        # adesso, in un thread, e al clic ne restano 5.
        threading.Thread(target=_scalda_qr, name="scalda-qr", daemon=True).start()

        # --- impostazioni ---------------------------------------------
        # L'ingranaggio in alto a destra e il menu che scende da lui. Il
        # menu, costruito dopo tutto il resto, aperto sta sopra a tutto.
        # L'ingranaggio invece sta sotto la chat di lato: aperta, arriva fino
        # al suo angolo e lo copre (chiesto dall'utente il 2026-09-28).
        self._tasto_impostazioni = TastoImpostazioni(root)
        self._tasto_impostazioni.stackUnder(self._pannello_chat)
        self._tasto_impostazioni.clicked.connect(self._toggle_impostazioni)
        self._menu_impostazioni = MenuImpostazioni(root)
        self._menu_impostazioni.cambiata.connect(self._su_parte_cambiata)
        self._menu_impostazioni.scorre.connect(self._su_scorri_menu)

        # --- segnali --------------------------------------------------
        self._state_sig.connect(self._apply_state)
        self._log_sig.connect(self._append_log)
        self._content_sig.connect(self._content_veil.show_content)
        self._reconfig_sig.connect(self._show_setup)
        self._camera_sig.connect(self._mostra_fotogramma)
        self._cam_stream_sig.connect(self._cam.setVisible)
        self._metrics_sig.connect(self.set_metrics)
        self._phone_sig.connect(
            lambda: self._append_log("SYS: Telefono collegato.")
        )
        self._wake_sig.connect(self._mesh.surge)
        self._wake_sig.connect(self._su_richiamo)
        self._volto_sig.connect(self._mostra_volto)
        self._desktop_sig.connect(self._segna_desktop)
        self._allegati_sig.connect(self._riquadro_allegati.mostra)
        # C'e' gia' il collegamento? Si guarda in un thread: leggerlo passa
        # da COM, e il primo Dispatch non deve fermare la prima schermata.
        self._guarda_collegamento(crea=False)

        # --- scorciatoie ----------------------------------------------
        for seq, slot in (
            ("F2", self._show_remote),
            ("F3", self._toggle_umano),
            ("F4", self._toggle_mute),
            ("F11", self._toggle_fullscreen),
            ("Escape", self._on_escape),
            # Il fuoco sta sempre nel prompt, che PagSu e PagGiu' non li
            # usa: si possono dare alla chat senza rubare niente a chi scrive.
            ("PgUp", lambda: self._log.scorri_pagina(+1)),
            ("PgDown", lambda: self._log.scorri_pagina(-1)),
        ):
            QShortcut(QKeySequence(seq), self).activated.connect(slot)

        # --- orologio -------------------------------------------------
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._tick_clock)
        self._clock_timer.start(1000)
        self._tick_clock()

        # L'ultimo stato chiesto dal thread di VoidLive: vedi chiedi_stato().
        self._stato_lucchetto = threading.Lock()
        self._stato_chiesto = "DORMANT"
        self._apply_state("DORMANT")
        self._prompt.setFocus()

        # --- primo avvio ----------------------------------------------
        self._ready = self._chiave_presente()
        if not self._ready:
            QTimer.singleShot(120, self._show_setup)

    # ------------------------------------------------------------ layout

    def _riscala(self, w: int, h: int) -> float:
        """Quanto e' grande la finestra rispetto a quella di riferimento.

        Si prende il lato che sta piu' stretto, cosi' niente esce dai bordi
        quando le proporzioni cambiano. Il minimo evita che su una finestra
        molto piccola le scritte diventino illeggibili, il massimo che su
        un monitor enorme diventino un cartellone.
        """
        k = min(w / self.LARGA_BASE, h / self.ALTA_BASE)
        k = max(0.80, min(2.20, k))
        if abs(k - self._k) < 0.01:
            return self._k              # niente da rifare
        self._k = k

        self._clock.setFont(mono(max(9, int(19 * k)),
                                 QFont.Weight.ExtraLight, 7.0 * k))
        self._mark.setFont(mono(max(7, int(8 * k)),
                                QFont.Weight.Normal, 7.4 * k))
        self._status.setFont(mono(max(7, int(8 * k)),
                                  QFont.Weight.Normal, 3.4 * k))
        self._log.riscala(k)
        self._riquadro_allegati.riscala(k)
        self._remote_btn.setFont(mono(max(7, int(8 * k)),
                                      QFont.Weight.Normal, 2.2 * k))
        self._desktop_btn.setFont(mono(max(7, int(8 * k)),
                                       QFont.Weight.Normal, 2.2 * k))
        self._prompt.riscala(k)
        self._riscala_pannello(k)
        self._pannello_chat.riscala(k)
        self._menu_impostazioni.riscala(k)
        return k

    def resizeEvent(self, a0: QResizeEvent) -> None:
        super().resizeEvent(a0)
        cw = self.centralWidget()
        if cw is None:
            return
        w, h = cw.width(), cw.height()
        k = self._riscala(w, h)

        self._clock.setGeometry(0, int(h * 0.06), w, int(30 * k))
        self._mark.setGeometry(0, int(h * 0.06) + int(34 * k), w, int(14 * k))

        # A sinistra, all'altezza della massa: sotto l'orologio, sopra
        # l'anteprima della camera, lontano dal riquadro dei contenuti.
        # Centrato sulla propria altezza, cosi' resta in mezzo alla
        # colonna qualunque sia la finestra.
        pw = int(168 * k)
        ph = int(210 * k)
        self._left_panel.setGeometry(int(34 * k), (h - ph) // 2, pw, ph)

        # Widget più largo del disegno: le sillabe forti hanno spazio per
        # espandersi senza toccare i bordi. Centro un po' più in alto del
        # mezzo, così il picco non arriva mai sotto al prompt.
        side = int(min(w, h) * 0.62)
        self._mesh.setGeometry((w - side) // 2, int(h * 0.42) - side // 2,
                               side, side)

        # Il volto prende tutta la larghezza ma comincia sotto l'orologio e
        # finisce sopra il prompt: sta al posto della massa, non al posto
        # dell'interfaccia. Dentro questo riquadro si dimensiona da solo.
        #
        # Il fondo e' legato alla colonna in basso (_layout_bottom: il
        # prompt comincia a 0.72), non scelto a parte: prima
        # arrivava a 0.74 e il riquadro, che e' opaco, copriva il prompt.
        # Il busto e' tagliato proprio sul bordo basso del riquadro, quindi
        # anche i punti della dissolvenza finivano sopra la chat.
        fondo = int(h * 0.685) - int(8 * self._k)
        cima = int(h * 0.12)
        self._volto.setGeometry(0, cima, w, max(1, fondo - cima))
        if self._volto.acceso:
            # A modalità accesa la massa è nascosta ma si è spostata
            # comunque: il volto deve sapere dove tornare, chiudendo.
            self._volto.aggiorna_sfera(*self._sfera_mesh())

        # Prima della colonna in basso, che si misura sulla loro larghezza.
        self._metti_tasto_remoto(w, h)
        self._metti_tasto_desktop(w, h)
        self._metti_allegati()
        self._metti_camera()

        # Chat di lato, il suo tasto e il riquadro dei contenuti, che si
        # sposta quando lei e' aperta.
        self._disponi_chat(w, h)
        self._metti_impostazioni(w)
        self._remote_veil.setGeometry((w - 330) // 2, (h - 400) // 2, 330, 400)
        self._setup_veil.setGeometry((w - 430) // 2, (h - 320) // 2, 430, 320)

        # Per ultima: si misura sul riquadro dei contenuti, che adesso e'
        # al suo posto (prima si misurava su quello di prima del resize).
        self._layout_bottom(w, h)

    def _metti_tasto_remoto(self, w: int, h: int) -> None:
        """Nell'angolo in basso a sinistra, con lo stesso margine del
        riquadro dei contenuti in quello di destra.

        Largo quanto la sua scritta: si rifa' anche quando cambia fra
        CONTROLLO REMOTO e SCOLLEGA REMOTO, non solo al ridimensionamento.
        """
        k = self._k
        margine = int(22 * k)
        bw = (QFontMetrics(self._remote_btn.font())
              .horizontalAdvance(self._remote_btn.text()) + int(28 * k))
        bh = int(26 * k)
        self._remote_btn.setGeometry(margine, h - bh - margine, bw, bh)

    def _metti_allegati(self) -> None:
        """Il riquadro degli allegati, appoggiato sopra il tasto del remoto.

        Largo quanto il tasto quando dice CONTROLLO REMOTO, allineato a lui;
        e' anche dentro la riserva che la chat lascia da quella parte
        (_layout_bottom), quindi il registro non gli passa mai sotto. Non
        segue il tasto quando diventa SCOLLEGA REMOTO, piu' stretto: un
        riquadro che cambia misura da solo sembra un guasto.

        Col tasto del remoto tolto dalle impostazioni scende al suo posto,
        nell'angolo.
        """
        k = self._k
        margine = int(22 * k)
        aw = (QFontMetrics(self._remote_btn.font()).horizontalAdvance(self.TASTO_REMOTO[False])
              + int(28 * k))
        ah = int(44 * k)
        if self._parti["remoto"]:
            fondo = self._remote_btn.y() - int(10 * k)
        else:
            fondo = self._remote_btn.y() + self._remote_btn.height()
        self._riquadro_allegati.setGeometry(margine, fondo - ah, aw, ah)

    def _metti_camera(self) -> None:
        """L'anteprima della camera, appoggiata sulla colonna in basso a
        sinistra: sopra gli allegati, o sopra il tasto del remoto se gli
        allegati sono tolti, o nell'angolo se mancano tutti e due.
        L'angolo in basso a destra e' del riquadro dei contenuti.
        """
        k = self._k
        margine = int(22 * k)
        if self._parti["allegati"]:
            cima = self._riquadro_allegati.y()
        elif self._parti["remoto"]:
            cima = self._remote_btn.y()
        else:
            cima = self._remote_btn.y() + self._remote_btn.height() + int(10 * k)
        alto = int(180 * k)
        self._cam.setGeometry(margine, cima - int(10 * k) - alto, int(240 * k), alto)

    def _metti_impostazioni(self, w: int) -> None:
        """L'ingranaggio in alto a destra, sulla colonna del tasto della
        chat (stessa misura, stesso margine), e il menu appeso sotto di
        lui, allineato al suo bordo destro."""
        k = self._k
        margine = int(22 * k)
        s = int(30 * k)
        self._tasto_impostazioni.setGeometry(w - margine - s, margine, s, s)
        self._menu_impostazioni.ancora(w - margine, margine + s + int(8 * k))

    def _metti_tasto_desktop(self, w: int | None = None, h: int | None = None) -> None:
        """Nell'angolo in basso a destra, come il remoto in quello a sinistra.

        Largo quanto la sua scritta: si rifa' quando cambia fra CREA
        COLLEGAMENTO e SUL DESKTOP.
        """
        cw = self.centralWidget()
        if cw is None:
            return
        w = cw.width() if w is None else w
        h = cw.height() if h is None else h
        k = self._k
        margine = int(22 * k)
        bw = (QFontMetrics(self._desktop_btn.font())
              .horizontalAdvance(self._desktop_btn.text()) + int(28 * k))
        bh = int(26 * k)
        self._desktop_btn.setGeometry(w - bw - margine, h - bh - margine, bw, bh)

    def _disponi_chat(self, w: int | None = None, h: int | None = None) -> None:
        """Pannello della chat, il suo tasto e il riquadro dei contenuti.

        Si rifa' a ogni fotogramma della tendina, non solo al
        ridimensionamento: il tasto viaggia attaccato al bordo sinistro del
        pannello, e il riquadro dei contenuti gli fa posto.
        """
        cw = self.centralWidget()
        if cw is None:
            return
        w = cw.width() if w is None else w
        h = cw.height() if h is None else h
        k = self._k
        margine = int(22 * k)

        # Il pannello: alto quanto la finestra meno i margini, largo circa
        # un terzo. Chiuso sta appena fuori dal bordo destro.
        pw = max(int(280 * k), min(int(420 * k), int(w * 0.32)))
        x = round(_tra(w + 1, w - margine - pw, self._chat_m))
        self._pannello_chat.setGeometry(x, margine, pw, max(1, h - 2 * margine))

        # Il tasto: quadrato, a meta' altezza. Fermo sul bordo finche' il
        # pannello non lo raggiunge, poi spinto davanti a lui: aperto, e'
        # la maniglia da cui lo si richiude.
        s = int(30 * k)
        tx = min(w - margine - s, x - int(10 * k) - s)
        self._tasto_chat.setGeometry(tx, (h - s) // 2, s, s)

        # Il riquadro dei contenuti: in basso a destra, o subito a sinistra
        # della chat quando c'e'. Mai addosso al tasto della chat: comincia
        # sotto di lui.
        vw = max(int(320 * k), min(int(470 * k), int(w * 0.34)))
        vh = max(int(240 * k), min(int(430 * k), int(h * 0.46)))
        vh = min(vh, h - margine - (self._tasto_chat.geometry().bottom() + int(10 * k)))
        destra = w - margine
        if self._chat_m > 0.0:
            destra = min(destra, x - margine)
        self._content_veil.setGeometry(destra - vw, h - vh - margine, vw, vh)

    def _build_left_panel(self, parent: QWidget) -> QWidget:
        """La colonna in alto a sinistra: cinque misure e nient'altro.

        Non c'e' NET di proposito. La banda di rete non dice niente sullo
        stato del computer — sale quando scarichi qualcosa e questo e'
        tutto — mentre le altre cinque dicono se sta faticando e quanto.
        """
        pannello = QWidget(parent)
        pannello.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                              True)
        colonna = QVBoxLayout(pannello)
        colonna.setContentsMargins(0, 0, 0, 0)
        colonna.setSpacing(2)

        self._panel_title = QLabel("SYS MONITOR", pannello)
        self._panel_title.setStyleSheet("color: rgba(255,255,255,80);")
        colonna.addWidget(self._panel_title)
        colonna.addSpacing(8)

        # L'ordine e' quello in cui si guardano: prima quanto lavorano,
        # poi quanto scottano, poi quanta memoria resta.
        # L'unita' sta nell'etichetta, cosi' il numero a destra resta
        # nudo e si legge in un colpo d'occhio.
        self._bar_cpu      = MetricBar("CPU %", pannello)
        self._bar_gpu      = MetricBar("GPU %", pannello)
        self._bar_cpu_temp = MetricBar("CPU °C", pannello)
        self._bar_gpu_temp = MetricBar("GPU °C", pannello)
        self._bar_ram      = MetricBar("RAM %", pannello)

        self._barre = (self._bar_cpu, self._bar_gpu, self._bar_cpu_temp,
                       self._bar_gpu_temp, self._bar_ram)
        for barra in self._barre:
            colonna.addWidget(barra)
        colonna.addStretch()
        self._riscala_pannello(1.0)
        return pannello

    def _riscala_pannello(self, k: float) -> None:
        """Il pannello cresce con la finestra, tutto insieme."""
        self._panel_title.setFont(mono(max(7, int(9 * k)),
                                       QFont.Weight.Normal, 2.4 * k))
        for barra in self._barre:
            barra.riscala(k)

    def set_metrics(self, misure: dict) -> None:
        """Aggiorna le cinque barre. Le chiavi mancanti valgono N/A."""
        def gradi(valore) -> tuple[float | None, str | None]:
            """Da gradi a percentuale di barra: 30 °C vuota, 100 °C piena."""
            if valore is None:
                return None, None
            v = float(valore)
            return max(0.0, min(100.0, (v - 30.0) / 0.70)), f"{v:.0f}"

        self._bar_cpu.set_value(misure.get("cpu_percent"))
        self._bar_gpu.set_value(misure.get("gpu_percent"))
        self._bar_ram.set_value(misure.get("ram_percent"))
        self._bar_cpu_temp.set_value(*gradi(misure.get("cpu_temp_c")))
        self._bar_gpu_temp.set_value(*gradi(misure.get("gpu_temp_c")))

    def _layout_bottom(self, w: int | None = None, h: int | None = None) -> None:
        """Dispone prompt, stato e log nello spazio non occupato dal riquadro.

        Col riquadro dei contenuti aperto la colonna si sposta a sinistra:
        resta centrata in cio' che avanza invece di finire sotto al pannello.
        """
        cw = self.centralWidget()
        if cw is None:
            return
        w = cw.width() if w is None else w
        h = cw.height() if h is None else h

        k = self._k
        libero = w
        # Il tasto del controllo remoto sta nell'angolo, all'altezza delle
        # ultime righe della chat: la chat si stringe della sua larghezza da
        # tutti e due i lati, cosi' resta centrata e non gli passa sotto.
        # Sulla finestra di riferimento la colonna quasi non cambia; conta
        # nelle finestre strette. Il tasto sta a sinistra, quindi il
        # riquadro dei contenuti (a destra) non lo copre mai: la riserva
        # resta anche col riquadro aperto. A destra c'e' il suo gemello,
        # quello del collegamento: si tiene la riserva del piu' largo, e
        # conta anche il riquadro degli allegati, che sta alla stessa
        # altezza e con SCOLLEGA REMOTO e' piu' largo del tasto.
        # Solo le parti accese (menu delle impostazioni): con gli angoli
        # vuoti la chat si allarga. Le impostazioni e non isHidden(): il
        # tasto del remoto si nasconde anche mentre il suo riquadro vola,
        # e la chat non deve allargarsi e stringersi con lui.
        angoli = [wdg.width() for nome, wdg in (("remoto", self._remote_btn),
                                                ("allegati", self._riquadro_allegati),
                                                ("collegamento", self._desktop_btn))
                  if self._parti[nome]]
        riserva = max(angoli, default=0) + int(22 * k)
        if self._content_veil.isVisible():
            libero = max(280, self._content_veil.x() - 30)

        self._status.setGeometry(0, int(h * 0.78), libero, int(14 * k))
        if self._chat_di_lato:
            return              # registro e prompt li dispone il pannello
        self._prompt.setGeometry(0, int(h * 0.72), libero, int(30 * k))
        # Fino in fondo alla finestra, non quattro righe: e' lo spazio in
        # cui si scorre, e piu' ne ha piu' risposta si legge per volta.
        cima_log = int(h * 0.83)
        self._log.setGeometry(riserva, cima_log,
                              max(int(160 * k), libero - 2 * riserva),
                              max(int(40 * k), h - cima_log - int(14 * k)))

    # ------------------------------------------------------------- stato

    def _apply_state(self, state: str) -> None:
        self._state = state
        if state in ("DORMANT", "SLEEPING"):
            # Lo scambio e' finito: la sfera nell'angolo se ne va.
            self._sfera_angolo.sparisci()
        label, floor, gain = self.STATES.get(state, ("IN ASCOLTO", 0.0, 1.0))
        if self._muted and state == "LISTENING":
            label, floor = "MUTO", 0.0
        if state != "SPEAKING":
            # Fuori dal turno di risposta non deve restare coda di inviluppo.
            self._mesh.silence_voice()
        self._mesh.set_mood(floor, gain)
        bright = state in ("SPEAKING", "SCANNING", "THINKING", "RECONNECTING")
        self._status.setStyleSheet(
            f"color: rgba(255,255,255,{'150' if bright else '41'});"
        )
        self._status.setText(f"·  {label}")
        self._volto.set_stato(label)

    def chiedi_stato(self, state: str) -> None:
        """Da qualunque thread: manda lo stato alla finestra, se e' cambiato.

        Durante una risposta VoidLive ridice "SPEAKING" a ogni blocco di
        voce, venti volte al secondo (bench/ciclo.py segnali: 81 cambi in
        4 s di voce), e ogni volta Qt rifaceva _apply_state, setStyleSheet
        compreso. Si confronta con l'ultimo stato CHIESTO, non con quello
        applicato: fra la richiesta e l'applicazione il segnale e' in coda,
        e confrontare con lo stato vecchio farebbe saltare uno stato vero.
        Il lucchetto tiene insieme il confronto e l'invio, cosi' l'ordine
        dei segnali in coda e' lo stesso delle richieste.
        """
        with self._stato_lucchetto:
            if state == self._stato_chiesto:
                return
            self._stato_chiesto = state
            self._state_sig.emit(state)

    def _sfera_mesh(self) -> tuple[float, float, float]:
        """Centro e raggio della massa, in pixel del riquadro del volto.

        I due widget non hanno la stessa geometria, e il volto ragiona
        nelle proprie coordinate: la traduzione sta qui, una volta.
        """
        g = self._mesh.geometry()
        v = self._volto.geometry()
        # Il centro come lo usa la massa (w/2.0), non QRect.center(), che
        # arrotonda all'intero e con un lato pari lo sposta di mezzo pixel:
        # abbastanza da far tremare la griglia nel passaggio.
        return (g.x() + g.width() / 2.0 - v.x(),
                g.y() + g.height() / 2.0 - v.y(),
                self._mesh.raggio_disegnato())

    def _mostra_volto(self, acceso: bool) -> None:
        """Accende il volto al posto della mesh, o lo richiude.

        La mesh torna visibile subito: il volto è opaco e la copre per
        tutta la chiusura, e quando si nasconde davvero dietro c'è già
        qualcosa invece di un secondo di nero.
        """
        if acceso:
            # Prima si misura dov'è la massa, poi la si consegna al volto:
            # è lei stessa, disegnata da lui, a scendere e a trasformarsi.
            # Il widget si nasconde nello stesso istante, quindi fra
            # l'ultimo fotogramma disegnato qui e il primo disegnato là
            # cambia solo chi tiene il pennello.
            self._volto.apri(*self._sfera_mesh(), massa=self._mesh)
            self._mesh.hide()
            self._volto.set_stato(
                self.STATES.get(self._state, ("", 0.0, 1.0))[0])
            # Le misure di sistema e la chat restano leggibili: il volto è
            # pieno e opaco, quindi quello che gli sta accanto va rialzato
            # sopra di lui. Il riquadro ormai non tocca più la colonna in
            # basso, ma una finestra ridimensionata a metà apertura non
            # deve poter nascondere il prompt nemmeno per un fotogramma.
            for sopra in (self._left_panel, self._prompt, self._status, self._log):
                sopra.raise_()
            # Poi l'ingranaggio, e sopra di lui la chat di lato e il suo
            # tasto: il volto e' largo quanto la finestra, e le scritte in
            # basso (etichette piene quanto la finestra) non devono passare
            # sopra il pannello, che aperto copre l'ingranaggio.
            self._tasto_impostazioni.raise_()
            self._pannello_chat.raise_()
            self._tasto_chat.raise_()
            # Sopra tutto il menu delle impostazioni: aperto scende fin
            # dentro il riquadro del volto.
            self._menu_impostazioni.raise_()
        else:
            self._volto.chiudi()
            # Solo se la sfera non e' stata tolta dalle impostazioni.
            self._mesh.setVisible(self._parti["sfera"])

    def _toggle_umano(self) -> None:
        """F3 e /umano: accende o spegne senza passare dalla voce.

        Non tocca il volto direttamente: la modalità non è solo
        un'animazione, è anche il microfono sempre aperto, e chi sa
        aprirlo è VoidLive.
        """
        if not callable(self.on_human_mode):
            self._append_log("SYS: Modalità umana non disponibile.")
            return
        self.on_human_mode(not self._volto.acceso)

    def _tick_clock(self) -> None:
        self._clock.setText(time.strftime("%H:%M:%S"))

    def _append_log(self, text: str) -> None:
        self._log.aggiungi(text)

    # ------------------------------------------------------------ azioni

    def _on_submit(self, line: str) -> None:
        self._mesh.surge()

        low = line.lower()
        if low == "/remote":
            self._show_remote()
            return
        if low == "/mute":
            self._toggle_mute()
            return
        if low in ("/umano", "/human"):
            self._toggle_umano()
            return
        if low == "/clear":
            self._log.pulisci()
            self._content_veil.hide()
            return

        self._log.in_fondo()
        self._append_log(f"› {line}")
        if callable(self.on_text_command):
            self.on_text_command(line)

    def _on_escape(self) -> None:
        # Prima chiude ciò che è aperto; se non c'è nulla, interrompe V.O.I.D..
        if self._menu_impostazioni.aperto:
            self._apri_impostazioni(False)
            return
        if self._content_veil.isVisible():
            self._content_veil.hide()
            self._prompt.setFocus()
            return
        # Anche mentre si sta ancora aprendo: torna nel tasto da dov'e'.
        if self._espansione.in_vista:
            self._espansione.chiudi()
            self._prompt.setFocus()
            return
        if callable(self.on_interrupt):
            self.on_interrupt()

    def _toggle_mute(self) -> None:
        self._muted = not self._muted
        if self._muted:
            # Da muto lo stato DORMANT non arriva piu' (main.py non lo manda):
            # la sfera nell'angolo resterebbe li' per sempre.
            self._sfera_angolo.sparisci()
        self._append_log("SYS: Microfono muto." if self._muted
                         else "SYS: Microfono attivo.")
        self._apply_state(self._state)

    def _toggle_fullscreen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    # ------------------------------------------- collegamento sul desktop

    def _crea_collegamento(self) -> None:
        """Il tasto in basso a destra: crea (o rifa') il collegamento che
        avvia V.O.I.D. dal desktop, senza VS Code e senza console."""
        self._guarda_collegamento(crea=True)

    def _guarda_collegamento(self, crea: bool) -> None:
        """Guarda se il collegamento c'e' e, con `crea`, lo fa. In un thread:
        passa da COM (core/collegamento.py), e il primo Dispatch fermerebbe
        la finestra un decimo di secondo. L'esito torna con _desktop_sig."""
        if self._collegamento_in_corso:
            return                  # un doppio clic non ne crea due
        self._collegamento_in_corso = True

        def lavoro() -> None:
            from core import collegamento as CL

            pronto, messaggio = False, ""
            try:
                if not CL.disponibile():
                    if crea:
                        messaggio = "SYS: Il collegamento sul desktop si crea solo su Windows."
                elif not crea:
                    pronto = CL.a_posto()
                elif CL.a_posto():
                    pronto, messaggio = True, "SYS: Il collegamento «V.O.I.D.» sul desktop c'è già, ed è a posto."
                else:
                    cera = CL.percorso().exists()
                    CL.crea()
                    pronto = CL.a_posto()
                    messaggio = (f"SYS: Collegamento «V.O.I.D.» {'aggiornato' if cera else 'creato'} sul desktop: "
                                 "avvia V.O.I.D. senza VS Code.")
            except Exception as e:
                messaggio = f"SYS: Collegamento non creato: {e}" if crea else ""
            try:
                self._desktop_sig.emit(pronto, messaggio)
            except RuntimeError:
                pass                # la finestra si e' chiusa nel frattempo

        threading.Thread(target=lavoro, name="collegamento-desktop", daemon=True).start()

    def _segna_desktop(self, pronto: bool, messaggio: str) -> None:
        self._collegamento_in_corso = False
        self._desktop_btn.setText(self.TASTO_DESKTOP[pronto])
        self._desktop_btn.setStyleSheet(self._stile_tasto_remoto(pronto))
        # La scritta ha cambiato larghezza: tasto e colonna in basso si rifanno.
        self._metti_tasto_desktop()
        self._layout_bottom()
        if messaggio:
            self._append_log(messaggio)

    # ------------------------------------------------------- impostazioni

    def _toggle_impostazioni(self) -> None:
        self._apri_impostazioni(not self._menu_impostazioni.aperto)

    def _apri_impostazioni(self, aperto: bool) -> None:
        """Apre o chiude il menu dell'ingranaggio.

        Aperto, un clic fuori lo chiude e basta, come un menu di Windows:
        lo guarda un filtro sugli eventi di tutta l'applicazione, messo solo
        finche' il menu e' aperto. Il clic non arriva a chi sta sotto:
        chiudere il menu cliccando sul tasto della chat non deve aprire la chat.
        """
        menu = self._menu_impostazioni
        app = QApplication.instance()
        if aperto:
            # L'ingranaggio non si alza: resta sotto la chat di lato.
            menu.apri()
            if app is not None:
                app.installEventFilter(self)
        else:
            menu.chiudi()
            if app is not None:
                app.removeEventFilter(self)
        self._tasto_impostazioni.setChecked(aperto)

    def eventFilter(self, a0: QObject, a1: QEvent) -> bool:
        if (a1 is not None and a1.type() == QEvent.Type.MouseButtonPress
                and self._menu_impostazioni.aperto and isinstance(a1, QMouseEvent)):
            punto = a1.globalPosition().toPoint()
            for wdg in (self._menu_impostazioni, self._tasto_impostazioni):
                if wdg.rect().contains(wdg.mapFromGlobal(punto)):
                    return False      # dentro il menu, o sull'ingranaggio che lo chiude da se'
            self._apri_impostazioni(False)
            return True
        return super().eventFilter(a0, a1)

    def _su_scorri_menu(self, m: float) -> None:
        self._tasto_impostazioni.giro = 360.0 / TastoImpostazioni.DENTI * m
        self._tasto_impostazioni.update()

    def _su_parte_cambiata(self, nome: str, acceso: bool) -> None:
        """Un interruttore del menu: la parte si toglie o si rimette, e chi
        salva le impostazioni lo sa."""
        self.mostra_parte(nome, acceso)
        if callable(self.on_interfaccia):
            self.on_interfaccia(dict(self._parti))

    @property
    def parti_interfaccia(self) -> dict[str, bool]:
        return dict(self._parti)

    def applica_interfaccia(self, valori: dict[str, bool]) -> None:
        """Tutte le parti come in `valori` (quelle che mancano, accese).
        Non salva: e' la strada di quello che e' gia' salvato."""
        for chiave, _ in PARTI_INTERFACCIA:
            self.mostra_parte(chiave, valori.get(chiave) is not False)

    def mostra_parte(self, nome: str, acceso: bool) -> None:
        """Toglie o rimette una parte dell'HUD (PARTI_INTERFACCIA).

        Tolta vuol dire nascosta, non spenta: quello che fa resta. I file
        trascinati sulla finestra si allegano lo stesso, F2 riapre il
        controllo remoto, la chat in basso c'e' sempre. Chi le sta intorno
        si rimette nello spazio che resta: gli allegati scendono nell'angolo
        senza il tasto del remoto, la camera si appoggia su quello che c'e',
        la chat in basso si allarga negli angoli vuoti.
        """
        if nome not in self._parti:
            return
        acceso = bool(acceso)
        self._parti[nome] = acceso
        self._menu_impostazioni.segna(nome, acceso)
        if nome == "sfera":
            # Col volto acceso la massa e' nascosta, e deve restarlo: la
            # rimette _mostra_volto quando il volto si chiude.
            self._mesh.setVisible(acceso and not self._volto.acceso)
        elif nome == "statistiche":
            self._left_panel.setVisible(acceso)
        elif nome == "allegati":
            self._riquadro_allegati.setVisible(acceso)
        elif nome == "remoto":
            self._espansione.tasto_spento = not acceso
            # Mentre il riquadro esce dal tasto o ci rientra, il tasto lo
            # disegna lo strato, e lo rimette (o no) lui quando ha finito.
            if not self._espansione.isVisible():
                self._remote_btn.setVisible(acceso)
            if not acceso and self._remoto_collegato:
                # Il tasto era l'unico segno che il telefono puo' entrare.
                self._append_log("SYS: Il controllo remoto resta collegato. Per scollegarlo, "
                                 "rimetti il tasto dalle impostazioni.")
        elif nome == "collegamento":
            self._desktop_btn.setVisible(acceso)
        elif nome == "chat":
            # Aperta, la chat si richiude: senza il tasto non si potrebbe.
            if not acceso and self._chat_aperta:
                self.apri_chat(False)
            self._tasto_chat.setVisible(acceso)
        self._metti_allegati()
        self._metti_camera()
        self._layout_bottom()

    # ------------------------------------------------------ chat di lato

    @property
    def chat_aperta(self) -> bool:
        """La chat di lato e' aperta, o si sta aprendo."""
        return self._chat_aperta

    def _toggle_chat(self) -> None:
        self.apri_chat(not self._chat_aperta)

    def apri_chat(self, aperta: bool) -> None:
        """Apre (o chiude) la chat di lato, a tendina.

        Aprendo, registro e prompt passano subito nel pannello, e la chat
        in basso sparisce nello stesso istante: entrano insieme a lui.
        Chiudendo restano nel pannello mentre esce, e tornano giu' solo
        quando e' uscito del tutto: una chat sola, sempre in un posto solo.
        Un clic a meta' strada inverte la tendina da dov'e'.
        """
        if aperta and self._menu_impostazioni.aperto:
            # Il pannello copre l'ingranaggio: il suo menu non resta
            # appeso sopra la chat senza niente da cui richiuderlo.
            self._apri_impostazioni(False)
        self._chat_aperta = aperta
        self._tasto_chat.setChecked(aperta)
        if aperta and not self._chat_di_lato:
            self._pannello_chat.ospita(self._log, self._prompt)
            self._chat_di_lato = True
            self._prompt.setFocus()
        self._pannello_chat.show()
        verso = 1.0 if aperta else 0.0
        self._scorri_chat.stop()     # stop() non emette finished
        if abs(verso - self._chat_m) < 1e-6:
            self._fine_scorri_chat()
            return
        tempo = self.CHAT_APRI_MS if aperta else self.CHAT_CHIUDI_MS
        self._scorri_chat.setStartValue(float(self._chat_m))
        self._scorri_chat.setEndValue(verso)
        # Da meta' strada ci vuole meno: la velocita' resta quella.
        self._scorri_chat.setDuration(max(1, int(tempo * max(0.3, abs(verso - self._chat_m)))))
        self._scorri_chat.setEasingCurve(self.CHAT_APRI if aperta else self.CHAT_CHIUDI)
        self._scorri_chat.start()

    def _su_scorri_chat(self, valore: Any) -> None:
        self._chat_m = float(valore)
        self._disponi_chat()
        if self._content_veil.isVisible():
            self._layout_bottom()    # il riquadro si e' spostato: la colonna lo segue

    def _fine_scorri_chat(self) -> None:
        if self._chat_aperta or self._chat_m > 0.0:
            return
        self._pannello_chat.hide()
        cw = self.centralWidget()
        if self._chat_di_lato and cw is not None:
            self._pannello_chat.restituisci(cw)
            self._chat_di_lato = False
            # Adottati, sono in cima a tutto. Col volto acceso ci devono
            # restare (come in _mostra_volto: il prompt non si copre mai);
            # senza, tornano sotto i riquadri, e quello del controllo
            # remoto, al centro, scende fin sopra il prompt. Sotto il piu'
            # basso dei riquadri, non sotto uno fisso: show_content alza
            # il suo ogni volta, e l'ordine fra loro cambia.
            if not self._volto.acceso:
                figli = cw.children()
                piu_basso = min((self._content_veil, self._remote_veil,
                                 self._setup_veil, self._espansione), key=figli.index)
                for wdg in (self._log, self._prompt):
                    wdg.stackUnder(piu_basso)
            self._layout_bottom()
            self._prompt.setFocus()

    def _show_remote(self) -> None:
        """Il riquadro del controllo remoto, con la chiave e il QR che da' on_remote_clicked."""
        chiedi = self.on_remote_clicked
        risposta: Any = chiedi() if callable(chiedi) else None
        if not risposta:
            return                      # niente dashboard: il riquadro non si apre
        # (indirizzo, chiave[, indirizzo del QR[, indirizzo da scrivere a mano]]):
        # quelli che mancano sono l'indirizzo stesso.
        indirizzo, chiave, *altri = risposta
        dal_qr, a_mano = (*altri, indirizzo, indirizzo)[:2]
        self._remote_veil.prepara(chiave, dal_qr, a_mano)
        # Prima di cambiare la scritta del tasto: il riquadro esce dal tasto
        # che e' stato premuto, non da quello che diventa.
        self._espansione.apri()
        # on_remote_clicked ha anche acceso Tailscale: da qui il telefono
        # puo' entrare, e il tasto lo dice.
        self._segna_remoto(True)

    def _toggle_remote(self) -> None:
        """Il tasto in basso a sinistra: collega il controllo remoto, o lo scollega.

        Collegare vuol dire chiave, QR e Tailscale acceso; scollegare,
        Tailscale spento (l'utente lo vuole acceso solo mentre usa il
        telefono). Esc invece chiude solo il riquadro: il telefono resta
        collegato. F2 e /remote riaprono il QR senza mai scollegare.
        """
        if not self._remoto_collegato:
            self._show_remote()
            return
        # Il riquadro rientra nel tasto, che intanto torna CONTROLLO REMOTO.
        self._espansione.chiudi()
        self._prompt.setFocus()
        if callable(self.on_remote_disconnect):
            self.on_remote_disconnect()
        self._segna_remoto(False)

    def _segna_remoto(self, collegato: bool) -> None:
        self._remoto_collegato = collegato
        self._remote_btn.setText(self.TASTO_REMOTO[collegato])
        self._remote_btn.setStyleSheet(self._stile_tasto_remoto(collegato))
        cw = self.centralWidget()
        if cw is not None:
            self._metti_tasto_remoto(cw.width(), cw.height())
            self._layout_bottom()

    def notify_phone_connected(self) -> None:
        self._phone_sig.emit()

    def wake_ack(self) -> None:
        """Riscontro visivo del richiamo: la massa reagisce subito."""
        self._wake_sig.emit()

    def in_primo_piano(self) -> bool:
        """Vero se l'HUD e' la finestra attiva, e quindi la si vede."""
        return self.isActiveWindow() and not self.isMinimized()

    def _su_richiamo(self) -> None:
        """"Ok void" con l'HUD dietro o ridotto a icona: la sfera nell'angolo.

        Con l'HUD davanti la sfera si vede gia' li', e una seconda
        nell'angolo sarebbe un doppione.
        """
        if not self._muted and not self.in_primo_piano():
            self._sfera_angolo.appari()

    def changeEvent(self, a0: QEvent) -> None:
        super().changeEvent(a0)
        if (a0 is not None and a0.type() in (QEvent.Type.ActivationChange, QEvent.Type.WindowStateChange)
                and self.in_primo_piano()):
            # L'utente e' tornato sull'HUD: la sfera nell'angolo non serve piu'.
            self._sfera_angolo.sparisci()

    # ------------------------------------------------------------ camera

    def _mostra_fotogramma(self, fotogramma: QImage) -> None:
        self._cam.setPixmap(QPixmap.fromImage(fotogramma).scaled(
            self._cam.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self._cam.show()

    def start_camera_stream(self) -> None:
        """L'anteprima della webcam nell'angolo, finche' stop_camera_stream non la chiude."""
        self._cam_stop.clear()
        self._cam_stream_sig.emit(True)
        threading.Thread(target=self._anteprima, name="anteprima-webcam", daemon=True).start()

    def stop_camera_stream(self) -> None:
        self._cam_stop.set()

    def _anteprima(self) -> None:
        """Il thread dell'anteprima: i fotogrammi della webcam all'HUD.

        Passano gia' come immagini di Qt: prima ognuno diventava un JPEG
        qui e tornava un'immagine nel thread della finestra, due conversioni
        trenta volte al secondo per una figurina di 240 pixel.
        """
        try:
            from actions.cattura import anteprima
            for bgr in anteprima(self._cam_stop):
                alto, largo = bgr.shape[:2]
                self._camera_sig.emit(QImage(bgr.tobytes(), largo, alto, 3 * largo,
                                             QImage.Format.Format_BGR888).copy())
        except Exception as e:
            print(f"[Camera] Anteprima interrotta: {e}")
        finally:
            self._cam_stream_sig.emit(False)

    # ------------------------------------------------------- file drop

    def dragEnterEvent(self, a0: QDragEnterEvent) -> None:
        mime = a0.mimeData() if a0 is not None else None
        if a0 is not None and mime is not None and mime.hasUrls():
            a0.acceptProposedAction()

    def dropEvent(self, a0: QDropEvent) -> None:
        # Trascinati in un punto qualunque della finestra: come nel riquadro.
        mime = a0.mimeData() if a0 is not None else None
        percorsi = [u.toLocalFile() for u in (mime.urls() if mime is not None else []) if u.isLocalFile()]
        if percorsi:
            self._allega(percorsi)

    def current_file(self) -> str | None:
        return self._current_file

    # Cosa offre la finestra di scelta: prima quello che V.O.I.D. sa leggere.
    FILTRO_ALLEGATI = ("File che V.O.I.D. sa leggere (*.pdf *.png *.jpg *.jpeg *.webp *.heic *.gif *.bmp "
                       "*.docx *.pptx *.xlsx *.txt *.md *.csv *.json *.py *.mp3 *.wav *.m4a *.mp4 *.mov);;"
                       "Tutti i file (*)")

    def _scegli_allegati(self) -> None:
        percorsi, _ = QFileDialog.getOpenFileNames(self, "Allega a V.O.I.D.", str(Path.home()),
                                                   self.FILTRO_ALLEGATI)
        if percorsi:
            self._allega(percorsi)

    def _allega(self, percorsi: list[str]) -> None:
        """File scelti o trascinati: al riquadro e a VoidLive, che li fa leggere."""
        # Trascinati arrivano come "C:/Users/...": nel registro e a V.O.I.D.
        # si scrivono come li scrive Windows.
        file = [str(Path(p)) for p in percorsi if Path(p).is_file()]
        if not file:
            self._append_log("SYS: Si allegano solo file, non cartelle.")
            return
        # file_processor (convertire, ridimensionare) lo cerca ancora qui.
        self._current_file = file[0]
        nomi = [Path(p).name for p in file]
        self._append_log("SYS: Allegato — " + ", ".join(nomi))
        self._mesh.surge()
        if not callable(self.on_allegati):
            self._riquadro_allegati.mostra("errore", nomi, "V.O.I.D. non è ancora pronto.")
            return
        self._riquadro_allegati.mostra("analisi", nomi)
        self.on_allegati(file)

    def _togli_allegati(self) -> None:
        self._current_file = None
        self._riquadro_allegati.mostra("vuoto")
        self._append_log("SYS: Allegati tolti.")
        if callable(self.on_allegati_tolti):
            self.on_allegati_tolti()

    # ------------------------------------------------------------ setup

    @staticmethod
    def _chiave_presente() -> bool:
        """C'e' la chiave di Gemini (in .env): senza, si apre la configurazione iniziale."""
        try:
            from config import get_config
            return bool(get_config().get("gemini_api_key"))
        except Exception:
            return False

    def _show_setup(self) -> None:
        self._setup_veil.show()
        self._setup_veil.raise_()
        self._setup_veil._key.setFocus()

    def _on_setup_done(self, chiave: str) -> None:
        """La chiave della configurazione iniziale: in .env, e V.O.I.D. parte (wait_for_api_key la aspetta)."""
        # salva_segreto aggiunge: le altre impostazioni (Gmail, ClasseViva, il
        # calendario) restano anche se la schermata ricompare per una chiave rifiutata.
        from config import salva_segreto
        salva_segreto("gemini_api_key", chiave)
        self._ready = True
        self._setup_veil.hide()
        # Lo stato chiesto va allineato a quello applicato qui senza segnale,
        # o il primo SPEAKING dopo verrebbe saltato.
        with self._stato_lucchetto:
            self._stato_chiesto = "LISTENING"
        self._apply_state("LISTENING")
        self._append_log("SYS: Chiave salvata.")
        self._prompt.setFocus()


# ══════════════════════════════════════════════════════════════════════
#  VoidUI: quello che main.py vede dell'HUD
# ══════════════════════════════════════════════════════════════════════
class _DellaFinestra:
    """Un attributo di VoidUI che sta sulla finestra: le richiamate verso VoidLive (on_text_command...)."""

    def __set_name__(self, _classe: type, nome: str) -> None:
        self._nome = nome

    def __get__(self, ui: Any, _classe: type | None = None) -> Any:
        return getattr(ui._win, self._nome)

    def __set__(self, ui: Any, richiamata: Any) -> None:
        setattr(ui._win, self._nome, richiamata)


class VoidUI:
    """L'HUD visto da main.py. Quasi tutto passa dai segnali di Qt: si puo' chiamare da qualunque thread."""

    on_text_command = _DellaFinestra()
    on_remote_clicked = _DellaFinestra()
    on_remote_disconnect = _DellaFinestra()      # scollegare il remoto: VoidLive spegne Tailscale
    on_interrupt = _DellaFinestra()
    on_human_mode = _DellaFinestra()
    on_allegati = _DellaFinestra()
    on_allegati_tolti = _DellaFinestra()

    def __init__(self) -> None:
        # Una sola applicazione per processo: le prove spesso ne hanno gia' una.
        gia_creata = QApplication.instance()
        self._app = gia_creata if isinstance(gia_creata, QApplication) else QApplication(sys.argv)
        self._app.setStyle("Fusion")
        # Prima della finestra: la sfera anche nella barra delle applicazioni
        # (core/icona.py), non l'icona di Python.
        from core import icona
        icona.applica(self._app)
        self._win = MainWindow()
        self._win.show()

    def mainloop(self) -> None:
        """Il ciclo di Qt, nel thread principale, finche' la finestra non si chiude."""
        self._app.exec()

    def carica_interfaccia(self) -> None:
        """Le parti dell'HUD come le ha lasciate l'utente nel menu delle
        impostazioni, e da qui in poi ogni cambio si salva.

        La chiama main.py, non il costruttore: le prove che aprono l'HUD
        devono trovarlo com'e' di fabbrica, non come l'utente l'ha sistemato
        sul suo computer. Prima del ciclo di Qt: la prima schermata e' gia'
        quella giusta, senza pezzi che compaiono e spariscono.
        """
        self._win.applica_interfaccia(leggi_interfaccia())
        self._win.on_interfaccia = salva_interfaccia

    # --- lo stato ----------------------------------------------------------

    def _metti_muto(self, muto: bool) -> None:
        # Come il tasto F4: e' la finestra a sapere tutto quello che cambia col muto.
        if muto != self._win._muted:
            self._win._toggle_mute()

    muted = property(lambda ui: ui._win._muted, _metti_muto)
    current_file = property(lambda ui: ui._win.current_file(), doc="Il primo file allegato nel riquadro, se c'e'.")
    volto_acceso = property(lambda ui: ui._win._volto.acceso)

    def set_state(self, stato: str) -> None:
        """LISTENING, SPEAKING, THINKING, DORMANT, SLEEPING...: la finestra lo applica nel suo thread."""
        self._win.chiedi_stato(stato)

    def wait_for_api_key(self) -> None:
        """Blocca finche' c'e' una chiave di Gemini (la configurazione iniziale la chiede). Non dal thread di Qt."""
        while not self._win._ready:
            time.sleep(0.1)

    def prompt_reconfig(self) -> None:
        """Gemini ha rifiutato la chiave: la schermata iniziale ricompare, e wait_for_api_key torna ad aspettare."""
        self._win._ready = False
        self._win._reconfig_sig.emit()

    # --- quello che si vede -----------------------------------------------

    def write_log(self, riga: str) -> None:
        self._win._log_sig.emit(riga)

    def show_content(self, titolo: str, testo: str) -> None:
        """Un testo lungo nel riquadro dei contenuti (ricerche, diagnosi, allegati)."""
        self._win._content_sig.emit(titolo[:48], testo[:4000])

    def set_metrics(self, misure: dict) -> None:
        """Nuove misure per il pannello di sistema."""
        self._win._metrics_sig.emit(misure)

    def stato_allegati(self, stato: str, nomi: list[str] | None = None, perche: str = "") -> None:
        """Cosa dice il riquadro degli allegati (vuoto, analisi, pronto, errore)."""
        self._win._allegati_sig.emit(stato, list(nomi or []), perche)

    def mostra_volto(self, acceso: bool) -> None:
        """Accende o spegne il volto della modalita' umana."""
        self._win._volto_sig.emit(bool(acceso))

    # Questi la finestra li sa gia' fare da qualunque thread: segnali, o
    # un thread suo per l'anteprima della webcam.
    notify_phone_connected = _DellaFinestra()
    wake_ack = _DellaFinestra()                  # «ok void» riconosciuto: la massa reagisce subito
    start_camera_stream = _DellaFinestra()
    stop_camera_stream = _DellaFinestra()

    # --- la voce -------------------------------------------------------------

    def push_voice_envelope(self, levels: Sequence[float]) -> None:
        """Ampiezza dell'audio in uscita, una voce ogni ~21 ms.

        Chiamato dal thread di riproduzione subito prima di consegnare il
        blocco alla scheda audio, così la massa pulsa in tempo con la voce.
        Scrittura diretta su una deque: non passa dalla coda dei segnali Qt,
        che aggiungerebbe latenza proprio dove serve la sincronia.
        """
        self._win._mesh.push_voice(levels)
        # Anche al volto: in modalità umana è il nucleo del viso a
        # pulsare, e deve pulsare con lo stesso inviluppo.
        self._win._volto.push_voice(levels)

    def silence_voice(self) -> None:
        """Turno finito: svuota l'inviluppo residuo."""
        self._win._mesh.silence_voice()
        self._win._volto.silence_voice()


if __name__ == "__main__":
    VoidUI().mainloop()
