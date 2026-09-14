"""
actions/calendar_control.py
----------------------------
L'agenda di Google Calendar a voce: leggere gli impegni, cercarli, crearne
di nuovi, spostarli e cancellarli.

DUE STRADE, UNA SOLA AGENDA
Questo modulo sa parlare con Google Calendar in due modi, e sceglie da
solo guardando cosa trova configurato:

  · IL PONTE (consigliato) — un piccolo script che l'utente installa
    dentro il proprio account Google (vedi calendar_bridge.gs) e che
    V.O.I.D. chiama via HTTPS. Non serve nessun progetto su Google
    Cloud, nessuna carta di credito, nessuna schermata di consenso, e
    niente che possa scadere. Si configura con setup_calendar_bridge.py.

  · L'API UFFICIALE — OAuth 2.0 con il flusso per applicazioni desktop,
    lo stesso schema di spotify_control.py ma scritto a mano su
    `requests` invece che con le librerie di Google: due pacchetti
    pesanti per usare quattro endpoint REST non si giustificano, e il
    progetto ha gia' scelto due volte di scriversi a mano quello che una
    libreria farebbe (Spotify qui, imaplib su Gmail). Serve un progetto
    su console.cloud.google.com. Si configura con setup_calendar.py.

Perche' esiste la prima: la seconda e' gratuita — Google scrive nero su
bianco che "all standard use of the Google Calendar API is available at
no additional cost" — ma per arrivarci bisogna passare dalla console di
Google Cloud, che e' la pagina dove Google propone la fatturazione e da
cui si esce convinti che costi. Il ponte quella console non la tocca.

L'UNICA TRAPPOLA DELLA SECONDA STRADA
Finche' il progetto su Google Cloud resta in stato "Testing", Google fa
scadere il token di rinnovo dopo sette giorni: V.O.I.D. si scollegherebbe
da solo una volta a settimana. E' la ragione per cui gmail_control.py ha
rifiutato l'API di Google e usato IMAP. Si disinnesca pubblicando la
schermata di consenso ("Pubblica app"), e setup_calendar.py lo spiega
passo per passo. Il ponte non ha questo problema: non ci sono token da
rinnovare, e non c'e' niente che possa scadere.

COME SONO FATTE, DENTRO
Le due strade finiscono nello stesso posto. `_api()` e' l'unico punto che
esce sulla rete: guarda se c'e' un ponte configurato e smista. Tutto il
resto del modulo — date, elenchi, ricerca, risoluzione dell'impegno,
messaggi d'errore — non sa nemmeno quale delle due sia in uso, perche' il
ponte risponde con lo STESSO JSON dell'API ufficiale.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

from config import get_config


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR = _base_dir()
CONFIG_DIR = BASE_DIR / "config"
API_KEYS = CONFIG_DIR / "api_keys.json"
TOKEN_FILE = CONFIG_DIR / "calendar_token.json"

# Dove sta l'indirizzo del ponte dentro api_keys.json. Quell'indirizzo e'
# un segreto quanto una password: chi lo ha puo' leggere e cancellare il
# calendario senza altre credenziali. Per questo vive nel file delle
# credenziali — che e' escluso da git — e non compare mai nei log.
CHIAVE_PONTE = "calendar_bridge_url"

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3"

# I client di tipo "Desktop" accettano qualunque porta su 127.0.0.1 senza
# doverla registrare: e' la stessa 8888 di Spotify, e le due cose non si
# danno mai fastidio perche' i due setup non girano insieme.
REDIRECT_URI = "http://127.0.0.1:8888/callback"

SCOPES = " ".join([
    # Leggere e scrivere eventi. Da solo non basterebbe: senza il secondo
    # V.O.I.D. non riuscirebbe nemmeno a NOMINARE i calendari dell'utente,
    # quindi "mettilo sul calendario di lavoro" resterebbe impossibile.
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.readonly",
    # Nessuno dei due concede di toccare condivisioni e permessi: per
    # quelli servirebbe "calendar" intero, che non si chiede.
])

QUANTE_PREDEFINITE = 10
QUANTE_MASSIME = 50
CALENDARIO_PREDEFINITO = "primary"
DURATA_PREDEFINITA = timedelta(hours=1)
ORA_SE_DATA_SECCA = 9

# Se l'utente non dice altro, si presume l'Italia: e' un assistente
# italiano su un computer italiano, e sbagliare fuso di due ore
# sposterebbe ogni appuntamento della giornata.
FUSO_PREDEFINITO = "Europe/Rome"

GIORNI = ("lun", "mar", "mer", "gio", "ven", "sab", "dom")
MESI = ("gen", "feb", "mar", "apr", "mag", "giu",
        "lug", "ago", "set", "ott", "nov", "dic")

# Un id di Google Calendar e' una stringa lunga senza spazi. Sotto questa
# soglia e' quasi certamente il titolo di un evento, e cercarlo come id
# darebbe solo un 404 che confonde.
LUNGHEZZA_MINIMA_ID = 20


class CalendarError(RuntimeError):
    """Errore con un messaggio già comprensibile all'utente."""


