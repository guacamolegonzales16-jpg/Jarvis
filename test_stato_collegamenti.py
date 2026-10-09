"""
test_stato_collegamenti.py
---------------------------
L'indice COLLEGAMENTI del menu delle impostazioni dell'HUD: i servizi di
V.O.I.D. con la spunta verde se rispondono e la x rossa se no
(core/stato_collegamenti.py e MenuImpostazioni in ui.py).

Nessun servizio vero: ClasseViva, Calendar, Gmail, Spotify e itch.io sono
finti (si sostituiscono le funzioni dei moduli che bussano), la
configurazione sta in una cartella usa e getta.
Si prova:
- che ogni controllo dica "collegato" solo se il servizio risponde, e non
  solo se c'e' la password nel file; e che il testo di un'eccezione qualunque
  (che puo' portarsi dietro l'indirizzo segreto del ponte) non arrivi all'HUD;
- Discord dal bot vero di adesso, Gemini dalla
  sessione che VoidLive presenta;
- i controlli in sottofondo: tutti insieme, uno per servizio alla volta, il
  tetto di tempo, la risposta arrivata tardi, chi non puo' piu' ricevere;
- l'HUD vero (PySide6, fuori schermo), con clic veri: il cerchio che gira
  mentre si controlla, la spunta verde e la x rossa guardate nei pixel, il
  perche' nel suggerimento, e un nuovo controllo a ogni apertura.

Uso:
    python test_stato_collegamenti.py
"""

from __future__ import annotations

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

_PROVE = Path(tempfile.mkdtemp(prefix="void-collegamenti-"))
(_PROVE / "config").mkdir()
CFG._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
CFG._dimentica_cache()
for _variabile in ("DISCORD_BOT_TOKEN", "DISCORD_OWNER_ID"):
    os.environ.pop(_variabile, None)

import requests  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QHelpEvent, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QToolTip  # noqa: E402

from actions import calendar_control as GC  # noqa: E402
from actions import classeviva_control as CV  # noqa: E402
from actions import gmail_control as GM  # noqa: E402
from actions import itch_control as IT  # noqa: E402
from actions import spotify_control as SP  # noqa: E402
from core import stato_collegamenti as S  # noqa: E402
from core.console import assicura_utf8  # noqa: E402
from discord_bot import bot as DB  # noqa: E402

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


def solleva(e: BaseException):
    def f(*_a: Any, **_k: Any) -> Any:
        raise e
    return f


SEGRETO = "https://script.google.com/macros/s/SEGRETO-DEL-PONTE/exec"
VERE = dict(S._VERIFICHE)
CHIAVI = [c for c, _ in S.COLLEGAMENTI]

# ══════════════════════════════════════════════════════════════════════
print("--- 1. l'elenco ---")
check("gemini, classeviva, calendar, gmail, spotify, itch.io, discord, in quest'ordine",
      CHIAVI == ["gemini", "classeviva", "calendar", "gmail", "spotify", "itch", "discord"])
check("ognuno ha il suo controllo", set(S._VERIFICHE) == set(CHIAVI))
check("un collegamento sconosciuto non e' collegato", S.verifica("nessuno").collegato is False)

