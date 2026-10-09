"""
test_spotify.py
----------------
Verifica il controllo di Spotify senza chiamare Spotify: le risposte HTTP
sono simulate, ma passano dallo stesso percorso reale (autenticazione,
scelta del dispositivo, ricerca, azione, messaggi d'errore).

Uso:
    python test_spotify.py
"""

from __future__ import annotations

import sys
from typing import Any

import actions.spotify_control as S
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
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


# ── finto Spotify ─────────────────────────────────────────────────────
chiamate: list[tuple[str, str, dict]] = []


class _Resp:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data if data is not None else {}
        self.ok = 200 <= status < 300
        self.content = b"{}" if data is not None else b""
        self.headers: dict[str, str] = {}
        self.text = "errore simulato"

    def json(self):
        return self._data


DISPOSITIVI = {"devices": [
    {"id": "dev-pc", "name": "PC di Alberto", "is_active": True},
    {"id": "dev-tel", "name": "Telefono", "is_active": False},
]}

BRANO = {
    "id": "t1", "uri": "spotify:track:t1", "name": "Comfortably Numb",
    "artists": [{"name": "Pink Floyd"}], "album": {"name": "The Wall"},
}


def _finto_request(method, url, **kw):
    chiamate.append((method, url, kw))
    if "/me/player/devices" in url:
        return _Resp(200, DISPOSITIVI)
    if "/search" in url:
        tipo = kw.get("params", {}).get("type", "track")
        item = dict(BRANO) if tipo == "track" else {
            "uri": f"spotify:{tipo}:x1", "name": "Pink Floyd",
            "artists": [{"name": "Pink Floyd"}],
        }
        return _Resp(200, {f"{tipo}s": {"items": [item]}})
    if "currently-playing" in url:
        return _Resp(200, {"item": BRANO, "is_playing": True})
    if url.rstrip("/").endswith("/me/player"):
        return _Resp(200, {"item": BRANO, "is_playing": True})
    if "/me/playlists" in url:
        return _Resp(200, {"items": [{"id": "pl1", "name": "Preferiti 2025"}]})
    return _Resp(204)


S.requests.request = _finto_request           # type: ignore[assignment]


class _SessioneFinta:
    """Al posto della sessione HTTP condivisa di spotify_control.

    Il modulo non chiama piu' `requests.request` ma una sessione riusata
    (una connessione sola): senza questa, gli stub su `S.requests` qui
    sotto non vedrebbero nessuna chiamata e le prove parlerebbero con
    Spotify vero. Delega a quello che c'e' in `S.requests` in quel momento,
    cosi' ogni prova che cambia lo stub continua a funzionare com'era."""

    def request(self, *a: Any, **k: Any) -> Any:
        return S.requests.request(*a, **k)

    def post(self, *a: Any, **k: Any) -> Any:
        return S.requests.post(*a, **k)


S._sessione = _SessioneFinta()                # type: ignore[assignment]
S.access_token = lambda: "token-finto"        # type: ignore[assignment]
# Le prove da 1 a 12 verificano il percorso con Spotify collegato: senza
# questo stub cadrebbero tutte nel ripiego.
S.is_linked = lambda: True                    # type: ignore[assignment]
# E con Premium: senza dirlo, l'account risulterebbe gratuito e i comandi
# di riproduzione prenderebbero la strada dei tasti multimediali.
S._tipo_account = "premium"                   # type: ignore[assignment]


def esegui(**args) -> str:
    chiamate.clear()
    return S.spotify_control(parameters=args)


# ══════════════════════════════════════════════════════════════════════
print("--- 1. riproduzione ---")
r = esegui(action="play", query="Comfortably Numb")
check("cerca e riproduce un brano", "Comfortably Numb" in r and "Pink Floyd" in r, r)
check("usa l'endpoint di riproduzione",
      any("/me/player/play" in c[1] for c in chiamate))
check("passa il dispositivo attivo",
      any(c[2].get("params", {}).get("device_id") == "dev-pc" for c in chiamate))
check("manda l'uri del brano",
      any("uris" in (c[2].get("json") or {}) for c in chiamate))

