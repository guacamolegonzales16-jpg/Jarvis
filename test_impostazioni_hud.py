"""
test_impostazioni_hud.py
------------------------
L'ingranaggio in alto a destra dell'HUD e il suo menu: gli indici (per ora
INTERFACCIA) e i sei interruttori ovali che tolgono e rimettono le parti
dell'HUD — sfera, statistiche, riquadro degli allegati, tasto del
controllo remoto, tasto del collegamento sul desktop, tasto della chat.

L'HUD vero (PyQt6, fuori schermo), con clic veri. Si prova:
- dove stanno ingranaggio e menu, e che il menu stia sopra a tutto;
- che ogni interruttore tolga e rimetta proprio la sua parte;
- che chi resta si rimetta al posto giusto (allegati nell'angolo senza il
  tasto del remoto, camera, chat in basso che si allarga);
- i casi che si rompono in silenzio: la sfera che torna dopo il volto, il
  tasto del remoto che ricompare dopo F2, la chat aperta senza il suo tasto;
- clic fuori ed Esc chiudono il menu, e il clic fuori non arriva sotto;
- il salvataggio in api_keys.json (in una cartella usa e getta), che
  scrive sempre l'ultima scelta, e VoidUI che lo ricarica.

Uso:
    python test_impostazioni_hud.py
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Prima di tutto: nessun file vero (vedi CLAUDE.md, "un test non scrive mai...").
import config as CFG  # noqa: E402

_PROVE = Path(tempfile.mkdtemp(prefix="void-impostazioni-"))
(_PROVE / "config").mkdir()
CFG._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
CFG._dimentica_cache()

from PyQt6.QtCore import QPoint, Qt  # noqa: E402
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


def clic(wdg: Any, punto: QPoint | None = None) -> None:
    # QTest.mouseClick e' statico, ma i file di tipi di PyQt6 lo dichiarano
    # con self: gli argomenti scivolano di un posto, di qui gli ignore.
    if punto is None:
        QTest.mouseClick(wdg, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
    else:
        modo = Qt.KeyboardModifier.NoModifier
        QTest.mouseClick(wdg, Qt.MouseButton.LeftButton, modo, punto)  # pyright: ignore[reportCallIssue, reportArgumentType]
    QApplication.processEvents()


def salvato() -> dict:
    try:
        return json.loads(CFG._CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


app = QApplication.instance() or QApplication(sys.argv)
win: Any = U.MainWindow("")
cambi: list[dict] = []
win.on_interfaccia = cambi.append
interruzioni: list[int] = []
win.on_interrupt = lambda: interruzioni.append(1)
win.resize(1180, 820)
win.show()
app.processEvents()
cw = win.centralWidget()
assert cw is not None
W, H = cw.width(), cw.height()
k = win._k
margine = int(22 * k)
tasto = win._tasto_impostazioni
menu = win._menu_impostazioni
PARTI = {"sfera": win._mesh, "statistiche": win._left_panel, "allegati": win._riquadro_allegati,
         "remoto": win._remote_btn, "collegamento": win._desktop_btn, "chat": win._tasto_chat}


def fermo() -> bool:
    return menu._apertura.state() != U.QVariantAnimation.State.Running \
        and menu._allunga.state() != U.QVariantAnimation.State.Running


def apri_menu() -> None:
    if not menu.aperto:
        clic(tasto)
    aspetta(fermo)


def chiudi_menu() -> None:
    if menu.aperto:
        win._on_escape()
    aspetta(lambda: menu.isHidden())


def chat_ferma() -> bool:
    return win._scorri_chat.state() != U.QVariantAnimation.State.Running


def coperto() -> bool:
    """Al centro dell'ingranaggio c'e' la chat di lato, non lui."""
    sotto = cw.childAt(tasto.geometry().center())
    return sotto is not None and (sotto is win._pannello_chat or win._pannello_chat.isAncestorOf(sotto))


def interruttore(chiave: str, sulla_scritta: bool = False) -> None:
    """Clic sull'interruttore di una parte (o sul suo nome), dalla pagina INTERFACCIA."""
    apri_menu()
    if menu.pagina != "interfaccia":
        clic(menu, menu.zona_riga(0).center().toPoint())
        aspetta(fermo)
    i = [c for c, _ in U.PARTI_INTERFACCIA].index(chiave)
    punto = (QPoint(int(menu.zona_riga(i).left()) + 30, int(menu.zona_riga(i).center().y())) if sulla_scritta
             else menu.zona_interruttore(i).center().toPoint())
    clic(menu, punto)


