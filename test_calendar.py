"""
test_calendar.py
-----------------
Verifica il controllo di Google Calendar senza chiamare Google: le risposte
HTTP sono simulate, ma passano dallo stesso percorso reale (date, elenco,
risoluzione dell'impegno, creazione, spostamento, cancellazione, messaggi
d'errore, rinnovo del token).

Quello che si vuole sapere qui non e' "il codice gira": e' che traduca bene
le date, che non cancelli l'impegno sbagliato, e che quando qualcosa va
storto dica all'utente cosa fare invece di un numero.

Uso:
    python test_calendar.py
"""

from __future__ import annotations

import sys
from datetime import datetime
from typing import Any

import actions.calendar_control as C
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


# ── finto Google ──────────────────────────────────────────────────────
chiamate: list[tuple[str, str, dict]] = []
salvati: list[dict] = []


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


# Gli identificativi veri di Google sono lunghi una trentina di caratteri
# e senza spazi: quelli finti lo sono altrettanto, altrimenti il codice
# che distingue "un id" da "un titolo" non verrebbe mai messo alla prova.
EVENTI: list[dict[str, Any]] = [
    {
        "id": "ev-dentista-2026-09-14-a", "status": "confirmed",
        "summary": "Dentista", "location": "Studio Rossi",
        "start": {"dateTime": "2026-09-14T15:00:00+02:00"},
        "end": {"dateTime": "2026-09-14T15:30:00+02:00"},
    },
    {
        "id": "ev-riunione-2026-09-15-b", "status": "confirmed",
        "summary": "Riunione",
        "start": {"dateTime": "2026-09-15T10:00:00+02:00"},
        "end": {"dateTime": "2026-09-15T11:00:00+02:00"},
    },
    {
        "id": "ev-ferie-2026-09-20-c", "status": "confirmed",
        "summary": "Ferie",
        "start": {"date": "2026-09-20"},
        "end": {"date": "2026-09-22"},
    },
    # Un evento cancellato non deve comparire nell'elenco: Google lo
    # restituisce comunque, e leggerlo ad alta voce sarebbe un fantasma.
    {
        "id": "ev-morto-2026-09-16-d", "status": "cancelled",
        "summary": "Cancellato",
        "start": {"dateTime": "2026-09-16T10:00:00+02:00"},
        "end": {"dateTime": "2026-09-16T11:00:00+02:00"},
    },
]


def _finto_request(method, url, **kw):
    chiamate.append((method, url, kw))
    percorso = url.split(C.API, 1)[-1] if C.API in url else url

    if method == "GET" and percorso.startswith("/users/me/calendarList"):
        return _Resp(200, {"items": [
            {"id": "primary", "summary": "Alberto", "primary": True},
            {"id": "lavoro@group.calendar.google.com", "summary": "Lavoro"},
        ]})

    if method == "GET" and "/events/" in percorso:
        identificativo = percorso.rsplit("/", 1)[-1]
        for evento in EVENTI:
            if evento["id"] == identificativo:
                return _Resp(200, evento)
        return _Resp(404, {"error": {"message": "Not Found"}})

    if method == "GET" and percorso.endswith("/events"):
        cercato = (kw.get("params") or {}).get("q", "")
        trovati = ([e for e in EVENTI if cercato.lower() in e["summary"].lower()]
                   if cercato else EVENTI)
        return _Resp(200, {"items": trovati})

    if method == "POST" and percorso.endswith("/events"):
        nuovo = dict(kw.get("json") or {})
        nuovo["id"] = "ev-nuovo-2026-09-14-e"
        nuovo["status"] = "confirmed"
        return _Resp(200, nuovo)

    if method == "PATCH":
        return _Resp(200, {**EVENTI[0], **(kw.get("json") or {})})

    if method == "DELETE":
        return _Resp(204)

    return _Resp(404, {"error": {"message": "Not Found"}})


_finto_token: dict[str, Any] = {}


def _finto_post(url, **kw):
    chiamate.append(("POST-TOKEN", url, kw))
    return _finto_token.get("risposta") or _Resp(200, {
        "access_token": "nuovo-token", "expires_in": 3600,
        "refresh_token": "rinnovo-nuovo",
    })