# ══════════════════════════════════════════════════════════════════════
#  Credenziali e token
# ══════════════════════════════════════════════════════════════════════

def bridge_url() -> str:
    """L'indirizzo della web app di Apps Script, se e' configurata."""
    return str(get_config().get(CHIAVE_PONTE, "") or "").strip()


def usa_ponte() -> bool:
    """Vero quando si passa dal ponte invece che dall'API ufficiale."""
    return bool(bridge_url())


def client_id() -> str:
    return str(get_config().get("google_client_id", "") or "").strip()


def client_secret() -> str:
    return str(get_config().get("google_client_secret", "") or "").strip()


def nome_fuso() -> str:
    """Il fuso orario in cui V.O.I.D. ragiona, da api_keys.json."""
    return str(get_config().get("timezone", "") or "").strip() or FUSO_PREDEFINITO


def fuso() -> tzinfo:
    """Il fuso come oggetto, con due ripieghi prima di arrendersi.

    Windows non ha un archivio dei fusi orari nel sistema operativo:
    `zoneinfo` lo cerca nel pacchetto `tzdata`, che e' in
    requirements.txt proprio per questo. Se manca — per esempio su un
    computer dove le dipendenze non sono state reinstallate — si ripiega
    sullo scostamento attuale della macchina. In quel caso gli
    appuntamenti restano giusti, ma solo fino al prossimo cambio d'ora:
    un appuntamento di dicembre segnato a settembre finirebbe un'ora
    fuori. Meglio che non funzionare, ma non e' la stessa cosa.
    """
    for nome in (nome_fuso(), FUSO_PREDEFINITO):
        try:
            return ZoneInfo(nome)
        except Exception:
            continue
    return datetime.now().astimezone().tzinfo or timezone.utc


def _load_tokens() -> dict:
    try:
        return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_tokens(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def is_linked() -> bool:
    """Collegamento utilizzabile, per una delle due strade.

    Col ponte basta l'indirizzo: li' non ci sono token da rinnovare e
    quindi non c'e' niente che possa risultare "a meta'".
    """
    if usa_ponte():
        return True
    return bool(client_id() and client_secret()
                and _load_tokens().get("refresh_token"))


def _spiega_mancanza() -> str:
    if not client_id() or not client_secret():
        return ("Google Calendar non è collegato. La strada più semplice "
                "non passa da Google Cloud: lancia: "
                "python setup_calendar_bridge.py")
    return ("Google Calendar non è ancora autorizzato. "
            "Lancia: python setup_calendar.py")


def _refresh(refresh_token: str) -> dict:
    r = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id(),
            "client_secret": client_secret(),
        },
        timeout=20,
    )
    if r.status_code != 200:
        # invalid_grant e' il caso dei sette giorni: il token di rinnovo
        # e' stato revocato da Google, e non c'e' modo di rinnovarlo.
        raise CalendarError(
            "Il collegamento a Google Calendar è scaduto. "
            "Rilancia: python setup_calendar.py"
        )
    nuovo = r.json()
    # Google non sempre restituisce un nuovo refresh_token: si tiene il
    # vecchio, altrimenti rinnovare equivarrebbe a scollegarsi.
    nuovo.setdefault("refresh_token", refresh_token)
    nuovo["expires_at"] = time.time() + int(nuovo.get("expires_in", 3600)) - 60
    save_tokens(nuovo)
    return nuovo


