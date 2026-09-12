"""
ui_volto.py — il volto della modalita' umana
---------------------------------------------
La massa scende, si raccoglie e diventa un busto umanoide.

COS'E'
Nella modalita' umana la sfera wireframe che sta al centro dell'HUD non
viene sostituita da un'altra animazione: e' LEI che si trasforma. Scende
verso il basso, si stringe in una palla sopra un punto di luce, e da
quella palla le particelle risalgono e si dispongono su una figura:
testa, collo, spalle, a righe di punti sovrapposte, con un nucleo caldo
dove starebbe il viso. Il nucleo pulsa con la voce — lo stesso inviluppo
che fa respirare la massa — cosi' quando V.O.I.D. parla si vede parlare.

PERCHE' UNA SOLA ANIMAZIONE E NON DUE
Far sparire la massa e accendere una figura altrove sono due eventi, e
si vedono come due eventi: qualcosa si spegne, qualcosa si accende.
Questa invece e' una cosa sola che cambia forma, e per leggersi cosi'
deve partire esattamente da dove stava la massa e con il suo raggio —
per questo apri() li vuole come argomenti invece di indovinarli.

I punti sono sempre gli stessi, dal primo fotogramma all'ultimo: quello
che cambia e' dove stanno. Sulla sfera sono disposti per righe di
latitudine, sul busto per righe di altezza, e sono le stesse righe: una
riga di punti che sulla sfera e' un parallelo, sul busto e' una fascia
del petto. Ogni punto tiene il suo angolo, quindi nessuno attraversa la
figura per andare al proprio posto.

LA SCIA
Durante la discesa il velo nero e' parziale: i punti lasciano una
striscia, e si vede una massa che cade invece di una sequenza di
posizioni. A figura fatta il velo diventa pieno, altrimenti i punti
fermi si accumulerebbero fotogramma su fotogramma fino a bruciare di
bianco.

La chiusura e' la stessa cosa al contrario: il busto torna palla, la
palla risale e diventa la sfera di prima, nel punto esatto in cui la
massa normale la riprende.

PERCHE' UN FILE A PARTE
ui.py e' gia' millecinquecento righe. Questo widget non condivide niente
con gli altri se non il carattere monospazio, e il giorno in cui il
volto si vorra' rifare si rifa' qui senza rileggere il resto.

PERCHE' BIANCO E UN SOLO AMBRA
La palette di V.O.I.D. e' una sola scala di bianco sul nero, e resta
cosi': il corpo e' bianco. L'unico colore di tutta l'interfaccia e' il
nucleo del viso, ed e' l'unica cosa che dice, senza scriverlo, che la
modalita' umana e' accesa.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Sequence

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QRadialGradient,
    QResizeEvent,
)
from PyQt6.QtWidgets import QWidget

# ── il colore del nucleo ──────────────────────────────────────────────
# Ambra caldo: nel video di riferimento e' la sola cosa che non sia
# azzurra, e serve allo stesso scopo — l'occhio va li'.
AMBRA = (255, 150, 46)

# ── tempi ─────────────────────────────────────────────────────────────
DURATA_APERTURA_S = 2.8
DURATA_CHIUSURA_S = 1.4

# La coreografia dentro l'apertura, in frazioni di p:
#   0 .. DISCESA    la sfera scende e si raccoglie
#   FORMA .. 1      le particelle risalgono e fanno il busto
# I due tratti si sovrappongono di proposito: le prime particelle
# partono mentre la palla sta ancora scendendo, ed e' quella
# sovrapposizione a far leggere il movimento come continuo invece che
# come due animazioni attaccate.
DISCESA = 0.42
FORMA = 0.34

# Quanto sono sfasati gli arrivi dei punti. Zero significherebbe "tutti
# insieme", e si vedrebbe comparire un'immagine invece di formarsi una
# figura.
SFASAMENTO = 0.55

# ── cadenze ───────────────────────────────────────────────────────────
# Come per la mesh: piena quando qualcosa si muove, ridotta da fermi.
FRAME_MS = 22
FRAME_MS_CALMO = 38
RIFERIMENTO_MS = 22.0

VOICE_MAX_LAG = 4
VOICE_GAIN = 3.4
VOICE_CURVE = 0.65


# ══════════════════════════════════════════════════════════════════════
#  La figura, calcolata una volta all'import
# ══════════════════════════════════════════════════════════════════════
RIGHE = 34

# Dove comincia e dove finisce la figura, in unita' di "mezzo busto".
# Sotto Y_BASSO non c'e' niente: il petto sfuma nel nero invece di
# finire di taglio, come nel video di riferimento.
#
# Le proporzioni sono misurate sul video, non scelte a occhio: la testa
# e' alta il doppio delle spalle, e le spalle sono larghe quasi tre
# volte la testa. Sbagliarle fa un ovetto su un barile invece di un
# busto.
Y_ALTO = 0.95
Y_BASSO = -0.52
Y_BASE = -0.70        # il proiettore, appena sotto la figura

# Dove si raccoglie la sfera prima di aprirsi, e quanto si stringe.
Y_RACCOLTA = Y_BASE + 0.14
RAGGIO_RACCOLTA = 0.24

# Di quanto il rumore deforma la sfera mentre scende. E' lo stesso
# ordine di grandezza della massa normale (FlowMesh, in ui.py): serve a
# far sembrare questa sfera la stessa sfera di un attimo prima.
DEFORMAZIONE = 0.21


def _profilo(y: float) -> tuple[float, float]:
    """Larghezza della figura all'altezza y, in (raggio_x, raggio_z).

    La y va da Y_BASSO (il petto, dove la figura sfuma) a Y_ALTO (sopra
    la testa). Sono tre pezzi attaccati: testa, collo, spalle. I numeri
    non vengono da un modello anatomico ma dall'occhio: e' una
    silhouette, non un manichino.
    """
    if y >= 0.11:
        # Testa: sfera schiacciata, piu' alta che larga.
        t = (y - 0.50) / 0.45
        r = max(0.0, 1.0 - t * t) ** 0.5
        return 0.300 * r, 0.310 * r
    if y >= -0.02:
        # Collo: corto e quasi cilindrico. Lungo faceva un manichino.
        k = (0.11 - y) / 0.13
        return 0.105 + 0.050 * k, 0.105 + 0.050 * k
    # Spalle: una cupola bassa e larga. Lo z e' un quarto dello x: viste
    # di fronte le spalle sono larghe e sottili.
    k = min(1.0, (-0.02 - y) / 0.42)
    morbido = k * k * (3.0 - 2.0 * k)          # smoothstep
    rx = 0.155 + 0.66 * morbido
    return rx, 0.115 + 0.195 * morbido


def _costruisci() -> dict[str, np.ndarray]:
    """Le coordinate del busto, e le stesse righe disposte su una sfera."""
    xs, ys, zs, angoli, righe, fade = [], [], [], [], [], []

    for i in range(RIGHE):
        y = Y_ALTO - (Y_ALTO - Y_BASSO) * (i / (RIGHE - 1))
        rx, rz = _profilo(y)
        if rx <= 0.004:
            continue
        # Punti proporzionali al raggio: cosi' la densita' sulla
        # superficie resta la stessa dalla testa alle spalle.
        n = int(np.clip(10 + rx * 70, 10, 62))
        ang = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
        # Ogni riga sfasata rispetto alla precedente: le righe allineate
        # formerebbero colonne verticali che non c'entrano niente.
        ang = ang + (i % 2) * (np.pi / n)
        xs.append(np.cos(ang) * rx)
        zs.append(np.sin(ang) * rz)
        ys.append(np.full(n, y))
        angoli.append(ang)
        righe.append(np.full(n, i))
        # L'ultimo terzo si spegne in dissolvenza.
        fade.append(np.full(n, float(np.clip((y - Y_BASSO) / 0.16, 0.0, 1.0))))

    x = np.concatenate(xs)
    y = np.concatenate(ys)
    z = np.concatenate(zs)
    ang = np.concatenate(angoli)
    riga = np.concatenate(righe)
    velo = np.concatenate(fade)

    # La stessa riga, messa su una sfera unitaria come parallelo: la riga
    # piu' alta del busto e' il polo nord, la piu' bassa il sud. Con
    # l'angolo conservato, ogni punto va al proprio posto scivolando
    # lungo la superficie invece di attraversare la figura.
    theta = np.pi * (riga + 0.5) / RIGHE
    ux = np.sin(theta) * np.cos(ang)
    uy = np.cos(theta)
    uz = np.sin(theta) * np.sin(ang)

    # Ordine di arrivo: dal basso verso l'alto, con un po' di casualita'
    # perche' non si veda una riga che sale.
    rng = np.random.default_rng(48)
    alto = (y - Y_BASSO) / (Y_ALTO - Y_BASSO)
    ritardo = np.clip(alto * 0.8 + rng.random(y.size) * 0.2, 0.0, 1.0)

    return {
        "x": x, "y": y, "z": z,
        "riga": riga, "velo": velo, "ritardo": ritardo,
        "ux": ux, "uy": uy, "uz": uz,
        # Coordinate pre-scalate per il rumore, come in FlowMesh: non
        # cambiano mai, e rifare la moltiplicazione a ogni fotogramma
        # sarebbe lavoro ripetuto per niente.
        "nx": ux * 2.2, "ny": uy * 2.2, "nz": uz * 2.2,
    }


_F = _costruisci()
_N_PUNTI = int(_F["x"].size)

# Indici di inizio/fine di ogni riga: servono a disegnarle come
# polilinee — paralleli sulla sfera, fasce orizzontali sul busto. Sono
# loro a dare l'aria di "scansione" invece di una nuvola di puntini.
_BORDI: list[tuple[int, int]] = []
_r = _F["riga"]
_inizio = 0
for _i in range(1, _N_PUNTI + 1):
    if _i == _N_PUNTI or _r[_i] != _r[_inizio]:
        _BORDI.append((_inizio, _i))
        _inizio = _i


def _rumore(t: float) -> np.ndarray:
    """Rumore economico: somma di seni sfasati, come per la massa."""
    nx, ny, nz = _F["nx"], _F["ny"], _F["nz"]
    return (
        np.sin(nx * 1.7 + t * 0.6) * 0.35
        + np.sin(ny * 2.3 - t * 0.5 + nx) * 0.30
        + np.sin(nz * 1.9 + t * 0.4 + ny) * 0.25
        + np.sin((nx + ny + nz) * 1.1 - t * 0.7) * 0.20
    )


def scesa(p: float) -> float:
    """Quanto la sfera e' scesa: 0 dov'era la massa, 1 sul proiettore."""
    k = min(1.0, max(0.0, p) / DISCESA)
    return k * k * (3.0 - 2.0 * k)             # smoothstep


def formata(p: float) -> float:
    """Quanto il busto e' fatto: 0 palla, 1 figura."""
    return max(0.0, min(1.0, (p - FORMA) / (1.0 - FORMA)))