# ══════════════════════════════════════════════════════════════════════
print("--- 2. i servizi in rete: collegato solo se rispondono ---")
# Per ognuno: il modulo, la funzione che dice se c'e' la configurazione, la
# funzione che bussa, l'errore del modulo, e cosa deve dire il "non collegato".
SERVIZI: list[tuple[str, Any, str, str, type[Exception], str]] = [
    ("classeviva", CV, "is_linked", "_get", CV.ClasseVivaError, "setup_classeviva.py"),
    ("calendar", GC, "is_linked", "_api", GC.CalendarError, "setup_calendar_bridge.py"),
    ("gmail", GM, "is_linked", "_apri", GM.GmailError, "setup_gmail.py"),
    ("spotify", SP, "is_linked", "_api", SP.SpotifyError, "setup_spotify.py"),
    ("itch", IT, "collegato", "progetti", IT.ItchError, "setup_itch.py"),
]
bussate: list[str] = []
for chiave, modulo, configurato, bussa, errore, setup in SERVIZI:
    originali = {nome: getattr(modulo, nome) for nome in (configurato, bussa, "_chiudi") if hasattr(modulo, nome)}
    try:
        if hasattr(modulo, "_chiudi"):
            modulo._chiudi = lambda _m: None
        setattr(modulo, configurato, lambda: False)
        setattr(modulo, bussa, lambda *a, c=chiave, **k: bussate.append(c) or [])
        e = S.verifica(chiave)
        check(f"{chiave}: senza configurazione e' una x, e dice come collegarlo",
              not e.collegato and setup in e.perche and chiave not in bussate, e.perche)

        setattr(modulo, configurato, lambda: True)
        e = S.verifica(chiave)
        check(f"{chiave}: configurato e risponde: spunta, e ha bussato davvero",
              e.collegato and chiave in bussate, e.perche)

        setattr(modulo, bussa, solleva(errore("La password è stata rifiutata.")))
        e = S.verifica(chiave)
        check(f"{chiave}: la password nel file c'e', ma il servizio dice di no: x, col suo perche'",
              not e.collegato and "rifiutata" in e.perche, e.perche)

        setattr(modulo, bussa, solleva(requests.ConnectionError(f"Max retries exceeded with url: {SEGRETO}")))
        e = S.verifica(chiave)
        check(f"{chiave}: la rete che cade e' una x, col tipo e senza il testo dell'eccezione",
              not e.collegato and "ConnectionError" in e.perche and "SEGRETO" not in e.perche, e.perche)
    finally:
        for nome, valore in originali.items():
            setattr(modulo, nome, valore)

# Gmail si chiude anche quando entra: una casella aperta per controllare non
# deve restare appesa.
chiuse: list[object] = []
originali = (GM.is_linked, GM._apri, GM._chiudi)
try:
    casella = object()
    GM.is_linked, GM._apri, GM._chiudi = (lambda: True), (lambda readonly=True: casella), chiuse.append
    check("gmail: entra in sola lettura e richiude la casella", S.verifica("gmail").collegato and chiuse == [casella])
finally:
    GM.is_linked, GM._apri, GM._chiudi = originali

# ══════════════════════════════════════════════════════════════════════
print("--- 3. Gemini e Discord: si guardano in casa ---")
S.imposta_voce(None)
e = S.verifica("gemini")
check("gemini: senza VoidLive la voce non e' partita", not e.collegato and "partita" in e.perche, e.perche)
check("gemini: con la sessione aperta e' collegata, e dice a quale modello",
      S.esito_voce(object(), "gemini-3.8-live") == S.Esito(True, "la voce è collegata a gemini-3.8-live"))
check("gemini: senza sessione no", S.esito_voce(None, "gemini-3.8-live").collegato is False)
sessione: dict[str, Any] = {"s": object()}
S.imposta_voce(lambda: S.esito_voce(sessione["s"], "modello-finto"))
check("gemini: chiede a chi la presenta, adesso", S.verifica("gemini").collegato)
sessione["s"] = None
check("gemini: e se la sessione cade, se ne accorge", not S.verifica("gemini").collegato)
S.imposta_voce(solleva(RuntimeError("rotto")))
check("gemini: un guasto di chi la presenta e' una x", not S.verifica("gemini").collegato)
S.imposta_voce(None)


class BotFinto:
    def __init__(self, pronto: bool, chiuso: bool, rotto: bool = False) -> None:
        self.pronto, self.chiuso, self.rotto = pronto, chiuso, rotto

    def is_ready(self) -> bool:
        if self.rotto:
            raise AttributeError("a meta' costruzione")
        return self.pronto

    def is_closed(self) -> bool:
        return self.chiuso


