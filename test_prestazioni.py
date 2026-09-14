"""
test_prestazioni.py
--------------------
Le ottimizzazioni dell'HUD non devono cambiare niente di quello che si vede.

Per la sfera e per le particelle del volto qui c'e' una copia del disegno
com'era prima (punti e frammenti aggiornati uno per uno da Python), e si
confrontano i fotogrammi byte per byte con quelli di adesso. Poi la
figura del volto conservata su disco: deve essere identica a quella
calcolata, e un file rovinato non deve rompere niente. Infine le cadenze
del volto, con il conto che le giustifica.

Uso:
    python test_prestazioni.py
"""

from __future__ import annotations

import os
import sys
import time
from typing import Any, cast

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PyQt6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PyQt6.QtGui import QImage, QPainter, QPen, QPolygonF  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from core.console import assicura_utf8  # noqa: E402

assicura_utf8()

app = QApplication.instance() or QApplication(sys.argv)

import ui as U  # noqa: E402
import ui_volto as V  # noqa: E402

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def byte(img: QImage) -> np.ndarray:
    ptr = img.constBits()
    assert ptr is not None
    ptr.setsize(img.sizeInBytes())
    return np.frombuffer(cast(Any, ptr), np.uint8).copy()


# ══════════════════════════════════════════════════════════════════════
#  La sfera com'era: un QPointF per nodo, poligoni ricostruiti ogni volta
# ══════════════════════════════════════════════════════════════════════

