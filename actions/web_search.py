#web_search.py
import re
import json
import sys
from pathlib import Path

def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR        = _get_base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"


def _get_api_key() -> str:
    with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)["gemini_api_key"]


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


# Istruzione aggiunta a ogni ricerca: evita che il modello sprechi la
# risposta in un elenco di fonti che poi verrebbe comunque rimosso.
_NO_SOURCES = (
    " Rispondi con un testo unico e scorrevole. "
    "Non elencare le fonti, non inserire link o URL, non usare note "
    "numerate fra parentesi quadre."
)


def _gemini_search(query: str) -> str:
    from google import genai

    client   = genai.Client(api_key=_get_api_key())
    response = client.models.generate_content(
        model="gemini-3.5-flash",
        contents=query + _NO_SOURCES,
        config={"tools": [{"google_search": {}}]},
    )

    text = _parts_text(response).strip()
    if not text:
        raise ValueError("Gemini returned an empty response.")
    return text


def _ddg_search(query: str, max_results: int = 6) -> list[dict]:
    try:
        from ddgs import DDGS  # pyright: ignore[reportMissingImports]
    except ImportError:
        from duckduckgo_search import DDGS

    results = []
    with DDGS() as ddgs:
        for r in ddgs.text(query, max_results=max_results):
            results.append({
                "title":   r.get("title",  ""),
                "snippet": r.get("body",   ""),
                "url":     r.get("href",   ""),
            })
    return results