DB._bot_attuale = None
e = S.verifica("discord")
check("discord: senza token, x, e dice cosa manca", not e.collegato and "DISCORD_BOT_TOKEN" in e.perche, e.perche)
check("discord: e non mette niente in os.environ", "DISCORD_BOT_TOKEN" not in os.environ)
(_PROVE / ".env").write_text("DISCORD_BOT_TOKEN=finto\n", encoding="utf-8")
CFG._dimentica_cache()
e = S.verifica("discord")
check("discord: col token in .env ma senza proprietario, il bot non parte",
      not e.collegato and "DISCORD_OWNER_ID" in e.perche, e.perche)
(_PROVE / ".env").write_text("DISCORD_BOT_TOKEN=finto\nDISCORD_OWNER_ID=1234\n", encoding="utf-8")
CFG._dimentica_cache()
e = S.verifica("discord")
check("discord: configurato ma il bot non c'e': x", not e.collegato and "non è connesso" in e.perche, e.perche)
DB._bot_attuale = BotFinto(pronto=False, chiuso=False)
check("discord: il bot si sta collegando: x", not S.verifica("discord").collegato)
DB._bot_attuale = BotFinto(pronto=True, chiuso=False)
check("discord: il bot e' entrato: spunta", S.verifica("discord").collegato)
DB._bot_attuale = BotFinto(pronto=True, chiuso=True)
check("discord: pronto ma chiuso (caduto, fra un tentativo e l'altro): x", not S.verifica("discord").collegato)
DB._bot_attuale = BotFinto(pronto=True, chiuso=False, rotto=True)
check("discord: un bot che solleva: x, senza eccezioni", DB.collegato() is False)
DB._bot_attuale = None
(_PROVE / ".env").unlink()
CFG._dimentica_cache()

# ══════════════════════════════════════════════════════════════════════
print("--- 4. in sottofondo, tutti insieme ---")
chiamati: dict[str, int] = {}
lucchetto = threading.Lock()


def finto(chiave: str, collegato: bool, pausa: float = 0.15, cancello: threading.Event | None = None):
    def f() -> S.Esito:
        with lucchetto:
            chiamati[chiave] = chiamati.get(chiave, 0) + 1
        if cancello is not None:
            cancello.wait(10)
        time.sleep(pausa)
        return S.Esito(collegato, f"{chiave} finto")
    return f


arrivati: list[tuple[str, S.Esito, str]] = []


def raccogli(chiave: str, esito: S.Esito) -> None:
    arrivati.append((chiave, esito, threading.current_thread().name))


def aspetta(condizione, entro: float = 5.0) -> bool:
    limite = time.monotonic() + entro
    while not condizione() and time.monotonic() < limite:
        if QApplication.instance() is not None:
            QTest.qWait(10)
        else:
            time.sleep(0.01)
    return bool(condizione())


for c in CHIAVI:
    S._VERIFICHE[c] = finto(c, c != "gmail")
partito = time.monotonic()
S.verifica_tutti(raccogli)
check("verifica_tutti torna subito: i controlli sono in sottofondo",
      time.monotonic() - partito < 0.1 and not arrivati)
check("arrivano tutti", aspetta(lambda: len(arrivati) == len(CHIAVI)), f"({len(arrivati)})")
durata = time.monotonic() - partito
check("tutti insieme, non uno dopo l'altro", durata < 0.15 * len(CHIAVI) / 2, f"({durata:.2f} s)")
check("ognuno col suo esito", {c: e.collegato for c, e, _ in arrivati} == {c: c != "gmail" for c in CHIAVI})
check("dai thread dei controlli, non da chi li ha chiesti",
      all(n.startswith("collegamento-") for _, _, n in arrivati))

arrivati.clear()
chiamati.clear()
cancello = threading.Event()
S._VERIFICHE["gmail"] = finto("gmail", True, 0.0, cancello)
altri: list[tuple[str, S.Esito]] = []
S.verifica_in_sottofondo("gmail", raccogli)
S.verifica_in_sottofondo("gmail", raccogli)
S.verifica_in_sottofondo("gmail", lambda c, e: altri.append((c, e)))
cancello.set()
check("uno per servizio alla volta: chi arriva dopo aspetta quello in corso",
      aspetta(lambda: bool(altri) and bool(arrivati)) and chiamati.get("gmail") == 1, str(chiamati))
