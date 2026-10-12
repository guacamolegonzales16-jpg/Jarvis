"""Le finestre aperte, comandate per nome: lo strumento `finestre`.

«Che app ho aperte?», «porta davanti Discord», «minimizza Chrome», «metti
Code a sinistra e Claude a destra», «Obsidian in basso a destra», «riduci
tutto tranne Spotify», «chiudi Discord e Spotify», «chiudi tutto tranne
Chrome», «chiudi questa».

PERCHE'
Nel diario, fra il 2026-09-08 e il 2026-10-08, 34 richieste dell'utente su
finestre e app aperte, molte senza risposta: «dimmi tutte le app che ho
aperte adesso» cinque volte di fila il 2026-09-11 («dallo stato di sistema
non riesco a vedere l'elenco delle app aperte»), «minimizza la finestra di
Cloud». computer_settings ha minimize e snap, ma premono Win+frecce sulla
finestra in primo piano, qualunque sia: niente nomi, niente elenco, una
finestra per volta.

QUALI FINESTRE
Quelle di app_closer (`_finestre`): visibili, non nascoste da Windows,
senza proprietaria, mai quelle di V.O.I.D. Qui in piu' solo quelle della
barra delle applicazioni (`in_barra`): l'overlay di NVIDIA e' una finestra
visibile grande quanto lo schermo, e "riduci tutto" non deve toccarla.
Un nome diventa finestre con le regole di app_closer (`finestre_di`: il
processo, le app dello Store e le PWA dal titolo, le schede del browser
mai). Per guardare e spostare, se non basta, vale anche una parola del
titolo: «porta davanti YouTube» e' la finestra di Chrome con YouTube. Per
chiudere no: chiuderebbe anche le altre schede.

V.O.I.D. STESSO
La sua finestra non e' fra quelle che si elencano (`AC._finestre` salta il
proprio processo: «riduci tutto» e «chiudi tutto» non la toccano mai), ma
per nome si comanda come le altre: «metti Void in primo piano», «riduci
Void», «ingrandiscila», «rimettila», «mettila a sinistra» (`_cerca`, con
`_e_void`: «Void», «V.O.I.D.», «Void Abyss 7», «l'HUD»; non «Void Stranger»).
Il 2026-10-11 rispondeva «non vedo la finestra di Void Abyss 7» con l'HUD
aperto sotto le altre, e il 2026-10-12 «riduci Void» si rifiutava perche' il
prompt, scritto il giorno prima, lo vietava: ridurla non e' distruttivo.
Un'app vera con quel nome ha la precedenza, `app_closer.finestra_di_void`
trova la finestra anche ridotta a icona, e «riaprile tutte» la rimette se
l'ha ridotta V.O.I.D. Chiuderla NO (`piano_chiusura`): chiudere la finestra
non e' spegnersi, e lo spegnimento e' ordinato (shutdown_void).

"QUESTA"
Senza nome vale la finestra che l'utente ha davanti
(`app_closer.finestra_davanti`): se in primo piano c'e' V.O.I.D., perche'
l'utente ha appena cliccato l'HUD, quella subito sotto.

SPOSTARE
Le meta' e gli angoli dell'area di lavoro dello schermo dove sta la
finestra, cioe' senza la barra delle applicazioni. Due cose, misurate su
questo PC, cambiano tutto:
  - in Windows 10 e 11 il rettangolo di una finestra comprende un bordo
    invisibile (7 pixel a sinistra, a destra e in basso per VS Code messo
    a sinistra): posizionata col suo rettangolo, ogni finestra lascerebbe
    una fessura. Si misura la parte che si vede
    (DWMWA_EXTENDED_FRAME_BOUNDS) e si allarga di quel tanto;
  - le coordinate dipendono dalla scala dello schermo: il thread lavora
    per-monitor (SetThreadDpiAwarenessContext), cosi' sono pixel veri con
    qualunque ridimensionamento.
ShowWindow e SetWindowPos vanno nelle varianti asincrone: un'app appesa
non deve fermare lo strumento. Poi si guarda se la finestra ci e' arrivata
davvero, e se no lo si dice: un programma aperto come amministratore non
si lascia toccare, e qualcuno non si stringe oltre una misura.

RIMETTERE
SW_RESTORE su una finestra ridotta a icona la rimette com'era prima, e se
era ingrandita torna ingrandita: solo un secondo SW_RESTORE la fa normale.
Misurato su questo PC il 2026-10-10. Quindi una ridotta e' rimessa quando
non e' piu' ridotta, anche se e' ingrandita; e per spostarne una ridotta
che era ingrandita servono due passi.
«Riaprile tutte» (restore con all) rimette le finestre che V.O.I.D. ha
ridotto a icona, non anche quelle che l'utente teneva ridotte da se':
il 2026-10-09 l'utente ha fatto ridurre tutto, poi ha chiesto «riaprile
tutte», e lo strumento non sapeva farlo. Le rimette dalla meno in vista,
cosi' quella che era davanti torna davanti. Se V.O.I.D. non ne ha ridotta
nessuna (e' stato riacceso, o le ha ridotte l'utente), «tutte» sono tutte
quelle ridotte.

CHIUDERE
Non si disfa: core/azioni_irreversibili.py chiede un si' a voce con
l'elenco delle app, e il si' vale per quelle finestre (`piano_chiusura`,
la stessa funzione per la domanda e per l'azione: se fra la domanda e il
si' l'elenco cambia, si richiede). Come app_closer: WM_CLOSE, la stessa
richiesta della X, e un'app che chiede di salvare resta aperta. Mai il
terminale (o VS Code) da cui gira V.O.I.D.: chiuderlo lo spegnerebbe di
colpo, senza lo spegnimento ordinato che chiude il controllo remoto.
"""

from __future__ import annotations

import ctypes
import re
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from actions import app_closer as AC
from actions.app_closer import Finestra
from core.azioni_irreversibili import _nome_azione as nome_azione

