"""
actions/classeviva_control.py
------------------------------
Il registro elettronico ClasseViva (Spaggiari) a voce: voti, medie,
compiti e verifiche.

L'API E' QUELLA DELL'APP, NON UNA PUBBLICA
Spaggiari non pubblica un'API per gli studenti. Quella usata qui e' la
stessa che parla l'app ClasseViva sul telefono: stessi indirizzi, stessa
chiave di sviluppo nell'intestazione. E' documentata dalla comunita'
(Classeviva-Official-Endpoints) e la usano da anni le app alternative al
registro; ma nessuno ha promesso che resti cosi'. Se un giorno cambia, il
sintomo sara' un errore 4xx su una chiamata che prima andava — e i
messaggi qui sotto lo dicono con quelle parole, invece di far pensare a
una password sbagliata.

CREDENZIALI
Sono quelle con cui si entra nel registro: codice utente (o email) e
password. Stanno in config/api_keys.json, escluso da git come la chiave di
Gemini; le mette li' setup_classeviva.py, dopo aver verificato che
funzionino. A differenza della password per le app di Gmail questa e' la
password vera dell'account: chi legge quel file entra nel registro.

SOLO LETTURA
Questo modulo non scrive niente sul registro: niente giustificazioni,
niente conferme di lettura delle circolari. Legge voti, agenda e compiti,
e basta.

LA MEDIA E' CALCOLATA QUI
Il registro non la manda gia' fatta. Si calcola sui voti che "fanno
media": esclusi quelli annullati e quelli blu, che nel registro sono
proprio i voti che il docente ha segnato come non conteggiati. Se il
voto ha un peso diverso da 1, conta con quel peso. Puo' non coincidere
con la media che fa il docente (che magari tiene conto d'altro), e
V.O.I.D. lo deve dire.
"""

from __future__ import annotations

import html
import re
import threading
import unicodedata
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import httpx

from actions import materia_compito as MC
from config import get_config

# ── Dove sta tutto ────────────────────────────────────────────────────
BASE = "https://web.spaggiari.eu/rest/v1"

# Senza queste due intestazioni il server risponde 400 prima ancora di
# guardare le credenziali ("apikey.2: Z-Dev-Apikey"): e' cosi' che
# riconosce l'app. Verificato il 2026-09-14.
INTESTAZIONI = {
    "User-Agent": "CVVS/std/4.2.3 Android/12",
    "Z-Dev-Apikey": "Tg1NWEwNGIgIC0K",
    "Content-Type": "application/json",
}

# Un registro che non risponde non deve tenere in ostaggio il pool dei
# thread degli strumenti: stessa ragione di TIMEOUT_COMANDI_S in main.py.
TIMEOUT = 20

# httpx chiude una connessione ferma dopo 5 s, e le domande sul registro
# arrivano a decine di secondi l'una dall'altra: ognuna rifaceva la stretta
# di mano TLS. Misurato il 2026-09-23: 189 ms una connessione nuova, ~90 ms
# una riusata, e web.spaggiari.eu la tiene aperta ferma almeno 60 s.
CONNESSIONE_FERMA_S = 60.0

# Il token dura un paio d'ore; lo si rinnova un po' prima che scada, cosi'
# una richiesta partita all'ultimo minuto non muore a meta'.
MARGINE_TOKEN = timedelta(minutes=5)

# Quanti voti elencare quando non lo si chiede: oltre, a voce diventa un
# elenco che nessuno ascolta fino in fondo.
QUANTI_PREDEFINITI = 8
QUANTI_MASSIMI = 40

# Di quanti giorni guardare avanti per i compiti, se non si dice.
GIORNI_PREDEFINITI = 7
# Il server rifiuta intervalli troppo lunghi, e a voce un mese di compiti
# non serve a nessuno.
GIORNI_MASSIMI = 62

# Quanto testo di un compito leggere. Certi docenti incollano la
# consegna intera.
CARATTERI_NOTA = 300
# Una consegna scritta in Didattica e' il compito intero, non un
# promemoria: le si lascia piu' spazio.
CARATTERI_CONSEGNA = 800

# Nel registro i compiti sono eventi d'agenda con questo codice; tutto
# il resto sono annotazioni (e' li' che i docenti segnano le verifiche).
CODICE_COMPITI = "AGHW"

# Parole con cui un docente segna una verifica nell'agenda. Non esiste
# un codice apposta: e' testo libero. Parole intere, non pezzi: "test"
# da solo troverebbe anche "leggere il testo", "prova" anche "riprova".
PAROLE_VERIFICA = re.compile(
    r"\b(verific\w*|compit[oi] in classe|interrogazion\w*|test|prov[ae]"
    r"|esam[ei]|simulazion\w*)\b")

# Il 5 e' il sei meno qualcosa: sotto il 6 e' insufficiente.
SUFFICIENZA = 6.0