def velo_scia(p: float, passo: float = 1.0) -> int:
    """Opacita' del velo nero: scia mentre si muove, pulito da fermo.

    A figura fatta vale 255 pieno. Un velo parziale su punti immobili
    non e' una scia, e' un accumulo: in pochi fotogrammi il busto
    diventerebbe una macchia bianca. La quota va ricalcolata sulla
    cadenza (`passo`), o cambiando fotogrammi al secondo cambierebbe
    anche la lunghezza della striscia.
    """
    base = 0.30 + 0.70 * formata(p) ** 2
    quota = 1.0 - (1.0 - base) ** passo
    return max(1, min(255, round(quota * 255)))


def _bianco(alpha: float) -> QColor:
    return QColor(255, 255, 255, max(0, min(255, int(alpha * 255))))


def _ambra(alpha: float) -> QColor:
    return QColor(*AMBRA, max(0, min(255, int(alpha * 255))))


# ══════════════════════════════════════════════════════════════════════
#  Il widget
# ══════════════════════════════════════════════════════════════════════
class VoltoUmano(QWidget):
    """La sfera che scende e diventa un busto. E il contrario, chiudendo.

    Fuori si vedono solo apri(), chiudi(), push_voice() e set_stato():
    dentro e' un solo insieme di punti che viaggia fra due posizioni.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._t = 0.0                  # tempo dell'animazione
        self._p = 0.0                  # 0 = la sfera di prima, 1 = il busto
        self._verso = 0.0              # +1 apre, -1 chiude, 0 ferma
        self._giro = 0.0               # rotazione accumulata della sfera
        self._stato = ""
        self._acceso = False
        self._ultimo = 0.0             # quando e' passato l'ultimo fotogramma

        # Da dove parte la sfera: centro e raggio in pixel di questo
        # widget, cioe' dove sta disegnata la massa dell'HUD. Se nessuno
        # lo dice (prova a se stante) si parte da sopra il centro.
        self._sfera: tuple[float, float, float] | None = None

        self._voice_q: deque[float] = deque()
        self._voice = 0.0

        self._punti = [QPointF() for _ in range(_N_PUNTI)]
        self._buffer: QImage | None = None
        self._font_stato: QFont | None = None

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.hide()

    # ────────────────────────────────────────────────────────────── API

    @property
    def acceso(self) -> bool:
        """Vero da quando si chiede l'apertura a quando la chiusura finisce."""
        return self._acceso

    def apri(self, cx: float = 0.0, cy: float = 0.0, raggio: float = 0.0) -> None:
        """Comincia la trasformazione.

        (cx, cy, raggio) sono dove sta disegnata la massa normale, in
        pixel di questo widget: la sfera parte esattamente da li', ed e'
        l'unico modo perche' il passaggio non si veda come un taglio.
        """
        if raggio > 0:
            self.aggiorna_sfera(cx, cy, raggio)
        if self._acceso and self._verso >= 0:
            return
        self._acceso = True
        self._verso = 1.0
        self._ultimo = time.monotonic()
        self._buffer = None
        self.show()
        self.raise_()
        if not self._timer.isActive():
            self._timer.start(FRAME_MS)

    def aggiorna_sfera(self, cx: float, cy: float, raggio: float) -> None:
        """La massa si e' spostata (finestra ridimensionata): si adegua."""
        self._sfera = (cx, cy, raggio)

    def chiudi(self) -> None:
        """Comincia la chiusura: il busto ritorna sfera e risale."""
        if not self._acceso:
            return
        self._verso = -1.0

    def set_stato(self, testo: str) -> None:
        """L'etichetta accanto alla figura: la stessa della riga di stato."""
        self._stato = testo.upper()

    def push_voice(self, livelli: Sequence[float]) -> None:
        """Inviluppo dell'audio in uscita: il nucleo pulsa con la voce."""
        q = self._voice_q
        q.extend(livelli)
        while len(q) > VOICE_MAX_LAG:
            q.popleft()

    def silence_voice(self) -> None:
        self._voice_q.clear()

    # ──────────────────────────────────────────────────────────── ciclo

    def _tick(self) -> None:
        # Il tempo vero, non quello nominale del timer. Con l'intervallo
        # dichiarato l'apertura durava piu' dei secondi promessi: se la
        # finestra e' occupata i fotogrammi arrivano in ritardo, e
        # contarli invece di guardare l'orologio allunga la coreografia
        # (misurato: 3 secondi reali per 2,3 di animazione). Il tetto
        # serve a non fare un salto se il processo si e' fermato.
        adesso = time.monotonic()
        dt = min(0.12, max(0.0, adesso - self._ultimo)) if self._ultimo else 0.022
        self._ultimo = adesso
        passo = dt * 1000.0 / RIFERIMENTO_MS

        if self._verso > 0:
            self._p = min(1.0, self._p + dt / DURATA_APERTURA_S)
            if self._p >= 1.0:
                self._verso = 0.0
        elif self._verso < 0:
            self._p = max(0.0, self._p - dt / DURATA_CHIUSURA_S)
            if self._p <= 0.0:
                # Finita la chiusura si spegne del tutto: nascosto, il
                # widget non riceve piu' paintEvent e non costa niente.
                # Dietro c'e' gia' la massa, che ui.py ha rimesso
                # visibile all'inizio della chiusura, nello stesso punto
                # in cui questa sfera si e' appena fermata.
                self._verso = 0.0
                self._acceso = False
                self._timer.stop()
                self.silence_voice()
                self._buffer = None
                self.hide()
                return

        # La sfera gira finche' e' una sfera, e si ferma diventando
        # corpo. Si accumula l'angolo invece di ricalcolarlo: scalare la
        # velocita' e' una frenata, scalare l'angolo sarebbe un salto
        # indietro.
        self._giro += dt * 1.5 * (1.0 - self.formata)

        raw = self._voice_q.popleft() if self._voice_q else 0.0
        target = min(1.0, (raw * VOICE_GAIN) ** VOICE_CURVE) if raw > 0 else 0.0
        k = min(1.0, (0.55 if target > self._voice else 0.16) * passo)
        self._voice += (target - self._voice) * k

        self._t += dt
        self._cadenza()
        self.update()

    def _cadenza(self) -> None:
        in_movimento = (self._verso != 0.0 or self._voice > 0.01
                        or bool(self._voice_q))
        voluta = FRAME_MS if in_movimento else FRAME_MS_CALMO
        if self._timer.interval() != voluta:
            self._timer.setInterval(voluta)

    # ───────────────────────────────────────────────── le due frazioni

    @property
    def scesa(self) -> float:
        return scesa(self._p)

    @property
    def formata(self) -> float:
        return formata(self._p)

    def resizeEvent(self, a0: QResizeEvent | None) -> None:
        self._buffer = None            # il buffer si ricrea alla misura giusta
        super().resizeEvent(a0)

    # ────────────────────────────────────────────────────────── disegno

    def paintEvent(self, a0: QPaintEvent | None) -> None:
        w, h = self.width(), self.height()
        if w <= 2 or h <= 2:
            return

        # La scala si ricava dall'ingombro vero della figura, non da una
        # frazione a occhio: cosi' la testa non finisce fuori dal bordo
        # quando il riquadro e' piu' alto che largo, e viceversa.
        alto = Y_ALTO - Y_BASE
        scala = min(h * 0.86 / alto, w * 0.62)
        cx = w / 2.0
        cy = h / 2.0 + scala * (Y_ALTO + Y_BASE) / 2.0
        base_y = cy - Y_BASE * scala

        # I punti vanno su un buffer che si ripulisce solo in parte: e'
        # quella la scia. Il nucleo e le scritte no, che sono fermi e si
        # accumulerebbero fino a bruciare di bianco.
        buf = self._tela(w, h)
        bp = QPainter(buf)
        bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bp.fillRect(QRectF(0, 0, w, h), QColor(0, 0, 0, self._velo_scia()))
        self._figura(bp, cx, cy, scala)
        bp.end()

        p = QPainter(self)
        p.drawImage(0, 0, buf)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._proiettore(p, cx, base_y, scala)
        # Il viso si accende per ultimo: prima deve esserci una testa su
        # cui accenderlo, o resta una macchia calda sospesa.
        nucleo = max(0.0, min(1.0, (self._p - 0.78) / 0.22))
        if nucleo > 0.02:
            self._nucleo(p, cx, cy, scala, nucleo)
        self._etichette(p, w, h)
        p.end()

    def _tela(self, w: int, h: int) -> QImage:
        """Il buffer della scia, alla misura dello schermo vero."""
        dpr = self.devicePixelRatioF()
        buf = self._buffer
        if (buf is None or buf.width() != int(w * dpr)
                or buf.height() != int(h * dpr)):
            buf = QImage(int(w * dpr), int(h * dpr), QImage.Format.Format_RGB32)
            buf.setDevicePixelRatio(dpr)
            buf.fill(QColor(0, 0, 0))
            self._buffer = buf
        return buf

    def _velo_scia(self) -> int:
        return velo_scia(self._p, self._timer.interval() / RIFERIMENTO_MS)

    # ---------------------------------------------------------------- pezzi

    def _proiettore(self, p: QPainter, cx: float, cy: float,
                    scala: float) -> None:
        """Il punto di luce sotto la figura.

        Non c'e' dall'inizio: si accende mentre la sfera scende verso di
        lui, come se fosse lei ad accenderlo arrivando.
        """
        forza = self.scesa * (0.40 + 0.60 * (1.0 - self.formata)
                              + self._voice * 0.25)
        if forza <= 0.02:
            return
        raggio = scala * (0.10 + 0.05 * forza)
        g = QRadialGradient(QPointF(cx, cy), raggio)
        g.setColorAt(0.0, _bianco(min(0.95, 0.55 * forza)))
        g.setColorAt(0.35, _ambra(0.18 * forza))
        g.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(g)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), raggio, raggio * 0.55)

    def _posizioni(self, cx: float, cy: float, scala: float
                   ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Dove sta ogni punto adesso: fra la sfera che scende e il busto."""
        scesa = self.scesa
        formata = self.formata

        # --- la sfera: da dov'era la massa a dove si raccoglie --------
        if self._sfera is not None:
            sx_px, sy_px, r_px = self._sfera
            partenza_x = (sx_px - cx) / scala
            partenza_y = (cy - sy_px) / scala
            partenza_r = r_px / scala
        else:
            partenza_x, partenza_y, partenza_r = 0.0, 0.30, 0.42

        centro_x = partenza_x * (1.0 - scesa)
        centro_y = partenza_y + (Y_RACCOLTA - partenza_y) * scesa
        raggio = partenza_r + (RAGGIO_RACCOLTA - partenza_r) * scesa

        # Il rumore la deforma come deforma la massa normale, e si calma
        # mentre diventa un corpo: un busto che ondeggia sarebbe
        # gelatina.
        rr = raggio * (1.0 + _rumore(self._t) * DEFORMAZIONE * (1.0 - formata))
        sx = centro_x + _F["ux"] * rr
        sy = centro_y + _F["uy"] * rr
        sz = _F["uz"] * rr

        # --- il busto, con il respiro ---------------------------------
        respiro = 1.0 + 0.012 * np.sin(self._t * 1.1) + self._voice * 0.035
        fx, fy, fz = _F["x"] * respiro, _F["y"], _F["z"] * respiro

        # Avanzamento per punto: chi ha ritardo alto parte dopo, e con
        # SFASAMENTO arrivano comunque tutti quando la forma e' finita.
        av = np.clip(formata * (1.0 + SFASAMENTO) - _F["ritardo"] * SFASAMENTO,
                     0.0, 1.0)
        av = av * av * (3.0 - 2.0 * av)      # smoothstep: parte e arriva piano

        x = sx + (fx - sx) * av
        y = sy + (fy - sy) * av
        z = sz + (fz - sz) * av

        # --- rotazione: gira da sfera, oscilla appena da busto --------
        ry = self._giro + 0.22 * np.sin(self._t * 0.23) * formata
        cos_y, sin_y = np.cos(ry), np.sin(ry)
        rx = x * cos_y - z * sin_y
        rz = x * sin_y + z * cos_y

        persp = 2.6 / (2.6 + rz)
        px = cx + rx * scala * persp
        py = cy - y * scala * persp
        prof = np.clip((rz + 0.45) / 0.90, 0.0, 1.0)
        return px, py, prof

    def _figura(self, p: QPainter, cx: float, cy: float, scala: float) -> None:
        px, py, prof = self._posizioni(cx, cy, scala)

        # Le coordinate escono da numpy in un colpo solo e finiscono in
        # punti riusati: prenderle una per una costava piu' del doppio
        # (la stessa misura fatta per la mesh in ui.py).
        lx, ly = px.tolist(), py.tolist()
        punti = self._punti
        for punto, x, y in zip(punti, lx, ly, strict=True):
            punto.setX(x)
            punto.setY(y)

        formata = self.formata
        # Le righe si vedono quando sono righe di qualcosa: paralleli
        # sulla sfera, fasce sul busto. Nel mezzo, mentre i punti sono in
        # volo, collegarli disegnerebbe una rete che non esiste.
        anelli = max(1.0 - min(1.0, self._p / FORMA), formata ** 1.5)
        velo = _F["velo"]

        if anelli > 0.02:
            for a, b in _BORDI:
                d = float(prof[a:b].mean())
                # La dissolvenza in basso vale sul busto; sulla sfera no,
                # che in basso ha il suo polo e non deve sbiadire.
                giu = 1.0 - (1.0 - float(velo[a])) * formata
                alpha = (0.025 + d * 0.115) * anelli * giu
                if alpha < 0.012:
                    continue
                p.setPen(QPen(_bianco(alpha), 0.8))
                p.drawPolyline(QPolygonF(punti[a:b] + [punti[a]]))

        # --- i punti, in cinque fasce di profondita' ------------------
        # Cinque chiamate invece di mille: come per la mesh, e' la
        # differenza fra un widget che costa niente e uno che si sente.
        glow = self._voice * 0.22
        # Massimo a meta' strada: li' i punti sono polvere in aria, non
        # superficie di qualcosa, e stanno piu' fiochi.
        in_volo = 1.0 - abs(1.0 - 2.0 * formata)
        fasce = np.clip((prof * 5.0).astype(int), 0, 4)
        for fascia in range(5):
            (idx,) = np.nonzero(fasce == fascia)
            if idx.size == 0:
                continue
            d = (fascia + 0.5) / 5.0
            vivo = 1.0 - 0.35 * in_volo
            pen = QPen(_bianco((0.10 + d * 0.62 + glow) * vivo), 0.8 + d * 2.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoints(QPolygonF([punti[i] for i in idx.tolist()]))

    def _nucleo(self, p: QPainter, cx: float, cy: float, scala: float,
                forza_base: float) -> None:
        """Il calore dove starebbe il viso, e i fili lungo il collo."""
        # Respira sempre un po' anche in silenzio: una luce fissa sembra
        # un LED, una che si muove sembra qualcosa di vivo.
        battito = 0.55 + 0.18 * np.sin(self._t * 1.6) + self._voice * 0.62
        forza = float(np.clip(battito, 0.0, 1.35)) * forza_base

        vx = cx
        vy = cy - 0.50 * scala               # il viso, poco sotto la fronte
        rr = scala * (0.235 + 0.030 * self._voice)

        g = QRadialGradient(QPointF(vx, vy), rr)
        g.setColorAt(0.0, _ambra(min(0.92, 0.70 * forza)))
        g.setColorAt(0.45, _ambra(0.34 * forza))
        g.setColorAt(1.0, QColor(*AMBRA, 0))
        p.setBrush(g)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(vx, vy), rr * 0.80, rr * 1.05)

        # Le righe di scansione sul viso: sono loro a farlo leggere come
        # un volto e non come una macchia calda.
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(7):
            q = (i + 0.5) / 7.0
            largo = rr * 0.66 * float(np.sin(np.pi * q)) ** 0.65
            yy = vy - rr * 0.62 + rr * 1.24 * q
            p.setPen(QPen(_ambra(0.42 * forza), 1.1))
            p.drawLine(QPointF(vx - largo, yy), QPointF(vx + largo, yy))

        # Verticali, non a raggiera: sono fili di energia che salgono dal
        # proiettore lungo il collo, non un ventaglio.
        for i in range(5):
            dx = (i - 2) * scala * 0.024
            alt = scala * (0.11 + 0.02 * float(np.sin(self._t * 2.0 + i)))
            p.setPen(QPen(_ambra(0.26 * forza), 0.9))
            p.drawLine(QPointF(vx + dx, cy - scala * 0.10),
                       QPointF(vx + dx * 1.15, cy - scala * 0.10 + alt))

    def _etichette(self, p: QPainter, w: int, h: int) -> None:
        """Due scritte piccole, di lato: cos'e' e cosa sta facendo.

        Di lato e non sopra: in mezzo c'e' la testa, e una scritta
        centrata le finiva addosso. Nel video di riferimento stanno
        anche loro a destra, all'altezza del viso.
        """
        vivo = max(0.0, min(1.0, (self._p - 0.6) * 2.5))
        if vivo <= 0.02:
            return

        if self._font_stato is None:
            # Import differito: ui.py importa questo modulo, e chiedere
            # qui il carattere al momento del primo disegno evita di
            # dipendere dall'ordine in cui i due file si caricano.
            from ui import mono
            self._font_stato = mono(8, QFont.Weight.Normal, 2.2)

        p.setFont(self._font_stato)
        x = w * 0.74
        y = h * 0.42
        larghezza = w - x - 12
        p.setPen(_bianco(0.30 * vivo))
        p.drawText(QRectF(x, y, larghezza, 18),
                   Qt.AlignmentFlag.AlignLeft, "MODALITA' UMANA")
        if self._stato:
            p.setPen(_ambra(0.58 * vivo))
            p.drawText(QRectF(x, y + 17, larghezza, 18),
                       Qt.AlignmentFlag.AlignLeft, f"STATO: {self._stato}")


# Prova a occhio, senza il resto di V.O.I.D.:
#   venv\Scripts\python.exe ui_volto.py
if __name__ == "__main__":
    import sys

    from PyQt6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    v = VoltoUmano()
    v.resize(900, 760)
    v.setStyleSheet("background: #000;")
    v.show()
    # Come la chiama ui.py: la massa sta in alto al centro.
    v.apri(450.0, 230.0, 150.0)
    v.set_stato("in ascolto")

    # Un finto inviluppo vocale, per vedere il nucleo muoversi.
    finto = QTimer()
    finto.timeout.connect(
        lambda: v.push_voice([abs(np.sin(time.monotonic() * 4.0)) * 0.25]))
    finto.start(40)
    sys.exit(app.exec())
