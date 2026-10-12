"""
test_finestre.py
----------------
Lo strumento `finestre` (actions/gestione_finestre.py) e "questa" di
app_closer (`finestra_davanti`).

Qui si prova che:
- l'elenco dice le app aperte dalla piu' in vista, raggruppate, con i
  titoli senza il nome dell'app in coda, quella davanti e quelle ridotte;
  mai V.O.I.D., mai l'overlay di NVIDIA (una finestra fuori dalla barra);
- un nome trova le finestre come app_closer (dal processo, dall'indice del
  menu Start) e, per guardare e spostare, anche da una parola del titolo
  («YouTube» e' la finestra di Chrome); «VS Code» e' Visual Studio Code;
- "questa": con V.O.I.D. in primo piano e' la finestra subito sotto (non
  una sempre in primo piano), con il desktop davanti non e' niente; e
  close_app senza nome di computer_settings chiede e chiude quella, non
  V.O.I.D. (in logs/conferme.log, due volte, chiedeva di chiudere se stesso);
- V.O.I.D. stesso: «metti Void in primo piano» (anche ridotto, anche con i
  nomi detti in altri modi), ridurlo, ingrandirlo, rimetterlo e spostarlo come
  le altre; «tutte» non lo include; «riaprile tutte» lo rimette se l'ha ridotto
  lui; chiuderlo no, e nemmeno le altre nello stesso comando;
- ridurre per nome, tutte tranne qualcuna, quelle gia' ridotte, e una
  finestra che non si lascia toccare lo dice;
- spostare in una meta' o in un angolo allarga del bordo invisibile (la
  parte che si vede finisce esattamente sulla meta'), rimette normale prima
  una finestra ingrandita, e dice quando non ci e' arrivata;
- affiancare due, tre e quattro app, la stessa app due volte, e niente se
  ne manca una;
- chiudere chiede un si' con l'elenco esatto, e il si' vale per quelle
  finestre (se ne compare una nuova, la domanda cambia); senza niente da
  chiudere non chiede; un'azione scritta male ("chiudi") non chiude e non
  chiede; "tutte" con le app in apps invece che in except non chiude;
  il terminale da cui gira V.O.I.D. non si chiude mai;
- chiudere dice com'e' andata: chiusa, aperta perche' chiede di salvare,
  rimasta nell'area di notifica, non trovata;
- main.py dichiara ed esegue lo strumento, nella corsia dello schermo, e
  solo 'list' si riprova da solo.

Niente finestre vere: le chiamate a Windows sono sostituite da uno schermo
finto. Niente file scritti: nessuna conferma passa dal suo registro.

Uso:
    python test_finestre.py
"""

from __future__ import annotations

import ast
import contextlib
import os
import sys
from pathlib import Path

import actions.app_closer as AC
import actions.gestione_finestre as G
from actions.app_closer import Finestra
from core import azioni_irreversibili as AI
from core import errori_tool as E
from core import lezioni
from core.console import assicura_utf8

assicura_utf8()
ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# ══════════════════════════════════════════════════════════════════════
#  Lo schermo finto
# ══════════════════════════════════════════════════════════════════════

MIO_PID = os.getpid()
HUD = 1                         # la finestra di V.O.I.D.: stesso processo, mai nell'elenco
DESKTOP = 2
AREA = (0, 0, 2560, 1392)       # lo schermo senza la barra delle applicazioni
BORDI = (7, 0, 7, 7)            # il bordo invisibile di Windows 11, misurato su questo PC


class Win:
    def __init__(self, hwnd: int, processo: str, titolo: str, descrizione: str = "", classe: str = "Finestra",
                 in_barra: bool = True, sempre_davanti: bool = False, ridotta: bool = False,
                 chiede_salvare: bool = False, rifiuta: bool = False, larghezza_minima: int = 0) -> None:
        self.hwnd, self.processo, self.titolo, self.descrizione, self.classe = hwnd, processo, titolo, descrizione, classe
        self.in_barra, self.sempre_davanti, self.ridotta, self.ingrandita = in_barra, sempre_davanti, ridotta, False
        self.era_ingrandita = False
        self.chiede_salvare, self.rifiuta, self.larghezza_minima = chiede_salvare, rifiuta, larghezza_minima
        self.esterno: tuple[int, int, int, int] = (100 - BORDI[0], 100, 900 + BORDI[2], 700 + BORDI[3])

    def visibile(self) -> tuple[int, int, int, int]:
        e = self.esterno
        return (e[0] + BORDI[0], e[1] + BORDI[1], e[2] - BORDI[2], e[3] - BORDI[3])


class Schermo:
    def __init__(self) -> None:
        self.finestre: list[Win] = []
        self.davanti = HUD
        self.protette: set[int] = set()
        self.in_notifica: set[str] = set()
        self.non_davanti: set[int] = set()
        self.davanti_chiamate: list[int] = []
        self.chiuse: list[int] = []
        self.mostrate: list[tuple[int, int]] = []
        self.hud_chiuso = False         # l'HUD non c'e' (chiuso)
        self.hud = Win(HUD, "void", "V.O.I.D. — ABYSS VII")     # mai in `finestre`: non si elenca

    def win(self, hwnd: int) -> Win:
        if hwnd == HUD:
            return self.hud
        return next(w for w in self.finestre if w.hwnd == hwnd)


S = Schermo()