_GIORNI = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì",
           "sabato", "domenica")
_MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
         "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre")


class ClasseVivaError(RuntimeError):
    """Errore con un messaggio già comprensibile all'utente."""


# ══════════════════════════════════════════════════════════════════════
#  Credenziali
# ══════════════════════════════════════════════════════════════════════

# Le sequenze che un terminale mette attorno al testo incollato quando
# incolla "fra parentesi" (bracketed paste).
_MARCATORI_INCOLLA = re.compile(r"\x1b\[20[01]~")


def ripulisci_digitato(testo: str) -> str:
    """Toglie quello che una tastiera non scrive ma un incolla si'.

    Marcatori di incolla e caratteri di controllo: nessuna password vera
    li contiene, e se ci finiscono dentro il registro riceve una password
    diversa da quella scritta. Gli spazi agli estremi restano: quelli, a
    differenza del resto, potrebbero far parte della password.
    """
    senza_marcatori = _MARCATORI_INCOLLA.sub("", testo)
    return "".join(c for c in senza_marcatori
                   if unicodedata.category(c) != "Cc" or c == " ")


def normalizza_utente(testo: str) -> str:
    """Il codice utente come lo vuole il registro.

    Ripulito e senza spazi; se e' un codice (una lettera, cifre, una
    lettera: S1234567X) in maiuscolo, perche' e' cosi' che il registro
    lo scrive. Un'email resta com'e'.
    """
    t = "".join(ripulisci_digitato(testo).split())
    if re.fullmatch(r"[A-Za-z]\d+[A-Za-z]", t):
        return t.upper()
    return t


def utente() -> str:
    """Codice utente o email del registro, o stringa vuota."""
    return normalizza_utente(str(get_config().get("classeviva_user", "") or ""))


def password() -> str:
    return ripulisci_digitato(str(get_config().get("classeviva_password", "") or ""))


def profilo_scelto() -> str:
    """L'ident del profilo da usare, per chi ne ha più d'uno (un genitore
    con due figli). Vuoto: si prende quello che il registro propone."""
    return str(get_config().get("classeviva_ident", "") or "").strip()


def is_linked() -> bool:
    return bool(utente() and password())


def _spiega_mancanza() -> str:
    return ("Il registro ClasseViva non è collegato: mancano nome utente e "
            "password. Si collega una volta sola, lanciando: "
            "python setup_classeviva.py")


# ══════════════════════════════════════════════════════════════════════
#  Rete e sessione
# ══════════════════════════════════════════════════════════════════════

# I test ci infilano un server finto (httpx.MockTransport): le chiamate
# passano comunque da tutto il percorso vero, intestazioni comprese.
_trasporto: httpx.BaseTransport | None = None

_lock = threading.Lock()
_sessione: dict[str, Any] = {}


# Il client si costruisce una volta e si riusa. Dentro c'e' un pool di
# connessioni: rifarlo a ogni _get vuol dire rifare l'handshake TLS a ogni
# lettura, e un compito ne fa cinque o sei di fila.
#
# Si rifa' solo quando cambia il trasporto — che e' il modo in cui i test
# infilano il loro registro finto. Confrontare l'oggetto e non un contatore
# basta: `nuovo_registro()` ne mette uno diverso ogni volta.
_client_condiviso: httpx.Client | None = None
_client_trasporto: httpx.BaseTransport | None = None


def _client() -> httpx.Client:
    global _client_condiviso, _client_trasporto
    if _client_condiviso is None or _client_trasporto is not _trasporto:
        vecchio, _client_condiviso = _client_condiviso, httpx.Client(
            base_url=BASE, headers=INTESTAZIONI, timeout=TIMEOUT,
            limits=httpx.Limits(keepalive_expiry=CONNESSIONE_FERMA_S),
            transport=_trasporto)
        _client_trasporto = _trasporto
        if vecchio is not None:
            vecchio.close()
    return _client_condiviso


def _dimentica_sessione() -> None:
    with _lock:
        _sessione.clear()


def _errore_rete(e: Exception) -> ClasseVivaError:
    return ClasseVivaError(
        f"ClasseViva non risponde ({type(e).__name__}). Può essere la "
        "connessione, oppure il registro è in manutenzione — succede "
        "spesso di notte e nel fine settimana. Riprova fra un po'.")


def _errore_http(r: httpx.Response) -> ClasseVivaError:
    testo = r.text[:200]
    if r.status_code >= 500:
        return ClasseVivaError(
            f"Il registro ClasseViva ha un problema suo (errore "
            f"{r.status_code}): di solito è manutenzione. Riprova più tardi.")
    return ClasseVivaError(
        f"ClasseViva ha rifiutato la richiesta (errore {r.status_code}: "
        f"{testo}). Se le credenziali sono giuste, può darsi che Spaggiari "
        "abbia cambiato l'API dell'app: questo collegamento usa quella, "
        "non una pubblica.")


