"""Cercare sul web: gli strumenti `web_search` e `deep_investigation`.

La strada normale e' Gemini con la ricerca di Google integrata, dal
modello migliore in giu' (SEARCH_MODELS) quando la quota finisce. Intanto,
nello stesso momento, DuckDuckGo raccoglie degli estratti: se Gemini cade
li riscrive in una spiegazione un modello senza ricerca (quota diversa),
e se cade anche quello si danno gli estratti cosi' come sono. Ogni
risposta passa da `_strip_sources`: niente link ne' elenchi di fonti, che
a voce non si leggono.
"""
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from core.client_ia import client_genai


def _parts_text(response) -> str:
    """Concatena il testo di una risposta Gemini senza assumere che
    candidates/content/parts esistano (una risposta bloccata li ha a None)."""
    out = []
    for candidate in (getattr(response, "candidates", None) or []):
        content = getattr(candidate, "content", None)
        for part in (getattr(content, "parts", None) or []):
            text = getattr(part, "text", None)
            if text:
                out.append(text)
        break
    return "".join(out)


# Catena dei modelli per la ricerca, dal migliore al più economico.
# Il Pro dà risposte molto più argomentate, ma sul piano gratuito la sua
# quota si esaurisce presto: quando succede si scende di gradino invece
# di lasciare V.O.I.D. senza risposta.
SEARCH_MODELS = (
    "gemini-3.1-pro-preview",
    "gemini-3.8-flash",
    "gemini-3.5-flash",
)

# Come deve essere scritta la risposta. Non è un elenco di risultati: è
# una spiegazione, quella che darebbe una persona competente a voce.
_ANSWER_STYLE = """

Scrivi la risposta così:
- un testo unico e discorsivo, che SPIEGA l'argomento invece di elencare
  quello che hai trovato;
- parti dalla risposta diretta alla domanda, poi aggiungi il contesto che
  serve davvero a capirla;
- entra nel merito: meccanismi, numeri concreti, motivi. Niente frasi
  generiche che valgono per qualsiasi argomento;
- se le fonti si contraddicono o la questione è aperta, dillo;
- niente elenchi di fonti, niente link o URL, niente note fra parentesi
  quadre, niente titoli in markdown;
- rispondi nella lingua della domanda;
- entra subito nel merito: non aprire con premesse su cosa hai o non
  hai trovato. Se qualcosa non lo sai, dillo dove serve, non all'inizio."""


# Un modello che ha appena risposto 429 lo rifarà anche fra un istante:
# riprovarlo a ogni ricerca costa solo secondi di attesa. Si annota
# quando è stato visto esausto e lo si salta per un po'.
class _AllModelsCoolingDown(RuntimeError):
    """Nessun modello disponibile: tutti in pausa dopo un 429 recente."""


_EXHAUSTED: dict[str, float] = {}

# Quale modello ha effettivamente risposto: serve solo per la riga di log.
_LAST_MODEL = "?"
_EXHAUSTED_FOR_S = 300.0


def _motivo(e: Exception) -> str:
    """Traduce l'errore dell'API in una spiegazione corta e leggibile."""
    testo = str(e)
    if isinstance(e, _AllModelsCoolingDown):
        return "quota esaurita"
    if "429" in testo or "RESOURCE_EXHAUSTED" in testo:
        return "quota esaurita"
    if "503" in testo:
        return "servizio non disponibile"
    if "404" in testo:
        return "modello inesistente"
    return testo.split(chr(10), maxsplit=1)[0][:60]


def _usable(modello: str) -> bool:
    fino = _EXHAUSTED.get(modello, 0.0)
    return time.monotonic() >= fino


def _mark_exhausted(modello: str) -> None:
    _EXHAUSTED[modello] = time.monotonic() + _EXHAUSTED_FOR_S


