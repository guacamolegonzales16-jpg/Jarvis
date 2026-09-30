"""
core/icona.py
-------------
L'icona di V.O.I.D. su Windows: la sfera della finestra, su una piastrella
nera con gli angoli arrotondati. La usano il collegamento sul desktop
(core/collegamento.py) e la barra delle applicazioni (applica()).

config/void.ico si rifa' solo se cambia il disegno:

    venv\\Scripts\\python.exe -m core.icona

LA SFERA VERA, NON UNA COPIA
La disegna lo stesso codice che la disegna nella finestra,
ui.FlowMesh.disegna_sfera, ferma nella posa di riposo: se un giorno la
sfera cambia, rilanciando lo script cambia anche l'icona.

PIU' SPESSA CHE NELLA FINESTRA, DI PROPOSITO
A misura d'icona i fili sottili della finestra sparivano (raggio 137, fili
da 0,8). La si disegna con un raggio di 85 unita' e poi la si ingrandisce:
fili e punti, che hanno uno spessore fisso, crescono in proporzione.

LA PIASTRELLA
Nero pieno, angoli arrotondati, trasparente fuori; la sfera sta entro il
36% del lato dal centro. Senza piastrella i fili bianchi sparirebbero su
uno sfondo del desktop chiaro. Ogni misura dell'ICO (da 16 a 256 px:
Windows sceglie quella che gli serve) e' disegnata per conto suo, non
rimpicciolita dalla grande: a 16 px la sfera si legge ancora come sfera.

LA BARRA DELLE APPLICAZIONI
Dare l'icona alla finestra non basta: V.O.I.D. gira dentro pythonw.exe, e
Windows raggruppa la finestra sotto Python, con la sua icona. Con un ID
applicazione suo (AppUserModelID) la barra la tratta come un programma a se'
e usa l'icona della finestra. Lo stesso ID sta nel collegamento sul
desktop: fissando V.O.I.D. alla barra, il pulsante riapre V.O.I.D. e non un
Python vuoto.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import Any

RADICE = Path(__file__).resolve().parent.parent
ICO = RADICE / "config" / "void.ico"
ID_APP = "VOID.AbyssVII"

MISURE_ICO = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
ANGOLI_ICO = 0.22          # raggio degli angoli della piastrella, in frazione del lato
SOVRA = 4                  # si disegna quattro volte piu' grande e si rimpicciolisce: bordi lisci
ESTENSIONE = 0.36          # quanto arriva la sfera dal centro, in frazione del lato
RAGGIO_UI = 85.0           # vedi "piu' spessa che nella finestra"
LUMINOSITA = 1.3
# La posa: fase del rumore che la deforma, rotazione, energia. Quella di
# riposo, la piu' simile a come la si vede sul PC quando nessuno parla.
POSA = {"_t": 0.0, "_rot_y": 0.0, "_energy": 0.0}


# ══════════════════════════════════════════════════════════════════════
#  Il disegno
# ══════════════════════════════════════════════════════════════════════

def _sfera() -> Any:
    import ui

    m = ui.FlowMesh()
    for nome, valore in POSA.items():
        setattr(m, nome, valore)
    m._gain = LUMINOSITA
    return m


def _raggio_disegnato(m: Any) -> float:
    """Quanto arriva davvero la sfera dal suo centro, a scala 1.

    Deformata dal rumore e in prospettiva non e' un cerchio di raggio noto:
    si disegna una volta e si misura il punto acceso piu' lontano.
    """
    import numpy as np
    from PySide6.QtGui import QColor, QImage, QPainter

    n = 1000
    img = QImage(n, n, QImage.Format.Format_RGB32)
    img.fill(QColor(0, 0, 0))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    m.disegna_sfera(p, n / 2, n / 2, RAGGIO_UI)
    p.end()
    pixel = np.frombuffer(bytes(img.constBits()), dtype=np.uint8, count=img.sizeInBytes()).reshape(n, n, 4)
    ys, xs = np.nonzero(pixel[:, :, :3].max(axis=2) > 8)
    return float(np.hypot(xs - n / 2, ys - n / 2).max())


def disegna(lato: int, angoli: float = 0.0) -> Any:
    """La sfera su fondo nero (QImage); con `angoli` > 0 su una piastrella arrotondata, trasparente fuori.

    Serve una QApplication gia' creata: FlowMesh e' un QWidget.
    """
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

    m = _sfera()
    grande = lato * SOVRA
    scala = ESTENSIONE * grande / _raggio_disegnato(m)
    if angoli:
        img = QImage(grande, grande, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
    else:
        img = QImage(grande, grande, QImage.Format.Format_RGB32)
        img.fill(QColor(0, 0, 0))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if angoli:
        piastrella = QPainterPath()
        piastrella.addRoundedRect(QRectF(0, 0, grande, grande), angoli * grande, angoli * grande)
        p.fillPath(piastrella, QColor(0, 0, 0))
        p.setClipPath(piastrella)
    p.translate(grande / 2, grande / 2)
    p.scale(scala, scala)
    m.disegna_sfera(p, 0, 0, RAGGIO_UI)
    p.end()
    return img.scaled(lato, lato, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def scrivi_ico(destinazione: Path = ICO) -> Path:
    """L'ICO: una piastrella disegnata apposta per ogni misura."""
    from PIL import Image
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    immagini = []
    for misura in sorted(MISURE_ICO):
        dati = QByteArray()
        buffer = QBuffer(dati)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        disegna(misura, ANGOLI_ICO).save(buffer, b"PNG")
        buffer.close()
        immagini.append(Image.open(io.BytesIO(bytes(dati.data()))).convert("RGBA"))
    # Pillow usa l'immagine data per ogni misura che trova in append_images
    # invece di rimpicciolire la piu' grande.
    immagini[-1].save(destinazione, format="ICO", sizes=[i.size for i in immagini], append_images=immagini[:-1])
    return destinazione


# ══════════════════════════════════════════════════════════════════════
#  La barra delle applicazioni
# ══════════════════════════════════════════════════════════════════════

def id_del_processo() -> str:
    """L'AppUserModelID di questo processo; "" se non c'e' o non e' Windows."""
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes

    puntatore = wintypes.LPWSTR()
    try:
        if ctypes.windll.shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(puntatore)) != 0:
            return ""
        valore = puntatore.value or ""
        ctypes.windll.ole32.CoTaskMemFree(puntatore)
        return valore
    except Exception:
        return ""


def applica(app: Any) -> None:
    """ID applicazione e icona a V.O.I.D.: va chiamata prima di aprire la finestra."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ID_APP)
        except Exception as e:
            print(f"[VOID] ⚠️  ID applicazione non impostato ({type(e).__name__}): nella barra resta l'icona di Python")
    if ICO.exists():
        from PySide6.QtGui import QIcon

        app.setWindowIcon(QIcon(str(ICO)))


if __name__ == "__main__":
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(RADICE))
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication(sys.argv)
    print(f"{scrivi_ico().name}: {', '.join(map(str, MISURE_ICO))}")