def _scadenza(testo: Any) -> datetime:
    """L'istante in cui il token scade, in ora locale senza fuso."""
    try:
        t = datetime.fromisoformat(str(testo))
        if t.tzinfo is not None:
            t = t.astimezone().replace(tzinfo=None)
        return t
    except (TypeError, ValueError):
        # Scadenza illeggibile: si tiene per un'ora, che e' meno di
        # quanto duri davvero, e al peggio si rifa' il login.
        return datetime.now() + timedelta(hours=1)


def scegli_profilo(scelte: list[dict[str, Any]], preferito: str = "") -> dict[str, Any] | None:
    """Fra i profili di un account, quello da usare.

    Il preferito se c'e'; altrimenti il primo profilo studente (ident che
    comincia per S), che per chi usa V.O.I.D. per la scuola e' quello
    giusto; altrimenti il primo.
    """
    if not scelte:
        return None
    if preferito:
        for s in scelte:
            if str(s.get("ident", "")).upper() == preferito.upper():
                return s
    for s in scelte:
        if str(s.get("ident", "")).upper().startswith("S"):
            return s
    return scelte[0]


def login(ident: str | None = None) -> dict[str, Any]:
    """Entra nel registro e ricorda il token. Restituisce la sessione.

    Se l'account ha più profili il server non da' un token ma l'elenco
    delle scelte: si sceglie e si rifa' il login con quell'ident.
    """
    corpo = {"ident": ident or profilo_scelto() or None,
             "pass": password(), "uid": utente()}
    try:
        # Senza `with`: il client e' quello condiviso e chiuderlo qui
        # lascerebbe senza rete il prossimo _get.
        r = _client().post("/auth/login", json=corpo)
    except httpx.HTTPError as e:
        raise _errore_rete(e) from None

    try:
        dati = r.json()
    except ValueError:
        dati = {}

    if r.status_code == 422 or "WrongCredentials" in r.text:
        raise ClasseVivaError(
            "ClasseViva ha rifiutato nome utente o password. Se li hai "
            "cambiati sul registro, rilancia python setup_classeviva.py per "
            "rimetterli.")
    if r.status_code >= 400:
        raise _errore_http(r)

    if not dati.get("token") and dati.get("choices"):
        if ident is not None:
            raise ClasseVivaError("Il registro continua a chiedere quale "
                                  "profilo usare: non riesco a entrare.")
        scelta = scegli_profilo(list(dati["choices"]), profilo_scelto())
        if scelta is None or not scelta.get("ident"):
            raise ClasseVivaError("L'account ha più profili, ma il registro "
                                  "non dice quali.")
        return login(str(scelta["ident"]))

    if not dati.get("token") or not dati.get("ident"):
        raise ClasseVivaError("Il registro ha risposto senza dare accesso: "
                              "risposta inattesa dal login.")

    sessione = {
        "token": str(dati["token"]),
        "ident": str(dati["ident"]),
        # Negli indirizzi va il numero dell'ident senza lettere:
        # "S1234567X" diventa "1234567".
        "id": re.sub(r"\D", "", str(dati["ident"])),
        "nome": " ".join(x for x in (str(dati.get("firstName", "") or "").title(),
                                     str(dati.get("lastName", "") or "").title()) if x),
        "scade": _scadenza(dati.get("expire")),
    }
    with _lock:
        _sessione.clear()
        _sessione.update(sessione)
    return sessione


def _sessione_valida() -> dict[str, Any]:
    with _lock:
        s = dict(_sessione)
    if s and datetime.now() < s["scade"] - MARGINE_TOKEN:
        return s
    return login()


def _get(percorso: str) -> dict[str, Any]:
    """GET autenticata. `percorso` contiene {id}, riempito con lo studente.

    Un 401 vuol dire token scaduto prima del previsto (per esempio
    perché l'utente è entrato dall'app e il server ne ha dato un altro):
    si rifa' il login una volta sola e si riprova.
    """
    for tentativo in (1, 2):
        s = _sessione_valida()
        try:
            r = _client().get(percorso.format(id=s["id"]),
                              headers={"Z-Auth-Token": s["token"]})
        except httpx.HTTPError as e:
            raise _errore_rete(e) from None
        if r.status_code == 401 and tentativo == 1:
            _dimentica_sessione()
            continue
        if r.status_code >= 400:
            raise _errore_http(r)
        try:
            return r.json()
        except ValueError:
            raise ClasseVivaError("Il registro ha risposto con qualcosa che "
                                  "non riesco a leggere.") from None
    raise ClasseVivaError("ClasseViva continua a chiedere di rientrare: "
                          "l'accesso non regge.")


# ══════════════════════════════════════════════════════════════════════
#  Parole e date per la voce
# ══════════════════════════════════════════════════════════════════════

