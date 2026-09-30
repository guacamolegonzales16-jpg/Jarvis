"""
test_cattura.py
---------------
Le fotografie di schermo e webcam per `screen_process` (actions/cattura.py).

Qui si prova che:
- lo schermo e' quello principale, e diventa un JPEG di al massimo
  1920x1080 (un 2560x1440 si rimpicciolisce, un 1280x720 no);
- la webcam salvata in api_keys.json si usa com'e'; senza, si prova dalla
  prima, si tiene quella che da' un fotogramma non nero e la si salva;
  nessuna che risponda: la 0, salvata lo stesso;
- i fotogrammi di riscaldo si buttano, la webcam si rilascia sempre, e i
  colori passano da BGR a RGB;
- una webcam che non da' immagini e' un errore che dice quale;
- main.py usa questo modulo, e la seconda sessione Live per la vista non
  c'e' piu'.

Niente schermo e niente webcam veri: mss e OpenCV sono finti, e le
impostazioni non si salvano davvero.

Uso:
    python test_cattura.py
"""

from __future__ import annotations

import io
import sys
import types
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

import actions.cattura as C
import config as CFG
from core.console import assicura_utf8

assicura_utf8()

impostazioni: dict[str, Any] = {}
salvate: list[dict[str, Any]] = []
CFG.get_config = lambda: dict(impostazioni)  # type: ignore[assignment]
CFG.salva_impostazioni = lambda d: (salvate.append(dict(d)), impostazioni.update(d))  # type: ignore[assignment]

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def misura(dati: bytes) -> tuple[str, tuple[int, int]]:
    img = Image.open(io.BytesIO(dati))
    return str(img.format), img.size


# ── mss finto: due monitor, il primo e' "tutti insieme" ──
presi: list[dict[str, int]] = []


class _Scatto:
    def __init__(self, w: int, h: int) -> None:
        self.size = (w, h)
        self.rgb = bytes([200, 30, 30]) * (w * h)


class _Mss:
    def __init__(self, monitor: dict[str, int]) -> None:
        self.monitors = [{"left": 0, "top": 0, "width": 9999, "height": 9999}, monitor]

    def __enter__(self) -> _Mss:
        return self

    def __exit__(self, *a: Any) -> None:
        pass

    def grab(self, monitor: dict[str, int]) -> _Scatto:
        presi.append(monitor)
        return _Scatto(monitor["width"], monitor["height"])


def mss_con(w: int, h: int) -> None:
    modulo = types.ModuleType("mss")
    modulo.mss = lambda: _Mss({"left": 0, "top": 0, "width": w, "height": h})  # type: ignore[attr-defined]
    sys.modules["mss"] = modulo


print("--- 1. lo schermo ---")
mss_con(2560, 1440)
dati, tipo = C.schermo()
check("si fotografa lo schermo principale, non tutti insieme", presi == [{"left": 0, "top": 0, "width": 2560, "height": 1440}])
check("un JPEG", tipo == "image/jpeg" and misura(dati)[0] == "JPEG")
check("2560x1440 diventa 1920x1080", misura(dati)[1] == (1920, 1080), str(misura(dati)[1]))
mss_con(1280, 720)
check("1280x720 resta com'e'", misura(C.schermo()[0])[1] == (1280, 720))
colore = Image.open(io.BytesIO(C.schermo()[0])).convert("RGB").getpixel((10, 10))
check("i colori restano (rosso resta rosso)", isinstance(colore, tuple) and colore[0] > 150 and colore[2] < 80, str(colore))

print("--- 2. la webcam ---")
aperte: list[tuple[int, int]] = []
letture: dict[int, int] = {}
rilasciate: list[int] = []
webcam_vere: dict[int, Any] = {}


