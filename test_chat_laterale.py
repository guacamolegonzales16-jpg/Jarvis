"""
test_chat_laterale.py
----------------------
L'HUD vero (PyQt6, fuori schermo): il tasto del controllo remoto in basso
a sinistra, e la chat di lato che scende a tendina dal tasto quadrato a
meta' altezza sul lato destro.

Quello che si prova e' quello che a occhio si vede solo per un attimo:
- la chat e' UNA: registro e prompt sono gli stessi widget, che passano
  nel pannello e tornano giu', con la storia e il testo scritto a meta';
- in basso al centro la chat sparisce appena il pannello si apre, e torna
  solo quando e' uscito del tutto;
- la tendina passa davvero per le posizioni di mezzo, e un clic a meta'
  la fa tornare indietro da dov'e';
- niente si pesta i piedi: tasto remoto, camera, riquadro dei contenuti,
  tasto e pannello della chat.

Uso:
    python test_chat_laterale.py
"""

from __future__ import annotations

import os
import sys
import time
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from core.console import assicura_utf8  # noqa: E402

assicura_utf8()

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


def aspetta(condizione, entro: float = 3.0) -> bool:
    limite = time.monotonic() + entro
    while not condizione() and time.monotonic() < limite:
        QTest.qWait(10)  # pyright: ignore[reportCallIssue]
    return bool(condizione())


# QTest.mouseClick e keyClick sono statici, ma i file di tipi di PyQt6 li
# dichiarano con self: di qui i pyright: ignore sulle chiamate.
app = QApplication.instance() or QApplication(sys.argv)
win: Any = U.MainWindow("")
comandi: list[str] = []
win.on_text_command = comandi.append
win.resize(1180, 820)
win.show()
app.processEvents()
cw = win.centralWidget()
assert cw is not None
W, H = cw.width(), cw.height()
pannello = win._pannello_chat
tasto_chat = win._tasto_chat


def fermo() -> bool:
    return win._scorri_chat.state() != U.QVariantAnimation.State.Running


# ══════════════════════════════════════════════════════════════════════
print("--- 1. il tasto del controllo remoto sta in basso a sinistra ---")
r = win._remote_btn.geometry()
check("a sinistra", r.left() < W * 0.1, f"(x={r.left()} su {W})")
check("in basso", H - r.bottom() < 40, f"(margine {H - r.bottom()}px)")
check("la camera gli sta sopra, senza toccarlo", win._cam.geometry().bottom() < r.top(),
      f"({win._cam.geometry().bottom()} vs {r.top()})")
check("la camera non tocca il pannello delle misure",
      win._left_panel.geometry().bottom() < win._cam.geometry().top())
check("le righe della chat non gli passano sotto", not win._log.geometry().intersects(r),
      f"(chat da {win._log.geometry().left()}, tasto fino a {r.right()})")

# ══════════════════════════════════════════════════════════════════════
print("--- 2. il tasto della chat: quadrato, a meta' altezza, a destra ---")
t = tasto_chat.geometry()
check("quadrato", t.width() == t.height() and t.width() >= 20, f"({t.width()}x{t.height()})")
check("a meta' altezza", abs((t.top() + t.height() / 2) - H / 2) <= 2,
      f"(centro {t.top() + t.height() / 2:.0f} su {H / 2:.0f})")
check("sul lato destro", t.left() > W * 0.9 and W - t.right() < 40, f"(x={t.left()})")
check("all'inizio la chat e' in basso al centro",
      not pannello.isVisible() and win._prompt.parent() is cw and win._log.parent() is cw)
win._content_veil.show_content("PROVA", "contenuto")
app.processEvents()
check("il riquadro dei contenuti non copre il tasto della chat",
      not win._content_veil.geometry().intersects(tasto_chat.geometry()),
      f"(riquadro da y={win._content_veil.geometry().top()}, tasto fino a {tasto_chat.geometry().bottom()})")
win._content_veil.hide()
app.processEvents()

# ══════════════════════════════════════════════════════════════════════
print("--- 3. si apre a tendina, e la chat si sposta dentro ---")
win._append_log("SYS: Pronto.")
win._append_log("V.O.I.D.: Una risposta lunga abbastanza da andare a capo anche nel pannello, "
                "che e' molto piu' stretto della colonna in basso.")
for c in "a meta":
    QTest.keyClick(win._prompt, c)  # pyright: ignore[reportCallIssue]