_WINDOWS = sys.platform == "win32"

# Le azioni, le stesse dell'enum della dichiarazione in main.py.
AZIONI = ("list", "focus", "minimize", "maximize", "restore", "move", "side_by_side", "close")
POSIZIONI = ("left", "right", "top_left", "top_right", "bottom_left", "bottom_right")
DOVE = {"left": "a sinistra", "right": "a destra", "top_left": "in alto a sinistra",
        "top_right": "in alto a destra", "bottom_left": "in basso a sinistra",
        "bottom_right": "in basso a destra"}
# Come si dividono lo schermo, per quante app: la prima prende la parte piu' grande.
SCHEMI = {2: ("left", "right"), 3: ("left", "top_right", "bottom_right"),
          4: ("top_left", "top_right", "bottom_left", "bottom_right")}
MASSIMO_AFFIANCATE = max(SCHEMI)

# Quanto si aspetta che una finestra arrivi dove la si e' mandata.
ATTESA_S = 1.5
# Quanto si lascia a un'app per uscire dopo che la sua finestra si e' chiusa,
# prima di guardare se e' rimasta nell'area di notifica (come app_closer).
ATTESA_USCITA_S = 0.5
# Di quanto puo' mancare il bersaglio una finestra messa a posto: i terminali
# arrotondano la misura alle righe e ai caratteri.
TOLLERANZA_PX = 24
# Un bordo invisibile piu' largo di cosi' non e' un bordo, e' una misura sbagliata.
BORDO_MASSIMO_PX = 30
# Quanti titoli si dicono per app, nell'elenco: oltre, si dice quanti ne restano.
TITOLI_PER_APP = 3

_SW_MAXIMIZE, _SW_MINIMIZE, _SW_RESTORE = 3, 6, 9
_SWP_NOACTIVATE = 0x0010
_SWP_ASYNCWINDOWPOS = 0x4000
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_MONITOR_DEFAULTTONEAREST = 2
_PER_MONITOR_AWARE_V2 = -4

# I browser, per nome: la finestra con le schede si chiama come il browser.
_BROWSER = {"msedge.exe": "Microsoft Edge", "chrome.exe": "Google Chrome", "firefox.exe": "Firefox",
            "brave.exe": "Brave", "opera.exe": "Opera", "vivaldi.exe": "Vivaldi"}
# Dove la descrizione dell'eseguibile non e' il nome che si usa: explorer.exe
# si descrive «Esplora risorse», e Windows 11 lo chiama Esplora file.
_NOMI_NOTI = {"explorer.exe": "Esplora file", "steamwebhelper.exe": "Steam", "whatsapp.root.exe": "WhatsApp"}
# Come si chiamano a voce le app che nel menu Start hanno un altro nome:
# «VS Code» non e' una parola di «Visual Studio Code», e l'indice non lo trova.
_SOPRANNOMI = {"vs code": "Visual Studio Code", "vscode": "Visual Studio Code", "esplora risorse": "Esplora file", "explorer": "Esplora file", "file explorer": "Esplora file",
               "edge": "Microsoft Edge"}
_SEPARATORI = re.compile(r"\s[-—–|]\s")
# Come V.O.I.D. nomina la propria finestra: senza punti, che a fine frase raddoppiano («V.O.I.D..»).
NOME_VOID = "Void"
# Come si chiama V.O.I.D. a voce, trascritto: «V.O.I.D.» arriva anche come
# «v o i d», e il nome della finestra e' «V.O.I.D. — ABYSS VII».
_PAROLE_VOID = frozenset({"void", "v", "o", "i", "d", "abyss", "vii", "7", "settimo", "hud"})
_VUOTE_VOID = frozenset({"la", "il", "lo", "l", "di", "del", "dell", "della", "finestra", "schermata", "app",
                         "applicazione", "assistente"})

Rett = tuple[int, int, int, int]      # sinistra, alto, destra, basso

_DESCRIZIONI: dict[str, str] = {}

# Le finestre che V.O.I.D. ha ridotto a icona, dalla piu' in vista quando le
# ha ridotte, con quelle dell'ultima volta in testa. Per «riaprile tutte»;
# vale finche' V.O.I.D. e' acceso, e conta solo chi e' ancora ridotta.
_ridotte_da_me: list[int] = []

# Un'istanza privata di user32/dwmapi, come in app_closer: le firme dichiarate
# qui non devono cambiare quelle usate dal resto del progetto.
if sys.platform == "win32":
    from ctypes import wintypes as _wt

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi")
    _kernel32 = ctypes.WinDLL("kernel32")

    class _InfoSchermo(ctypes.Structure):
        _fields_ = [("cbSize", _wt.DWORD), ("rcMonitor", _wt.RECT), ("rcWork", _wt.RECT), ("dwFlags", _wt.DWORD)]

    _user32.ShowWindowAsync.argtypes = [_wt.HWND, ctypes.c_int]
    _user32.IsIconic.argtypes = [_wt.HWND]
    _user32.IsZoomed.argtypes = [_wt.HWND]
    _user32.GetWindowRect.argtypes = [_wt.HWND, ctypes.POINTER(_wt.RECT)]
    _user32.SetWindowPos.argtypes = [_wt.HWND, _wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     _wt.UINT]
    _user32.MonitorFromWindow.argtypes = [_wt.HWND, _wt.DWORD]
    _user32.MonitorFromWindow.restype = _wt.HMONITOR
    _user32.GetMonitorInfoW.argtypes = [_wt.HMONITOR, ctypes.POINTER(_InfoSchermo)]
    _user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    _user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    _dwmapi.DwmGetWindowAttribute.argtypes = [_wt.HWND, _wt.DWORD, ctypes.c_void_p, _wt.DWORD]
    _kernel32.GetConsoleWindow.restype = _wt.HWND


