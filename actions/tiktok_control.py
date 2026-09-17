"""
actions/tiktok_control.py
--------------------------
TikTok, comandato nell'app se c'e', altrimenti nel browser.

PERCHE' NON C'E' UN'API
TikTok non pubblica nessuna interfaccia per guardare video, cercare o
leggere il proprio feed. Quella che esiste (Display API) serve a far
mostrare i propri video su un sito altrui, va chiesta a TikTok con una
domanda di approvazione, e non fa niente di quello che serve qui.

PERCHE' NEMMENO IL SITO, DA FUORI
Provato: `/foryou`, `/search`, `/@qualcuno` rimandano tutti alla pagina
di accesso, con `enter_method=mandatory` nell'indirizzo. Senza sessione
TikTok non mostra piu' niente, nemmeno un profilo pubblico. Quindi non
si puo' leggere il sito per conto proprio: bisogna passare da dove
l'utente e' gia' entrato.

PERCHE' NON SI PILOTA IL BROWSER CON PLAYWRIGHT
Il progetto ha gia' un motore Playwright completo (actions/browser_control.py)
che sa aprire il profilo vero. Sarebbe la strada ovvia, ed e' quella
sbagliata: TikTok riconosce i browser guidati dal protocollo di debug e
risponde con i captcha — quando va bene. Quando va male e' l'account a
pagarne le conseguenze, e non e' un prezzo che V.O.I.D. puo' decidere di
far pagare all'utente per aprire un video.

Qui si fa la cosa noiosa e solida: si apre un indirizzo nell'app TikTok
(o, se non e' installata, nel browser predefinito): in tutti e due i
casi la sessione c'e' gia'. E si comanda con i tasti veri, gli stessi
che premerebbe una mano. Dal lato di TikTok non c'e' niente da
riconoscere, perche' non c'e' niente di automatico: c'e' una persona
loggata e una tastiera.

I TASTI NON SI PREMONO ALLA CIECA
Un tasto va nella finestra che ha il fuoco, e se il fuoco ce l'ha il
documento su cui stavi scrivendo, "L" diventa una lettera nel tuo testo
invece di un mi-piace. Prima di premere qualunque cosa si cerca la
finestra di TikTok e la si porta davanti; se non c'e', non si preme
niente e lo si dice. Meglio non fare che fare altrove.

GUARDARE, NON SMONTARE
Leggere le analitiche o raccontare cosa sta passando non si fa
smontando la pagina — cambierebbe al primo restyling di TikTok e
sarebbe di nuovo automazione riconoscibile. Si apre la pagina giusta e
poi si **guarda**. Per "cosa sta passando" guarda V.O.I.D. stesso, con
screen_process; le analitiche invece le legge il codice, perche' i
numeri non devono passare dalla voce (vedi _leggi_analitiche).
"""

from __future__ import annotations

import json
import os
import platform
import re
import sqlite3
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus

# pyautogui pesa 174 ms all'avvio e serve solo se si preme davvero un
# tasto: si carica al primo uso (vedi core/pigro.py).
from core.pigro import PYAUTOGUI_C_E as _PYAUTOGUI, pyautogui

_OS = platform.system()
_BASE = "https://www.tiktok.com"

# Le scorciatoie del sito di TikTok.
#
# ATTENZIONE, ONESTAMENTE: non ho potuto verificarle da qui, perche' ogni
# pagina di TikTok chiede l'accesso e la sessione ce l'ha solo l'utente.
# Sono quelle dichiarate da TikTok per il sito e valgono mentre il
# riquadro del video ha il fuoco. Se una non funziona si corregge qui,
# in un punto solo, senza toccare il resto del modulo.
_TASTI = {
    "pausa":      "space",      # riparte con lo stesso tasto
    "successivo": "down",
    "precedente": "up",
    "muto":       "m",          # anche questo fa da interruttore
    "mi_piace":   "l",
    "avanti":     "right",      # dentro il video, non fra un video e l'altro
    "indietro":   "left",
}

# Come si riconosce la finestra giusta fra quelle aperte. Il titolo di
# una scheda TikTok contiene sempre "TikTok", in qualunque lingua.
_INDIZI_FINESTRA = ("tiktok",)


# ══════════════════════════════════════════════════════════════════════
#  Aprire un indirizzo: nell'app se c'e', altrimenti nel browser
# ══════════════════════════════════════════════════════════════════════
# L'app TikTok del Microsoft Store non e' un programma: e' il sito di
# TikTok dentro una finestra di Edge senza barra degli indirizzi (nel suo
# manifest c'e' uap10:HostId="PWA"). Non registra nessun protocollo —
# tiktok:// e simili non esistono su Windows — quindi non le si puo'
# passare un link come a un'app vera.
#
# Pero' Edge la lancia con un identificativo fisso (--app-id=... nello
# stesso manifest), e Chromium ha un'opzione nata per le voci del menu
# delle PWA che la apre gia' su un indirizzo preciso. Provato: con la
# ricerca di "ricette" la finestra si apre su "Cerca 'ricette' su TikTok",
# dentro l'app, in 0,3 secondi.
#
# Il rovescio, misurato anche quello: ogni lancio apre una finestra
# NUOVA invece di cambiare pagina in quella aperta. Dieci comandi vocali
# lascerebbero dieci finestre, magari ognuna con un video che parte. Per
# questo V.O.I.D. si ricorda le finestre che ha aperto lui e, appena la
# nuova compare, chiude le sue vecchie. Quelle aperte da te non le tocca:
# non sa cosa ci stai facendo.