def access_token() -> str:
    """Token valido, rinnovato se serve."""
    if not is_linked():
        raise CalendarError(_spiega_mancanza())
    tok = _load_tokens()
    if time.time() >= float(tok.get("expires_at", 0)):
        tok = _refresh(str(tok["refresh_token"]))
    return str(tok["access_token"])


# ══════════════════════════════════════════════════════════════════════
#  Chiamate all'API
# ══════════════════════════════════════════════════════════════════════

def _motivo_di_google(r: Any) -> str:
    """Il messaggio che Google stesso allega all'errore."""
    try:
        corpo = r.json()
    except Exception:
        return (r.text or "")[:200]
    errore = corpo.get("error")
    if isinstance(errore, dict):
        dettagli = errore.get("errors") or []
        motivo = ""
        if dettagli and isinstance(dettagli[0], dict):
            motivo = str(dettagli[0].get("reason") or "")
        return str(errore.get("message") or motivo or "")[:300]
    return str(errore or "")[:300]


def _spiega_403(r: Any) -> str:
    """Un 403 ha quattro cause possibili, e si risolvono in modi diversi.

    Dire sempre "manca un permesso" manderebbe a rifare l'autorizzazione
    anche quando il problema e' che l'API non e' attiva o che si e'
    semplicemente andati troppo veloci — due cose che si sistemano in
    un minuto e in nessun modo somigliano a quello.
    """
    motivo = _motivo_di_google(r)
    # Spazi e underscore via: Google scrive lo stesso motivo in due modi
    # ("Rate Limit Exceeded" nel messaggio, "rateLimitExceeded" nel
    # codice) e cercare una forma sola ne manca sempre una.
    alto = motivo.upper().replace(" ", "").replace("_", "")

    if "RATELIMIT" in alto or "QUOTA" in alto:
        return ("Google ha temporaneamente bloccato le richieste: ne sono "
                "arrivate troppe di fila. Riprova fra qualche minuto.")
    if "DISABLED" in alto or "NOTUSED" in alto or "NOTCONFIGURED" in alto:
        return ("La Google Calendar API non è attiva su quel progetto. "
                "Si abilita qui: console.cloud.google.com → API e servizi "
                "→ Libreria → Google Calendar API → Abilita")
    if "INSUFFICIENT" in alto or "FORBIDDEN" in alto or "SCOPE" in alto:
        return ("Google ha negato l'accesso al calendario: manca un "
                "permesso nell'autorizzazione. Rilancia: "
                "python setup_calendar.py")
    return ("Google ha rifiutato la richiesta"
            + (f": {motivo}" if motivo else ".")
            + " Se succede sempre, rilancia: python setup_calendar.py")


def _api(method: str, path: str, **kw) -> Any:
    """L'unico punto che esce sulla rete. Sceglie la strada configurata."""
    if usa_ponte():
        return _api_ponte(method, path, **kw)
    return _api_google(method, path, **kw)


def chiama_ponte(url: str, corpo: dict) -> Any:
    """Manda una richiesta al ponte e segue il rimando a mano.

    Apps Script non risponde mai diretto: consegna il comando e manda un
    rimando (302) verso script.googleusercontent.com, dove la risposta
    aspetta di essere ritirata. Quel secondo indirizzo NON accetta un
    altro POST — risponde 405 — perché il comando è già arrivato con la
    prima chiamata: lì si va solo a prendere l'esito, e si va in GET.

    È l'errore che è già costato un pomeriggio: sembra naturale rimandare
    la stessa richiesta, visto che è la stessa risposta che si aspetta,
    ma così si rimanda il COMANDO a chi ha solo la risposta da dare.

    I casi 307 e 308 sono gli unici che ordinano di conservare metodo e
    corpo, e si seguono rimandando identico. Sono teorici per Apps Script,
    che usa sempre il 302 — ma distinguerli è ciò che rende questa
    funzione giusta invece che fortunata.
    """
    r = requests.post(url, json=corpo, timeout=30, allow_redirects=False)
    for _ in range(5):
        if r.status_code not in (301, 302, 303, 307, 308):
            break
        dove = r.headers.get("Location")
        if not dove:
            break
        if r.status_code in (307, 308):
            r = requests.post(dove, json=corpo, timeout=30, allow_redirects=False)
        else:
            r = requests.get(dove, timeout=30, allow_redirects=False)
    return r