time.sleep(0.1)
check("lo stesso destinatario due volte riceve l'esito una volta sola", len(arrivati) == 1, str(arrivati))
check("finito, il prossimo ne fa partire uno nuovo",
      (S.verifica_in_sottofondo("gmail", raccogli), aspetta(lambda: chiamati.get("gmail") == 2))[1])

print("--- 5. il tetto di tempo, e chi risponde tardi ---")
tetto_vero = S.TETTO_S
S.TETTO_S = 0.4
try:
    arrivati.clear()
    chiamati.clear()
    lento = threading.Event()
    S._VERIFICHE["spotify"] = finto("spotify", True, 0.0, lento)
    S.verifica_in_sottofondo("spotify", raccogli)
    check("oltre il tetto: x, 'non risponde'",
          aspetta(lambda: len(arrivati) == 1, 2.0) and not arrivati[0][1].collegato
          and "non risponde" in arrivati[0][1].perche, str(arrivati))
    lento.set()
    check("e quando la risposta arriva, si dice anche quella (e' la piu' vera)",
          aspetta(lambda: len(arrivati) == 2, 2.0) and arrivati[1][1].collegato, str(arrivati))

    # Scaduto il primo, ne parte un secondo che risponde prima del primo:
    # la risposta tarda del primo e' piu' vecchia, e non deve coprirla.
    arrivati.clear()
    primo, secondo = threading.Event(), threading.Event()
    S._VERIFICHE["spotify"] = finto("spotify", False, 0.0, primo)
    S.verifica_in_sottofondo("spotify", raccogli)
    aspetta(lambda: len(arrivati) == 1, 2.0)
    S._VERIFICHE["spotify"] = finto("spotify", True, 0.0, secondo)
    S.verifica_in_sottofondo("spotify", raccogli)
    primo.set()
    time.sleep(0.1)
    check("scaduto il primo, la sua risposta tarda non arriva mentre ce n'e' un altro in corso",
          len(arrivati) == 1, str(arrivati))
    secondo.set()
    check("arriva quella del secondo", aspetta(lambda: len(arrivati) == 2, 2.0) and arrivati[-1][1].collegato)
finally:
    S.TETTO_S = tetto_vero

arrivati.clear()
S._VERIFICHE["itch"] = finto("itch", True, 0.0)


def rotto(_c: str, _e: S.Esito) -> None:
    raise RuntimeError("Signal source has been deleted")


S.verifica_in_sottofondo("itch", rotto)
S.verifica_in_sottofondo("itch", raccogli)
check("chi non puo' piu' ricevere (un menu chiuso) non lo toglie agli altri", aspetta(lambda: len(arrivati) == 1))

# ══════════════════════════════════════════════════════════════════════
print("--- 6. l'HUD: l'indice COLLEGAMENTI ---")
app = QApplication.instance() or QApplication(sys.argv)
win: Any = U.MainWindow()
win.resize(1180, 820)
win.show()
app.processEvents()
menu = win._menu_impostazioni
tasto = win._tasto_impostazioni
parti_cambiate: list[tuple[str, bool]] = []
menu.cambiata.connect(lambda c, a: parti_cambiate.append((c, a)))


def fermo() -> bool:
    return menu._apertura.state() != U.QVariantAnimation.State.Running \
        and menu._allunga.state() != U.QVariantAnimation.State.Running


def clic(punto: QPoint) -> None:
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, punto)
    app.processEvents()


def colori(i: int) -> tuple[int, int, int]:
    """Nella zona del segno della riga i: quanti pixel verdi, rossi e grigi."""
    immagine: QImage = menu.grab().toImage()
    z = menu.zona_segno(i).toRect()
    verdi = rossi = grigi = 0
    for x in range(z.left(), z.right() + 1):
        for y in range(z.top(), z.bottom() + 1):
            c = immagine.pixelColor(x, y)
            r, g, b = c.red(), c.green(), c.blue()
            if g > r + 60 and g > b + 40:
                verdi += 1
            elif r > g + 60 and r > b + 60:
                rossi += 1
            elif max(r, g, b) > 40 and max(r, g, b) - min(r, g, b) < 12:
                grigi += 1
    return verdi, rossi, grigi


