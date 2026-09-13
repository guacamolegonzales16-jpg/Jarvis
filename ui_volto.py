"""
ui_volto.py — il volto della modalita' umana
---------------------------------------------
La massa scende, si raccoglie e diventa un busto fatto di luce.

COS'E'
Nella modalita' umana la sfera wireframe che sta al centro dell'HUD non
viene sostituita da un'altra animazione: e' LEI che si trasforma. Scende,
si stringe in una palla dove poi ci sara' il collo, e da quella palla le
particelle si aprono su una figura: testa, collo, spalle, il petto
tagliato dal bordo in basso. A figura fatta restano solo punti bianchi su
nero pieno — nessuna linea, nessun gradiente di fondo, nessun colore.

COME SI LEGGE UN VOLUME FATTO SOLO DI PUNTI
Un busto disegnato con punti sparsi uniformi e' una sagoma piatta: da
davanti non si capisce dove la testa gira. La forma arriva per
sottrazione, cioe' da DOVE mancano i punti:

- sui bordi della silhouette la superficie scorre di taglio rispetto a
  chi guarda, e i punti si addensano. E' il contorno, senza una linea;
- la luce viene da davanti, in alto a sinistra: le superfici girate
  verso di lei tengono piu' punti, e piu' grandi e luminosi;
- dove la superficie guarda dritta verso di noi (il centro del viso e
  del petto) e dove e' in ombra i punti si diradano fino a quasi
  sparire. Il vuoto al centro del viso e' quello che lo fa sembrare
  tondo.

Ogni punto nasce da un campionamento della superficie vera (un profilo di
rivoluzione schiacciato davanti-dietro) e sopravvive con una probabilita'
che dipende da questi due fattori. Si fa una volta sola, all'import.

PERCHE' UNA SOLA ANIMAZIONE E NON DUE
Far sparire la massa e accendere una figura altrove sono due eventi, e
si vedono come due eventi. Questa invece e' una cosa sola che cambia
forma, e per leggersi cosi' deve partire esattamente da dove stava la
massa e con il suo raggio — per questo apri() li vuole come argomenti.

I punti sono sempre gli stessi dal primo fotogramma all'ultimo: sulla
sfera stanno a una latitudine che corrisponde alla loro altezza sul
busto, e ogni punto tiene il suo angolo attorno all'asse verticale,
quindi nessuno attraversa la figura per andare al proprio posto. Gli
anelli della sfera si vedono solo finche' e' una sfera: sono loro a farla
sembrare la massa di un attimo prima, e spariscono prima che la forma
cominci.

LA SCIA
Durante la trasformazione il velo nero e' parziale: i punti lasciano una
striscia, e si vede una massa che cade invece di una sequenza di
posizioni. A figura fatta non serve piu', e il disegno smette di passare
dal buffer: e' il caso piu' frequente, e risparmia una copia dello
schermo intero a ogni fotogramma.

A RIPOSO
Il busto non gira e non ondeggia: ogni punto trema di un pixel o due con
un moto suo, e tutta la figura respira di un 2% ogni quattro secondi.
Quando V.O.I.D. parla il bagliore delle particelle si allarga e il
respiro si gonfia appena: e' quello che fa vedere che parla, ora che non
c'e' piu' un nucleo colorato sul viso.

PERCHE' SESSANTA FOTOGRAMMI COSTANO POCO
Misurato su 5000 particelle a 1920x670, prima di scegliere:
- disegnarle come punti di QPainter, col bagliore come secondo punto
  largo e trasparente: 8 ms i punti, 11 il bagliore. Non ci sta;
- disegnarle come sprite — un'immagine piccola gia' sfumata per ogni
  dimensione — tutte in una chiamata a drawPixmapFragments: 1,7 ms,
  aggiornamento delle posizioni compreso.
Il bagliore sta dentro lo sprite, quindi segue il tremolio e il respiro
senza nessuna cache da rifare quando la finestra cambia misura. Le
posizioni, le dimensioni, le opacita' e le fasi del tremolio si
calcolano all'import; il ridimensionamento ricalcola solo la conversione
in pixel.

PERCHE' UN FILE A PARTE
ui.py e' gia' millecinquecento righe. Questo widget non condivide niente
con gli altri se non il carattere monospazio, e il giorno in cui il
volto si vorra' rifare si rifa' qui senza rileggere il resto.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Sequence
from typing import Any, cast

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
    QResizeEvent,
)
from PyQt6.QtWidgets import QWidget

# ── il colore dell'etichetta di stato ─────────────────────────────────
# La figura e' solo bianca. L'ambra resta nella scritta di lato, che non
# fa parte del corpo e continua a dire, con l'unico colore
# dell'interfaccia, che la modalita' umana e' accesa.
AMBRA = (255, 150, 46)

# ── tempi ─────────────────────────────────────────────────────────────
DURATA_APERTURA_S = 2.8
DURATA_CHIUSURA_S = 1.4

# La coreografia dentro l'apertura, in frazioni di p:
#   0 .. DISCESA    la sfera scende e si raccoglie
#   FORMA .. 1      le particelle si aprono e fanno il busto
# I due tratti si sovrappongono di proposito: le prime particelle
# partono mentre la palla sta ancora scendendo, ed e' quella
# sovrapposizione a far leggere il movimento come continuo.
DISCESA = 0.42
FORMA = 0.34

# Quanto sono sfasati gli arrivi dei punti. Zero significherebbe "tutti
# insieme", e si vedrebbe comparire un'immagine invece di formarsi una
# figura.
SFASAMENTO = 0.55

# ── cadenza ───────────────────────────────────────────────────────────
# Sessanta al secondo, sempre, finche' il volto e' visibile: il tremolio
# a riposo non si ferma mai, e una cadenza ridotta "da fermi" qui non
# esiste. Da nascosto il timer e' spento e non costa niente.
FRAME_MS = 16

# Il velo della scia e' tarato su questo intervallo: a cadenze diverse
# si ricalcola, cosi' la striscia dura lo stesso tempo e non lo stesso
# numero di fotogrammi.
RIFERIMENTO_MS = 22.0

VOICE_MAX_LAG = 4
VOICE_GAIN = 3.4
VOICE_CURVE = 0.65

# ── riposo ────────────────────────────────────────────────────────────
RESPIRO_PERIODO_S = 4.0
RESPIRO_AMPIEZZA = 0.02        # scala da 1.00 a 1.02
TREMOLIO_MIN_PX = 1.0
TREMOLIO_MAX_PX = 2.0


# ══════════════════════════════════════════════════════════════════════
#  La figura, calcolata una volta all'import
# ══════════════════════════════════════════════════════════════════════
N_PUNTI = 5200
BANDE = 40

# Dove comincia e dove finisce la figura, in unita' di "mezzo busto".
# Le proporzioni sono misurate sull'immagine di riferimento, non scelte
# a occhio: le spalle sono larghe quasi tre volte la testa, la testa e'
# alta la meta' della larghezza delle spalle, il collo e' largo due terzi
# della testa. Sbagliarle fa un ovetto su un barile invece di un busto.
Y_ALTO = 0.93
Y_BASSO = -0.62

# Dove il bordo inferiore del riquadro taglia il petto. Sotto ci sono
# ancora punti: la figura non finisce, esce dall'inquadratura.
Y_TAGLIO = -0.46

# Quanto spazio nero resta sopra la testa, in frazione dell'altezza.
MARGINE_ALTO = 0.10

# Dove si raccoglie la sfera prima di aprirsi: dentro la figura, all'
# altezza del collo, e non sotto — sotto adesso c'e' il bordo del
# riquadro, e la palla si raccoglierebbe fuori dallo schermo.
Y_RACCOLTA = 0.08
RAGGIO_RACCOLTA = 0.24

# Di quanto il rumore deforma la sfera mentre scende. E' lo stesso
# ordine di grandezza della massa normale (FlowMesh, in ui.py): serve a
# far sembrare questa sfera la stessa sfera di un attimo prima.
DEFORMAZIONE = 0.21

# Da dove viene la luce: davanti, in alto, da sinistra. x verso destra,
# y verso l'alto, z verso chi guarda.
LUCE = np.array([-0.55, 0.60, 0.58]) / np.linalg.norm([-0.55, 0.60, 0.58])

# La testa: centro, mezza altezza, raggi. Il collo comincia dove la
# testa, scendendo, e' larga quanto lui: cosi' la mascella si chiude sul
# collo invece di finire in una punta nascosta dentro.
_TESTA_Y, _TESTA_H, _TESTA_RX, _TESTA_RZ = 0.53, 0.40, 0.305, 0.33
_COLLO_ALTO_R, _COLLO_BASSO_R = 0.17, 0.20
_MENTO = _TESTA_Y - _TESTA_H * float(np.sqrt(1.0 - (_COLLO_ALTO_R / _TESTA_RX) ** 2))


def _profilo(y: np.ndarray | float) -> tuple[np.ndarray, np.ndarray]:
    """Larghezza della figura all'altezza y, in (raggio_x, raggio_z).

    Tre pezzi attaccati: testa, collo, spalle col petto. I numeri non
    vengono da un modello anatomico ma dall'immagine: e' una silhouette,
    non un manichino. Accetta anche array, perche' all'import si
    campionano centomila altezze in un colpo.
    """
    y = np.asarray(y, dtype=float)

    # Testa: un ellissoide, un po' piu' profondo che largo.
    t = (y - _TESTA_Y) / _TESTA_H
    testa = np.sqrt(np.clip(1.0 - t * t, 0.0, None))

    # Collo: corto, e si allarga appena verso le spalle.
    k_collo = np.clip((_MENTO - y) / (_MENTO + 0.02), 0.0, 1.0)
    collo = _COLLO_ALTO_R + (_COLLO_BASSO_R - _COLLO_ALTO_R) * k_collo

    # Spalle: una cupola bassa e larga, sottile davanti-dietro. Sotto la
    # linea delle spalle il petto si allarga appena: sono le braccia.
    k = np.clip((-0.02 - y) / 0.42, 0.0, 1.0)
    morbido = k * k * (3.0 - 2.0 * k)                  # smoothstep
    braccia = np.clip((-0.44 - y) / 0.20, 0.0, None)
    spalle_x = _COLLO_BASSO_R + 0.615 * morbido + 0.05 * braccia
    spalle_z = _COLLO_BASSO_R * 0.95 + 0.12 * morbido

    rx = np.where(y >= _MENTO, _TESTA_RX * testa, np.where(y >= -0.02, collo, spalle_x))
    rz = np.where(y >= _MENTO, _TESTA_RZ * testa, np.where(y >= -0.02, collo, spalle_z))
    return rx, rz


def _costruisci() -> dict[str, np.ndarray]:
    """Le particelle del busto, e dove stanno sulla sfera di partenza."""
    rng = np.random.default_rng(48)

    # --- campioni sulla superficie ----------------------------------
    # Altezza e angolo uniformi non danno punti uniformi sulla superficie
    # (sulla cima della testa si ammucchierebbero): ogni candidato pesa
    # quanto l'area che rappresenta.
    m = 160_000
    y = rng.uniform(Y_BASSO, Y_ALTO, m)
    ang = rng.uniform(0.0, 2.0 * np.pi, m)
    rx, rz = _profilo(y)
    h = 1e-3
    rx_su, rz_su = _profilo(y + h)
    rx_giu, rz_giu = _profilo(y - h)
    drx = (rx_su - rx_giu) / (2.0 * h)
    drz = (rz_su - rz_giu) / (2.0 * h)

    c, s = np.cos(ang), np.sin(ang)
    # Normale = d/dy x d/dangolo, che esce dalla figura (ad angolo zero
    # punta verso +x). La sua lunghezza e' l'area del candidato.
    nx = rz * c
    ny = -(rx * drx * c * c + rz * drz * s * s)
    nz = rx * s
    area = np.sqrt(nx * nx + ny * ny + nz * nz)
    lung = np.maximum(area, 1e-9)
    nx, ny, nz = nx / lung, ny / lung, nz / lung

    # --- quanta luce, e quanto e' di taglio -------------------------
    luce = np.clip(nx * LUCE[0] + ny * LUCE[1] + nz * LUCE[2], 0.0, 1.0)
    taglio = 1.0 - np.abs(nz)
    # La parte dietro non si vede: sopravvive solo quella che sporge
    # oltre il bordo, che e' ancora silhouette.
    davanti = np.clip((nz + 0.25) / 0.40, 0.0, 1.0)
    davanti = davanti * davanti * (3.0 - 2.0 * davanti)

    # Il bordo tiene punti anche in ombra, ma meno che in luce: e' cosi'
    # che il contorno destro resta leggibile senza pareggiare il sinistro.
    bordo = 0.55 * taglio ** 2.5 * (0.45 + 0.55 * np.sqrt(luce))
    illuminato = 0.04 + 0.42 * luce ** 2.0
    vivo = np.clip((bordo + illuminato) / 0.75, 0.0, 1.0) * davanti

    peso_area = np.clip(area / np.quantile(area, 0.99), 0.0, 1.0)
    (tenuti,) = np.nonzero(rng.random(m) < vivo * peso_area)
    if tenuti.size > N_PUNTI:
        tenuti = rng.choice(tenuti, N_PUNTI, replace=False)

    y, ang = y[tenuti], ang[tenuti]
    rx, rz, luce = rx[tenuti], rz[tenuti], luce[tenuti]

    # In ordine di altezza (e di angolo dentro la stessa fascia): la
    # fascia piu' alta del busto e' il polo nord della sfera.
    alto = (Y_ALTO - y) / (Y_ALTO - Y_BASSO)
    banda = np.clip((alto * BANDE).astype(int), 0, BANDE - 1)
    ordine = np.lexsort((ang, banda))
    y, ang, rx, rz, luce, banda, alto = (
        y[ordine], ang[ordine], rx[ordine], rz[ordine],
        luce[ordine], banda[ordine], alto[ordine])
    n = y.size

    # --- la stessa particella sulla sfera ---------------------------
    # Latitudine dall'altezza, longitudine = il suo angolo: con l'angolo
    # conservato ogni punto va al suo posto dalla stessa parte.
    theta = np.pi * np.clip(alto, 0.0, 1.0)
    ux = np.sin(theta) * np.cos(ang)
    uy = np.cos(theta)
    uz = np.sin(theta) * np.sin(ang)

    # Ordine di arrivo: dal basso verso l'alto, con un po' di casualita'
    # perche' non si veda una riga che sale.
    ritardo = np.clip((1.0 - alto) * 0.8 + rng.random(n) * 0.2, 0.0, 1.0)

    # --- come e' fatta ogni particella ------------------------------
    # Dimensione da 1 a 4 pixel e opacita' da 0.3 a 1, a caso: ma il caso
    # e' piegato dalla luce, cosi' le particelle grandi e piene stanno
    # soprattutto dal lato illuminato. La maggior parte resta piccola:
    # nell'immagine e' una polvere, con qualche punto grosso qua e la'.
    dim = 1.0 + 3.0 * rng.random(n) ** (2.8 - 1.4 * luce)
    alpha = 0.30 + 0.70 * rng.random(n) ** (1.7 - 1.3 * luce)

    return {
        "x": rx * np.cos(ang), "y": y, "z": rz * np.sin(ang),
        "rx": rx, "rz": rz, "ang": ang, "banda": banda,
        "ritardo": ritardo, "dim": dim, "alpha": alpha,
        "ux": ux, "uy": uy, "uz": uz,
        # Coordinate pre-scalate per il rumore, come in FlowMesh: non
        # cambiano mai, e rifare la moltiplicazione a ogni fotogramma
        # sarebbe lavoro ripetuto per niente.
        "nx": ux * 2.2, "ny": uy * 2.2, "nz": uz * 2.2,
        # Il tremolio: due seni per asse, con frequenze e fasi proprie.
        # Due frequenze non commensurabili non si ripetono a occhio.
        "amp": rng.uniform(TREMOLIO_MIN_PX, TREMOLIO_MAX_PX, n),
        "fx1": rng.uniform(0.0, 2.0 * np.pi, n), "wx1": rng.uniform(0.7, 1.6, n),
        "fx2": rng.uniform(0.0, 2.0 * np.pi, n), "wx2": rng.uniform(2.1, 3.3, n),
        "fy1": rng.uniform(0.0, 2.0 * np.pi, n), "wy1": rng.uniform(0.6, 1.5, n),
        "fy2": rng.uniform(0.0, 2.0 * np.pi, n), "wy2": rng.uniform(1.9, 3.1, n),
    }


_F = _costruisci()
_N_PUNTI = int(_F["x"].size)

# Indici di inizio/fine di ogni fascia di altezza. Il busto non le
# disegna come righe, ma restano la struttura che lega il busto alla
# sfera: la prima fascia e' il polo nord.
_BORDI: list[tuple[int, int]] = []
_b = _F["banda"]
_inizio = 0
for _i in range(1, _N_PUNTI + 1):
    if _i == _N_PUNTI or _b[_i] != _b[_inizio]:
        _BORDI.append((_inizio, _i))
        _inizio = _i

# ── gli sprite ────────────────────────────────────────────────────────
# Quattro disegni, uno per dimensione (1, 2, 3, 4 px): un punto pieno e il
# suo bagliore, affiancati in un'unica immagine.
#
# Ogni dimensione ha la sua cella, e la cella e' appena piu' grande del
# bagliore con la voce al massimo. Il costo di uno sprite e' quanti pixel
# copre, e la maggior parte delle particelle e' da un pixel: con una
# cella unica da 30 costavano come quelle da quattro. Misurato: 20 ms con
# celle uniche disegnate al doppio e rimpicciolite, 3 con queste.
CELLE = (12, 14, 18, 22)       # lato della cella per dimensione 1, 2, 3, 4
LIVELLI_VOCE = 12              # quanti atlanti diversi per l'intensita' della voce
_CLASSE = (np.clip(np.rint(_F["dim"]), 1, 4).astype(int) - 1)
_CELLA_X = [float(sum(CELLE[:i])) for i in range(4)]

# Gli anelli della sfera durante la discesa: latitudini fisse, disegnate
# come polilinee. Esistono solo finche' e' una sfera.
ANELLI = 12
_SEGMENTI = 48
_lat = np.pi * (np.arange(ANELLI) + 0.5) / ANELLI
_lon = np.linspace(0.0, 2.0 * np.pi, _SEGMENTI + 1)
_ANELLO_X = np.sin(_lat)[:, None] * np.cos(_lon)[None, :]
_ANELLO_Y = np.cos(_lat)[:, None] * np.ones_like(_lon)[None, :]
_ANELLO_Z = np.sin(_lat)[:, None] * np.sin(_lon)[None, :]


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
    """Quanto la sfera e' scesa: 0 dov'era la massa, 1 dove si raccoglie."""
    k = min(1.0, max(0.0, p) / DISCESA)
    return k * k * (3.0 - 2.0 * k)             # smoothstep


def formata(p: float) -> float:
    """Quanto il busto e' fatto: 0 palla, 1 figura."""
    return max(0.0, min(1.0, (p - FORMA) / (1.0 - FORMA)))