r = esegui(action="play")
check("senza query riprende e basta", "ripresa" in r.lower(), r)
check("non fa ricerche inutili", not any("/search" in c[1] for c in chiamate))

r = esegui(action="play", query="Pink Floyd", type="artist")
check("puo' riprodurre un artista", "Pink Floyd" in r, r)
check("per un artista usa context_uri",
      any("context_uri" in (c[2].get("json") or {}) for c in chiamate))

print("--- 2. comandi di trasporto ---")
for azione, atteso in (("pause", "pausa"), ("next", "successiva"),
                       ("previous", "precedente")):
    r = esegui(action=azione)
    check(f"{azione}", atteso in r.lower(), r)

print("--- 3. sinonimi italiani ---")
for azione in ("metti", "riproduci", "pausa", "prossimo", "avanti",
               "indietro", "coda", "casuale", "ripeti", "salva",
               "dispositivi", "cerca"):
    r = esegui(action=azione, query="test", value="on")
    check(f"«{azione}» riconosciuto", "sconosciuta" not in r.lower(), r[:50])

print("--- 4. volume ---")
r = esegui(action="volume", value="40")
check("imposta il volume", "40" in r, r)
check("lo manda a Spotify",
      any(c[2].get("params", {}).get("volume_percent") == 40 for c in chiamate))
check("oltre 100 viene limitato", "100" in esegui(action="volume", value="250"))
check("sotto zero viene limitato", "0 per cento" in esegui(action="volume", value="-9"))
check("accetta il simbolo di percentuale", "55" in esegui(action="volume", value="55%"))
check("un volume non numerico non rompe",
      "0 a 100" in esegui(action="volume", value="fortissimo"))

print("--- 5. casuale e ripetizione ---")
check("shuffle acceso", "attivata" in esegui(action="shuffle", value="on"))
check("shuffle spento", "disattivata" in esegui(action="shuffle", value="off"))
check("ripeti un brano", "questo brano" in esegui(action="repeat", value="track"))
check("ripeti tutto", "tutta la lista" in esegui(action="repeat", value="all"))
check("ripetizione spenta", "disattivata" in esegui(action="repeat", value="off"))

print("--- 6. coda, preferiti, playlist ---")
r = esegui(action="queue", query="Wish You Were Here")
check("accoda un brano", "coda" in r.lower(), r)
check("chiede la coda a Spotify", any("/me/player/queue" in c[1] for c in chiamate))
check("senza titolo chiede cosa", "Cosa" in esegui(action="queue"))

r = esegui(action="like")
check("salva nei preferiti", "preferiti" in r.lower(), r)
# Dal 2026 /me/tracks non c'e' piu': la libreria e' /me/library, con gli
# indirizzi spotify: al posto degli id.
check("usa PUT su /me/library, con l'indirizzo del brano",
      any(c[0] == "PUT" and c[1].endswith("/me/library")
          and c[2].get("params", {}).get("uris") == "spotify:track:t1" for c in chiamate),
      str([c[:2] for c in chiamate]))
r = esegui(action="unlike")
check("toglie dai preferiti", "Tolto" in r, r)
check("usa DELETE su /me/library, con l'indirizzo del brano",
      any(c[0] == "DELETE" and c[1].endswith("/me/library")
          and c[2].get("params", {}).get("uris") == "spotify:track:t1" for c in chiamate))
check("e mai il vecchio /me/tracks", not any("/me/tracks" in c[1] for c in chiamate))

check("elenca le playlist", "Preferiti 2025" in esegui(action="playlists"))
r = esegui(action="add_to_playlist", query="Preferiti")
check("aggiunge alla playlist", "Preferiti 2025" in r, r)
check("su /playlists/{id}/items (dal 2026; .../tracks non c'e' piu')",
      any(c[0] == "POST" and c[1].endswith("/playlists/pl1/items")
          and (c[2].get("json") or {}).get("uris") == ["spotify:track:t1"] for c in chiamate),
      str([c[:2] for c in chiamate]))
check("playlist inesistente lo dice",
      "Non trovo" in esegui(action="add_to_playlist", query="inventata"))