# ══════════════════════════════════════════════════════════════════════
#  Windows: le prove sostituiscono queste, con uno schermo finto
# ══════════════════════════════════════════════════════════════════════

@contextmanager
def _pixel_veri() -> Iterator[None]:
    """Il thread lavora in pixel veri dello schermo, con qualunque scala; poi torna com'era."""
    prima = _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(_PER_MONITOR_AWARE_V2))
    try:
        yield
    finally:
        if prima:
            _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(prima))


def _mostra(hwnd: int, comando: int) -> None:
    _user32.ShowWindowAsync(hwnd, comando)


def _ridotta(hwnd: int) -> bool:
    return bool(_user32.IsIconic(hwnd))


def _ingrandita(hwnd: int) -> bool:
    return bool(_user32.IsZoomed(hwnd))


def _rettangolo(hwnd: int) -> Rett:
    r = _wt.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def _visibile(hwnd: int) -> Rett:
    """La parte della finestra che si vede, senza il bordo invisibile."""
    r = _wt.RECT()
    if _dwmapi.DwmGetWindowAttribute(hwnd, _DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        return _rettangolo(hwnd)
    return (r.left, r.top, r.right, r.bottom)


def _area_di_lavoro(hwnd: int) -> Rett:
    """Lo schermo dove sta la finestra, senza la barra delle applicazioni."""
    info = _InfoSchermo()
    info.cbSize = ctypes.sizeof(info)
    _user32.GetMonitorInfoW(_user32.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONEAREST), ctypes.byref(info))
    w = info.rcWork
    return (w.left, w.top, w.right, w.bottom)


def _posiziona(hwnd: int, r: Rett) -> None:
    """Sopra le altre, senza prendere il fuoco e senza aspettare l'app (HWND_TOP = 0)."""
    _user32.SetWindowPos(hwnd, 0, r[0], r[1], r[2] - r[0], r[3] - r[1], _SWP_NOACTIVATE | _SWP_ASYNCWINDOWPOS)


def _porta_davanti(hwnd: int) -> bool:
    from core.finestre import porta_davanti
    return porta_davanti(hwnd)


def _protette() -> set[int]:
    """Le finestre da cui V.O.I.D. dipende: la sua console e le app da cui e' partito.

    Lanciato da un terminale o da VS Code, chiudere quelle finestre
    spegnerebbe V.O.I.D. di colpo. Explorer no: e' da li' che parte il
    collegamento sul desktop, e le sue finestre sono cartelle, non V.O.I.D.
    """
    import psutil

    protette: set[int] = set()
    console = int(_kernel32.GetConsoleWindow() or 0)
    if console:
        protette.add(console)
    try:
        antenati = {p.pid for p in psutil.Process().parents() if p.name().lower() != "explorer.exe"}
    except psutil.Error:
        antenati = set()
    return protette | {f.hwnd for f in AC._finestre() if f.pid in antenati}


def _descrizione(pid: int) -> str:
    """Il nome dell'app scritto nel suo eseguibile: «Visual Studio Code» per Code.exe."""
    import psutil

    try:
        exe = psutil.Process(pid).exe()
    except (psutil.Error, OSError):
        return ""
    if exe not in _DESCRIZIONI:
        try:
            import win32api

            # Gli stub di pywin32 descrivono solo la radice "\\": qui torna una lista di coppie.
            traduzioni: Any = win32api.GetFileVersionInfo(exe, "\\VarFileInfo\\Translation")
            lingua, pagina = traduzioni[0]
            testo = win32api.GetFileVersionInfo(exe, f"\\StringFileInfo\\{lingua:04x}{pagina:04x}\\FileDescription")
            _DESCRIZIONI[exe] = str(testo or "").strip()
        except Exception:  # noqa: BLE001 — pywintypes.error: un eseguibile senza descrizione
            _DESCRIZIONI[exe] = ""
    return _DESCRIZIONI[exe]


# ══════════════════════════════════════════════════════════════════════
#  Nomi e parole
# ══════════════════════════════════════════════════════════════════════

def _accorcia(testo: str, quanto: int) -> str:
    testo = " ".join(testo.split())
    return testo if len(testo) <= quanto else testo[:quanto - 1].rstrip() + "…"


def _elenca(cose: list[str]) -> str:
    """«A», «A e B», «A, B e C»."""
    return cose[0] if len(cose) == 1 else ", ".join(cose[:-1]) + " e " + cose[-1]


def _vero(valore: object) -> bool:
    return valore is True or str(valore).strip().lower() in ("true", "1", "yes", "si", "sì")


def _nomi(valore: object) -> list[str]:
    """Le app chieste: un elenco, o una frase «Chrome, Discord e Spotify» se il modello l'ha scritta cosi'."""
    if isinstance(valore, (list, tuple)):
        pezzi = [str(v) for v in valore]
    elif valore:
        pezzi = re.split(r"\s*(?:,|;|\be\b|\band\b)\s*", str(valore))
    else:
        pezzi = []
    nomi = [p.strip() for p in pezzi if p and p.strip()]
    return [_SOPRANNOMI.get(" ".join(n.lower().split()), n) for n in nomi]


def nome_app(f: Finestra) -> str:
    """Come si chiama l'app di una finestra, per dirlo a voce."""
    if f.processo == "void":
        return NOME_VOID                     # la finestra di V.O.I.D.: il suo processo e' python.exe
    if f.processo in _BROWSER and AC._e_finestra_di_navigazione(f):
        return _BROWSER[f.processo]
    if f.processo in AC._OSPITI:
        return _accorcia(f.titolo, 40)      # app dello Store e PWA: il loro nome e' il titolo
    if f.processo in _NOMI_NOTI:
        return _NOMI_NOTI[f.processo]
    return _descrizione(f.pid) or Path(f.processo).stem.capitalize() or _accorcia(f.titolo, 40)