def mondo() -> None:
    """Le finestre di ogni prova, dall'alto in basso; V.O.I.D. e' in primo piano, sopra a tutte."""
    global S
    S = Schermo()
    G._ridotte_da_me.clear()
    S.finestre = [
        Win(10, "code.exe", "main.py - Mark-XLVIII-main - Visual Studio Code", "Visual Studio Code"),
        Win(20, "chrome.exe", "YouTube - Google Chrome", "Google Chrome"),
        Win(21, "chrome.exe", "Gmail - Posta in arrivo - Google Chrome", "Google Chrome"),
        Win(22, "chrome.exe", "Wikipedia - Google Chrome", "Google Chrome"),
        Win(23, "chrome.exe", "Reddit - Google Chrome", "Google Chrome"),
        Win(30, "discord.exe", "Discord", "Discord"),
        Win(40, "spotify.exe", "Spotify Premium", "Spotify"),
        Win(50, "notepad.exe", "appunti.txt - Blocco note", "Blocco note", chiede_salvare=True),
        Win(60, "obsidian.exe", "Vista grafo - Appunti - Obsidian 1.14.4", "Obsidian", ridotta=True),
        Win(70, "nvidia overlay.exe", "NVIDIA GeForce Overlay", "NVIDIA App", in_barra=False,
            sempre_davanti=True),
        Win(90, "explorer.exe", "Download - Esplora file", "Esplora risorse", classe="CabinetWClass"),
    ]


def _finestre_finte() -> list[Finestra]:
    return [Finestra(w.hwnd, w.titolo, w.classe, w.hwnd * 10, w.processo, in_barra=w.in_barra,
                     sempre_davanti=w.sempre_davanti, ridotta=w.ridotta) for w in S.finestre]


INDICE = {
    "discord": ("Discord", r"C:\Users\x\AppData\Local\Discord\Update.exe", "esatto"),
    "chrome": ("Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe", "esatto"),
    "google chrome": ("Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe", "esatto"),
    "code": ("Visual Studio Code", r"C:\Users\x\AppData\Local\Programs\Microsoft VS Code\Code.exe", "esatto"),
    "visual studio code": ("Visual Studio Code", r"C:\Users\x\AppData\Local\Programs\Microsoft VS Code\Code.exe",
                           "esatto"),
    "spotify": ("Spotify", r"C:\Users\x\AppData\Roaming\Spotify\Spotify.exe", "esatto"),
    "obsidian": ("Obsidian", r"C:\Users\x\AppData\Local\Programs\Obsidian\Obsidian.exe", "esatto"),
    "blocco note": ("Blocco note", r"C:\Windows\notepad.exe", "esatto"),
    "windows terminal": ("Windows Terminal", r"C:\Program Files\WindowsApps\WindowsTerminal.exe", "esatto"),
}


def _mostra(hwnd: int, comando: int) -> None:
    S.mostrate.append((hwnd, comando))
    w = S.win(hwnd)
    if w.rifiuta:
        return
    if comando == G._SW_MINIMIZE:
        w.era_ingrandita, w.ridotta, w.ingrandita = w.ingrandita, True, False
    elif comando == G._SW_MAXIMIZE:
        w.ridotta, w.ingrandita = False, True
    elif comando == G._SW_RESTORE:
        # Come Windows, misurato: una ridotta torna com'era prima di ridurla, anche ingrandita.
        if w.ridotta:
            w.ridotta, w.ingrandita = False, w.era_ingrandita
        else:
            w.ingrandita = False


def _posiziona(hwnd: int, r: tuple[int, int, int, int]) -> None:
    w = S.win(hwnd)
    if w.rifiuta:
        return
    s, a, d, b = r
    if w.larghezza_minima and (d - BORDI[2]) - (s + BORDI[0]) < w.larghezza_minima:
        d = s + BORDI[0] + w.larghezza_minima + BORDI[2]
    w.esterno = (s, a, d, b)
    if w in S.finestre:
        S.finestre.remove(w)
        S.finestre.insert(0, w)    # HWND_TOP: sopra le altre


def _porta_davanti(hwnd: int) -> bool:
    S.davanti_chiamate.append(hwnd)
    if hwnd in S.non_davanti:
        return False
    if hwnd == HUD:
        S.hud.ridotta = False
        S.davanti = HUD
        return True
    w = S.win(hwnd)
    S.finestre.remove(w)
    S.finestre.insert(0, w)
    S.davanti = hwnd
    return True


def _chiedi_chiusura(finestre: list[Finestra], attesa_s: float = 3.0) -> list[Finestra]:
    rimaste = []
    for f in finestre:
        w = S.win(f.hwnd)
        if w.chiede_salvare:
            rimaste.append(f)
        else:
            S.finestre.remove(w)
            S.chiuse.append(f.hwnd)
    return rimaste


AC._finestre = _finestre_finte
AC.finestra_di_void = lambda: None if S.hud_chiuso else Finestra(
    HUD, "V.O.I.D. — ABYSS VII", "Qt", MIO_PID, "void", ridotta=S.hud.ridotta)  # type: ignore[assignment]
AC._hwnd_in_primo_piano = lambda: S.davanti
AC._pid_di = lambda hwnd: MIO_PID if hwnd == HUD else hwnd * 10 if hwnd != DESKTOP else 4
AC._voce_indice = lambda nome: INDICE.get(nome)
AC._chiedi_chiusura = _chiedi_chiusura
AC._processi_vivi = lambda nomi: [n for n in S.in_notifica if n in nomi]  # type: ignore[assignment]
G._descrizione = lambda pid: next((w.descrizione for w in S.finestre if w.hwnd * 10 == pid), "")
G._pixel_veri = contextlib.nullcontext  # type: ignore[assignment]
G._mostra = _mostra
G._ridotta = lambda hwnd: S.win(hwnd).ridotta
G._ingrandita = lambda hwnd: S.win(hwnd).ingrandita
G._rettangolo = lambda hwnd: S.win(hwnd).esterno
G._visibile = lambda hwnd: S.win(hwnd).visibile()
G._area_di_lavoro = lambda hwnd: AREA
G._posiziona = _posiziona
G._porta_davanti = _porta_davanti
G._protette = lambda: set(S.protette)
G.ATTESA_S = 0.05
G.ATTESA_USCITA_S = 0.0