print("--- 7. cosa sta suonando ---")
r = esegui(action="current")
check("legge il brano", "Comfortably Numb" in r, r)
check("dice anche l'album", "The Wall" in r, r)

print("--- 8. dispositivi ---")
r = esegui(action="devices")
check("elenca i dispositivi", "PC di Alberto" in r and "Telefono" in r, r)
check("segnala quale è in uso", "in uso" in r, r)
r = esegui(action="transfer", query="Telefono")
check("sposta la riproduzione", "Telefono" in r, r)
check("dispositivo inesistente lo dice",
      "Non trovo" in esegui(action="transfer", query="frigorifero"))

print("--- 9. errori di Spotify tradotti ---")
S.requests.request = lambda *a, **k: _Resp(403)    # type: ignore[assignment]
check("403 parla di Premium", "Premium" in esegui(action="pause"))
S.requests.request = lambda *a, **k: _Resp(404)    # type: ignore[assignment]
check("404 parla di dispositivo", "dispositivo" in esegui(action="pause").lower())
S.requests.request = lambda *a, **k: _Resp(401)    # type: ignore[assignment]
check("401 dice di ricollegare", "setup_spotify" in esegui(action="pause"))
S.requests.request = lambda *a, **k: _Resp(429)    # type: ignore[assignment]
check("429 dice di aspettare", "riprova" in esegui(action="pause").lower())


def _esplode(*a, **k):
    raise S.requests.RequestException("rete giù")


S.requests.request = _esplode                       # type: ignore[assignment]
check("rete assente non solleva",
      "connessione" in esegui(action="pause").lower())

S.requests.request = _finto_request                 # type: ignore[assignment]

print("--- 10. nessun dispositivo acceso ---")
# Prima rispondeva "apri Spotify e riprova". Adesso il brano lo trova
# lo stesso e lo fa partire aprendo l'applicazione: e' quello che
# l'utente avrebbe fatto a mano, fatto da lui.
_apri_10 = S._apri_uri
aperti_10: list[str] = []
S._apri_uri = lambda u: aperti_10.append(u) or True  # type: ignore[assignment]
_search_10 = S._search
S._search = lambda q, t="track", limit=5: (          # type: ignore[assignment]
    [{"uri": "spotify:track:abc", "name": "Qualcosa",
      "artists": [{"name": "Tizio"}]}] if t == "track" else [])
S.requests.request = lambda m, u, **k: (            # type: ignore[assignment]
    _Resp(200, {"devices": []}) if "devices" in u else _Resp(204))
r = esegui(action="play", query="qualcosa")
check("senza dispositivo apre l'applicazione",
      aperti_10 == ["spotify:track:abc"], str(aperti_10))
check("e la fa partire lo stesso", "in riproduzione" in r.lower(), r)
S._apri_uri = _apri_10                              # type: ignore[assignment]
S._search = _search_10                              # type: ignore[assignment]
check("elenco vuoto gestito", "nessun dispositivo" in esegui(action="devices").lower())
S.requests.request = _finto_request                 # type: ignore[assignment]

print("--- 11. azione sconosciuta ---")
r = esegui(action="cucina_la_pasta")
check("lo dice e suggerisce", "sconosciuta" in r and "riprodurre" in r, r[:60])

print("--- 12. senza collegamento ---")
vero_token = S.access_token
S.access_token = lambda: (_ for _ in ()).throw(   # type: ignore[assignment]
    S.SpotifyError("Spotify non è ancora collegato. Lancia: python setup_spotify.py"))
r = esegui(action="play")
check("dice come collegarlo", "setup_spotify.py" in r, r)
S.access_token = vero_token                        # type: ignore[assignment]

print("--- 12b. senza Client ID fa comunque qualcosa ---")
# È il caso reale del primo avvio: nessun setup fatto.
S.is_linked = lambda: False                       # type: ignore[assignment]
premuti: list[str] = []
aperti: list[str] = []
S._apri_uri = lambda u: (aperti.append(u), True)[1]   # type: ignore[assignment]

class _FintoPyAutoGUI:
    @staticmethod
    def press(k): premuti.append(k)

import sys as _sys  # noqa: E402
_sys.modules["pyautogui"] = _FintoPyAutoGUI          # type: ignore[assignment]