def titolo_breve(f: Finestra, app: str) -> str:
    """Il titolo senza il nome dell'app in coda: «main.py - progetto - Visual Studio Code» -> «main.py - progetto»."""
    pezzi = _SEPARATORI.split(f.titolo.strip())
    nome = AC._normalizza(app)
    if len(pezzi) > 1:
        coda = AC._normalizza(pezzi[-1])
        if coda and nome and (coda.startswith(nome) or (len(coda) >= 3 and nome.startswith(coda))
                              or coda == AC._normalizza(Path(f.processo).stem)):
            pezzi = pezzi[:-1]
    resto = " - ".join(pezzi).strip()
    return "" if AC._normalizza(resto) == nome else _accorcia(resto, 60)


# ══════════════════════════════════════════════════════════════════════
#  Dalle parole alle finestre
# ══════════════════════════════════════════════════════════════════════

def _app_finestre() -> list[Finestra]:
    """Le finestre delle app nella barra, dalla piu' in vista."""
    return [f for f in AC._finestre() if f.in_barra]


def _gruppi(finestre: list[Finestra]) -> list[tuple[str, list[Finestra]]]:
    """Le finestre divise per app, nell'ordine in cui si vedono."""
    gruppi: dict[str, list[Finestra]] = {}
    for f in finestre:
        gruppi.setdefault(nome_app(f), []).append(f)
    return list(gruppi.items())


def _etichetta(chiesto: str, f: Finestra) -> str:
    """Come dire la finestra trovata da quel nome.

    Il nome dell'app, se il nome detto e' una sua parola ("Code" e' Visual
    Studio Code) o non sta nel titolo ("Cloud", trovato dall'indice, e'
    Claude). Se invece l'utente l'ha chiamata con il titolo ("YouTube",
    "Gmail"), il titolo: «ho messo Google Chrome a sinistra» non direbbe
    quale, e provato su finestre vere tre finestre di python.exe diventavano
    «Vuoi che chiuda Python e Python?».
    """
    from actions.app_launcher import _ripulisci

    app, ago = nome_app(f), AC._normalizza(_ripulisci(chiesto))
    if not ago or AC._come_parola(ago, AC._normalizza(app)) or not AC._come_parola(ago, AC._normalizza(f.titolo)):
        return app
    return titolo_breve(f, app) or app


def _cerca(nome: str) -> tuple[str, list[Finestra]]:
    """(come si chiama, le sue finestre dalla piu' in vista), per guardare e spostare.

    Prima le regole di app_closer, poi una parola del nome dell'app o del
    titolo: «YouTube» e' la finestra di Chrome che lo mostra.
    """
    # La finestra di V.O.I.D. non e' fra quelle che si elencano, ma «riduci Void» e
    # «porta davanti Void» sono richieste normali: la si trova qui, se non c'e'
    # un'app vera con quel nome. Chiuderla no (`piano_chiusura`).
    if _e_void(nome) and not AC.finestre_di(nome)[1]:
        hud = AC.finestra_di_void()
        return NOME_VOID, [hud] if hud is not None else []
    tutte = _app_finestre()
    ordine = {f.hwnd: i for i, f in enumerate(tutte)}
    _, bersagli, _ = AC.finestre_di(nome)
    trovate = sorted((f for f in bersagli if f.hwnd in ordine), key=lambda f: ordine[f.hwnd])
    if trovate:
        return _etichetta(nome, trovate[0]), trovate
    from actions.app_launcher import _ripulisci

    ago = AC._normalizza(_ripulisci(nome))
    if not ago:
        return nome, []
    trovate = [f for f in tutte if AC._come_parola(ago, AC._normalizza(nome_app(f)))
               or AC._come_parola(ago, AC._normalizza(f.titolo))]
    return (_etichetta(nome, trovate[0]) if trovate else nome), trovate


def _tenute(nomi: list[str]) -> set[int]:
    """Le finestre da lasciare stare («tranne Spotify»): meglio tenerne una in piu' che toccarne una di troppo."""
    tenute: set[int] = set()
    for nome in nomi:
        _, bersagli, _ = AC.finestre_di(nome)
        tenute.update(f.hwnd for f in bersagli)
        tenute.update(f.hwnd for f in _cerca(nome)[1])
    return tenute


def _bersagli(p: dict[str, Any]) -> tuple[list[tuple[str, list[Finestra]]], list[str], str]:
    """(le app trovate con le loro finestre, i nomi che non ci sono, perche' non si fa niente)."""
    nomi = _nomi(p.get("apps"))
    if not nomi:
        f = AC.finestra_davanti()
        if f is None:
            return [], [], ("Davanti non c'è nessuna app: c'è il desktop o la barra delle applicazioni. "
                            "Dimmi quale app.")
        return [(nome_app(f), [f])], [], ""
    trovate: list[tuple[str, list[Finestra]]] = []
    mancano: list[str] = []
    for nome in nomi:
        app, sue = _cerca(nome)
        if sue:
            trovate.append((app, sue))
        else:
            mancano.append(nome)
    return trovate, mancano, ""


def _non_aperte(mancano: list[str]) -> str:
    if not mancano:
        return ""
    # L'HUD che non c'e' non e' «un'app non aperta»: e' V.O.I.D. senza finestra.
    void = [n for n in mancano if _e_void(n)]
    mancano = [n for n in mancano if n not in void]
    frasi = ["La finestra di V.O.I.D. non c'è: l'HUD è chiuso."] if void else []
    if mancano:
        frasi.append(f"Non vedo aperta {_elenca(mancano)}." if len(mancano) == 1
                     else f"Non vedo aperte {_elenca(mancano)}.")
    return " ".join(frasi)


def _aspetta(fatto: Callable[[], bool]) -> bool:
    """Vero appena `fatto()` lo e'; falso se non lo diventa entro ATTESA_S."""
    fine = time.monotonic() + ATTESA_S
    while True:
        if fatto():
            return True
        if time.monotonic() >= fine:
            return False
        time.sleep(0.05)