# ══════════════════════════════════════════════════════════════════════
print("--- 1. l'ingranaggio sta in alto a destra ---")
g = tasto.geometry()
t = win._tasto_chat.geometry()
check("quadrato, grande quanto il tasto della chat", g.width() == g.height() == t.width(),
      f"({g.width()}x{g.height()}, chat {t.width()})")
check("nell'angolo in alto a destra, coi margini degli altri tasti",
      g.top() == margine and W - 1 - g.right() == margine, f"(x={g.left()} y={g.top()})")
check("sulla colonna del tasto della chat", g.left() == t.left() and g.bottom() < t.top())
check("il menu e' chiuso", menu.isHidden() and not menu.aperto and not tasto.isChecked())
check("all'inizio tutte le parti ci sono", all(not w.isHidden() for w in PARTI.values()))
# Prima che il volto (sezione 6) rimetta in ordine i widget: l'ordine giusto
# deve esserci gia' da come nasce l'HUD.
win.apri_chat(True)
aspetta(chat_ferma)
check("appena nato l'HUD, la chat aperta copre l'ingranaggio", coperto())
win.apri_chat(False)
aspetta(lambda: win._prompt.parent() is cw)

# ══════════════════════════════════════════════════════════════════════
print("--- 2. un clic apre gli indici ---")
clic(tasto)
check("subito: si sta aprendo, a tendina", menu.isVisible() and menu.aperto and menu.height() < 40,
      f"(alto {menu.height()})")
check("la tendina finisce da sola", aspetta(fermo))
m = menu.geometry()
check("appeso sotto l'ingranaggio, allineato al suo bordo destro",
      m.right() == g.right() and m.top() > g.bottom() and m.top() - g.bottom() < 20,
      f"(menu {m.left()},{m.top()}..{m.right()} — ingranaggio fino a {g.right()},{g.bottom()})")
check("gli indici: uno solo, INTERFACCIA",
      menu.pagina == "" and [n for _, _, n in menu._righe()] == ["INTERFACCIA"])
check("alto quanto la pagina", menu.height() == round(menu._alto_di("")), f"({menu.height()})")
check("l'ingranaggio acceso, e girato di un dente intero", tasto.isChecked() and abs(tasto.giro - 60.0) < 1e-6,
      f"(giro {tasto.giro})")
check("sopra a tutto: al centro del menu c'e' il menu", cw.childAt(m.center()) is menu)

# ══════════════════════════════════════════════════════════════════════
print("--- 3. INTERFACCIA: sei parti, nell'ordine chiesto ---")
clic(menu, menu.zona_riga(0).center().toPoint())
check("aperto l'indice", menu.pagina == "interfaccia")
check("la tendina si allunga invece di saltare", menu.height() < menu._alto_di("interfaccia"))
aspetta(fermo)
check("in ordine: sfera, statistiche, carica file, controllo remoto, collegamento sul desktop, chat",
      [n for _, _, n in menu._righe()] == ["SFERA", "STATISTICHE", "CARICA FILE", "CONTROLLO REMOTO",
                                            "COLLEGAMENTO SUL DESKTOP", "CHAT"])
check("tutte le righe stanno dentro il menu", menu.zona_riga(5).bottom() <= menu.height(),
      f"({menu.zona_riga(5).bottom()} su {menu.height()})")
check("ogni interruttore e' ovale, a destra", all(
    menu.zona_interruttore(i).width() > menu.zona_interruttore(i).height()
    and menu.zona_interruttore(i).right() < menu.width() and menu.zona_interruttore(i).left() > menu.width() / 2
    for i in range(6)))
check("e tutti accesi", all(menu.valori.values()) and all(v == 1.0 for v in menu._pomelli.values()))
check("anche l'indice: la freccia della testata torna agli indici",
      (clic(menu, QPoint(20, 10)), menu.pagina)[1] == "")
aspetta(fermo)
clic(menu, menu.zona_riga(0).center().toPoint())
aspetta(fermo)

# ══════════════════════════════════════════════════════════════════════
print("--- 4. ogni interruttore toglie e rimette la sua parte ---")
for chiave, wdg in PARTI.items():
    cambi.clear()
    interruttore(chiave)
    tolta = wdg.isHidden()
    altre = all(not w.isHidden() for c, w in PARTI.items() if c != chiave)
    detto = bool(cambi) and cambi[-1].get(chiave) is False and all(v for c, v in cambi[-1].items() if c != chiave)
    check(f"{chiave}: tolta, solo lei, e chi salva lo sa", tolta and altre and detto and menu.aperto,
          f"(nascosta {tolta}, avvisi {cambi})")
    check(f"{chiave}: il pomello scorre a sinistra", 0.0 < menu._pomelli[chiave] < 1.0
          or aspetta(lambda c=chiave: menu._pomelli[c] == 0.0))
    aspetta(lambda c=chiave: menu._pomelli[c] == 0.0)
    interruttore(chiave, sulla_scritta=True)
    check(f"{chiave}: un clic sul nome la rimette", not wdg.isHidden() and cambi[-1].get(chiave) is True)
    aspetta(lambda c=chiave: menu._pomelli[c] == 1.0)