def fai(**p) -> str:
    return G.finestre(p)


def aperte() -> set[int]:
    return {w.hwnd for w in S.finestre}


# ══════════════════════════════════════════════════════════════════════
print("\n1. L'elenco")
# ══════════════════════════════════════════════════════════════════════
mondo()
elenco = fai(action="list")
print("     " + elenco.replace("\n", "\n     "))
righe = elenco.splitlines()
check("dice quante app, dalla più in vista", righe[0] == "Aperte adesso, 7 app, dalla più in vista:", righe[0])
check("la prima è Code, e con V.O.I.D. in primo piano è quella che hai davanti",
      righe[1] == "- Visual Studio Code (è quella che hai davanti): «main.py - Mark-XLVIII-main»", righe[1])
check("Chrome una volta sola, con quante finestre e tre titoli senza «Google Chrome»",
      righe[2] == "- Google Chrome (4 finestre): «YouTube», «Gmail - Posta in arrivo», «Wikipedia» e altre 1", righe[2])
check("un titolo uguale al nome dell'app non si ripete", "- Discord" in righe and "- Discord:" not in elenco)
check("la versione in coda («Obsidian 1.14.4») è il nome dell'app, e la ridotta lo dice",
      "- Obsidian (ridotta a icona): «Vista grafo - Appunti»" in righe)
check("explorer.exe si chiama Esplora file", "- Esplora file: «Download»" in righe)
check("mai V.O.I.D., mai l'overlay di NVIDIA (fuori dalla barra)", "V.O.I.D." not in elenco and "NVIDIA" not in elenco)
S.davanti = 40
check("con un'app in primo piano, è lei quella davanti", "- Spotify (è quella che hai davanti)" in fai(action="list"))
S.finestre = [w for w in S.finestre if not w.in_barra]
check("senza app aperte lo dice", fai(action="list") == "Non vedo nessuna app aperta, a parte V.O.I.D.")
check("'list' è anche l'azione che manca", G.finestre({}) == G.finestre({"action": "list"}))


# ══════════════════════════════════════════════════════════════════════
print("\n2. Dai nomi alle finestre")
# ══════════════════════════════════════════════════════════════════════
mondo()
app, sue = G._cerca("Code")
check("«Code» dall'indice del menu Start è Visual Studio Code", app == "Visual Studio Code" and [f.hwnd for f in sue] == [10])
app, sue = G._cerca("YouTube")
check("«YouTube» da una parola del titolo è la finestra di Chrome", [f.hwnd for f in sue] == [20], f"({app})")
check("  e si dice «YouTube», non «Google Chrome»", app == "YouTube")
check("«Gmail» si dice col titolo intero, senza «Google Chrome»", G._cerca("Gmail")[0] == "Gmail - Posta in arrivo")
check("«Code» resta Visual Studio Code: è una parola del nome dell'app",
      G.finestre({"action": "focus", "apps": ["Code"]}) == "Visual Studio Code è davanti.")
mondo()
S.finestre += [Win(95, "python.exe", "Zqxprova Uno", "Python"), Win(96, "python.exe", "Zqxprova Tre", "Python")]
d = AI.trova("finestre", {"action": "close", "apps": ["Zqxprova Uno", "Zqxprova Tre"]})
check("due finestre dello stesso programma chiamate col titolo: la domanda dice i titoli",
      d is not None and d.domanda == "Vuoi che chiuda Zqxprova Uno e Zqxprova Tre? Sì o no?", d.domanda if d else "")
uno, tre = (Finestra(h, t, "Finestra", h * 10, "python.exe") for h, t in ((95, "Zqxprova Uno"), (96, "Zqxprova Tre")))
check("  e due app con lo stesso nome si distinguono dal titolo",
      G.PianoChiusura(gruppi=[("Python", [uno]), ("Python", [tre])]).cosa()
      == "«Zqxprova Uno» di Python e «Zqxprova Tre» di Python")
mondo()
check("«VS Code» è Visual Studio Code", G._nomi(["VS Code"]) == ["Visual Studio Code"])
check("«Chrome, Discord e Spotify» scritto in una frase diventa tre app",
      G._nomi("Chrome, Discord e Spotify") == ["Chrome", "Discord", "Spotify"])
check("un'app chiusa: lo dice e non tocca niente",
      fai(action="minimize", apps=["Telegram"]) == "Non vedo aperta Telegram." and not S.mostrate)


# ══════════════════════════════════════════════════════════════════════
print("\n3. «Questa»")
# ══════════════════════════════════════════════════════════════════════
mondo()
f = AC.finestra_davanti()
check("con V.O.I.D. in primo piano è quella subito sotto", f is not None and f.hwnd == 10)
S.finestre.insert(0, Win(5, "pip.exe", "Mini player", "Mini player", sempre_davanti=True))
f = AC.finestra_davanti()
check("  saltando una finestra sempre in primo piano", f is not None and f.hwnd == 10)
S.davanti = 5
f = AC.finestra_davanti()
check("  ma se è lei in primo piano, è lei", f is not None and f.hwnd == 5)
S.davanti = DESKTOP
check("con il desktop in primo piano non c'è niente davanti", AC.finestra_davanti() is None)
check("  e ridurre «questa» lo dice, senza toccare niente",
      fai(action="minimize").startswith("Davanti non c'è nessuna app") and not S.mostrate)
