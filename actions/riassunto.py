"""
actions/riassunto.py
---------------------
"Riassumimi questo video", "di cosa parla questa pagina": V.O.I.D. guarda
cosa c'e' aperto nel browser e lo riassume a voce.

QUALE PAGINA
Chi dice "questo" intende quello che ha davanti, quindi l'indirizzo si
legge dalla barra del browser, e non con Ctrl+L e Ctrl+C: premere tasti
nel browser dell'utente e sporcargli gli appunti per leggere un indirizzo
sarebbe un prezzo alto per una lettura. Si usa UI Automation, la stessa
interfaccia che usano i lettori di schermo: chiede alla finestra il
contenuto della barra degli indirizzi senza toccare niente, in meno di
un secondo (misurato su Chrome, quasi tutto avvio di PowerShell). La finestra e' la prima fra i browser
nell'ordine di sovrapposizione di Windows, cioe' l'ultima usata.

I VIDEO LI GUARDA GEMINI
Per YouTube non serve scaricare niente ne' cercare i sottotitoli (che
molti video non hanno): Gemini accetta il link e guarda il video, audio
e immagini. Misurato sul piano gratuito: 4 s per un video di 20 secondi,
27 s per un TED talk di 14 minuti. Si chiede la risoluzione bassa e un
fotogramma ogni due secondi, perche' per riassumere conta quello che si
dice: un'ora di video costa cosi' meno di un terzo dei token, e resta
dentro la quota al minuto del piano gratuito.

LE PAGINE LE LEGGE QUI
Una pagina si scarica e se ne tiene il testo (articolo, o il corpo senza
menu, script e pie' di pagina): costa pochi token e non dipende da
nessuno strumento del modello. Se il testo e' troppo poco — pagine fatte
tutte in JavaScript, o dietro un accesso — si prova a farla leggere a
Gemini con url_context; se neanche cosi', lo si dice, e V.O.I.D. puo'
guardare lo schermo.

I MODELLI SONO SPESSO PIENI
Sul piano gratuito "troppa richiesta" (503) e' la risposta piu'
frequente: provando quattro modelli per un video, tre l'hanno data. Si
scende quindi lungo una catena, e un modello appena rifiutato si salta
per un po' invece di riaspettarlo a ogni richiesta.

Due cose rendono la catena piu' veloce, e tutte e due partono dallo
stesso fatto: il tempo peggiore non e' quello del modello che dice di
no — quello lo dice in un secondo — ma quello del modello che accetta la
richiesta e poi non finisce piu'.

1. TETTO CORTO SUI PRIMI. I tentativi che hanno un seguito durano al
   massimo TIMEOUT_PRIMI_MS: scaduto quello si passa al prossimo invece
   di restare fermi ad aspettarlo. L'ultimo della catena tiene il tetto
   pieno, perche' se sono pieni tutti conviene dare a uno il tempo di
   finire piuttosto che scendere per cinque e tornare a mani vuote. I
   lavori lunghi per natura (un video, un PDF intero) chiedono
   `lungo=True` e saltano il tetto corto.
2. L'ORDINE LO DECIDONO I LOG. Ogni richiesta lascia nel registro
   (core/registro_tool.py) modello, esito e durata; `catena()` mette
   davanti chi ha l'attesa attesa piu' bassa — la mediana di chi
   risponde divisa per quante volte risponde, cosi' un modello
   velocissimo che pero' e' pieno due volte su tre non sembra il
   migliore. Senza registro resta l'ordine scritto a mano in MODELLI.
"""

from __future__ import annotations

import base64
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

import httpx

# ── Modelli ───────────────────────────────────────────────────────────
# Il primo e' quello che oggi (2026-09-14) ha risposto sempre: tre su tre,
# mentre gemini-3.5-flash ha dato "pieno" cinque volte su cinque. Quale
# sia libero cambia di giorno in giorno; la catena e le pause servono a
# non doverlo sapere.
MODELLI = (
    "gemini-3-flash-preview",
    "gemini-3.5-flash",
    "gemini-flash-latest",
    "gemini-3.8-flash",
    # L'ultimo: il piu' leggero, meno preciso sulle cifre piccole, ma
    # meglio di niente. Al suo posto c'era gemini-2.5-flash, che dal
    # 2026-09-15 risponde 404 "no longer available to new users".
    "gemini-3.1-flash-lite",
)
# Quanto saltare un modello che ha appena detto "pieno" o "quota finita".
PAUSA_MODELLO_S = 120.0
# Chi ha solo sforato il tetto di tempo non ha rifiutato niente: si salta
# per poco, perche' fra mezzo minuto puo' essersi liberato.
PAUSA_MODELLO_LENTO_S = 45.0
# Chi ha finito la quota del giorno non la ritrova prima di qualche ora.
PAUSA_QUOTA_GIORNO_S = 3600.0
# Un video lungo si fa aspettare: sotto questo, anche la risposta buona
# verrebbe troncata.
TIMEOUT_GEMINI_MS = 150_000