def _api_ponte(method: str, path: str, **kw) -> Any:
    """Chiama il ponte su Apps Script invece dell'API di Google.

    Al ponte si manda il metodo, il percorso e i parametri — la stessa
    roba che si manderebbe a Google — e torna indietro lo stesso JSON.
    Cosi' chi sta sopra non deve sapere da quale delle due strade arriva
    la risposta, e le due si possono cambiare senza toccare nient'altro.
    """
    r = chiama_ponte(bridge_url(), {
        "method": method,
        "path": path,
        "params": kw.get("params") or {},
        "body": kw.get("json") or {},
    })

    if r.status_code != 200:
        raise CalendarError(
            f"Il ponte verso Google Calendar ha risposto {r.status_code}. "
            "Controlla che l'implementazione sia ancora attiva: "
            "script.google.com → Implementa → Gestisci implementazioni."
        )

    try:
        risposta = r.json()
    except ValueError:
        # Una pagina HTML invece di JSON vuol dire che non si e' arrivati
        # allo script: quasi sempre e' l'URL sbagliato, e il caso classico
        # e' aver copiato quello che finisce con /dev, che funziona solo
        # per chi ha i permessi di modifica sullo script.
        raise CalendarError(
            "Il ponte verso Google Calendar ha risposto in un modo che non "
            "capisco. Succede quando l'indirizzo non è quello giusto: deve "
            "finire con /exec. Rilancia: python setup_calendar_bridge.py"
        ) from None

    if not risposta.get("ok"):
        stato = int(risposta.get("stato") or 500)
        motivo = str(risposta.get("errore") or "").strip()
        if stato == 404:
            raise CalendarError(
                "Quell'evento non c'è più: forse l'hai già cancellato, "
                "oppure è su un altro calendario."
            )
        if stato in (401, 403):
            raise CalendarError(
                "Il ponte non ha il permesso di toccare il calendario. "
                "Su script.google.com rifai l'implementazione scegliendo "
                "«Esegui come: me»."
            )
        raise CalendarError(
            "Il ponte verso Google Calendar ha risposto: "
            + (motivo or f"errore {stato}")
        )

    return risposta.get("dati")


def _api_google(method: str, path: str, **kw) -> Any:
    """Chiamata all'API con i messaggi d'errore tradotti in italiano."""
    url = path if path.startswith("http") else f"{API}{path}"
    headers = {"Authorization": f"Bearer {access_token()}"}
    headers.update(kw.pop("headers", {}))

    r = requests.request(method, url, headers=headers, timeout=20, **kw)

    if r.status_code == 204:
        return None
    if r.status_code == 401:
        raise CalendarError(
            "Il collegamento a Google Calendar è scaduto. "
            "Rilancia: python setup_calendar.py"
        )
    if r.status_code == 403:
        raise CalendarError(_spiega_403(r))
    if r.status_code == 404:
        raise CalendarError(
            "Quell'evento non c'è più: forse l'hai già cancellato, "
            "oppure è su un altro calendario."
        )
    if r.status_code == 410:
        raise CalendarError(
            "Quell'evento era di una serie ripetuta e Google non lo "
            "riconosce più. Riprova elencando gli impegni."
        )
    if not r.ok:
        motivo = _motivo_di_google(r)
        raise CalendarError(
            f"Google Calendar ha risposto {r.status_code}"
            + (f": {motivo}" if motivo else ".")
        )

    if not r.content:
        return None
    try:
        return r.json()
    except ValueError:
        return None


# ══════════════════════════════════════════════════════════════════════
#  Date
# ══════════════════════════════════════════════════════════════════════

# Tradurre "giovedi' prossimo alle 15" in una data esatta e' compito del
# modello, esattamente come per Gmail lo e' scrivere 'from:amazon'. Qui
# c'e' solo la rete di sicurezza: se arriva comunque una data scritta a
# mano, si accettano i formati che una persona scriverebbe davvero.

def _ha_ora(testo: str) -> bool:
    return ":" in (testo or "")


