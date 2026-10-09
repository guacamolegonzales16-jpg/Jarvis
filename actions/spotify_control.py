"""
actions/spotify_control.py
---------------------------
Controllo completo di Spotify a voce: tutto quello che si farebbe
cliccando nell'app.

AUTENTICAZIONE
Usa OAuth 2.0 con PKCE, il flusso pensato per le applicazioni desktop:
non richiede un client secret, che in un programma installato sul PC
dell'utente non sarebbe comunque segreto. Il primo collegamento apre il
browser una volta sola; da lì in poi il token si rinnova da solo.

COSA SERVE UNA VOLTA SOLA
Un Client ID gratuito da developer.spotify.com, con
    http://127.0.0.1:8888/callback
registrato fra i Redirect URI dell'app. Poi `python setup_spotify.py`.

LE REGOLE DI FEBBRAIO 2026
Un'app in modalita' sviluppo (quella che si crea su developer.spotify.com)
funziona solo se chi l'ha creata ha Premium, e /me non dice piu' il tipo di
account: vedi tipo_account(). Preferiti e playlist hanno cambiato indirizzo
(/me/library, /playlists/{id}/items) e la ricerca da' al massimo 10 risultati.

LIMITE DI SPOTIFY, NON DI QUESTO CODICE
SENZA PREMIUM
L'API di Spotify rifiuta i comandi di riproduzione a chi ha l'account
gratuito: /me/player/play risponde 403 e basta. La ricerca invece
funziona benissimo anche col gratuito.

Da questa asimmetria esce la via d'uscita. Quello che manca al gratuito
non e' sapere QUALE brano — quello lo dice la ricerca — ma poter ordinare
all'app di suonarlo dall'esterno. E c'e' un secondo modo di ordinarglielo
che non passa dall'API: aprire l'indirizzo "spotify:track:<id>", che
l'applicazione installata gestisce da sola e riproduce.

Quindi: si cerca con l'API (permesso), si prende l'identificativo esatto,
e si fa partire con l'indirizzo (permesso anche quello). Il risultato per
chi ascolta e' lo stesso: chiedi una canzone, parte quella canzone.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import requests


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR = _base_dir()
CONFIG_DIR = BASE_DIR / "config"
API_KEYS = CONFIG_DIR / "api_keys.json"
TOKEN_FILE = CONFIG_DIR / "spotify_token.json"

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"

REDIRECT_URI = "http://127.0.0.1:8888/callback"

# Tutto ciò che serve per fare a voce quello che si fa cliccando.
SCOPES = " ".join([
    # Senza questo /me risponde 403, e V.O.I.D. non riesce nemmeno a
    # sapere se l'account e' Premium — cioe' quale strada prendere.
    "user-read-private",
    "user-read-playback-state",
    "user-modify-playback-state",
    "user-read-currently-playing",
    "playlist-read-private",
    "playlist-read-collaborative",
    "playlist-modify-private",
    "playlist-modify-public",
    "user-library-read",
    "user-library-modify",
    # Gli artisti che segui, per il vocabolario della voce (known_names):
    # senza, /me/following rispondeva 403 e restavano fuori in silenzio.
    "user-follow-read",
    "user-follow-modify",
    "user-top-read",
])


class SpotifyError(RuntimeError):
    """Errore con un messaggio già comprensibile all'utente."""


# UNA CONNESSIONE SOLA, RIUSATA
# `requests.request` crea una sessione nuova a ogni chiamata, cioè una
# connessione nuova: TCP e stretta di mano TLS con api.spotify.com da capo,
# ogni volta. Misurato il 2026-09-23 su /me/player/devices: 118 ms di
# mediana così, 48 ms riusando la connessione (12 prove per parte, gli
# intervalli non si toccano). Un comando a voce fa due o tre chiamate di
# fila, e all'avvio i nomi per il vocabolario sono altre tre.
_sessione: requests.Session | None = None
_lucchetto_sessione = threading.Lock()
# Un rinnovo del token alla volta: le chiamate ora possono partire insieme
# (known_names), e tre rinnovi paralleli sarebbero tre richieste e tre
# scritture dello stesso file.
_lucchetto_token = threading.Lock()


def _http() -> requests.Session:
    """La sessione HTTP condivisa (urllib3 tiene il pool, thread-safe)."""
    global _sessione
    with _lucchetto_sessione:
        if _sessione is None:
            _sessione = requests.Session()
        return _sessione