# L'identificativo della PWA, dal manifest del pacchetto dello Store
# BytedancePte.Ltd.TikTok. Chromium lo ricava dall'indirizzo di partenza
# dell'app, quindi e' lo stesso su ogni computer che ha l'app installata.
_APP_ID = "nlalbmkafgmoifbeooblidblkmlhhpnc"

# Quanto aspettare la finestra dell'app prima di arrendersi e aprire il
# browser. Di solito compare in 0,3 secondi: otto sono il margine per un
# computer sotto carico, non il tempo normale.
_ATTESA_APP_S = 8.0

# Le finestre TikTok aperte da V.O.I.D., per chiuderle al giro dopo.
_finestre_nostre: set[int] = set()


def _percorso_edge() -> str | None:
    """Dove sta msedge.exe: prima il registro, poi i due posti soliti."""
    try:
        import winreg
        with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe") as k:
            percorso, _ = winreg.QueryValueEx(k, "")
            if percorso and Path(percorso).is_file():
                return percorso
    except OSError:
        pass
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            candidato = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if candidato.is_file():
                return str(candidato)
    return None


def _app_installata() -> bool:
    """Vero se Edge ha registrato la PWA di TikTok nel profilo predefinito."""
    locale = os.environ.get("LOCALAPPDATA", "")
    return bool(locale) and (
        Path(locale) / "Microsoft" / "Edge" / "User Data" / "Default"
        / "Web Applications" / "Manifest Resources" / _APP_ID).is_dir()


def _hwnd_tiktok() -> list[int]:
    """Le finestre TikTok aperte, dall'alto in basso."""
    try:
        import pygetwindow as gw
        return [w._hWnd for w in gw.getAllWindows()
                if any(i in (w.title or "").lower() for i in _INDIZI_FINESTRA)]
    except Exception:
        return []


def _chiudi_le_nostre(tranne: int) -> None:
    """Chiude le finestre aperte da V.O.I.D. in precedenza, non le altre."""
    try:
        import pygetwindow as gw
    except ImportError:
        return
    ancora_aperte = {w._hWnd: w for w in gw.getAllWindows()
                     if any(i in (w.title or "").lower() for i in _INDIZI_FINESTRA)}
    for hwnd in list(_finestre_nostre):
        if hwnd != tranne and hwnd in ancora_aperte:
            try:
                ancora_aperte[hwnd].close()
            except Exception:
                pass
        _finestre_nostre.discard(hwnd)