def _senza_accenti(testo: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", testo)
                   if not unicodedata.combining(c)).lower()


def nome_materia(desc: Any) -> str:
    """"LINGUA E LETTERATURA ITALIANA" → "Lingua e letteratura italiana".

    Il registro scrive le materie tutte maiuscole, e lette cosi' ad alta
    voce certi modelli le scandiscono come sigle.
    """
    testo = " ".join(str(desc or "").split())
    return testo[:1].upper() + testo[1:].lower() if testo else "Materia non indicata"


# Come le chiama chi parla, e come le chiama il registro.
_SINONIMI = {
    "ginnastica": ("motori", "fisica"),
    "motoria": ("motori",),
    "educazione fisica": ("motori", "fisica"),
    "ed fisica": ("motori", "fisica"),
    "civica": ("civica",),
    "religione": ("religion", "irc"),
    "informatica": ("informat",),
    "tecnologia": ("tecnolog",),
    "scienze": ("scienz",),
    "lettere": ("italian", "letter"),
    "letteratura": ("italian", "letter"),
}

_VUOTE = {"di", "e", "la", "il", "lo", "le", "del", "della", "in", "ed"}


def materia_corrisponde(richiesta: str, desc: Any) -> bool:
    """Se la materia detta a voce è quella scritta nel registro.

    Si confrontano le radici: "italiano" deve trovare "ITALIANA", "mate"
    deve trovare "MATEMATICA", "inglese" deve trovare "LINGUA INGLESE".
    Ogni parola della richiesta deve comparire come inizio di una parola
    del registro, guardando al più le prime sei lettere — abbastanza per
    distinguere le materie, poche abbastanza da non inciampare su
    maschile e femminile.
    """
    r = _senza_accenti(richiesta).strip()
    d = _senza_accenti(str(desc or ""))
    if not r:
        return True
    parole_d = re.findall(r"[a-z0-9]+", d)
    for chiave, radici in _SINONIMI.items():
        if r == chiave and any(p.startswith(x) for x in radici for p in parole_d):
            return True
    parole_r = [p for p in re.findall(r"[a-z0-9]+", r) if p not in _VUOTE]
    if not parole_r:
        return False
    return all(any(pd.startswith(pr[:6]) for pd in parole_d) for pr in parole_r)


def giorno_detto(g: date, oggi: date | None = None) -> str:
    """"oggi", "domani", oppure "lunedì 15 settembre"."""
    oggi = oggi or date.today()
    if g == oggi:
        return "oggi"
    if g == oggi + timedelta(days=1):
        return "domani"
    if g == oggi - timedelta(days=1):
        return "ieri"
    return f"{_GIORNI[g.weekday()]} {g.day} {_MESI[g.month - 1]}"


def _data(testo: Any) -> date | None:
    """Una data del registro ("2026-09-15" o "2026-09-15T08:00:00+02:00")."""
    try:
        return date.fromisoformat(str(testo)[:10])
    except (TypeError, ValueError):
        return None


def data_richiesta(testo: Any) -> date | None:
    """Una data passata dal modello: "2026-09-15", o "oggi"/"domani"."""
    t = _senza_accenti(str(testo or "")).strip()
    if not t:
        return None
    oggi = date.today()
    parole = {"oggi": 0, "domani": 1, "dopodomani": 2, "ieri": -1}
    if t in parole:
        return oggi + timedelta(days=parole[t])
    return _data(t)


def _pulisci(testo: Any, limite: int = CARATTERI_NOTA) -> str:
    t = html.unescape(re.sub(r"<[^>]+>", " ", str(testo or "")))
    t = " ".join(t.split())
    return t if len(t) <= limite else t[:limite].rsplit(" ", 1)[0] + "…"


def _numero(x: float) -> str:
    """7.25 → "7,25"; 7.0 → "7". All'italiana, perché si legge a voce.

    Arrotondato come a scuola, il 5 in su: f"{6.625:.2f}" darebbe "6.62",
    perche' 6.625 in binario e' un pelo sotto, e una media che il
    ragazzo si e' fatto a mano col 6,63 non deve sembrare sbagliata.
    """
    arrotondato = Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    testo = f"{arrotondato:f}".rstrip("0").rstrip(".")
    return testo.replace(".", ",")


# ══════════════════════════════════════════════════════════════════════
#  Voti e medie
# ══════════════════════════════════════════════════════════════════════

def _periodo_richiesto(testo: Any) -> int | None:
    t = _senza_accenti(str(testo or ""))
    if not t.strip():
        return None
    for chiave, pos in (("primo", 1), ("1", 1), ("secondo", 2), ("2", 2),
                        ("terzo", 3), ("3", 3), ("pentamestre", 2)):
        if chiave in t:
            return pos
    return None


def fa_media(v: dict[str, Any]) -> bool:
    """Il voto entra nella media: ha un valore, non è annullato, non è blu."""
    return (v.get("decimalValue") is not None and not v.get("canceled")
            and str(v.get("color", "")).lower() != "blue")