# I controlli finti aspettano un cancello ognuno: si aprono a mano, per
# vedere il cerchio che gira prima e il segno dopo.
cancelli = {c: threading.Event() for c in CHIAVI}
risultati = {c: c in ("gemini", "classeviva", "spotify", "discord") for c in CHIAVI}
chiamati.clear()
for c in CHIAVI:
    S._VERIFICHE[c] = finto(c, risultati[c], 0.0, cancelli[c])

QTest.mouseClick(tasto, Qt.MouseButton.LeftButton)
aspetta(fermo)
check("gli indici sono due: INTERFACCIA e COLLEGAMENTI",
      [n for _, _, n in menu._righe()] == ["INTERFACCIA", "COLLEGAMENTI"])
check("aprire il menu non controlla niente", not chiamati)
clic(menu.zona_riga(1).center().toPoint())
check("aperto l'indice", menu.pagina == "collegamenti")
aspetta(fermo)
check("le otto righe, nell'ordine dell'elenco",
      [n for _, _, n in menu._righe()] == [n for _, n in S.COLLEGAMENTI])
check("tutte dentro il menu", menu.zona_riga(len(CHIAVI) - 1).bottom() <= menu.height(),
      f"({menu.zona_riga(len(CHIAVI) - 1).bottom()} su {menu.height()})")
check("aprendo la pagina partono i controlli, tutti", aspetta(lambda: len(chiamati) == len(CHIAVI)), str(chiamati))
check("finche' non rispondono: in verifica, e il cerchio gira",
      all(v is None for v in menu.collegamenti.values()) and menu._attesa.isActive())
in_verifica = [colori(i) for i in range(len(CHIAVI))]
check("mentre si controlla, ne' verde ne' rosso: grigio",
      all(verdi == 0 and rossi == 0 and grigi > 0 for verdi, rossi, grigi in in_verifica), str(in_verifica))
check("il segno sta dentro il menu, a destra, e non tocca i nomi", all(
    menu.zona_segno(i).right() < menu.width() and menu.zona_segno(i).left() > menu.width() / 2
    for i in range(len(CHIAVI))))

cancelli["gemini"].set()
cancelli["gmail"].set()
check("gli esiti arrivano uno alla volta, appena ognuno risponde",
      aspetta(lambda: menu.collegamenti["gemini"] is not None and menu.collegamenti["gmail"] is not None)
      and menu.collegamenti["spotify"] is None)
v, r, g = colori(0)
check("gemini risponde: spunta verde", v > 10 and r == 0, f"(verdi {v}, rossi {r})")
v, r, g = colori(CHIAVI.index("gmail"))
check("gmail no: x rossa", r > 10 and v == 0, f"(verdi {v}, rossi {r})")
check("gli altri girano ancora", menu._attesa.isActive())
for c in cancelli.values():
    c.set()
check("arrivati tutti", aspetta(lambda: all(e is not None for e in menu.collegamenti.values())))
check("e il cerchio smette di girare", not menu._attesa.isActive())
sbagliati = []
for i, c in enumerate(CHIAVI):
    v, r, _ = colori(i)
    if (v > 10 and r == 0) != risultati[c] or (r > 10 and v == 0) == risultati[c]:
        sbagliati.append((c, v, r))
check("ogni riga ha il segno del suo esito, verde o rosso", not sbagliati, str(sbagliati))

print("--- 7. il perche', col mouse sopra ---")
check("il suggerimento dice cosa ha risposto il controllo",
      menu.perche_di(CHIAVI.index("gmail")) == "Gmail finto")
centro = menu.zona_riga(CHIAVI.index("gmail")).center().toPoint()
evento = QHelpEvent(QEvent.Type.ToolTip, centro, menu.mapToGlobal(centro))
QApplication.sendEvent(menu, evento)
check("e compare col mouse sopra la riga", QToolTip.isVisible() and QToolTip.text() == "Gmail finto",
      f"({QToolTip.text()!r})")