r = esegui(action="pause")
check("la pausa funziona lo stesso", "pausa" in r.lower(), r)
check("usa il tasto multimediale", "playpause" in premuti, str(premuti))
check("dice come sbloccare il resto", "setup_spotify.py" in r)

premuti.clear()
r = esegui(action="next")
check("traccia successiva funziona", "successiva" in r.lower(), r)
check("tasto giusto", premuti == ["nexttrack"], str(premuti))

premuti.clear()
r = esegui(action="previous")
check("traccia precedente funziona", premuti == ["prevtrack"], str(premuti))

r = esegui(action="play", query="White Trevor")
check("«metti X» apre la ricerca in Spotify", "White Trevor" in r, r)
check("usa lo schema spotify:",
      bool(aperti) and aperti[0].startswith("spotify:search:"),
      str(aperti))
check("il titolo e' codificato nell'uri", "White" in aperti[0], aperti[0])
check("non risponde piu' con 'manca la chiave'", "config/api_keys" not in r, r)

r = esegui(action="volume", value="50")
check("il volume avvisa che e' quello di sistema",
      "sistema" in r.lower(), r)

r = esegui(action="playlists")
check("le azioni impossibili lo dicono chiaramente",
      "non e" in r.lower().replace("è", "e") and "setup_spotify" in r, r)

S.is_linked = lambda: True                        # type: ignore[assignment]
del _sys.modules["pyautogui"]

print("--- 13. il tool è dichiarato e instradato ---")
import ast  # noqa: E402

src = open("main.py", encoding="utf-8").read()
tree = ast.parse(src)
decls: Any = None
for n in tree.body:
    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "TOOL_DECLARATIONS":
        decls = ast.literal_eval(n.value)
assert decls is not None
sp = [d for d in decls if d["name"] == "spotify"]
check("il tool 'spotify' è dichiarato", len(sp) == 1)
if sp:
    props = sp[0]["parameters"]["properties"]
    check("ha action, query, value, type",
          {"action", "query", "value", "type"} <= set(props))
    check("action è obbligatoria", sp[0]["parameters"]["required"] == ["action"])
    desc = sp[0]["description"].lower()
    check("dice a Gemini di preferirlo per la musica",
          "musica" in desc and "preferisci" in desc)
check("è instradato in _execute_tool", '"spotify": lambda a: spotify_control(parameters=a, player=ui)' in src)

print("--- 14. il token non finisce su git ---")
import subprocess  # noqa: E402

esito = subprocess.run(["git", "check-ignore", "config/spotify_token.json"],
                       capture_output=True, text=True)
check("spotify_token.json è ignorato da git", esito.returncode == 0)

print("--- la canzone giusta, o niente ---")
# Il difetto: chiedere un brano preciso faceva ripartire l'ultima
# canzone ascoltata. Il tasto multimediale sa dire "play", non "play
# questa": premerlo quando e' stato chiesto un titolo e' la risposta
# sbagliata, e sembra che V.O.I.D. non abbia capito.

import actions.comandi_rapidi as PC  # noqa: E402

_vero_apri = S._apri_uri
_vero_linked = S.is_linked
S.is_linked = lambda: False                      # type: ignore[assignment]
aperture: list[str] = []
S._apri_uri = lambda u: aperture.append(u) or True   # type: ignore[assignment]

_tasti: list[str] = []
try:
    import pyautogui as _pg
    _vero_press = _pg.press
    _pg.press = lambda t, *a, **k: _tasti.append(t)   # type: ignore[assignment]
except Exception:
    _vero_press = None

aperture.clear()
_tasti.clear()
r = S.spotify_control({"action": "play", "query": "Zitti e Buoni"})
check("con un titolo NON preme play", "playpause" not in _tasti, str(_tasti))
check("lo dice chiaramente", "non posso farla partire io" in r.lower(), r[:60])
check("e non si prende il merito", "in riproduzione" not in r.lower())
check("apre la ricerca di quel titolo",
      any("Zitti" in u for u in aperture), str(aperture))
check("e dice come risolvere", "setup_spotify" in r)

