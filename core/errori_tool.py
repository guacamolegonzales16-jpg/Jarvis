"""
core/errori_tool.py
-------------------
Quando uno strumento si rompe: se vale la pena riprovare, e cosa si dice
a Gemini.

PERCHE'
Fino al 2026-09-23 un'eccezione dentro un tool arrivava a Gemini come se
fosse un risultato: {"result": "Tool 'web_search' failed: <testo
dell'eccezione>"}. Il modello non distingueva un errore da una risposta
strana, e il testo dell'eccezione — percorsi, indirizzi, pezzi di risposta
di un server — finiva detto a voce. In piu' `speak_error()` mandava a Gemini
un secondo messaggio con la stessa eccezione, mentre lui aspettava ancora la
risposta del tool.

Adesso ogni fallimento diventa una risposta strutturata:

    {"error": True, "type": "network", "message": "...",
     "retryable": False, "attempts": 3}

`message` e' scritto qui, uno per tipo, e non contiene mai il testo
dell'eccezione: il traceback completo va nel log (logs/void.log sotto
pythonw), non al modello e quindi non all'utente.

I TIPI
Recuperabili — un attimo dopo puo' andare, e si riprova da soli:
  timeout, rate_limit, network, service_unavailable
Non recuperabili — riprovare darebbe lo stesso errore:
  invalid_arguments, permission_denied, unknown_tool, internal_error

CHI SI RIPROVA
Solo gli strumenti che leggono e basta (`_SOLO_LETTURA`, e le azioni di
lettura di gmail e calendar). Un timeout non dice che l'azione non e'
avvenuta: una mail il cui invio va in timeout puo' essere partita, e
ripeterla la manderebbe due volte; lo stesso vale per un clic, un tasto,
una finestra chiusa. Chi ha effetti fuori da se' non si ripete mai da
solo, qualunque sia l'errore, e il messaggio chiede a Gemini di non
ripeterlo senza che l'utente lo chieda di nuovo. L'elenco e' chiuso
apposta: un tool nuovo non si riprova finche' qualcuno non decide che e'
innocuo.

Qui dentro non si importa niente di pesante: `classifica()` gira nel ciclo
della voce, e le eccezioni delle librerie (google-genai, requests, httpx,
urllib, le API di Google) si riconoscono per nome e per attributi, senza
importarle.
"""

from __future__ import annotations

import json
import socket
from typing import Any

TIMEOUT = "timeout"
RATE_LIMIT = "rate_limit"
RETE = "network"
SERVIZIO = "service_unavailable"
ARGOMENTI = "invalid_arguments"
PERMESSO = "permission_denied"
INESISTENTE = "unknown_tool"
INTERNO = "internal_error"

RECUPERABILI = frozenset({TIMEOUT, RATE_LIMIT, RETE, SERVIZIO})

# Quante volte si riprova dopo il primo tentativo, e quanto si aspetta
# prima di ciascuna. Poco: mentre si riprova Gemini tace, e l'utente sente
# solo silenzio.
RIPROVE_MAX = 2
ATTESE_S = (0.5, 1.5)
# Un limite di richieste non passa in mezzo secondo: li' si aspetta di piu'.
ATTESE_LIMITE_S = (2.0, 4.0)
# Si riprova solo se il primo tentativo e' cominciato da meno di cosi'. Un
# timeout arrivato dopo venti secondi, ripetuto, ne costa altri venti di
# silenzio: meglio dirlo subito all'utente.
RIPROVA_ENTRO_S = 10.0

# Chi legge e basta: ripeterlo non cambia niente fuori.
_SOLO_LETTURA = frozenset({
    "web_search", "deep_reasoning", "deep_investigation", "matematica",
    "conversazioni", "classeviva", "system_status", "get_detailed_diagnostics",
    "diagnose_slowdown", "leggi_appunti", "allegati", "itch", "trova_file",
    "orario",
    # Dal 2026-10-10 legge le previsioni invece di aprire una scheda del browser.
    "weather_report",
})
# Chi fa tante cose, di cui alcune solo leggere: si guarda l'azione.
_AZIONI_DI_LETTURA = {
    "gmail": frozenset({"inbox", "unread", "search", "count", "labels", "read"}),
    "calendar": frozenset({"list", "search", "calendars"}),
    # Guardare le finestre si', spostarle o chiuderle no.
    "finestre": frozenset({"list"}),
}