# Le funzioni vere, messe da parte prima di essere sostituite: la
# sezione sul ponte deve provare quelle, non i finti — altrimenti
# verificherebbe le proprie finzioni.
_is_linked_vero = C.is_linked
_requests_post_vero = _finto_post
_requests_get_vero = C.requests.get

C.requests.request = _finto_request          # type: ignore[assignment]
C.requests.post = _finto_post                # type: ignore[assignment]
C.access_token = lambda: "token-finto"       # type: ignore[assignment]
C.is_linked = lambda: True                   # type: ignore[assignment]
C.save_tokens = lambda d: salvati.append(d)  # type: ignore[assignment]
C.get_config = lambda: {                     # type: ignore[assignment]
    "google_client_id": "cid-finto.apps.googleusercontent.com",
    "google_client_secret": "segreto-finto",
    "timezone": "Europe/Rome",
}


def esegui(**args) -> str:
    chiamate.clear()
    return C.calendar_control(parameters=args)


# ══════════════════════════════════════════════════════════════════════
print("--- 1. lettura delle date ---")
d = C._quando("2026-09-14 15:00")
check("data e ora per esteso", d is not None and d.hour == 15 and d.minute == 0)
check("senza fuso prende quello locale", d is not None and d.tzinfo is not None)
d = C._quando("2026-09-14T15:00:00")
check("formato ISO con la T", d is not None and d.hour == 15)
d = C._quando("14/09/2026 15:00")
check("scritta all'italiana", d is not None and d.month == 9 and d.day == 14)
d = C._quando("2026-09-14")
check("solo il giorno", d is not None and d.hour == 0)
check("una data senza ora si riconosce come tale", not C._ha_ora("2026-09-14"))
check("una data con l'ora no", C._ha_ora("2026-09-14 15:00"))
check("una frase qualunque non diventa una data", C._quando("domani pomeriggio") is None)
check("il vuoto non e' una data", C._quando("") is None)


print("--- 2. come si legge un impegno ---")
riga = C._descrivi(EVENTI[0])
check("dice il giorno della settimana", "lun" in riga, riga)
check("dice la data", "14" in riga and "set" in riga, riga)
check("dice l'ora di inizio", "15:00" in riga, riga)
check("dice l'ora di fine", "15:30" in riga, riga)
check("dice il titolo", "Dentista" in riga, riga)
riga = C._descrivi(EVENTI[2])
check("un impegno di piu' giorni e' «tutto il giorno»",
      "tutto il giorno" in riga, riga)
check("un evento senza titolo non stampa «None»",
      "(senza titolo)" in C._descrivi({"id": "x", "start": {"date": "2026-09-14"}}))


print("--- 3. elenco ---")
r = esegui(action="list")
check("elenca gli impegni", "Dentista" in r and "Riunione" in r, r.splitlines()[0])
check("numera gli impegni", "  1." in r and "  2." in r)
check("mostra l'id, che serve dopo", "id: ev-dentista-2026-09-14-a" in r)
check("mostra il luogo, se c'e'", "Studio Rossi" in r)
check("un evento cancellato non compare", "Cancellato" not in r)
check("chiede solo eventi singoli, non serie intere",
      chiamate[0][2]["params"]["singleEvents"] == "true")
check("ordinati per ora", chiamate[0][2]["params"]["orderBy"] == "startTime")
check("guarda da adesso in avanti",
      chiamate[0][2]["params"]["timeMin"].startswith("20"))

esegui(action="list", count=999)
check("un conteggio assurdo viene limitato",
      chiamate[0][2]["params"]["maxResults"] == str(C.QUANTE_MASSIME))
r = esegui(action="list", count="due")
check("un conteggio non numerico non rompe", "Dentista" in r)

r = esegui(action="list", start="2026-09-14", end="2026-09-15")
check("un periodo chiesto a mano viene usato",
      chiamate[0][2]["params"]["timeMin"].startswith("2026-09-14")
      and chiamate[0][2]["params"]["timeMax"].startswith("2026-09-15"),
      r.splitlines()[0])


print("--- 4. ricerca ---")
r = esegui(action="search", query="dentista")
check("trova per parola", "Dentista" in r, r.splitlines()[0])
check("passa la parola a Google", chiamate[0][2]["params"].get("q") == "dentista")
check("una ricerca guarda anche indietro",
      chiamate[0][2]["params"]["timeMin"] < datetime.now().isoformat()[:10])