# Anche se la ricerca non si apre, non deve ripiegare sul tasto play.
aperture.clear()
_tasti.clear()
S._apri_uri = lambda u: False                    # type: ignore[assignment]
r = S.spotify_control({"action": "play", "query": "Maneskin"})
check("se non riesce ad aprire, comunque non preme play",
      "playpause" not in _tasti, str(_tasti))
check("e lo ammette", "non posso metterla" in r.lower(), r[:70])

# Senza titolo, "play" vuol dire davvero "riprendi": quello va bene.
_tasti.clear()
S._apri_uri = _vero_apri                         # type: ignore[assignment]
r = S.spotify_control({"action": "play"})
check("senza titolo riprendere è giusto", "playpause" in _tasti, str(_tasti))

# E accodare un brano preciso ha lo stesso limite.
aperture.clear()
_tasti.clear()
S._apri_uri = lambda u: aperture.append(u) or True   # type: ignore[assignment]
r = S.spotify_control({"action": "queue", "query": "Bohemian Rhapsody"})
check("anche accodare un titolo non preme play",
      "playpause" not in _tasti, str(_tasti))

S._apri_uri = _vero_apri                         # type: ignore[assignment]
S.is_linked = _vero_linked                       # type: ignore[assignment]

print("--- il tasto multimediale non finge di saper scegliere ---")
_tasti.clear()
r = PC.controlla_musica("Zitti e Buoni")
check("un titolo non diventa un play", "playpause" not in _tasti, str(_tasti))
check("e viene rimandato a spotify", "spotify" in r.lower(), r[:70])
_tasti.clear()
r = PC.controlla_musica("play_pausa")
check("i comandi veri passano ancora", "playpause" in _tasti, str(_tasti))
_tasti.clear()
check("e anche prossimo", "nexttrack" in (PC.controlla_musica("prossimo"), _tasti)[1]
      or "nexttrack" in _tasti)

if _vero_press is not None:
    import pyautogui as _pg
    _pg.press = _vero_press                       # type: ignore[assignment]

print("--- Gemini viene istruito a passare il titolo ---")
import re as _re  # noqa: E402

with open("main.py", encoding="utf-8") as _f:
    sorgente_main = _f.read()
# Le descrizioni sono scritte come stringhe adiacenti su piu' righe: per
# cercarci dentro una frase intera vanno prima ricongiunte.
unito = _re.sub(r'"\s*\n\s*"', "", sorgente_main)
check("la dichiarazione di spotify insiste sulla query",
      "metti quel nome in 'query'" in unito)
check("e spiega cosa succede se non lo fa",
      "riparte la canzone di prima" in unito)
check("controlla_musica dichiara di non saper scegliere",
      "NON sa scegliere cosa suonare" in unito)
prompt_txt = open("core/prompt.txt", encoding="utf-8").read()
check("il prompt ha la regola sulla musica", "MUSIC — one rule" in prompt_txt)
check("che vieta la query vuota con un titolo",
      "empty query" in prompt_txt)

print("--- l'account gratuito ---")
# L'API di Spotify rifiuta i comandi di riproduzione a chi non ha
# Premium. Ma la RICERCA la concede, e l'applicazione installata obbedisce
# ai propri indirizzi: si cerca con l'una e si fa partire con l'altra.

_linked = S.is_linked
_apri = S._apri_uri
_search = S._search
_conto = S._tipo_account

S.is_linked = lambda: True                        # type: ignore[assignment]
S._tipo_account = "free"                          # type: ignore[assignment]
aperti: list[str] = []
S._apri_uri = lambda u: aperti.append(u) or True  # type: ignore[assignment]
S._search = lambda q, t="track", limit=5: (       # type: ignore[assignment]
    [{"uri": "spotify:track:7hQ", "name": "Zitti e Buoni",
      "artists": [{"name": "Maneskin"}]}] if t == "track" else [])

premuti: list[str] = []
try:
    import pyautogui as _pg2
    _press = _pg2.press
    _pg2.press = lambda t, *a, **k: premuti.append(t)   # type: ignore[assignment]
except Exception:
    _press = None