# ══════════════════════════════════════════════════════════════════════
#  Credenziali e token
# ══════════════════════════════════════════════════════════════════════

def client_id() -> str:
    try:
        return str(json.loads(API_KEYS.read_text(encoding="utf-8"))
                   .get("spotify_client_id", "")).strip()
    except Exception:
        return ""


def _load_tokens() -> dict:
    try:
        return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_tokens(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def is_linked() -> bool:
    return bool(client_id() and _load_tokens().get("refresh_token"))


def _refresh(refresh_token: str) -> dict:
    r = _http().post(
        TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id(),
        },
        timeout=15,
    )
    if r.status_code != 200:
        raise SpotifyError(
            "Il collegamento a Spotify è scaduto. Rilancia setup_spotify.py."
        )
    nuovo = r.json()
    # Spotify non sempre restituisce un nuovo refresh_token: si tiene il vecchio.
    nuovo.setdefault("refresh_token", refresh_token)
    nuovo["expires_at"] = time.time() + int(nuovo.get("expires_in", 3600)) - 60
    save_tokens(nuovo)
    return nuovo


def access_token() -> str:
    """Token valido, rinnovato se serve."""
    if not client_id():
        raise SpotifyError(
            "Spotify non è collegato. Lancia setup_spotify.py."
        )
    tok = _load_tokens()
    if not tok.get("refresh_token"):
        raise SpotifyError(
            "Spotify non è ancora collegato. Lancia: python setup_spotify.py"
        )
    if time.time() >= float(tok.get("expires_at", 0)):
        with _lucchetto_token:
            # Riletto dentro il lucchetto: chi aspettava qui trova il token
            # appena rinnovato da un altro thread, e non ne chiede un altro.
            tok = _load_tokens()
            if time.time() >= float(tok.get("expires_at", 0)):
                tok = _refresh(tok["refresh_token"])
    return tok["access_token"]


# ══════════════════════════════════════════════════════════════════════
#  Chiamate all'API
# ══════════════════════════════════════════════════════════════════════

def _motivo_di_spotify(r: Any) -> str:
    """Il messaggio che Spotify stesso allega all'errore."""
    try:
        corpo = r.json()
    except Exception:
        return (r.text or "")[:200]
    errore = corpo.get("error")
    if isinstance(errore, dict):
        return str(errore.get("reason") or errore.get("message") or "")
    return str(errore or "")[:200]


def _spiega_403(r: Any, percorso: str) -> str:
    """Un 403 puo' voler dire tre cose diverse, e confonderle disorienta.

    Prima qui c'era scritto sempre "richiede un account Premium". E'
    vero solo per i comandi di riproduzione: sulla lettura del profilo un
    403 vuol dire che manca un permesso o che l'applicazione e' ancora in
    modalita' sviluppo — due problemi che si risolvono in modi opposti, e
    dire la cosa sbagliata manda a cercare nel posto sbagliato.
    """
    motivo = _motivo_di_spotify(r)

    if "PREMIUM_REQUIRED" in motivo.upper():
        return ("Questo comando lo permette solo Spotify Premium. Col "
                "gratuito posso far partire un brano aprendo l'app, ma non "
                "comandare la riproduzione dall'esterno.")

    if any(p in percorso for p in ("/player", "/queue")):
        return ("Spotify ha rifiutato il comando di riproduzione"
                + (f": {motivo}" if motivo else
                   ". Di solito vuol dire che serve Premium."))

    # Lettura di dati, non riproduzione: qui Premium non c'entra.
    return (f"Spotify ha negato l'accesso a {percorso}"
            + (f": {motivo}. " if motivo else ". ")
            + "Di solito manca un permesso nell'autorizzazione, oppure "
              "l'app su developer.spotify.com è ancora in modalità "
              "sviluppo e il tuo account non è fra quelli ammessi "
              "(Settings → User Management → Add new user). "
              "Dopo averlo sistemato rilancia: python setup_spotify.py")