check("il menu resta aperto mentre si cambia", menu.aperto and menu.isVisible())

# ══════════════════════════════════════════════════════════════════════
print("--- 5. chi resta si rimette al suo posto ---")
remoto, allegati, camera = win._remote_btn, win._riquadro_allegati, win._cam
check("di fabbrica: gli allegati sopra il remoto, la camera sopra gli allegati",
      allegati.geometry().bottom() < remoto.geometry().top()
      and camera.geometry().bottom() < allegati.geometry().top())
log_prima = win._log.geometry()
win.mostra_parte("remoto", False)
check("senza il remoto gli allegati scendono nell'angolo",
      allegati.geometry().bottom() == remoto.geometry().bottom() and allegati.x() == margine,
      f"(fondo {allegati.geometry().bottom()} vs {remoto.geometry().bottom()})")
check("e la camera resta appoggiata sugli allegati", camera.geometry().bottom() < allegati.geometry().top())
win.mostra_parte("remoto", True)
win.mostra_parte("allegati", False)
check("senza gli allegati la camera si appoggia sul remoto",
      camera.geometry().bottom() < remoto.geometry().top()
      and remoto.geometry().top() - camera.geometry().bottom() < 20)
win.mostra_parte("remoto", False)
check("senza tutti e due la camera va nell'angolo",
      camera.geometry().bottom() == remoto.geometry().bottom())
win.mostra_parte("collegamento", False)
log_largo = win._log.geometry()
check("con gli angoli vuoti la chat in basso si allarga",
      log_largo.left() == margine and log_largo.width() > log_prima.width() + 200,
      f"({log_prima.left()}+{log_prima.width()} → {log_largo.left()}+{log_largo.width()})")
for c in ("remoto", "allegati", "collegamento"):
    win.mostra_parte(c, True)
check("rimesse, tutto torna com'era",
      win._log.geometry() == log_prima and allegati.geometry().bottom() < remoto.geometry().top())
# Con SUL DESKTOP e SCOLLEGA REMOTO, i due tasti sono piu' stretti del
# riquadro degli allegati: la chat non gli deve passare sotto.
win._segna_desktop(True, "")
win._segna_remoto(True)
check("la chat non passa sotto gli allegati quando i tasti si stringono",
      win._log.geometry().left() > allegati.geometry().right(),
      f"(chat da {win._log.geometry().left()}, allegati fino a {allegati.geometry().right()})")
win._segna_remoto(False)
win._segna_desktop(False, "")

# ══════════════════════════════════════════════════════════════════════
print("--- 6. la sfera e il volto della modalita' umana ---")
win.mostra_parte("sfera", False)
win._mostra_volto(True)
check("col volto acceso il menu resta sopra a tutto", cw.childAt(menu.geometry().center()) is menu)
win._mostra_volto(False)
check("chiuso il volto, la sfera tolta non torna", win._mesh.isHidden())
win._mostra_volto(True)
win.mostra_parte("sfera", True)
check("rimessa col volto acceso, resta sotto il volto (nascosta)", win._mesh.isHidden())
win._mostra_volto(False)
check("e torna quando il volto si chiude", not win._mesh.isHidden())
aspetta(lambda: not win._volto.isVisible(), 5.0)

# ══════════════════════════════════════════════════════════════════════
print("--- 7. il controllo remoto senza il suo tasto ---")
chiudi_menu()
win.on_remote_clicked = lambda: ("http://prova", "CHIAVE")
scollegati: list[int] = []
win.on_remote_disconnect = lambda: scollegati.append(1)
esp = win._espansione


def fermo_remoto() -> bool:
    return not esp.isVisible()


win._show_remote()
check("F2 col tasto: si apre", aspetta(lambda: win._remote_veil.isVisible()))
win._on_escape()
check("e si richiude nel tasto, che c'e'", aspetta(fermo_remoto) and not remoto.isHidden()
      and remoto.text() == win.TASTO_REMOTO[True])
