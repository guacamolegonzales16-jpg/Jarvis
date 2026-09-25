"""
test_collegamento.py
---------------------
Il collegamento sul desktop che avvia V.O.I.D. senza VS Code
(core/collegamento.py) e il tasto in basso a destra dell'HUD che lo crea.

Il desktop vero non si tocca: in testa al file, prima di qualunque
chiamata, il desktop diventa una cartella usa e getta, e alla fine si
controlla che quello vero sia com'era.

Uso:
    python test_collegamento.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import core.collegamento as CL  # noqa: E402
import core.icona as ICONA  # noqa: E402
from core.console import assicura_utf8  # noqa: E402

assicura_utf8()

# ── Il desktop vero resta fuori, da qui in poi ────────────────────────────
VERO = CL.percorso(CL.cartella_desktop())
PRIMA = (VERO.exists(), VERO.stat().st_mtime if VERO.exists() else 0.0)
FINTO = Path(tempfile.mkdtemp(prefix="void_test_desktop_"))
CL.cartella_desktop = lambda: FINTO  # type: ignore[assignment]

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


if not CL.disponibile():
    print("  --   non e' Windows: il collegamento non si crea, niente da provare")
    sys.exit(0)

# ══════════════════════════════════════════════════════════════════════
print("--- 1. il collegamento ---")
python = CL.interprete()
check("lancia pythonw, niente console", python.name.lower() == "pythonw.exe", str(python))
venv = [CL.RADICE / v for v in (".venv", "venv") if (CL.RADICE / v / "Scripts" / "pythonw.exe").exists()]
if venv:
    check("quello del venv del progetto, non il Python di sistema",
          python.parent.parent == venv[0], str(python))
lnk = CL.crea()
check("si crea sul desktop, col nome V.O.I.D.", lnk == FINTO / "V.O.I.D..lnk" and lnk.exists(), str(lnk))
letto = CL.leggi(lnk)
check("avvia main.py di questo repo, dalla sua cartella",
      letto is not None and CL._stesso(letto.bersaglio, python)
      and letto.argomenti == f'"{CL.PROGRAMMA}"' and CL._stesso(letto.cartella, CL.RADICE), str(letto))
check("ed è a posto", CL.a_posto())
CL.crea()
check("rifarlo non ne crea un secondo", [p.name for p in FINTO.iterdir()] == ["V.O.I.D..lnk"])

# Un collegamento con lo stesso nome che porta altrove (un'altra copia del
# repo, il Python di sistema): non e' a posto, e crearlo lo rimette a posto.
altro = CL._shell().CreateShortCut(str(lnk))
altro.TargetPath = r"C:\Windows\notepad.exe"
altro.Arguments = ""
altro.Save()
check("uno che porta altrove non è a posto", not CL.a_posto())
CL.crea()
check("e crearlo lo rimette a posto", CL.a_posto())

# L'icona e' la sfera di V.O.I.D. (config/void.ico), e il collegamento porta
# l'ID applicazione: uno fatto prima (col vecchio jarvis.ico, senza ID) non
# e' a posto, e il tasto lo rifa'.
letto = CL.leggi(lnk)
check("l'icona è la sfera di V.O.I.D., config/void.ico",
      CL.ICONA.name == "void.ico" and CL.ICONA.exists() and letto is not None and CL._stesso(letto.icona, CL.ICONA),
      str(letto))
check("e porta l'ID applicazione di V.O.I.D.", letto is not None and letto.id_app == ICONA.ID_APP, str(letto))
vecchio_lnk = CL._shell().CreateShortCut(str(lnk))
vecchio_lnk.IconLocation = f"{CL.RADICE / 'config' / 'jarvis.ico'},0"
vecchio_lnk.Save()
check("con la vecchia icona di Jarvis non è a posto", not CL.a_posto())
CL.crea()
check("e crearlo gli rimette la sfera", CL.a_posto())
lnk.unlink()
senza_id = CL._shell().CreateShortCut(str(lnk))
for nome, valore in (("TargetPath", str(CL.interprete())), ("Arguments", f'"{CL.PROGRAMMA}"'),
                     ("WorkingDirectory", str(CL.RADICE)), ("IconLocation", f"{CL.ICONA},0")):
    setattr(senza_id, nome, valore)
senza_id.Save()
check("senza l'ID applicazione non è a posto", not CL.a_posto() and CL.leggi(lnk) is not None)
CL.crea()
check("e crearlo glielo mette", CL.a_posto())

import numpy as np  # noqa: E402
from PIL import IcoImagePlugin, Image  # noqa: E402

ico = Image.open(CL.ICONA)
misure = sorted(ico.info.get("sizes", ()))
check("l'ICO ha tutte le misure che usa Windows, da 16 a 256",
      isinstance(ico, IcoImagePlugin.IcoImageFile) and {(s, s) for s in (16, 24, 32, 48, 256)} <= set(misure),
      str(misure))
if isinstance(ico, IcoImagePlugin.IcoImageFile):
    grande = np.asarray(ico.ico.getimage((256, 256)).convert("RGBA"))
    check("angoli trasparenti e piastrella nera",
          grande[0, 0, 3] == 0 and tuple(grande[12, 128, :3]) == (0, 0, 0), f"{grande[0, 0]} {grande[12, 128]}")
try:
    CL.crea(FINTO / "non_esiste")
    check("senza la cartella del desktop: errore chiaro", False)
except RuntimeError as e:
    check("senza la cartella del desktop: errore chiaro", "desktop" in str(e), f"({e})")
lnk.unlink()

# ══════════════════════════════════════════════════════════════════════
print("--- 2. il tasto in basso a destra ---")
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402

import ui as U  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
win: Any = U.MainWindow("")
win.resize(1180, 820)
win.show()
app.processEvents()


def aspetta(condizione, entro: float = 10.0) -> bool:
    limite = time.monotonic() + entro
    while not condizione() and time.monotonic() < limite:
        QTest.qWait(20)  # pyright: ignore[reportCallIssue]
    return bool(condizione())


cw = win.centralWidget()
W, H = cw.width(), cw.height()
tasto = win._desktop_btn
check("all'avvio guarda da solo se c'è, e non c'è", aspetta(lambda: not win._collegamento_in_corso)
      and tasto.text() == "CREA COLLEGAMENTO", tasto.text())
t, r = tasto.geometry(), win._remote_btn.geometry()
check("in basso a destra", W - t.right() < 40 and H - t.bottom() < 40, f"({t.right()},{t.bottom()} su {W}x{H})")
check("alto e stile come il tasto del remoto, nell'angolo opposto",
      t.height() == r.height() and t.top() == r.top() and r.left() < W * 0.1)
for nome, w in (("le righe della chat", win._log), ("la riga di stato", win._status),
                ("il tasto della chat", win._tasto_chat)):
    check(f"non tocca {nome}", not t.intersects(w.geometry()))

QTest.mouseClick(tasto, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
check("il clic lo crea, in un thread, e il tasto lo dice",
      aspetta(lambda: not win._collegamento_in_corso) and tasto.text() == "SUL DESKTOP"
      and (FINTO / "V.O.I.D..lnk").exists(), tasto.text())
check("e nella chat c'è la riga", "creato sul desktop" in win._log._voci[-1][0], win._log._voci[-1][0])
check("la scritta nuova ci sta", W - tasto.geometry().right() < 40
      and tasto.width() > U.QFontMetrics(tasto.font()).horizontalAdvance("SUL DESKTOP"))
check("il fuoco resta al prompt", win.focusWidget() is win._prompt)
QTest.mouseClick(tasto, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
check("un secondo clic dice che c'è già", aspetta(lambda: not win._collegamento_in_corso)
      and "c'è già" in win._log._voci[-1][0], win._log._voci[-1][0])

figli = [w for w in cw.children() if isinstance(w, QWidget)]
check("la chat di lato, aperta, gli passa sopra", figli.index(win._pannello_chat) > figli.index(tasto))

# ══════════════════════════════════════════════════════════════════════
print("--- 3. la barra delle applicazioni ---")
# VoidUI (la facciata che usa main.py) da' al processo l'ID di V.O.I.D. e
# all'applicazione l'icona, prima di aprire la finestra: senza l'ID Windows
# raggruppa la finestra sotto pythonw.exe, con l'icona di Python.
prima_id = ICONA.id_del_processo()
facciata = U.VoidUI("")
check("il processo ha l'ID applicazione di V.O.I.D.", ICONA.id_del_processo() == ICONA.ID_APP,
      f"(prima: {prima_id!r}, dopo: {ICONA.id_del_processo()!r})")
icona_app = QApplication.windowIcon()
check("l'applicazione ha l'icona della sfera, con le misure piccole e la grande",
      not icona_app.isNull() and {16, 32, 256} <= {s.width() for s in icona_app.availableSizes()},
      str([s.width() for s in icona_app.availableSizes()]))
check("e la finestra la eredita", {16, 256} <= {s.width() for s in facciata._win.windowIcon().availableSizes()})
facciata._win.close()

# ══════════════════════════════════════════════════════════════════════
print("--- 4. il desktop vero ---")
dopo = (VERO.exists(), VERO.stat().st_mtime if VERO.exists() else 0.0)
check("non è stato toccato", dopo == PRIMA, f"({VERO})")

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