aperti.clear()
premuti.clear()
r = S.spotify_control({"action": "play", "query": "Zitti e Buoni"})
check("col gratuito la canzone parte davvero",
      "in riproduzione" in r.lower(), r[:60])
check("e parte QUELLA canzone", aperti == ["spotify:track:7hQ"], str(aperti))
check("senza premere il tasto play", "playpause" not in premuti, str(premuti))
check("il nome riportato è quello trovato", "Zitti e Buoni" in r)

# Senza titolo "play" vuol dire riprendi: il tasto va benissimo.
aperti.clear()
premuti.clear()
r = S.spotify_control({"action": "play"})
check("riprendere usa il tasto", "playpause" in premuti, str(premuti))
check("e non apre niente", aperti == [])

# Pausa e cambio traccia: l'API direbbe 403, i tasti funzionano.
for azione, atteso in (("pause", "playpause"), ("next", "nexttrack"),
                       ("previous", "prevtrack")):
    premuti.clear()
    r = S.spotify_control({"action": azione})
    check(f"«{azione}» passa dai tasti", premuti == [atteso], str(premuti))
    check("e non consiglia setup_spotify (è già collegato)",
          "setup_spotify" not in r, r[:70])
    # La nota adesso dice che i tasti non passano dalle API, che e' il
    # motivo vero e vale sia col gratuito sia con l'API chiusa.
    check("ma spiega perché", "API" in r or "gratuit" in r.lower(), r[:70])

# Quello che col gratuito non si può fare va detto, non tentato.
for azione in ("shuffle", "repeat", "seek"):
    r = S.spotify_control({"action": azione, "value": "on"})
    check(f"«{azione}» viene rifiutato con chiarezza",
          "gratuito" in r.lower() and "premium" in r.lower(), r[:60])

r = S.spotify_control({"action": "queue", "query": "Bohemian Rhapsody"})
check("accodare lo dice, e offre l'alternativa",
      "premium" in r.lower() and "metti" in r.lower(), r[:80])

print("--- e con Premium resta tutto come prima ---")
S._tipo_account = "premium"                       # type: ignore[assignment]
chiamate_premium: list[tuple] = []
_vero_api = S._api


def _finta_api(metodo, percorso, **kw):
    chiamate_premium.append((metodo, percorso, kw.get("json")))
    if percorso == "/me/player":
        return {"device": {"id": "abc"}, "is_playing": True}
    if percorso == "/me/player/devices":
        return {"devices": [{"id": "abc", "is_active": True, "name": "PC"}]}
    return {}


S._api = _finta_api                               # type: ignore[assignment]
aperti.clear()
r = S.spotify_control({"action": "play", "query": "Zitti e Buoni"})
check("con Premium comanda l'API",
      any(p == "/me/player/play" for _, p, _ in chiamate_premium),
      str(chiamate_premium))
check("e non serve aprire l'applicazione", aperti == [], str(aperti))
check("chiedendo il brano giusto",
      any(j == {"uris": ["spotify:track:7hQ"]} for _, _, j in chiamate_premium),
      str([j for _, _, j in chiamate_premium]))

# Se l'API dice di no lo stesso, si ripiega invece di arrendersi.
def _api_che_rifiuta(metodo, percorso, **kw):
    if "player/play" in percorso:
        raise S.SpotifyError("Nessun dispositivo attivo.")
    return _finta_api(metodo, percorso, **kw)


S._api = _api_che_rifiuta                         # type: ignore[assignment]
aperti.clear()
r = S.spotify_control({"action": "play", "query": "Zitti e Buoni"})
check("se l'API rifiuta si passa all'applicazione",
      aperti == ["spotify:track:7hQ"], str(aperti))
check("e la canzone parte comunque", "in riproduzione" in r.lower(), r[:50])

S._api = _vero_api                                # type: ignore[assignment]
S.is_linked = _linked                             # type: ignore[assignment]
S._apri_uri = _apri                               # type: ignore[assignment]
S._search = _search                               # type: ignore[assignment]
S._tipo_account = _conto                          # type: ignore[assignment]
if _press is not None:
    import pyautogui as _pg2
    _pg2.press = _press                           # type: ignore[assignment]