def sfera_di_prima(m: Any, p: QPainter, cx: float, cy: float, raggio: float,
                   forza: float = 1.0) -> None:
    e, v = m._energy, m._voice
    radius = raggio * (1.0 + v * 0.13)
    amp = 0.22 + e * 0.16 + v * 0.22
    rr = radius * (1.0 + U._noise(m._t) * amp)
    x, y, z = U._BX * rr, U._BY * rr, U._BZ * rr
    cos_y, sin_y = np.cos(m._rot_y), np.sin(m._rot_y)
    cos_x, sin_x = np.cos(m._rot_x), np.sin(m._rot_x)
    rx = x * cos_y - z * sin_y
    rz = x * sin_y + z * cos_y
    ry = y * cos_x - rz * sin_x
    rz = y * sin_x + rz * cos_x
    persp = 480.0 / (480.0 + rz)
    sx = cx + rx * persp
    sy = cy + ry * persp
    depth = np.clip((rz + radius) / (2.0 * radius), 0.0, 1.0)
    pts = [[QPointF(sx[i, j], sy[i, j]) for j in range(U.NLON)] for i in range(U.NLAT + 1)]
    g = m._gain * forza
    mid = U.NLAT // 2
    for j in range(U.NLON):
        d = float(depth[mid, j])
        p.setPen(QPen(U.C.white((0.05 + d * 0.28) * g), 0.8))
        p.drawPolyline(QPolygonF([pts[i][j] for i in range(U.NLAT + 1)]))
    for i in range(2, U.NLAT - 1, 2):
        d = float(depth[i, 0])
        p.setPen(QPen(U.C.white((0.04 + d * 0.20) * g), 0.8))
        p.drawPolyline(QPolygonF(pts[i] + [pts[i][0]]))
    glow = e * 0.18 + v * 0.25
    bands = np.clip((depth * 5.0).astype(int), 0, 4)
    for band in range(5):
        rows, cols = np.nonzero(bands == band)
        if rows.size == 0:
            continue
        d = (band + 0.5) / 5.0
        pen = QPen(U.C.white((0.10 + d * 0.60 + glow) * g), 0.8 + d * 3.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawPoints(QPolygonF([pts[r][c] for r, c in zip(rows, cols, strict=True)]))


def rendi_sfera(disegno: Any, stato: tuple[float, ...], forza: float) -> np.ndarray:
    m = U.FlowMesh()
    m.resize(640, 640)
    m._timer.stop()
    m._t, m._rot_y, m._energy, m._voice, m._gain = stato
    img = QImage(640, 640, QImage.Format.Format_RGB32)
    img.fill(0)
    q = QPainter(img)
    q.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    disegno(m, q, 320.0, 300.0, m.raggio_disegnato(), forza)
    q.end()
    return byte(img)


print("--- 1. la sfera: identica a prima ---")
stati = [((1.3, 0.4, 0.0, 0.0, 1.0), 1.0),     # da ferma
         ((7.9, 2.1, 0.6, 0.0, 1.0), 1.0),     # dopo aver scritto
         ((15.2, 5.0, 0.2, 0.8, 0.45), 1.0),   # parla, luminosita' bassa
         ((40.0, 9.9, 1.0, 1.0, 1.0), 0.35)]   # al massimo, mentre sfuma nel volto
for stato, forza in stati:
    diversi = int((rendi_sfera(U.FlowMesh.disegna_sfera, stato, forza)
                   != rendi_sfera(sfera_di_prima, stato, forza)).sum())
    check(f"t={stato[0]} energia={stato[2]} voce={stato[3]} forza={forza}: stessi byte",
          diversi == 0, f"({diversi} diversi)")

m = U.FlowMesh()
m.resize(640, 640)
m._timer.stop()
img = QImage(640, 640, QImage.Format.Format_RGB32)


def fotogrammi(disegno: Any, n: int = 120) -> float:
    t0 = time.perf_counter()
    for i in range(n):
        m._t, m._rot_y = i * 0.03, i * 0.01
        q = QPainter(img)
        q.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        disegno(m, q, 320.0, 320.0, m.raggio_disegnato())
        q.end()
    return (time.perf_counter() - t0) / n * 1000


fotogrammi(U.FlowMesh.disegna_sfera, 10)
adesso, prima = fotogrammi(U.FlowMesh.disegna_sfera), fotogrammi(sfera_di_prima)
check("e costa meno di prima", adesso < prima, f"({adesso:.2f} ms contro {prima:.2f})")
for i in range(300):
    m._voice, m._energy, m._gain = (i % 17) / 16, (i % 11) / 10, 1.0
    q = QPainter(img)
    m.disegna_sfera(q, 320.0, 320.0, 150.0, (i % 7) / 6)
    q.end()
check("le penne tenute da parte restano poche", len(m._penne) <= 6 * 256, f"({len(m._penne)})")


# ══════════════════════════════════════════════════════════════════════
#  Il volto: frammenti uno per uno, com'erano
# ══════════════════════════════════════════════════════════════════════
print("--- 2. le particelle del volto: identiche a prima ---")


def frammenti_di_prima() -> list[Any]:
    return [QPainter.PixmapFragment.create(
        QPointF(), QRectF(V._CELLA_X[c], 0.0, V._CELLA_LATO[c], V._CELLA_LATO[c]),
        1.0, 1.0, 0.0, float(a))
        for c, a in zip(V._CLASSE.tolist(), V._F["alpha"].tolist(), strict=True)]


vecchi = frammenti_di_prima()
v = V.VoltoUmano()
nuovi = v._frammenti
check("stesso numero di frammenti", len(nuovi) == len(vecchi) == V._N_PUNTI)
atteso = np.array([[getattr(f, c) for c in V._CAMPI_FRAMMENTO] for f in vecchi])
atteso[:, :2] = 0.0
check("ogni campo di ogni frammento vale come prima",
      np.array_equal(v._vista_frammenti, atteso))
v._vista_frammenti[123, V._FRAMMENTO_X] = 42.5
check("scrivere nella vista cambia il frammento che vede Qt", nuovi[123].x == 42.5)
check("e il campo e' proprio x", nuovi[123].y == 0.0 and nuovi[123].opacity == vecchi[123].opacity)


def particelle_di_prima(volto: Any, p: QPainter, px: np.ndarray, py: np.ndarray, vivo: float) -> None:
    if not volto._atlanti:
        volto._atlanti = [V.atlante(i / (V.LIVELLI_VOCE - 1)) for i in range(V.LIVELLI_VOCE)]
    for f, x, y in zip(vecchi, px.tolist(), py.tolist(), strict=True):
        f.x = x
        f.y = y
    livello = min(V.LIVELLI_VOCE - 1, int(volto._voice * (V.LIVELLI_VOCE - 1) + 0.5))
    p.save()
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    p.setOpacity(vivo)
    p.drawPixmapFragments(vecchi, volto._atlanti[livello])  # type: ignore[arg-type]
    p.restore()


def rendi_volto(di_prima: bool, p: float, verso: float, t: float, voce: float) -> np.ndarray:
    volto = V.VoltoUmano()
    volto.resize(1280, 640)
    if di_prima:
        volto._particelle = lambda q, px, py, vivo: particelle_di_prima(volto, q, px, py, vivo)  # type: ignore[method-assign]
    volto._p, volto._verso, volto._t, volto._voice = p, verso, t, voce
    massa = U.FlowMesh()
    massa.resize(560, 560)
    massa._timer.stop()
    volto._massa = massa
    volto.aggiorna_sfera(640.0, 230.0, 150.0)
    immagine = QImage(1280, 640, QImage.Format.Format_RGB32)
    immagine.fill(0)
    q = QPainter(immagine)
    volto.disegna(q, 1280, 640)
    q.end()
    return byte(immagine)


for caso in ((1.0, 0.0, 3.0, 0.0), (1.0, 0.0, 9.7, 0.7), (0.2, 1.0, 1.0, 0.0),
             (0.55, 1.0, 2.0, 0.3), (0.8, -1.0, 4.0, 0.0)):
    diversi = int((rendi_volto(False, *caso) != rendi_volto(True, *caso)).sum())
    check(f"p={caso[0]} verso={caso[1]} voce={caso[3]}: stessi byte", diversi == 0, f"({diversi} diversi)")


# ══════════════════════════════════════════════════════════════════════
print("--- 3. la figura conservata su disco ---")
costruita = V._costruisci()
check("quella caricata e' identica a quella calcolata",
      set(costruita) == set(V._F)
      and all(np.array_equal(costruita[k], V._F[k]) and costruita[k].dtype == V._F[k].dtype
              for k in costruita))
percorso = V._CARTELLA_CACHE / f"volto_{V._impronta()}.npz"
check("il file c'e', col nome dell'impronta", percorso.exists(), f"({percorso.name})")
t0 = time.perf_counter()
V._figura()
caricare = time.perf_counter() - t0
t0 = time.perf_counter()
V._costruisci()
costruire = time.perf_counter() - t0
check("caricarla costa molto meno che costruirla", caricare * 5 < costruire,
      f"({caricare * 1000:.0f} ms contro {costruire * 1000:.0f})")

originale = percorso.read_bytes()
try:
    percorso.write_bytes(b"non e' un npz")
    rifatta = V._figura()
    check("file rovinato: si ricostruisce, senza eccezioni",
          np.array_equal(rifatta["x"], costruita["x"]))
    check("e il file torna buono", percorso.read_bytes()[:2] == b"PK")
finally:
    if not percorso.exists() or percorso.read_bytes()[:2] != b"PK":
        percorso.write_bytes(originale)

vera_cartella = V._CARTELLA_CACHE
try:
    V._CARTELLA_CACHE = vera_cartella / "non" / "esiste" / "\0"   # type: ignore[misc]
    senza = V._figura()
    check("cartella inutilizzabile: la figura si costruisce lo stesso",
          np.array_equal(senza["alpha"], costruita["alpha"]))
except Exception as e:
    check("cartella inutilizzabile: la figura si costruisce lo stesso", False, f"({type(e).__name__})")
finally:
    V._CARTELLA_CACHE = vera_cartella  # type: ignore[misc]
check("nessun file provvisorio lasciato in giro", not list(vera_cartella.glob("*.tmp")))
check("e un solo file di figura", len(list(vera_cartella.glob("volto_*.npz"))) == 1)


# ══════════════════════════════════════════════════════════════════════
print("--- 4. la cadenza del volto ---")
v = V.VoltoUmano()
v.resize(1280, 640)
v.apri(640.0, 230.0, 150.0)
v._tick()
check("mentre si trasforma: sessanta al secondo", v._timer.interval() == V.FRAME_MS)
v._p, v._verso = 1.0, 0.0
v._tick()
check("a figura fatta: trenta", v._timer.interval() == V.FRAME_MS_RIPOSO)
v.chiudi()
v._tick()
check("appena si richiude: di nuovo sessanta", v._timer.interval() == V.FRAME_MS)

# Il conto dietro FRAME_MS_RIPOSO: a schermo intero il busto a riposo non
# si sposta di mezzo pixel fra un fotogramma e l'altro.
W, H = 1920, 1040
cx, cy, scala = V.inquadratura(W, H)
F = V._F
vel_tremolio = float((F["amp"] * (0.62 * np.maximum(F["wx1"], F["wy1"])
                                  + 0.38 * np.maximum(F["wx2"], F["wy2"]))).max())
ox, oy = cx, cy - (V.Y_ALTO + V.Y_TAGLIO) / 2.0 * scala
distanza = float(np.hypot(cx + F["x"] * scala - ox, cy - F["y"] * scala - oy).max())
vel_respiro = V.RESPIRO_AMPIEZZA * 0.5 * 2 * np.pi / V.RESPIRO_PERIODO_S * distanza
per_fotogramma = (vel_tremolio + vel_respiro) * V.FRAME_MS_RIPOSO / 1000
check("a riposo ogni punto si muove meno di mezzo pixel per fotogramma",
      per_fotogramma < 0.5, f"({per_fotogramma:.2f} px)")

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