# Quanto si aspetta UNA risposta di Gemini, secondo quanto deve ragionare.
# Senza, la libreria aspetta per sempre: il 2026-09-18 la sintesi con
# gemini-3.8-flash e' rimasta appesa oltre tre minuti, tre volte su tre, e
# con lei V.O.I.D. — il ciclo di ricezione aspetta i tool, e intanto non
# sente piu' niente (bench/conversazione.py, vedi il report).
_ATTESA_MS = {None: 20_000, "basso": 15_000, "medio": 20_000, "alto": 45_000}

# E quanto puo' durare una ricerca intera, modelli di riserva compresi.
# Oltre, si risponde con quello che c'e' (gli estratti di DuckDuckGo).
_BUDGET_S = {"medio": 30.0, "alto": 75.0}


class _TempoScaduto(TimeoutError):
    """La ricerca ha finito il suo tempo prima che un modello rispondesse."""


def _e_timeout(e: Exception) -> bool:
    """Vero se la chiamata e' caduta per tempo scaduto (httpx, socket o nostro)."""
    return (isinstance(e, TimeoutError) or "timeout" in type(e).__name__.lower()
            or "timed out" in str(e).lower())


def _attesa_ms(giudizio: str | None, scadenza: float | None) -> int:
    """Il timeout di una chiamata: il suo, o quello che resta alla ricerca."""
    attesa = _ATTESA_MS.get(giudizio, _ATTESA_MS[None])
    if scadenza is not None:
        resta = scadenza - time.monotonic()
        if resta < 1.5:
            raise _TempoScaduto("tempo della ricerca finito")
        attesa = min(attesa, int(resta * 1000))
    return attesa


# Quanto il modello ragiona prima di scrivere. È la voce più lenta di
# tutta la ricerca: il ragionamento massimo su una domanda normale a voce
# si sente tutto, e serve solo dove la risposta deve essere argomentata.
#
# "medio" per la ricerca normale, "alto" per l'approfondita — deciso il
# 2026-09-17 con Alberto. Chi vuole riportare la ricerca a voce com'era
# prima cambia una riga in `_domanda`: da "medio" a "alto".
_GIUDIZIO = {"basso": "LOW", "medio": "MEDIUM", "alto": "HIGH"}


def _gemini_search(query: str, giudizio: str | None = None,
                   scadenza: float | None = None) -> str:
    """Ricerca con Gemini, scendendo di modello se la quota è esaurita.

    `giudizio` è "basso", "medio" o "alto"; con None non si dice niente e
    decide la libreria (era il comportamento di prima, e resta quello di
    chi non ha motivo di scegliere: confronto prezzi, comparazioni).
    """
    from google.genai import types

    # Fuori dal try apposta: un nome di giudizio sbagliato deve farsi
    # sentire subito, non finire nel cesto che porta al ripiego — dove
    # diventerebbe "la ricerca non trova mai niente" senza dire perché.
    livello = getattr(types.ThinkingLevel, _GIUDIZIO[giudizio]) if giudizio else None

    client = client_genai()
    contenuto = query + _ANSWER_STYLE
    ultimo_errore: Exception | None = None

    for modello in SEARCH_MODELS:
        if not _usable(f"search:{modello}"):
            continue
        try:
            # Il timeout va nella singola richiesta, non nel client: con
            # client_genai(timeout_ms=...) ne nascerebbe uno nuovo (e una
            # connessione nuova) per ogni valore di attesa.
            config = types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                http_options=types.HttpOptions(timeout=_attesa_ms(giudizio, scadenza)),
            )
            if livello is not None:
                config.thinking_config = types.ThinkingConfig(thinking_level=livello)
            response = client.models.generate_content(
                model=modello, contents=contenuto, config=config
            )
            text = _parts_text(response).strip()
            if text:
                global _LAST_MODEL
                _LAST_MODEL = modello
                return text
            ultimo_errore = ValueError(f"{modello} ha risposto vuoto")
        except _TempoScaduto:
            raise
        except Exception as e:
            ultimo_errore = e
            # Scendere di modello e' il funzionamento previsto, non un
            # guasto: chi guarda il terminale deve leggere una riga sola,
            # a fine ricerca, non otto avvisi allarmanti. Un modello che
            # non risponde in tempo va in pausa come uno senza quota:
            # riprovarlo alla ricerca dopo vorrebbe dire rifare l'attesa.
            if "429" in str(e) or "503" in str(e) or _e_timeout(e):
                _mark_exhausted(f"search:{modello}")

    if ultimo_errore is None:
        # Tutti in pausa e nessuno provato. Azzerare la memoria e ritentare
        # sprecherebbe secondi in 429 già noti: meglio saltare subito al
        # ripiego, che in questo momento è l'unica strada che funziona.
        raise _AllModelsCoolingDown("modelli di ricerca tutti in pausa")
    raise ultimo_errore


