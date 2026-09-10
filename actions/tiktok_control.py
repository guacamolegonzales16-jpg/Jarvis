"""
actions/tiktok_control.py
--------------------------
TikTok, comandato dentro il browser dove sei gia' tu.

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

Qui si fa la cosa noiosa e solida: si apre un indirizzo nel browser
predefinito — quello dove la sessione c'e' gia' — e si comanda con i
tasti veri, gli stessi che premerebbe una mano. Dal lato di TikTok non
c'e' niente da riconoscere, perche' non c'e' niente di automatico:
c'e' una persona loggata e una tastiera.

I TASTI NON SI PREMONO ALLA CIECA
Un tasto va nella finestra che ha il fuoco, e se il fuoco ce l'ha il
documento su cui stavi scrivendo, "L" diventa una lettera nel tuo testo
invece di un mi-piace. Prima di premere qualunque cosa si cerca la
finestra di TikTok e la si porta davanti; se non c'e', non si preme
niente e lo si dice. Meglio non fare che fare altrove.

QUELLO CHE V.O.I.D. NON FA DA SOLO
Leggere le analitiche o raccontare cosa sta passando non si fa
smontando la pagina — cambierebbe al primo restyling di TikTok e
sarebbe di nuovo automazione riconoscibile. Si apre la pagina giusta e
poi si **guarda**, con la vista che V.O.I.D. ha gia' (screen_process).
Funziona anche quando TikTok rifa il sito da capo.
"""

from __future__ import annotations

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
#  Aprire un indirizzo nel browser dell'utente
# ══════════════════════════════════════════════════════════════════════

def _apri(url: str) -> bool:
    """Apre l'indirizzo nel browser predefinito, dove la sessione c'e'."""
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
            conn.execute(
                "INSERT INTO rilevazioni (quando, periodo, visualizzazioni, "
                "follower, mi_piace, commenti, condivisioni) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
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
            variazioni.append(f"{etichetta} fermi")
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

    # ── le due che finiscono con uno sguardo ─────────────────────────
    # Non si legge la pagina: si apre e poi la si guarda. Vale sia per
    # le analitiche sia per "cosa sta passando", ed e' l'unico modo che
    # non si rompe quando TikTok rifa il sito.
    if azione == "analytics":
        if not _apri(f"{_BASE}/tiktokstudio/analytics"):
            return "Non sono riuscito ad aprire le analitiche."
        return ("Ho aperto le analitiche del tuo profilo su TikTok Studio. "
                "Adesso chiama screen_process per guardare la pagina, poi "
                "richiamami con action='analytics_save' passando i numeri "
                "che hai letto (visualizzazioni, follower, mi_piace, "
                "commenti, condivisioni) e il periodo mostrato in alto, "
                "cosi' me li segno e ti dico com'e' cambiato rispetto "
                "all'ultima volta. Scrivi i numeri come li vedi: se c'e' "
                "scritto 12,3K passa '12,3K', li converto io.")

    if azione == "analytics_save":
        periodo = _normalizza_periodo(str(params.get("periodo", "")
                                          or params.get("period", "")))
        misure = {c: _numero(params.get(c)) for c in _MISURE}
        if all(v is None for v in misure.values()):
            return ("Non ho ricevuto nessun numero da segnare. Guarda la "
                    "pagina con screen_process e passami almeno una fra "
                    "visualizzazioni, follower, mi_piace, commenti, "
                    "condivisioni.")
        try:
            precedente = _salva(periodo, misure)
        except sqlite3.DatabaseError as e:
            return f"Non sono riuscito a salvare la rilevazione: {e}"
        return _confronta(periodo, misure, precedente)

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
