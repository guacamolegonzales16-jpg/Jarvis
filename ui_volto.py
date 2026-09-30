"""
ui_volto.py — il volto della modalita' umana
---------------------------------------------
La massa scende, si raccoglie e diventa un busto fatto di punti.

COS'E'
Nella modalita' umana la sfera wireframe che sta al centro dell'HUD non
viene sostituita da un'altra animazione: e' LEI che si trasforma. Scende,
si stringe in una palla dove poi ci sara' il collo, e da quella palla le
particelle si aprono su una figura: testa con le orecchie, collo,
spalle piene, petto e inizio delle braccia lungo i fianchi, sciolta in
basso con una dissolvenza invece che troncata dal bordo. A figura fatta
resta una polvere chiara su nero pieno — nessuna linea, nessun colore.
Proporzioni e aspetto sono misurati sull'immagine di riferimento.

COME SI LEGGE UN CORPO FATTO SOLO DI PUNTI
La sagoma non nasce dal riempimento ma dal bordo. I punti si addensano
dove la superficie scorre di taglio rispetto a chi guarda — il profilo
della testa, il fianco delle spalle, il bordo esterno delle braccia, lo
sterno — e si diradano dove la superficie guarda dritta verso di noi:
il centro del viso e del petto restano quasi neri, ed e' quel vuoto a
far leggere il volume. Dentro, pochi dettagli fatti solo di densita':
orbite appena piu' rade e canna del naso appena piu' fitta, quanto
basta a suggerire un viso senza disegnarlo.

Il busto e' l'unione di solidi semplici (testa, orecchie, collo, tronco,
spalle, braccia). Si campiona la superficie di ognuno, e si scartano i
punti nascosti dentro un altro pezzo o coperti da un pezzo davanti. Si
fa una volta sola, e il risultato si conserva su disco (vedi _figura).

PERCHE' UNA SOLA ANIMAZIONE E NON DUE
Far sparire la massa e accendere una figura altrove sono due eventi, e
si vedono come due eventi. Questa invece e' una cosa sola che cambia
forma.

E la cosa che cambia forma e' la massa vera, non una sfera fatta
apposta per l'animazione. Una copia, per quanto simile, aveva un'altra
griglia, un'altra rotazione e un'altra fase del rumore: al primo
fotogramma si vedeva il cambio. Qui il volto non disegna nessuna sfera
sua: chiede a FlowMesh di disegnarsi dentro di lui (disegna_sfera), piu'
in basso e piu' piccola a ogni fotogramma. Il widget della massa resta
nascosto ma il suo timer continua a girare, quindi rotazione,
deformazione e voce vanno avanti come se niente fosse; e chiudendo la
massa torna al suo posto esattamente nello stato in cui il volto la
lascia.

Quando la massa e' arrivata in basso comincia a sfumare, e mentre sfuma
si accendono le particelle, che partono dalla sua superficie con la sua
stessa fase di rumore. I punti sono sempre gli stessi dal primo
fotogramma all'ultimo: sulla sfera stanno a una latitudine che
corrisponde alla loro altezza sul busto, e ogni punto tiene il suo angolo
attorno all'asse verticale, quindi nessuno attraversa la figura per
andare al proprio posto.

LA SCIA
Durante la trasformazione il velo nero e' parziale: i punti lasciano una
striscia, e si vede una massa che cade invece di una sequenza di
posizioni. A figura fatta non serve piu', e il disegno smette di passare
dal buffer: e' il caso piu' frequente, e risparmia una copia dello
schermo intero a ogni fotogramma.

A RIPOSO
Il busto non gira e non ondeggia: ogni punto trema di un pixel o due con
un moto suo, e tutta la figura respira di un 2% ogni quattro secondi.
Quando V.O.I.D. parla il bagliore dei punti si alza e il respiro si
gonfia appena: e' quello che fa vedere che parla.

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

import hashlib
import os
import tempfile
import time
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol, cast

import numpy as np
import shiboken6
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPainter,
    QPaintEvent,
    QPixmap,
    QRadialGradient,
    QResizeEvent,
)
from PySide6.QtWidgets import QWidget

# ── il colore dell'etichetta di stato ─────────────────────────────────
# La figura e' bianca. L'ambra resta nella scritta di lato, che non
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
# Sessanta al secondo mentre la sfera scende e diventa busto: li' i punti
# attraversano lo schermo, e a meno fotogrammi si vedrebbero a scatti.
FRAME_MS = 16
# A figura fatta, trenta. Il busto a riposo non e' fermo — trema e
# respira — ma si muove poco: misurato a schermo intero, al massimo 0,34
# pixel per fotogramma a trenta al secondo (0,17 a sessanta). Sotto il
# mezzo pixel, con gli sprite interpolati, la differenza non si vede;
# il consumo invece si dimezza, ed e' lo stato in cui la modalita' umana
# passa quasi tutto il suo tempo (misurato: 21,6% di un core a sessanta).
# Da nascosto il timer e' spento e non costa niente.
FRAME_MS_RIPOSO = 33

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

# Tutte le misure qui sotto vengono dall'immagine di riferimento
# (1024x559), convertite in unita' di figura: 1 unita' = 281 pixel di
# quell'immagine, cioe' la testa e' alta 0.80.
#
# Dove comincia e dove finisce la figura. Y_TAGLIO e' il bordo basso del
# riquadro, cioe' dove il busto esce dall'inquadratura: sotto ci sono
# ancora punti, perche' il respiro lo allarga di qualche pixel e il bordo
# non deve restare scoperto.
Y_ALTO = 0.94
Y_TAGLIO = -0.836
Y_BASSO = -0.90

# La dissolvenza del fondo. Il busto non viene troncato dal bordo del
# riquadro: da Y_SFUMO in giu' i punti si diradano e si spengono, e in
# fondo restano appena, come polvere che si posa. E' una macchia che si
# scioglie nel nero, non un taglio netto; per questo la fascia e' lunga e
# i due minimi non sono zero — una figura che finisce esattamente sul
# bordo si legge come un errore di inquadratura.
Y_SFUMO = -0.46
FASCIA_SFUMO = 0.62
SFUMO_MIN_DENSITA = 0.12       # quanti punti restano, in fondo
SFUMO_MIN_ALPHA = 0.35         # e quanto sono accesi

# Quanto spazio nero resta sopra la testa, in frazione dell'altezza:
# 60 pixel su 559 nell'immagine.
MARGINE_ALTO = 0.107

# Dove si raccoglie la sfera prima di aprirsi: dentro la figura, all'
# altezza del collo — sotto c'e' il bordo del riquadro.
Y_RACCOLTA = 0.08
RAGGIO_RACCOLTA = 0.24

# Di quanto il rumore deforma la sfera mentre scende. E' lo stesso
# ordine di grandezza della massa normale (FlowMesh, in ui.py): serve a
# far sembrare questa sfera la stessa sfera di un attimo prima.
DEFORMAZIONE = 0.21

# Il colore, ed e' la cosa che si sbaglia piu' facilmente.
# La figura deve risultare NERA con dentro una polvere chiara: i punti
# vanno dal bianco puro al grigio freddo #b8bcc0, e l'alone attorno a
# ognuno e' bianco puro. Nessun capo della scala ha il blu sopra il
# rosso, e l'alone non e' azzurro: bastano venti punti di differenza fra
# i canali perche' l'occhio legga "figura azzurra", che e' esattamente
# quello che non deve succedere.
BIANCO = (255, 255, 255)
BIANCO_FREDDO = (184, 188, 192)     # #b8bcc0: grigio freddo, non celeste
BAGLIORE = (255, 255, 255)          # alone neutro, a bassissima opacita'

# Quanto resta del centro del corpo. Sulla superficie che guarda dritta
# verso di noi — petto, guance, fronte — i punti si diradano fino a
# questo minimo, cosi' l'interno resta quasi nero e la sagoma si legge
# dal contorno. Alzarlo riempie la figura e la fa tornare piatta.
MINIMO_INTERNO = 0.12
BORDO_POTENZA = 1.6                 # quanto in fretta cresce verso il bordo


# ── i pezzi del corpo ─────────────────────────────────────────────────
# Il busto e' l'unione di solidi semplici — testa, orecchie, collo,
# tronco, spalle, braccia — invece di un unico profilo di rivoluzione:
# orecchie e braccia stanno di lato, e un profilo solo non le separa.
# Ogni pezzo sa quattro cose:
#   forma(a, t)   un punto della sua superficie, per a in [0, 2pi) e t in [0, 1]
#   asse(t)       il punto interno da cui la superficie si allontana
#   dentro        se un punto sta dentro di lui
#   davanti       dove sta la sua superficie anteriore, vista di fronte
# Con queste si scartano i punti nascosti dentro un altro pezzo (dove
# il braccio entra nella spalla) e quelli coperti da un pezzo davanti
# (il collo sotto la mandibola).

# Testa: cima a 0.94, mento a 0.14. Larga 0.30 alle tempie, resta larga
# fino alla mandibola e poi si chiude in fretta sul mento: e' questo a
# farla sembrare una testa e non un uovo.
_TESTA_Y, _TESTA_H, _TESTA_RX, _TESTA_RZ = 0.53, 0.41, 0.300, 0.335
_ORECCHIO = (0.300, 0.355, -0.03)          # centro x (per lato), y, z
_ORECCHIO_R = (0.048, 0.090, 0.060)
# Il collo sta dietro il mento, non sotto: arretrato, cosi' la mandibola
# gli passa davanti e disegna la sua linea invece di sparirci dentro.
_COLLO_ALTO, _COLLO_BASSO, _COLLO_Z = 0.30, -0.10, -0.06
# La spalla sta sotto la linea del trapezio e ne arrotonda la discesa:
# la sua cima e' piu' bassa del trapezio, o diventa uno spigolo.
_SPALLA_X, _SPALLA_Y = 0.635, -0.42
_SPALLA_R = (0.175, 0.19, 0.17)
_BRACCIO_ALTO = (0.655, -0.36)
_BRACCIO_BASSO = (0.665, Y_BASSO)
_BRACCIO_R = (0.145, 0.137)


def _smooth(k: np.ndarray) -> np.ndarray:
    k = np.clip(k, 0.0, 1.0)
    return k * k * (3.0 - 2.0 * k)


def _testa_raggi(c: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Raggi della testa a quota c (-1 mento, +1 cima).

    Una superellisse: sopra quasi un'ellisse, sotto piu' squadrata, cosi'
    la mandibola resta larga e il mento si chiude di colpo.
    """
    ac = np.clip(np.abs(c), 0.0, 1.0)
    esponente = np.where(c >= 0.0, 2.2, 3.0)
    s = np.clip(1.0 - ac ** esponente, 0.0, None) ** (1.0 / esponente)
    mento = 1.0 - 0.10 * np.clip(-c, 0.0, None)
    return _TESTA_RX * s * mento, _TESTA_RZ * s * mento