_NOMI_RETE = ("ConnectionError", "ConnectError", "ConnectionClosed", "NetworkError",
              "ProtocolError", "RemoteDisconnected", "IncompleteRead")
_TESTI_LIMITE = ("resource_exhausted", "too many requests", "rate limit", "ratelimit")

# Cosa e' successo, detto a Gemini. Niente del testo dell'eccezione.
_COSA = {
    TIMEOUT: "Il servizio usato dallo strumento non ha risposto in tempo.",
    RATE_LIMIT: "Il servizio usato dallo strumento sta rifiutando le richieste: ne ha ricevute troppe.",
    RETE: "Lo strumento non è riuscito a collegarsi: la rete o il servizio non sono raggiungibili.",
    SERVIZIO: "Il servizio esterno usato dallo strumento è temporaneamente fuori uso.",
    ARGOMENTI: ("Lo strumento ha rifiutato i parametri ricevuti: un valore non valido, "
                "o qualcosa che non esiste (un file, un'app, un contatto)."),
    PERMESSO: "Lo strumento non ha il permesso di fare questa operazione.",
    INESISTENTE: "Questo strumento non esiste.",
    INTERNO: "Lo strumento si è fermato per un errore interno.",
}
_DI_ALL_UTENTE = " Dillo all'utente in una frase breve, senza dettagli tecnici e senza inventare il risultato."


class ToolInesistente(LookupError):
    """Gemini ha chiamato uno strumento che il dispatcher non conosce."""


class ToolFallito(Exception):
    """L'ultimo tentativo di un tool e' fallito: l'errore vero e quanti tentativi.

    Serve a `_tool_al_sicuro` per non confondere un TimeoutError sollevato
    dal tool (una richiesta di rete scaduta: si classifica come le altre)
    con il proprio limite di tempo scaduto (il tool potrebbe essere ancora
    in corso).
    """

    def __init__(self, originale: BaseException, tipo: str, tentativi: int) -> None:
        super().__init__(f"{type(originale).__name__} dopo {tentativi} tentativi")
        self.originale = originale
        self.tipo = tipo
        self.tentativi = tentativi


def _leggi(oggetto: Any, nome: str) -> Any:
    # getattr con un default prende solo AttributeError: una proprieta' che
    # solleva altro (httpx lo fa) non deve rompere la classificazione.
    try:
        return getattr(oggetto, nome, None)
    except Exception:
        return None


def _codice_http(e: BaseException) -> int | None:
    """Lo stato HTTP portato dall'eccezione, se c'e'.

    Ogni libreria lo mette in un posto suo: google-genai e urllib in `code`,
    requests e httpx in `response.status_code`, le API di Google in
    `resp.status`, spotipy in `http_status`.
    """
    for fonte in (e, _leggi(e, "response"), _leggi(e, "resp")):
        if fonte is None:
            continue
        for nome in ("status_code", "http_status", "code", "status"):
            valore = _leggi(fonte, nome)
            # Solo numeri da stato HTTP: un websocket chiuso porta 1011 in
            # `code`, e non e' un 5xx.
            if isinstance(valore, int) and not isinstance(valore, bool) and 100 <= valore <= 599:
                return valore
    return None


def classifica(e: BaseException, _profondita: int = 0) -> str:
    """Il tipo di un errore, uno di quelli in cima al modulo."""
    if isinstance(e, ToolFallito):
        return e.tipo
    if isinstance(e, ToolInesistente):
        return INESISTENTE
    codice = _codice_http(e)
    if codice is not None:
        if codice == 429:
            return RATE_LIMIT
        if codice == 408:
            return TIMEOUT
        if codice >= 500:
            return SERVIZIO
        if codice in (401, 403):
            return PERMESSO
        if codice >= 400:
            return ARGOMENTI
    if isinstance(e, PermissionError):
        return PERMESSO
    if isinstance(e, TimeoutError):
        return TIMEOUT
    if isinstance(e, (ConnectionError, socket.gaierror, socket.herror)):
        return RETE
    nomi = [c.__name__ for c in type(e).__mro__]
    if any("Timeout" in n for n in nomi):
        return TIMEOUT
    if any(r in n for n in nomi for r in _NOMI_RETE):
        return RETE
    try:
        testo = str(e).lower()
    except Exception:
        testo = ""
    if any(t in testo for t in _TESTI_LIMITE):
        return RATE_LIMIT
    if isinstance(e, FileNotFoundError):
        return ARGOMENTI
    if isinstance(e, ValueError) and not isinstance(e, (UnicodeError, json.JSONDecodeError)):
        return ARGOMENTI
    # Un errore di rete avvolto in uno generico: urllib mette la causa vera
    # in `reason`, un tool che fa `raise X from e` in `__cause__`. Conta
    # quella. (`__context__` no: e' anche il guasto nato mentre si gestiva
    # un altro errore, e li' la causa non e' quella.)
    if _profondita < 3:
        for causa in (_leggi(e, "reason"), e.__cause__):
            if isinstance(causa, BaseException):
                tipo = classifica(causa, _profondita + 1)
                if tipo != INTERNO:
                    return tipo
    return INTERNO