def _apri_nell_app(url: str) -> bool:
    """Apre l'indirizzo dentro l'app TikTok. Falso se l'app non risponde."""
    edge = _percorso_edge()
    if not edge or not _app_installata():
        return False

    prima = set(_hwnd_tiktok())
    try:
        subprocess.Popen(
            [edge, "--profile-directory=Default", f"--app-id={_APP_ID}",
             f"--app-launch-url-for-shortcuts-menu-item={url}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
    except OSError as e:
        print(f"[tiktok] l'app non parte: {type(e).__name__}: {e}")
        return False

    scadenza = time.monotonic() + _ATTESA_APP_S
    while time.monotonic() < scadenza:
        nuove = [h for h in _hwnd_tiktok() if h not in prima]
        if nuove:
            nuova = nuove[0]            # la piu' in alto: l'ultima aperta
            _chiudi_le_nostre(tranne=nuova)
            _finestre_nostre.add(nuova)
            return True
        time.sleep(0.1)

    print("[tiktok] l'app non ha aperto nessuna finestra: uso il browser")
    return False


def _apri_nel_browser(url: str) -> bool:
    """Il ripiego: il browser predefinito, dove la sessione c'e' comunque."""
    try:
        if _OS == "Windows":
            # La stringa vuota e' il titolo della finestra: senza, `start`
            # scambierebbe l'indirizzo per un titolo e non aprirebbe nulla.
            subprocess.Popen(["cmd", "/c", "start", "", url], shell=False)
        elif _OS == "Darwin":
            subprocess.Popen(["open", url])
        else:
            subprocess.Popen(["xdg-open", url])
        return True
    except Exception as e:
        print(f"[tiktok] apertura fallita: {type(e).__name__}: {e}")
        return False


def _apri(url: str) -> bool:
    """Apre l'indirizzo nell'app TikTok; se non c'e', nel browser."""
    if _OS == "Windows" and _apri_nell_app(url):
        print(f"[tiktok] aperto nell'app: {url}")
        return True
    print(f"[tiktok] aperto nel browser: {url}")
    return _apri_nel_browser(url)


# ══════════════════════════════════════════════════════════════════════
#  Portare davanti la finestra giusta, prima di premere qualunque tasto
# ══════════════════════════════════════════════════════════════════════

def _finestra_tiktok():
    """La finestra che sta mostrando TikTok, o None se non ce n'e' una."""
    try:
        import pygetwindow as gw
    except ImportError:
        return None

    try:
        for finestra in gw.getAllWindows():
            titolo = (finestra.title or "").lower()
            if any(indizio in titolo for indizio in _INDIZI_FINESTRA):
                return finestra
    except Exception:
        pass
    return None


def _porta_davanti() -> bool:
    """Mette a fuoco la finestra di TikTok. Falso se non l'ha trovata."""
    finestra = _finestra_tiktok()
    if finestra is None:
        return False
    try:
        if getattr(finestra, "isMinimized", False):
            finestra.restore()
        finestra.activate()
        # Il gestore delle finestre ci mette un istante a spostare il
        # fuoco: premere subito vorrebbe dire premere ancora altrove.
        time.sleep(0.35)
        return True
    except Exception:
        # activate() fallisce quando un'altra applicazione tiene il primo
        # piano. Meglio non premere che premere nel posto sbagliato.
        return False


def _premi(nome_tasto: str) -> str:
    """Manda un tasto a TikTok, ma solo se TikTok e' davvero davanti."""
    tasto = _TASTI.get(nome_tasto)
    if tasto is None:
        return f"Non conosco il comando '{nome_tasto}'."

    if not _PYAUTOGUI:
        return ("Non posso premere tasti: manca pyautogui. "
                "Si installa con: pip install pyautogui")

    if not _porta_davanti():
        return ("Non trovo una finestra di TikTok aperta, quindi non premo "
                "niente: il tasto finirebbe in un'altra applicazione. "
                "Dimmi di aprire TikTok e poi riprova.")

    try:
        pyautogui.press(tasto)
    except Exception as e:
        return f"Il tasto non e' arrivato: {type(e).__name__}: {e}"

    return _CONFERME.get(nome_tasto, "Fatto.")


_CONFERME = {
    "pausa":      "Ho messo in pausa. Ridillo per farlo ripartire.",
    "successivo": "Video successivo.",
    "precedente": "Video precedente.",
    "muto":       "Ho tolto l'audio. Ridillo per rimetterlo.",
    "mi_piace":   "Ho messo mi piace a questo video.",
    "avanti":     "Avanti nel video.",
    "indietro":   "Indietro nel video.",
}


# ══════════════════════════════════════════════════════════════════════
#  Gli indirizzi
# ══════════════════════════════════════════════════════════════════════

def _url_ricerca(query: str) -> str:
    return f"{_BASE}/search?q={quote_plus(query.strip())}"


def _url_profilo(utente: str) -> str:
    nome = utente.strip().lstrip("@")
    return f"{_BASE}/@{quote_plus(nome)}"


def _url_video(riferimento: str) -> str:
    """Accetta un indirizzo intero o lo lascia stare se lo e' gia'."""
    r = riferimento.strip()
    if r.startswith("http://") or r.startswith("https://"):
        return r
    return f"{_BASE}/{r.lstrip('/')}"


# ══════════════════════════════════════════════════════════════════════
#  Lo storico delle analitiche
# ══════════════════════════════════════════════════════════════════════
# I numeri delle analitiche, da soli, non dicono niente. "Dodicimila
# visualizzazioni" e' un dato senza significato finche' non sai se la
# settimana prima erano ottomila o venti. L'unica cosa per cui le
# analitiche servono davvero e' il confronto nel tempo, e TikTok il
# confronto lo mostra solo dentro il periodo che hai scelto.
#
# Quindi ce lo si tiene noi. Chi legge i numeri e' V.O.I.D., guardando la
# pagina; chi li conserva e li confronta e' questo pezzo di codice. La
# divisione dei compiti e' quella giusta: l'occhio a chi vede, il
# registro a chi non dimentica.
#
# Il file sta accanto alla memoria e finisce in *.db, che il .gitignore
# gia' esclude: sono i tuoi numeri, non codice da versionare.

_DB = Path(__file__).resolve().parent.parent / "memory" / "tiktok_storico.db"
_db_lucchetto = threading.Lock()
_db_conn: sqlite3.Connection | None = None

# Le colonne che si contano, con il nome che V.O.I.D. usa parlando.
_MISURE = {
    "visualizzazioni": "visualizzazioni",
    "follower":        "follower",
    "follower_netti":  "follower netti nel periodo",
    "mi_piace":        "mi piace",
    "commenti":        "commenti",
    "condivisioni":    "condivisioni",
}


def _connessione() -> sqlite3.Connection:
    global _db_conn
    if _db_conn is None:
        _DB.parent.mkdir(parents=True, exist_ok=True)
        _db_conn = sqlite3.connect(str(_DB), check_same_thread=False)
        _db_conn.row_factory = sqlite3.Row
        try:
            _db_conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass            # filesystem che non supporta WAL
        with _db_conn:
            _db_conn.execute("""
                CREATE TABLE IF NOT EXISTS rilevazioni (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    quando TEXT NOT NULL,
                    periodo TEXT NOT NULL,
                    visualizzazioni INTEGER,
                    follower INTEGER,
                    mi_piace INTEGER,
                    commenti INTEGER,
                    condivisioni INTEGER
                )
            """)
            _db_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_periodo "
                "ON rilevazioni(periodo, quando)")
            # Le rilevazioni fatte prima che si leggessero i follower netti
            # stanno in una tabella senza quella colonna: la si aggiunge,
            # vuota per le righe vecchie, invece di ricominciare lo storico.
            colonne = {r[1] for r in _db_conn.execute("PRAGMA table_info(rilevazioni)")}
            for colonna in _MISURE:
                if colonna not in colonne:
                    _db_conn.execute(f"ALTER TABLE rilevazioni ADD COLUMN {colonna} INTEGER")
    return _db_conn


def _numero(valore: object) -> int | None:
    """
    "12,3K" -> 12300. Quello che c'e' scritto sullo schermo, in cifre.

    I numeri arrivano da V.O.I.D. che li ha letti dalla pagina, e TikTok
    li abbrevia: 12,3K, 1.2M, 4.5B. Con Windows in italiano la virgola e'
    decimale e il punto separa le migliaia, in inglese e' il contrario;
    qui si accettano entrambi invece di indovinare la lingua.
    """
    if valore is None or isinstance(valore, bool):
        return None
    if isinstance(valore, (int, float)):
        return int(valore)

    testo = str(valore).strip().lower().replace(" ", "")
    if not testo:
        return None

    moltiplicatori = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000,
                      "mln": 1_000_000, "mila": 1_000}
    fattore = 1
    for suffisso, quanto in sorted(moltiplicatori.items(),
                                   key=lambda x: -len(x[0])):
        if testo.endswith(suffisso):
            fattore = quanto
            testo = testo[:-len(suffisso)]
            break

    testo = re.sub(r"[^0-9.,\-]", "", testo)
    if not testo:
        return None

    # Con un moltiplicatore il separatore e' per forza decimale ("12,3K").
    # Senza, e' per forza di migliaia ("12.345" o "12,345").
    if fattore > 1:
        testo = testo.replace(",", ".")
        pezzi = testo.split(".")
        if len(pezzi) > 2:
            testo = pezzi[0] + "." + "".join(pezzi[1:])
    else:
        testo = testo.replace(".", "").replace(",", "")

    try:
        return int(round(float(testo) * fattore))
    except ValueError:
        return None