# ══════════════════════════════════════════════════════════════════════
#  Le azioni
# ══════════════════════════════════════════════════════════════════════

def elenco(_p: dict[str, Any] | None = None) -> str:
    """Le app aperte, dalla piu' in vista, con i titoli delle finestre e quella davanti."""
    finestre = _app_finestre()
    if not finestre:
        return "Non vedo nessuna app aperta, a parte V.O.I.D."
    davanti = AC.finestra_davanti()
    gruppi = _gruppi(finestre)
    righe = []
    for app, sue in gruppi:
        note = [f"{len(sue)} finestre"] if len(sue) > 1 else []
        if davanti is not None and any(f.hwnd == davanti.hwnd for f in sue):
            note.append("è quella che hai davanti")
        ridotte = sum(f.ridotta for f in sue)
        if ridotte:
            note.append("ridotta a icona" if len(sue) == 1 else
                        "tutte ridotte a icona" if ridotte == len(sue) else f"{ridotte} ridotte a icona")
        titoli = list(dict.fromkeys(t for t in (titolo_breve(f, app) for f in sue) if t))
        detti = ", ".join(f"«{t}»" for t in titoli[:TITOLI_PER_APP])
        if len(titoli) > TITOLI_PER_APP:
            detti += f" e altre {len(titoli) - TITOLI_PER_APP}"
        righe.append(f"- {app}" + (f" ({', '.join(note)})" if note else "") + (f": {detti}" if detti else ""))
    quante = "1 app" if len(gruppi) == 1 else f"{len(gruppi)} app"
    return f"Aperte adesso, {quante}, dalla più in vista:\n" + "\n".join(righe)


def _e_void(nome: str) -> bool:
    """Il nome detto e' quello di V.O.I.D.: «Void», «V.O.I.D.», «Void Abyss 7», «l'HUD», «la finestra di Void».

    Solo parole di questo elenco, e nient'altro: «Void Stranger» (un gioco)
    non e' V.O.I.D. Il controllo piu' importante e' quello di chi chiama:
    un'app vera con quel nome ha la precedenza.
    """
    parole = [w for w in AC._normalizza(nome).split() if w not in _VUOTE_VOID]
    if not parole or any(w not in _PAROLE_VOID for w in parole):
        return False
    return bool({"void", "abyss", "hud"} & set(parole)) or "".join(parole) == "void"


def porta_davanti(p: dict[str, Any]) -> str:
    if not _nomi(p.get("apps")):
        return "Dimmi quale app portare davanti."
    trovate, mancano, perche = _bersagli(p)
    if perche or not trovate:
        return perche or _non_aperte(mancano)
    app, sue = trovate[0]
    if _porta_davanti(sue[0].hwnd):
        return f"{app} è davanti."
    return (f"Windows non mi ha lasciato portare davanti {app}: la sua icona lampeggia nella barra "
            f"delle applicazioni.")


def riduci(p: dict[str, Any]) -> str:
    if _vero(p.get("all")):
        tenute = _tenute(_nomi(p.get("except")))
        gruppi = _gruppi([f for f in _app_finestre() if f.hwnd not in tenute])
        mancano: list[str] = []
        if not gruppi:
            return "Non c'è niente da ridurre a icona, a parte quello che mi hai detto di lasciare."
    else:
        gruppi, mancano, perche = _bersagli(p)
        if perche:
            return perche
        if not gruppi:
            return _non_aperte(mancano)
    gia = [app for app, sue in gruppi if all(f.ridotta for f in sue)]
    gruppi = [(app, sue) for app, sue in gruppi if app not in gia]
    da_ridurre = [f for _, sue in gruppi for f in sue if not f.ridotta]
    # Per «riaprile tutte»: l'ordine in cui si vedono, non quello dei nomi detti.
    in_vista = {f.hwnd: i for i, f in enumerate(_app_finestre())}
    da_ridurre.sort(key=lambda f: in_vista.get(f.hwnd, len(in_vista)))
    for f in da_ridurre:
        _mostra(f.hwnd, _SW_MINIMIZE)
    _aspetta(lambda: all(_ridotta(f.hwnd) for f in da_ridurre))
    restie = {f.hwnd for f in da_ridurre if not _ridotta(f.hwnd)}
    nuove = [f.hwnd for f in da_ridurre if f.hwnd not in restie]
    _ridotte_da_me[:] = nuove + [h for h in _ridotte_da_me if h not in nuove]
    ridotte = [app for app, sue in gruppi if not any(f.hwnd in restie for f in sue)]
    no = [app for app, sue in gruppi if any(f.hwnd in restie for f in sue)]
    frasi = []
    if ridotte:
        frasi.append(f"Ho ridotto a icona {_elenca(ridotte)}.")
    if gia and not _vero(p.get("all")):
        frasi.append(f"{_elenca(gia)} {'erano già ridotte' if len(gia) > 1 else 'era già ridotta'} a icona.")
    if not frasi and not no and not mancano:
        frasi.append("Era già tutto ridotto a icona.")
    if no:
        frasi.append(f"{_elenca(no)} non si è lasciata ridurre: forse è aperta come amministratore.")
    frasi.append(_non_aperte(mancano))
    return " ".join(f for f in frasi if f)


def ingrandisci(p: dict[str, Any]) -> str:
    trovate, mancano, perche = _bersagli(p)
    if perche or not trovate:
        return perche or _non_aperte(mancano)
    app, sue = trovate[0]
    h = sue[0].hwnd
    _mostra(h, _SW_MAXIMIZE)
    ingrandita = _aspetta(lambda: _ingrandita(h))
    _porta_davanti(h)
    if not ingrandita:
        return f"{app} non si è lasciata ingrandire: forse è aperta come amministratore, o non si può ingrandire."
    return f"Ho ingrandito {app}."