# Parole che in una domanda non aiutano un motore di ricerca a parole
# chiave, e anzi lo sviano: cercando l'intera frase "come funziona una
# batteria..." DuckDuckGo restituisce la voce di dizionario di "come".
_STOPWORDS = {
    "come", "cosa", "cos", "che", "chi", "quando", "dove", "perche", "perché",
    "quale", "quali", "quanto", "quanta", "quanti", "quante", "qual",
    "e", "ed", "o", "od", "il", "lo", "la", "i", "gli", "le", "un", "uno",
    "una", "di", "del", "della", "dei", "degli", "delle", "da", "dal",
    "in", "nel", "nella", "su", "sul", "sulla", "per", "con", "tra", "fra",
    "mi", "ti", "si", "ci", "vi", "non", "piu", "più", "ancora", "gia", "già",
    "essere", "sono", "sia", "puoi", "posso", "dimmi", "spiegami", "parlami",
    "vorrei", "sapere", "funziona", "funzionano", "significa", "vuol", "dire",
    "what", "how", "why", "when", "where", "which", "who", "does", "do",
    "is", "are", "the", "a", "an", "of", "to", "on", "for", "and",
    "tell", "me", "about", "explain",
}


def _ddg_query(question: str) -> str:
    """Riduce una domanda in linguaggio naturale a parole chiave.

    Le parole di servizio vengono tolte, ma se restasse troppo poco si
    tiene la domanda originale: meglio una ricerca imprecisa che una vuota.
    """
    parole = re.findall(r"[\w'\u00c0-\u017f]+", question.lower())
    utili = [p for p in parole if p not in _STOPWORDS and len(p) > 2]
    return " ".join(utili) if len(utili) >= 2 else question


def _synthesize(question: str, material: str, giudizio: str = "medio",
                scadenza: float | None = None) -> str:
    """Scrive la spiegazione partendo dal materiale raccolto.

    Non usa la ricerca integrata di Gemini, e questo è il punto: la sua
    quota è separata e molto più bassa. Quando quella è esaurita si può
    comunque far scrivere la risposta, purché i fatti arrivino da altrove.
    """
    from google.genai import types

    prompt = (
        f"Domanda dell'utente: {question}" + chr(10) + chr(10)
        + "Materiale raccolto dal web (estratti grezzi, in ordine sparso):"
        + chr(10) + material[:14000] + chr(10) + chr(10)
        + "Rispondi alla domanda usando questo materiale e quello che gia' "
        "sai. Se il materiale non basta, dillo apertamente invece di "
        "inventare." + _ANSWER_STYLE
    )

    # Stesso giudizio della ricerca che l'ha chiamata: "medio" per la
    # domanda a voce (qui si sta gia' aspettando un giro di rete del
    # ripiego, e sommargli il ragionamento massimo si sente tutto),
    # "alto" per l'approfondita.
    livello = getattr(types.ThinkingLevel, _GIUDIZIO[giudizio])

    client = client_genai()
    ultimo: Exception | None = None
    for modello in SEARCH_MODELS:
        if not _usable(f"synth:{modello}"):
            continue
        try:
            attesa = _attesa_ms(giudizio, scadenza)
            resp = client.models.generate_content(
                model=modello,
                contents=prompt,
                config=types.GenerateContentConfig(
                    thinking_config=types.ThinkingConfig(thinking_level=livello),
                    http_options=types.HttpOptions(timeout=attesa),
                ),
            )
            testo = _parts_text(resp).strip()
            if testo:
                global _LAST_MODEL
                _LAST_MODEL = modello
                return testo
        except _TempoScaduto:
            raise
        except Exception as e:
            ultimo = e
            if "429" in str(e) or "503" in str(e) or _e_timeout(e):
                _mark_exhausted(f"synth:{modello}")
    if ultimo is None:
        # La sintesi è l'ultima spiaggia: qui vale la pena riprovare anche
        # i modelli in pausa, ma si azzerano solo le loro voci.
        for chiave in [k for k in _EXHAUSTED if k.startswith("synth:")]:
            del _EXHAUSTED[chiave]
        return _synthesize(question, material, giudizio, scadenza)
    raise ultimo


