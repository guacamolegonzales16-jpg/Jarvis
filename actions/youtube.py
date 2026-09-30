"""YouTube: mettere un video, dire che video e', le tendenze.

Lo strumento `youtube_video`, con `action`:
- `play`: cerca `query` fra i video (lo Shorts no: sul PC si guardano male)
  e apre il primo nel browser; se la ricerca non si legge apre la pagina
  dei risultati e lo dice, cosi' il video lo sceglie l'utente;
- `get_info`: titolo, canale, visualizzazioni, durata, mi piace e data del
  video `url`, o di quello aperto nel browser se l'indirizzo manca;
- `trending`: i video di tendenza di un paese (`region`, predefinito IT).
  YouTube ha tolto la pagina delle tendenze nel 2025, e oggi arriva vuota:
  in quel caso lo si dice, senza inventare un elenco;
- `summarize`: rimanda allo strumento del riassunto (actions/riassunto.py).

Le pagine si leggono senza chiave: ogni pagina di YouTube porta dentro il
suo JSON (`ytInitialData`, `ytInitialPlayerResponse`), e da li' si prende
quello che serve. Il cookie SOCS dice che il consenso e' gia' stato dato:
senza, dall'Europa, YouTube risponde con la sua pagina del consenso.
"""

from __future__ import annotations

import json
import re
import webbrowser
from typing import Any

import httpx

from actions.riassunto import pagina_aperta, video_youtube

INTESTAZIONI = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/140.0 Safari/537.36"),
    "Accept-Language": "it-IT,it;q=0.9,en;q=0.5",
}
BISCOTTI = {"SOCS": "CAI"}
ATTESA_S = 10.0
# Il filtro "Tipo: video" dei risultati, come lo scrive YouTube nell'indirizzo.
SOLO_VIDEO = "EgIQAQ=="
TENDENZE_MAX = 8


class YoutubeIlleggibile(RuntimeError):
    """La pagina e' arrivata, ma non c'e' quello che si cercava."""


def pagina(percorso: str, parametri: dict[str, str]) -> str:
    """Una pagina di www.youtube.com. Le prove la sostituiscono."""
    with httpx.Client(headers=INTESTAZIONI, cookies=BISCOTTI, timeout=ATTESA_S, follow_redirects=True) as c:
        risposta = c.get(f"https://www.youtube.com{percorso}", params=parametri)
        risposta.raise_for_status()
        return risposta.text


def apri(url: str) -> bool:
    """Nel browser predefinito. Le prove la sostituiscono."""
    return webbrowser.open(url)


def _json_nella_pagina(html: str, nome: str) -> dict[str, Any]:
    """L'oggetto `var <nome> = {...};` scritto dentro la pagina."""
    inizio = re.search(rf"\b{re.escape(nome)}\s*=\s*\{{", html)
    if inizio is None:
        raise YoutubeIlleggibile(f"{nome} non c'e'")
    try:
        oggetto, _ = json.JSONDecoder().raw_decode(html, inizio.end() - 1)
    except json.JSONDecodeError as e:
        raise YoutubeIlleggibile(f"{nome} non si legge: {e}") from None
    if not isinstance(oggetto, dict):
        raise YoutubeIlleggibile(f"{nome} non e' un oggetto")
    return oggetto


def _cerca_chiave(nodo: Any, chiave: str):
    """Tutti i valori di `chiave`, a qualunque profondita', nell'ordine della pagina."""
    pila = [nodo]
    while pila:
        corrente = pila.pop()
        if isinstance(corrente, dict):
            if chiave in corrente:
                yield corrente[chiave]
            pila.extend(reversed(list(corrente.values())))
        elif isinstance(corrente, list):
            pila.extend(reversed(corrente))


def _testo(campo: Any) -> str:
    """{"runs": [{"text": ...}]} oppure {"simpleText": ...}."""
    if not isinstance(campo, dict):
        return ""
    if "simpleText" in campo:
        return str(campo["simpleText"])
    return "".join(str(r.get("text", "")) for r in campo.get("runs", []) if isinstance(r, dict))


def video_nei_risultati(html: str) -> list[str]:
    """Gli id dei video dei risultati, in ordine. Gli Shorts non sono `videoRenderer`."""
    dati = _json_nella_pagina(html, "ytInitialData")
    ids: list[str] = []
    for v in _cerca_chiave(dati, "videoRenderer"):
        vid = v.get("videoId") if isinstance(v, dict) else None
        if isinstance(vid, str) and vid not in ids:
            ids.append(vid)
    return ids


def durata_detta(secondi: int) -> str:
    ore, resto = divmod(secondi, 3600)
    minuti, sec = divmod(resto, 60)
    return f"{ore}:{minuti:02d}:{sec:02d}" if ore else f"{minuti}:{sec:02d}"