print("--- collegato, ma con l'API chiusa ---")
# Spotify pretende che il proprietario dell'applicazione abbia Premium
# perche' l'API funzioni — per QUALUNQUE cosa, ricerca compresa. Il token
# si ottiene lo stesso e sembra tutto a posto, poi ogni chiamata risponde
# 403. Se non lo si riconosce, V.O.I.D. riferisce errori invece di fare
# quel poco che puo'.
_linked2 = S.is_linked
_apri2 = S._apri_uri
_api2 = S._api

S.is_linked = lambda: True                        # type: ignore[assignment]
S._api_viva = None                                # type: ignore[assignment]
S._tipo_account = None                            # type: ignore[assignment]


def _api_chiusa(metodo, percorso, **kw):
    raise S.SpotifyError("Active premium subscription required for the "
                         "owner of the app.")


S._api = _api_chiusa                              # type: ignore[assignment]
aperti2: list[str] = []
S._apri_uri = lambda u: aperti2.append(u) or True  # type: ignore[assignment]

check("riconosce che l'API non risponde", S.api_utilizzabile() is False)
check("e non la considera Premium", S._ha_premium() is False)

r = S.spotify_control({"action": "play", "query": "Zitti e Buoni"})
check("non riferisce un errore crudo", "403" not in r and "Error" not in r, r[:60])
check("apre comunque la ricerca",
      any("Zitti" in u for u in aperti2), str(aperti2))
check("dice il motivo vero, non «serve Premium per riprodurre»",
      "API" in r, r[:70])
check("e NON dice che non è collegato", "non è collegato" not in r, r[:70])

check("known_names non solleva con l'API chiusa", S.known_names() == [])

print("--- un 403 non vuol dire una cosa sola ---")


class _RispostaFinta:
    def __init__(self, motivo):
        self._motivo = motivo

    def json(self):
        return {"error": {"status": 403, "reason": self._motivo,
                          "message": self._motivo}}

    @property
    def text(self):
        return self._motivo


msg = S._spiega_403(_RispostaFinta("PREMIUM_REQUIRED"), "/me/player/play")
check("su un comando di riproduzione parla di Premium",
      "Premium" in msg, msg[:50])
msg = S._spiega_403(_RispostaFinta("Insufficient client scope"), "/me")
check("sulla lettura del profilo parla di permessi",
      "permesso" in msg or "sviluppo" in msg, msg[:60])
check("e dice cosa fare", "setup_spotify" in msg)

check("il permesso per leggere il profilo è richiesto",
      "user-read-private" in S.SCOPES)
check("e quello per gli artisti che segui (il vocabolario della voce legge /me/following)",
      "user-follow-read" in S.SCOPES.split())

print("--- Premium, ora che Spotify non lo dice piu' ---")
# Da febbraio 2026 /me non ha piu' il campo `product` per le app in
# modalita' sviluppo; e un'app cosi' risponde solo se chi l'ha creata ha
# Premium. Senza dedurlo, ogni account risultava gratuito: pausa, volume e
# coda finivano sui tasti invece che sull'API.
profili = {"/me": {"id": "utente", "display_name": "Utente"}}
S._api = lambda metodo, percorso, **kw: profili.get(percorso)  # type: ignore[assignment]
S._tipo_account = None                            # type: ignore[assignment]
S._api_viva = None                                # type: ignore[assignment]
check("/me risponde senza `product`: Premium", S.tipo_account() == "premium", S.tipo_account())
check("e i comandi di riproduzione passano dall'API", S._ha_premium())
profili["/me"] = {"id": "utente", "product": "free"}
S._tipo_account = None                            # type: ignore[assignment]
check("se il campo torna, vale lui", S.tipo_account() == "free")
S._api = _api_chiusa                              # type: ignore[assignment]
S._tipo_account = None                            # type: ignore[assignment]
check("se /me non risponde non si sa, e non e' Premium", S.tipo_account() == "")
S._tipo_account = None                            # type: ignore[assignment]

S.is_linked = _linked2                            # type: ignore[assignment]
S._apri_uri = _apri2                              # type: ignore[assignment]
S._api = _api2                                    # type: ignore[assignment]
S._api_viva = None                                # type: ignore[assignment]

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