# IL TEMPO CHE SI PERDE A INSISTERE COL PRIMO
# Un modello saturo di solito lo dice subito (503 in un secondo), ma non
# sempre: capita che accetti la richiesta e poi ci metta un'eternita', e
# con un solo tetto da 150 s tutta la catena resta ferma ad aspettare
# **lui**. Chi viene dopo sarebbe stato libero.
#
# Quindi i primi tentativi hanno un tetto corto: se entro quello non ha
# risposto, si passa al successivo invece di aspettare. L'ULTIMO della
# catena invece ha il tetto pieno — se sono pieni tutti, tanto vale dare
# a uno il tempo di finire davvero, altrimenti si scende per cinque
# modelli e non si porta a casa niente.
TIMEOUT_PRIMI_MS = 30_000
# Lavori che sono lunghi per natura (un video da guardare) non hanno un
# "veloce": li' il tetto corto taglierebbe le risposte buone.
TIMEOUT_LUNGO_MS = TIMEOUT_GEMINI_MS

# Ogni quanto rileggere dai log l'ordine della catena. Riordinare a ogni
# richiesta vorrebbe dire una query SQLite per riassunto: inutile, visto
# che l'ordine cambia nel giro di ore, non di secondi.
RIORDINO_OGNI_S = 900.0
# Su quanti giorni di registro si decide l'ordine. Poco: quale modello sia
# libero cambia di settimana in settimana, e un mese fa non dice piu'
# niente su stasera.
GIORNI_CLASSIFICA = 14

# ── Pagine ────────────────────────────────────────────────────────────
TIMEOUT_PAGINA = 20
# Oltre, e' un file e non una pagina: non si scarica.
BYTE_MASSIMI = 8 * 1024 * 1024
# Quanto testo mandare al modello: un articolo lunghissimo ci sta, un
# intero manuale no — e a voce non se ne riassume comunque di piu'.
CARATTERI_MASSIMI = 120_000
# Sotto questo il testo estratto non e' la pagina: e' un "abilita
# JavaScript" o una schermata d'accesso.
CARATTERI_MINIMI = 400

# Prima ci si presenta per quello che si e', poi da browser. Misurato:
# Wikipedia rifiuta con 403 chi si spaccia per Chrome senza esserlo, e
# anche un programma che dice solo il proprio nome: vuole un recapito,
# e il link al progetto basta. ANSA, Corriere e Repubblica accettano
# tutti e due. Il browser resta come secondo tentativo per i siti che
# vogliono solo quello.
INTESTAZIONI_PAGINA = (
    {"User-Agent": "VOID/1.0 (assistente vocale personale; +https://github.com/guacamolegonzales16-jpg/Jarvis)",
     "Accept-Language": "it-IT,it;q=0.9,en;q=0.8"},
    {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"),
     "Accept-Language": "it-IT,it;q=0.9,en;q=0.8"},
)

# ── Video ─────────────────────────────────────────────────────────────
FOTOGRAMMI_AL_SECONDO = 0.5

# ── Browser ───────────────────────────────────────────────────────────
BROWSER = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe",
           "opera.exe", "vivaldi.exe", "arc.exe"}
# Quante finestre di browser guardare prima di arrendersi.
FINESTRE_DA_GUARDARE = 3

_PAUSE: dict[str, float] = {}
# I modelli che hanno finito la quota del giorno, e fino a quando (monotonic).
_FINITI_OGGI: dict[str, float] = {}


class RiassuntoError(RuntimeError):
    """Errore con un messaggio già comprensibile all'utente."""


class PaginaChiusa(RiassuntoError):
    """La pagina non si lascia scaricare: resta da provare url_context."""


class ModelliOccupati(RiassuntoError):
    """Nessun modello disponibile. Non dice niente sul contenuto: non va
    scambiato per "questa pagina non si legge"."""


class QuotaFinita(ModelliOccupati):
    """Tutti i modelli hanno finito la quota del giorno: riprovare fra un
    minuto non serve, e chi aspetterebbe deve arrendersi subito."""


@dataclass
class Da_riassumere:
    url: str
    titolo: str
    video: bool


# ══════════════════════════════════════════════════════════════════════
#  Indirizzi
# ══════════════════════════════════════════════════════════════════════

def normalizza_url(testo: str) -> str | None:
    """Un indirizzo utilizzabile, o None.

    Chrome nella barra nasconde "https://" ("youtube.com/watch?v=..."), e
    chi detta un indirizzo non lo dice mai: si aggiunge. Del testo con
    spazi non e' un indirizzo ma una ricerca scritta nella barra.
    """
    t = (testo or "").strip()
    if not t or " " in t:
        return None
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", t):
        t = "https://" + t
    p = urlparse(t)
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    if "." not in p.hostname and p.hostname != "localhost":
        return None
    return t


_ID_VIDEO = re.compile(r"^[A-Za-z0-9_-]{11}$")