def _api(method: str, path: str, **kw) -> Any:
    """Chiamata all'API con i messaggi d'errore tradotti in italiano."""
    url = path if path.startswith("http") else f"{API}{path}"
    headers = {"Authorization": f"Bearer {access_token()}"}
    headers.update(kw.pop("headers", {}))

    r = _http().request(method, url, headers=headers, timeout=15, **kw)

    if r.status_code == 204:
        return None
    if r.status_code == 401:
        raise SpotifyError("Autorizzazione Spotify scaduta. Rilancia setup_spotify.py.")
    if r.status_code == 403:
        raise SpotifyError(_spiega_403(r, path))
    if r.status_code == 404:
        raise SpotifyError(
            "Nessun dispositivo Spotify attivo. Apri Spotify sul computer o "
            "sul telefono e riprova."
        )
    if r.status_code == 429:
        attesa = r.headers.get("Retry-After", "qualche")
        raise SpotifyError(f"Troppe richieste a Spotify: riprova fra {attesa} secondi.")
    if not r.ok:
        raise SpotifyError(f"Spotify ha risposto {r.status_code}.")

    if not r.content:
        return None
    try:
        return r.json()
    except ValueError:
        return None


# ══════════════════════════════════════════════════════════════════════
#  Dispositivi
# ══════════════════════════════════════════════════════════════════════

def _devices() -> list[dict]:
    data = _api("GET", "/me/player/devices") or {}
    return data.get("devices", []) or []


def _active_device() -> str | None:
    """Dispositivo su cui suonare: quello attivo, altrimenti il primo.

    Spotify risponde 404 a ogni comando di riproduzione se non c'è un
    dispositivo attivo, ed è la causa più frequente di "non funziona":
    spesso l'app è aperta ma inattiva, e basta indicarla esplicitamente.
    """
    dispositivi = _devices()
    if not dispositivi:
        return None
    for d in dispositivi:
        if d.get("is_active"):
            return d.get("id")
    return dispositivi[0].get("id")


# "premium" oppure "free". Si chiede una volta: il tipo di account non
# cambia mentre il programma gira, e se cambia basta riavviare.
_tipo_account: str | None = None

# L'API risponde, oppure e' chiusa in blocco. Sono due cose diverse
# dall'essere collegati: si puo' avere un token valido e non poter fare
# NIENTE.
_api_viva: bool | None = None

# Il motivo per cui e' chiusa, con le parole di Spotify.
_motivo_chiusura: str = ""


def api_utilizzabile() -> bool:
    """Se l'API risponde davvero, non solo se c'e' un token.

    Spotify richiede che il proprietario dell'applicazione abbia Premium
    perche' l'API funzioni — non solo per comandare la riproduzione, ma
    per qualunque cosa, ricerca compresa. Con un account gratuito il
    token si ottiene e sembra tutto a posto, poi ogni chiamata risponde
    403. Meglio scoprirlo una volta e prendere l'altra strada, che
    scoprirlo a ogni richiesta e riferire un errore.
    """
    global _api_viva, _motivo_chiusura
    if _api_viva is not None:
        return _api_viva
    if not is_linked():
        _api_viva = False
        return False
    try:
        _api("GET", "/me")
        _api_viva = True
    except SpotifyError as e:
        _api_viva = False
        _motivo_chiusura = str(e)
    except Exception:
        _api_viva = False
    return _api_viva


def perche_api_chiusa() -> str:
    return _motivo_chiusura


def tipo_account() -> str:
    """'premium', 'free', o '' se non si riesce a saperlo.

    Da febbraio 2026 /me non dice piu' il tipo di account alle app in
    modalita' sviluppo, come quella di V.O.I.D.: il campo `product` non c'e'
    piu' (guida di Spotify alla migrazione di febbraio 2026). Da allora pero'
    un'app in modalita' sviluppo risponde solo se chi l'ha creata ha
    Premium: se /me risponde, e ad autorizzarla e' stato chi l'ha creata
    (qui l'utente stesso, con setup_spotify.py), l'account e' Premium. Senza
    questa deduzione ogni account risultava gratuito, e pausa, volume, coda
    e casuale prendevano la strada dei tasti invece di quella dell'API. Se
    il campo torna, vale lui.
    """
    global _tipo_account
    if _tipo_account is None:
        try:
            prodotto = (_api("GET", "/me") or {}).get("product")
            _tipo_account = str(prodotto) if prodotto else "premium"
        except Exception:
            _tipo_account = ""
    return _tipo_account


def _ha_premium() -> bool:
    return _api_viva is not False and tipo_account() == "premium"


