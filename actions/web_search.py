#web_search.py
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


def _gemini_search(query: str) -> str:
    from google import genai

    client   = genai.Client(api_key=_get_api_key())
    response = client.models.generate_content(
        model="gemini-3.5-flash",
        contents=query,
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


def _format_ddg(query: str, results: list[dict]) -> str:
    if not results:
        return f"No results found for: {query}"

    lines = [f"Search results for: {query}\n"]
    for i, r in enumerate(results, 1):
        if r.get("title"):   lines.append(f"{i}. {r['title']}")
        if r.get("snippet"): lines.append(f"   {r['snippet']}")
        if r.get("url"):     lines.append(f"   Source: {r['url']}")
        lines.append("")
    return "\n".join(lines).strip()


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
            return _compare(items, aspect)
        if mode == "research":
            return _research(query)
        if mode == "price":
            return _price(query)
        return _search(query)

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