def video_youtube(url: str) -> str | None:
    """L'indirizzo canonico del video, se `url` è un video YouTube."""
    p = urlparse(url)
    host = (p.hostname or "").lower()
    candidato = ""
    if host == "youtu.be":
        candidato = p.path.strip("/").split("/")[0]
    elif host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        if p.path == "/watch":
            candidato = (parse_qs(p.query).get("v") or [""])[0]
        else:
            m = re.match(r"^/(?:shorts|embed|live|v)/([^/?#]+)", p.path)
            candidato = m.group(1) if m else ""
    if _ID_VIDEO.match(candidato):
        return f"https://www.youtube.com/watch?v={candidato}"
    return None


def titolo_da_finestra(titolo: str) -> str:
    """"Il gatto - Wikipedia - Google Chrome" → "Il gatto - Wikipedia".

    YouTube aggiunge anche " - YouTube", e davanti un "(3)" di notifiche.
    """
    # Edge mette uno spazio a larghezza zero dentro "Microsoft Edge".
    t = re.sub(r"\s+[-—]\s+(Google Chrome|Microsoft\u200b? Edge|Mozilla Firefox|Brave|Opera|Vivaldi)$",
               "", titolo.strip())
    t = re.sub(r"^\(\d+\)\s+", "", t)
    t = re.sub(r"\s+[-—]\s+YouTube$", "", t)
    # Edge: "Il gatto e altre 3 pagine - Personale - Microsoft Edge".
    t = re.sub(r"\s+e altre \d+ pagine.*$", "", t)
    return t.strip()


# ══════════════════════════════════════════════════════════════════════
#  Il browser aperto
# ══════════════════════════════════════════════════════════════════════

# Per ogni finestra cerca il primo campo di testo, che in tutti i browser
# moderni e' la barra degli indirizzi, e ne legge il valore: una riga per
# finestra. Per nome non si puo' cercare: il nome cambia con la lingua
# ("Barra degli indirizzi e di ricerca" in italiano).
#
# Tutte le finestre in un solo PowerShell: l'avvio costa da solo mezzo
# secondo, e leggerne tre una per volta lo triplicherebbe. La prima
# richiesta a un Chrome appena aperto e' comunque lenta (misurati ~6 s):
# Chrome costruisce l'albero per l'accessibilita' solo quando qualcuno lo
# chiede. Dalla seconda, meno di un secondo.
_SCRIPT_BARRE = r"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$cond = New-Object Windows.Automation.PropertyCondition(
    [Windows.Automation.AutomationElement]::ControlTypeProperty,
    [Windows.Automation.ControlType]::Edit)