def cerca_su_ddg(parole: str, quanti: int = 6) -> list[dict]:
    """[{"title", "snippet", "url"}] da DuckDuckGo (pacchetto ddgs, o il vecchio duckduckgo_search)."""
    import warnings

    # Il pacchetto vecchio avvisa a ogni ricerca che ha cambiato nome:
    # rumore nel registro, non un problema.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        try:
            from ddgs import DDGS  # pyright: ignore[reportMissingImports]
        except ImportError:
            from duckduckgo_search import DDGS
        motore = DDGS()
    with motore as ddg:
        return [{"title": v.get("title", ""), "snippet": v.get("body", ""), "url": v.get("href", "")}
                for v in ddg.text(parole, max_results=quanti)]


# L'indirizzo si mangiava anche il punto finale della frase ("...su www.x.org." -> "...su"). La punteggiatura in coda viene
# catturata e rimessa al suo posto.
_URL_RE = re.compile(r"(?:https?://|www\.)\S+?([.,;:!?]*)(?=\s|$)", re.IGNORECASE)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://|www\.)[^)]*\)", re.IGNORECASE)
_CITE_RE = re.compile(r"\[\s*\d+(?:\s*[,\-–]\s*\d+)*\s*\]")
# Righe che sono solo un'intestazione di bibliografia o una voce di elenco fonti.
_SOURCE_LINE_RE = re.compile(
    r"^\s*(?:[-*\u2022]\s*|\d+[.)]\s*)?"
    r"(?:font[ei]|source[s]?|riferimenti|references|link|bibliografia|citazioni)\s*[:\-]",
    re.IGNORECASE,
)


# Parole che introducono un indirizzo: rimosso il link restano sospese
# a fine frase, e vanno tolte insieme a lui.
_DANGLING_RE = re.compile(
    # Solo parole che in italiano non chiudono MAI una frase. Fuori "qui",
    # "vedi", "come", "via": sono termini legittimi a fine periodo, e
    # toglierli rovinerebbe testi che non c'entrano nulla coi link.
    r"[\s,;:]*\b(?:su|sul|sulla|sullo|sui|sugli|sulle|a|ad|al|alla|allo|ai|agli|alle"
    r"|in|nel|nella|nei|negli|nelle|da|dal|dalla|di|del|della|dei|degli|delle"
    r"|per|con|e|ed|o|od|presso|tramite)\b"
    r"(?:[\s,;:]*\b(?:su|sul|sulla|sullo|sui|sugli|sulle|a|ad|al|alla|allo|ai|agli|alle"
    r"|in|nel|nella|nei|negli|nelle|da|dal|dalla|di|del|della|dei|degli|delle"
    r"|per|con|e|ed|o|od|presso|tramite)\b)*[\s,;:]*(?=[.\n]|$)",
    re.IGNORECASE,
)