def media(voti: list[dict[str, Any]]) -> float | None:
    """Media pesata dei voti che fanno media, o None se non ce ne sono."""
    somma = pesi = 0.0
    for v in voti:
        if not fa_media(v):
            continue
        try:
            peso = float(v.get("weightFactor") or 1.0)
            valore = float(v["decimalValue"])
        except (TypeError, ValueError):
            continue
        if peso <= 0:
            continue
        somma += valore * peso
        pesi += peso
    return somma / pesi if pesi else None


def _tutti_i_voti() -> list[dict[str, Any]]:
    return list(_get("/students/{id}/grades").get("grades") or [])


def _filtra_voti(voti: list[dict[str, Any]], materia: str,
                 periodo: int | None) -> list[dict[str, Any]]:
    return [v for v in voti
            if not v.get("canceled")
            and materia_corrisponde(materia, v.get("subjectDesc"))
            and (periodo is None or v.get("periodPos") == periodo)]


def _materie_disponibili(voti: list[dict[str, Any]]) -> str:
    nomi = sorted({nome_materia(v.get("subjectDesc")) for v in voti})
    return ", ".join(nomi) if nomi else "nessuna"


def elenco_voti(voti: list[dict[str, Any]], materia: str = "",
                periodo: Any = "", quanti: int = QUANTI_PREDEFINITI) -> str:
    pos = _periodo_richiesto(periodo)
    scelti = _filtra_voti(voti, materia, pos)
    if not scelti:
        if materia and not _filtra_voti(voti, "", pos):
            return "Nessun voto nel registro per questo periodo."
        if materia:
            return (f"Nessun voto per «{materia}». Le materie con voti sono: "
                    f"{_materie_disponibili(voti)}.")
        return "Nel registro non c'è ancora nessun voto."
    scelti.sort(key=lambda v: (str(v.get("evtDate", "")), v.get("evtId") or 0), reverse=True)
    righe = []
    for v in scelti[:quanti]:
        g = _data(v.get("evtDate"))
        quando = giorno_detto(g) if g else "data non indicata"
        tipo = str(v.get("componentDesc", "") or "").strip().lower()
        voto = str(v.get("displayValue", "") or "").strip() or "?"
        dettagli = []
        if tipo:
            dettagli.append(tipo)
        if not fa_media(v):
            dettagli.append("non fa media")
        elif v.get("decimalValue") is not None and float(v["decimalValue"]) < SUFFICIENZA:
            dettagli.append("insufficiente")
        riga = f"- {quando}, {nome_materia(v.get('subjectDesc'))}: {voto}"
        if dettagli:
            riga += f" ({', '.join(dettagli)})"
        nota = _pulisci(v.get("notesForFamily"), 160)
        if nota:
            riga += f" — nota del docente: {nota}"
        righe.append(riga)
    titolo = f"Ultimi voti{' di ' + materia if materia else ''}"
    if len(scelti) > quanti:
        titolo += f" ({quanti} su {len(scelti)})"
    return titolo + ":\n" + "\n".join(righe)


def elenco_medie(voti: list[dict[str, Any]], materia: str = "", periodo: Any = "") -> str:
    pos = _periodo_richiesto(periodo)
    scelti = _filtra_voti(voti, materia, pos)
    if not scelti:
        if materia:
            return (f"Nessun voto per «{materia}», quindi nessuna media. Le "
                    f"materie con voti sono: {_materie_disponibili(voti)}.")
        return "Nessun voto nel registro: non c'è una media da calcolare."
    per_materia: dict[str, list[dict[str, Any]]] = {}
    for v in scelti:
        per_materia.setdefault(nome_materia(v.get("subjectDesc")), []).append(v)
    righe = []
    medie_materie = []
    for nome in sorted(per_materia):
        m = media(per_materia[nome])
        contati = sum(1 for v in per_materia[nome] if fa_media(v))
        if m is None:
            righe.append(f"- {nome}: nessun voto che faccia media")
            continue
        medie_materie.append(m)
        segno = " (insufficiente)" if m < SUFFICIENZA else ""
        righe.append(f"- {nome}: {_numero(m)}{segno}, su {contati} "
                     f"vot{'o' if contati == 1 else 'i'}")
    testo = "Medie" + (f" di {materia}" if materia else " per materia") + ":\n" + "\n".join(righe)
    if len(medie_materie) > 1:
        generale = sum(medie_materie) / len(medie_materie)
        testo += f"\nMedia generale (media delle medie): {_numero(generale)}"
    testo += ("\n(Medie calcolate da V.O.I.D. sui voti del registro, esclusi "
              "quelli blu e gli annullati: possono differire da quelle del docente.)")
    return testo