def _tronco_raggi(y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Il tronco: dalla base del collo il trapezio scende fino alle
    spalle, poi il petto resta largo quanto lo spazio fra le braccia."""
    trapezio = _smooth((-0.02 - y) / 0.22)
    # Sotto le ascelle il petto rientra fin dentro le braccia: il bordo
    # interno del braccio resta fuori e si vede, come nell'immagine.
    ascella = _smooth((-0.30 - y) / 0.20)
    rx = 0.215 + 0.37 * trapezio - 0.10 * ascella
    rz = 0.17 + 0.10 * trapezio
    return rx, rz


def _braccio(t: np.ndarray, lato: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Centro x, quota y e raggio del braccio a frazione t lungo l'asse."""
    cx = lato * (_BRACCIO_ALTO[0] + (_BRACCIO_BASSO[0] - _BRACCIO_ALTO[0]) * t)
    cy = _BRACCIO_ALTO[1] + (_BRACCIO_BASSO[1] - _BRACCIO_ALTO[1]) * t
    r = _BRACCIO_R[0] + (_BRACCIO_R[1] - _BRACCIO_R[0]) * t
    return cx, cy, r


def _dentro_ellisse(dx, dz, rx, rz, scala=1.0):
    ok = (rx > 1e-6) & (rz > 1e-6)
    rx_s = np.where(ok, rx, 1.0)
    rz_s = np.where(ok, rz, 1.0)
    return ok & ((dx / rx_s) ** 2 + (dz / rz_s) ** 2 < scala)


def _davanti_ellisse(dx, rx, rz, cz=0.0):
    ok = rx > 1e-6
    q = 1.0 - (dx / np.where(ok, rx, 1.0)) ** 2
    return np.where(ok & (q > 0.0), cz + rz * np.sqrt(np.clip(q, 0.0, None)), -np.inf)


class _Pezzo:
    """Un solido del busto. Vedi il commento sopra: forma, asse, dentro, davanti."""

    def __init__(self, nome, forma, asse, dentro, davanti, peso):
        self.nome = nome
        self.forma = forma
        self.asse = asse
        self.dentro = dentro
        self.davanti = davanti
        self.peso = peso              # quota di candidati, circa la sua area


def _ellissoide(nome, centro, raggi, peso) -> _Pezzo:
    """Un ellissoide con l'asse verticale: spalle e orecchie."""
    cx, cy, cz = centro
    rx, ry, rz = raggi

    def forma(a, t):
        th = np.pi * t
        return (cx + rx * np.sin(th) * np.cos(a), cy + ry * np.cos(th),
                cz + rz * np.sin(th) * np.sin(a))

    def asse(t):
        return cx + 0.0 * t, cy + ry * np.cos(np.pi * t), cz + 0.0 * t

    def dentro(x, y, z, scala=1.0):
        return ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 + ((z - cz) / rz) ** 2 < scala

    def davanti(x, y):
        q = 1.0 - ((x - cx) / rx) ** 2 - ((y - cy) / ry) ** 2
        return np.where(q > 0.0, cz + rz * np.sqrt(np.clip(q, 0.0, None)), -np.inf)

    return _Pezzo(nome, forma, asse, dentro, davanti, peso)


def _pezzi() -> list[_Pezzo]:
    pezzi: list[_Pezzo] = []

    # --- testa --------------------------------------------------------
    def testa_forma(a, t):
        c = np.cos(np.pi * t)
        rx, rz = _testa_raggi(c)
        return rx * np.cos(a), _TESTA_Y + _TESTA_H * c, rz * np.sin(a)

    def testa_asse(t):
        return 0.0 * t, _TESTA_Y + _TESTA_H * np.cos(np.pi * t), 0.0 * t

    def testa_dentro(x, y, z, scala=1.0):
        c = (y - _TESTA_Y) / _TESTA_H
        rx, rz = _testa_raggi(np.clip(c, -1.0, 1.0))
        return (np.abs(c) < 1.0) & _dentro_ellisse(x, z, rx, rz, scala)

    def testa_davanti(x, y):
        c = (y - _TESTA_Y) / _TESTA_H
        rx, rz = _testa_raggi(np.clip(c, -1.0, 1.0))
        return np.where(np.abs(c) < 1.0, _davanti_ellisse(x, rx, rz), -np.inf)

    pezzi.append(_Pezzo("testa", testa_forma, testa_asse, testa_dentro, testa_davanti, 0.20))

    # --- orecchie -----------------------------------------------------
    for lato in (-1.0, 1.0):
        pezzi.append(_ellissoide(
            "orecchio", (lato * _ORECCHIO[0], _ORECCHIO[1], _ORECCHIO[2]), _ORECCHIO_R, 0.012))

    # --- collo --------------------------------------------------------
    def collo_r(y):
        k = np.clip((_COLLO_ALTO - y) / (_COLLO_ALTO - _COLLO_BASSO), 0.0, 1.0)
        r = 0.190 + 0.035 * k
        return r, r * 0.85

    def collo_forma(a, t):
        y = _COLLO_ALTO + (_COLLO_BASSO - _COLLO_ALTO) * t
        rx, rz = collo_r(y)
        return rx * np.cos(a), y, _COLLO_Z + rz * np.sin(a)

    def collo_asse(t):
        return 0.0 * t, _COLLO_ALTO + (_COLLO_BASSO - _COLLO_ALTO) * t, _COLLO_Z + 0.0 * t

    def collo_dentro(x, y, z, scala=1.0):
        rx, rz = collo_r(y)
        return ((y < _COLLO_ALTO) & (y > _COLLO_BASSO)
                & _dentro_ellisse(x, z - _COLLO_Z, rx, rz, scala))

    def collo_davanti(x, y):
        rx, rz = collo_r(y)
        ok = (y < _COLLO_ALTO) & (y > _COLLO_BASSO)
        return np.where(ok, _davanti_ellisse(x, rx, rz, _COLLO_Z), -np.inf)

    pezzi.append(_Pezzo("collo", collo_forma, collo_asse, collo_dentro, collo_davanti, 0.05))

    # --- tronco -------------------------------------------------------
    y0, y1 = -0.02, Y_BASSO

    def tronco_forma(a, t):
        y = y0 + (y1 - y0) * t
        rx, rz = _tronco_raggi(y)
        return rx * np.cos(a), y, rz * np.sin(a)

    def tronco_asse(t):
        return 0.0 * t, y0 + (y1 - y0) * t, 0.0 * t

    def tronco_dentro(x, y, z, scala=1.0):
        rx, rz = _tronco_raggi(y)
        return (y < y0) & (y > y1) & _dentro_ellisse(x, z, rx, rz, scala)

    def tronco_davanti(x, y):
        rx, rz = _tronco_raggi(y)
        return np.where((y < y0) & (y > y1), _davanti_ellisse(x, rx, rz), -np.inf)

    pezzi.append(_Pezzo("tronco", tronco_forma, tronco_asse, tronco_dentro, tronco_davanti, 0.36))

    # --- spalle e braccia, a sinistra e a destra ----------------------
    for lato in (-1.0, 1.0):
        pezzi.append(_ellissoide("spalla", (lato * _SPALLA_X, _SPALLA_Y, 0.0), _SPALLA_R, 0.05))

        def braccio_forma(a, t, lato=lato):
            cx, cy, r = _braccio(t, lato)
            return cx + r * np.cos(a), cy, r * 0.95 * np.sin(a)

        def braccio_asse(t, lato=lato):
            cx, cy, _ = _braccio(t, lato)
            return cx, cy, 0.0 * t

        def _t_braccio(y):
            return (_BRACCIO_ALTO[1] - y) / (_BRACCIO_ALTO[1] - _BRACCIO_BASSO[1])

        def braccio_dentro(x, y, z, scala=1.0, lato=lato):
            t = _t_braccio(y)
            cx, _, r = _braccio(np.clip(t, 0.0, 1.0), lato)
            return (t > 0.0) & (t < 1.0) & _dentro_ellisse(x - cx, z, r, r * 0.95, scala)

        def braccio_davanti(x, y, lato=lato):
            t = _t_braccio(y)
            cx, _, r = _braccio(np.clip(t, 0.0, 1.0), lato)
            ok = (t > 0.0) & (t < 1.0)
            return np.where(ok, _davanti_ellisse(x - cx, r, r * 0.95), -np.inf)

        pezzi.append(_Pezzo("braccio", braccio_forma, braccio_asse, braccio_dentro,
                            braccio_davanti, 0.10))

    return pezzi


def _dettagli(x: np.ndarray, y: np.ndarray, nz: np.ndarray, nome: np.ndarray) -> np.ndarray:
    """I dettagli che nell'immagine si leggono dalla densita' dei punti.

    Sono accenni, non disegni: il viso deve restare liscio e appena
    suggerito. Tutti agiscono dove la superficie guarda verso di noi —
    cioe' dentro la zona che il bordo ha gia' diradato — quindi pesano
    poco, ed e' quello che si vuole.

    - Le orbite e le guance appena sotto sono piu' rade: e' l'ombra
      degli occhi, non un disegno.
    - Sul collo due fasce piu' fitte scendono da sotto le orecchie alla
      fossetta dello sterno: la "V" dei muscoli del collo.
    - La canna del naso e' appena piu' fitta.
    """
    fattore = np.ones_like(x)
    ax = np.abs(x)

    viso = (nome == "testa") & (nz > 0.40)
    orbite = np.exp(-((ax - 0.110) / 0.070) ** 2 - ((y - 0.50) / 0.050) ** 2)
    canna = np.exp(-(x / 0.020) ** 2) * _smooth((0.50 - y) / 0.03) * _smooth((y - 0.36) / 0.03)
    fattore = np.where(viso, fattore * (1.0 - 0.35 * orbite) * (1.0 + 0.45 * canna), fattore)

    collo = (nome == "collo") & (nz > 0.0)
    # Distanza dalla retta che va da (0.17, 0.14) a (0.0, -0.07).
    ux, uy = 0.17, 0.21
    lung = np.hypot(ux, uy)
    distanza = np.abs((ax * uy - (y + 0.07) * ux) / lung)
    fascia = np.exp(-(distanza / 0.026) ** 2) * _smooth((0.14 - y) / 0.03) * _smooth((y + 0.09) / 0.03)
    fattore = np.where(collo, fattore * (1.0 + 2.0 * fascia), fattore)
    return fattore


def _costruisci() -> dict[str, np.ndarray]:
    """Le particelle del busto, e dove stanno sulla sfera di partenza."""
    rng = np.random.default_rng(48)
    pezzi = _pezzi()

    xs, ys, zs, nys, nzs, aree, qual = [], [], [], [], [], [], []
    totale = 520_000
    h = 1e-4
    for i, pz in enumerate(pezzi):
        m = int(totale * pz.peso)
        a = rng.uniform(0.0, 2.0 * np.pi, m)
        t = rng.uniform(h, 1.0 - h, m)
        x, y, z = pz.forma(a, t)
        xa1, ya1, za1 = pz.forma(a + h, t)
        xa0, ya0, za0 = pz.forma(a - h, t)
        xt1, yt1, zt1 = pz.forma(a, t + h)
        xt0, yt0, zt0 = pz.forma(a, t - h)
        pa = np.stack([(xa1 - xa0), (ya1 - ya0), (za1 - za0)]) / (2 * h)
        pt = np.stack([(xt1 - xt0), (yt1 - yt0), (zt1 - zt0)]) / (2 * h)
        n = np.cross(pt, pa, axis=0)
        area = np.linalg.norm(n, axis=0)
        n = n / np.maximum(area, 1e-12)
        # La normale deve uscire dal solido: si confronta con la
        # direzione dall'asse al punto e, se serve, si gira.
        axp, ayp, azp = pz.asse(t)
        verso = np.sign(n[0] * (x - axp) + n[1] * (y - ayp) + n[2] * (z - azp))
        n = n * np.where(verso == 0, 1.0, verso)
        # Densita' uniforme sulla superficie: ogni candidato pesa l'area
        # che rappresenta, divisa per quanti candidati ha avuto il pezzo.
        aree.append(area * (1.0 / pz.peso))
        xs.append(x)
        ys.append(y)
        zs.append(z)
        nys.append(n[1])
        nzs.append(n[2])
        qual.append(np.full(m, i))

    x, y, z = np.concatenate(xs), np.concatenate(ys), np.concatenate(zs)
    ny, nz = np.concatenate(nys), np.concatenate(nzs)
    area = np.concatenate(aree)
    indice = np.concatenate(qual)
    nome = np.array([pz.nome for pz in pezzi])[indice]

    # --- l'unione dei solidi, e cosa si vede davvero ------------------
    visibile = np.ones(x.size, dtype=bool)
    for j, pz in enumerate(pezzi):
        altri = indice != j
        # Dentro un altro pezzo: e' la parte del braccio che entra nella
        # spalla, del collo che entra nella testa. Non e' superficie.
        visibile &= ~(altri & pz.dentro(x, y, z, 0.985))
        # Coperto da un pezzo che sta davanti: il collo sotto la mandibola.
        visibile &= ~(altri & (pz.davanti(x, y) > z + 0.012))

    # La parte dietro non si vede: sopravvive solo quella che sporge oltre
    # il bordo, che e' ancora silhouette.
    davanti = _smooth((nz + 0.20) / 0.35)

    # --- il bordo, non il riempimento ---------------------------------
    # Qui sta la differenza fra un busto di punti e una macchia chiara.
    # Il contorno lo fanno i punti la cui superficie scorre di taglio
    # rispetto a chi guarda, cioe' quelli con |nz| vicino a zero: il
    # profilo della testa, il fianco delle spalle, il bordo esterno delle
    # braccia, lo sterno. Il centro del petto e del viso, che guarda
    # dritto verso di noi (|nz| vicino a uno), tiene solo MINIMO_INTERNO
    # dei suoi punti: e' quel vuoto a far leggere il volume, e senza di
    # esso la figura diventa una sagoma piena e piatta.
    bordo = 1.0 - np.abs(nz)
    vivo = (davanti * _dettagli(x, y, nz, nome)
            * (MINIMO_INTERNO + (1.0 - MINIMO_INTERNO) * bordo ** BORDO_POTENZA))

    # In basso la figura si dissolve invece di essere troncata dal bordo
    # del riquadro: scendendo i punti si diradano e si spengono insieme.
    dissolvenza = _smooth((y - Y_SFUMO) / FASCIA_SFUMO)

    peso_area = np.clip(area / np.quantile(area[visibile], 0.99), 0.0, 1.0)
    prob = (np.clip(vivo, 0.0, 1.0) * peso_area * visibile
            * (SFUMO_MIN_DENSITA + (1.0 - SFUMO_MIN_DENSITA) * dissolvenza))
    (tenuti,) = np.nonzero(rng.random(x.size) < prob)
    if tenuti.size > N_PUNTI:
        tenuti = rng.choice(tenuti, N_PUNTI, replace=False)

    x, y, z = x[tenuti], y[tenuti], z[tenuti]
    ny, nz, nome = ny[tenuti], nz[tenuti], nome[tenuti]
    dissolvenza = dissolvenza[tenuti]
    taglio = 1.0 - np.abs(nz)

    # In ordine di altezza (e di angolo dentro la stessa fascia): la
    # fascia piu' alta del busto e' il polo nord della sfera.
    ang = np.arctan2(z, x)
    rho = np.hypot(x, z)
    frazione = (Y_ALTO - y) / (Y_ALTO - Y_BASSO)
    banda = np.clip((frazione * BANDE).astype(int), 0, BANDE - 1)
    ordine = np.lexsort((ang, banda))
    # La dissolvenza va riordinata insieme a tutto il resto: e' l'unica
    # fra le grandezze per punto che si calcola prima della selezione, e
    # dimenticarla qui la fa scivolare su un punto per l'altro — si
    # vedrebbe un fondo che si spegne a chiazze sparse per la figura.
    x, y, z, ang, rho, taglio, ny, nome, banda, frazione, dissolvenza = (
        x[ordine], y[ordine], z[ordine], ang[ordine], rho[ordine],
        taglio[ordine], ny[ordine], nome[ordine], banda[ordine],
        frazione[ordine], dissolvenza[ordine])
    n = y.size

    # --- la stessa particella sulla sfera ---------------------------
    # Latitudine dall'altezza, longitudine = il suo angolo attorno
    # all'asse verticale: con l'angolo conservato ogni punto va al suo
    # posto dalla stessa parte, braccia comprese.
    theta = np.pi * np.clip(frazione, 0.0, 1.0)
    ux = np.sin(theta) * np.cos(ang)
    uy = np.cos(theta)
    uz = np.sin(theta) * np.sin(ang)

    # Ordine di arrivo: dal basso verso l'alto, con un po' di casualita'
    # perche' non si veda una riga che sale.
    ritardo = np.clip((1.0 - frazione) * 0.8 + rng.random(n) * 0.2, 0.0, 1.0)

    # --- come e' fatta ogni particella ------------------------------
    # Punti piccoli, da 1 a 3 pixel, con l'opacita' che va da 0.25 a 1 e
    # cresce sul bordo e in cima (testa, spalle), dove la superficie
    # scorre di taglio. Qualche punto piu' acceso degli altri, sparso:
    # sono quelli che danno la profondita', e se fossero tutti uguali la
    # polvere sarebbe piatta. In fondo agisce anche la dissolvenza,
    # quindi l'opacita' minima della figura intera scende sotto 0.25: e'
    # voluto, e per questo il minimo si verifica solo sopra la fascia.
    dall_alto = np.clip(ny, 0.0, 1.0)
    dim = 1.0 + 2.0 * rng.random(n) ** (2.0 - 0.6 * taglio)
    alpha = 0.25 + 0.45 * rng.random(n) ** 1.6 + 0.25 * taglio ** 2 + 0.10 * dall_alto
    alpha = np.clip(alpha, 0.25, 1.0)
    sparsi = rng.random(n) < 0.04
    alpha = np.where(sparsi, np.maximum(alpha, 0.85 + 0.15 * rng.random(n)), alpha)
    alpha = alpha * (SFUMO_MIN_ALPHA + (1.0 - SFUMO_MIN_ALPHA) * dissolvenza)
    # Il tono: i punti pieni sono bianchi, quelli fiochi grigio freddo.
    tono = np.clip(1.0 - (alpha - 0.25) / 0.75 + rng.normal(0.0, 0.15, n), 0.0, 1.0)

    return {
        "x": x, "y": y, "z": z,
        # Distanza dall'asse verticale: e' il raggio a cui il punto arriva
        # nell'interpolazione cilindrica della trasformazione.
        "rx": rho, "rz": rho, "ang": ang, "banda": banda, "nome": nome,
        "ritardo": ritardo, "dim": dim, "alpha": alpha, "tono": tono,
        "taglio": taglio,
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


# Costruire il busto costa piu' di un secondo (520.000 candidati, forme,
# normali, visibilita'), e lo si pagava a ogni avvio di V.O.I.D., anche
# senza mai aprire la modalita' umana: era la voce piu' grossa di tutto
# l'import di main.py (1,19 s su 2,9, misurato con -X importtime). Ma il
# risultato e' sempre lo stesso — il seme e' fisso — quindi si calcola una
# volta e si conserva. La chiave e' l'impronta di questo file e la
# versione di numpy: cambia una proporzione o un colore, o cambia il
# generatore di numpy, e la figura si ricostruisce da sola. Se il disco
# non collabora (cartella non scrivibile, file rovinato) si costruisce
# come prima: la cache puo' solo far risparmiare, mai rompere.
_CARTELLA_CACHE = Path(__file__).resolve().parent / ".cache"


def _impronta() -> str:
    h = hashlib.sha256(Path(__file__).read_bytes())
    h.update(np.__version__.encode("ascii"))
    return h.hexdigest()[:16]


def _figura() -> dict[str, np.ndarray]:
    try:
        percorso = _CARTELLA_CACHE / f"volto_{_impronta()}.npz"
    except (OSError, ValueError):
        return _costruisci()
    try:
        with np.load(percorso, allow_pickle=False) as dati:
            return {k: dati[k] for k in dati.files}
    except (OSError, ValueError, KeyError):
        pass
    figura = _costruisci()
    provvisorio = ""
    try:
        _CARTELLA_CACHE.mkdir(exist_ok=True)
        # Su un file accanto e poi al suo posto: due V.O.I.D. avviati
        # insieme non devono potersi leggere a vicenda un file a meta'.
        fd, provvisorio = tempfile.mkstemp(dir=_CARTELLA_CACHE, prefix="volto_", suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            # cast: gli stub temono che una chiave si chiami allow_pickle.
            np.savez(f, **cast(Any, figura))
        os.replace(provvisorio, percorso)
        provvisorio = ""
        for vecchio in _CARTELLA_CACHE.glob("volto_*.npz"):
            if vecchio != percorso:
                vecchio.unlink(missing_ok=True)
    # ValueError: un percorso che il sistema non accetta nemmeno (un
    # carattere nullo) non e' un OSError, ma per la cache e' la stessa cosa.
    except (OSError, ValueError):
        if provvisorio:
            Path(provvisorio).unlink(missing_ok=True)
    return figura


_F = _figura()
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
# Un disegno per ogni coppia (dimensione, tono): tre dimensioni (1-3 px)
# per tre toni fra bianco e grigio freddo, affiancati in un'unica
# immagine. Il tono sta nello sprite e non nell'opacita': un punto
# grigio pieno e un punto bianco trasparente non sono la stessa cosa.
#
# Ogni dimensione ha la sua cella, appena piu' grande dell'alone con la
# voce al massimo. Il costo di uno sprite e' quanti pixel copre, e
# l'alone qui e' piccolo apposta: deve suggerire un alone, non accendere
# un bagliore attorno alla sagoma.
CELLE = (9, 11, 13)            # lato della cella per dimensione 1, 2, 3
TONI = 3
# L'alone: quanto sporge oltre il punto e quanto e' opaco. Il raggio
# resta sotto i due pixel perche' un alone largo impasta i punti vicini
# e fa una macchia chiara; l'opacita' e' bassissima, e sale solo con la
# voce — serve a far vedere che V.O.I.D. parla, non a illuminare.
RAGGIO_ALONE_PX = 1.6
FORZA_ALONE = 0.10
FORZA_ALONE_VOCE = 0.14
LIVELLI_VOCE = 12              # quanti atlanti diversi per l'intensita' della voce
_CLASSE_DIM = np.clip(np.rint(_F["dim"]), 1, len(CELLE)).astype(int) - 1
_CLASSE_TONO = np.clip(np.rint(_F["tono"] * (TONI - 1)), 0, TONI - 1).astype(int)
_CELLA_X = [float(sum(CELLE[:d]) * TONI + CELLE[d] * k)
            for d in range(len(CELLE)) for k in range(TONI)]
_CELLA_LATO = [float(CELLE[d]) for d in range(len(CELLE)) for _ in range(TONI)]
_CLASSE = _CLASSE_DIM * TONI + _CLASSE_TONO


def colore_tono(k: int) -> tuple[int, int, int]:
    """Il colore del tono k, da 0 (bianco) a TONI-1 (grigio freddo)."""
    f = k / (TONI - 1)
    r, g, b = (round(p + (q - p) * f) for p, q in zip(BIANCO, BIANCO_FREDDO, strict=True))
    return r, g, b


# Com'e' fatto un QPainter::PixmapFragment in memoria: dieci double, in
# quest'ordine. Serve a scriverci dentro da numpy.
_CAMPI_FRAMMENTO = ("x", "y", "sourceLeft", "sourceTop", "width", "height",
                    "scaleX", "scaleY", "rotation", "opacity")
_FRAMMENTO_X, _FRAMMENTO_Y = 0, 1


class Frammenti:
    """Frammenti in memoria contigua, dentro un array numpy, visti da Qt.

    Qt vuole un puntatore al primo frammento e quanti sono: `primo` e'
    quel frammento, costruito da shiboken6 sull'indirizzo dell'array (non
    una copia), e `len()` il numero. L'array deve vivere quanto i
    frammenti: e' un campo di questo oggetto, che li tiene insieme.
    """

    def __init__(self, vista: np.ndarray) -> None:
        self.vista = vista
        self._base = int(vista.ctypes.data)
        self._passo = int(vista.strides[0])
        self.primo = self[0]

    def __len__(self) -> int:
        return int(self.vista.shape[0])

    def __getitem__(self, i: int) -> QPainter.PixmapFragment:
        if not 0 <= i < len(self):
            raise IndexError(i)
        return cast(QPainter.PixmapFragment,
                    shiboken6.wrapInstance(self._base + i * self._passo, QPainter.PixmapFragment))


def _frammenti() -> tuple[Frammenti, np.ndarray]:
    """I frammenti delle particelle, e una vista numpy (n, 10) su di loro.

    Prima erano 5.200 oggetti Python, e a ogni fotogramma se ne cambiavano
    x e y uno per uno: 10.400 assegnazioni, sessanta volte al secondo.
    Tenuti in un array numpy, come li vuole Qt, si riscrivono con due
    assegnazioni. Il contenuto e' identico: lo verifica test_prestazioni.py,
    campo per campo e pixel per pixel.
    """
    n = _N_PUNTI
    vista = np.zeros((n, len(_CAMPI_FRAMMENTO)), dtype=np.float64)
    classe = _CLASSE
    vista[:, 0] = 0.0
    vista[:, 1] = 0.0
    vista[:, 2] = np.asarray(_CELLA_X)[classe]
    vista[:, 3] = 0.0
    vista[:, 4] = np.asarray(_CELLA_LATO)[classe]
    vista[:, 5] = np.asarray(_CELLA_LATO)[classe]
    vista[:, 6] = 1.0
    vista[:, 7] = 1.0
    vista[:, 8] = 0.0
    vista[:, 9] = _F["alpha"]
    return Frammenti(vista), vista


class Massa(Protocol):
    """Quello che il volto chiede alla sfera dell'HUD (FlowMesh, in ui.py).

    Un protocollo e non un import: ui.py importa questo modulo, e il
    contrario sarebbe un giro chiuso.
    """

    @property
    def tempo(self) -> float: ...

    def disegna_sfera(self, p: QPainter, cx: float, cy: float, raggio: float,
                      forza: float = 1.0) -> None: ...


# Quanto della formazione serve alla sfera per sciogliersi, e alle
# particelle per accendersi. Si sovrappongono: nel mezzo si vedono tutte
# e due, ed e' li' che la massa sembra diventare polvere invece di
# sparire mentre la polvere compare.
SFUMO_MASSA = 0.45
ACCENSIONE_PARTICELLE = 0.30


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
    """Tutti gli sprite, con l'alone che si alza appena con la voce.

    Il punto pieno ha il colore del suo tono, bianco o grigio freddo;
    attorno un alone bianco, piccolo e quasi trasparente. Nessuna tinta:
    un alone azzurro, anche debole, tinge la figura intera. Dove i punti
    sono fitti — sul bordo — gli aloni si sommano da soli, ed e' li' che
    la sagoma prende il suo chiarore.

    Serve una QGuiApplication viva: si chiama dal widget, non all'import.
    """
    img = QImage(int(sum(CELLE) * TONI), max(CELLE), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    for classe in range(len(CELLE) * TONI):
        dim = classe // TONI + 1.0
        lato = _CELLA_LATO[classe]
        centro = QPointF(_CELLA_X[classe] + lato / 2.0, lato / 2.0)
        r_punto = dim / 2.0
        r_alone = r_punto + RAGGIO_ALONE_PX + 0.8 * voce
        forza = FORZA_ALONE + FORZA_ALONE_VOCE * voce
        g = QRadialGradient(centro, r_alone)
        g.setColorAt(0.0, QColor(*BAGLIORE, int(255 * forza)))
        g.setColorAt(min(0.9, r_punto / r_alone), QColor(*BAGLIORE, int(255 * forza * 0.75)))
        g.setColorAt(0.45, QColor(*BAGLIORE, int(255 * forza * 0.22)))
        g.setColorAt(1.0, QColor(*BAGLIORE, 0))
        p.setBrush(g)
        p.drawEllipse(centro, r_alone, r_alone)
        p.setBrush(QColor(*colore_tono(classe % TONI)))
        p.drawEllipse(centro, r_punto, r_punto)
    p.end()
    return QPixmap.fromImage(img)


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
        self._stato = ""
        self._acceso = False
        self._ultimo = 0.0             # quando e' passato l'ultimo fotogramma

        # Da dove parte la sfera: centro e raggio in pixel di questo
        # widget, cioe' dove sta disegnata la massa dell'HUD. Se nessuno
        # lo dice (prova a se stante) si parte da sopra il centro.
        self._sfera: tuple[float, float, float] | None = None

        # La sfera vera dell'HUD, che durante la trasformazione disegna se
        # stessa qui dentro. Senza (prova a se stante, test) si vedono
        # solo le particelle.
        self._massa: Massa | None = None

        self._voice_q: deque[float] = deque()
        self._voice = 0.0

        # Uno sprite per particella, creato una volta: a ogni fotogramma
        # cambiano solo x e y. L'opacita' di ognuna e' fissa.
        self._atlanti: list[QPixmap] = []
        self._frammenti, self._vista_frammenti = _frammenti()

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

    def apri(self, cx: float = 0.0, cy: float = 0.0, raggio: float = 0.0,
             massa: Massa | None = None) -> None:
        """Comincia la trasformazione.

        (cx, cy, raggio) sono dove sta disegnata la massa normale, in
        pixel di questo widget. `massa` e' la massa stessa: durante la
        discesa non si disegna una sfera che le somiglia, si chiede a lei
        di disegnarsi qui, piu' in basso e piu' piccola. Stessa rotazione,
        stessa deformazione, stesso codice — e' l'unico modo perche' il
        primo fotogramma della trasformazione sia identico all'ultimo
        prima.
        """
        if raggio > 0:
            self.aggiorna_sfera(cx, cy, raggio)
        if massa is not None:
            self._massa = massa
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
        """Inviluppo dell'audio in uscita: l'alone si alza con la voce."""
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

        raw = self._voice_q.popleft() if self._voice_q else 0.0
        target = min(1.0, (raw * VOICE_GAIN) ** VOICE_CURVE) if raw > 0 else 0.0
        k = min(1.0, (0.55 if target > self._voice else 0.16) * passo)
        self._voice += (target - self._voice) * k

        self._t += dt
        voluta = FRAME_MS if self._verso != 0.0 or self._p < 1.0 else FRAME_MS_RIPOSO
        if self._timer.interval() != voluta:
            self._timer.setInterval(voluta)
        self.update()

    # ───────────────────────────────────────────────── le due frazioni

    @property
    def scesa(self) -> float:
        return scesa(self._p)

    @property
    def formata(self) -> float:
        return formata(self._p)

    def resizeEvent(self, a0: QResizeEvent) -> None:
        # Solo la conversione in pixel: le particelle restano quelle.
        self._buffer = None
        self._misura = None
        super().resizeEvent(a0)

    # ────────────────────────────────────────────────────────── disegno

    def paintEvent(self, a0: QPaintEvent) -> None:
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
        self._vista_frammenti[:, _FRAMMENTO_X] = px
        self._vista_frammenti[:, _FRAMMENTO_Y] = py
        livello = min(LIVELLI_VOCE - 1, int(self._voice * (LIVELLI_VOCE - 1) + 0.5))
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setOpacity(vivo)
        p.drawPixmapFragments(self._frammenti.primo, len(self._frammenti), self._atlanti[livello])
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

        # --- la massa vera, che scende e poi si scioglie ---------------
        # Resta piena per tutta la discesa, e comincia a sfumare solo
        # quando le particelle cominciano ad aprirsi: fino a li' non c'e'
        # niente da vedere se non lei.
        massa = self._massa
        if massa is not None:
            k = min(1.0, formata / SFUMO_MASSA)
            forza_massa = 1.0 - k * k * (3.0 - 2.0 * k)
            if forza_massa > 0.01:
                massa.disegna_sfera(p, cx + centro_x * scala, cy - centro_y * scala,
                                    raggio * scala, forza_massa)

        # Le particelle partono dalla superficie della massa, e con la
        # sua stessa fase di rumore: nell'istante in cui compaiono stanno
        # dove sta lei, non su una sfera che le assomiglia. Poi il rumore
        # si calma mentre diventano un corpo: un busto che ondeggia
        # sarebbe gelatina.
        fase = massa.tempo if massa is not None else self._t
        rr = raggio * (1.0 + _rumore(fase) * DEFORMAZIONE * (1.0 - formata))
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
        vivo = 1.0 - 0.35 * in_volo
        if massa is not None:
            # Finche' la massa e' intera le particelle non ci sono: si
            # accendono mentre lei si scioglie.
            k = min(1.0, formata / ACCENSIONE_PARTICELLE)
            vivo *= k * k * (3.0 - 2.0 * k)
        if vivo > 0.01:
            self._particelle(p, px, py, vivo)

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

    from PySide6.QtWidgets import QApplication

    # La massa vera, importata qui e non in cima: ui.py importa questo
    # modulo, e qui dentro ci si arriva solo lanciando il file da solo.
    from ui import FlowMesh

    app = QApplication(sys.argv)
    v = VoltoUmano()
    v.resize(1280, 640)
    v.show()
    massa = FlowMesh()
    massa.resize(560, 560)          # la misura da cui prende il raggio
    # Come la chiama ui.py: la massa sta in alto al centro.
    v.apri(640.0, 230.0, massa.raggio_disegnato(), massa=massa)
    v.set_stato("in ascolto")

    # Un finto inviluppo vocale, per vedere il bagliore muoversi.
    finto = QTimer()
    finto.timeout.connect(
        lambda: v.push_voice([abs(np.sin(time.monotonic() * 4.0)) * 0.25]))
    finto.start(40)
    sys.exit(app.exec())