def _riproduci_con_app(uri: str, descrizione: str) -> str:
    """Fa partire un contenuto passando dall'applicazione, non dall'API.

    E' la strada per gli account gratuiti: l'app installata gestisce gli
    indirizzi spotify: e riproduce quello che le si indica, senza chiedere
    permessi che il gratuito non ha.
    """
    if _apri_uri(uri):
        return f"In riproduzione: {descrizione}."
    return (f"Ho trovato {descrizione}, ma non riesco ad aprire "
            "l'applicazione Spotify per farla partire.")


def _ensure_device() -> str:
    dev = _active_device()
    if not dev:
        raise SpotifyError(
            "Nessun dispositivo Spotify trovato. Apri Spotify sul computer o "
            "sul telefono, fai partire qualcosa per un istante, e riprova."
        )
    return dev


# ══════════════════════════════════════════════════════════════════════
#  Ricerca
# ══════════════════════════════════════════════════════════════════════

_TIPI = {"track": "brano", "artist": "artista",
         "album": "album", "playlist": "playlist"}


def _search(query: str, tipo: str = "track", limit: int = 5) -> list[dict]:
    data = _api("GET", "/search", params={
        "q": query, "type": tipo, "limit": limit,
    }) or {}
    return (data.get(f"{tipo}s", {}) or {}).get("items", []) or []


def _descrivi(item: dict, tipo: str) -> str:
    nome = item.get("name", "?")
    if tipo == "track":
        artisti = ", ".join(a["name"] for a in item.get("artists", []))
        return f"{nome} di {artisti}" if artisti else nome
    if tipo == "album":
        artisti = ", ".join(a["name"] for a in item.get("artists", []))
        return f"l'album {nome} di {artisti}" if artisti else f"l'album {nome}"
    if tipo == "playlist":
        return f"la playlist {nome}"
    return nome


# ══════════════════════════════════════════════════════════════════════
#  Azioni
# ══════════════════════════════════════════════════════════════════════

def _play(query: str = "", tipo: str = "") -> str:
    if not query:
        # "Riprendi" senza altro: con Premium lo fa l'API, senza si preme
        # il tasto play, che per riprendere va benissimo.
        if not _ha_premium():
            return _senza_collegamento("play", "", "")
        _api("PUT", "/me/player/play", params={"device_id": _ensure_device()})
        return "Riproduzione ripresa."

    # Senza indicazione si cerca prima fra i brani: è quello che si chiede
    # più spesso. Se non salta fuori nulla si allarga ad artisti e album.
    ordine = [tipo] if tipo in _TIPI else ["track", "artist", "album", "playlist"]
    for t in ordine:
        risultati = _search(query, t, limit=1)
        if not risultati:
            continue
        item = risultati[0]
        descrizione = _descrivi(item, t)

        # Account gratuito: l'API non lo lascia comandare la riproduzione,
        # ma l'applicazione obbedisce al proprio indirizzo.
        if not _ha_premium():
            return _riproduci_con_app(item["uri"], descrizione)

        corpo = ({"uris": [item["uri"]]} if t == "track"
                 else {"context_uri": item["uri"]})
        try:
            _api("PUT", "/me/player/play",
                 params={"device_id": _ensure_device()}, json=corpo)
        except SpotifyError:
            # Premium risultava, ma l'API ha detto di no lo stesso (niente
            # dispositivo attivo, o account cambiato): si ripiega
            # sull'applicazione invece di arrendersi.
            return _riproduci_con_app(item["uri"], descrizione)
        return f"In riproduzione: {descrizione}."

    return f"Non ho trovato nulla per «{query}» su Spotify."


def _queue(query: str) -> str:
    if not query:
        return "Cosa devo mettere in coda?"
    device = _ensure_device()
    risultati = _search(query, "track", limit=1)
    if not risultati:
        return f"Non ho trovato «{query}»."
    brano = risultati[0]
    _api("POST", "/me/player/queue",
         params={"uri": brano["uri"], "device_id": device})
    return f"Aggiunto in coda: {_descrivi(brano, 'track')}."


def _current(verboso: bool = True) -> str:
    data = _api("GET", "/me/player")
    if not data or not data.get("item"):
        return "Adesso non sta suonando niente."
    brano = data["item"]
    testo = _descrivi(brano, "track")
    if not verboso:
        return testo
    parti = [f"Sta suonando {testo}"]
    album = (brano.get("album") or {}).get("name")
    if album:
        parti.append(f"dall'album {album}")
    if not data.get("is_playing"):
        parti.append("(in pausa)")
    return " ".join(parti) + "."