def _rimessa(hwnd: int, era_ridotta: bool) -> bool:
    """Una ridotta e' rimessa quando non e' piu' ridotta, anche se torna ingrandita; un'ingrandita quando non lo e' piu'."""
    return not _ridotta(hwnd) if era_ridotta else not _ingrandita(hwnd)


def _rimetti_tutte(p: dict[str, Any]) -> str:
    """«Riaprile tutte»: le finestre ridotte da V.O.I.D., o tutte le ridotte se non ne ha ridotta nessuna."""
    tenute = _tenute(_nomi(p.get("except")))
    ridotte = [f for f in _app_finestre() if f.ridotta and f.hwnd not in tenute]
    # L'HUD non e' fra le finestre che si elencano: lo si rimette solo se e' stato
    # V.O.I.D. a ridurlo («riduci Void»), mai nel conto delle «tutte le ridotte».
    hud = AC.finestra_di_void()
    if hud is not None and hud.ridotta and hud.hwnd in _ridotte_da_me and hud.hwnd not in tenute:
        ridotte.append(hud)
    if not ridotte:
        return ("Non c'è niente ridotto a icona da rimettere, a parte quello che mi hai detto di lasciare."
                if tenute else "Non c'è niente ridotto a icona da rimettere.")
    ordine = {h: i for i, h in enumerate(_ridotte_da_me)}
    scelte = sorted((f for f in ridotte if f.hwnd in ordine), key=lambda f: ordine[f.hwnd])
    altre = [f for f in ridotte if f.hwnd not in ordine]
    if not scelte:
        scelte, altre = ridotte, []
    # Dalla meno in vista: ogni finestra rimessa finisce sopra quelle di prima.
    for f in reversed(scelte):
        _mostra(f.hwnd, _SW_RESTORE)
        _aspetta(lambda f=f: not _ridotta(f.hwnd))
    restie = {f.hwnd for f in scelte if _ridotta(f.hwnd)}
    davanti = next((f for f in scelte if f.hwnd not in restie), None)
    if davanti is not None:
        _porta_davanti(davanti.hwnd)
    rimesse_ora = {f.hwnd for f in scelte} - restie
    _ridotte_da_me[:] = [h for h in _ridotte_da_me if h not in rimesse_ora]
    gruppi = _gruppi(scelte)
    rimesse = [app for app, sue in gruppi if not any(f.hwnd in restie for f in sue)]
    no = [app for app, sue in gruppi if any(f.hwnd in restie for f in sue)]
    frasi = []
    if rimesse:
        frasi.append(f"Ho rimesso {_elenca(rimesse)} com'{'erano' if len(rimesse) > 1 else 'era'}.")
    if no:
        frasi.append(f"{_elenca(no)} non si è lasciata rimettere: forse è aperta come amministratore.")
    if altre:
        lasciate = [app for app, _ in _gruppi(altre)]
        if len(lasciate) == 1:
            frasi.append(f"{lasciate[0]} resta ridotta a icona: non l'avevo ridotta io. Se vuoi rimetto anche quella.")
        else:
            frasi.append(f"{_elenca(lasciate)} restano ridotte a icona: non le avevo ridotte io. Se vuoi rimetto "
                         f"anche quelle.")
    return " ".join(frasi)


def ripristina(p: dict[str, Any]) -> str:
    """Rimette com'era una finestra ridotta a icona o ingrandita; con all, quelle ridotte."""
    if _vero(p.get("all")):
        return _rimetti_tutte(p)
    trovate, mancano, perche = _bersagli(p)
    if perche or not trovate:
        return perche or _non_aperte(mancano)
    da_rimettere = [(f, _ridotta(f.hwnd)) for _, sue in trovate for f in sue if _ridotta(f.hwnd) or _ingrandita(f.hwnd)]
    for f, _ in da_rimettere:
        _mostra(f.hwnd, _SW_RESTORE)
    _aspetta(lambda: all(_rimessa(f.hwnd, era) for f, era in da_rimettere))
    _porta_davanti(trovate[0][1][0].hwnd)
    restie = {f.hwnd for f, era in da_rimettere if not _rimessa(f.hwnd, era)}
    rimesse = {f.hwnd for f, _ in da_rimettere} - restie
    _ridotte_da_me[:] = [h for h in _ridotte_da_me if h not in rimesse]
    app = _elenca([a for a, _ in trovate])
    if not da_rimettere:
        return (f"{app} non era né ridotta a icona né ingrandita: l'ho portata davanti. "
                + _non_aperte(mancano)).strip()
    if restie:
        return f"{app} non si è lasciata rimettere com'era: forse è aperta come amministratore."
    return (f"Ho rimesso {app} com'era. " + _non_aperte(mancano)).strip()


def _meta(area: Rett, posizione: str) -> Rett:
    """La parte dell'area di lavoro per quella posizione."""
    s, a, d, b = area
    x, y = s + (d - s) // 2, a + (b - a) // 2
    return {"left": (s, a, x, b), "right": (x, a, d, b),
            "top_left": (s, a, x, y), "top_right": (x, a, d, y),
            "bottom_left": (s, y, x, b), "bottom_right": (x, y, d, b)}[posizione]


def _vicino(uno: Rett, altro: Rett) -> bool:
    return all(abs(u - a) <= TOLLERANZA_PX for u, a in zip(uno, altro, strict=True))


