"""
test_facciata_hud.py
--------------------
I pezzi dell'HUD che main.py usa senza vederli, provati senza schermo:

  1. il QR del controllo remoto: moduli netti, e si rilegge com'era;
  2. la configurazione iniziale chiede solo la chiave, e la salva in .env;
  3. VoidUI: le richiamate stanno sulla finestra, lo stato e il registro
     passano dai segnali, la chiave rifiutata riapre la schermata e
     wait_for_api_key aspetta quella nuova, il ciclo di Qt si apre e si chiude;
  4. l'anteprima della webcam: i fotogrammi arrivano all'HUD con i colori
     giusti, si ferma quando la si chiude, e una webcam che non si apre
     non lascia niente acceso.

Uso:
    python test_facciata_hud.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Prima di tutto: la configurazione in una cartella usa e getta. La
# schermata iniziale scrive la chiave in .env, accanto a config/.
import config as CFG  # noqa: E402

_PROVE = Path(tempfile.mkdtemp(prefix="void-facciata-"))
(_PROVE / "config").mkdir()
CFG._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
CFG._dimentica_cache()
for _variabile in CFG.SEGRETI.values():
    os.environ.pop(_variabile, None)

import numpy as np  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.console import assicura_utf8  # noqa: E402

assicura_utf8()
app = QApplication.instance() or QApplication(sys.argv)

import actions.cattura as CAT  # noqa: E402
import ui as U  # noqa: E402

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def gira(secondi: float) -> None:
    fine = time.monotonic() + secondi
    while time.monotonic() < fine:
        app.processEvents()
        time.sleep(0.01)


# ══════════════════════════════════════════════════════════════════════
print("--- 1. il QR del controllo remoto ---")
# ══════════════════════════════════════════════════════════════════════
INDIRIZZO = "https://void-pc.esempio.ts.net/?k=ABCD1234"
moduli = U.moduli_qr(INDIRIZZO)
check("i moduli sono un quadrato", len(moduli) > 20 and all(len(r) == len(moduli) for r in moduli),
      f"({len(moduli)})")
check("con due moduli di margine, chiari", not any(moduli[0]) and not any(moduli[1]) and not any(r[0] for r in moduli))
qr = U.disegna_qr(moduli, U.LATO_QR).toImage().convertToFormat(QImage.Format.Format_RGB888)
check("grande quanto il riquadro", (qr.width(), qr.height()) == (U.LATO_QR, U.LATO_QR))
pixel = np.frombuffer(qr.constBits(), np.uint8).reshape(qr.height(), qr.bytesPerLine())[:, :3 * qr.width()]
check("solo bianco e nero, niente bordi sfumati", set(np.unique(pixel).tolist()) == {0, 255},
      str(sorted(set(np.unique(pixel).tolist()))[:6]))
passo = U.LATO_QR / len(moduli)
centro = int(passo * 4.5)                      # il centro del riquadro dell'angolo: scuro
# I moduli riempiono il riquadro: l'ultima fila arriva al bordo (e' margine, quindi nera).
check("il codice riempie il riquadro, senza bordo in piu'",
      any(qr.pixelColor(int(passo * 2.5), y) == QColor(255, 255, 255) for y in range(U.LATO_QR))
      and qr.pixelColor(int(passo * (len(moduli) - 2.5)), int(passo * 2.5)) == QColor(255, 255, 255))
check("i moduli scuri sono bianchi, al loro posto",
      moduli[4][4] and qr.pixelColor(centro, centro) == QColor(255, 255, 255))
check("il margine resta nero", qr.pixelColor(1, 1) == QColor(0, 0, 0))
try:
    import cv2

    # Il lettore di OpenCV vuole il QR scuro su chiaro, con quattro moduli di
    # margine: i telefoni leggono anche quello dell'HUD com'e', bianco su nero
    # col margine stretto. Qui conta che i moduli siano quelli giusti.
    grigio = 255 - pixel.reshape(qr.height(), qr.width(), 3)[:, :, 0]
    grigio = np.pad(grigio, 40, constant_values=255)
    letto, _punti, _ = cv2.QRCodeDetector().detectAndDecode(np.ascontiguousarray(grigio))
    check("un lettore di QR lo rilegge uguale", letto == INDIRIZZO, repr(letto))
except ImportError:
    print("  --   OpenCV manca: la rilettura non si prova")

check("il riquadro del remoto lo usa", not U.RemoteVeil._make_qr(INDIRIZZO).isNull())
_vero_qrcode = sys.modules.get("qrcode")
sys.modules["qrcode"] = None  # type: ignore[assignment]
try:
    vuoto = U.RemoteVeil._make_qr(INDIRIZZO)
    check("senza qrcode il riquadro resta senza codice, senza errori", vuoto.isNull())
    U._scalda_qr()
    check("e scaldarlo non fa danni", True)
finally:
    if _vero_qrcode is not None:
        sys.modules["qrcode"] = _vero_qrcode
    else:
        del sys.modules["qrcode"]

# ══════════════════════════════════════════════════════════════════════
print("--- 2. la configurazione iniziale ---")
# ══════════════════════════════════════════════════════════════════════
check("senza chiave si apre la configurazione", U.MainWindow._chiave_presente() is False)
velo = U.SetupVeil()
emesse: list[str] = []
velo.done.connect(emesse.append)
check("chiede solo la chiave: niente sistema operativo", not hasattr(velo, "_os"))
velo._key.setText("corta")
velo._submit()
check("una chiave troppo corta non passa, e lo dice", emesse == [] and "corta" in velo._err.text().lower())
velo._key.setText("  AIzaSyChiaveDiProvaLungaAbbastanza0123  ")
velo._go.click()
check("una buona passa, senza spazi", emesse == ["AIzaSyChiaveDiProvaLungaAbbastanza0123"], str(emesse))

ui = U.VoidUI()
win: Any = ui._win
check("la finestra parte senza chiave", win._ready is False)
gira(0.3)                                      # la schermata si apre poco dopo la finestra
check("e apre la configurazione", not win._setup_veil.isHidden())
win._on_setup_done("AIzaSyChiaveDiProvaLungaAbbastanza0123")
check("la chiave va in .env", "AIzaSyChiaveDiProvaLungaAbbastanza0123" in (_PROVE / ".env").read_text(encoding="utf-8"))
check("e da li' si legge", U.MainWindow._chiave_presente() is True)
check("la finestra e' pronta, in ascolto", win._ready is True and win._state == "LISTENING")
check("la schermata si chiude", win._setup_veil.isHidden())

# ══════════════════════════════════════════════════════════════════════
print("--- 3. VoidUI ---")
# ══════════════════════════════════════════════════════════════════════
nomi = ("on_text_command", "on_remote_clicked", "on_remote_disconnect", "on_interrupt", "on_human_mode",
        "on_allegati", "on_allegati_tolti")
richiamate = {n: (lambda *_a, n=n: n) for n in nomi}
for n, f in richiamate.items():
    setattr(ui, n, f)
check("le richiamate stanno sulla finestra", all(getattr(win, n) is richiamate[n] for n in nomi))
win.on_interrupt = print
check("e si rileggono da li'", ui.on_interrupt is print)

stati: list[str] = []
_chiedi_vero = win.chiedi_stato
win.chiedi_stato = stati.append
ui.set_state("THINKING")
win.chiedi_stato = _chiedi_vero
check("lo stato passa da chiedi_stato", stati == ["THINKING"], str(stati))

righe: list[str] = []
win._log_sig.connect(righe.append)
ui.write_log("SYS: una riga")
gira(0.05)
check("il registro passa dal segnale", righe == ["SYS: una riga"], str(righe))
contenuti: list[tuple[str, str]] = []
win._content_sig.connect(lambda titolo, testo: contenuti.append((titolo, testo)))
ui.show_content("T" * 60, "x" * 5000)
gira(0.05)
check("i contenuti si tagliano: titolo 48, testo 4000",
      bool(contenuti) and (len(contenuti[0][0]), len(contenuti[0][1])) == (48, 4000))

muto_prima = ui.muted
ui.muted = not muto_prima
check("il muto si cambia come col tasto", win._muted is (not muto_prima) and ui.muted is (not muto_prima))
ui.muted = not muto_prima
check("e rimetterlo uguale non lo rigira", ui.muted is (not muto_prima))
ui.muted = muto_prima

ui.prompt_reconfig()
gira(0.2)
check("una chiave rifiutata riapre la schermata", win._ready is False and not win._setup_veil.isHidden())
aspettata = threading.Event()
attesa = threading.Thread(target=lambda: (ui.wait_for_api_key(), aspettata.set()), daemon=True)
attesa.start()
time.sleep(0.3)
check("wait_for_api_key aspetta la chiave nuova", not aspettata.is_set())
win._on_setup_done("AIzaSyUnaChiaveNuovaLungaAbbastanza98765")
check("e torna appena c'e'", aspettata.wait(2.0))

# Il riquadro del controllo remoto: on_remote_clicked da' l'indirizzo, la
# chiave e, se ci sono, l'indirizzo del QR e quello da scrivere a mano.
preparati: list[tuple] = []
win._remote_veil.prepara = lambda *argomenti: preparati.append(argomenti)
ui.on_remote_clicked = lambda: ("https://pc.ts.net", "ABC234", "https://pc.ts.net/auto-login?key=ABC234", "pc.ts.net")
win._show_remote()
ui.on_remote_clicked = lambda: ("http://192.168.1.5:8000", "XYZ789")
win._show_remote()
ui.on_remote_clicked = lambda: None
win._show_remote()
check("il QR porta all'accesso automatico, a mano l'indirizzo corto",
      preparati[:1] == [("ABC234", "https://pc.ts.net/auto-login?key=ABC234", "pc.ts.net")], str(preparati[:1]))
check("con indirizzo e chiave soli, tutti e due sono l'indirizzo",
      preparati[1:2] == [("XYZ789", "http://192.168.1.5:8000", "http://192.168.1.5:8000")], str(preparati[1:2]))
check("senza dashboard il riquadro non si apre", len(preparati) == 2)

girato: list[int] = []
QTimer.singleShot(50, lambda: (girato.append(1), app.quit()))
t0 = time.monotonic()
ui.mainloop()
check("il ciclo di Qt gira, e si chiude", girato == [1] and time.monotonic() - t0 < 5.0)

# ══════════════════════════════════════════════════════════════════════
print("--- 4. l'anteprima della webcam ---")
# ══════════════════════════════════════════════════════════════════════


class _Webcam:
    aperte: list[int] = []
    chiuse = 0
    accese: set[int] = {0}
    letture = 0

    def __init__(self, indice: int, _via: int = 0) -> None:
        self.indice = indice
        _Webcam.aperte.append(indice)

    def isOpened(self) -> bool:
        return self.indice in _Webcam.accese

    def read(self) -> tuple[bool, Any]:
        _Webcam.letture += 1
        fotogramma = np.zeros((48, 64, 3), np.uint8)
        fotogramma[:, :] = (255, 0, 0)          # blu, in BGR come li da' OpenCV
        return True, fotogramma

    def release(self) -> None:
        _Webcam.chiuse += 1


class _Cv2:
    CAP_DSHOW = 700
    CAP_ANY = 0
    VideoCapture = _Webcam


_cv2_vero, _indice_vero = CAT.cv2, CAT.indice_webcam
CAT.cv2 = _Cv2()  # type: ignore[assignment]
CAT.indice_webcam = lambda: 2  # type: ignore[assignment]
fotogrammi: list[QImage] = []
win._camera_sig.connect(fotogrammi.append)
try:
    _Webcam.accese = {2}
    ui.start_camera_stream()
    gira(0.4)
    check("l'anteprima si vede", not win._cam.isHidden() and len(fotogrammi) >= 3, f"({len(fotogrammi)} fotogrammi)")
    check("con la webcam delle fotografie", _Webcam.aperte[:1] == [2], str(_Webcam.aperte))
    colore = fotogrammi[-1].pixelColor(5, 5) if fotogrammi else QColor()
    check("con i colori giusti: il blu resta blu", (colore.red(), colore.green(), colore.blue()) == (0, 0, 255),
          str((colore.red(), colore.green(), colore.blue())))
    pix = win._cam.pixmap()
    check("e arriva nel riquadro", pix is not None and not pix.isNull())
    ui.stop_camera_stream()
    gira(0.3)
    contati = len(fotogrammi)
    gira(0.2)
    check("chiusa, non arrivano piu' fotogrammi", len(fotogrammi) == contati)
    check("il riquadro sparisce e la webcam si rilascia", win._cam.isHidden() and _Webcam.chiuse == 1,
          f"({_Webcam.chiuse} rilasci)")

    _Webcam.aperte, _Webcam.chiuse, _Webcam.accese = [], 0, {0}
    ui.start_camera_stream()
    gira(0.3)
    ui.stop_camera_stream()
    gira(0.2)
    check("se la sua webcam non si apre, la prima del sistema", _Webcam.aperte == [2, 0], str(_Webcam.aperte))
    check("e tutte e due si rilasciano", _Webcam.chiuse == 2, f"({_Webcam.chiuse})")

    _Webcam.aperte, _Webcam.chiuse, _Webcam.accese = [], 0, set()
    prima = len(fotogrammi)
    ui.start_camera_stream()
    gira(0.3)
    check("nessuna webcam: niente fotogrammi e nessun riquadro acceso",
          len(fotogrammi) == prima and win._cam.isHidden())
    ui.stop_camera_stream()
finally:
    CAT.cv2, CAT.indice_webcam = _cv2_vero, _indice_vero  # type: ignore[assignment]

print(f"\n{ok} superati, {fail} falliti")
raise SystemExit(1 if fail else 0)