def velo_scia(p: float, passo: float = 1.0) -> int:
    """Opacita' del velo nero: scia mentre si muove, pulito da fermo.

    A figura fatta vale 255 pieno. Un velo parziale su punti quasi fermi
    non e' una scia, e' un accumulo: in pochi fotogrammi il busto
    diventerebbe una macchia bianca. La quota va ricalcolata sulla
    cadenza (`passo`), o cambiando fotogrammi al secondo cambierebbe
    anche la lunghezza della striscia.
    """
    base = 0.30 + 0.70 * formata(p) ** 2
    quota = 1.0 - (1.0 - base) ** passo
    return max(1, min(255, round(quota * 255)))


def inquadratura(w: float, h: float) -> tuple[float, float, float]:
    """Centro orizzontale, y dello zero e scala, in pixel del riquadro.

    Il petto deve uscire dal bordo in basso, quindi si parte da li': il
    taglio sta sul bordo, e la scala e' la piu' grande che lascia il
    margine sopra la testa e le spalle dentro la larghezza.
    """
    alto = Y_ALTO - Y_TAGLIO
    scala = min(h * (1.0 - MARGINE_ALTO) / alto, w * 0.92 / 1.80)
    return w / 2.0, h + Y_TAGLIO * scala, scala


def _bianco(alpha: float) -> QColor:
    return QColor(255, 255, 255, max(0, min(255, int(alpha * 255))))


