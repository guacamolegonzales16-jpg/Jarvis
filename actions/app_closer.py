"""
actions/app_closer.py
----------------------
Chiude un'applicazione per nome, come un clic sulla X.

IL PROBLEMA
close_app premeva Alt+F4 e basta: il nome dell'app non lo riceveva
nemmeno. Chiudeva la finestra che aveva il fuoco in quel momento, e
mentre parli con V.O.I.D. il fuoco sta dove l'hai lasciato tu, non
sull'app da chiudere. Visto su questo computer: con Claude in primo
piano, "chiudi Discord" avrebbe chiuso Claude. Con il fuoco sul desktop,
Alt+F4 apre la finestra di arresto di Windows. E dopo, qualunque cosa
fosse successa, rispondeva "Done".

COME SI TROVANO LE FINESTRE
Le app non sono tutte fatte allo stesso modo, e sbagliare il modo di
riconoscerle vuol dire chiudere la cosa sbagliata:

  1. le app con un processo loro — Discord.exe, claude.exe, Code.exe —
     si riconoscono dal processo. E' il caso piu' sicuro;
  2. le app che vivono dentro un processo altrui si riconoscono solo dal
     titolo: le app dello Store stanno in ApplicationFrameHost.exe, le
     PWA come TikTok in msedge.exe. Chiuderle per processo vorrebbe dire
     chiudere il browser intero;
  3. le schede di un browser MAI dal titolo. "TikTok - ... - Google
     Chrome" e' una finestra di Chrome con dentro anche le altre schede:
     chiuderla perche' nel titolo c'e' TikTok farebbe perdere tutto il
     resto. Una finestra PWA si distingue perche' il suo titolo non
     finisce con il nome del browser.

In piu', vale il titolo, qualunque sia il processo, quando e' esattamente
il nome chiesto ("Mappa caratteri" e' charmap.exe, ma nessuno lo chiama
cosi') oppure quando finisce con il nome dopo un trattino, come vuole la
convenzione di Windows: "Senza titolo - Paint" e' mspaint.exe.

COME SI CHIUDONO
Con WM_CLOSE, cioe' la stessa richiesta del clic sulla X. L'app puo'
chiedere di salvare, e in quel caso resta aperta e lo si dice: forzarla
vorrebbe dire far perdere lavoro. Terminare il processo si fa solo se
l'utente lo chiede espressamente, e mai per i processi che ospitano altro
(Edge, Esplora risorse, il frame delle app dello Store) ne' per Python,
che e' V.O.I.D. stesso.

Non si toccano mai: il desktop, la barra delle applicazioni, le finestre
di questo processo.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

# sys.platform e non platform.system(): e' l'unica forma che pyright
# sa leggere, e cosi' il codice per Windows qui sotto viene controllato
# davvero invece di risultare "forse None" a ogni riga.
_WINDOWS = sys.platform == "win32"

_WM_CLOSE = 0x0010
_GW_OWNER = 4
_DWMWA_CLOAKED = 14
_GWL_EXSTYLE = -20
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_APPWINDOW = 0x00040000
_WS_EX_NOACTIVATE = 0x08000000

# Pezzi di Windows che hanno una finestra ma non sono app: chiuderli
# vorrebbe dire rompere il desktop, o aprire la finestra di arresto.
_CLASSI_DI_SISTEMA = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "DummyDWMListenerWindow", "EdgeUiInputTopWndClass",
    "ThumbnailDeviceHelperWnd", "Windows.UI.Core.CoreWindow",
}

# Processi che ospitano finestre di altre app: le si riconosce dal
# titolo, mai dal nome del processo.
_OSPITI = {
    "applicationframehost.exe", "msedge.exe", "chrome.exe", "brave.exe",
    "opera.exe", "firefox.exe", "vivaldi.exe",
}

# Come finisce il titolo di una finestra di navigazione, per browser.
_SUFFISSI_BROWSER = {
    "msedge.exe": "microsoft edge", "chrome.exe": "google chrome",
    "firefox.exe": "mozilla firefox", "brave.exe": "brave",
    "opera.exe": "opera", "vivaldi.exe": "vivaldi",
}

# Processi che non si terminano mai, nemmeno su richiesta: o ospitano
# altro, o sono Windows, o sono V.O.I.D. stesso.
_MAI_TERMINARE = {
    "explorer.exe", "applicationframehost.exe", "msedge.exe",
    "python.exe", "pythonw.exe", "svchost.exe", "csrss.exe", "dwm.exe",
    "winlogon.exe", "lsass.exe", "services.exe", "system", "smss.exe",
    "wininit.exe", "fontdrvhost.exe", "sihost.exe", "ctfmon.exe",
}

# Eseguibili che lanciano l'app vera e poi escono (Discord, Slack e le
# altre app Squirrel puntano a Update.exe): il loro nome non e' quello
# del processo da cercare.
_LANCIATORI = {"update", "launcher", "setup", "uninstall", "squirrel"}


@dataclass
class Finestra:
    hwnd: int
    titolo: str
    classe: str
    pid: int
    processo: str       # nome dell'eseguibile, minuscolo
    # Sta nella barra delle applicazioni e in Alt+Tab. Non ci stanno le
    # "finestre strumento": l'overlay di NVIDIA e' una finestra visibile
    # grande quanto lo schermo, che nessuno chiamerebbe un'app aperta.
    in_barra: bool = True
    sempre_davanti: bool = False    # WS_EX_TOPMOST: sopra tutte, anche quando non si usa
    ridotta: bool = False           # ridotta a icona


# Un'istanza privata di user32/dwmapi: le firme dichiarate qui non
# devono cambiare quelle usate da pygetwindow e dal resto del progetto.
if sys.platform == "win32":
    from ctypes import wintypes as _wt

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi")

    _ENUM_PROC = ctypes.WINFUNCTYPE(_wt.BOOL, _wt.HWND, _wt.LPARAM)
    _user32.EnumWindows.argtypes = [_ENUM_PROC, _wt.LPARAM]
    _user32.IsWindowVisible.argtypes = [_wt.HWND]
    _user32.GetWindow.argtypes = [_wt.HWND, _wt.UINT]
    _user32.GetWindow.restype = _wt.HWND
    _user32.GetWindowTextW.argtypes = [_wt.HWND, _wt.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.argtypes = [_wt.HWND, _wt.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.argtypes = [_wt.HWND, ctypes.POINTER(_wt.DWORD)]
    _user32.GetForegroundWindow.restype = _wt.HWND
    _user32.GetWindowLongW.argtypes = [_wt.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = ctypes.c_long
    _user32.IsIconic.argtypes = [_wt.HWND]
    _user32.PostMessageW.argtypes = [_wt.HWND, _wt.UINT, _wt.WPARAM, _wt.LPARAM]
    _dwmapi.DwmGetWindowAttribute.argtypes = [_wt.HWND, _wt.DWORD, ctypes.c_void_p, _wt.DWORD]


# ══════════════════════════════════════════════════════════════════════
#  Le finestre aperte
# ══════════════════════════════════════════════════════════════════════

def _finestre() -> list[Finestra]:
    """Le finestre di app che l'utente vede adesso, dall'alto in basso."""
    import psutil

    mio_pid = os.getpid()
    nomi: dict[int, str] = {}
    trovate: list[Finestra] = []
    testo = ctypes.create_unicode_buffer(512)
    classe = ctypes.create_unicode_buffer(256)

    def visita(hwnd, _):
        if not hwnd or not _user32.IsWindowVisible(hwnd):
            return True
        # Le finestre possedute (dialoghi, pannelli) seguono quella che le
        # possiede: si chiude lei, e loro con lei.
        if _user32.GetWindow(hwnd, _GW_OWNER):
            return True
        # "Nascoste" da Windows: app dello Store sospese, finestre su un
        # altro desktop virtuale. Risultano visibili ma l'utente non le vede.
        nascosta = _wt.DWORD()
        if (_dwmapi.DwmGetWindowAttribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(nascosta),
                                          ctypes.sizeof(nascosta)) == 0 and nascosta.value):
            return True
        _user32.GetWindowTextW(hwnd, testo, 512)
        if not testo.value.strip():
            return True
        _user32.GetClassNameW(hwnd, classe, 256)
        if classe.value in _CLASSI_DI_SISTEMA:
            return True
        pid = _wt.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == mio_pid:
            return True                 # V.O.I.D. non chiude se stesso
        if pid.value not in nomi:
            try:
                nomi[pid.value] = psutil.Process(pid.value).name().lower()
            except psutil.Error:
                nomi[pid.value] = ""
        # La regola di Alt+Tab: una finestra strumento ci sta solo se chiede
        # apposta la barra, e una che non si lascia attivare non ci sta mai.
        stile = _user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
        in_barra = not stile & _WS_EX_NOACTIVATE and (not stile & _WS_EX_TOOLWINDOW
                                                      or bool(stile & _WS_EX_APPWINDOW))
        trovate.append(Finestra(int(hwnd), testo.value, classe.value,
                                pid.value, nomi[pid.value], in_barra=in_barra,
                                sempre_davanti=bool(stile & _WS_EX_TOPMOST),
                                ridotta=bool(_user32.IsIconic(hwnd))))
        return True

    _user32.EnumWindows(_ENUM_PROC(visita), 0)
    return trovate


def _normalizza(testo: str) -> str:
    return " ".join(re.findall(r"[a-z0-9àèéìòù]+", (testo or "").lower()))


def _come_parola(ago: str, frase: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(ago)}(?!\w)", frase) is not None


def _e_finestra_di_navigazione(f: Finestra) -> bool:
    """Vero per una finestra di browser con le schede, falso per una PWA."""
    suffisso = _SUFFISSI_BROWSER.get(f.processo)
    return bool(suffisso) and f.titolo.lower().rstrip().endswith(suffisso)


# ══════════════════════════════════════════════════════════════════════
#  Dal nome all'elenco delle finestre
# ══════════════════════════════════════════════════════════════════════

def _voce_indice(nome: str):
    from actions import app_launcher as al
    if not al.indice_pronto():
        al.avvia_indicizzazione()
        al._primo_indice_pronto.wait(al.ATTESA_PRIMO_INDICE_S)
    return al._trova(nome)


def finestre_di(nome: str) -> tuple[str, list[Finestra], set[str]]:
    """
    (nome dell'app, finestre da chiudere, nomi dei suoi processi).

    Non chiude niente: dice soltanto cosa verrebbe chiuso. E' la parte
    che decide, e per questo e' separata da quella che agisce.
    """
    from actions.app_launcher import _ripulisci

    richiesta = _ripulisci(nome)
    if not richiesta:
        return "", [], set()
    voce = _voce_indice(richiesta)
    mostrato = voce[0] if voce else richiesta

    nomi = {n for n in (_normalizza(richiesta), _normalizza(mostrato)) if n}
    processi = {n.replace(" ", "") + ".exe" for n in nomi}
    if voce and voce[1].lower().endswith(".exe"):
        radice = Path(voce[1]).stem.lower()
        if radice not in _LANCIATORI:
            processi.add(radice + ".exe")

    bersagli: dict[int, Finestra] = {}
    for f in _finestre():
        titolo = _normalizza(f.titolo)
        if f.processo in processi:
            if f.processo not in _OSPITI:
                bersagli[f.hwnd] = f            # 1. un processo tutto suo
            elif _e_finestra_di_navigazione(f):
                bersagli[f.hwnd] = f            # si chiede di chiudere il browser
            continue
        if (f.processo in _OSPITI and not _e_finestra_di_navigazione(f)
                and any(_come_parola(n, titolo) for n in nomi)):
            bersagli[f.hwnd] = f                # 2. ospite: PWA o app dello Store
            continue
        # Titolo identico al nome ("Mappa caratteri"), oppure che finisce
        # con il nome dopo il trattino, come vuole la convenzione di
        # Windows: "Senza titolo - Blocco note" e' Blocco note anche se il
        # suo processo si chiama notepad.exe. Il trattino e' la garanzia:
        # "Chat con Claude" non e' Claude, "appunti.txt - Blocco note" si'.
        pezzi = re.split(r"\s[-—–|]\s", f.titolo)
        coda = _normalizza(pezzi[-1]) if len(pezzi) > 1 else ""
        if titolo in nomi or coda in nomi:
            bersagli[f.hwnd] = f
    return mostrato, list(bersagli.values()), processi


# ══════════════════════════════════════════════════════════════════════
#  Chiudere
# ══════════════════════════════════════════════════════════════════════

def _chiedi_chiusura(finestre: list[Finestra], attesa_s: float = 3.0) -> list[Finestra]:
    """Manda WM_CLOSE e aspetta. Restituisce quelle ancora aperte."""
    for f in finestre:
        _user32.PostMessageW(f.hwnd, _WM_CLOSE, 0, 0)
    scadenza = time.monotonic() + attesa_s
    rimaste = list(finestre)
    while rimaste and time.monotonic() < scadenza:
        time.sleep(0.2)
        vive = {f.hwnd for f in _finestre()}
        rimaste = [f for f in finestre if f.hwnd in vive]
    return rimaste


def _processi_vivi(nomi: set[str]) -> list:
    import psutil
    mio = os.getpid()
    return [p for p in psutil.process_iter(["name"])
            if (p.info["name"] or "").lower() in nomi and p.pid != mio]


def _forza(etichetta: str, processi: set[str], bersagli: list[Finestra]) -> str:
    import psutil

    consentiti = processi - _MAI_TERMINARE
    vivi = _processi_vivi(consentiti)
    if not vivi:
        if bersagli:
            # App ospitata in un altro processo: di suo non ha niente da
            # terminare, si chiudono le sue finestre e basta.
            rimaste = _chiedi_chiusura(bersagli)
            if not rimaste:
                return (f"{etichetta} non ha un processo suo da terminare: "
                        f"ho chiuso le sue finestre.")
            return (f"{etichetta} vive dentro un altro programma e non si puo' "
                    f"terminare da solo; le sue finestre non si sono chiuse.")
        return f"Non trovo nessun processo di {etichetta} da terminare."

    for p in vivi:
        try:
            p.terminate()
        except psutil.Error:
            pass
    _, ancora = psutil.wait_procs(vivi, timeout=3)
    if ancora:
        return (f"Ho forzato la chiusura di {etichetta}, ma {len(ancora)} "
                f"processi non si sono fermati: forse servono i permessi "
                f"di amministratore.")
    return f"Ho forzato la chiusura di {etichetta}: {len(vivi)} processi terminati."


def chiudi_app(nome: str, forza: bool = False) -> str:
    """Chiude l'app per nome e dice com'e' andata davvero."""
    if not _WINDOWS:
        return "La chiusura per nome c'e' solo su Windows."

    mostrato, bersagli, processi = finestre_di(nome)
    etichetta = mostrato or nome
    print(f"[app_closer] richiesta : {nome!r} -> {etichetta!r}")
    for f in bersagli:
        print(f"[app_closer] finestra  : {f.titolo[:60]!r} ({f.processo})")

    if forza:
        esito = _forza(etichetta, processi, bersagli)
        print(f"[app_closer] esito     : {esito}")
        return esito

    if not bersagli:
        if _processi_vivi(processi - _MAI_TERMINARE):
            esito = (f"{etichetta} e' in esecuzione ma non ha finestre aperte: "
                     f"sta nell'area di notifica. Se vuoi che la chiuda del "
                     f"tutto, dimmi di forzarla.")
        else:
            esito = f"Non vedo nessuna finestra di {etichetta} aperta."
        print(f"[app_closer] esito     : {esito}")
        return esito

    rimaste = _chiedi_chiusura(bersagli)
    if rimaste:
        esito = (f"Ho chiesto a {etichetta} di chiudersi, ma resta aperta: "
                 f"probabilmente chiede di salvare qualcosa. Guarda la sua "
                 f"finestra; non la forzo, per non farti perdere lavoro.")
    else:
        time.sleep(0.5)
        if _processi_vivi(processi - _MAI_TERMINARE):
            esito = (f"Ho chiuso la finestra di {etichetta}, ma l'app resta "
                     f"attiva in background, nell'area di notifica. Se vuoi "
                     f"che la chiuda del tutto, dimmi di forzarla.")
        else:
            esito = f"Ho chiuso {etichetta}."
    print(f"[app_closer] esito     : {esito}")
    return esito


def _hwnd_in_primo_piano() -> int:
    """Le prove la sostituiscono."""
    return int(_user32.GetForegroundWindow() or 0)


def _pid_di(hwnd: int) -> int:
    """Le prove la sostituiscono."""
    pid = _wt.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def finestra_di_void() -> Finestra | None:
    """La finestra dell'HUD di V.O.I.D., se c'e': l'unica delle sue che sta nella barra delle applicazioni.

    `_finestre` non la da' mai (V.O.I.D. non chiude se stesso, e «riduci tutto»
    non lo tocca), ma «metti Void in primo piano» deve poterla trovare: il
    2026-10-11 rispondeva «non vedo la finestra di Void Abyss 7» con l'HUD
    aperto sotto le altre. Anche ridotta a icona: e' ancora «visibile» per
    Windows. Si guardano solo le finestre del proprio processo, senza
    proprietaria e con un titolo, e fuori dalla barra restano la sfera
    nell'angolo e i pannelli.
    """
    if not _WINDOWS:
        return None
    mio_pid = os.getpid()
    trovate: list[Finestra] = []
    testo = ctypes.create_unicode_buffer(512)
    classe = ctypes.create_unicode_buffer(256)

    def visita(hwnd, _):
        if trovate or not hwnd or not _user32.IsWindowVisible(hwnd) or _user32.GetWindow(hwnd, _GW_OWNER):
            return True
        pid = _wt.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value != mio_pid:
            return True
        _user32.GetWindowTextW(hwnd, testo, 512)
        if not testo.value.strip():
            return True
        _user32.GetClassNameW(hwnd, classe, 256)
        stile = _user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
        in_barra = not stile & _WS_EX_NOACTIVATE and (not stile & _WS_EX_TOOLWINDOW
                                                      or bool(stile & _WS_EX_APPWINDOW))
        if in_barra:
            trovate.append(Finestra(int(hwnd), testo.value, classe.value, mio_pid, "void",
                                    in_barra=True, sempre_davanti=bool(stile & _WS_EX_TOPMOST),
                                    ridotta=bool(_user32.IsIconic(hwnd))))
        return True

    _user32.EnumWindows(_ENUM_PROC(visita), 0)
    return trovate[0] if trovate else None


def finestra_davanti() -> Finestra | None:
    """La finestra dell'app che l'utente ha davanti: "chiudi questa", "minimizzala".

    Di solito e' quella in primo piano. Ma se in primo piano c'e' V.O.I.D.
    (l'utente ha appena cliccato l'HUD per parlargli), "questa" e' quella
    subito sotto, l'ultima che guardava: prima V.O.I.D. chiedeva di chiudere
    se stesso, «Vuoi che chiuda la finestra in primo piano, «V.O.I.D. —
    ABYSS VII»?», due volte in logs/conferme.log (2026-09-27 e 2026-10-02),
    e dopo il si' non chiudeva niente. Sotto si salta quello che sta sopra
    a tutto senza essere usato (una finestra sempre in primo piano, ridotta,
    o fuori dalla barra). Con il desktop o la barra in primo piano non c'e'
    niente davanti: None.
    """
    hwnd = _hwnd_in_primo_piano()
    if not hwnd:
        return None
    finestre = _finestre()
    trovata = next((f for f in finestre if f.hwnd == hwnd), None)
    if trovata is not None:
        return trovata
    if _pid_di(hwnd) != os.getpid():
        return None
    return next((f for f in finestre if f.in_barra and not f.sempre_davanti and not f.ridotta), None)


def chiudi_finestra_in_primo_piano() -> str:
    """La finestra dell'app davanti (`finestra_davanti`): mai il desktop, mai V.O.I.D."""
    if not _WINDOWS:
        return "La chiusura sicura c'e' solo su Windows."

    finestra = finestra_davanti()
    if finestra is None:
        return ("In primo piano non c'e' un'app ma il desktop o la barra delle "
                "applicazioni: non chiudo niente. Dimmi il nome dell'app da chiudere.")
    print(f"[app_closer] in primo piano: {finestra.titolo[:60]!r} ({finestra.processo})")
    if _chiedi_chiusura([finestra]):
        return (f"Ho chiesto a '{finestra.titolo[:50]}' di chiudersi, ma resta "
                f"aperta: probabilmente chiede di salvare qualcosa.")
    return f"Ho chiuso '{finestra.titolo[:50]}'."