QToolTip.hideText()
menu.collegamenti["itch"] = None
check("in verifica dice che sta controllando", menu.perche_di(CHIAVI.index("itch")) == "Sto controllando…")
lungo = S.Esito(False, "ClasseViva non risponde (ConnectTimeout). Può essere la connessione, oppure il "
                       "registro è in manutenzione — succede spesso di notte e nel fine settimana.")
menu.segna_collegamento("itch", lungo)
check("un perche' lungo va a capo, invece di attraversare lo schermo",
      all(len(riga) <= 64 for riga in menu.perche_di(CHIAVI.index("itch")).splitlines())
      and menu.perche_di(CHIAVI.index("itch")).startswith("ClasseViva"))
check("un esito che non e' un Esito non si segna", (menu.segna_collegamento("itch", "rotto"),
                                                     menu.collegamenti["itch"] is lungo)[1])

print("--- 8. le righe non si cliccano; ogni apertura controlla di nuovo ---")
parti_cambiate.clear()
clic(menu.zona_riga(0).center().toPoint())
clic(menu.zona_segno(3).center().toPoint())
check("un clic su un collegamento non fa niente", menu.pagina == "collegamenti" and not parti_cambiate)
QTest.mouseMove(menu, menu.zona_riga(2).center().toPoint())
app.processEvents()
check("e il mouse sopra non mostra la mano", menu.cursor().shape() == Qt.CursorShape.ArrowCursor)
clic(QPoint(20, 10))
check("la freccia della testata torna agli indici", menu.pagina == "")
aspetta(fermo)
chiamati.clear()
for c in cancelli.values():
    c.clear()
clic(menu.zona_riga(1).center().toPoint())
check("riaperta la pagina: tutto di nuovo in verifica, niente esiti di prima",
      all(v is None for v in menu.collegamenti.values()))
check("e i controlli ripartono, tutti", aspetta(lambda: len(chiamati) == len(CHIAVI)), str(chiamati))
win._on_escape()
check("chiuso il menu mentre si controlla: il cerchio smette di girare",
      aspetta(lambda: menu.isHidden()) and not menu._attesa.isActive())
for c in cancelli.values():
    c.set()
check("e gli esiti arrivano lo stesso, senza danni",
      aspetta(lambda: all(e is not None for e in menu.collegamenti.values())))
QTest.mouseClick(tasto, Qt.MouseButton.LeftButton)
aspetta(fermo)
check("riaperto il menu, riparte dagli indici e non controlla", menu.pagina == "" and len(chiamati) == len(CHIAVI))
win._on_escape()
aspetta(lambda: menu.isHidden())

print("--- 9. finestra piu' grande: il segno cresce col menu ---")
piccolo = menu.zona_segno(0).height()
win.resize(1700, 1180)
app.processEvents()
check("piu' grande", menu.zona_segno(0).height() > piccolo, f"({piccolo:.1f} → {menu.zona_segno(0).height():.1f})")
win.close()

# ══════════════════════════════════════════════════════════════════════
print("--- 10. main.py presenta la voce ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("VoidLive dice al menu se la sessione Live c'e', e con quale modello",
      re.search(r"stato_collegamenti\.imposta_voce\(lambda: stato_collegamenti\.esito_voce\(\s*"
                r"self\.session, getattr\(self, \"_modello_live\", LIVE_MODEL\)\)\)", sorgente) is not None)
sorgente_bot = Path("discord_bot/bot.py").read_text(encoding="utf-8")
check("il bot Discord si fa trovare appena costruito, prima di collegarsi",
      re.search(r"_bot_attuale = bot\n\n\s*try:\n\s*print\(\"\[discord\] connessione\.\.\.\"\)\n"
                r"\s*await bot\.start\(token\)", sorgente_bot) is not None)

S._VERIFICHE.clear()
S._VERIFICHE.update(VERE)
print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