def _strip_sources(text: str) -> str:
    """Toglie link, citazioni ed elenchi di fonti, lasciando un testo unico.

    Serve perché la risposta debba leggersi come un testo scritto da una
    persona, non come una scheda con la bibliografia in fondo. I link
    vengono rimossi, ma il testo che li accompagnava resta.
    """
    if not text:
        return ""

    # [titolo](url) -> titolo, così la frase non perde pezzi.
    text = _MD_LINK_RE.sub(r"\1", text)

    righe = []
    for riga in text.splitlines():
        if _SOURCE_LINE_RE.match(riga):
            continue                      # intestazione o voce di bibliografia
        riga = _URL_RE.sub(r"\1", riga)
        riga = _CITE_RE.sub("", riga)     # marcatori tipo [1] o [2, 3]
        # Una riga che dopo la pulizia è solo punteggiatura non serve.
        if riga.strip(" \t-–—*•·.,;:()[]"):
            righe.append(riga.rstrip())
        elif not riga.strip():
            righe.append("")

    fuori = "\n".join(righe)
    # Niente più di una riga vuota di fila, niente spazi doppi.
    fuori = re.sub(r"\n{3,}", "\n\n", fuori)
    fuori = re.sub(r"[ \t]{2,}", " ", fuori)
    # Tolto l'indirizzo resta appesa la preposizione che lo introduceva
    # ("...per i dati completi su e"): la coda monca va via con lui,
    # altrimenti il testo si legge male proprio dove lo si ripuliva.
    # Testo UNICO: gli a capo dentro un paragrafo sono quelli della fonte,
    # non della frase. Uniti, il riquadro puo' mandare a capo dove serve
    # davvero invece di ereditare la formattazione altrui.
    #
    # Quest'ordine conta: se si tagliassero le code monche PRIMA di unire,
    # ogni a capo della fonte sembrerebbe una fine frase e si perderebbero
    # parole buone ("Cile, Argentina e\nBolivia" diventerebbe "Cile,
    # Argentina").
    fuori = _unisci_paragrafi(fuori)
    fuori = _DANGLING_RE.sub('', fuori)
    fuori = re.sub(r"[ \t]+([.,;:])", r"\1", fuori)
    fuori = re.sub(r"[ \t]{2,}", " ", fuori)
    return fuori.strip()


_BULLET_RE = re.compile(r"^(?:[-*•]|\d+[.)])\s")


def _unisci_paragrafi(text: str) -> str:
    """Unisce le righe di uno stesso paragrafo in un capoverso unico.

    Le righe di elenco restano separate: se il modello ha davvero fatto un
    elenco puntato, appiattirlo renderebbe il testo illeggibile.
    """
    paragrafi = []
    for blocco in re.split(r"\n\s*\n", text):
        righe = [r.strip() for r in blocco.splitlines() if r.strip()]
        if not righe:
            continue
        elenco = any(_BULLET_RE.match(r) for r in righe)
        paragrafi.append(("\n" if elenco else " ").join(righe))
    return "\n\n".join(paragrafi)


def testo_dei_risultati(risultati: list[dict]) -> str:
    """Gli estratti in un testo solo, «Titolo. Estratto», senza indirizzi: a voce non servono."""
    pezzi = []
    for r in risultati:
        titolo, estratto = (r.get("title") or "").strip(), (r.get("snippet") or "").strip()
        if titolo or estratto:
            pezzi.append(f"{titolo}. {estratto}" if titolo and estratto else titolo or estratto)
    return "\n\n".join(pezzi)


# ── I modi della ricerca ──────────────────────────────────────────────────────