def _metti(hwnd: int, posizione: str, area: Rett | None = None) -> bool:
    """Mette la finestra in una meta' o in un angolo. Vero se ci e' arrivata."""
    with _pixel_veri():
        # Una finestra ingrandita non si sposta: prima torna normale. Una
        # ridotta che era ingrandita torna ingrandita, e serve un passo in piu'.
        if _ridotta(hwnd):
            _mostra(hwnd, _SW_RESTORE)
            _aspetta(lambda: not _ridotta(hwnd))
        if _ingrandita(hwnd):
            _mostra(hwnd, _SW_RESTORE)
            _aspetta(lambda: not _ingrandita(hwnd))
        voluto = _meta(area or _area_di_lavoro(hwnd), posizione)
        fuori, dentro = _rettangolo(hwnd), _visibile(hwnd)
        bordi = (dentro[0] - fuori[0], dentro[1] - fuori[1], fuori[2] - dentro[2], fuori[3] - dentro[3])
        if not all(0 <= b <= BORDO_MASSIMO_PX for b in bordi):
            bordi = (0, 0, 0, 0)
        _posiziona(hwnd, (voluto[0] - bordi[0], voluto[1] - bordi[1], voluto[2] + bordi[2], voluto[3] + bordi[3]))
        return _aspetta(lambda: _vicino(_visibile(hwnd), voluto))


def _non_arrivate(app_e_dove: list[tuple[str, str]]) -> str:
    if not app_e_dove:
        return ""
    dette = _elenca([f"{app} {DOVE[pos]}" for app, pos in app_e_dove])
    return (f"Ho mandato {dette}, ma non ci è arrivata del tutto: forse non si stringe così tanto, "
            f"o è aperta come amministratore.")


def sposta(p: dict[str, Any]) -> str:
    posizione = nome_azione({"action": p.get("position")})
    if posizione not in POSIZIONI:
        return "Dimmi dove metterla: a sinistra, a destra o in un angolo (in alto a destra, in basso a sinistra…)."
    trovate, mancano, perche = _bersagli(p)
    if perche or not trovate:
        return perche or _non_aperte(mancano)
    app, sue = trovate[0]
    h = sue[0].hwnd
    arrivata = _metti(h, posizione)
    _porta_davanti(h)
    if not arrivata:
        return _non_arrivate([(app, posizione)])
    return f"Ho messo {app} {DOVE[posizione]}."


def affianca(p: dict[str, Any]) -> str:
    nomi = _nomi(p.get("apps"))
    if len(nomi) < 2:
        return "Per affiancare servono almeno due app: dimmi quali, la prima va a sinistra."
    if len(nomi) > MASSIMO_AFFIANCATE:
        return f"Ne affianco al massimo {MASSIMO_AFFIANCATE}: di più, le finestre diventano troppo piccole per usarle."
    scelte: list[tuple[str, Finestra]] = []
    mancano: list[str] = []
    for nome in nomi:
        app, sue = _cerca(nome)
        # "Chrome e Chrome": due finestre diverse della stessa app.
        libera = next((f for f in sue if all(f.hwnd != g.hwnd for _, g in scelte)), None)
        if libera is None:
            mancano.append(nome)
        else:
            scelte.append((app, libera))
    if mancano:
        return _non_aperte(mancano) + " Non ho spostato niente."
    with _pixel_veri():
        area = _area_di_lavoro(scelte[0][1].hwnd)       # tutte sullo schermo della prima
    schema = SCHEMI[len(scelte)]
    mancate = [(app, pos) for (app, f), pos in zip(scelte, schema, strict=True) if not _metti(f.hwnd, pos, area)]
    _porta_davanti(scelte[0][1].hwnd)
    messe = _elenca([f"{app} {DOVE[pos]}" for (app, _), pos in zip(scelte, schema, strict=True)])
    return " ".join(f for f in (f"Ho messo {messe}.", _non_arrivate(mancate)) if f)


# ── chiudere ─────────────────────────────────────────────────────────

@dataclass
class PianoChiusura:
    """Cosa chiuderebbe una richiesta: la stessa per la domanda e per l'azione."""

    gruppi: list[tuple[str, list[Finestra]]] = field(default_factory=list)
    mancano: list[str] = field(default_factory=list)     # chieste, ma non aperte
    protette: list[str] = field(default_factory=list)    # quelle da cui gira V.O.I.D.
    tranne: list[str] = field(default_factory=list)      # "tutte tranne": per dirlo nella domanda
    tutte: bool = False
    questa: bool = False                                  # la finestra davanti, senza nome
    errore: str = ""

    def finestre(self) -> list[Finestra]:
        return [f for _, sue in self.gruppi for f in sue]

    def legame(self) -> str:
        """Le finestre esatte: il si' vale per queste, e se cambiano si richiede."""
        return ",".join(str(h) for h in sorted(f.hwnd for f in self.finestre()))

    def cosa(self) -> str:
        """«Discord, Spotify e 2 finestre di Google Chrome»."""
        nomi = [app for app, _ in self.gruppi]

        def detta(app: str, sue: list[Finestra]) -> str:
            if len(sue) > 1:
                return f"{len(sue)} finestre di {app}"
            # «questa», o due app con lo stesso nome: il titolo dice quale.
            titolo = titolo_breve(sue[0], app) if self.questa or nomi.count(app) > 1 else ""
            return f"«{titolo}» di {app}" if titolo else app

        return _elenca([detta(app, sue) for app, sue in self.gruppi])