# L'indirizzo si mangiava anche il punto finale della frase ("...su www.x.org." -> "...su"). La punteggiatura in coda viene
# catturata e rimessa al suo posto.
_URL_RE = re.compile(r"(?:https?://|www\.)\S+?([.,;:!?]*)(?=\s|$)", re.I)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://|www\.)[^)]*\)", re.I)
_CITE_RE = re.compile(r"\[\s*\d+(?:\s*[,\-–]\s*\d+)*\s*\]")
# Righe che sono solo un'intestazione di bibliografia o una voce di elenco fonti.
_SOURCE_LINE_RE = re.compile(
    r"^\s*(?:[-*\u2022]\s*|\d+[.)]\s*)?"
    r"(?:font[ei]|source[s]?|riferimenti|references|link|bibliografia|citazioni)\s*[:\-]",
    re.I,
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
    re.I,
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


def _format_ddg(query: str, results: list[dict]) -> str:
    if not results:
        return f"No results found for: {query}"

    # Un testo continuo, non un elenco di schede con l'indirizzo sotto:
    # gli URL non si leggono ad alta voce e non aggiungono nulla.
    blocchi = []
    for r in results:
        titolo = (r.get("title") or "").strip()
        testo = (r.get("snippet") or "").strip()
        if titolo and testo:
            blocchi.append(f"{titolo}. {testo}")
        elif titolo or testo:
            blocchi.append(titolo or testo)
    return "\n\n".join(blocchi).strip()


# ── Modes ──────────────────────────────────────────────────────────────────────

def _search(query: str) -> str:
    """Default search — Gemini grounded, DDG fallback."""
    try:
        return _gemini_search(query)
    except Exception as e:
        print(f"[WebSearch] ⚠️ Gemini failed ({e}) — trying DDG...")
        results = _ddg_search(query)
        return _format_ddg(query, results)


def _research(query: str) -> str:
    """
    Deep dive — asks Gemini for a comprehensive answer with context.
    Falls back to a wider DDG fetch.
    """
    research_query = (
        f"Comprehensive, detailed explanation of: {query}. "
        "Include background context, key facts, current state, and important nuances."
    )
    try:
        return _gemini_search(research_query)
    except Exception as e:
        print(f"[WebSearch] ⚠️ Research Gemini failed ({e}) — DDG fallback...")
        results = _ddg_search(query, max_results=10)
        return _format_ddg(query, results)


def _price(query: str) -> str:
    """Product price lookup — searches for current market prices."""
    price_query = f"current price of {query} — how much does it cost today"
    try:
        return _gemini_search(price_query)
    except Exception as e:
        print(f"[WebSearch] ⚠️ Price Gemini failed ({e}) — DDG fallback...")
        results = _ddg_search(f"{query} price buy", max_results=6)
        return _format_ddg(query, results)


def _compare(items: list[str], aspect: str) -> str:
    query = (
        f"Compare {', '.join(items)} in terms of {aspect}. "
        "Give specific facts and data."
    )
    try:
        return _gemini_search(query)
    except Exception as e:
        print(f"[WebSearch] ⚠️ Gemini compare failed: {e} — falling back to DDG")

    all_results: dict[str, list] = {}
    for item in items:
        try:
            all_results[item] = _ddg_search(f"{item} {aspect}", max_results=3)
        except Exception:
            all_results[item] = []

    lines = [f"Comparison — {aspect.upper()}", "─" * 40]
    for item in items:
        lines.append(f"\n▸ {item}")
        for r in all_results.get(item, [])[:2]:
            if r.get("snippet"):
                lines.append(f"  • {r['snippet']}")
            if r.get("url"):
                lines.append(f"    {r['url']}")
    return "\n".join(lines)


# ── Public entry point ─────────────────────────────────────────────────────────

def web_search(
    parameters:     dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    query  = params.get("query", "").strip()
    mode   = params.get("mode",  "search").lower().strip()
    items  = params.get("items", [])
    aspect = params.get("aspect", "general").strip() or "general"

    if not query and not items:
        return "Please provide a search query."

    if items and mode not in ("compare",):
        mode = "compare"

    if player:
        player.write_log(f"[Search:{mode}] {query or ', '.join(items)}")

    print(f"[WebSearch] 🔍 mode={mode!r}  query={query!r}")

    try:
        if mode == "compare" and items:
            return _strip_sources(_compare(items, aspect))
        if mode == "research":
            return _strip_sources(_research(query))
        if mode == "price":
            return _strip_sources(_price(query))
        return _strip_sources(_search(query))

    except Exception as e:
        print(f"[WebSearch] ❌ All backends failed: {e}")
        return f"Search failed: {e}"

# ── Deep investigation ─────────────────────────────────────────────────────────

def _investigate(topic: str) -> str:
    """
    Lancia ricerche da più angolazioni diverse, poi sintetizza tutto in un
    report strutturato usando un modello di ragionamento più potente.
    """
    from google import genai

    angles = [
        f"{topic} — panoramica e stato attuale",
        f"{topic} — notizie e sviluppi recenti",
        f"{topic} — dati, statistiche e pareri di esperti",
        f"{topic} — pro, contro e controversie",
    ]

    findings = []
    for angle in angles:
        try:
            findings.append(f"### {angle}\n{_gemini_search(angle)}")
        except Exception as e:
            findings.append(f"### {angle}\n[ricerca fallita: {e}]")

    combined = "\n\n".join(findings)

    synthesis_prompt = (
        f"Sei un analista che deve scrivere un report chiaro e ben strutturato sull'argomento "
        f"'{topic}', basandoti SOLO sulle informazioni qui sotto (non inventare nulla di esterno). "
        f"Organizza il report con sezioni chiare, evidenzia i punti chiave, segnala eventuali "
        f"contraddizioni tra le fonti, e concludi con una sintesi finale in 2-3 frasi.\n\n"
        f"MATERIALE RACCOLTO:\n{combined}"
    )

    try:
        from google.genai import types

        client = genai.Client(api_key=_get_api_key())
        resp = client.models.generate_content(
            model="gemini-3.5-flash",
            contents=synthesis_prompt,
            config=types.GenerateContentConfig(
                thinking_config=types.ThinkingConfig(
                    thinking_level=types.ThinkingLevel.HIGH
                )
            ),
        )
        return _parts_text(resp).strip() or combined
    except Exception as e:
        print(f"[WebSearch] ⚠️ Investigation synthesis failed ({e}) — returning raw findings")
        return combined


def deep_investigation(parameters: dict, response=None, player=None) -> str:
    params = parameters or {}
    topic = params.get("topic", "").strip()
    if not topic:
        return "Serve un argomento su cui indagare."

    if player:
        player.write_log(f"[Investigate] {topic}")

    print(f"[WebSearch] 🕵️ deep_investigation topic={topic!r}")

    try:
        return _investigate(topic)
    except Exception as e:
        print(f"[WebSearch] ❌ Investigation failed: {e}")
        return f"Indagine fallita: {e}"