# ══════════════════════════════════════════════════════════════════════
#  Compiti, verifiche, agenda
# ══════════════════════════════════════════════════════════════════════

def _intervallo(dal: Any, al: Any, giorni: Any) -> tuple[date, date]:
    inizio = data_richiesta(dal) or date.today()
    fine = data_richiesta(al)
    if fine is None:
        try:
            n = int(giorni) if giorni not in (None, "") else GIORNI_PREDEFINITI
        except (TypeError, ValueError):
            n = GIORNI_PREDEFINITI
        # Chi chiede "per domani" passa dal=al=domani; chi non dice nulla
        # vuole la settimana che viene.
        fine = inizio + timedelta(days=max(0, min(n, GIORNI_MASSIMI)))
    if fine < inizio:
        inizio, fine = fine, inizio
    if (fine - inizio).days > GIORNI_MASSIMI:
        fine = inizio + timedelta(days=GIORNI_MASSIMI)
    # Il registro rifiuta con un 404 qualunque intervallo che esca
    # dall'anno scolastico ("dates must be between 20260901 and
    # 20270831"), e quel rifiuto sembrava un'API cambiata. Si resta
    # dentro l'anno dell'ultimo giorno chiesto: chi il 3 settembre chiede
    # "la settimana scorsa" vuole quello che c'e', non un errore.
    primo_giorno = date(fine.year if fine.month >= 9 else fine.year - 1, 9, 1)
    inizio = max(inizio, primo_giorno)
    return inizio, fine


def _agenda(inizio: date, fine: date) -> list[dict[str, Any]]:
    percorso = ("/students/{id}/agenda/all/"
                f"{inizio:%Y%m%d}/{fine:%Y%m%d}")
    return list(_get(percorso).get("agenda") or [])


def _sezione_compiti() -> list[dict[str, Any]]:
    """Tutti i compiti della sezione Compiti (Didattica) dell'anno."""
    return [c for c in (_get("/students/{id}/homeworks").get("items") or [])
            if isinstance(c, dict)]


def _dati_consegna(c: dict[str, Any]) -> dict[str, Any]:
    return {"consegna": c.get("homeworkDesc") or "",
            "fatto": bool(c.get("homeworkDone")),
            "file": len(c.get("teacherFiles") or []),
            "link": len(c.get("teacherLinks") or [])}


def _come_evento(c: dict[str, Any]) -> dict[str, Any]:
    """Un compito della sezione Compiti, nella forma di un evento d'agenda.

    Il giorno e' la scadenza (expiryDate), non quello in cui e' stato
    assegnato: "compiti per domani" vuol dire da consegnare domani.
    """
    return {"evtId": c.get("evtId"), "evtCode": CODICE_COMPITI,
            "evtDatetimeBegin": str(c.get("expiryDate") or "")[:10],
            "subjectDesc": c.get("subjectDesc"),
            "authorName": c.get("teacherName") or "", "notes": "",
            **_dati_consegna(c)}


def _per_confronto(testo: Any) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", _senza_accenti(str(testo or ""))))


def unisci_compiti(eventi: list[dict[str, Any]], compiti: list[dict[str, Any]],
                   inizio: date, fine: date) -> list[dict[str, Any]]:
    """Gli eventi dell'agenda piu' i compiti della sezione Compiti.

    I compiti stanno in due posti, e i docenti usano quello che vogliono:
    - nell'agenda, come evento AGHW; a volte con la consegna nelle note,
      a volte solo con il rimando "ROSSI MARIO - Compiti inseriti in
      Didattica" e il collegamento homeworkId (= evtId del compito:
      stessa materia, scadenza uguale al giorno in agenda). Quelli
      collegati prendono il testo vero;
    - solo nella sezione Compiti, senza niente in agenda. Il 2026-09-24,
      sul registro vero, l'agenda dei sette giorni dopo era vuota e i
      compiti per domani (matematica, italiano, scienze) stavano tutti li':
      V.O.I.D. diceva "non ci sono compiti per domani". Questi entrano
      come eventi nuovi, nel giorno della scadenza.

    Un compito gia' collegato a un evento dei giorni chiesti non si
    ripete, e nemmeno uno scritto uguale in agenda lo stesso giorno per
    la stessa materia.
    """
    def nei_giorni(g: date | None) -> bool:
        return g is not None and inizio <= g <= fine

    per_id = {c.get("evtId"): c for c in compiti}
    collegati: set[Any] = set()
    gia_detti: set[tuple[date | None, str, str]] = set()
    fuori = []
    for e in eventi:
        c = per_id.get(e.get("homeworkId")) if e.get("homeworkId") else None
        if c is not None:
            e = {**e, **_dati_consegna(c)}
        g = _data(e.get("evtDatetimeBegin"))
        if nei_giorni(g) and e.get("evtCode") == CODICE_COMPITI:
            if c is not None:
                collegati.add(c.get("evtId"))
            gia_detti.add((g, _per_confronto(e.get("subjectDesc")), _per_confronto(_testo_evento(e))))
        fuori.append(e)
    for c in compiti:
        g = _data(c.get("expiryDate"))
        if not nei_giorni(g) or c.get("evtId") in collegati:
            continue
        if (g, _per_confronto(c.get("subjectDesc")), _per_confronto(c.get("homeworkDesc"))) in gia_detti:
            continue
        fuori.append(_come_evento(c))
    return fuori