def _normalizza_periodo(periodo: str) -> str:
    """"ultimi 7 giorni", "7 days", "7gg" diventano tutti "7 giorni".

    Serve perche' confrontare una rilevazione a 7 giorni con una a 28
    non vuol dire niente, e il periodo lo detta la pagina che V.O.I.D.
    ha davanti: va ridotto a una forma sola o il confronto non aggancia.
    """
    testo = (periodo or "").strip().lower()
    numeri = re.findall(r"\d+", testo)
    if numeri:
        return f"{numeri[0]} giorni"
    return testo or "7 giorni"


def _salva(periodo: str, misure: dict[str, int | None]) -> sqlite3.Row | None:
    """Scrive la rilevazione e restituisce quella precedente, se c'e'."""
    conn = _connessione()
    with _db_lucchetto:
        precedente = conn.execute(
            "SELECT * FROM rilevazioni WHERE periodo = ? "
            "ORDER BY quando DESC LIMIT 1", (periodo,)).fetchone()
        with conn:
            # Le colonne vengono da _MISURE, scritte qui dal codice e mai
            # dall'utente: comporle nel testo della query e' sicuro.
            colonne = ", ".join(_MISURE)
            segnaposto = ", ".join("?" for _ in range(len(_MISURE) + 2))
            conn.execute(
                f"INSERT INTO rilevazioni (quando, periodo, {colonne}) VALUES ({segnaposto})",
                (datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 periodo, *[misure.get(c) for c in _MISURE]))
    return precedente