win.mostra_parte("remoto", False)
detto = " ".join(str(v) for v in list(win._log._voci)[-3:])
check("tolto da collegato: il registro dice che resta collegato", "resta collegato" in detto, f"({detto!r})")
win._show_remote()
check("F2 senza tasto: il riquadro si apre lo stesso", aspetta(lambda: win._remote_veil.isVisible()))
check("e intanto il tasto non ricompare", remoto.isHidden())
win._on_escape()
check("chiuso con Esc, il tasto resta tolto", aspetta(fermo_remoto) and remoto.isHidden())
win.mostra_parte("remoto", True)
check("rimesso: c'e', e dice SCOLLEGA REMOTO",
      not remoto.isHidden() and remoto.text() == win.TASTO_REMOTO[True])
clic(remoto)
check("e scollega come prima", scollegati == [1] and remoto.text() == win.TASTO_REMOTO[False])
aspetta(fermo_remoto)

# ══════════════════════════════════════════════════════════════════════
print("--- 8. la chat aperta copre l'ingranaggio ---")
# Chiesto dall'utente il 2026-09-28: aperta, la chat di lato arriva fino
# all'angolo in alto a destra e copre l'ingranaggio, invece di averlo sopra.


chiudi_menu()
win.apri_chat(True)
aspetta(chat_ferma)
check("con la chat aperta l'ingranaggio è coperto dal pannello", coperto(),
      f"({type(cw.childAt(tasto.geometry().center())).__name__})")
# QTest consegna il clic al widget che gli si passa anche se e' coperto; il
# clic vero va a chi sta sopra in quel punto.
centro = tasto.geometry().center()
sopra = cw.childAt(centro)
clic(sopra, sopra.mapFrom(cw, centro))
check("e un clic dove stava non apre il menu", not menu.aperto and menu.isHidden())
win.apri_chat(False)
aspetta(lambda: win._prompt.parent() is cw)
check("chiusa la chat, l'ingranaggio torna in vista", cw.childAt(tasto.geometry().center()) is tasto)
apri_menu()
win.apri_chat(True)
check("aprendo la chat il menu delle impostazioni si chiude",
      not menu.aperto and aspetta(lambda: menu.isHidden()) and not tasto.isChecked())
aspetta(chat_ferma)
check("e aperto e chiuso il menu, la chat copre ancora l'ingranaggio", coperto())
win._mostra_volto(True)
check("col volto acceso la chat copre ancora l'ingranaggio", coperto())
win._mostra_volto(False)
aspetta(lambda: not win._volto.isVisible(), 5.0)
# Con la chat aperta il menu non si raggiunge: il tasto della chat si toglie
# da li' solo per altre strade (le scelte salvate, all'avvio).
win.mostra_parte("chat", False)
check("tolto il tasto, la chat aperta si richiude",
      not win.chat_aperta and aspetta(lambda: win._prompt.parent() is cw) and win._tasto_chat.isHidden())
win.mostra_parte("chat", True)
check("rimesso, il tasto c'e' e la chat resta chiusa", not win._tasto_chat.isHidden() and not win.chat_aperta)

# ══════════════════════════════════════════════════════════════════════
print("--- 9. chiudere il menu ---")
apri_menu()
clic(win._tasto_chat)
check("un clic fuori lo chiude", not menu.aperto and aspetta(lambda: menu.isHidden()))
check("e non arriva sotto: la chat non si e' aperta", not win.chat_aperta)
check("l'ingranaggio si spegne e torna dritto", not tasto.isChecked() and abs(tasto.giro) < 1e-6)
clic(win._tasto_chat)
check("chiuso il menu, i clic tornano a chi li riceve", win.chat_aperta)
win.apri_chat(False)
aspetta(lambda: win._prompt.parent() is cw)
apri_menu()
interruzioni.clear()
win._on_escape()
check("Esc chiude il menu, e non interrompe V.O.I.D.", not menu.aperto and not interruzioni)
aspetta(lambda: menu.isHidden())
win._on_escape()
check("col menu chiuso Esc interrompe come prima", interruzioni == [1])
apri_menu()
clic(tasto)
check("un secondo clic sull'ingranaggio lo chiude", not menu.aperto and aspetta(lambda: menu.isHidden()))
apri_menu()
clic(menu, menu.zona_riga(0).center().toPoint())
chiudi_menu()
apri_menu()
check("riaperto, riparte dagli indici", menu.pagina == "")
chiudi_menu()