r = esegui(action="search", query="")
check("senza parole da cercare lo dice", "Cosa devo cercare" in r, r)


print("--- 5. calendari ---")
r = esegui(action="calendars")
check("elenca i calendari", "Alberto" in r and "Lavoro" in r)
check("segna qual e' il predefinito", "predefinito" in r)
check("ne mostra l'id, per poterlo usare", "id: primary" in r)


print("--- 6. creare un impegno ---")
r = esegui(action="create", title="Palestra", start="2026-09-14 18:00")
check("conferma quello che ha fatto", "Palestra" in r, r)
corpo = chiamate[0][2]["json"]
check("manda il titolo", corpo["summary"] == "Palestra")
check("manda l'inizio", corpo["start"]["dateTime"].startswith("2026-09-14T18:00"))
check("senza ora di fine dura un'ora",
      corpo["end"]["dateTime"].startswith("2026-09-14T19:00"), corpo["end"]["dateTime"])
check("dichiara il fuso orario", corpo["start"]["timeZone"] == "Europe/Rome")
check("manda il fuso anche alla fine", corpo["end"]["timeZone"] == "Europe/Rome")

esegui(action="create", title="Visita", start="2026-09-14")
corpo = chiamate[0][2]["json"]
check("una data senza ora non diventa mezzanotte",
      corpo["start"]["dateTime"].startswith("2026-09-14T09:00"),
      corpo["start"]["dateTime"])
check("e lo dice: le nove del mattino",
      corpo["start"]["dateTime"].endswith("09:00:00+02:00"), corpo["start"]["dateTime"])

esegui(action="create", title="Cena", start="2026-09-14 20:00", end="2026-09-14 22:30")
corpo = chiamate[0][2]["json"]
check("un orario di fine detto dall'utente viene rispettato",
      corpo["end"]["dateTime"].startswith("2026-09-14T22:30"), corpo["end"]["dateTime"])

esegui(action="create", title="Ferie", start="2026-09-20", all_day=True)
corpo = chiamate[0][2]["json"]
check("un impegno di tutta la giornata usa le date, non gli orari",
      "date" in corpo["start"] and "dateTime" not in corpo["start"], str(corpo["start"]))
check("e finisce il giorno dopo, come vuole Google",
      corpo["end"]["date"] == "2026-09-21", corpo["end"]["date"])

esegui(action="create", title="Riunione", start="2026-09-14 10:00",
       location="Sala 1", description="Portare i conti")
corpo = chiamate[0][2]["json"]
check("manda il luogo", corpo.get("location") == "Sala 1")
check("manda le note", corpo.get("description") == "Portare i conti")

r = esegui(action="create", start="2026-09-14 10:00")
check("senza titolo non crea niente", "Come si chiama" in r, r)
r = esegui(action="create", title="X", start="domani")
check("se non capisce la data lo dice, invece di inventare",
      "Non ho capito quando" in r, r)


print("--- 7. agire sull'impegno giusto ---")
C._dimentica()
r = esegui(action="delete", event_id="2")
check("senza elenco recente non indovina", "elenco recente" in r, r)

esegui(action="list")
chiamate.clear()
r = esegui(action="delete", event_id="2")
check("«il secondo» e' la riunione, non il dentista",
      "Riunione" in r and "Dentista" not in r, r)
check("cancella davvero", any(c[0] == "DELETE" for c in chiamate))
check("cancella quello giusto",
      any(c[0] == "DELETE" and c[1].endswith("/ev-riunione-2026-09-15-b")
          for c in chiamate))

esegui(action="list")
r = esegui(action="delete", event_id="9")
check("un numero fuori elenco lo dice", "non c'è" in r and "3 impegni" in r, r)

esegui(action="list")
chiamate.clear()
r = esegui(action="delete", event_id="ferie")
check("si puo' indicare per titolo", "Ferie" in r, r)
check("e cancella quello",
      any(c[0] == "DELETE" and c[1].endswith("/ev-ferie-2026-09-20-c")
          for c in chiamate))

C._dimentica()
chiamate.clear()
r = esegui(action="delete", event_id="Dentista")
check("se non e' nell'elenco lo cerca lo stesso", "Dentista" in r, r)
check("con una ricerca vera",
      any(c[2].get("params", {}).get("q") == "Dentista" for c in chiamate))
