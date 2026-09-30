"""
test_youtube.py
---------------
Lo strumento `youtube_video` (actions/youtube.py), con pagine di YouTube
finte fatte come quelle vere: il JSON dentro la pagina.

Qui si prova che:
- play apre il primo video dei risultati, salta gli Shorts, e se la
  ricerca non si legge apre la pagina dei risultati dicendolo;
- get_info legge titolo, canale, visualizzazioni, durata (anche "in
  diretta"), mi piace e data; senza indirizzo prende il video aperto nel
  browser; un indirizzo che non e' un video si rifiuta;
- trending elenca i video, e con la pagina vuota (com'e' dal 2025) lo dice
  senza inventare niente; un paese scritto male si rifiuta;
- un'azione sconosciuta e la rete giu' diventano frasi;
- il JSON si legge anche con }; dentro le stringhe;
- main.py usa questo modulo con lo stesso nome dello strumento.

Niente rete, niente browser: `pagina`, `apri` e `pagina_aperta` sono finte.

Uso:
    python test_youtube.py
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path
from typing import Any

import httpx

import actions.youtube as Y
from actions.riassunto import Da_riassumere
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


def con_json(nome: str, dati: Any) -> str:
    return (f"<html><script>var altro = 1;</script><script>var {nome} = {json.dumps(dati)};"
            f"var dopo = 2;</script></html>")


def video(vid: str, titolo: str = "", canale: str = "") -> dict[str, Any]:
    return {"videoRenderer": {"videoId": vid, "title": {"runs": [{"text": titolo or f"Titolo {vid}"}]},
                              "ownerText": {"runs": [{"text": canale or "Canale"}]}}}


RISULTATI = con_json("ytInitialData", {"contents": {"sectionListRenderer": {"contents": [
    {"reelShelfRenderer": {"items": [{"reelItemRenderer": {"videoId": "SHORT000001"}}]}},
    video("AAAAAAAAAA1"), video("BBBBBBBBBB2"), video("AAAAAAAAAA1")]}}})

GUARDA = con_json("ytInitialPlayerResponse", {
    "videoDetails": {"title": "Una lezione }; con parentesi", "author": "Prof", "viewCount": "1234567",
                     "lengthSeconds": "3725", "isLiveContent": False},
    "microformat": {"playerMicroformatRenderer": {"publishDate": "2026-09-01T10:00:00-07:00"}},
}) + '<script>{"likeCount":"4321"}</script>'

DIRETTA = con_json("ytInitialPlayerResponse", {
    "videoDetails": {"title": "Radio", "author": "Lofi", "viewCount": "10", "lengthSeconds": "0",
                     "isLiveContent": True}})

TENDENZE = con_json("ytInitialData", {"tabs": [{"items": [video(f"T{i:010d}", f"Tendenza {i}", f"Canale {i}")
                                                          for i in range(12)]}]})
TENDENZE_VUOTE = con_json("ytInitialData", {"contents": {"messaggio": "Prova a cercare qualcosa"}})

pagine: dict[str, Any] = {}
chieste: list[tuple[str, dict[str, str]]] = []
aperti: list[str] = []
apertura_riesce = [True]
aperta_nel_browser: list[Da_riassumere | None] = [None]


def pagina_finta(percorso: str, parametri: dict[str, str]) -> str:
    chieste.append((percorso, dict(parametri)))
    risposta = pagine.get(percorso)
    if isinstance(risposta, Exception):
        raise risposta
    if risposta is None:
        raise httpx.ConnectError("rete giu'")
    return risposta


def apri_finto(url: str) -> bool:
    aperti.append(url)
    return apertura_riesce[0]


def rifai() -> None:
    pagine.clear()
    chieste.clear()
    aperti.clear()
    apertura_riesce[0] = True
    aperta_nel_browser[0] = None


Y.pagina = pagina_finta  # type: ignore[assignment]
Y.apri = apri_finto  # type: ignore[assignment]
Y.pagina_aperta = lambda: aperta_nel_browser[0]  # type: ignore[assignment]


class Registro:
    def __init__(self) -> None:
        self.righe: list[str] = []

    def write_log(self, riga: str) -> None:
        self.righe.append(riga)


print("--- 1. play ---")
rifai()
pagine["/results"] = RISULTATI
reg = Registro()
r = Y.youtube({"action": "play", "query": "lezione di latino"}, player=reg)
check("apre il primo video, non lo Short", aperti == ["https://www.youtube.com/watch?v=AAAAAAAAAA1"], str(aperti))
check("la ricerca chiede solo video", chieste[0] == ("/results", {"search_query": "lezione di latino",
                                                                  "sp": Y.SOLO_VIDEO}), str(chieste))
check("la risposta lo dice", "lezione di latino" in r and r.startswith("Ho messo"), r)
check("il registro dell'HUD ha la ricerca", reg.righe == ["[YouTube] cerco: lezione di latino"], str(reg.righe))
check("senza action e' play", Y.youtube({"query": "x"}).startswith("Ho messo"))
check("gli id non si ripetono", Y.video_nei_risultati(RISULTATI) == ["AAAAAAAAAA1", "BBBBBBBBBB2"])

rifai()
r = Y.youtube({"action": "play", "query": "gatti & cani"})
check("rete giu': apre la pagina dei risultati", len(aperti) == 1 and "/results?" in aperti[0], str(aperti))
check("  con la ricerca codificata", "search_query=gatti+%26+cani" in aperti[0], aperti[0] if aperti else "")
check("  e lo dice", "il video lo sceglie" in r, r)
rifai()
pagine["/results"] = "<html>niente json</html>"
r = Y.youtube({"action": "play", "query": "x"})
check("pagina senza JSON: stessa cosa, niente eccezione", "il video lo sceglie" in r, r)
rifai()
pagine["/results"] = RISULTATI
apertura_riesce[0] = False
r = Y.youtube({"action": "play", "query": "x"})
check("browser che non si apre: lo dice", r.startswith("Non sono riuscito"), r)
rifai()
r = Y.youtube({"action": "play", "query": "  "})
check("senza query non cerca", not chieste and "che cosa vuoi guardare" in r, r)

print("--- 2. get_info ---")
rifai()
pagine["/watch"] = GUARDA
r = Y.youtube({"action": "get_info", "url": "https://youtu.be/AAAAAAAAAA1"})
check("chiede la pagina del video giusto", chieste == [("/watch", {"v": "AAAAAAAAAA1"})], str(chieste))
check("il titolo, anche con }; dentro", "Titolo: Una lezione }; con parentesi" in r, r)
check("canale", "Canale: Prof" in r)
check("visualizzazioni col punto delle migliaia", "Visualizzazioni: 1.234.567" in r)
check("durata oltre l'ora", "Durata: 1:02:05" in r)
check("mi piace", "Mi piace: 4.321" in r)
check("data all'italiana", "Pubblicato: 01/09/2026" in r)
rifai()
pagine["/watch"] = GUARDA
Y.youtube({"action": "get_info", "url": "www.youtube.com/watch?v=BBBBBBBBBB2&t=30"})
check("l'indirizzo senza https va bene", chieste == [("/watch", {"v": "BBBBBBBBBB2"})], str(chieste))
rifai()
pagine["/watch"] = DIRETTA
r = Y.youtube({"action": "get_info", "url": "https://www.youtube.com/watch?v=CCCCCCCCCC3"})
check("una diretta e' «in diretta», non 0:00", "Durata: in diretta" in r, r)
rifai()
r = Y.youtube({"action": "get_info", "url": "https://www.youtube.com/@canale"})
check("un indirizzo che non e' un video si rifiuta", not chieste and "non è l'indirizzo" in r, r)
rifai()
pagine["/watch"] = GUARDA
aperta_nel_browser[0] = Da_riassumere("https://www.youtube.com/watch?v=DDDDDDDDDD4", "Video", True)
Y.youtube({"action": "get_info"})
check("senza indirizzo: il video aperto nel browser", chieste == [("/watch", {"v": "DDDDDDDDDD4"})], str(chieste))
rifai()
aperta_nel_browser[0] = Da_riassumere("https://www.corriere.it/", "Corriere", False)
r = Y.youtube({"action": "get_info"})
check("una pagina che non e' un video: chiede l'indirizzo", not chieste and "dammi l'indirizzo" in r, r)
rifai()
pagine["/watch"] = httpx.HTTPStatusError("429", request=httpx.Request("GET", "https://x"),
                                         response=httpx.Response(429))
r = Y.youtube({"action": "get_info", "url": "https://youtu.be/AAAAAAAAAA1"})
check("YouTube che rifiuta: una frase", r == "Non riesco a leggere le informazioni del video.", r)

print("--- 3. trending ---")
rifai()
pagine["/feed/trending"] = TENDENZE
r = Y.youtube({"action": "trending", "region": "us"})
check("il paese si scrive maiuscolo", chieste == [("/feed/trending", {"gl": "US"})], str(chieste))
righe = r.splitlines()
check("al massimo otto", len(righe) == 1 + Y.TENDENZE_MAX, str(len(righe)))
check("numerati, con il canale", righe[1] == "1. Tendenza 0 — Canale 0", righe[1] if len(righe) > 1 else r)
rifai()
pagine["/feed/trending"] = TENDENZE
Y.youtube({"action": "trending"})
check("il paese predefinito e' l'Italia", chieste == [("/feed/trending", {"gl": "IT"})], str(chieste))
rifai()
pagine["/feed/trending"] = TENDENZE_VUOTE
r = Y.youtube({"action": "trending"})
check("pagina vuota: lo dice, senza elenco", "non pubblica più" in r and "1." not in r, r)
rifai()
r = Y.youtube({"action": "trending", "region": "Italia'--"})
check("un paese scritto male non si chiede", not chieste and "due lettere" in r, r)

print("--- 4. il resto ---")
r = Y.youtube({"action": "scarica"})
check("azione sconosciuta: una frase", "non so fare «scarica»" in r, r)
riassunti: list[dict[str, Any]] = []
import actions.riassunto as R  # noqa: E402

R.riassunto = lambda parameters=None, response=None, player=None: (riassunti.append(parameters or {}) or "sunto")  # type: ignore[assignment]
r = Y.youtube({"action": "summarize", "url": "https://youtu.be/AAAAAAAAAA1"})
check("summarize passa al riassunto con l'indirizzo", r == "sunto" and riassunti == [{"url": "https://youtu.be/AAAAAAAAAA1"}],
      str(riassunti))

print("--- 5. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.youtube", "from actions.youtube " in sorgente and "actions.youtube_video" not in sorgente)
dichiarazione = None
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value == "youtube_video":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione youtube_video c'e'", dichiarazione is not None)
if dichiarazione:
    campi = set(dichiarazione["parameters"]["properties"])
    check("con action, query, region e url", {"action", "query", "region", "url"} <= campi, str(campi))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