mondo()
check("ridurre «questa» con V.O.I.D. davanti riduce Code", fai(action="minimize") == "Ho ridotto a icona Visual Studio Code."
      and S.win(10).ridotta and S.mostrate == [(10, G._SW_MINIMIZE)])

mondo()
domanda = AI.trova("computer_settings", {"action": "close_app"})
check("close_app senza nome chiede di chiudere Code, non V.O.I.D.",
      domanda is not None and "main.py - Mark-XLVIII-main" in domanda.domanda, domanda.domanda if domanda else "")
check("  e lega la conferma a quella finestra", domanda is not None and domanda.dettaglio.startswith("10|code.exe"))
risposta = AC.chiudi_finestra_in_primo_piano()
check("  e dopo il sì chiude Code", S.chiuse == [10] and risposta.startswith("Ho chiuso"), risposta)
S.davanti = DESKTOP
check("  con il desktop davanti non chiude niente",
      AC.chiudi_finestra_in_primo_piano().startswith("In primo piano non c'e' un'app") and S.chiuse == [10])
domanda = AI.trova("computer_settings", {"action": "close_app"})
check("  ma chiede lo stesso, in generale: senza domanda niente si chiude",
      domanda is not None and "la finestra in primo piano" in domanda.domanda)


# ══════════════════════════════════════════════════════════════════════
print("\n4. Ridurre a icona")
# ══════════════════════════════════════════════════════════════════════
mondo()
check("per nome, tutte le sue finestre", fai(action="minimize", apps=["Chrome"]) == "Ho ridotto a icona Google Chrome."
      and all(S.win(h).ridotta for h in (20, 21, 22, 23)))
check("più app insieme", fai(action="minimize", apps=["Discord", "Spotify"]) == "Ho ridotto a icona Discord e Spotify.")
check("una già ridotta lo dice", fai(action="minimize", apps=["Obsidian"]) == "Obsidian era già ridotta a icona.")
mondo()
risposta = fai(action="minimize", all=True, **{"except": ["Spotify"]})
check("tutte tranne Spotify", not S.win(40).ridotta and all(S.win(h).ridotta for h in (10, 20, 30, 50, 90)), risposta)
check("  senza toccare l'overlay di NVIDIA", not S.win(70).ridotta and all(h != 70 for h, _ in S.mostrate))
check("  né rifare quelle già ridotte", all(h != 60 for h, _ in S.mostrate))
check("  e dice quali", "Spotify" not in risposta and "Visual Studio Code" in risposta, risposta)
check("ridotto tutto, lo dice", fai(action="minimize", all=True) == "Ho ridotto a icona Spotify."
      and fai(action="minimize", all=True) == "Era già tutto ridotto a icona.")
mondo()
fai(action="minimize", all=True, **{"except": ["YouTube"]})
check("«tranne YouTube» lascia stare la finestra di Chrome che lo mostra, e solo quella",
      not S.win(20).ridotta and all(S.win(h).ridotta for h in (21, 22, 23)))
mondo()
S.win(30).rifiuta = True
risposta = fai(action="minimize", apps=["Discord", "Spotify"])
check("una che non si lascia ridurre lo dice", risposta == "Ho ridotto a icona Spotify. Discord non si è lasciata "
      "ridurre: forse è aperta come amministratore.", risposta)


# ══════════════════════════════════════════════════════════════════════
print("\n5. Spostare")
# ══════════════════════════════════════════════════════════════════════
mondo()
risposta = fai(action="move", apps=["Code"], position="left")
check("a sinistra", risposta == "Ho messo Visual Studio Code a sinistra.", risposta)
check("  la parte che si vede è esattamente la metà sinistra", S.win(10).visibile() == (0, 0, 1280, 1392),
      str(S.win(10).visibile()))
check("  allargata del bordo invisibile", S.win(10).esterno == (-7, 0, 1287, 1399), str(S.win(10).esterno))
check("  e portata davanti", S.davanti == 10)
fai(action="move", apps=["Discord"], position="top right")
check("in alto a destra (anche detto con lo spazio)", S.win(30).visibile() == (1280, 0, 2560, 696))
fai(action="move", apps=["Spotify"], position="bottom_left")
check("in basso a sinistra", S.win(40).visibile() == (0, 696, 1280, 1392))
mondo()
S.win(20).ingrandita = True
fai(action="move", apps=["YouTube"], position="right")
check("una finestra ingrandita prima torna normale, poi va a destra",
      (20, G._SW_RESTORE) in S.mostrate and not S.win(20).ingrandita and S.win(20).visibile() == (1280, 0, 2560, 1392))
check("una ridotta a icona anche", fai(action="move", apps=["Obsidian"], position="left") == "Ho messo Obsidian a sinistra."
      and not S.win(60).ridotta)
S.win(50).rifiuta = True
risposta = fai(action="move", apps=["Blocco note"], position="left")
check("una che non si lascia spostare lo dice", risposta.startswith("Ho mandato Blocco note a sinistra, ma non ci è "
      "arrivata"), risposta)
S.win(30).larghezza_minima = 1500
risposta = fai(action="move", apps=["Discord"], position="right")
check("una che non si stringe abbastanza anche", "non ci è arrivata" in risposta, risposta)
check("senza posizione chiede dove", fai(action="move", apps=["Code"]).startswith("Dimmi dove metterla"))
check("con una posizione inventata anche", fai(action="move", apps=["Code"], position="center").startswith("Dimmi dove"))