def ripetibile(nome: str, args: Any) -> bool:
    """True se ripetere il tool non cambia niente fuori: solo allora si riprova."""
    if nome in _SOLO_LETTURA:
        return True
    azioni = _AZIONI_DI_LETTURA.get(nome)
    if azioni is None or not isinstance(args, dict):
        return False
    azione = str(args.get("action", "")).strip().lower()
    # Leggere con mark_read cambia la casella: non e' piu' solo lettura.
    if azione == "read" and args.get("mark_read"):
        return False
    return azione in azioni


def attesa_prima_di_riprovare(tipo: str, riprova: int) -> float:
    """Quanto aspettare prima della riprova numero `riprova` (da 1)."""
    attese = ATTESE_LIMITE_S if tipo == RATE_LIMIT else ATTESE_S
    return attese[min(riprova, len(attese)) - 1]


def risposta_di_errore(nome: str, tipo: str, tentativi: int, args: Any = None,
                       ancora_in_corso_s: float | None = None) -> dict[str, Any]:
    """Il payload per `FunctionResponse.response` quando un tool fallisce.

    `ancora_in_corso_s`: il tool non ha risposto entro il limite di
    V.O.I.D. e il suo thread potrebbe essere ancora al lavoro — non e' un
    errore suo, e non si deve richiamare.
    """
    innocuo = ripetibile(nome, args)
    if ancora_in_corso_s is not None:
        tipo = TIMEOUT
        cosa = (f"Lo strumento non ha risposto entro {ancora_in_corso_s:g} secondi "
                "e potrebbe essere ancora in corso. Non richiamarlo adesso.")
        riprovabile = False
    elif tipo in RECUPERABILI and innocuo:
        cosa = _COSA[tipo]
        if tentativi > 1:
            cosa += f" Ho già riprovato: {tentativi} tentativi."
        cosa += " Non richiamarlo subito: proponi all'utente di riprovare tra poco."
        riprovabile = True
    elif tipo in RECUPERABILI:
        # Recuperabile ma con effetti: potrebbe essere andato a meta'.
        cosa = (_COSA[tipo] + " Non so se l'azione è stata eseguita, in tutto o in parte: "
                "non ripeterla da solo, chiedi all'utente se vuole riprovare.")
        riprovabile = False
    elif tipo == ARGOMENTI:
        cosa = (_COSA[tipo] + " Se sai quale parametro correggere puoi richiamarlo una volta "
                "con quello giusto; altrimenti chiedi all'utente.")
        riprovabile = False
    elif tipo == INESISTENTE:
        cosa = _COSA[tipo] + " Usa uno degli strumenti che hai, o di' che questa cosa non la sai fare."
        riprovabile = False
    else:
        cosa = _COSA.get(tipo, _COSA[INTERNO]) + " Non riprovare: se c'è, proponi un'alternativa."
        tipo = tipo if tipo in _COSA else INTERNO
        riprovabile = False
    return {
        "error": True,
        "type": tipo,
        "message": cosa + _DI_ALL_UTENTE,
        "retryable": riprovabile,
        "attempts": tentativi,
    }


def per_il_log(tipo: str) -> str:
    """Due parole per l'HUD: cosa e' andato storto, senza dettagli interni."""
    return {
        TIMEOUT: "tempo scaduto",
        RATE_LIMIT: "troppe richieste",
        RETE: "rete non raggiungibile",
        SERVIZIO: "servizio fuori uso",
        ARGOMENTI: "parametri non validi",
        PERMESSO: "permesso negato",
        INESISTENTE: "strumento inesistente",
    }.get(tipo, "errore interno")