def _quando(testo: str) -> datetime | None:
    """Da una data scritta a mano a un datetime con fuso. None se illeggibile."""
    t = (testo or "").strip()
    if not t:
        return None

    d: datetime | None = None
    try:
        d = datetime.fromisoformat(t)
    except ValueError:
        d = None

    if d is None:
        for formato in ("%d/%m/%Y %H:%M", "%d/%m/%Y",
                        "%d-%m-%Y %H:%M", "%d-%m-%Y"):
            try:
                d = datetime.strptime(t, formato)
                break
            except ValueError:
                continue

    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=fuso())
    return d


def _leggi_iso(testo: str) -> datetime | None:
    """Da una data dell'API (RFC 3339) all'oggetto, per poterla leggere."""
    try:
        return datetime.fromisoformat(testo)
    except (TypeError, ValueError):
        return None


def _quando_leggibile(iso: str) -> str:
    d = _leggi_iso(iso)
    if d is None:
        return iso or "?"
    return f"{GIORNI[d.weekday()]} {d.day} {MESI[d.month - 1]}"


def _fascia(evento: dict) -> str:
    """La parte "quando" di un evento, in una forma che si legge ad alta voce."""
    inizio = evento.get("start") or {}
    fine = evento.get("end") or {}
    if "date" in inizio:
        return f"{_quando_leggibile(str(inizio.get('date')))} tutto il giorno"
    a = _leggi_iso(str(inizio.get("dateTime") or ""))
    b = _leggi_iso(str(fine.get("dateTime") or ""))
    if a is None:
        return "quando non leggibile"
    testo = f"{_quando_leggibile(str(inizio.get('dateTime')))} {a:%H:%M}"
    if b is not None:
        testo += f"-{b:%H:%M}"
    return testo


def _descrivi(evento: dict) -> str:
    titolo = str(evento.get("summary") or "(senza titolo)")
    return f"{_fascia(evento)} — {titolo}"


# ══════════════════════════════════════════════════════════════════════
#  L'ultimo elenco mostrato
# ══════════════════════════════════════════════════════════════════════

# Quando V.O.I.D. elenca gli impegni e poi l'utente dice "cancella il
# secondo", il secondo di cosa? Serve ricordare l'ultimo elenco mostrato,
# come fa un'agenda vera. Vive qui e non nella sessione perche' il modello
# vede solo testo: i numeri che ha davanti sono questi.

_ULTIMO_ELENCO: list[dict] = []
_ULTIMO_TITOLO = ""
_LUCCHETTO = threading.Lock()


def _ricorda(eventi: list[dict], titolo: str) -> None:
    with _LUCCHETTO:
        global _ULTIMO_ELENCO, _ULTIMO_TITOLO
        _ULTIMO_ELENCO = list(eventi)
        _ULTIMO_TITOLO = titolo


def _ultimo_elenco() -> tuple[list[dict], str]:
    with _LUCCHETTO:
        return list(_ULTIMO_ELENCO), _ULTIMO_TITOLO


def _dimentica() -> None:
    """Usato dai test: senza, una suite sporcherebbe la successiva."""
    with _LUCCHETTO:
        global _ULTIMO_ELENCO, _ULTIMO_TITOLO
        _ULTIMO_ELENCO = []
        _ULTIMO_TITOLO = ""


def _elenco_leggibile(eventi: list[dict], titolo: str) -> str:
    """Il testo da mostrare, con i numeri e gli id che servono dopo."""
    _ricorda(eventi, titolo)
    if not eventi:
        return f"{titolo}: niente in agenda."
    righe = [f"{titolo} ({len(eventi)}):", ""]
    for posizione, evento in enumerate(eventi, 1):
        righe.append(f"  {posizione}. {_descrivi(evento)}")
        if evento.get("location"):
            righe.append(f"     luogo: {evento['location']}")
        righe.append(f"     id: {evento.get('id', '?')}")
    return "\n".join(righe)


def _quanti(chiesti: Any) -> int:
    try:
        n = int(chiesti or QUANTE_PREDEFINITE)
    except (TypeError, ValueError):
        n = QUANTE_PREDEFINITE
    return max(1, min(n, QUANTE_MASSIME))


def _percorso_eventi(calendario: str) -> str:
    return f"/calendars/{quote(calendario or CALENDARIO_PREDEFINITO, safe='')}/events"