def _ambra(alpha: float) -> QColor:
    return QColor(*AMBRA, max(0, min(255, int(alpha * 255))))


def atlante(voce: float) -> QPixmap:
    """I quattro sprite, con il bagliore gonfiato quanto dice la voce.

    Serve una QGuiApplication viva: si chiama dal widget, non all'import.
    """
    img = QImage(sum(CELLE), max(CELLE), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    for i, lato in enumerate(CELLE):
        dim = i + 1.0
        centro = QPointF(_CELLA_X[i] + lato / 2.0, lato / 2.0)
        r_punto = dim / 2.0
        # Il bagliore e' leggero: attorno al punto, non una nebbia. Con la
        # voce si allarga fino al bordo della cella e si accende un poco.
        r_max = lato / 2.0 - 0.5
        r_alone = r_max * (0.72 + 0.28 * voce)
        forza = 0.26 + 0.20 * voce
        g = QRadialGradient(centro, r_alone)
        g.setColorAt(0.0, _bianco(forza))
        g.setColorAt(min(0.9, r_punto / r_alone), _bianco(forza * 0.85))
        g.setColorAt(0.55, _bianco(forza * 0.22))
        g.setColorAt(1.0, _bianco(0.0))
        p.setBrush(g)
        p.drawEllipse(centro, r_alone, r_alone)
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(centro, r_punto, r_punto)
    p.end()
    return QPixmap.fromImage(img)


def _poligono(n: int) -> tuple[QPolygonF, np.ndarray]:
    """Un QPolygonF di n punti e una vista numpy sulla sua memoria.

    Scrivere nella vista e' scrivere nel poligono: nessuna copia, nessun
    QPointF. Il poligono non va mai copiato dopo, o la vista resterebbe
    attaccata alla memoria vecchia.
    """
    poly = QPolygonF([QPointF()] * n)
    ptr = poly.data()
    assert ptr is not None
    ptr.setsize(16 * n)
    # sip.voidptr espone la sua memoria come buffer, ma gli stub di PyQt6
    # non lo dichiarano: il cast dice a pyright quello che a runtime e'
    # gia' vero (e verificato dai test, che disegnano davvero).
    vista = np.frombuffer(cast(Any, ptr), dtype=np.float64).reshape(n, 2)
    return poly, vista


# ══════════════════════════════════════════════════════════════════════
#  Il widget
# ══════════════════════════════════════════════════════════════════════
class VoltoUmano(QWidget):
    """La sfera che scende e diventa un busto. E il contrario, chiudendo.

    Fuori si vedono solo apri(), chiudi(), aggiorna_sfera(), push_voice(),
    silence_voice(), set_stato() e acceso: dentro e' un solo insieme di
    punti che viaggia fra due posizioni.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._t = 0.0                  # tempo dell'animazione
        self._p = 0.0                  # 0 = la sfera di prima, 1 = il busto
        self._verso = 0.0              # +1 apre, -1 chiude, 0 ferma
        self._giro = 0.0               # rotazione accumulata degli anelli
        self._stato = ""
        self._acceso = False
        self._ultimo = 0.0             # quando e' passato l'ultimo fotogramma

        # Da dove parte la sfera: centro e raggio in pixel di questo
        # widget, cioe' dove sta disegnata la massa dell'HUD. Se nessuno
        # lo dice (prova a se stante) si parte da sopra il centro.
        self._sfera: tuple[float, float, float] | None = None

        self._voice_q: deque[float] = deque()
        self._voice = 0.0

        # Uno sprite per particella, creato una volta: a ogni fotogramma
        # cambiano solo x e y. L'opacita' di ognuna e' fissa.
        self._atlanti: list[QPixmap] = []
        self._frammenti = [
            QPainter.PixmapFragment.create(
                QPointF(), QRectF(_CELLA_X[c], 0.0, float(CELLE[c]), float(CELLE[c])),
                1.0, 1.0, 0.0, float(a))
            for c, a in zip(_CLASSE.tolist(), _F["alpha"].tolist(), strict=True)
        ]
        self._anelli = [_poligono(_SEGMENTI + 1) for _ in range(ANELLI)]

        # Il busto fermo in pixel, ricalcolato solo quando cambia la
        # misura: e' l'unica cosa che il ridimensionamento tocca.
        self._misura: tuple[int, int] | None = None
        self._base_x = np.zeros(_N_PUNTI)
        self._base_y = np.zeros(_N_PUNTI)
        self._perno = (0.0, 0.0)

        self._buffer: QImage | None = None
        self._font_stato: QFont | None = None

        self._timer = QTimer(self)
        # Il timer normale di Windows arrotonda con scarti di qualche
        # millisecondo: a sessanta al secondo si vede.
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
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
        """Inviluppo dell'audio in uscita: il bagliore si allarga con la voce."""
        q = self._voice_q
        q.extend(livelli)
        while len(q) > VOICE_MAX_LAG:
            q.popleft()

    def silence_voice(self) -> None:
        self._voice_q.clear()

    # ──────────────────────────────────────────────────────────── ciclo

    def _tick(self) -> None:
        # Il tempo vero, non quello nominale del timer. Se la finestra e'
        # occupata i fotogrammi arrivano in ritardo, e contarli invece di
        # guardare l'orologio allungherebbe la coreografia (misurato: 3
        # secondi reali per 2,3 di animazione). Il tetto serve a non fare
        # un salto se il processo si e' fermato.
        adesso = time.monotonic()
        dt = min(0.12, max(0.0, adesso - self._ultimo)) if self._ultimo else FRAME_MS / 1000.0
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

        # Gli anelli girano finche' e' una sfera e si fermano diventando
        # corpo. Si accumula l'angolo invece di ricalcolarlo: scalare la
        # velocita' e' una frenata, scalare l'angolo sarebbe un salto.
        self._giro += dt * 1.5 * (1.0 - self.formata)

        raw = self._voice_q.popleft() if self._voice_q else 0.0
        target = min(1.0, (raw * VOICE_GAIN) ** VOICE_CURVE) if raw > 0 else 0.0
        k = min(1.0, (0.55 if target > self._voice else 0.16) * passo)
        self._voice += (target - self._voice) * k

        self._t += dt
        self.update()

    # ───────────────────────────────────────────────── le due frazioni

    @property
    def scesa(self) -> float:
        return scesa(self._p)

    @property
    def formata(self) -> float:
        return formata(self._p)

    def resizeEvent(self, a0: QResizeEvent | None) -> None:
        # Solo la conversione in pixel: le particelle restano quelle.
        self._buffer = None
        self._misura = None
        super().resizeEvent(a0)

    # ────────────────────────────────────────────────────────── disegno

    def paintEvent(self, a0: QPaintEvent | None) -> None:
        w, h = self.width(), self.height()
        if w <= 2 or h <= 2:
            return
        p = QPainter(self)
        self.disegna(p, w, h)
        p.end()

    def disegna(self, p: QPainter, w: int, h: int) -> None:
        """Un fotogramma intero. Separato da paintEvent per poterlo misurare."""
        cx, cy, scala = inquadratura(w, h)

        if self._p >= 1.0 and self._verso >= 0:
            # Figura fatta: niente scia, quindi niente buffer. E' il caso
            # di gran lunga piu' frequente.
            self._buffer = None
            p.fillRect(QRectF(0, 0, w, h), QColor(0, 0, 0))
            px, py = self._riposo(w, h, cx, cy, scala)
            self._particelle(p, px, py, 1.0)
        else:
            # I punti vanno su un buffer che si ripulisce solo in parte: e'
            # quella la scia.
            buf = self._tela(w, h)
            bp = QPainter(buf)
            bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            bp.fillRect(QRectF(0, 0, w, h), QColor(0, 0, 0, self._velo_scia()))
            self._trasformazione(bp, w, h, cx, cy, scala)
            bp.end()
            p.drawImage(0, 0, buf)

        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._etichette(p, w, h)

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
        return velo_scia(self._p, max(self._timer.interval(), 1) / RIFERIMENTO_MS)

    # ---------------------------------------------------------------- pezzi

    def _base(self, w: int, h: int, cx: float, cy: float, scala: float) -> None:
        """Il busto fermo in pixel, ricalcolato solo se la misura cambia."""
        if self._misura == (w, h):
            return
        self._misura = (w, h)
        self._base_x = cx + _F["x"] * scala
        self._base_y = cy - _F["y"] * scala
        # Il respiro si allarga dal centro della parte visibile: la testa
        # sale di pochi pixel e il petto scende oltre il bordo, invece di
        # far saltare tutto verso l'alto.
        self._perno = (cx, cy - (Y_ALTO + Y_TAGLIO) / 2.0 * scala)

    def _tremolio(self) -> tuple[np.ndarray, np.ndarray]:
        """Lo spostamento di ogni punto adesso, in pixel."""
        t = self._t
        a = _F["amp"]
        jx = a * (0.62 * np.sin(_F["wx1"] * t + _F["fx1"])
                  + 0.38 * np.sin(_F["wx2"] * t + _F["fx2"]))
        jy = a * (0.62 * np.sin(_F["wy1"] * t + _F["fy1"])
                  + 0.38 * np.sin(_F["wy2"] * t + _F["fy2"]))
        return jx, jy

    def _respiro(self) -> float:
        onda = 0.5 - 0.5 * np.cos(self._t * 2.0 * np.pi / RESPIRO_PERIODO_S)
        return 1.0 + RESPIRO_AMPIEZZA * float(onda) + 0.008 * self._voice

    def _riposo(self, w: int, h: int, cx: float, cy: float, scala: float
                ) -> tuple[np.ndarray, np.ndarray]:
        """Le posizioni a figura fatta: la base, il respiro, il tremolio."""
        self._base(w, h, cx, cy, scala)
        s = self._respiro()
        ox, oy = self._perno
        jx, jy = self._tremolio()
        return (ox + (self._base_x - ox) * s + jx,
                oy + (self._base_y - oy) * s + jy)

    def _particelle(self, p: QPainter, px: np.ndarray, py: np.ndarray,
                    vivo: float) -> None:
        """Tutte le particelle, in una chiamata sola."""
        if not self._atlanti:
            self._atlanti = [atlante(i / (LIVELLI_VOCE - 1))
                             for i in range(LIVELLI_VOCE)]
        for f, x, y in zip(self._frammenti, px.tolist(), py.tolist(), strict=True):
            f.x = x
            f.y = y
        livello = min(LIVELLI_VOCE - 1, int(self._voice * (LIVELLI_VOCE - 1) + 0.5))
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setOpacity(vivo)
        # Gli stub vogliono un array.array; Qt accetta la lista, ed e' la
        # lista che si riusa fotogramma dopo fotogramma senza copiarla.
        p.drawPixmapFragments(cast(Any, self._frammenti), self._atlanti[livello])
        p.restore()

    def _trasformazione(self, p: QPainter, w: int, h: int,
                        cx: float, cy: float, scala: float) -> None:
        """Dove sta ogni punto fra la sfera che scende e il busto."""
        scesa = self.scesa
        formata = self.formata

        # --- la sfera: da dov'era la massa a dove si raccoglie --------
        if self._sfera is not None:
            sx_px, sy_px, r_px = self._sfera
            partenza_x = (sx_px - cx) / scala
            partenza_y = (cy - sy_px) / scala
            partenza_r = r_px / scala
        else:
            partenza_x, partenza_y, partenza_r = 0.0, 0.55, 0.42

        centro_x = partenza_x * (1.0 - scesa)
        centro_y = partenza_y + (Y_RACCOLTA - partenza_y) * scesa
        raggio = partenza_r + (RAGGIO_RACCOLTA - partenza_r) * scesa

        # --- gli anelli: la sfera sembra ancora la massa --------------
        anelli = 1.0 - min(1.0, self._p / FORMA)
        if anelli > 0.02:
            self._disegna_anelli(p, cx, cy, scala, centro_x, centro_y,
                                 raggio, anelli)

        # Il rumore la deforma come deforma la massa normale, e si calma
        # mentre diventa un corpo: un busto che ondeggia sarebbe gelatina.
        rr = raggio * (1.0 + _rumore(self._t) * DEFORMAZIONE * (1.0 - formata))
        sfera_y = centro_y + _F["uy"] * rr
        sfera_r = np.sqrt(_F["ux"] ** 2 + _F["uz"] ** 2) * rr

        # Avanzamento per punto: chi ha ritardo alto parte dopo, e con
        # SFASAMENTO arrivano comunque tutti quando la forma e' finita.
        av = np.clip(formata * (1.0 + SFASAMENTO) - _F["ritardo"] * SFASAMENTO,
                     0.0, 1.0)
        av = av * av * (3.0 - 2.0 * av)          # smoothstep: parte e arriva piano

        # Si interpola in coordinate cilindriche, non cartesiane: raggio,
        # altezza e centro cambiano, l'angolo resta. Cosi' ogni punto
        # scivola lungo il fianco invece di tagliare la figura.
        ang = _F["ang"]
        raggio_x = sfera_r + (_F["rx"] - sfera_r) * av
        raggio_z = sfera_r + (_F["rz"] - sfera_r) * av
        x = centro_x * (1.0 - av) + raggio_x * np.cos(ang)
        z = raggio_z * np.sin(ang)
        y = sfera_y + (_F["y"] - sfera_y) * av

        # Prospettiva da sfera, che si spegne diventando busto: la figura
        # finale e' vista di fronte, piatta come nell'immagine.
        persp = 1.0 + (2.6 / (2.6 - z) - 1.0) * (1.0 - formata)
        px = cx + x * scala * persp
        py = cy - y * scala * persp

        # Chi e' arrivato respira e trema come a riposo: niente scatto
        # alla fine dell'apertura.
        self._base(w, h, cx, cy, scala)
        s = self._respiro()
        ox, oy = self._perno
        jx, jy = self._tremolio()
        px = px + ((ox + (px - ox) * s + jx) - px) * av
        py = py + ((oy + (py - oy) * s + jy) - py) * av

        # A meta' strada i punti sono polvere in aria, non superficie di
        # qualcosa, e stanno piu' fiochi.
        in_volo = 1.0 - abs(1.0 - 2.0 * formata)
        self._particelle(p, px, py, 1.0 - 0.35 * in_volo)

    def _disegna_anelli(self, p: QPainter, cx: float, cy: float, scala: float,
                        centro_x: float, centro_y: float, raggio: float,
                        forza: float) -> None:
        cos_y, sin_y = np.cos(self._giro), np.sin(self._giro)
        xr = _ANELLO_X * cos_y - _ANELLO_Z * sin_y
        zr = _ANELLO_X * sin_y + _ANELLO_Z * cos_y
        persp = 2.6 / (2.6 - zr * raggio)
        px = cx + (centro_x + xr * raggio) * scala * persp
        py = cy - (centro_y + _ANELLO_Y * raggio) * scala * persp
        vicino = np.clip((zr.mean(axis=1) + 1.0) / 2.0, 0.0, 1.0)
        for i, (poly, vista) in enumerate(self._anelli):
            alpha = (0.025 + float(vicino[i]) * 0.115) * forza
            if alpha < 0.012:
                continue
            vista[:, 0] = px[i]
            vista[:, 1] = py[i]
            p.setPen(QPen(_bianco(alpha), 0.8))
            p.drawPolyline(poly)

    def _etichette(self, p: QPainter, w: int, h: int) -> None:
        """Due scritte piccole, di lato: cos'e' e cosa sta facendo.

        Di lato e non sopra: in mezzo c'e' la testa, e una scritta
        centrata le finiva addosso.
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
#   .venv\Scripts\python.exe ui_volto.py
if __name__ == "__main__":
    import sys

    from PyQt6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    v = VoltoUmano()
    v.resize(1280, 640)
    v.show()
    # Come la chiama ui.py: la massa sta in alto al centro.
    v.apri(640.0, 230.0, 150.0)
    v.set_stato("in ascolto")

    # Un finto inviluppo vocale, per vedere il bagliore muoversi.
    finto = QTimer()
    finto.timeout.connect(
        lambda: v.push_voice([abs(np.sin(time.monotonic() * 4.0)) * 0.25]))
    finto.start(40)
    sys.exit(app.exec())