foreach ($h in @({hwnds})) {
    $valore = ""
    try {
        $win = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]$h)
        $edit = $win.FindFirst([Windows.Automation.TreeScope]::Descendants, $cond)
        if ($edit) {
            $vp = $edit.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)
            $valore = $vp.Current.Value -replace "[\r\n]", " "
        }
    } catch { }
    [Console]::Out.WriteLine($valore)
}
"""


def indirizzi_nelle_barre(hwnds: list[int]) -> list[str]:
    """Il testo della barra degli indirizzi di ogni finestra ("" se non c'è)."""
    if not hwnds:
        return []
    script = _SCRIPT_BARRE.replace("{hwnds}", ",".join(str(int(h)) for h in hwnds))
    codificato = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", codificato],
            capture_output=True, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return [""] * len(hwnds)
    righe = r.stdout.decode("utf-8", errors="replace").splitlines()
    return [(righe[i].strip() if i < len(righe) else "") for i in range(len(hwnds))]


def finestre_browser() -> list[tuple[int, str]]:
    """Le finestre dei browser: (hwnd, titolo).

    Prima quelle visibili, poi quelle ridotte a icona — chi ascolta un
    video col browser ridotto e chiede di riassumerlo intende quello —
    e in ciascun gruppo nell'ordine di sovrapposizione di Windows, che
    mette per prima l'ultima finestra usata.
    """
    if sys.platform != "win32":
        return []
    import psutil
    import win32gui
    import win32process

    visibili: list[tuple[int, str]] = []
    ridotte: list[tuple[int, str]] = []

    def guarda(hwnd: int, _: Any) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        titolo = win32gui.GetWindowText(hwnd)
        if not titolo:
            return True
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            nome = psutil.Process(pid).name().lower()
        except (psutil.Error, OSError):
            return True
        if nome in BROWSER:
            (ridotte if win32gui.IsIconic(hwnd) else visibili).append((hwnd, titolo))
        return True

    win32gui.EnumWindows(guarda, None)
    return visibili + ridotte


def pagina_aperta() -> Da_riassumere | None:
    """La pagina che l'utente ha davanti nel browser, se ce n'è una."""
    finestre = finestre_browser()[:FINESTRE_DA_GUARDARE]
    for (_, titolo), barra in zip(finestre, indirizzi_nelle_barre([h for h, _ in finestre]), strict=True):
        url = normalizza_url(barra)
        if url:
            video = video_youtube(url)
            return Da_riassumere(video or url, titolo_da_finestra(titolo), video is not None)
    return None


# ══════════════════════════════════════════════════════════════════════
#  Testo di una pagina
# ══════════════════════════════════════════════════════════════════════

_BLOCCHI = ("p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "pre",
            "blockquote", "div", "section", "article", "br", "dd", "dt", "figcaption")
_RUMORE = ("script", "style", "noscript", "svg", "nav", "header", "footer",
           "aside", "form", "iframe", "button", "template")


_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]+)""", re.IGNORECASE)


def decodifica(dati: bytes) -> str:
    """I byte di una pagina come testo.

    Non si lascia fare a lxml: senza una codifica dichiarata ripiega su
    latin-1, e una pagina UTF-8 che non la dichiara diventa "Ã¨" al posto
    di "è". Si guarda prima la codifica scritta nella pagina, poi si
    prova UTF-8 (che fallisce subito se non lo e'), e solo dopo si
    ripiega su Windows-1252, il latin-1 che usano davvero i siti vecchi.
    """
    trovata = _META_CHARSET.search(dati[:4096])
    if trovata:
        try:
            return dati.decode(trovata.group(1).decode("ascii"), errors="replace")
        except LookupError:
            pass
    try:
        return dati.decode("utf-8")
    except UnicodeDecodeError:
        return dati.decode("cp1252", errors="replace")


def testo_pagina(html_testo: str | bytes) -> tuple[str, str]:
    """(titolo, testo) di una pagina HTML, senza menu, script e contorno.

    Se c'e' un <article> o un <main> con abbastanza testo si prende
    quello: e' dove i siti mettono il contenuto, e il resto e' contorno.
    """
    import lxml.html
    import lxml.etree as etree

    testo_html = decodifica(html_testo) if isinstance(html_testo, bytes) else html_testo
    # lxml rifiuta una stringa che si dichiara XML con una codifica: la
    # codifica e' gia' stata applicata, la dichiarazione non serve piu'.
    testo_html = re.sub(r"^\s*<\?xml[^>]*\?>", "", testo_html)
    if not testo_html.strip():
        return "", ""
    try:
        radice = lxml.html.fromstring(testo_html)
    except (ValueError, TypeError, etree.ParserError):
        return "", ""
    titolo = " ".join((radice.findtext(".//title") or "").split())
    for el in radice.iter(*_RUMORE):
        el.drop_tree()
    # Gli a capo del sorgente HTML non sono a capo del testo: dentro un
    # paragrafo diventano spazi. Solo <pre> li tiene.
    for el in radice.iter():
        if not isinstance(el.tag, str) or el.tag == "pre":
            continue
        if el.text:
            el.text = re.sub(r"\s+", " ", el.text)
        if el.tail:
            el.tail = re.sub(r"\s+", " ", el.tail)
    # text_content() attacca i blocchi l'uno all'altro ("TitoloPrimo
    # paragrafo"): un a capo dopo ogni blocco li tiene separati.
    for el in radice.iter(*_BLOCCHI):
        el.tail = "\n" + (el.tail or "")

    def pulito(el: Any) -> str:
        righe = (" ".join(r.split()) for r in el.text_content().splitlines())
        return "\n".join(r for r in righe if r)

    candidati = [pulito(el) for el in radice.xpath("//article | //main | //*[@role='main']")]
    migliore = max(candidati, key=len, default="")
    if len(migliore) < CARATTERI_MINIMI:
        corpo = radice.find(".//body")
        migliore = pulito(corpo if corpo is not None else radice)
    return titolo, migliore


def scarica(url: str) -> tuple[str, bytes, str]:
    """(tipo di contenuto, byte, indirizzo finale).

    Si prova prima presentandosi per quello che si e', poi da browser: i
    siti che rifiutano l'uno di solito accettano l'altro (vedi
    INTESTAZIONI_PAGINA). Se la pagina rifiuta entrambi, PaginaChiusa.
    """
    rifiuto = 0
    for intestazioni in INTESTAZIONI_PAGINA:
        try:
            with httpx.Client(headers=intestazioni, timeout=TIMEOUT_PAGINA,
                              follow_redirects=True) as c:
                with c.stream("GET", url) as r:
                    if r.status_code in (401, 403, 429):
                        rifiuto = r.status_code
                        continue
                    if r.status_code >= 400:
                        raise RiassuntoError(f"La pagina risponde con un errore {r.status_code}.")
                    dati = bytearray()
                    for pezzo in r.iter_bytes():
                        dati.extend(pezzo)
                        if len(dati) > BYTE_MASSIMI:
                            raise RiassuntoError("È un file troppo grande per riassumerlo.")
                    tipo = r.headers.get("content-type", "").split(";")[0].strip().lower()
                    return tipo, bytes(dati), str(r.url)
        except httpx.HTTPError as e:
            raise RiassuntoError(f"Non riesco a scaricare la pagina ({type(e).__name__}).") from None
    raise PaginaChiusa(f"La pagina rifiuta di farsi scaricare (errore {rifiuto}).")


# ══════════════════════════════════════════════════════════════════════
#  Gemini
# ══════════════════════════════════════════════════════════════════════

def istruzioni(dettaglio: str, domanda: str, titolo: str, video: bool) -> str:
    cosa = "il video" if video else "la pagina"
    if domanda:
        compito = (f"L'utente ha chiesto, a proposito di {cosa}: «{domanda}». "
                   f"Rispondi a questa domanda usando solo il contenuto di {cosa}. "
                   f"Se {cosa} non ne parla, dillo chiaramente.")
    elif dettaglio == "dettagliato":
        compito = (f"Riassumi {cosa} in modo completo: di cosa parla, poi i punti "
                   "principali nell'ordine in cui arrivano, con i dati e gli esempi "
                   "che contano. Al massimo una ventina di frasi.")
    else:
        # "Al massimo" da solo il modello lo prende per un obiettivo: un
        # video di diciannove secondi tornava in sei frasi (misurato).
        compito = (f"Riassumi {cosa} in breve: prima in una frase di cosa parla, poi "
                   "le cose più importanti. Al massimo sei o sette frasi, ma "
                   "proporzionate al contenuto: se c'è poco da dire, bastano una o "
                   "due frasi.")
    return (
        f"{compito}\n\n"
        f"Titolo: {titolo or 'non noto'}.\n"
        "Il testo verrà letto ad alta voce da un assistente vocale, quindi:\n"
        "- scrivi in italiano, in frasi discorsive, senza elenchi puntati, "
        "titoli, grassetti o markdown;\n"
        "- niente link, niente minutaggi, niente note fra parentesi;\n"
        "- non inventare niente che non ci sia; se una cosa non è chiara, dillo;\n"
        "- entra subito nel merito: non cominciare con 'questo video' o "
        "'in questa pagina'.\n"
        + ("- se è un video senza parlato (musica, gameplay) descrivi cosa si "
           "vede e si sente.\n" if video else "")
    )


def _client(timeout_ms: int = TIMEOUT_GEMINI_MS) -> Any:
    from core.client_ia import client_genai

    return client_genai(timeout_ms)


# L'ordine della catena, com'e' adesso, e quando e' stato deciso.
_ordine: tuple[str, ...] = MODELLI
_ordine_deciso: float = 0.0


def catena(adesso: float | None = None) -> tuple[str, ...]:
    """I modelli da provare, nell'ordine che i log dicono essere il migliore.

    Davanti va chi risponde piu' spesso e piu' in fretta — cioe' chi ha
    l'attesa attesa piu' bassa (vedi `statistiche_modelli`): la mediana di
    chi risponde divisa per quante volte risponde. Un modello velocissimo
    che pero' dice "pieno" due volte su tre costa in media tre tentativi,
    e quel costo va contato.

    Senza registro, o senza abbastanza richieste, resta l'ordine scritto
    in MODELLI: era una misura anche quello, fatta a mano il 2026-09-14.
    """
    global _ordine, _ordine_deciso
    ora = time.monotonic() if adesso is None else adesso
    if _ordine_deciso and (ora - _ordine_deciso) < RIORDINO_OGNI_S:
        return _ordine
    try:
        from core.registro_tool import registro

        nuovo = registro().ordina_modelli(MODELLI, GIORNI_CLASSIFICA)
    except Exception as e:  # noqa: BLE001 — senza registro si va avanti lo stesso
        print(f"[Riassunto] ordine dei modelli dai log non disponibile: {e}")
        nuovo = MODELLI
    if nuovo and set(nuovo) == set(MODELLI):
        if nuovo != _ordine:
            print(f"[Riassunto] catena: {' → '.join(nuovo)}")
        _ordine = nuovo
    _ordine_deciso = ora
    return _ordine


def dimentica_ordine() -> None:
    """Rilegge l'ordine alla prossima richiesta (test, e cambi di giornata)."""
    global _ordine, _ordine_deciso
    _ordine, _ordine_deciso = MODELLI, 0.0


def _motivo(e: Exception) -> str:
    testo = str(e)
    if "429" in testo or "RESOURCE_EXHAUSTED" in testo:
        return "quota"
    # 504 e' il modello che non ha finito in tempo: e' carico, non e' la
    # richiesta a essere sbagliata (visto con la fotografia di due pagine
    # di libro a 2560x1440). Il modello dopo puo' farcela.
    if ("503" in testo or "UNAVAILABLE" in testo or "overloaded" in testo.lower()
            or "504" in testo or "DEADLINE_EXCEEDED" in testo):
        return "pieno"
    # Il tetto di tempo scaduto (TIMEOUT_PRIMI_MS). Non e' un errore del
    # contenuto: e' questo modello che adesso non ce la fa, e il prossimo
    # della catena puo' farcela. Senza questo ramo finiva in "altro" e la
    # catena si fermava al primo lento — cioe' il tetto corto avrebbe
    # peggiorato le cose invece di migliorarle.
    if ("timeout" in testo.lower() or "timed out" in testo.lower()
            or isinstance(e, (TimeoutError, httpx.TimeoutException))):
        return "lento"
    if "404" in testo or "not found" in testo.lower():
        return "inesistente"
    return "altro"


def genera(contenuto: Any, config: Any = None,
           controllo: Callable[[Any], None] | None = None,
           lungo: bool = False) -> str:
    """Il testo generato dal primo modello della catena che risponde.

    Si scende di modello quando uno e' pieno, ha finito la quota o non
    esiste piu'. Qualunque altro errore e' del contenuto (video privato,
    troppo lungo) e cambiare modello non lo risolverebbe: si ferma li'.
    `controllo` guarda la risposta intera e solleva RiassuntoError se non
    va bene anche quando c'e' del testo.

    `lungo` per i lavori che sono lenti per natura (guardare un video):
    li' il tetto corto sui primi tentativi taglierebbe le risposte buone,
    quindi non si applica.

    Ogni richiesta lascia una riga nel registro (modello, esito, durata):
    e' da quelle che `catena()` decide chi provare per primo la volta
    dopo.
    """
    from core.registro_tool import ERRORE, OK, registra_modello

    adesso = time.monotonic()
    ordine = catena()
    disponibili = [m for m in ordine if _PAUSE.get(m, 0.0) <= adesso] or list(ordine)
    ultimo: Exception | None = None
    for posto, modello in enumerate(disponibili):
        # L'ultimo della catena ha il tetto pieno: se sono pieni tutti,
        # meglio aspettarne uno che scendere per cinque e tornare a mani
        # vuote.
        ultimo_tentativo = posto == len(disponibili) - 1
        tetto = TIMEOUT_LUNGO_MS if (lungo or ultimo_tentativo) else TIMEOUT_PRIMI_MS
        partito = time.monotonic()
        try:
            r = _chiedi(_client(tetto), modello, contenuto, config)
        except Exception as e:  # noqa: BLE001 — l'SDK non ha una gerarchia utile
            durata = (time.monotonic() - partito) * 1000.0
            motivo = _motivo(e)
            registra_modello(modello, ERRORE if motivo == "altro" else motivo, durata)
            print(f"[Riassunto] {modello}: {motivo} in {durata / 1000:.1f}s — {str(e)[:120]}")
            if motivo == "altro":
                raise RiassuntoError(_spiega_errore(e)) from None
            # Un tetto scaduto non e' colpa del modello in eterno: la
            # pausa la merita lo stesso (adesso e' lento), ma corta.
            _PAUSE[modello] = time.monotonic() + _pausa(e)
            if _quota_del_giorno(e):
                _FINITI_OGGI[modello] = _PAUSE[modello]
            ultimo = e
            continue
        durata = (time.monotonic() - partito) * 1000.0
        if controllo is not None:
            controllo(r)
        testo = (r.text or "").strip()
        if testo:
            registra_modello(modello, OK, durata)
            print(f"[Riassunto] {modello}: risposto in {durata / 1000:.1f}s")
            _FINITI_OGGI.pop(modello, None)
            return testo
        registra_modello(modello, ERRORE, durata)
        raise RiassuntoError("Gemini ha risposto senza dire niente.")
    finita = quota_finita_per_oggi()
    if finita:
        raise QuotaFinita(finita)
    # Visto il 2026-09-15 alle 19:28: quattro modelli senza quota del giorno
    # e il quinto pieno. Dire "tutti occupati, riprova fra un minuto" era
    # falso a meta': fra un minuto ne sarebbe tornato al massimo uno.
    esauriti = sum(t > time.monotonic() for t in _FINITI_OGGI.values())
    if esauriti:
        raise ModelliOccupati(
            f"Ho finito la quota gratuita di oggi su {esauriti} modelli di Gemini su {len(MODELLI)}, e quelli "
            f"rimasti sono pieni: riprova fra qualche minuto, altrimenti la quota torna {_quando_torna()}.")
    if ultimo is not None and _motivo(ultimo) == "quota":
        raise ModelliOccupati("Ho finito la quota gratuita di Gemini per adesso: riprova fra un po'.")
    raise ModelliOccupati("I modelli di Gemini sono tutti occupati in questo momento: riprova fra un minuto.")


def _chiedi(client: Any, modello: str, contenuto: Any, config: Any) -> Any:
    """Una richiesta; senza thinking_config se il modello non lo conosce.

    Chi chiama chiede di pensare poco per andare veloce (una trascrizione
    non ha bisogno di ragionamento lungo). Un modello della catena che non
    accetta l'impostazione rifiuterebbe la richiesta come sbagliata, e la
    catena si fermerebbe li': si riprova lo stesso modello senza.
    """
    try:
        return client.models.generate_content(model=modello, contents=contenuto, config=config)
    except Exception as e:  # noqa: BLE001
        testo = str(e).lower()
        if (getattr(config, "thinking_config", None) is not None and "thinking" in testo
                and ("400" in testo or "invalid_argument" in testo)):
            senza = config.model_copy(update={"thinking_config": None})
            return client.models.generate_content(model=modello, contents=contenuto, config=senza)
        raise


def _quota_del_giorno(e: Exception) -> bool:
    """Il 429 della quota giornaliera, non quello dei troppi al minuto.

    Sul piano gratuito sono 20 richieste al giorno per modello (visto il
    2026-09-15: "GenerateRequestsPerDayPerProjectPerModel-FreeTier, limit:
    20"). Quando e' finita non torna fra un minuto, anche se il messaggio
    dice "retry in 50s": aspettare e' solo tempo buttato.
    """
    testo = str(e)
    return _motivo(e) == "quota" and "PerDay" in testo


def _rinnovo_quota() -> Any:
    """Quando torna la quota del giorno: a mezzanotte del Pacifico, ora locale.

    Google la azzera a mezzanotte di Los Angeles, cioe' alle 9 del mattino
    in Italia (alle 8 quando l'ora legale cambia in date diverse).
    """
    from datetime import datetime, timedelta
    try:
        from zoneinfo import ZoneInfo
        la = datetime.now(ZoneInfo("America/Los_Angeles"))
    except Exception:  # noqa: BLE001 — senza fusi orari si resta sul generico
        return None
    mezzanotte = (la + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return mezzanotte.astimezone()


def _quando_torna() -> str:
    rinnovo = _rinnovo_quota()
    if rinnovo is None:
        return "domani"
    from datetime import datetime
    giorno = "oggi" if rinnovo.date() == datetime.now().date() else "domani"
    return f"{giorno} alle {rinnovo.strftime('%H:%M')}"


def quota_finita_per_oggi() -> str | None:
    """Il messaggio da dire se tutti i modelli hanno finito la quota del
    giorno (da quello che si e' visto finora in questo processo), o None.

    Serve a chi sta per cominciare un lavoro lungo: saperlo prima evita di
    sfogliare il libro per niente.
    """
    adesso = time.monotonic()
    if all(_FINITI_OGGI.get(m, 0.0) > adesso for m in MODELLI):
        return f"ho finito la quota gratuita di Gemini per oggi: torna {_quando_torna()}"
    return None


def _pausa(e: Exception) -> float:
    """Per quanto saltare il modello che ha appena rifiutato."""
    if _quota_del_giorno(e):
        rinnovo = _rinnovo_quota()
        if rinnovo is not None:
            from datetime import datetime
            return max(60.0, min((rinnovo - datetime.now().astimezone()).total_seconds(), 86400.0))
        return PAUSA_QUOTA_GIORNO_S
    if _motivo(e) == "quota":
        # Troppe al minuto: Google dice quanto aspettare.
        dopo = re.search(r"retry in (\d+(?:\.\d+)?)s", str(e))
        if dopo:
            return min(max(float(dopo.group(1)), 5.0), PAUSA_MODELLO_S)
    if _motivo(e) == "lento":
        # Non ha rifiutato: ci ha messo troppo. Fra mezzo minuto puo'
        # essersi liberato, e metterlo in castigo due minuti come un
        # "pieno" toglierebbe dalla catena un modello che funziona.
        return PAUSA_MODELLO_LENTO_S
    return PAUSA_MODELLO_S


def _spiega_errore(e: Exception) -> str:
    testo = str(e).lower()
    if "private" in testo or "unavailable video" in testo or "permission" in testo:
        return "Il video non è accessibile: è privato, rimosso o limitato."
    if "too long" in testo or "exceeds" in testo or "token" in testo:
        return "Il contenuto è troppo lungo per riassumerlo tutto in una volta."
    return f"Gemini non è riuscito a leggerlo ({str(e).splitlines()[0][:120]})."


# ══════════════════════════════════════════════════════════════════════
#  Riassunti
# ══════════════════════════════════════════════════════════════════════

def riassumi_video(cosa: Da_riassumere, dettaglio: str, domanda: str) -> str:
    from google.genai import types

    parti = types.Content(parts=[
        types.Part(file_data=types.FileData(file_uri=cosa.url),
                   video_metadata=types.VideoMetadata(fps=FOTOGRAMMI_AL_SECONDO)),
        types.Part(text=istruzioni(dettaglio, domanda, cosa.titolo, video=True)),
    ])
    config = types.GenerateContentConfig(media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW)
    # Guardare un video e' lento per natura: qui il tetto corto dei primi
    # tentativi taglierebbe le risposte buone, non i modelli saturi.
    return genera(parti, config, lungo=True)


def riassumi_pagina(cosa: Da_riassumere, dettaglio: str, domanda: str) -> str:
    from google.genai import types

    finale = cosa.url
    try:
        tipo, dati, finale = scarica(cosa.url)
    except PaginaChiusa:
        tipo, dati = "", b""

    if tipo == "application/pdf" or (dati and finale.lower().endswith(".pdf")):
        parti = types.Content(parts=[
            types.Part.from_bytes(data=dati, mime_type="application/pdf"),
            types.Part(text=istruzioni(dettaglio, domanda, cosa.titolo, video=False)),
        ])
        # Un PDF intero e' come un video: si lascia il tempo di leggerlo.
        return genera(parti, lungo=True)

    titolo, testo = testo_pagina(dati) if dati else ("", "")
    cosa.titolo = cosa.titolo or titolo
    if len(testo) >= CARATTERI_MINIMI:
        testo = testo[:CARATTERI_MASSIMI]
        return genera(f"{istruzioni(dettaglio, domanda, cosa.titolo, video=False)}\n"
                      f"--- CONTENUTO DELLA PAGINA ({finale}) ---\n{testo}")

    # Rifiutata, o troppo poco testo: pagina costruita in JavaScript, o
    # dietro un accesso. Gemini con url_context a volte la legge lo stesso.
    try:
        return genera(f"{istruzioni(dettaglio, domanda, cosa.titolo, video=False)}\n"
                      f"Pagina da leggere: {finale}",
                      types.GenerateContentConfig(tools=[types.Tool(url_context=types.UrlContext())]),
                      controllo=_letta_davvero)
    except ModelliOccupati:
        raise
    except RiassuntoError:
        raise RiassuntoError(
            "Non riesco a leggere questa pagina da fuori: o serve l'accesso, o è "
            "fatta tutta in JavaScript. Posso guardare lo schermo, invece.") from None


def _letta_davvero(risposta: Any) -> None:
    """Con url_context il modello risponde anche quando la pagina non l'ha
    aperta ("non riesco ad accedere al link..."), e quel testo verrebbe
    letto come fosse il riassunto. Conta solo se il recupero e' riuscito."""
    for candidato in getattr(risposta, "candidates", None) or []:
        meta = getattr(candidato, "url_context_metadata", None)
        for u in getattr(meta, "url_metadata", None) or []:
            if "SUCCESS" in str(getattr(u, "url_retrieval_status", "")):
                return
    raise RiassuntoError("pagina non recuperata da url_context")


def prepara(parameters: dict | None) -> Da_riassumere | str:
    """Cosa riassumere, oppure il messaggio che spiega perché non si può.

    E' la parte veloce (un secondo al piu'): la fa main.py prima di
    rispondere, cosi' un "non vedo nessuna pagina" arriva subito invece
    che dopo trenta secondi di attesa.
    """
    args = parameters or {}
    grezzo = str(args.get("url", "") or "").strip()
    if grezzo:
        url = normalizza_url(grezzo)
        if not url:
            return f"«{grezzo}» non sembra un indirizzo web."
        video = video_youtube(url)
        return Da_riassumere(video or url, "", video is not None)

    try:
        aperta = pagina_aperta()
    except Exception as e:  # noqa: BLE001 — UI Automation e' fragile, non deve far cadere lo strumento
        print(f"[Riassunto] lettura del browser fallita: {e}")
        aperta = None
    if aperta is None:
        return ("Non vedo nessuna pagina aperta nel browser: apri il video o la "
                "pagina, oppure dimmi l'indirizzo.")
    return aperta


def titolo_video(url: str) -> str:
    """Il titolo di un video YouTube, dal servizio oEmbed (niente chiave)."""
    try:
        r = httpx.get("https://www.youtube.com/oembed",
                      params={"url": url, "format": "json"}, timeout=8)
        if r.status_code == 200:
            return str(r.json().get("title", "") or "")
    except (httpx.HTTPError, ValueError):
        pass
    return ""


def esegui(cosa: Da_riassumere, dettaglio: str = "breve", domanda: str = "") -> str:
    """Il riassunto, pronto da dire. Lento: da chiamare fuori dal ciclo degli eventi."""
    dettaglio = "dettagliato" if str(dettaglio).lower().startswith("dett") else "breve"
    try:
        if cosa.video:
            cosa.titolo = cosa.titolo or titolo_video(cosa.url)
            return riassumi_video(cosa, dettaglio, domanda)
        return riassumi_pagina(cosa, dettaglio, domanda)
    except RiassuntoError as e:
        return f"Non sono riuscito a riassumerlo. {e}"


def riassunto(parameters: dict | None = None, response=None, player=None) -> str:
    """Tutto in una volta, bloccante. Per chi non ha un ciclo degli eventi."""
    cosa = prepara(parameters)
    if isinstance(cosa, str):
        return cosa
    if player is not None:
        try:
            player.write_log(f"[Riassunto] {cosa.url}")
        except Exception:
            pass
    args = parameters or {}
    return esegui(cosa, str(args.get("dettaglio", "") or ""), str(args.get("domanda", "") or ""))