def _quanto_fa(iso: str) -> str:
    """"6 giorni fa", "3 ore fa": il tempo detto come lo direbbe una persona."""
    try:
        allora = datetime.fromisoformat(iso)
    except ValueError:
        return "la volta scorsa"
    if allora.tzinfo is None:
        allora = allora.replace(tzinfo=timezone.utc)

    secondi = (datetime.now(timezone.utc) - allora).total_seconds()
    if secondi < 3600:
        return "meno di un'ora fa"
    if secondi < 86400:
        ore = int(secondi // 3600)
        return f"{ore} ora fa" if ore == 1 else f"{ore} ore fa"
    giorni = int(secondi // 86400)
    return "ieri" if giorni == 1 else f"{giorni} giorni fa"


def _confronta(periodo: str, misure: dict[str, int | None],
               precedente: sqlite3.Row | None) -> str:
    adesso = ", ".join(
        f"{misure[c]:,}".replace(",", ".") + f" {etichetta}"
        for c, etichetta in _MISURE.items() if misure.get(c) is not None)
    adesso = adesso or "nessun numero leggibile"

    if precedente is None:
        return (f"Segnato: su {periodo}, {adesso}. "
                f"E' la prima rilevazione, quindi non ho ancora niente con "
                f"cui confrontarla: dalla prossima ti dico come stai andando.")

    quando = _quanto_fa(precedente["quando"])
    variazioni: list[str] = []
    for colonna, etichetta in _MISURE.items():
        ora, prima = misure.get(colonna), precedente[colonna]
        if ora is None or prima is None:
            continue
        delta = ora - prima
        if delta == 0:
            # "senza variazioni" e non "fermi": le etichette sono maschili
            # e femminili (i commenti, le visualizzazioni), e una formula
            # sola che vada bene per tutte evita di far dire a V.O.I.D.
            # "visualizzazioni fermi".
            variazioni.append(f"{etichetta} senza variazioni")
            continue
        segno = "+" if delta > 0 else "-"
        quanti = f"{abs(delta):,}".replace(",", ".")
        percentuale = f" ({segno}{abs(delta) / prima * 100:.0f}%)" if prima else ""
        variazioni.append(f"{segno}{quanti} {etichetta}{percentuale}")

    if not variazioni:
        return (f"Segnato: su {periodo}, {adesso}. Non ho misure in comune "
                f"con la rilevazione di {quando}, quindi niente confronto.")

    return (f"Su {periodo}: {adesso}. "
            f"Rispetto a {quando}: " + ", ".join(variazioni) + ".")


def _storico(periodo: str | None, quante: int = 10) -> str:
    conn = _connessione()
    with _db_lucchetto:
        if periodo:
            righe = conn.execute(
                "SELECT * FROM rilevazioni WHERE periodo = ? "
                "ORDER BY quando DESC LIMIT ?", (periodo, quante)).fetchall()
        else:
            righe = conn.execute(
                "SELECT * FROM rilevazioni ORDER BY quando DESC LIMIT ?",
                (quante,)).fetchall()

    if not righe:
        return ("Non ho ancora nessuna rilevazione delle tue analitiche. "
                "Dimmi di aprire le analitiche di TikTok e me le segno.")

    voci = []
    for r in righe:
        numeri = ", ".join(
            f"{r[c]:,}".replace(",", ".") + f" {etichetta}"
            for c, etichetta in _MISURE.items() if r[c] is not None)
        voci.append(f"{_quanto_fa(r['quando'])} (su {r['periodo']}): {numeri}")

    return f"Ho {len(righe)} rilevazioni. " + " | ".join(voci)


# ══════════════════════════════════════════════════════════════════════
#  Leggere le analitiche: lo fa il codice, non la voce
# ══════════════════════════════════════════════════════════════════════
# La prima versione apriva la pagina e chiedeva al modello vocale di
# guardarla e passare i numeri. Il diario dice com'e' andata: la prima
# rilevazione e' stata salvata nello stesso secondo in cui partiva la
# scansione, cioe' prima che l'immagine esistesse. Il modello aveva
# chiamato cattura e salvataggio insieme, e i numeri li aveva scritti
# lui: 180.000 visualizzazioni, dove un minuto dopo lo schermo ne
# mostrava 33.000. E il danno non si fermava li': ogni confronto
# successivo veniva fatto contro quel numero inventato.
#
# Adesso i numeri non passano piu' dalla voce. Il codice porta davanti la
# finestra, fotografa solo quella e a piena risoluzione (lo scatto di
# screen_process viene ridotto a 1280x720, un quarto dei pixel di uno
# schermo 2560x1440), e chiede a Gemini di trascrivere i valori in uno
# schema fisso in cui "non si legge" ha un posto preciso: null. Se la
# pagina non ha finito di caricare si aspetta e si riprova; se non si
# legge niente, non si salva niente. Un numero che manca e'
# un'informazione; uno inventato e' un danno.

# Il piu' leggero per primo: sullo stesso scatto ha letto gli stessi
# numeri del modello grande in 2,6 secondi invece di 3,5. Gli altri
# entrano in gioco se il primo dice di vedere la pagina carica e non ne
# cava nemmeno un numero, oppure se e' pieno o senza quota: sul piano
# gratuito "troppa richiesta" (503) capita spesso, e prima bastava quello
# a far rinunciare a tutta la lettura (visto il 2026-09-15). Il terzo e'
# quello che nelle prove di quel giorno ha risposto sempre.
_MODELLI_LETTURA = ("gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3-flash-preview")


def _passeggero(e: Exception) -> bool:
    """Un errore che dipende dal modello di adesso, non dalla richiesta."""
    testo = str(e)
    return any(x in testo for x in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED",
                                    "overloaded", "high demand"))

# Prima di ogni tentativo. TikTok Studio disegna la pagina subito e i
# numeri qualche secondo dopo, ma quanto dopo cambia ogni volta:
# misurato non pronto a 4 secondi e pronto a 13. Aspettare a lungo una
# volta sola e' quindi la strategia sbagliata; si guarda presto e si
# riprova, perche' e' il modello stesso a dire se la pagina e' carica.
_ATTESE_LETTURA_S = (2.0, 2.5, 2.5, 3.0, 3.0)

# I follower NON stanno nella panoramica. Si e' visto dallo storico: su
# 14 rilevazioni, 14 con i follower vuoti e tutto il resto pieno. La
# panoramica di TikTok Studio mostra visualizzazioni dei video e del
# profilo, mi piace, commenti, condivisioni e ricompense; i follower sono
# nella scheda "Follower" (/tiktokstudio/analytics/followers), con i
# totali e i netti del periodo. Gemini, giustamente, rispondeva null
# invece di inventarli. Adesso si leggono tutte e due le pagine.
_URL_PANORAMICA = f"{_BASE}/tiktokstudio/analytics"
_URL_FOLLOWER = f"{_BASE}/tiktokstudio/analytics/followers"

_ISTRUZIONI_LETTURA = (
    "Questa e' la fotografia di una finestra di TikTok. Se mostra la "
    "panoramica delle analitiche di TikTok Studio, trascrivi i valori ESATTAMENTE come sono "
    "scritti, abbreviazioni comprese (per esempio '12,3K' o '1.240').\n"
    "Regole senza eccezioni:\n"
    "- se un valore non si vede, non si legge con certezza o sta ancora "
    "caricando, metti null;\n"
    "- non stimare, non arrotondare, non calcolare, non dedurre un valore "
    "da un altro;\n"
    "- 'visualizzazioni' sono le visualizzazioni dei video (post views), "
    "'visualizzazioni_profilo' quelle del profilo: non scambiarle;\n"
    "- 'periodo' e' l'intervallo selezionato, come e' scritto (per esempio "
    "'Ultimi 7 giorni');\n"
    "- pagina_analitiche=false se la finestra non mostra quella pagina; "
    "caricata=false se la pagina c'e' ma i numeri non sono ancora comparsi."
)

_ISTRUZIONI_FOLLOWER = (
    "Questa e' la fotografia di una finestra di TikTok. Se mostra la "
    "scheda Follower delle analitiche di TikTok Studio, trascrivi i valori "
    "ESATTAMENTE come sono scritti, abbreviazioni comprese.\n"
    "Regole senza eccezioni:\n"
    "- 'follower_totali' e' il numero grande sotto 'Follower totali';\n"
    "- 'follower_netti' e' il numero grande sotto 'Follower netti', con il "
    "segno meno se c'e'. NON la variazione piccola scritta sotto, con la "
    "freccia e la percentuale: quella e' il confronto col periodo prima;\n"
    "- se un valore non si vede, non si legge con certezza o sta ancora "
    "caricando, metti null; non stimare e non calcolare;\n"
    "- 'periodo' e' l'intervallo selezionato, come e' scritto;\n"
    "- pagina_follower=false se la finestra non mostra quella scheda; "
    "caricata=false se la scheda c'e' ma i numeri non sono ancora comparsi."
)


def _valore(gt, descrizione: str):
    return gt.Schema(type=gt.Type.STRING, nullable=True, description=descrizione)


def _schema_analitiche(gt):
    """Lo schema della panoramica: ogni numero puo' essere null, e deve.

    Niente follower: in questa pagina non ci sono, e un campo che la
    pagina non ha e' un invito a riempirlo con qualcos'altro.
    """
    return gt.Schema(
        type=gt.Type.OBJECT,
        properties={
            "pagina_analitiche": gt.Schema(type=gt.Type.BOOLEAN),
            "caricata": gt.Schema(type=gt.Type.BOOLEAN),
            "periodo": _valore(gt, "intervallo selezionato, come e' scritto"),
            "visualizzazioni": _valore(gt, "visualizzazioni dei video"),
            "visualizzazioni_profilo": _valore(gt, "visualizzazioni del profilo"),
            "mi_piace": _valore(gt, "mi piace"),
            "commenti": _valore(gt, "commenti"),
            "condivisioni": _valore(gt, "condivisioni"),
        },
        required=["pagina_analitiche", "caricata"],
    )


def _schema_follower(gt):
    """Lo schema della scheda Follower."""
    return gt.Schema(
        type=gt.Type.OBJECT,
        properties={
            "pagina_follower": gt.Schema(type=gt.Type.BOOLEAN),
            "caricata": gt.Schema(type=gt.Type.BOOLEAN),
            "periodo": _valore(gt, "intervallo selezionato, come e' scritto"),
            "follower_totali": _valore(gt, "il numero sotto 'Follower totali'"),
            "follower_netti": _valore(gt, "il numero grande sotto 'Follower netti', col segno"),
        },
        required=["pagina_follower", "caricata"],
    )


# Cosa leggere in ogni pagina: istruzioni, schema, il campo che dice "sono
# la pagina giusta", e i numeri che contano per dire "letta".
_PAGINE = {
    "panoramica": (_ISTRUZIONI_LETTURA, _schema_analitiche, "pagina_analitiche",
                   ("visualizzazioni", "mi_piace", "commenti", "condivisioni")),
    "follower": (_ISTRUZIONI_FOLLOWER, _schema_follower, "pagina_follower",
                 ("follower_totali", "follower_netti")),
}


def _fotografa_finestra() -> bytes | None:
    """La finestra TikTok, portata davanti e fotografata da sola, in PNG."""
    try:
        import mss
        import mss.tools
        import pygetwindow as gw
    except ImportError:
        return None

    # Prima quella aperta da V.O.I.D., che e' quella con le analitiche;
    # se non c'e', la finestra TikTok piu' in alto.
    finestra = None
    nostre = set(_finestre_nostre)
    for w in gw.getAllWindows():
        if w._hWnd in nostre:
            finestra = w
            break
    if finestra is None:
        finestra = _finestra_tiktok()
    if finestra is None:
        return None

    try:
        if getattr(finestra, "isMinimized", False):
            finestra.restore()
        finestra.activate()
    except Exception:
        pass
    time.sleep(0.4)                 # il tempo di ridisegnarsi davanti

    crea = getattr(mss, "MSS", None) or mss.mss
    with crea() as sct:
        # monitors[0] e' l'insieme di tutti gli schermi: la finestra puo'
        # stare su uno qualunque, e i bordi di Windows sporgono di qualche
        # pixel fuori dallo schermo quando e' ingrandita.
        s = sct.monitors[0]
        x0 = max(finestra.left, s["left"])
        y0 = max(finestra.top, s["top"])
        x1 = min(finestra.left + finestra.width, s["left"] + s["width"])
        y1 = min(finestra.top + finestra.height, s["top"] + s["height"])
        if x1 - x0 < 200 or y1 - y0 < 200:
            return None
        scatto = sct.grab({"left": x0, "top": y0,
                           "width": x1 - x0, "height": y1 - y0})
        return mss.tools.to_png(scatto.rgb, scatto.size)


def _trascrivi(png: bytes, modello: str, pagina: str = "panoramica") -> dict | str:
    """I valori letti dalla fotografia, o il motivo per cui non ci sono."""
    from google.genai import types as gt
    from config import get_config

    from core.client_ia import client_genai

    chiave = get_config().get("gemini_api_key")
    if not chiave:
        return "manca la chiave di Gemini in config/api_keys.json"

    # Il client resta in una variabile per tutta la chiamata: creato e
    # usato in una riga sola, Python lo raccoglie prima che la richiesta
    # parta, e la richiesta trova il client già chiuso (provato). Da qui
    # e' anche condiviso, quindi non lo raccoglie nessuno mai.
    istruzioni, schema, _, _ = _PAGINE[pagina]
    client = client_genai()
    risposta = client.models.generate_content(
        model=modello,
        contents=[gt.Part.from_bytes(data=png, mime_type="image/png"),
                  istruzioni],
        config=gt.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=schema(gt),
            temperature=0.0,
            # Nessuno strumento da chiamare: spenta, e con lei l'avviso
            # che la libreria stampa a ogni lettura.
            automatic_function_calling=gt.AutomaticFunctionCallingConfig(disable=True),
            # Alta: e' tutta questione di leggere cifre piccole.
            media_resolution=gt.MediaResolution.MEDIA_RESOLUTION_HIGH,
        ),
    )
    try:
        dati = json.loads(risposta.text or "")
    except ValueError:
        return "la risposta di Gemini non era leggibile"
    return dati if isinstance(dati, dict) else "la risposta di Gemini non era leggibile"