# ══════════════════════════════════════════════════════════════════════
print("\n6. Affiancare")
# ══════════════════════════════════════════════════════════════════════
mondo()
risposta = fai(action="side_by_side", apps=["Code", "Claude"])
check("se una manca non sposta niente", risposta == "Non vedo aperta Claude. Non ho spostato niente."
      and S.win(10).visibile() == (100, 100, 900, 700), risposta)
risposta = fai(action="side_by_side", apps=["Code", "Chrome"])
check("due: la prima a sinistra, la seconda a destra",
      S.win(10).visibile() == (0, 0, 1280, 1392) and S.win(20).visibile() == (1280, 0, 2560, 1392), risposta)
check("  e lo dice", risposta == "Ho messo Visual Studio Code a sinistra e Google Chrome a destra.", risposta)
check("  e la prima finisce davanti", S.davanti == 10)
mondo()
fai(action="side_by_side", apps=["Code", "Discord", "Obsidian"])
check("tre: una a sinistra, due a destra una sopra l'altra",
      S.win(10).visibile() == (0, 0, 1280, 1392) and S.win(30).visibile() == (1280, 0, 2560, 696)
      and S.win(60).visibile() == (1280, 696, 2560, 1392))
mondo()
fai(action="side_by_side", apps=["Code", "Discord", "Spotify", "Esplora file"])
check("quattro: gli angoli", [S.win(h).visibile() for h in (10, 30, 40, 90)] == [
    (0, 0, 1280, 696), (1280, 0, 2560, 696), (0, 696, 1280, 1392), (1280, 696, 2560, 1392)])
mondo()
fai(action="side_by_side", apps=["Chrome", "Chrome"])
check("la stessa app due volte: due finestre diverse",
      S.win(20).visibile() == (0, 0, 1280, 1392) and S.win(21).visibile() == (1280, 0, 2560, 1392))
check("una sola app chiede la seconda", fai(action="side_by_side", apps=["Code"]).startswith("Per affiancare servono"))
check("cinque sono troppe", fai(action="side_by_side", apps=["Code", "Chrome", "Discord", "Spotify", "Obsidian"])
      .startswith("Ne affianco al massimo 4"))


# ══════════════════════════════════════════════════════════════════════
print("\n7. Davanti, ingrandire, rimettere com'era")
# ══════════════════════════════════════════════════════════════════════
mondo()
check("porta davanti Discord", fai(action="focus", apps=["Discord"]) == "Discord è davanti." and S.davanti == 30)
S.non_davanti.add(40)
check("se Windows non lo lascia, lo dice", fai(action="focus", apps=["Spotify"]).startswith("Windows non mi ha lasciato"))
check("senza nome chiede quale", fai(action="focus") == "Dimmi quale app portare davanti.")
check("ingrandisce e porta davanti", fai(action="maximize", apps=["Code"]) == "Ho ingrandito Visual Studio Code."
      and S.win(10).ingrandita and S.davanti == 10)
check("la rimette com'era", fai(action="restore", apps=["Code"]) == "Ho rimesso Visual Studio Code com'era."
      and not S.win(10).ingrandita)
check("una ridotta torna su", fai(action="restore", apps=["Obsidian"]) == "Ho rimesso Obsidian com'era."
      and not S.win(60).ridotta)
check("una già normale lo dice", fai(action="restore", apps=["Discord"]).startswith("Discord non era né ridotta"))
mondo()
fai(action="maximize", apps=["Code"])
fai(action="minimize", apps=["Code"])
risposta = fai(action="restore", apps=["Code"])
check("ingrandita e poi ridotta: torna ingrandita, ed è rimessa com'era", risposta == "Ho rimesso Visual Studio Code "
      "com'era." and S.win(10).ingrandita and not S.win(10).ridotta, risposta)
mondo()
S.win(60).ridotta, S.win(60).era_ingrandita = True, True
risposta = fai(action="move", apps=["Obsidian"], position="left")
check("spostarne una ridotta che era ingrandita: due passi, e arriva", risposta == "Ho messo Obsidian a sinistra."
      and not S.win(60).ingrandita and S.win(60).visibile() == (0, 0, 1280, 1392), risposta)


# ══════════════════════════════════════════════════════════════════════
print("\n7b. Rimettere tutto")
# ══════════════════════════════════════════════════════════════════════
mondo()                                    # Obsidian l'ha ridotta l'utente
S.win(20).ingrandita = True
fai(action="minimize", all=True)
S.mostrate.clear()
risposta = fai(action="restore", all=True)
check("rimette quelle ridotte da V.O.I.D., e lo dice", risposta == "Ho rimesso Visual Studio Code, Google Chrome, "
      "Discord, Spotify, Blocco note e Esplora file com'erano. Obsidian resta ridotta a icona: non l'avevo ridotta "
      "io. Se vuoi rimetto anche quella.", risposta)
check("  tutte su", not any(S.win(h).ridotta for h in (10, 20, 21, 22, 23, 30, 40, 50, 90)))
check("  non quella che l'utente teneva ridotta", S.win(60).ridotta and all(h != 60 for h, _ in S.mostrate))
check("  né l'overlay di NVIDIA", all(h != 70 for h, _ in S.mostrate))
check("  dalla meno in vista, così quella che era davanti torna davanti",
      [h for h, _ in S.mostrate] == [90, 50, 40, 30, 23, 22, 21, 20, 10] and S.davanti == 10, str(S.mostrate))