def _elenco_grezzo(calendario: str, da: datetime, a: datetime | None,
                   quanti: int, testo: str = "") -> list[dict]:
    parametri = {
        "singleEvents": "true",       # sennò una serie ripetuta esce come una riga sola
        "orderBy": "startTime",
        "maxResults": str(quanti),
        "timeMin": da.isoformat(),
    }
    if a is not None:
        parametri["timeMax"] = a.isoformat()
    if testo:
        parametri["q"] = testo
    dati = _api("GET", _percorso_eventi(calendario), params=parametri) or {}
    return [e for e in (dati.get("items") or []) if e.get("status") != "cancelled"]


# ══════════════════════════════════════════════════════════════════════
#  Azioni
# ══════════════════════════════════════════════════════════════════════

def _elenca(args: dict) -> str:
    """Gli impegni da adesso in avanti, o quelli di un periodo chiesto."""
    calendario = str(args.get("calendar", "") or CALENDARIO_PREDEFINITO).strip()
    da = _quando(str(args.get("start", "") or "")) or datetime.now(fuso())
    a = _quando(str(args.get("end", "") or ""))
    quanti = _quanti(args.get("count"))
    testo = str(args.get("query", "") or "").strip()

    if a is None and testo:
        return _cerca(args)

    eventi = _elenco_grezzo(calendario, da, a, quanti, testo)
    if a is not None:
        titolo = f"Impegni dal {_quando_leggibile(da.isoformat())} al {_quando_leggibile(a.isoformat())}"
    else:
        titolo = "Prossimi impegni"
    return _elenco_leggibile(eventi, titolo)


def _cerca(args: dict) -> str:
    """Cerca per parole nel calendario, come fa la casella di ricerca."""
    calendario = str(args.get("calendar", "") or CALENDARIO_PREDEFINITO).strip()
    testo = str(args.get("query", "") or "").strip()
    if not testo:
        raise CalendarError("Cosa devo cercare nel calendario?")
    # La ricerca guarda anche indietro: "quando era il dentista?" e' una
    # domanda ragionevole, e con timeMin ad adesso non troverebbe nulla.
    da = _quando(str(args.get("start", "") or "")) or (datetime.now(fuso()) - timedelta(days=365))
    a = _quando(str(args.get("end", "") or ""))
    eventi = _elenco_grezzo(calendario, da, a, _quanti(args.get("count")), testo)
    return _elenco_leggibile(eventi, f"Impegni che parlano di «{testo}»")


def _calendari() -> str:
    """I calendari dell'utente, per poterli nominare."""
    dati = _api("GET", "/users/me/calendarList") or {}
    voci = dati.get("items") or []
    if not voci:
        return "Non ci sono calendari su questo account."
    righe = [f"I tuoi calendari ({len(voci)}):", ""]
    for v in voci:
        segno = "  ← predefinito" if v.get("primary") else ""
        righe.append(f"  {v.get('summary', '?')} (id: {v.get('id', '?')}){segno}")
    return "\n".join(righe)


def _corpo_evento(args: dict) -> dict:
    """Il corpo JSON di un evento nuovo, dagli argomenti del modello."""
    titolo = str(args.get("title", "") or "").strip()
    if not titolo:
        raise CalendarError("Come si chiama l'impegno?")

    grezzo_inizio = str(args.get("start", "") or args.get("when", "") or "").strip()
    inizio = _quando(grezzo_inizio)
    if inizio is None:
        raise CalendarError(
            f"Non ho capito quando: «{grezzo_inizio}». Serve una data, "
            f"per esempio 2026-09-14 15:00."
        )

    tutto_il_giorno = bool(args.get("all_day", False))
    fine = _quando(str(args.get("end", "") or ""))

    if tutto_il_giorno:
        # Google vuole la data di fine ESCLUSA: un evento di un giorno solo
        # finisce il giorno dopo, altrimenti sparisce dal calendario.
        giorno = inizio.date()
        corpo: dict[str, Any] = {
            "summary": titolo,
            "start": {"date": giorno.isoformat()},
            "end": {"date": (fine.date() if fine else giorno + timedelta(days=1)).isoformat()},
        }
    else:
        # Una data senza ora ("segnami la visita il 14") non vuol dire
        # mezzanotte: vuol dire "quel giorno", e mezzanotte suonerebbe
        # come un appuntamento a cui nessuno si presenta.
        if inizio.hour == 0 and inizio.minute == 0 and not _ha_ora(grezzo_inizio):
            inizio = inizio.replace(hour=ORA_SE_DATA_SECCA)
        corpo = {
            "summary": titolo,
            "start": {"dateTime": inizio.isoformat(), "timeZone": nome_fuso()},
            "end": {"dateTime": (fine or inizio + DURATA_PREDEFINITA).isoformat(),
                    "timeZone": nome_fuso()},
        }

    if args.get("location"):
        corpo["location"] = str(args["location"]).strip()
    if args.get("description"):
        corpo["description"] = str(args["description"]).strip()
    return corpo