def _leggi_analitiche(pagina: str = "panoramica") -> tuple[dict | None, str]:
    """Legge una pagina delle analitiche dalla finestra.

    (valori, "") oppure (None, motivo).
    """
    _, _, campo_pagina, campi = _PAGINE[pagina]
    nome = "la panoramica delle analitiche" if pagina == "panoramica" else "la scheda Follower"
    motivo = "non ho trovato la finestra di TikTok"
    for tentativo, attesa in enumerate(_ATTESE_LETTURA_S, 1):
        time.sleep(attesa)
        png = _fotografa_finestra()
        if png is None:
            motivo = "non ho trovato la finestra di TikTok"
            continue
        dati = None
        for modello in _MODELLI_LETTURA:
            try:
                esito = _trascrivi(png, modello, pagina)
            except Exception as e:
                if not _passeggero(e):
                    return None, f"la lettura e' fallita ({type(e).__name__}: {e})"
                print(f"[tiktok] {modello} occupato, provo il prossimo")
                motivo = "i modelli di Gemini sono tutti occupati in questo momento"
                continue
            if isinstance(esito, str):
                motivo = esito
                break
            print(f"[tiktok] lettura {pagina} {tentativo} con {modello}: {esito}")
            dati = esito
            vede_ma_non_legge = (esito.get(campo_pagina)
                                 and esito.get("caricata")
                                 and all(_numero(esito.get(c)) is None
                                         for c in campi))
            if not vede_ma_non_legge:
                break
        if dati is None:
            continue

        if not dati.get(campo_pagina):
            motivo = f"nella finestra non c'e' {nome}"
        elif not dati.get("caricata"):
            motivo = f"{nome} non ha finito di caricare i numeri"
        elif all(_numero(dati.get(c)) is None for c in campi):
            motivo = "non riesco a leggere nessun numero con certezza"
        else:
            return dati, ""
    return None, motivo