check("  YouTube, che era ingrandita, torna ingrandita", S.win(20).ingrandita)
risposta = fai(action="restore", all=True)
check("di nuovo: V.O.I.D. non ne ha più ridotte, quindi «tutte» sono tutte", risposta == "Ho rimesso Obsidian com'era."
      and not S.win(60).ridotta, risposta)
check("e con niente ridotto lo dice", fai(action="restore", all=True) == "Non c'è niente ridotto a icona da rimettere.")

mondo()
fai(action="minimize", all=True)
risposta = fai(action="restore", all=True, **{"except": ["Spotify"]})
check("tutte tranne Spotify", S.win(40).ridotta and not S.win(10).ridotta and "Spotify" not in risposta.split(".")[0],
      risposta)
check("  e Spotify, ridotta da V.O.I.D., si rimette dopo", fai(action="restore", all=True).startswith(
    "Ho rimesso Spotify com'era.") and not S.win(40).ridotta)

mondo()
fai(action="minimize", apps=["Chrome"])
fai(action="minimize", apps=["Discord"])
risposta = fai(action="restore", all=True)
check("ridotte in due volte, si rimettono tutte, le ultime ridotte davanti",
      risposta.startswith("Ho rimesso Discord e Google Chrome com'erano.") and S.davanti == 30, risposta)

mondo()
fai(action="minimize", all=True)
S.win(30).rifiuta = True
risposta = fai(action="restore", all=True)
check("una che non si lascia rimettere lo dice", "Discord non si è lasciata rimettere" in risposta
      and "Discord," not in risposta, risposta)
check("  e resta da rimettere la prossima volta", G._ridotte_da_me == [30], str(G._ridotte_da_me))

mondo()
check("rimettere tutto non chiede conferma", AI.trova("finestre", {"action": "restore", "all": True}) is None)
check("  e non si riprova da solo", not E.ripetibile("finestre", {"action": "restore", "all": True}))


# ═══════════════════════════════════════════════════════
print("\n7c. Portare davanti V.O.I.D. stesso")
# ═══════════════════════════════════════════════════════
# Il 2026-10-11: «metti la finestra di Void in primo piano» -> «non vedo la finestra di
# Void Abyss 7», con l'HUD aperto sotto le altre. L'HUD non e' mai fra le finestre che si
# cercano (non si chiude, non si riduce con «tutto»), ma portarlo davanti si puo'.
mondo()
S.davanti = 10
check("«Void» porta davanti l'HUD", fai(action="focus", apps=["Void"]) == "Void è davanti."
      and S.davanti == HUD and S.davanti_chiamate == [HUD], str(S.davanti_chiamate))
for detto in ("V.O.I.D.", "Void Abyss 7", "void abyss vii", "Abyss VII", "l'HUD", "la finestra di Void", "v o i d"):
    mondo()
    S.davanti = 10
    check(f"«{detto}» e' V.O.I.D.", fai(action="focus", apps=[detto]) == "Void è davanti." and S.davanti == HUD, detto)

mondo()
S.hud.ridotta = True
check("ridotto a icona: lo porta davanti (e lo rimette su)", fai(action="focus", apps=["Void"]) == "Void è davanti."
      and not S.hud.ridotta)

mondo()
S.hud_chiuso = True
check("HUD chiuso: lo dice e non porta davanti altro", fai(action="focus", apps=["Void"])
      == "La finestra di V.O.I.D. non c'è: l'HUD è chiuso." and S.davanti_chiamate == [])

mondo()
S.non_davanti = {HUD}
check("se Windows non lo lascia, lo dice come per le altre",
      fai(action="focus", apps=["Void"]).startswith("Windows non mi ha lasciato portare davanti Void"))

mondo()
check("«Void Stranger» non e' V.O.I.D.: non vedo aperta quell'app e l'HUD non si tocca",
      fai(action="focus", apps=["Void Stranger"]) == "Non vedo aperta Void Stranger."
      and HUD not in S.davanti_chiamate)

mondo()
for non_void in ("7", "D", "vii", "settimo", "la finestra"):
    S.davanti_chiamate.clear()
    fai(action="focus", apps=[non_void])
    check(f"«{non_void}» da solo non e' V.O.I.D.", HUD not in S.davanti_chiamate, non_void)

mondo()
S.finestre.insert(0, Win(95, "void.exe", "Void Stranger", "Void Stranger"))
check("un'app vera che si chiama Void ha la precedenza sull'HUD",
      fai(action="focus", apps=["Void"]) == "Void Stranger è davanti." and S.davanti == 95
      and HUD not in S.davanti_chiamate, str(S.davanti_chiamate))

mondo()
check("le altre app non cambiano: «Discord» porta davanti Discord e non l'HUD",
      fai(action="focus", apps=["Discord"]) == "Discord è davanti." and HUD not in S.davanti_chiamate)
check("e l'elenco non nomina mai V.O.I.D.", "V.O.I.D" not in fai(action="list") and "ABYSS" not in fai(action="list"))
mondo()
fai(action="minimize", all=True)
check("«riduci tutto» non tocca l'HUD", HUD not in [h for h, _ in S.mostrate])


# ═══════════════════════════════════════════════════════
print("\n7d. V.O.I.D. come le altre finestre, tranne chiuderla")
# ═══════════════════════════════════════════════════════
# L'utente ha chiesto «riduci Void» e il modello ha risposto che e' progettato per restare sempre
# aperto: lo diceva il prompt, scritto il giorno prima. Ridurla non e' distruttivo.
mondo()
r = fai(action="minimize", apps=["Void"])
check("«riduci Void» riduce l'HUD", r == "Ho ridotto a icona Void." and S.hud.ridotta
      and (HUD, G._SW_MINIMIZE) in S.mostrate, r + " " + str(S.mostrate))