def _volume(valore: str) -> str:
    try:
        livello = max(0, min(100, int(float(str(valore).strip().rstrip("%")))))
    except (TypeError, ValueError):
        return "Dimmi un volume da 0 a 100."
    _api("PUT", "/me/player/volume",
         params={"volume_percent": livello, "device_id": _ensure_device()})
    return f"Volume al {livello} per cento."


def _shuffle(valore: str) -> str:
    attiva = str(valore).strip().lower() not in (
        "off", "no", "false", "0", "disattiva", "spegni"
    )
    _api("PUT", "/me/player/shuffle",
         params={"state": str(attiva).lower(), "device_id": _ensure_device()})
    return "Riproduzione casuale attivata." if attiva else "Riproduzione casuale disattivata."


def _repeat(valore: str) -> str:
    v = str(valore).strip().lower()
    stato = ("track" if v in ("track", "brano", "uno", "one", "singolo")
             else "off" if v in ("off", "no", "spegni", "disattiva")
             else "context")
    _api("PUT", "/me/player/repeat",
         params={"state": stato, "device_id": _ensure_device()})
    etichette = {"track": "Ripeto questo brano.",
                 "context": "Ripeto tutta la lista.",
                 "off": "Ripetizione disattivata."}
    return etichette[stato]


def _seek(valore: str) -> str:
    try:
        secondi = int(float(str(valore).strip()))
    except (TypeError, ValueError):
        return "A che secondo devo saltare?"
    _api("PUT", "/me/player/seek",
         params={"position_ms": max(0, secondi) * 1000,
                 "device_id": _ensure_device()})
    return f"Saltato a {secondi // 60}:{secondi % 60:02d}."


def _like(salva: bool) -> str:
    data = _api("GET", "/me/player/currently-playing")
    if not data or not data.get("item"):
        return "Non sta suonando niente da salvare."
    brano = data["item"]
    # /me/tracks non c'e' piu' dal 2026: la libreria e' una sola, e vuole
    # gli indirizzi spotify: invece degli id.
    _api("PUT" if salva else "DELETE", "/me/library",
         params={"uris": brano["uri"]})
    verbo = "Salvato nei preferiti" if salva else "Tolto dai preferiti"
    return f"{verbo}: {_descrivi(brano, 'track')}."


def _lista_dispositivi() -> str:
    dispositivi = _devices()
    if not dispositivi:
        return "Non vedo nessun dispositivo Spotify acceso."
    righe = []
    for d in dispositivi:
        attivo = " (in uso)" if d.get("is_active") else ""
        righe.append(f"{d.get('name', '?')}{attivo}")
    return "Dispositivi disponibili: " + ", ".join(righe) + "."


def _transfer(nome: str) -> str:
    if not nome:
        return _lista_dispositivi()
    for d in _devices():
        if nome.lower() in str(d.get("name", "")).lower():
            _api("PUT", "/me/player",
                 json={"device_ids": [d["id"]], "play": True})
            return f"Riproduzione spostata su {d['name']}."
    return f"Non trovo un dispositivo che si chiami «{nome}»."


def _playlists() -> str:
    data = _api("GET", "/me/playlists", params={"limit": 20}) or {}
    nomi = [p.get("name", "?") for p in (data.get("items") or [])]
    if not nomi:
        return "Non hai playlist."
    return "Le tue playlist: " + ", ".join(nomi) + "."


def _add_to_playlist(nome: str) -> str:
    if not nome:
        return "In quale playlist devo aggiungerlo?"
    ora = _api("GET", "/me/player/currently-playing")
    if not ora or not ora.get("item"):
        return "Non sta suonando niente da aggiungere."
    brano = ora["item"]

    data = _api("GET", "/me/playlists", params={"limit": 50}) or {}
    for p in (data.get("items") or []):
        if nome.lower() in str(p.get("name", "")).lower():
            # .../tracks e' diventato .../items nel 2026.
            _api("POST", f"/playlists/{p['id']}/items",
                 json={"uris": [brano["uri"]]})
            return f"Aggiunto {_descrivi(brano, 'track')} a {p['name']}."
    return f"Non trovo una playlist che si chiami «{nome}»."