# ══════════════════════════════════════════════════════════════════════
#  Lo strumento
# ══════════════════════════════════════════════════════════════════════

# Le azioni che aprono una pagina e basta: nome -> (indirizzo, risposta).
_APERTURE_SEMPLICI = {
    "open":      (f"{_BASE}/foryou",  "Ho aperto TikTok."),
    "feed":      (f"{_BASE}/foryou",  "Ho aperto il feed Per te."),
    "following": (f"{_BASE}/following", "Ho aperto i profili che segui."),
    "explore":   (f"{_BASE}/explore", "Ho aperto Esplora."),
    "upload":    (f"{_BASE}/upload",  "Ho aperto la pagina di caricamento. "
                                      "Il video caricalo tu: non pubblico "
                                      "niente a nome tuo."),
}

# Le azioni che premono un tasto: nome dell'azione -> nome del tasto.
_COMANDI = {
    "pause":    "pausa",
    "play":     "pausa",          # stesso tasto: e' un interruttore
    "next":     "successivo",
    "previous": "precedente",
    "mute":     "muto",
    "unmute":   "muto",
    "like":     "mi_piace",
    "forward":  "avanti",
    "rewind":   "indietro",
}


def tiktok_control(
    parameters: dict | None = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    azione = str(params.get("action", "open")).lower().strip()

    print(f"[tiktok] azione: {azione!r}")
    if player:
        try:
            player.write_log(f"[tiktok] {azione}")
        except Exception:
            pass

    # ── aprire una pagina ────────────────────────────────────────────
    if azione in _APERTURE_SEMPLICI:
        url, conferma = _APERTURE_SEMPLICI[azione]
        return conferma if _apri(url) else "Non sono riuscito ad aprire TikTok."

    if azione == "search":
        query = str(params.get("query", "")).strip()
        if not query:
            return "Cosa cerco su TikTok?"
        if not _apri(_url_ricerca(query)):
            return "Non sono riuscito ad aprire la ricerca."
        return f"Ho cercato '{query}' su TikTok."

    if azione == "profile":
        utente = str(params.get("user", "") or params.get("query", "")).strip()
        if not utente:
            return "Di chi vuoi vedere il profilo?"
        if not _apri(_url_profilo(utente)):
            return "Non sono riuscito ad aprire il profilo."
        return f"Ho aperto il profilo di {utente.lstrip('@')}."

    if azione == "video":
        riferimento = str(params.get("url", "") or params.get("query", "")).strip()
        if not riferimento:
            return "Quale video? Passami l'indirizzo."
        if not _apri(_url_video(riferimento)):
            return "Non sono riuscito ad aprire il video."
        return "Ho aperto il video."

    # ── le analitiche: le legge il codice, non la voce (vedi sopra) ──
    # In due tempi, e main.py li mette in fila: "analytics" apre la
    # pagina e torna subito, "analytics_leggi" fa il lavoro lento. Prima
    # erano una cosa sola, e V.O.I.D. restava muto per i sette-quindici
    # secondi in cui la pagina caricava e Gemini trascriveva: finche' uno
    # strumento non risponde, il modello non parla.
    if azione == "analytics":
        if not _apri(_URL_PANORAMICA):
            return "Non sono riuscito ad aprire le analitiche."
        return "Ho aperto le analitiche del tuo profilo su TikTok Studio."

    if azione in ("analytics_leggi", "analytics_read"):
        dati, motivo = _leggi_analitiche()
        if dati is None:
            return (f"Non ho segnato le analitiche: {motivo}. Non ho "
                    "salvato niente. Non riferire nessun numero: di' "
                    "all'utente che non sono riuscito a leggerli.")
        grezzo = str(dati.get("periodo") or "").strip()
        periodo = _normalizza_periodo(grezzo) if grezzo else "periodo non letto"
        misure = {c: _numero(dati.get(c)) for c in _MISURE}

        # Poi la scheda Follower, nella stessa finestra. Se non si legge si
        # salva lo stesso la panoramica: i follower restano vuoti, come
        # prima, ma il motivo si dice invece di tacerlo.
        nota_follower = ""
        if _apri(_URL_FOLLOWER):
            follower, motivo_follower = _leggi_analitiche("follower")
        else:
            follower, motivo_follower = None, "non sono riuscito ad aprire la scheda Follower"
        if follower is not None:
            misure["follower"] = _numero(follower.get("follower_totali"))
            misure["follower_netti"] = _numero(follower.get("follower_netti"))
        else:
            nota_follower = f" I follower non li ho letti: {motivo_follower}."
        try:
            precedente = _salva(periodo, misure)
        except sqlite3.DatabaseError as e:
            return f"Ho letto i numeri ma non sono riuscito a salvarli: {e}"
        # Se la scheda Follower non si e' letta proprio, il motivo lo dice
        # gia' nota_follower: ripeterlo qui farebbe sentire due volte la
        # stessa cosa.
        mancanti = [etichetta for c, etichetta in _MISURE.items()
                    if misure[c] is None
                    and not (follower is None and c in ("follower", "follower_netti"))]
        nota = (f" Non erano leggibili: {', '.join(mancanti)}; li lascio "
                f"vuoti invece di indovinarli." if mancanti else "")
        return (_confronta(periodo, misure, precedente) + nota + nota_follower +
                " I 'follower netti nel periodo' sono quelli guadagnati meno "
                "quelli persi nel periodo selezionato. Riferisci all'utente "
                "solo questi numeri, esattamente come sono scritti qui.")

    if azione == "analytics_history":
        periodo_grezzo = str(params.get("periodo", "")
                             or params.get("period", "")).strip()
        try:
            return _storico(_normalizza_periodo(periodo_grezzo)
                            if periodo_grezzo else None)
        except sqlite3.DatabaseError as e:
            return f"Non sono riuscito a leggere lo storico: {e}"

    if azione == "describe":
        if not _finestra_tiktok():
            return ("Non vedo una finestra di TikTok aperta. "
                    "Dimmi di aprirlo e poi richiedimelo.")
        _porta_davanti()
        return ("TikTok e' in primo piano. Adesso chiama screen_process "
                "per guardare lo schermo e raccontare cosa sta passando.")

    # ── i tasti ──────────────────────────────────────────────────────
    # Il mi piace e' l'unico che lascia un segno: pausa, muto e video
    # successivo si disfano da soli al tasto dopo, un mi piace resta sul
    # profilo e lo vede chi ha pubblicato il video. Per questo e' l'unico
    # che chiede il permesso prima, invece di partire e basta.
    if azione == "like" and not params.get("confirm"):
        return ("Il mi piace resta sul tuo profilo e lo vede chi ha "
                "pubblicato il video. Chiedi conferma all'utente e, se "
                "dice di si', richiamami con confirm=true. "
                "Se il video era gia' piaciuto, lo stesso comando lo toglie.")

    if azione in _COMANDI:
        return _premi(_COMANDI[azione])

    return (f"Non so fare '{azione}' su TikTok. "
            f"Posso: aprire, cercare, aprire un profilo o un video, "
            f"passare al successivo, mettere in pausa, togliere l'audio, "
            f"mettere mi piace, aprire le analitiche.")