# ══════════════════════════════════════════════════════════════════════
print("--- 10. finestra piu' grande: cresce tutto insieme ---")
win.resize(1700, 1180)
app.processEvents()
W2 = cw.width()
k2 = win._k
apri_menu()
g2, m2 = tasto.geometry(), menu.geometry()
check("l'ingranaggio cresce con la finestra", k2 > k and g2.width() == int(30 * k2), f"(k {k2:.2f})")
check("e resta nell'angolo", W2 - 1 - g2.right() == int(22 * k2) and g2.top() == int(22 * k2))
check("il menu cresce e resta appeso a lui", m2.right() == g2.right() and m2.width() > m.width()
      and m2.height() == round(menu._alto_di("")), f"({m.width()} → {m2.width()})")
chiudi_menu()
win.resize(1180, 820)
app.processEvents()

# ══════════════════════════════════════════════════════════════════════
print("--- 11. il salvataggio in api_keys.json ---")
check("senza niente di salvato, tutto acceso", U.leggi_interfaccia() == {c: True for c, _ in U.PARTI_INTERFACCIA})
CFG.salva_impostazioni({"os_system": "windows"})
U.salva_interfaccia({"sfera": False, "chat": False}).join(5)
dati = salvato()
check("scrive le sei parti sotto 'interfaccia'",
      dati.get("interfaccia") == {"sfera": False, "statistiche": True, "allegati": True, "remoto": True,
                                  "collegamento": True, "chat": False}, str(dati.get("interfaccia")))
check("senza toccare le altre impostazioni", dati.get("os_system") == "windows")
check("e si rilegge uguale", U.leggi_interfaccia()["sfera"] is False and U.leggi_interfaccia()["chat"] is False)
CFG.salva_impostazioni({"interfaccia": {"sfera": "no", "chat": False, "remoto": 0, "allegati": None}})
letto = U.leggi_interfaccia()
check("solo un false vero toglie una parte: una voce rovinata la lascia",
      letto == {"sfera": True, "statistiche": True, "allegati": True, "remoto": True, "collegamento": True,
                "chat": False}, str(letto))
CFG.salva_impostazioni({"interfaccia": "rotto"})
check("una sezione rovinata lascia tutto acceso", all(U.leggi_interfaccia().values()))

# Due clic svelti: due thread. Qualunque arrivi prima al disco, deve
# restare l'ultima scelta, e scritta una volta sola.
scritti: list[dict] = []
vero, scrivi_vero = CFG.salva_impostazioni, U._scrivi_interfaccia
via = threading.Event()


def scrivi_dopo_il_via() -> None:
    via.wait(5)                   # i due thread partono insieme, dopo i due clic
    scrivi_vero()


CFG.salva_impostazioni = lambda nuove: scritti.append(nuove)
U._scrivi_interfaccia = scrivi_dopo_il_via
try:
    primo = U.salva_interfaccia({"sfera": False})
    secondo = U.salva_interfaccia({"sfera": False, "statistiche": False})
    via.set()
    primo.join(5)
    secondo.join(5)
finally:
    CFG.salva_impostazioni = vero
    U._scrivi_interfaccia = scrivi_vero
check("due salvataggi svelti: si scrive solo l'ultima scelta, una volta",
      len(scritti) == 1 and scritti[0]["interfaccia"]["statistiche"] is False, str(scritti))

# ══════════════════════════════════════════════════════════════════════
print("--- 12. VoidUI ricarica le scelte, e salva i cambi ---")
CFG.salva_impostazioni({"interfaccia": {"chat": False, "statistiche": False}})
fabbrica: Any = U.VoidUI("")
check("appena creata e' come di fabbrica (le prove non vedono le scelte dell'utente)",
      not fabbrica._win._tasto_chat.isHidden() and not fabbrica._win._left_panel.isHidden())
fabbrica.carica_interfaccia()
fw = fabbrica._win
check("carica_interfaccia toglie quello che l'utente aveva tolto",
      fw._tasto_chat.isHidden() and fw._left_panel.isHidden() and not fw._mesh.isHidden())
check("e il menu lo mostra spento", fw._menu_impostazioni.valori["chat"] is False
      and fw._menu_impostazioni._pomelli["chat"] == 0.0)
fw._menu_impostazioni.cambia("chat")
check("un interruttore del menu si salva da se'",
      aspetta(lambda: (salvato().get("interfaccia") or {}).get("chat") is True)
      and salvato()["interfaccia"]["statistiche"] is False, str(salvato().get("interfaccia")))
fw.close()
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py le carica subito dopo aver creato l'HUD",
      re.search(r'ui = VoidUI\("face\.png"\)\n(?:\s*#.*\n)*\s*ui\.carica_interfaccia\(\)', sorgente) is not None)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