def _cerca(query: str, tipo: str = "track") -> str:
    if not query:
        return "Cosa devo cercare?"
    tipo = tipo if tipo in _TIPI else "track"
    risultati = _search(query, tipo, limit=5)
    if not risultati:
        return f"Nessun risultato per «{query}»."
    return "Ho trovato: " + "; ".join(_descrivi(r, tipo) for r in risultati) + "."


# ══════════════════════════════════════════════════════════════════════
#  Ripiego senza collegamento
#  L'API di Spotify richiede per forza un Client ID registrato: non
#  esiste modo di cercare un brano senza. Ma i tasti multimediali e lo
#  schema spotify: funzionano da subito, senza autorizzazioni, e coprono
#  buona parte di quello che si chiede a voce. Meglio fare qualcosa che
#  rispondere solo "manca una chiave".
# ══════════════════════════════════════════════════════════════════════

_TASTI = {
    "play": "playpause", "riproduci": "playpause", "metti": "playpause",
    "resume": "playpause", "pause": "playpause", "pausa": "playpause",
    "stop": "playpause",
    "next": "nexttrack", "prossimo": "nexttrack", "avanti": "nexttrack",
    "skip": "nexttrack",
    "previous": "prevtrack", "precedente": "prevtrack", "indietro": "prevtrack",
}

_SUGGERIMENTO = " Per il controllo completo lancia: python setup_spotify.py"

# Quando il ripiego non dipende dal collegamento ma dal tipo di account,
# consigliare setup_spotify.py sarebbe fuorviante: e' gia' collegato.
_NOTA_GRATUITO = (" (i tasti del lettore funzionano lo stesso, "
                  "quelli non passano dalle API)")


def _apri_uri(uri: str) -> bool:
    """Apre uno schema spotify: nell'app installata."""
    try:
        import webbrowser
        return bool(webbrowser.open(uri))
    except Exception:
        return False


def _senza_collegamento(azione: str, query: str, valore: str,
                        gratuito: bool = False) -> str:
    """Fa il possibile con i tasti multimediali e lo schema spotify:.

    Con un limite dichiarato: senza collegamento NON si puo' scegliere
    cosa suonare. I tasti multimediali sanno dire "play", non "play
    questa": premerli quando e' stata chiesta una canzone precisa fa
    ripartire l'ultima ascoltata, e all'utente sembra che V.O.I.D. abbia
    ignorato la richiesta invece che non aver potuto eseguirla.
    """
    tasto = _TASTI.get(azione)
    coda = _NOTA_GRATUITO if gratuito else _SUGGERIMENTO

    # "metti <qualcosa>": senza API non si può cercare. Si apre la ricerca
    # dentro Spotify, che è a un clic dal risultato, e si dice CHIARAMENTE
    # che l'ultimo passo non l'ha fatto V.O.I.D.
    if azione in ("play", "riproduci", "metti", "resume", "queue", "coda",
                  "accoda") and query:
        import urllib.parse
        aperta = _apri_uri("spotify:search:" + urllib.parse.quote(query))
        # Il motivo cambia, il limite no: senza API non si puo' sapere
        # QUALE brano e' quello giusto, quindi non lo si puo' far partire.
        motivo = ("non posso usare le API di Spotify"
                  if gratuito else "Spotify non è collegato")
        if aperta:
            return (f"Non posso farla partire io: {motivo}, e senza "
                    f"non riesco a sapere quale sia il brano giusto. "
                    f"Ti ho aperto la ricerca di «{query}»: il risultato è "
                    f"lì, basta un clic." + (coda if not gratuito else ""))
        return (f"Non riesco: {motivo}, e non riesco nemmeno ad aprire "
                f"l'applicazione, quindi «{query}» non posso metterla."
                + (coda if not gratuito else ""))

    # Se c'era un nome nella richiesta, il tasto multimediale e' la
    # risposta sbagliata: farebbe ripartire tutt'altro.
    if tasto == "playpause" and query:
        motivo = ("senza le API di Spotify" if gratuito
                  else "senza collegamento")
        return (f"Non posso mettere «{query}»: {motivo} so solo premere "
                "play, e partirebbe l'ultima cosa che ascoltavi." + coda)

    if tasto:
        try:
            import pyautogui
            pyautogui.press(tasto)
        except Exception:
            return "Non riesco a premere i tasti del lettore." + coda
        etichette = {"playpause": "Play o pausa.",
                     "nexttrack": "Traccia successiva.",
                     "prevtrack": "Traccia precedente."}
        return etichette[tasto] + coda

    if azione in ("volume", "volume_set"):
        try:
            import pyautogui
            # I tasti di sistema alzano il volume generale, non quello di
            # Spotify: si dice, per non far credere che sia lo stesso.
            su = str(valore or query).strip().lower()
            tasto_vol = "volumedown" if su in ("giu", "giù", "down", "abbassa") else "volumeup"
            for _ in range(5):
                pyautogui.press(tasto_vol)
            return ("Ho regolato il volume del sistema, non quello di Spotify." + coda)
        except Exception:
            pass

    if gratuito:
        return "Posso solo mettere in pausa e cambiare traccia." + coda
    return ("Spotify non è ancora collegato, quindi posso solo mettere in "
            "pausa e cambiare traccia." + coda)