def _crea(args: dict) -> str:
    calendario = str(args.get("calendar", "") or CALENDARIO_PREDEFINITO).strip()
    corpo = _corpo_evento(args)
    creato = _api("POST", _percorso_eventi(calendario), json=corpo) or {}
    return f"Fatto: {_descrivi(creato)}"


def _risolvi(args: dict) -> tuple[str, dict]:
    """Dall'id, dal numero o dal titolo all'evento vero.

    Tre strade, in ordine di certezza: l'id esatto che il modello ha
    davanti, il numero nell'ultimo elenco mostrato, il titolo — che se non
    e' nell'elenco si cerca davvero sul calendario, perche' "cancella la
    cena di sabato" deve funzionare anche senza aver elencato nulla prima.
    """
    calendario = str(args.get("calendar", "") or CALENDARIO_PREDEFINITO).strip()
    valore = str(args.get("event_id", "") or args.get("query", "") or "").strip()

    if not valore:
        raise CalendarError(
            "Quale impegno? Dimmi il numero nell'elenco, il titolo, oppure l'id."
        )

    if len(valore) >= LUNGHEZZA_MINIMA_ID and " " not in valore:
        evento = _api("GET", f"{_percorso_eventi(calendario)}/{quote(valore, safe='')}")
        if evento:
            return calendario, evento
        raise CalendarError("Quell'id non corrisponde a nessun evento.")

    eventi, titolo_elenco = _ultimo_elenco()

    if valore.isdigit():
        if not eventi:
            raise CalendarError(
                "Non c'è un elenco recente su cui contare: prima dimmi di "
                "elencare gli impegni (\"che impegni ho?\"), così so quali "
                "numeri ho davanti."
            )
        posizione = int(valore)
        if not 1 <= posizione <= len(eventi):
            raise CalendarError(
                f"L'elenco che hai davanti ha {len(eventi)} impegni: il "
                f"numero {posizione} non c'è. {titolo_elenco}."
            )
        return calendario, eventi[posizione - 1]

    basso = valore.lower()
    for evento in eventi:
        if basso in str(evento.get("summary", "")).lower():
            return calendario, evento

    trovati = _elenco_grezzo(calendario, datetime.now(fuso()) - timedelta(days=365),
                             None, QUANTE_MASSIME, valore)
    if trovati:
        return calendario, trovati[0]
    raise CalendarError(f"Non trovo nessun impegno che parli di «{valore}».")


def _sposta(args: dict) -> str:
    """Ripianifica un evento: nuovo orario, e se serve nuovo titolo."""
    calendario, evento = _risolvi(args)
    identificativo = str(evento.get("id") or "")
    if not identificativo:
        raise CalendarError("Quell'impegno non ha un identificativo: non posso spostarlo.")

    inizio = _quando(str(args.get("start", "") or args.get("when", "") or ""))
    fine = _quando(str(args.get("end", "") or ""))
    nuovo_titolo = str(args.get("title", "") or "").strip()

    if inizio is None and fine is None and not nuovo_titolo:
        raise CalendarError("Spostarlo a quando? Non hai detto né l'ora né il giorno.")

    corpo: dict[str, Any] = {}
    if nuovo_titolo:
        corpo["summary"] = nuovo_titolo

    if inizio is not None:
        # Se si sposta solo l'inizio, la durata resta quella di prima:
        # mezz'ora di dentista resta mezz'ora, non diventa un'ora.
        durata = _durata(evento) if fine is None else (fine - inizio)
        if durata <= timedelta(0):
            durata = DURATA_PREDEFINITA
        corpo["start"] = {"dateTime": inizio.isoformat(), "timeZone": nome_fuso()}
        corpo["end"] = {"dateTime": (inizio + durata).isoformat(), "timeZone": nome_fuso()}
    elif fine is not None:
        corpo["end"] = {"dateTime": fine.isoformat(), "timeZone": nome_fuso()}

    if args.get("location"):
        corpo["location"] = str(args["location"]).strip()

    aggiornato = _api("PATCH", f"{_percorso_eventi(calendario)}/{quote(identificativo, safe='')}",
                      json=corpo) or {}
    return f"Spostato: {_descrivi(aggiornato)}"