class _Webcam:
    def __init__(self, indice: int, via: int) -> None:
        self.indice = indice
        aperte.append((indice, via))

    def isOpened(self) -> bool:  # noqa: N802 — nome di OpenCV
        return self.indice in webcam_vere

    def read(self) -> tuple[bool, Any]:
        letture[self.indice] = letture.get(self.indice, 0) + 1
        f = webcam_vere.get(self.indice)
        return (f is not None), f

    def release(self) -> None:
        rilasciate.append(self.indice)


cv2_finto = types.SimpleNamespace(
    CAP_DSHOW=700, CAP_ANY=0, COLOR_BGR2RGB=4, VideoCapture=_Webcam,
    cvtColor=lambda f, codice: f[:, :, ::-1])
C.cv2 = cv2_finto  # type: ignore[assignment]


def rifai() -> None:
    aperte.clear()
    letture.clear()
    rilasciate.clear()
    webcam_vere.clear()
    salvate.clear()
    impostazioni.clear()


NERO = np.zeros((480, 640, 3), dtype=np.uint8)
BLU_BGR = np.zeros((480, 640, 3), dtype=np.uint8)
BLU_BGR[:, :, 0] = 220                         # in BGR il blu e' il primo canale

rifai()
impostazioni["camera_index"] = 2
webcam_vere[2] = BLU_BGR
dati, tipo = C.webcam()
check("la webcam salvata si usa senza cercarne altre", [i for i, _ in aperte] == [2], str(aperte))
check("con DirectShow", aperte[0][1] == 700)
check("i fotogrammi di riscaldo si buttano", letture[2] == C.FOTOGRAMMI_DI_RISCALDO + 1, str(letture))
check("e la webcam si rilascia", rilasciate == [2])
pixel = Image.open(io.BytesIO(dati)).convert("RGB").getpixel((5, 5))
check("i colori passano da BGR a RGB (blu resta blu)", isinstance(pixel, tuple) and pixel[2] > 150 and pixel[0] < 80,
      str(pixel))
check("niente salvato: c'era gia'", salvate == [])

rifai()
webcam_vere[0] = NERO                           # coperchio chiuso, o webcam finta
webcam_vere[3] = BLU_BGR
C.webcam()
check("senza impostazione: la prima con un'immagine vera (la 3, non la 0 nera)",
      salvate == [{"camera_index": 3}], str(salvate))
check("  provandole in ordine, e rilasciandole tutte", [i for i, _ in aperte][:4] == [0, 1, 2, 3]
      and sorted(set(rilasciate)) == sorted(set(i for i, _ in aperte)))

rifai()
check("nessuna webcam: la 0, salvata", C.trova_webcam() == 0 and salvate == [{"camera_index": 0}], str(salvate))
check("  dopo averne provate sei", [i for i, _ in aperte] == list(range(C.WEBCAM_DA_PROVARE)))

rifai()
impostazioni["camera_index"] = "rotto"
webcam_vere[1] = BLU_BGR
C.webcam()
check("un'impostazione rovinata: si cerca di nuovo", salvate == [{"camera_index": 1}], str(salvate))

rifai()
impostazioni["camera_index"] = 4
try:
    C.webcam()
    check("una webcam che non da' immagini e' un errore", False)
except C.CatturaError as e:
    check("una webcam che non da' immagini e' un errore", "la webcam 4" in str(e), str(e))
check("  e anche lei si rilascia", rilasciate == [4])

C.cv2 = None  # type: ignore[assignment]
try:
    C.webcam()
    check("senza OpenCV lo dice", False)
except C.CatturaError as e:
    check("senza OpenCV lo dice", "OpenCV" in str(e))
C.cv2 = cv2_finto  # type: ignore[assignment]

print("--- 3. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py fotografa con actions.cattura", "from actions.cattura" in sorgente
      and "screen_processor" not in sorgente)
check("la vecchia seconda sessione non c'e' piu'", not Path("actions/screen_processor.py").exists())
check("e cattura.py non apre sessioni Live", "live.connect" not in Path("actions/cattura.py").read_text(encoding="utf-8"))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