# ══════════════════════════════════════════════════════════════════════
#  Vocabolario per il riconoscimento vocale
# ══════════════════════════════════════════════════════════════════════

def known_names(limit: int = 60) -> list[str]:
    """Nomi propri che l'utente pronuncia davvero: artisti e playlist.

    Servono a chi trascrive la voce. Un nome proprio non si ricostruisce
    dal contesto come una parola comune: o lo si conosce o lo si sbaglia.
    Sapendo in anticipo che esiste "Måneskin" o "Wais", il modello smette
    di trascriverlo a orecchio.

    Non solleva mai: se Spotify non è collegato l'elenco è vuoto e il
    prompt semplicemente non ha quella sezione.
    """
    if not is_linked():
        return []
    # Le tre richieste non dipendono l'una dall'altra: in fila si pagava la
    # somma dei tre viaggi, insieme si paga il piu' lento. L'ordine dei nomi
    # resta quello di prima (map lo conserva).
    richieste: tuple[tuple[str, dict[str, Any], Any], ...] = (
        ("/me/top/artists", {"limit": 30},
         lambda d: [a.get("name", "") for a in (d.get("items") or [])]),
        ("/me/following", {"type": "artist", "limit": 30},
         lambda d: [a.get("name", "") for a in ((d.get("artists") or {}).get("items") or [])]),
        ("/me/playlists", {"limit": 30},
         lambda d: [p.get("name", "") for p in (d.get("items") or [])]),
    )

    def _una(richiesta: tuple[str, dict[str, Any], Any]) -> list[str]:
        percorso, parametri, estrai = richiesta
        try:
            return estrai(_api("GET", percorso, params=parametri) or {})
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=len(richieste), thread_name_prefix="nomi-spotify") as ex:
        nomi = [n for parte in ex.map(_una, richieste) for n in parte]

    visti: set[str] = set()
    fuori: list[str] = []
    for n in nomi:
        n = (n or "").strip()
        if n and n.lower() not in visti:
            visti.add(n.lower())
            fuori.append(n)
    return fuori[:limit]


# ══════════════════════════════════════════════════════════════════════
#  Punto d'ingresso
# ══════════════════════════════════════════════════════════════════════

# Azioni che l'API concede solo a Premium e che si possono fare lo stesso
# in un altro modo. "play" non e' qui: con un titolo passa dalla ricerca
# piu' l'indirizzo dell'app, che funziona anche col gratuito.
_SOLO_PREMIUM = {
    "pause", "pausa", "stop",
    "next", "prossimo", "avanti", "skip",
    "previous", "precedente", "indietro",
    "volume", "volume_set",
}