# Detto quando la sezione Compiti non risponde. Non "non ci sono
# compiti": e' proprio li' che i docenti li scrivono, e senza di lei
# l'agenda da sola non basta per dirlo.
SENZA_SEZIONE_COMPITI = ("la sezione Compiti del registro non ha risposto, e i compiti di solito "
                         "stanno lì")


def agenda_e_compiti(inizio: date, fine: date) -> tuple[list[dict[str, Any]], str]:
    """Agenda e sezione Compiti dei giorni chiesti, e un avviso se manca un pezzo.

    Due richieste, sempre: la sezione Compiti non si puo' saltare quando
    l'agenda non ci rimanda, perche' molti compiti in agenda non ci sono
    proprio. Se la sezione Compiti non risponde si va avanti con l'agenda
    (un compito detto a meta' e' meglio di nessun compito) e l'avviso lo
    dice, invece di far sembrare che non ce ne siano.
    """
    eventi = _agenda(inizio, fine)
    try:
        compiti = _sezione_compiti()
    except ClasseVivaError:
        return eventi, SENZA_SEZIONE_COMPITI
    return unisci_compiti(eventi, compiti, inizio, fine), ""


def e_verifica(evento: dict[str, Any]) -> bool:
    testo = _senza_accenti(_testo_evento(evento))
    return PAROLE_VERIFICA.search(testo) is not None


def elenco_agenda(eventi: list[dict[str, Any]], inizio: date, fine: date,
                  tipo: str, materia: str = "", avviso: str = "") -> str:
    """tipo: "compiti", "verifiche" o "agenda" (tutto).

    avviso: quello di agenda_e_compiti, se la sezione Compiti non ha
    risposto.
    """
    scelti = []
    for e in eventi:
        g = _data(e.get("evtDatetimeBegin"))
        if g is None or not inizio <= g <= fine:
            continue
        if tipo == "compiti" and e.get("evtCode") != CODICE_COMPITI:
            continue
        if tipo == "verifiche" and not e_verifica(e):
            continue
        # Il latino sta sotto Italiano, spesso senza dirlo: per quelle due
        # materie decide il testo (actions/materia_compito.py). Chiesto
        # latino, un compito incerto si mostra lo stesso, detto incerto.
        if materia and MC.materia_condivisa(e.get("subjectDesc")) and (
                MC.chiede_latino(materia) or MC.chiede_italiano(materia)):
            if not any(MC.della_richiesta(materia, e.get("subjectDesc"), _testo_evento(e))):
                continue
        # Nell'agenda la materia a volte manca (le annotazioni generali):
        # se si chiede una materia, si guarda anche nel testo.
        elif materia and not (materia_corrisponde(materia, e.get("subjectDesc"))
                              or materia_corrisponde(materia, _testo_evento(e))):
            continue
        scelti.append((g, e))

    quando = (f"per {giorno_detto(inizio)}" if inizio == fine
              else f"da {giorno_detto(inizio)} a {giorno_detto(fine)}")
    nome_tipo = {"compiti": "compiti", "verifiche": "verifiche",
                 "agenda": "eventi in agenda"}[tipo]
    if not scelti:
        extra = f" di {materia}" if materia else ""
        if avviso:
            return (f"Nell'agenda non ci sono {nome_tipo}{extra} {quando}, ma {avviso}: "
                    "non posso dire che non ce ne siano. Riprova fra un po'.")
        return f"Nel registro non ci sono {nome_tipo}{extra} {quando}."

    scelti.sort(key=lambda x: (x[0], str(x[1].get("evtDatetimeBegin", ""))))
    righe = []
    giorno_corrente: date | None = None
    for g, e in scelti:
        # Per un giorno solo il titolo lo dice gia': "Compiti per domani"
        # seguito da "Domani:" si sentirebbe due volte.
        if g != giorno_corrente and inizio != fine:
            righe.append(f"{giorno_detto(g).capitalize()}:")
            giorno_corrente = g
        materia_e = (nome_materia(e.get("subjectDesc")) if e.get("subjectDesc")
                     else str(e.get("authorName", "") or "").title() or "Annotazione")
        if MC.di_latino(e.get("subjectDesc"), _testo_evento(e)):
            # Detto "Lingua e letteratura italiana", un compito di latino
            # finiva detto di italiano, e chiesto dopo come latino non c'era.
            materia_e = f"Latino (nel registro è sotto «{materia_e}»)"
        testo = _pulisci(_testo_evento(e), CARATTERI_CONSEGNA) or "(senza descrizione)"
        etichetta = ""
        if tipo == "agenda":
            etichetta = "compito: " if e.get("evtCode") == CODICE_COMPITI else "annotazione: "
        riga = f"- {materia_e} — {etichetta}{testo}"
        allegati = [f"{n} {nome}" for n, nome in ((e.get("file", 0), "file"), (e.get("link", 0), "link")) if n]
        if allegati:
            riga += f" (il docente ha allegato {' e '.join(allegati)}: si aprono dal registro)"
        if e.get("fatto"):
            riga += " (già segnato come fatto)"
        righe.append(riga)
    if avviso:
        righe.append(f"(Presi solo dall'agenda: {avviso}, quindi potrebbero mancarne.)")
    return f"{nome_tipo.capitalize()} {quando}:\n" + "\n".join(righe)