def numero_detto(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def informazioni(html: str) -> dict[str, str]:
    """Titolo, canale, visualizzazioni, durata, mi piace, data, dalla pagina del video."""
    risposta = _json_nella_pagina(html, "ytInitialPlayerResponse")
    dettagli = risposta.get("videoDetails") or {}
    if not dettagli.get("title"):
        raise YoutubeIlleggibile("la pagina non ha i dettagli del video")
    info = {"titolo": str(dettagli["title"]), "canale": str(dettagli.get("author") or "")}
    if str(dettagli.get("viewCount", "")).isdigit():
        info["visualizzazioni"] = numero_detto(int(dettagli["viewCount"]))
    if dettagli.get("isLiveContent") and str(dettagli.get("lengthSeconds")) == "0":
        info["durata"] = "in diretta"
    elif str(dettagli.get("lengthSeconds", "")).isdigit():
        info["durata"] = durata_detta(int(dettagli["lengthSeconds"]))
    mi_piace = re.search(r'"likeCount":"?(\d+)', html)
    if mi_piace:
        info["mi piace"] = numero_detto(int(mi_piace.group(1)))
    formato = (risposta.get("microformat") or {}).get("playerMicroformatRenderer") or {}
    data = str(formato.get("publishDate") or "")[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", data):
        a, m, g = data.split("-")
        info["pubblicato"] = f"{g}/{m}/{a}"
    return {k: v for k, v in info.items() if v}


def tendenze(html: str) -> list[tuple[str, str]]:
    """(titolo, canale) dei video della pagina delle tendenze, al massimo TENDENZE_MAX."""
    dati = _json_nella_pagina(html, "ytInitialData")
    elenco: list[tuple[str, str]] = []
    for v in _cerca_chiave(dati, "videoRenderer"):
        if not isinstance(v, dict):
            continue
        titolo, canale = _testo(v.get("title")), _testo(v.get("ownerText") or v.get("longBylineText"))
        if titolo and titolo not in (t for t, _ in elenco):
            elenco.append((titolo, canale))
        if len(elenco) >= TENDENZE_MAX:
            break
    return elenco


# ══════════════════════════════════════════════════════════════════════
#  Le azioni
# ══════════════════════════════════════════════════════════════════════

def _metti(parametri: dict[str, Any], player: Any) -> str:
    cosa = str(parametri.get("query") or "").strip()
    if not cosa:
        return "Dimmi che cosa vuoi guardare."
    if player is not None:
        player.write_log(f"[YouTube] cerco: {cosa}")
    try:
        trovati = video_nei_risultati(pagina("/results", {"search_query": cosa, "sp": SOLO_VIDEO}))
    except (httpx.HTTPError, YoutubeIlleggibile) as e:
        print(f"[YouTube] ricerca di {cosa!r} non letta: {type(e).__name__}: {e}")
        trovati = []
    if trovati:
        if not apri(f"https://www.youtube.com/watch?v={trovati[0]}"):
            return "Non sono riuscito ad aprire il browser."
        return f"Ho messo su YouTube il primo video per «{cosa}»."
    ricerca = httpx.URL("https://www.youtube.com/results", params={"search_query": cosa, "sp": SOLO_VIDEO})
    if not apri(str(ricerca)):
        return "Non sono riuscito ad aprire il browser."
    return f"Ho aperto la ricerca su YouTube per «{cosa}»: il video lo sceglie l'utente."


def _informazioni(parametri: dict[str, Any], player: Any) -> str:
    detto = str(parametri.get("url") or "").strip()
    if detto:
        canonico = video_youtube(detto if "://" in detto else "https://" + detto)
        if canonico is None:
            return "Quello non è l'indirizzo di un video di YouTube."
    else:
        aperta = pagina_aperta()
        if aperta is None or not aperta.video:
            return "Non vedo un video di YouTube aperto nel browser: dammi l'indirizzo."
        canonico = aperta.url
    vid = canonico.rsplit("v=", 1)[-1]
    if player is not None:
        player.write_log(f"[YouTube] informazioni: {vid}")
    try:
        info = informazioni(pagina("/watch", {"v": vid}))
    except (httpx.HTTPError, YoutubeIlleggibile) as e:
        print(f"[YouTube] video {vid} non letto: {type(e).__name__}: {e}")
        return "Non riesco a leggere le informazioni del video."
    return "\n".join(f"{nome.capitalize()}: {valore}" for nome, valore in info.items())


def _tendenze(parametri: dict[str, Any], player: Any) -> str:
    paese = str(parametri.get("region") or "IT").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", paese):
        return "Il paese va detto con le due lettere del codice (IT, US, GB)."
    if player is not None:
        player.write_log(f"[YouTube] tendenze: {paese}")
    try:
        elenco = tendenze(pagina("/feed/trending", {"gl": paese}))
    except (httpx.HTTPError, YoutubeIlleggibile) as e:
        print(f"[YouTube] tendenze {paese} non lette: {type(e).__name__}: {e}")
        elenco = []
    if not elenco:
        return ("YouTube non pubblica più l'elenco dei video di tendenza: la pagina arriva vuota. "
                "Se serve, si può cercare sul web che cosa va di moda adesso.")
    righe = [f"I video di tendenza in {paese}:"]
    righe += [f"{i}. {t}" + (f" — {c}" if c else "") for i, (t, c) in enumerate(elenco, 1)]
    return "\n".join(righe)


def _riassunto(parametri: dict[str, Any], player: Any) -> str:
    from actions.riassunto import riassunto
    return riassunto(parameters={"url": str(parametri.get("url") or "")}, player=player)


AZIONI = {"play": _metti, "get_info": _informazioni, "trending": _tendenze, "summarize": _riassunto}


def youtube(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    parametri = parameters or {}
    azione = str(parametri.get("action") or "play").strip().lower()
    esegui = AZIONI.get(azione)
    if esegui is None:
        return f"Su YouTube non so fare «{azione}»: so fare play, get_info e trending."
    return esegui(parametri, player)