def _durata(evento: dict) -> timedelta:
    inizio = _leggi_iso(str((evento.get("start") or {}).get("dateTime") or ""))
    fine = _leggi_iso(str((evento.get("end") or {}).get("dateTime") or ""))
    if inizio is None or fine is None:
        return DURATA_PREDEFINITA
    return fine - inizio


def _cancella(args: dict) -> str:
    calendario, evento = _risolvi(args)
    identificativo = str(evento.get("id") or "")
    if not identificativo:
        raise CalendarError("Quell'impegno non ha un identificativo: non posso cancellarlo.")
    _api("DELETE", f"{_percorso_eventi(calendario)}/{quote(identificativo, safe='')}")
    return f"Cancellato: {_descrivi(evento)}"


# ══════════════════════════════════════════════════════════════════════
#  Ingresso
# ══════════════════════════════════════════════════════════════════════

def calendar_control(parameters: dict | None = None, response=None,
                     player=None) -> str:
    """Esegue un'azione sull'agenda. Vedi TOOL_DECLARATIONS in main.py."""
    args = parameters or {}
    azione = str(args.get("action", "") or "").strip().lower()

    if player is not None:
        try:
            player.write_log(f"[Calendar] {azione} "
                             f"{args.get('query') or args.get('title') or ''}".rstrip())
        except Exception:
            pass

    if not is_linked():
        return _spiega_mancanza()

    try:
        # I nomi inglesi sono quelli che il modello vede nella
        # dichiarazione del tool; gli italiani sono accettati perche' e'
        # cosi' che l'utente pronuncia le cose, e il modello a volte
        # riporta le sue parole.
        if azione in ("", "list", "elenco", "agenda", "upcoming", "impegni"):
            return _elenca(args)

        if azione in ("search", "cerca", "trova"):
            return _cerca(args)

        if azione in ("calendars", "calendari"):
            return _calendari()

        if azione in ("create", "crea", "aggiungi", "segna", "fissa"):
            return _crea(args)

        if azione in ("move", "sposta", "spostare", "riprogramma", "update", "modifica"):
            return _sposta(args)

        if azione in ("delete", "cancella", "elimina", "rimuovi", "annulla"):
            return _cancella(args)

        return (f"Azione «{azione}» non riconosciuta. Quelle possibili: "
                f"list, search, calendars, create, move, delete.")

    except CalendarError as e:
        return str(e)
    except requests.RequestException as e:
        # Una caduta di rete e' il guasto piu' probabile nell'uso vero:
        # senza questa riga uscirebbe come eccezione grezza e V.O.I.D.
        # direbbe "il tool e' fallito" invece di cosa e' successo.
        return f"Non riesco a raggiungere Google Calendar: {type(e).__name__}."


# ══════════════════════════════════════════════════════════════════════
#  Verifica ambiente (usata da controlla_tutto.py)
# ══════════════════════════════════════════════════════════════════════

def stato() -> dict[str, Any]:
    """Riepilogo del collegamento, senza cambiare niente sul calendario.

    Serve a controlla_tutto.py: legge i calendari e il prossimo impegno, e
    riferisce. Non crea, non sposta, non cancella.
    """
    esito: dict[str, Any] = {"collegato": is_linked(), "calendario": None,
                             "prossimo": None, "errore": ""}
    if not esito["collegato"]:
        return esito
    try:
        dati = _api("GET", "/users/me/calendarList") or {}
        for v in dati.get("items") or []:
            if v.get("primary"):
                esito["calendario"] = v.get("summary")
                break
        prossimi = _elenco_grezzo(CALENDARIO_PREDEFINITO, datetime.now(fuso()), None, 1)
        if prossimi:
            esito["prossimo"] = _descrivi(prossimi[0])
    except (CalendarError, requests.RequestException) as e:
        esito["errore"] = str(e)
    return esito