def _testo_evento(e: dict[str, Any]) -> str:
    """Il testo da dire: la consegna vera se c'e', altrimenti la nota."""
    return str(e.get("consegna") or e.get("notes") or "")


# ══════════════════════════════════════════════════════════════════════
#  Punto d'ingresso (lo chiama main.py)
# ══════════════════════════════════════════════════════════════════════

def _quanti(args: dict) -> int:
    try:
        n = int(args.get("quanti") or QUANTI_PREDEFINITI)
    except (TypeError, ValueError):
        n = QUANTI_PREDEFINITI
    return max(1, min(n, QUANTI_MASSIMI))


def classeviva_control(parameters: dict | None = None, response=None,
                       player=None) -> str:
    """Legge il registro. Vedi TOOL_DECLARATIONS in main.py."""
    args = parameters or {}
    azione = _senza_accenti(str(args.get("action", "") or "")).strip()
    materia = str(args.get("materia", "") or "").strip()

    if player is not None:
        try:
            player.write_log(f"[ClasseViva] {azione} {materia}".rstrip())
        except Exception:
            pass

    if not is_linked():
        return _spiega_mancanza()

    try:
        if azione in ("voti", "grades", "ultimi_voti", ""):
            return elenco_voti(_tutti_i_voti(), materia, args.get("periodo"), _quanti(args))

        if azione in ("medie", "media", "averages", "average"):
            return elenco_medie(_tutti_i_voti(), materia, args.get("periodo"))

        if azione in ("compiti", "homework", "verifiche", "tests", "agenda"):
            tipo = {"homework": "compiti", "tests": "verifiche"}.get(azione, azione)
            giorni = args.get("giorni")
            if tipo == "verifiche" and giorni in (None, ""):
                # Le verifiche si segnano con anticipo: una settimana
                # sola ne farebbe perdere la meta'.
                giorni = 21
            inizio, fine = _intervallo(args.get("dal"), args.get("al"), giorni)
            eventi, avviso = agenda_e_compiti(inizio, fine)
            return elenco_agenda(eventi, inizio, fine, tipo, materia, avviso)

        if azione in ("stato", "status", "chi"):
            s = _sessione_valida()
            return f"Registro collegato: profilo di {s['nome'] or s['ident']}."

        return (f"Azione «{azione}» non riconosciuta. Quelle possibili: "
                "voti, medie, compiti, verifiche, agenda, stato.")
    except ClasseVivaError as e:
        return str(e)


# ══════════════════════════════════════════════════════════════════════
#  Verifica ambiente (usata da controlla_tutto.py e setup_classeviva.py)
# ══════════════════════════════════════════════════════════════════════

def stato() -> dict[str, Any]:
    """Entra, conta voti e compiti della settimana, e basta."""
    fuori: dict[str, Any] = {"collegato": is_linked(), "accesso": False,
                             "nome": "", "voti": None, "compiti": None, "errore": ""}
    if not is_linked():
        fuori["errore"] = _spiega_mancanza()
        return fuori
    try:
        s = login()
        fuori["accesso"] = True
        fuori["nome"] = s["nome"] or s["ident"]
        fuori["voti"] = len(_tutti_i_voti())
        inizio, fine = _intervallo("", "", GIORNI_PREDEFINITI)
        # Filtrati per data anche qui: il server a volte manda eventi
        # fuori dall'intervallo chiesto, e il conteggio non deve dire un
        # numero diverso da quello che V.O.I.D. poi elenca. Per lo stesso
        # motivo si contano anche quelli della sezione Compiti.
        eventi, _avviso = agenda_e_compiti(inizio, fine)
        fuori["compiti"] = sum(
            1 for e in eventi
            if e.get("evtCode") == CODICE_COMPITI
            and (d := _data(e.get("evtDatetimeBegin"))) is not None and inizio <= d <= fine)
    except ClasseVivaError as e:
        fuori["errore"] = str(e)
    return fuori