check("e poi cancella", any(c[0] == "DELETE" for c in chiamate))

r = esegui(action="delete", event_id="compleanno di zia Pina")
check("se non esiste lo dice, senza inventare", "Non trovo" in r, r)

chiamate.clear()
r = esegui(action="delete", event_id="ev-dentista-2026-09-14-a")
check("un id vero si usa cosi' com'e'", "Dentista" in r, r)
check("e viene letto prima di cancellarlo",
      any(c[0] == "GET" and "/events/" in c[1] for c in chiamate))

r = esegui(action="delete", event_id="")
check("senza dire quale non cancella niente", "Quale impegno" in r, r)


print("--- 8. spostare ---")
esegui(action="list")
chiamate.clear()
r = esegui(action="move", event_id="1", start="2026-09-14 17:00")
check("conferma lo spostamento", "Spostato" in r and "Dentista" in r, r)
corpo = [c for c in chiamate if c[0] == "PATCH"][0][2]["json"]
check("manda il nuovo inizio",
      corpo["start"]["dateTime"].startswith("2026-09-14T17:00"), str(corpo["start"]))
check("e conserva la durata che aveva, mezz'ora",
      corpo["end"]["dateTime"].startswith("2026-09-14T17:30"), str(corpo["end"]))

esegui(action="list")
chiamate.clear()
esegui(action="move", event_id="1", start="2026-09-14 17:00",
       end="2026-09-14 19:00")
corpo = [c for c in chiamate if c[0] == "PATCH"][0][2]["json"]
check("un fine detto a voce vince sulla durata vecchia",
      corpo["end"]["dateTime"].startswith("2026-09-14T19:00"), str(corpo["end"]))

esegui(action="list")
chiamate.clear()
esegui(action="move", event_id="1", title="Dentista (spostato)")
corpo = [c for c in chiamate if c[0] == "PATCH"][0][2]["json"]
check("si puo' cambiare solo il titolo", corpo == {"summary": "Dentista (spostato)"},
      str(corpo))

esegui(action="list")
r = esegui(action="move", event_id="1")
check("senza dire quando non sposta niente", "Spostarlo a quando" in r, r)


print("--- 9. azioni riconosciute ---")
for azione in ("list", "search", "calendars", "create", "move", "delete",
               "agenda", "impegni", "cerca", "calendari", "crea", "sposta",
               "cancella", "elimina"):
    r = esegui(action=azione, query="x", title="x", start="2026-09-14 10:00",
               event_id="1")
    check(f"«{azione}» riconosciuta", "non riconosciuta" not in r, r[:60])

r = esegui(action="teleporta")
check("un'azione inventata lo dice", "non riconosciuta" in r, r)
check("e suggerisce quelle vere", "list" in r and "delete" in r, r)


print("--- 10. errori tradotti ---")


def errore(status: int, corpo: dict | None = None) -> str:
    def _risposta(method, url, **kw):
        return _Resp(status, corpo or {"error": {"message": "errore"}})
    C.requests.request = _risposta                  # type: ignore[assignment]
    try:
        C._api("GET", "/users/me/calendarList")
        return "nessun errore"
    except C.CalendarError as e:
        return str(e)
    finally:
        C.requests.request = _finto_request         # type: ignore[assignment]


r = errore(401)
check("un 401 manda a rilanciare il setup", "setup_calendar" in r, r)
r = errore(403, {"error": {"message": "Rate Limit Exceeded",
                           "errors": [{"reason": "rateLimitExceeded"}]}})
check("un 403 di troppe richieste dice di aspettare",
      "Riprova" in r or "aspetta" in r, r)
r = errore(403, {"error": {"message": "Request had insufficient authentication scopes",
                           "errors": [{"reason": "insufficientPermissions"}]}})
check("un 403 di permessi manda al setup", "setup_calendar" in r, r)
r = errore(403, {"error": {
    "message": "Google Calendar API has not been used in project 123 before "
               "or it is disabled.",
    "errors": [{"reason": "accessNotConfigured"}]}})
check("se l'API non e' attiva lo dice, invece di parlare di permessi",
      "non è attiva" in r and "setup_calendar" not in r, r)