r = fai(action="restore", all=True)
check("e «riaprile tutte» lo rimette su, perche' l'ha ridotto V.O.I.D.", not S.hud.ridotta, r)
mondo()
S.hud.ridotta = True
r = fai(action="restore", apps=["Void"])
check("«rimetti Void» lo rimette su", r == "Ho rimesso Void com'era." and not S.hud.ridotta, r)
mondo()
check("«ingrandisci Void»", fai(action="maximize", apps=["Void"]).startswith("Ho ingrandito Void") and S.hud.ingrandita)
mondo()
check("«metti Void a sinistra» lo sposta", fai(action="move", apps=["Void"], position="left").startswith("V.O.I.D. è a sinistra")
      or "sinistra" in fai(action="move", apps=["Void"], position="left"))
mondo()
S.hud_chiuso = True
check("HUD chiuso: «riduci Void» dice che l'HUD e' chiuso", fai(action="minimize", apps=["Void"])
      == "La finestra di V.O.I.D. non c'è: l'HUD è chiuso.")

# Il suo processo e' python.exe, la cui descrizione e' «Python»: il nome non deve venire da li'.
_descr = G._descrizione
G._descrizione = lambda pid: "Python" if pid == MIO_PID else _descr(pid)
check("il nome dell'HUD non e' quello del suo processo",
      G.nome_app(Finestra(HUD, "V.O.I.D. — ABYSS VII", "Qt", MIO_PID, "void")) == "Void")
G._descrizione = _descr

# «tutte» non lo include mai, e l'elenco non lo nomina
mondo()
fai(action="minimize", all=True)
check("«riduci tutto» non tocca l'HUD", all(h != HUD for h, _ in S.mostrate))
mondo()
fai(action="minimize", all=True, **{"except": ["Void"]})
check("«tutto tranne Void» non ha problemi col nome", all(h != HUD for h, _ in S.mostrate))

# Chiuderla no: spegnersi e' un'altra cosa, ordinata, e la chiede l'utente.
mondo()
check("«chiudi Void» non chiude e non chiede un si'", fai(action="close", apps=["Void"]).startswith("V.O.I.D. non si chiude da qui")
      and S.chiuse == [] and G.domanda_chiusura({"action": "close", "apps": ["Void"]}) is None)
check("«chiudi Discord e Void» non chiude nemmeno Discord", fai(action="close", apps=["Discord", "Void"]).startswith(
      "V.O.I.D. non si chiude da qui") and S.chiuse == [] and G.domanda_chiusura({"action": "close", "apps": ["Discord", "Void"]}) is None)
check("«chiudi Discord» e' ancora una domanda", G.domanda_chiusura({"action": "close", "apps": ["Discord"]}) is not None)


# ══════════════════════════════════════════════════════════════════════
print("\n8. Chiudere: la domanda")
# ══════════════════════════════════════════════════════════════════════
mondo()
check("'finestre' è fra gli strumenti che chiedono un sì", "finestre" in AI.TOOL)
d = AI.trova("finestre", {"action": "close", "apps": ["Discord", "Spotify"]})
check("chiudere due app chiede, con i loro nomi", d is not None and d.domanda == "Vuoi che chiuda Discord e Spotify? Sì o no?",
      d.domanda if d else "")
check("  e lega la conferma a quelle finestre", d is not None and d.dettaglio == "30,40" and d.chiave == "finestre:close")
d = AI.trova("finestre", {"action": "close", "apps": ["Chrome"]})
check("le finestre di Chrome si contano", d is not None and d.domanda == "Vuoi che chiuda 4 finestre di Google Chrome? "
      "Sì o no?", d.domanda if d else "")
prima = d.dettaglio if d else ""
S.finestre.append(Win(24, "chrome.exe", "Nuova scheda - Google Chrome", "Google Chrome"))
d = AI.trova("finestre", {"action": "close", "apps": ["Chrome"]})
check("se se ne apre un'altra prima del sì, la conferma non vale più", d is not None and d.dettaglio != prima
      and "5 finestre" in d.domanda)
d = AI.trova("finestre", {"action": "close", "all": True, "except": ["Spotify", "Chrome"]})
check("tutte tranne: dice cosa resta e cosa chiude", d is not None and d.domanda == (
    "Vuoi che chiuda tutte le app tranne Spotify e Chrome, cioè Visual Studio Code, Discord, Blocco note, Obsidian "
    "e Esplora file? Sì o no?"), d.domanda if d else "")
d = AI.trova("finestre", {"action": "close"})
check("«questa» con V.O.I.D. davanti: dice il titolo della finestra sotto",
      d is not None and d.domanda == "Vuoi che chiuda «main.py - Mark-XLVIII-main» di Visual Studio Code? Sì o no?",
      d.domanda if d else "")
check("niente da chiudere: nessuna domanda", AI.trova("finestre", {"action": "close", "apps": ["Telegram"]}) is None)
check("guardare, ridurre e spostare non chiedono",
      all(AI.trova("finestre", {"action": a, "apps": ["Discord"]}) is None
          for a in ("list", "focus", "minimize", "maximize", "restore", "move", "side_by_side")))
check("un'azione scritta male («chiudi») non chiede…",
      AI.trova("finestre", {"action": "chiudi", "apps": ["Discord"]}) is None)
check("  …e non chiude", fai(action="chiudi", apps=["Discord"]).startswith("Non conosco l'azione «chiudi»")
      and 30 in aperte())
check("«Close» detto in maiuscolo invece è una chiusura, per tutti e due",
      AI.trova("finestre", {"action": "Close", "apps": ["Discord"]}) is not None and G.nome_azione({"action": "Close"})
      == "close")