def piano_chiusura(p: dict[str, Any]) -> PianoChiusura:
    """Le finestre che `close` chiuderebbe con questi parametri, senza chiudere niente."""
    nomi, tranne = _nomi(p.get("apps")), _nomi(p.get("except"))
    protette = _protette()
    piano = PianoChiusura(tutte=_vero(p.get("all")), tranne=tranne)
    if piano.tutte:
        if nomi and not tranne:
            piano.errore = ("Con «tutte» le app da lasciare aperte vanno in except, non in apps: non ho chiuso "
                            "niente. Richiamami con le app da tenere in except.")
            return piano
        tenute = _tenute(tranne)
        restanti = [f for f in _app_finestre() if f.hwnd not in tenute]
        piano.gruppi = _gruppi([f for f in restanti if f.hwnd not in protette])
        piano.protette = [app for app, _ in _gruppi([f for f in restanti if f.hwnd in protette])]
    elif nomi:
        viste: set[int] = set()
        for nome in nomi:
            # Le regole di app_closer e basta: una scheda del browser non si
            # chiude mai dal titolo, porterebbe con se' le altre.
            _, bersagli, _ = AC.finestre_di(nome)
            if _e_void(nome) and not bersagli:
                # Chiudere la finestra non e' spegnersi: lo spegnimento e' ordinato
                # (shutdown_void: chiude Tailscale, la memoria, la sessione) e lo
                # chiede l'utente. Qui non si chiude niente, nemmeno le altre app.
                piano.errore = ("V.O.I.D. non si chiude da qui, e non ho chiuso niente. Per spegnermi dimmelo "
                                "esplicitamente, per esempio «spegniti».")
                return piano
            bersagli = [f for f in bersagli if f.hwnd not in viste]
            if not bersagli:
                piano.mancano.append(nome)
                continue
            app = _etichetta(nome, bersagli[0])
            libere = [f for f in bersagli if f.hwnd not in protette]
            if len(libere) < len(bersagli):
                piano.protette.append(app)
            if libere:
                viste.update(f.hwnd for f in libere)
                piano.gruppi.append((app, libere))
    else:
        f = AC.finestra_davanti()
        if f is None:
            piano.errore = ("Davanti non c'è nessuna app: c'è il desktop o la barra delle applicazioni. "
                            "Non chiudo niente: dimmi quale app.")
        elif f.hwnd in protette:
            piano.protette.append(nome_app(f))
        else:
            piano.gruppi, piano.questa = [(nome_app(f), [f])], True
    return piano


def domanda_chiusura(p: dict[str, Any]) -> tuple[str, str, str] | None:
    """(domanda, cosa per il registro, legame) per core/azioni_irreversibili.py; None se non c'e' niente da chiudere."""
    piano = piano_chiusura(p)
    if piano.errore or not piano.gruppi:
        return None              # lo strumento lo dice, senza chiudere niente
    cosa = piano.cosa()
    if piano.tutte:
        tranne = f" tranne {_elenca(piano.tranne)}" if piano.tranne else ""
        domanda = f"Vuoi che chiuda tutte le app{tranne}, cioè {cosa}? Sì o no?"
    else:
        domanda = f"Vuoi che chiuda {cosa}? Sì o no?"
    return domanda, cosa, piano.legame()


def chiudi(p: dict[str, Any]) -> str:
    piano = piano_chiusura(p)
    if piano.errore:
        return piano.errore
    protette = ""
    if piano.protette:
        protette = (f"Non chiudo {_elenca(piano.protette)}: V.O.I.D. gira lì dentro, e chiuderla mi spegnerebbe "
                    f"di colpo. Per spegnermi dimmi «spegniti».")
    if not piano.gruppi:
        if piano.tutte and not protette:
            return "Non c'è niente da chiudere, a parte quello che mi hai detto di lasciare."
        return " ".join(f for f in (_non_aperte(piano.mancano), protette) if f)
    for app, sue in piano.gruppi:
        print(f"[Finestre] chiudo {app}: {[f.titolo[:40] for f in sue]}")
    rimaste = {f.hwnd for f in AC._chiedi_chiusura(piano.finestre())}
    chiuse = [(app, sue) for app, sue in piano.gruppi if not any(f.hwnd in rimaste for f in sue)]
    aperte = [app for app, sue in piano.gruppi if any(f.hwnd in rimaste for f in sue)]
    # Chiusa la finestra, un'app puo' restare nell'area di notifica (Discord,
    # Spotify): dirlo, se non ha altre finestre aperte che la tengono viva.
    in_notifica: list[str] = []
    if chiuse:
        time.sleep(ATTESA_USCITA_S)
        ancora = {f.processo for f in AC._finestre()}
        for app, sue in chiuse:
            propri = {f.processo for f in sue} - AC._OSPITI - AC._MAI_TERMINARE
            if propri and not propri & ancora and AC._processi_vivi(propri):
                in_notifica.append(app)
    pulite = [app for app, _ in chiuse if app not in in_notifica]
    frasi = []
    if pulite:
        frasi.append(f"Ho chiuso {_elenca(pulite)}.")
    if in_notifica:
        plurale = len(in_notifica) > 1
        frasi.append(f"Ho chiuso {'le finestre' if plurale else 'la finestra'} di {_elenca(in_notifica)}, ma "
                     f"{'restano attive' if plurale else 'resta attiva'} nell'area di notifica: se vuoi che "
                     f"{'le' if plurale else 'la'} chiuda del tutto, dimmi di forzarla.")
    if aperte:
        frasi.append(f"{_elenca(aperte)} {'restano aperte' if len(aperte) > 1 else 'resta aperta'}: probabilmente "
                     f"chiede di salvare qualcosa. Guarda la sua finestra; non la forzo, per non farti perdere "
                     f"lavoro.")
    frasi += [_non_aperte(piano.mancano), protette]
    return " ".join(f for f in frasi if f)


_ESEGUI: dict[str, Callable[[dict[str, Any]], str]] = {
    "list": elenco, "focus": porta_davanti, "minimize": riduci, "maximize": ingrandisci, "restore": ripristina,
    "move": sposta, "side_by_side": affianca, "close": chiudi,
}


def finestre(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    """Lo strumento `finestre`. Chiudere arriva qui solo dopo il si' (core/azioni_irreversibili.py)."""
    if not _WINDOWS:
        return "Le finestre le so comandare solo su Windows."
    p = dict(parameters or {})
    # La stessa lettura del controllo delle conferme: se qui "Close" fosse
    # una chiusura e li' no, si chiuderebbe senza domanda.
    azione = nome_azione(p) or "list"
    if azione not in _ESEGUI:
        return f"Non conosco l'azione «{azione}»: so fare {', '.join(AZIONI)}."
    if player is not None:
        player.write_log(f"[Finestre] {azione}")
    return _ESEGUI[azione](p)