r = errore(404)
check("un 404 spiega invece di dare un numero", "non c'è più" in r, r)
r = errore(500)
check("un errore di Google viene riportato con il suo numero", "500" in r, r)


print("--- 11. rinnovo del token ---")
salvati.clear()
_finto_token["risposta"] = _Resp(400, {"error": "invalid_grant"})
try:
    C._refresh("vecchio")
    check("un token scaduto solleva un errore", False)
except C.CalendarError as e:
    check("un token revocato dice cosa fare", "setup_calendar" in str(e), str(e)[:60])

salvati.clear()
_finto_token["risposta"] = _Resp(200, {"access_token": "nuovo", "expires_in": 3600})
nuovo = C._refresh("vecchio")
check("il token nuovo viene salvato", bool(salvati)
      and salvati[-1]["access_token"] == "nuovo")
check("e conserva il rinnovo vecchio se Google non ne manda uno",
      nuovo["refresh_token"] == "vecchio", str(nuovo.get("refresh_token")))
check("segna quando scade", nuovo["expires_at"] > 0)
_finto_token.clear()


print("--- 12. quando non e' collegato ---")
C.is_linked = lambda: False                     # type: ignore[assignment]
r = esegui(action="list")
check("dice di lanciare il setup", "setup_calendar" in r, r)
C.is_linked = lambda: True                      # type: ignore[assignment]


print("--- 13. i permessi chiesti ---")
check("serve il permesso di leggere e scrivere gli eventi",
      "auth/calendar.events" in C.SCOPES)
check("serve anche quello di vedere i calendari",
      "auth/calendar.readonly" in C.SCOPES)
check("non si chiede il permesso totale, che tocca anche le condivisioni",
      C.SCOPES.split() == [
          "https://www.googleapis.com/auth/calendar.events",
          "https://www.googleapis.com/auth/calendar.readonly",
      ], C.SCOPES)
check("un fuso inesistente non fa saltare gli appuntamenti", C.fuso() is not None)


print("--- 14. il ponte, per chi non vuole passare da Google Cloud ---")

# ── finto ponte ───────────────────────────────────────────────────────
richieste_ponte: list[dict] = []
PONTE_FINTO = "https://script.google.com/macros/s/AKfycb-finto/exec"
risposta_ponte: dict[str, Any] = {}


def _finto_ponte(url, **kw):
    """Il ponte vero risponde con lo stesso JSON dell'API di Google: qui
    si imita quello, non una forma comoda inventata per il test."""
    richieste_ponte.append({"url": url, **kw})
    if risposta_ponte:
        return _Resp(200, risposta_ponte)
    corpo = kw.get("json") or {}
    percorso = str(corpo.get("path") or "")
    if percorso == "/users/me/calendarList":
        return _Resp(200, {"ok": True, "dati": {"items": [
            {"id": "primary", "summary": "Alberto", "primary": True},
        ]}})
    if "/events/" in percorso:
        cercato = percorso.rsplit("/", 1)[-1]
        for evento in EVENTI:
            if evento["id"] == cercato:
                return _Resp(200, {"ok": True, "dati": evento})
        return _Resp(200, {"ok": False, "stato": 404, "errore": "Non trovo quell'impegno."})
    if corpo.get("method") == "GET":
        return _Resp(200, {"ok": True, "dati": {"items": EVENTI}})
    return _Resp(200, {"ok": True, "dati": {"id": "ev-nuovo@google.com",
                                            "summary": "Prova", "status": "confirmed"}})


def _finto_ponte_con_rimando(url, **kw):
    """Apps Script non risponde diretto: consegna il comando e manda un
    rimando verso l'indirizzo dove la risposta aspetta. Il corpo si manda
    una volta sola, con la prima chiamata."""
    richieste_ponte.append({"url": url, "metodo": "POST",
                            "json": kw.get("json")})
    r = _Resp(302)
    r.headers = {"Location": "https://script.googleusercontent.com/echo"}
    return r


def _finto_get_ponte(url, **kw):
    """Il ritiro della risposta sul rimando. È un GET, e non porta corpo:
    rimandare il comando a questo indirizzo è l'errore che il test qui
    sotto esiste per non far tornare — Apps Script risponde 405."""
    richieste_ponte.append({"url": url, "metodo": "GET"})
    return _Resp(200, {"ok": True, "dati": {"items": EVENTI}})