voci_prima = len(win._log._voci)
fuori = W - 1
QTest.mouseClick(tasto_chat, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
app.processEvents()
check("subito: registro e prompt sono nel pannello",
      win._prompt.parent() is pannello and win._log.parent() is pannello and win.chat_aperta)
check("e il pannello parte da fuori dal bordo destro", pannello.x() >= W - 40, f"(x={pannello.x()})")
QTest.qWait(90)  # pyright: ignore[reportCallIssue]
x_meta = pannello.x()
aperto_x = W - int(22 * win._k) - pannello.width()
check("a meta' strada e' davvero a meta' strada", aperto_x < x_meta < fuori, f"(x={x_meta})")
check("la tendina finisce da sola", aspetta(fermo), f"(x={pannello.x()})")
p = pannello.geometry()
check("aperto: attaccato al bordo destro, dentro la finestra",
      p.right() < W and W - p.right() < 40 and p.left() == aperto_x, f"({p.left()}..{p.right()} su {W})")
check("alto quasi quanto la finestra", p.top() < 40 and H - p.bottom() < 40)
check("largo circa un terzo", 0.2 < p.width() / W < 0.4, f"({p.width() / W * 100:.0f}%)")
check("il tasto e' davanti al pannello, a meta' altezza",
      tasto_chat.geometry().right() < p.left()
      and abs(tasto_chat.geometry().center().y() - H / 2) <= 2 and tasto_chat.isChecked())
check("in basso al centro non c'e' piu' il prompt",
      not any(w is win._prompt or w is win._log for w in cw.children()))
check("la stessa chat: stesse righe, stesso testo a meta'",
      len(win._log._voci) == voci_prima and win._prompt.text() == "a meta")
check("le righe si leggono da sinistra", win._log._di_lato and win._prompt._di_lato)
check("il registro sta dentro il pannello",
      pannello.rect().contains(win._log.geometry()) and pannello.rect().contains(win._prompt.geometry()))
check("il prompt sta sotto le righe", win._prompt.geometry().top() > win._log.geometry().bottom())
check("il fuoco e' nel prompt del pannello", win.focusWidget() is win._prompt)

# ══════════════════════════════════════════════════════════════════════
print("--- 4. si scrive nel pannello come in basso ---")
for c in " scritto":
    QTest.keyClick(win._prompt, c)  # pyright: ignore[reportCallIssue]
QTest.keyClick(win._prompt, Qt.Key.Key_Return)  # pyright: ignore[reportCallIssue]
check("Invio manda il comando a V.O.I.D.", comandi == ["a meta scritto"], str(comandi))
check("e la riga compare nella chat del pannello", win._log._voci[-1][0] == "› a meta scritto")
QTest.mouseClick(win._remote_btn, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
check("cliccare un tasto non toglie il fuoco al prompt", win.focusWidget() is win._prompt)

# ══════════════════════════════════════════════════════════════════════
print("--- 5. col pannello aperto niente si sovrappone ---")
win._content_veil.show_content("PROVA", "contenuto")
app.processEvents()
v = win._content_veil.geometry()
check("il riquadro dei contenuti sta a sinistra della chat", v.right() < pannello.geometry().left(),
      f"({v.right()} vs {pannello.geometry().left()})")
check("e non copre il tasto della chat", not v.intersects(tasto_chat.geometry()))
check("la riga di stato gli si toglie di sotto", not v.intersects(win._status.geometry()))
win._content_veil.hide()
app.processEvents()

win.resize(1500, 900)
app.processEvents()
cw_w = cw.width()
check("ridimensionando resta attaccato al bordo destro",
      cw_w - pannello.geometry().right() < 40 and pannello.geometry().right() < cw_w,
      f"({pannello.geometry().right()} su {cw_w})")
win.resize(1180, 820)
app.processEvents()

# Col volto della modalita' umana (largo quanto la finestra) il pannello
# deve restare sopra, e le etichette in basso, piene quanto la finestra,
# non gli devono passare davanti.
win._mostra_volto(True)
app.processEvents()
figli = [w for w in cw.children() if isinstance(w, U.QWidget)]
check("col volto acceso la chat resta sopra a lui e alle scritte in basso",
      figli.index(pannello) > figli.index(win._volto)
      and figli.index(pannello) > figli.index(win._status)
      and figli.index(tasto_chat) > figli.index(win._volto))
win._mostra_volto(False)
aspetta(lambda: not win._volto.isVisible())

# ══════════════════════════════════════════════════════════════════════
print("--- 6. si richiude, e la chat torna in basso al centro ---")
for c in "ancora":
    QTest.keyClick(win._prompt, c)  # pyright: ignore[reportCallIssue]
QTest.mouseClick(tasto_chat, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
app.processEvents()
check("mentre esce la chat e' ancora nel pannello", win._prompt.parent() is pannello and not win.chat_aperta)
check("la tendina finisce da sola", aspetta(fermo))
check("chiuso: il pannello non si vede", not pannello.isVisible())
check("registro e prompt sono tornati giu'", win._prompt.parent() is cw and win._log.parent() is cw)
check("centrati come prima", not win._log._di_lato and not win._prompt._di_lato)
check("il prompt torna largo quanto la finestra", win._prompt.width() > W * 0.9, f"({win._prompt.width()})")
check("con il testo che c'era", win._prompt.text() == "ancora")
check("il fuoco torna al prompt", win.focusWidget() is win._prompt)
check("il tasto torna al bordo, col fumetto",
      W - tasto_chat.geometry().right() < 40 and not tasto_chat.isChecked())
figli = [w for w in cw.children() if isinstance(w, U.QWidget)]
check("tornati sotto i riquadri, non sopra",
      figli.index(win._prompt) < figli.index(win._content_veil)
      and figli.index(win._log) < figli.index(win._remote_veil))

# ══════════════════════════════════════════════════════════════════════
print("--- 7. un clic a meta' strada la fa tornare indietro ---")
QTest.mouseClick(tasto_chat, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
QTest.qWait(40)  # pyright: ignore[reportCallIssue]
x_meta, m_meta = pannello.x(), win._chat_m
QTest.mouseClick(tasto_chat, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
QTest.qWait(30)  # pyright: ignore[reportCallIssue]
check("riparte da dov'era, verso fuori", 0.0 < m_meta < 1.0 and win._chat_m <= m_meta + 0.02
      and pannello.x() >= x_meta, f"(m {m_meta:.2f} -> {win._chat_m:.2f})")
check("e finisce chiusa, con la chat in basso",
      aspetta(fermo) and not pannello.isVisible() and win._prompt.parent() is cw)

QTest.mouseClick(tasto_chat, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
QTest.qWait(60)  # pyright: ignore[reportCallIssue]
QTest.mouseClick(tasto_chat, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
QTest.qWait(40)  # pyright: ignore[reportCallIssue]
QTest.mouseClick(tasto_chat, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
check("tre clic di fila: finisce aperta, com'e' giusto",
      aspetta(fermo) and pannello.isVisible() and win._chat_m == 1.0 and win._prompt.parent() is pannello)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
