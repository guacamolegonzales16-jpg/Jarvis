"""Le fotografie per lo strumento `screen_process`: lo schermo e la webcam.

main.py le manda alla sessione Live stessa (`_vista_in_attesa`), cosi' a
guardarle e' il modello con cui l'utente sta parlando, con la sua voce.
Qui si scatta e basta, e si prepara l'immagine per Gemini:

- **lo schermo principale**, con mss;
- **la webcam**, con OpenCV (caricato al primo uso: core/pigro.py). Quale
  sia la webcam giusta lo dice `camera_index` in api_keys.json; se manca
  si provano le prime `WEBCAM_DA_PROVARE`, si tiene la prima che da' un
  fotogramma non nero, e la si salva (l'HUD la usa per l'anteprima).

Ogni immagine diventa un JPEG al massimo di 1920x1080: su uno schermo
2560x1440 uno scatto a 1280x720 perdeva il testo piccolo, e la sessione
chiede le immagini ad alta risoluzione (media_resolution in main.py).

Mentre la vista usa la webcam, l'HUD ne mostra l'anteprima nell'angolo:
i fotogrammi li da' `anteprima`, dalla stessa webcam delle fotografie.
"""

from __future__ import annotations

import io
import sys
import threading
from collections.abc import Iterator
from typing import Any

from core.pigro import cv2

LATO_MAX = (1920, 1080)
QUALITA_JPEG = 82
WEBCAM_DA_PROVARE = 6
# Le prime letture di una webcam appena aperta sono spesso nere o sovraesposte.
FOTOGRAMMI_DI_RISCALDO = 10
# Sotto questa luminosita' media il fotogramma e' nero: coperchio, o webcam finta.
LUCE_MINIMA = 8.0
# L'anteprima nell'HUD: trenta fotogrammi al secondo, dopo qualche lettura buttata.
ANTEPRIMA_OGNI_S = 1 / 30
RISCALDO_ANTEPRIMA = 5


class CatturaError(RuntimeError):
    pass


def jpeg(immagine: Any) -> bytes:
    """Un'immagine PIL, rimpicciolita se serve, in JPEG."""
    immagine = immagine.convert("RGB")
    immagine.thumbnail(LATO_MAX)
    dati = io.BytesIO()
    immagine.save(dati, format="JPEG", quality=QUALITA_JPEG)
    return dati.getvalue()


def schermo() -> tuple[bytes, str]:
    """Lo schermo principale, in JPEG."""
    try:
        import mss
        from PIL import Image
    except ImportError as e:
        raise CatturaError(f"manca {e.name}: pip install -r requirements.txt") from None
    with mss.mss() as cattura:
        monitor = cattura.monitors[1] if len(cattura.monitors) > 1 else cattura.monitors[0]
        scatto = cattura.grab(monitor)
    return jpeg(Image.frombytes("RGB", scatto.size, scatto.rgb)), "image/jpeg"


# ══════════════════════════════════════════════════════════════════════
#  La webcam
# ══════════════════════════════════════════════════════════════════════

def _via() -> int:
    """DirectShow su Windows: con il sistema predefinito alcune webcam impiegano secondi ad aprirsi."""
    return int(cv2.CAP_DSHOW) if sys.platform == "win32" else int(cv2.CAP_ANY)


def _fotogramma(indice: int, riscaldo: int) -> Any:
    """Un fotogramma della webcam `indice`, o None."""
    webcam = cv2.VideoCapture(indice, _via())
    try:
        if not webcam.isOpened():
            return None
        for _ in range(riscaldo):
            webcam.read()
        riuscito, fotogramma = webcam.read()
        return fotogramma if riuscito and fotogramma is not None else None
    finally:
        webcam.release()


def trova_webcam() -> int:
    """La prima webcam che da' un fotogramma non nero, salvata in api_keys.json."""
    from config import salva_impostazioni

    scelta = 0
    for indice in range(WEBCAM_DA_PROVARE):
        fotogramma = _fotogramma(indice, riscaldo=5)
        if fotogramma is not None and float(fotogramma.mean()) > LUCE_MINIMA:
            scelta = indice
            print(f"[Cattura] webcam: la {indice}")
            break
    else:
        print(f"[Cattura] nessuna webcam dà immagini fra le prime {WEBCAM_DA_PROVARE}: resto sulla 0")
    salva_impostazioni({"camera_index": scelta})
    return scelta


def indice_webcam() -> int:
    from config import get_config

    salvato = get_config().get("camera_index")
    try:
        return int(salvato) if salvato is not None else trova_webcam()
    except (TypeError, ValueError):
        return trova_webcam()


def webcam() -> tuple[bytes, str]:
    """Un fotogramma della webcam, in JPEG."""
    if not cv2:
        raise CatturaError("manca OpenCV: pip install -r requirements.txt")
    from PIL import Image

    indice = indice_webcam()
    fotogramma = _fotogramma(indice, FOTOGRAMMI_DI_RISCALDO)
    if fotogramma is None:
        raise CatturaError(f"la webcam {indice} non dà immagini (è usata da un altro programma?)")
    colori = cv2.cvtColor(fotogramma, cv2.COLOR_BGR2RGB)
    return jpeg(Image.fromarray(colori)), "image/jpeg"


def anteprima(basta: threading.Event) -> Iterator[Any]:
    """I fotogrammi della webcam per l'anteprima dell'HUD (BGR, come li da' OpenCV), finche' `basta` non si alza.

    La webcam e' quella delle fotografie, cosi' quella che si vede e'
    quella che Gemini guardera'; se non si apre, la prima del sistema. Con
    nessuna delle due non da' niente.
    """
    if not cv2:
        raise CatturaError("manca OpenCV: pip install -r requirements.txt")
    for indice in dict.fromkeys((indice_webcam(), 0)):
        webcam = cv2.VideoCapture(indice, _via())
        try:
            if not webcam.isOpened():
                continue
            for _ in range(RISCALDO_ANTEPRIMA):
                webcam.read()
            while webcam.isOpened() and not basta.wait(ANTEPRIMA_OGNI_S):
                riuscito, fotogramma = webcam.read()
                if riuscito and fotogramma is not None:
                    yield fotogramma
            return
        finally:
            webcam.release()