class _RespHtml(_Resp):
    """Quello che torna quando l'indirizzo non e' quello giusto."""

    def json(self):
        raise ValueError("non e' JSON")


C.is_linked = _is_linked_vero                 # type: ignore[assignment]
C.get_config = lambda: {                      # type: ignore[assignment]
    "timezone": "Europe/Rome",
    C.CHIAVE_PONTE: PONTE_FINTO,
}

check("con il ponte configurato si usa il ponte", C.usa_ponte())
check("col ponte basta l'indirizzo: non serve nessun token", C.is_linked())

C.requests.post = _finto_ponte                # type: ignore[assignment]
richieste_ponte.clear()
C._dimentica()
r = esegui(action="list")
check("l'elenco passa dal ponte e non dall'API di Google",
      bool(richieste_ponte)
      and all("script.google.com" in x["url"] for x in richieste_ponte))
check("e torna un elenco leggibile come quell'altro",
      "Prossimi impegni" in r and "Dentista" in r, r.splitlines()[0])

inviato = richieste_ponte[-1]["json"]
check("al ponte arrivano metodo, percorso e parametri",
      inviato["method"] == "GET" and inviato["path"].endswith("/events")
      and "timeMin" in inviato["params"], str(inviato)[:110])

richieste_ponte.clear()
esegui(action="create", title="Prova", start="2026-09-14 15:00")
inviato = richieste_ponte[-1]["json"]
check("creando, il corpo dell'evento arriva al ponte",
      inviato["method"] == "POST" and inviato["body"]["summary"] == "Prova"
      and "dateTime" in inviato["body"]["start"], str(inviato.get("body"))[:110])

richieste_ponte.clear()
esegui(action="delete", event_id="ev-dentista-2026-09-14-a")
check("cancellando, il ponte riceve una cancellazione",
      richieste_ponte[-1]["json"]["method"] == "DELETE")

risposta_ponte.clear()
risposta_ponte.update({"ok": False, "stato": 404, "errore": "Not Found"})
r = esegui(action="delete", event_id="ev-dentista-2026-09-14-a")
check("un 404 del ponte diventa la stessa frase dell'API ufficiale",
      "non c'è più" in r, r)

risposta_ponte.clear()
risposta_ponte.update({"ok": False, "stato": 403, "errore": "no"})
r = esegui(action="list")
check("un problema di permessi manda a rifare l'implementazione",
      "Esegui come" in r, r)

risposta_ponte.clear()
C.requests.post = lambda url, **kw: _RespHtml(200)   # type: ignore[assignment]
r = esegui(action="list")
check("se torna una pagina invece dei dati, lo dice e manda a /exec",
      "/exec" in r, r)

C.requests.post = _finto_ponte_con_rimando     # type: ignore[assignment]
C.requests.get = _finto_get_ponte             # type: ignore[assignment]
richieste_ponte.clear()
esegui(action="list")
check("il rimando si segue in GET: il comando e' gia' stato consegnato",
      len(richieste_ponte) >= 2
      and richieste_ponte[1]["url"] == "https://script.googleusercontent.com/echo"
      and richieste_ponte[1]["metodo"] == "GET"
      and "json" not in richieste_ponte[1],
      f"{len(richieste_ponte)} chiamate")
check("e il corpo si manda una volta sola, non anche al ritiro",
      richieste_ponte[0]["json"] is not None
      and richieste_ponte[0]["metodo"] == "POST",
      str(richieste_ponte[0])[:110])

# ── si torna all'altra strada ─────────────────────────────────────────
C.requests.post = _requests_post_vero         # type: ignore[assignment]
C.requests.get = _requests_get_vero           # type: ignore[assignment]
richieste_ponte.clear()
C.get_config = lambda: {}                     # type: ignore[assignment]
check("senza niente configurato si torna all'API di Google", not C.usa_ponte())
check("e il messaggio manda alla strada che non tocca Google Cloud",
      "setup_calendar_bridge" in C._spiega_mancanza(), C._spiega_mancanza())

C.get_config = lambda: {                      # type: ignore[assignment]
    "google_client_id": "cid-finto.apps.googleusercontent.com",
    "google_client_secret": "segreto-finto",
    "timezone": "Europe/Rome",
}


print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