def spotify_control(parameters: dict | None = None, response=None,
                    player=None) -> str:
    """Esegue un'azione su Spotify. Vedi TOOL_DECLARATIONS in main.py."""
    args = parameters or {}
    azione = str(args.get("action", "")).strip().lower()
    query = str(args.get("query", "") or "").strip()
    valore = str(args.get("value", "") or "").strip()
    tipo = str(args.get("type", "") or "").strip().lower()

    if player is not None:
        try:
            player.write_log(f"[Spotify] {azione} {query or valore}".rstrip())
        except Exception:
            pass

    # Senza Client ID o senza autorizzazione l'API è irraggiungibile:
    # si fa quello che si può con i tasti multimediali, invece di
    # rispondere soltanto che manca una chiave.
    if not is_linked():
        return _senza_collegamento(azione, query, valore)

    # Token valido ma API chiusa (il proprietario dell'app non ha
    # Premium): non ha senso chiamarla per prendersi un 403. Si fa quello
    # che si puo' senza, esattamente come da scollegati.
    if not api_utilizzabile():
        risposta = _senza_collegamento(azione, query, valore, gratuito=True)
        if azione in ("play", "riproduci", "metti") and query:
            risposta += (
                "\n\nSpotify non mi lascia usare le sue API senza un "
                "abbonamento Premium sull'account che ha creato "
                "l'applicazione — nemmeno per cercare. Senza quello non "
                "posso sapere quale sia il brano giusto.")
        return risposta

    # Con l'account gratuito l'API rifiuta i comandi di riproduzione. Per
    # "metti questa canzone" c'e' la via dell'applicazione (vedi _play);
    # per pausa, traccia avanti e indietro bastano i tasti del lettore,
    # che funzionano uguale. Chiedere all'API e prendersi un 403 da
    # riferire all'utente sarebbe solo un modo peggiore di fare la stessa
    # cosa.
    if azione in _SOLO_PREMIUM and not _ha_premium():
        return _senza_collegamento(azione, query, valore, gratuito=True)

    try:
        if azione in ("play", "riproduci", "metti", "resume"):
            return _play(query, tipo)
        if azione in ("pause", "pausa", "stop"):
            _api("PUT", "/me/player/pause", params={"device_id": _ensure_device()})
            return "Messo in pausa."
        if azione in ("next", "prossimo", "avanti", "skip"):
            _api("POST", "/me/player/next", params={"device_id": _ensure_device()})
            return "Traccia successiva. " + _current(verboso=False)
        if azione in ("previous", "precedente", "indietro"):
            _api("POST", "/me/player/previous", params={"device_id": _ensure_device()})
            return "Traccia precedente. " + _current(verboso=False)
        if azione in ("queue", "coda", "accoda"):
            if not _ha_premium():
                return ("Accodare un brano lo permette solo Premium. Posso "
                        "farlo partire adesso, se vuoi: dimmi «metti "
                        f"{query}»." if query else
                        "Accodare un brano lo permette solo Premium.")
            return _queue(query)
        if azione in ("current", "now_playing", "cosa_suona"):
            return _current()
        if azione in ("volume", "volume_set"):
            return _volume(valore or query)
        if azione in ("shuffle", "casuale", "repeat", "ripeti",
                      "seek", "vai_a") and not _ha_premium():
            nomi = {"shuffle": "la riproduzione casuale",
                    "casuale": "la riproduzione casuale",
                    "repeat": "la ripetizione", "ripeti": "la ripetizione",
                    "seek": "lo spostamento dentro il brano",
                    "vai_a": "lo spostamento dentro il brano"}
            return (f"Con l'account gratuito non posso comandare "
                    f"{nomi[azione]}: quella la lascia fare solo a Premium. "
                    "Dall'app però si fa in un clic.")
        if azione in ("shuffle", "casuale"):
            return _shuffle(valore or "on")
        if azione in ("repeat", "ripeti"):
            return _repeat(valore or "context")
        if azione in ("seek", "vai_a"):
            return _seek(valore or query)
        if azione in ("like", "salva", "preferiti"):
            return _like(True)
        if azione in ("unlike", "rimuovi_preferiti"):
            return _like(False)
        if azione in ("devices", "dispositivi"):
            return _lista_dispositivi()
        if azione in ("transfer", "sposta"):
            return _transfer(query or valore)
        if azione in ("playlists", "playlist"):
            return _playlists()
        if azione in ("add_to_playlist", "aggiungi_a_playlist"):
            return _add_to_playlist(query or valore)
        if azione in ("search", "cerca"):
            return _cerca(query, tipo)
        return (f"Azione Spotify sconosciuta: «{azione}». "
                "Posso riprodurre, mettere in pausa, cambiare traccia, "
                "regolare il volume, cercare, gestire coda e playlist.")

    except SpotifyError as e:
        return str(e)
    except requests.RequestException:
        return "Non riesco a raggiungere Spotify: controlla la connessione."
    except Exception as e:  # noqa: BLE001 - il messaggio va all'utente, non in traccia
        return f"Comando Spotify fallito: {type(e).__name__}."