def _ripiego_pronto(question: str, quanti: int) -> Callable[..., str]:
    """Avvia DuckDuckGo adesso e restituisce come chiederne il risultato.

    Il ripiego partiva solo DOPO il fallimento di Gemini, e le due attese
    si sommavano. Su questo piano gratuito la quota di Gemini è la strada
    normale — il codice qui sotto lo dice in tre righe — quindi quel
    secondo giro di rete lo si pagava quasi ogni volta.

    Adesso parte insieme alla ricerca vera: se Gemini risponde non lo si
    guarda nemmeno, e quel che si è speso è una richiesta a DuckDuckGo
    (gratis, senza quota, e nessuno l'aspetta); se Gemini cade, il
    materiale è già pronto e non c'è niente da aspettare.

    `raccogli()` solleva l'errore del ripiego se è fallito, come faceva
    la chiamata diretta: chi chiama deve poterlo vedere.
    """
    esito: dict[str, str] = {}
    guaio: dict[str, Exception] = {}

    def lavora() -> None:
        try:
            esito["materiale"] = testo_dei_risultati(cerca_su_ddg(_ddg_query(question), quanti))
        except Exception as e:  # noqa: BLE001 — si riporta a chi aspetta
            guaio["errore"] = e

    # Daemon: se Gemini risponde, questo thread resta in volo e nessuno
    # lo aspetta. Non deve poter trattenere la chiusura del programma.
    thread = threading.Thread(target=lavora, name="ripiego-ddg", daemon=True)
    thread.start()

    def raccogli(attesa_s: float | None = None) -> str:
        thread.join(attesa_s)
        if thread.is_alive():
            raise _TempoScaduto("DuckDuckGo non ha risposto in tempo")
        if "errore" in guaio:
            raise guaio["errore"]
        return esito.get("materiale", "")

    return raccogli


def _con_ripiego(domanda: str, per_ddg: str, giudizio: str, quanti: int) -> str:
    """Una ricerca in tre gradini, con un tetto di tempo (_BUDGET_S).

    1. Gemini con la ricerca integrata.
    2. Se la sua quota e' finita (sul piano gratuito succede spesso), gli
       estratti di DuckDuckGo, partiti insieme al primo gradino, riscritti
       da Gemini senza ricerca.
    3. Se cade anche quello, gli estratti cosi' come sono; se non ci sono
       nemmeno quelli, l'errore va a chi ha chiamato.
    """
    avvio = time.monotonic()
    scadenza = avvio + _BUDGET_S[giudizio]
    ripiego = _ripiego_pronto(per_ddg, quanti)
    try:
        testo = _gemini_search(domanda, giudizio, scadenza)
        print(f"[WebSearch] ✓ {_LAST_MODEL} ({time.monotonic() - avvio:.1f}s)")
        return testo
    except Exception as e:  # noqa: BLE001 — si scende al gradino dopo
        perche = _motivo(e)
    materiale = ripiego(max(1.0, scadenza - time.monotonic()))
    if not materiale.strip():
        raise RuntimeError(f"la ricerca non ha trovato niente ({perche})")
    try:
        testo = _synthesize(domanda, materiale, giudizio, scadenza)
        print(f"[WebSearch] ✓ estratti + {_LAST_MODEL} ({time.monotonic() - avvio:.1f}s; ricerca integrata: {perche})")
        return testo
    except Exception as e:  # noqa: BLE001
        print(f"[WebSearch] ⚠️  Solo gli estratti: {_motivo(e)}")
        return materiale


def _domanda(query: str) -> str:
    """La domanda normale, a voce: ragionamento medio, trenta secondi al massimo."""
    return _con_ripiego(query, query, "medio", 8)


def _approfondita(query: str) -> str:
    """'research': la spiegazione lunga, con piu' estratti di riserva e piu' tempo."""
    return _con_ripiego(f"Spiega a fondo: {query}. Da dove nasce, come funziona davvero, a che punto e' "
                        "oggi, con i numeri che si conoscono, le questioni ancora aperte e gli equivoci piu' "
                        "comuni.", query, "alto", 12)


def _prezzo(query: str) -> str:
    """'price': quanto costa adesso, in euro."""
    return _con_ripiego(f"Quanto costa oggi {query}? Prezzi attuali in euro nei negozi italiani e online, "
                        "le differenze fra venditori e fra versioni, e se e' un buon momento per comprarlo.",
                        f"{query} prezzo", "medio", 8)


def _confronto(items: list[str], aspect: str) -> str:
    """'compare': le cose una accanto all'altra, sull'aspetto chiesto."""
    nomi = ", ".join(items[:-1]) + f" e {items[-1]}" if len(items) > 1 else items[0]
    riguardo = "" if aspect == "general" else f" per quanto riguarda {aspect}"
    return _con_ripiego(f"Confronta {nomi}{riguardo}: le differenze che contano davvero, con dati precisi, "
                        "e per chi e' meglio ognuno.", f"{' vs '.join(items)} {'' if aspect == 'general' else aspect}",
                        "medio", 10)