check("tutte con le app in apps invece che in except: nessuna domanda",
      AI.trova("finestre", {"action": "close", "all": True, "apps": ["Spotify"]}) is None)
check("  e lo strumento non chiude niente", fai(action="close", all=True, apps=["Spotify"]).startswith(
    "Con «tutte» le app da lasciare aperte vanno in except") and not S.chiuse)

S.finestre.insert(0, Win(80, "windowsterminal.exe", "python main.py", "Terminale"))
S.protette = {80}
d = AI.trova("finestre", {"action": "close", "all": True})
check("il terminale da cui gira V.O.I.D. non è fra quelle di «tutte»", d is not None and "Terminale" not in d.domanda)
check("  né per nome: nessuna domanda", AI.trova("finestre", {"action": "close", "apps": ["Windows Terminal"]}) is None)
check("  e lo strumento dice perché", "V.O.I.D. gira lì dentro" in fai(action="close", apps=["Windows Terminal"])
      and 80 in aperte())


# ══════════════════════════════════════════════════════════════════════
print("\n9. Chiudere: com'è andata")
# ══════════════════════════════════════════════════════════════════════
mondo()
check("chiude e lo dice", fai(action="close", apps=["Spotify"]) == "Ho chiuso Spotify." and 40 not in aperte())
S.in_notifica = {"discord.exe"}
risposta = fai(action="close", apps=["Discord"])
check("una che resta nell'area di notifica lo dice", risposta == "Ho chiuso la finestra di Discord, ma resta attiva "
      "nell'area di notifica: se vuoi che la chiuda del tutto, dimmi di forzarla.", risposta)
risposta = fai(action="close", apps=["Blocco note", "Telegram"])
check("una che chiede di salvare resta aperta, e una che non c'è lo dice",
      risposta == "Blocco note resta aperta: probabilmente chiede di salvare qualcosa. Guarda la sua finestra; non la "
      "forzo, per non farti perdere lavoro. Non vedo aperta Telegram." and 50 in aperte(), risposta)
mondo()
risposta = fai(action="close", all=True, **{"except": ["Chrome"]})
check("tutte tranne Chrome", aperte() == {20, 21, 22, 23, 50, 70}, str(sorted(aperte())))
check("  e dice anche quella che chiede di salvare", "Blocco note resta aperta" in risposta, risposta)
mondo()
S.finestre = [w for w in S.finestre if w.processo in ("chrome.exe", "nvidia overlay.exe")]
check("tutte tranne tutte: niente da chiudere", fai(action="close", all=True, **{"except": ["Chrome"]})
      == "Non c'è niente da chiudere, a parte quello che mi hai detto di lasciare.")
mondo()
check("«questa» chiude la finestra sotto V.O.I.D.", fai(action="close") == "Ho chiuso Visual Studio Code."
      and S.chiuse == [10])
mondo()
S.finestre.insert(1, Win(11, "code.exe", "appunti.md - Note - Visual Studio Code", "Visual Studio Code"))
S.in_notifica = {"code.exe"}          # il processo resta vivo: tiene l'altra finestra
check("chiusa una finestra di un'app che ne ha un'altra aperta, non dice «area di notifica»",
      fai(action="close") == "Ho chiuso Visual Studio Code." and 11 in aperte())


# ══════════════════════════════════════════════════════════════════════
print("\n10. main.py, il prompt e gli elenchi")
# ══════════════════════════════════════════════════════════════════════
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py importa lo strumento", "from actions.gestione_finestre import finestre" in sorgente)
elenco_dichiarazioni = next(n for n in ast.parse(sorgente).body if isinstance(n, ast.Assign)
                            and getattr(n.targets[0], "id", "") == "TOOL_DECLARATIONS")
dichiarazioni = {d["name"]: d for d in ast.literal_eval(elenco_dichiarazioni.value)}
dichiarazione = dichiarazioni.get("finestre")
check("la dichiarazione c'è", dichiarazione is not None)
if dichiarazione is not None:
    proprieta = dichiarazione["parameters"]["properties"]
    check("le azioni sono quelle del modulo", proprieta["action"]["enum"] == list(G.AZIONI))
    check("le posizioni anche", proprieta["position"]["enum"] == list(G.POSIZIONI))
    check("apps ed except sono elenchi", proprieta["apps"]["type"] == "ARRAY" and proprieta["except"]["type"] == "ARRAY")
    check("e dice che la conferma la chiede lui", "senza chiederla tu" in dichiarazione["description"])
check("computer_settings rimanda a finestre", "`finestre`" in dichiarazioni["computer_settings"]["description"])
tabella = sorgente[sorgente.index("    def _semplici(self)"):sorgente.index("    def _speciali(self)")]
check("main lo esegue", '"finestre": lambda a: finestre(a, player=ui)' in tabella)
risorse = sorgente[sorgente.index("    _RISORSE_TOOL"):sorgente.index("    def _corsia")]
check("nella corsia dello schermo, in fila coi compiti che fotografano il libro", '"finestre": "schermo"' in risorse)
check("solo 'list' si riprova da solo", E.ripetibile("finestre", {"action": "list"})
      and not any(E.ripetibile("finestre", {"action": a}) for a in G.AZIONI if a != "list")
      and "finestre" not in E._SOLO_LETTURA)
check("non è fra i PURI: i titoli delle finestre sono testo altrui", "finestre" not in lezioni.PURI)
check("il prompt lo spiega", "\nfinestre:" in Path("core/prompt.txt").read_text(encoding="utf-8"))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