def web_search(parameters: dict, player=None) -> str:
    """Lo strumento web_search: query, e mode search | research | price | compare (con items e aspect)."""
    par = parameters or {}
    domanda = str(par.get("query") or "").strip()
    modo = str(par.get("mode") or "search").strip().lower()
    cose = [str(c).strip() for c in (par.get("items") or []) if str(c).strip()]
    aspetto = str(par.get("aspect") or "").strip() or "general"
    if cose:
        modo = "compare"        # chi passa le cose da confrontare vuole un confronto
    elif modo == "compare":
        modo = "search"         # un confronto senza cose e' una domanda normale
    if not domanda and not cose:
        return "Non mi hai detto cosa cercare."
    if player is not None:
        player.write_log(f"[Ricerca:{modo}] {domanda or ', '.join(cose)}")
    print(f"[WebSearch] 🔍 {modo}: {domanda or cose}")
    if modo == "compare":
        risposta = _confronto(cose, aspetto)
    else:
        risposta = {"research": _approfondita, "price": _prezzo}.get(modo, _domanda)(domanda)
    return _strip_sources(risposta)


# ── L'indagine ─────────────────────────────────────────────────────────────────

ANGOLI = (
    "che cos'e' e a che punto siamo",
    "le novita' degli ultimi mesi",
    "numeri, studi e cosa ne dice chi se ne intende",
    "punti deboli, critiche e questioni discusse",
)


def _un_angolo(argomento: str, angolo: str, scadenza: float) -> str:
    """Una delle ricerche dell'indagine: Gemini, o gli estratti di DuckDuckGo se Gemini cade; "" se niente."""
    domanda = f"{argomento}: {angolo}"
    try:
        return _gemini_search(domanda, "alto", scadenza)
    except Exception:  # noqa: BLE001
        try:
            return testo_dei_risultati(cerca_su_ddg(_ddg_query(domanda), 5))
        except Exception:  # noqa: BLE001
            return ""


def _indaga(topic: str) -> str:
    """Quattro ricerche insieme, da angoli diversi, poi un modello le mette in ordine."""
    scadenza = time.monotonic() + _BUDGET_S["alto"]
    with ThreadPoolExecutor(max_workers=len(ANGOLI)) as pool:
        trovati = list(pool.map(lambda angolo: _un_angolo(topic, angolo, scadenza), ANGOLI))
    raccolto = "\n\n".join(f"[{angolo}]\n{testo}" for angolo, testo in zip(ANGOLI, trovati, strict=True) if testo)
    if not raccolto:
        raise RuntimeError("nessuna delle quattro ricerche ha trovato qualcosa")
    try:
        return _synthesize(f"Fai il punto su «{topic}» usando solo queste ricerche: com'e' la situazione, cosa e' "
                           "cambiato di recente, cosa dicono i dati e gli esperti, dove le fonti non sono d'accordo; "
                           "chiudi con due o tre frasi che riassumono.", raccolto, "alto",
                           time.monotonic() + _BUDGET_S["alto"])
    except Exception as e:  # noqa: BLE001 — il materiale c'e': meglio quello che niente
        print(f"[WebSearch] ⚠️ Indagine: sintesi non riuscita ({_motivo(e)}), restano le ricerche")
        return raccolto


def deep_investigation(parameters: dict, player=None) -> str:
    """Lo strumento deep_investigation: un argomento (topic), un report ragionato."""
    argomento = str((parameters or {}).get("topic") or "").strip()
    if not argomento:
        return "Dimmi su cosa indagare."
    if player is not None:
        player.write_log(f"[Indagine] {argomento}")
    print(f"[WebSearch] 🕵️ indagine: {argomento!r}")
    return _indaga(argomento)
