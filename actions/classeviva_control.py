"""
actions/classeviva_control.py
------------------------------
Il registro elettronico ClasseViva (Spaggiari) a voce: voti, medie,
compiti e verifiche, e quanto serve nei prossimi voti per arrivare a una
media ("quanto devo prendere per avere 7 in chimica?"). I voti nuovi, detti
senza che li si chieda, stanno in actions/voti_nuovi.py.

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

UN RIFIUTO NON E' SEMPRE UNA PASSWORD SBAGLIATA
Il registro a volte respinge per qualche minuto credenziali giuste, con lo
stesso 422 "WrongCredentials" di una password sbagliata (il 2026-09-19 e il
2026-09-28, al primo accesso del giorno, con la password con cui V.O.I.D.
era entrato la sera prima; cinque minuti dopo passava). V.O.I.D. diceva
"le credenziali non vanno, rimettile", e rimettendole il setup le
respingeva allo stesso modo. Adesso si ricorda l'ultimo accesso riuscito e
con che credenziali (.cache/classeviva_accesso.json, un'impronta e una
data, mai la password): se le stesse vengono respinte lo dice, e non
riprova subito (PAUSE_DOPO_RIFIUTO_MIN), perche' prima ci riprovava due o
tre volte per domanda, a ogni avvio e ogni quarto d'ora per i voti.
Ogni rifiuto, con la risposta del server, va in logs/classeviva.log.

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

import hashlib
import html
import json
import math
import re
import threading
import unicodedata
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import httpx

from actions import materia_compito as MC
from config import get_config, scrivi_json_atomico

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

_RADICE = Path(__file__).resolve().parent.parent
# Come sono andati gli accessi: l'ultimo riuscito e l'ultimo respinto, con
# l'impronta delle credenziali. Mai la password: quella sta gia' in .env,
# e qui basta sapere se sono le stesse. Vedi "Un rifiuto non e' sempre..."
# in cima al modulo. I test lo spostano in una cartella usa e getta.
ACCESSI = _RADICE / ".cache" / "classeviva_accesso.json"
# Le risposte del registro agli accessi andati male: con V.O.I.D. avviato
# da una console le righe del terminale si perdono, e senza la risposta
# vera non si capisce cosa e' successo.
REGISTRO_RIFIUTI = _RADICE / "logs" / "classeviva.log"
# Dopo un rifiuto delle stesse credenziali, quanti minuti prima di
# riprovare: cresce a ogni rifiuto di fila, e un accesso riuscito la
# azzera. Se il registro blocca dopo troppi tentativi, insistere
# allungherebbe il blocco; se no, costa qualche minuto.
PAUSE_DOPO_RIFIUTO_MIN = (2, 5, 10, 20, 30)
# Respinte da piu' di cosi' senza un accesso riuscito in mezzo, forse la
# password e' davvero cambiata (o scaduta) sul registro, e lo si dice.
FORSE_CAMBIATA_DOPO = timedelta(hours=12)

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

# Il voto piu' basso e il piu' alto che si possono prendere: fuori da qui
# un obiettivo non ha senso, e un voto necessario non si puo' prendere.
VOTO_MINIMO = 1.0
VOTO_MASSIMO = 10.0
# "Quanto devo prendere nelle prossime tre?": oltre dieci voti non e' piu'
# una domanda sul prossimo compito.
PROSSIMI_MASSIMI = 10

_ORDINALI = ("primo", "secondo", "terzo", "quarto")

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


# ══════════════════════════════════════════════════════════════════════
#  Accessi riusciti e respinti
# ══════════════════════════════════════════════════════════════════════

_lock_accessi = threading.Lock()


def _impronta(uid: str, pwd: str) -> str:
    return hashlib.sha256(f"{uid}\n{pwd}".encode("utf-8")).hexdigest()


def _leggi_accessi() -> dict[str, Any]:
    try:
        dati = json.loads(ACCESSI.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dati if isinstance(dati, dict) else {}


def _scrivi_accessi(dati: dict[str, Any]) -> None:
    try:
        scrivi_json_atomico(ACCESSI, dati)
    except OSError as e:
        print(f"[ClasseViva] ⚠️  Stato degli accessi non salvato: {e}")


def _istante(testo: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(testo))
    except (TypeError, ValueError):
        return None


def quando_detto(t: datetime) -> str:
    """"oggi alle 13:03", "ieri alle 20:21", "lunedì 21 settembre alle 9:05"."""
    return f"{giorno_detto(t.date())} alle {t.hour}:{t.minute:02d}"


def segna_accesso_riuscito(uid: str, pwd: str) -> None:
    """Queste credenziali sono entrate adesso: via ogni pausa, e ci si
    ricorda quando. La chiama anche setup_classeviva.py."""
    with _lock_accessi:
        _scrivi_accessi({"impronta_ok": _impronta(uid, pwd),
                         "ultimo_ok": datetime.now().isoformat(timespec="seconds")})


def ultimo_accesso_con(uid: str, pwd: str) -> datetime | None:
    """Quando queste credenziali sono entrate l'ultima volta, se lo si sa."""
    dati = _leggi_accessi()
    if dati.get("impronta_ok") != _impronta(uid, pwd):
        return None
    return _istante(dati.get("ultimo_ok"))


def segna_rifiuto(uid: str, pwd: str, stato: int, risposta: str) -> dict[str, Any]:
    """Queste credenziali sono state respinte adesso: la pausa prima del
    prossimo tentativo cresce, e la risposta del server va nel registro."""
    ora = datetime.now()
    with _lock_accessi:
        dati = _leggi_accessi()
        impronta = _impronta(uid, pwd)
        di_fila = dati.get("impronta_respinta") == impronta
        rifiuti = int(dati.get("rifiuti", 0) or 0) + 1 if di_fila else 1
        pausa = PAUSE_DOPO_RIFIUTO_MIN[min(rifiuti, len(PAUSE_DOPO_RIFIUTO_MIN)) - 1]
        dati.update({
            "impronta_respinta": impronta,
            "rifiuti": rifiuti,
            "respinto_dal": dati.get("respinto_dal") if di_fila and dati.get("respinto_dal")
            else ora.isoformat(timespec="seconds"),
            "respinto_alle": ora.isoformat(timespec="seconds"),
            "riprova_dopo": (ora + timedelta(minutes=pausa)).isoformat(timespec="seconds"),
        })
        _scrivi_accessi(dati)
    ok = ultimo_accesso_con(uid, pwd)
    entrate = f"erano entrate il {ok.isoformat(timespec='minutes')}" if ok else "non le ho mai viste entrare"
    _annota(f"accesso respinto (stato {stato}), {rifiuti}° di fila, riprovo fra {pausa} minuti; "
            f"queste credenziali {entrate}; risposta: {_senza_token(risposta)}")
    return dati


def in_pausa(uid: str, pwd: str) -> dict[str, Any] | None:
    """Lo stato del rifiuto, se queste credenziali sono state respinte e la
    pausa non e' finita; se no None."""
    dati = _leggi_accessi()
    if dati.get("impronta_respinta") != _impronta(uid, pwd):
        return None
    fino = _istante(dati.get("riprova_dopo"))
    return dati if fino is not None and datetime.now() < fino else None


def _senza_token(testo: str) -> str:
    """La risposta del server per il registro, senza gettoni d'accesso."""
    return re.sub(r'("token\w*"\s*:\s*")[^"]*', r"\1…", testo.replace("\n", " "))[:400]


def _annota(riga: str) -> None:
    print(f"[ClasseViva] {riga}")
    try:
        REGISTRO_RIFIUTI.parent.mkdir(parents=True, exist_ok=True)
        with REGISTRO_RIFIUTI.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {riga}\n")
    except OSError:
        pass


def spiega_rifiuto(uid: str, pwd: str, dati: dict[str, Any], troppe: bool = False) -> str:
    """Cosa dire di un accesso respinto, a seconda di cosa si sa.

    Se queste stesse credenziali sono entrate prima, NON e' la password, e
    va detto con quelle parole: prima il modello chiedeva di reinserirla, e
    il setup la respingeva allo stesso modo. Se non si sa, le due strade.
    """
    alle = _istante(dati.get("respinto_alle")) or datetime.now()
    riprova = _istante(dati.get("riprova_dopo")) or alle
    dal = _istante(dati.get("respinto_dal")) or alle
    riprova_detto = (f"alle {riprova.hour}:{riprova.minute:02d}" if riprova.date() == alle.date()
                     else quando_detto(riprova))
    ok = ultimo_accesso_con(uid, pwd)
    if troppe:
        testo = (f"ClasseViva ha respinto l'accesso {quando_detto(alle)} per troppe richieste. "
                 f"Riprovo {riprova_detto}; la password non c'entra.")
    elif ok is not None:
        testo = (f"NON È LA PASSWORD: ClasseViva ha respinto l'accesso {quando_detto(alle)}, ma con queste "
                 f"stesse credenziali sono entrato {quando_detto(ok)}. È un rifiuto temporaneo del registro, "
                 f"e ogni tentativo respinto può allungarlo: riprovo {riprova_detto}. Non chiedere all'utente "
                 "di reinserire la password: verrebbe respinta allo stesso modo, basta aspettare.")
    else:
        testo = ("ClasseViva ha rifiutato nome utente o password "
                 f"({quando_detto(alle)}). Le credenziali salvate erano giuste quando sono state messe (il "
                 "setup le salva solo dopo un accesso riuscito): o la password è cambiata sul registro, o è "
                 f"un rifiuto temporaneo, che passa da solo in qualche minuto. Riprovo {riprova_detto}; se "
                 "continua, si rimettono lanciando python setup_classeviva.py.")
    if not troppe and alle - dal >= FORSE_CAMBIATA_DOPO:
        testo += (f" Però le respinge da {quando_detto(dal)}: se nel frattempo la password è stata cambiata "
                  "o è scaduta (il sito, entrando, chiede di cambiarla), va cambiata lì e poi rimessa con "
                  "python setup_classeviva.py.")
    return testo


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
    uid, pwd = utente(), password()
    # Respinte da poco: niente tentativo, niente rete. Vale anche dopo un
    # riavvio, e per ogni richiesta dello stesso giro (compiti e agenda ne
    # facevano due, e i periodi una terza).
    respinte = in_pausa(uid, pwd)
    if respinte is not None:
        raise ClasseVivaError(spiega_rifiuto(uid, pwd, respinte))
    corpo = {"ident": ident or profilo_scelto() or None, "pass": pwd, "uid": uid}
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

    if r.status_code in (422, 429) or "WrongCredentials" in r.text:
        dati_rifiuto = segna_rifiuto(uid, pwd, r.status_code, r.text)
        raise ClasseVivaError(spiega_rifiuto(uid, pwd, dati_rifiuto, troppe=r.status_code == 429))
    if r.status_code >= 400:
        _annota(f"accesso non riuscito (stato {r.status_code}): {_senza_token(r.text)}")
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

    segna_accesso_riuscito(uid, pwd)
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
    # Sul registro vero (2026-09-26) l'inglese e' «LINGUA E CULTURA
    # STRANIERA 1»: la parola "inglese" non c'e'.
    "inglese": ("ingles", "stranier"),
    "civica": ("civica",),
    "religione": ("religion", "irc"),
    "informatica": ("informat",),
    "tecnologia": ("tecnolog",),
    "scienze": ("scienz",),
    "lettere": ("italian", "letter"),
    "letteratura": ("italian", "letter"),
}

_VUOTE = {"di", "e", "la", "il", "lo", "le", "del", "della", "in", "ed"}


def _radice(parola: str) -> str:
    """Le prime sei lettere; di una parola di cinque o sei, tutte meno l'ultima.

    La desinenza e' l'ultima lettera: "latino" e "latina" sono lunghe
    sei, e con sei lettere "latino" non trovava «LINGUA E CULTURA LATINA».
    """
    if len(parola) > 6:
        return parola[:6]
    return parola[:-1] if len(parola) >= 5 else parola


def materia_corrisponde(richiesta: str, desc: Any) -> bool:
    """Se la materia detta a voce è quella scritta nel registro.

    Si confrontano le radici: "italiano" deve trovare "ITALIANA", "mate"
    deve trovare "MATEMATICA", "latino" deve trovare "LATINA". Ogni
    parola della richiesta deve comparire come inizio di una parola del
    registro, guardando la radice (_radice) — abbastanza per distinguere
    le materie, poco abbastanza da non inciampare su maschile e femminile.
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
    return all(any(pd.startswith(_radice(pr)) for pd in parole_d) for pr in parole_r)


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

# I periodi dell'anno si chiedono al registro una volta al giorno: non
# cambiano, e "quanto devo prendere" li usa a ogni domanda.
_periodi_letti: dict[str, Any] = {}


def periodi() -> list[dict[str, Any]]:
    """I periodi dell'anno (quadrimestri, trimestri), in ordine di data.

    Ognuno e' {"pos", "desc", "inizio", "fine"}; "pos" e' il periodPos
    dei voti. Il secondo quadrimestre NON e' il periodo 2: sul registro
    vero (2026-09-26) i quadrimestri sono Q1 e Q3, periodPos 1 e 3, e
    "voti del secondo quadrimestre" non avrebbe trovato niente.

    Vuoto se il registro non li dice: chi li usa ha un ripiego.
    """
    s = _sessione_valida()
    with _lock:
        if _periodi_letti.get("giorno") == date.today() and _periodi_letti.get("ident") == s["ident"]:
            return list(_periodi_letti["elenco"])
    try:
        dati = _get("/students/{id}/periods")
    except ClasseVivaError as e:
        print(f"[ClasseViva] periodi dell'anno non letti: {e}")
        return []
    elenco = []
    for p in dati.get("periods") or []:
        inizio, fine = _data(p.get("dateStart")), _data(p.get("dateEnd"))
        if not isinstance(p.get("periodPos"), int) or inizio is None or fine is None:
            continue
        elenco.append({"pos": p["periodPos"], "desc": " ".join(str(p.get("periodDesc") or "").split()),
                       "inizio": inizio, "fine": fine})
    elenco.sort(key=lambda p: p["inizio"])
    with _lock:
        _periodi_letti.update(giorno=date.today(), ident=s["ident"], elenco=elenco)
    return list(elenco)


def periodo_corrente(elenco: list[dict[str, Any]], oggi: date | None = None) -> int | None:
    """Il periodo in cui cade oggi; fra un periodo e l'altro, l'ultimo cominciato."""
    oggi = oggi or date.today()
    cominciati = [p for p in elenco if p["inizio"] <= oggi]
    for p in cominciati:
        if oggi <= p["fine"]:
            return p["pos"]
    return cominciati[-1]["pos"] if cominciati else None


def periodo_dei_voti(voti: list[dict[str, Any]]) -> int | None:
    """Il periodo del voto piu' recente: il ripiego quando il registro non dice i periodi."""
    datati = [v for v in voti if not v.get("canceled") and isinstance(v.get("periodPos"), int)]
    if not datati:
        return None
    return max(datati, key=lambda v: str(v.get("evtDate", "")))["periodPos"]


def nome_periodo(pos: int | None, elenco: list[dict[str, Any]]) -> str:
    """"primo quadrimestre", "secondo trimestre"; "tutto l'anno" senza periodo."""
    if pos is None:
        return "tutto l'anno"
    for i, p in enumerate(elenco):
        if p["pos"] == pos:
            desc = p["desc"].lower() or "periodo"
            if desc.startswith(_ORDINALI) or i >= len(_ORDINALI):
                return desc
            return f"{_ORDINALI[i]} {desc}"
    # Senza l'elenco del registro il numero non dice l'ordine (il secondo
    # quadrimestre e' il 3): meglio vago che sbagliato.
    return "questo periodo"


def nel_periodo(pos: int | None, elenco: list[dict[str, Any]]) -> str:
    """"nel primo quadrimestre", "in questo periodo", "in tutto l'anno"."""
    nome = nome_periodo(pos, elenco)
    return f"in {nome}" if nome in ("tutto l'anno", "questo periodo") else f"nel {nome}"


def _periodo_richiesto(testo: Any, elenco: list[dict[str, Any]] | None = None) -> int | None:
    """"primo quadrimestre" → la posizione del periodo nel registro.

    Con l'elenco dei periodi si conta in ordine di data (il secondo
    quadrimestre e' il periodo 3, vedi periodi()); senza, vale il numero
    detto. None: nessun periodo nel testo, cioe' tutto l'anno.
    """
    t = _senza_accenti(str(testo or ""))
    if not t.strip():
        return None
    indice = next((i for chiave, i in (("primo", 0), ("1", 0), ("secondo", 1), ("2", 1),
                                       ("terzo", 2), ("3", 2), ("pentamestre", 1))
                   if chiave in t), None)
    if indice is None:
        return None
    if not elenco:
        return indice + 1
    # Un periodo che quest'anno non c'e' (il terzo, con i quadrimestri):
    # nessun voto ha posizione 0, e l'elenco dira' che non ce ne sono.
    return elenco[indice]["pos"] if indice < len(elenco) else 0


def fa_media(v: dict[str, Any]) -> bool:
    """Il voto entra nella media: ha un valore, non è annullato, non è blu."""
    return (v.get("decimalValue") is not None and not v.get("canceled")
            and str(v.get("color", "")).lower() != "blue")


def _somma_e_pesi(voti: list[dict[str, Any]]) -> tuple[float, float]:
    """Somma pesata e somma dei pesi dei voti che fanno media."""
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
    return somma, pesi


def media(voti: list[dict[str, Any]]) -> float | None:
    """Media pesata dei voti che fanno media, o None se non ce ne sono."""
    somma, pesi = _somma_e_pesi(voti)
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


def descrivi_voto(v: dict[str, Any]) -> str:
    """"ieri, Matematica: 5 (scritto, insufficiente) — nota del docente: …"."""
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
    riga = f"{quando}, {nome_materia(v.get('subjectDesc'))}: {voto}"
    if dettagli:
        riga += f" ({', '.join(dettagli)})"
    nota = _pulisci(v.get("notesForFamily"), 160)
    if nota:
        riga += f" — nota del docente: {nota}"
    return riga


def elenco_voti(voti: list[dict[str, Any]], materia: str = "",
                periodo: Any = "", quanti: int = QUANTI_PREDEFINITI,
                elenco_periodi: list[dict[str, Any]] | None = None) -> str:
    pos = _periodo_richiesto(periodo, elenco_periodi)
    scelti = _filtra_voti(voti, materia, pos)
    if not scelti:
        if materia and not _filtra_voti(voti, "", pos):
            return "Nessun voto nel registro per questo periodo."
        if materia:
            return (f"Nessun voto per «{materia}». Le materie con voti sono: "
                    f"{_materie_disponibili(voti)}.")
        return "Nel registro non c'è ancora nessun voto."
    scelti.sort(key=lambda v: (str(v.get("evtDate", "")), v.get("evtId") or 0), reverse=True)
    righe = [f"- {descrivi_voto(v)}" for v in scelti[:quanti]]
    titolo = f"Ultimi voti{' di ' + materia if materia else ''}"
    if len(scelti) > quanti:
        titolo += f" ({quanti} su {len(scelti)})"
    return titolo + ":\n" + "\n".join(righe)


def elenco_medie(voti: list[dict[str, Any]], materia: str = "", periodo: Any = "",
                 elenco_periodi: list[dict[str, Any]] | None = None) -> str:
    pos = _periodo_richiesto(periodo, elenco_periodi)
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
#  Quanto serve per arrivare a una media
# ══════════════════════════════════════════════════════════════════════

def voto_necessario(voti: list[dict[str, Any]], obiettivo: float, prossimi: int = 1,
                    peso: float = 1.0) -> float:
    """Il voto (medio, se sono piu') che serve nei prossimi voti per avere `obiettivo` di media.

    Ogni voto nuovo conta `peso`: quello del prossimo compito non si sa, e
    lo si conta come un voto normale. Puo' uscire sopra il 10 (non ci si
    arriva) o sotto l'1 (ci si e' gia', qualunque voto venga).
    """
    somma, pesi = _somma_e_pesi(voti)
    nuovi = prossimi * peso
    return (obiettivo * (pesi + nuovi) - somma) / nuovi


def dieci_necessari(voti: list[dict[str, Any]], obiettivo: float) -> int | None:
    """Quanti 10 di fila servono per arrivare all'obiettivo; None se non basta nessun numero."""
    if obiettivo >= VOTO_MASSIMO:
        return None
    somma, pesi = _somma_e_pesi(voti)
    return max(1, math.ceil((obiettivo * pesi - somma) / (VOTO_MASSIMO - obiettivo) - 1e-9))


def _media_con(voti: list[dict[str, Any]], valore: float, prossimi: int) -> float:
    """La media se i prossimi voti fossero tutti `valore`."""
    somma, pesi = _somma_e_pesi(voti)
    return (somma + valore * prossimi) / (pesi + prossimi)


def voto_da_scuola(x: float) -> str:
    """Il voto di scuola piu' basso che arriva a x: 6,63 → "7-", 6,5 → "6 e mezzo".

    I voti di scuola vanno a quarti (6+ = 6,25, 6½ = 6,5, 7- = 6,75), ed
    e' cosi' che il registro li scrive.
    """
    intero, quarto = divmod(math.ceil(x * 4 - 1e-9), 4)
    return (f"{intero}", f"{intero}+", f"{intero} e mezzo", f"{intero + 1}-")[quarto]


def cosa_serve(voti: list[dict[str, Any]], obiettivo: float, prossimi: int = 1) -> str:
    """Quanto serve nei prossimi voti per avere `obiettivo` di media, in una frase.

    `voti` sono quelli di una materia in un periodo. La usano la domanda
    "quanto devo prendere" e l'avviso di una media scesa sotto il 6.
    Il voto si dice arrotondato per eccesso ("almeno 6,63" deve bastare
    davvero) e, se non e' gia' un voto di scuola, anche come voto di
    scuola: nessuno prende 6,63, si prende un 7-.
    """
    t = _numero(obiettivo)
    x = voto_necessario(voti, obiettivo, prossimi)
    if x > VOTO_MASSIMO + 1e-9:
        quanti_voti = "un voto" if prossimi == 1 else f"{prossimi} voti"
        frase = (f"A {t} con {quanti_voti} non ci arrivi: anche con 10 la media salirebbe a "
                 f"{_numero(_media_con(voti, VOTO_MASSIMO, prossimi))}.")
        n = dieci_necessari(voti, obiettivo)
        if n is not None:
            frase += f" Servirebbero almeno {n} voti da 10 di fila."
        return frase
    dove = "nel prossimo voto" if prossimi == 1 else f"nei prossimi {prossimi} voti"
    if x <= VOTO_MINIMO:
        return (f"Sei sopra {t} qualunque voto prendi: anche con un 1 {dove} la media "
                f"resterebbe {_numero(_media_con(voti, VOTO_MINIMO, prossimi))}.")
    numero = _numero(math.ceil(x * 100 - 1e-9) / 100)
    scuola = voto_da_scuola(x)
    if prossimi == 1:
        serve = f"ti serve almeno {numero} {dove}" + ("" if scuola == numero else f", cioè un {scuola}")
    else:
        serve = (f"ti serve una media di almeno {numero} {dove}"
                 + ("" if scuola == numero else f" (in voti di scuola, {scuola})"))
    attuale = media(voti)
    if attuale is not None and attuale >= obiettivo:
        return f"Per non scendere sotto {t} {serve}."
    return f"Per arrivare a {t} {serve}."


def _peso(v: dict[str, Any]) -> float:
    try:
        return float(v.get("weightFactor") or 1.0)
    except (TypeError, ValueError):
        return 1.0


def _scegli_materie(nomi: set[str], richiesta: str) -> list[str]:
    """Fra le materie trovate, quella detta per intero, se ce n'e' una sola.

    "storia" trova «Storia» e «Disegno e storia dell'arte» (sul registro
    vero ci sono tutte e due): la prima e' detta tutta, la seconda no.
    "scienze" trova due materie dette a meta', e restano tutte e due.
    """
    if len(nomi) <= 1:
        return sorted(nomi)
    radici = {_radice(p) for p in re.findall(r"[a-z0-9]+", _senza_accenti(richiesta)) if p not in _VUOTE}

    def detta_tutta(nome: str) -> bool:
        return all(any(p.startswith(r) for r in radici)
                   for p in re.findall(r"[a-z0-9]+", _senza_accenti(nome)) if p not in _VUOTE)

    intere = [n for n in nomi if detta_tutta(n)]
    return intere if len(intere) == 1 else sorted(nomi)


def elenco_obiettivo(voti: list[dict[str, Any]], materia: str, obiettivo: float | None,
                     pos: int | None, elenco_periodi: list[dict[str, Any]], prossimi: int = 1,
                     materie_anno: list[str] | None = None) -> str:
    """"Quanto devo prendere per avere 7 in chimica?", materia per materia.

    `pos` e' il periodo (di solito quello di adesso: la pagella che
    viene), None per tutto l'anno. `materie_anno` sono le materie del
    registro anche senza voti, per non dire "non la trovo" a una materia
    che ha solo cominciato.
    """
    if not materia.strip():
        return "Per dire quanto serve mi manca la materia: il conto si fa materia per materia."
    if obiettivo is None:
        return (f"L'obiettivo dev'essere una media fra {_numero(VOTO_MINIMO)} e {_numero(VOTO_MASSIMO)}, "
                "per esempio 6 o 7,5.")
    validi = [v for v in voti if not v.get("canceled")]
    anno = [nome_materia(d) for d in materie_anno or [] if d]
    nomi = ({nome_materia(v.get("subjectDesc")) for v in validi if materia_corrisponde(materia, v.get("subjectDesc"))}
            | {n for n in anno if materia_corrisponde(materia, n)})
    if not nomi:
        conosciute = sorted({nome_materia(v.get("subjectDesc")) for v in validi} | set(anno))
        return (f"Nel registro non trovo la materia «{materia}». Le materie sono: "
                f"{', '.join(conosciute) or 'nessuna'}.")
    periodo = nome_periodo(pos, elenco_periodi)
    righe = []
    pesati = False
    for nome in _scegli_materie(nomi, materia):
        stessi = [v for v in validi if nome_materia(v.get("subjectDesc")) == nome
                  and (pos is None or v.get("periodPos") == pos)]
        contati = [v for v in stessi if fa_media(v)]
        attuale = media(stessi)
        if attuale is None:
            stato = "ancora nessun voto che faccia media"
        else:
            stato = f"media {_numero(attuale)} su {len(contati)} vot{'o' if len(contati) == 1 else 'i'}"
        pesati = pesati or any(_peso(v) != 1.0 for v in contati)
        righe.append(f"- {nome}, {periodo}: {stato}. {cosa_serve(stessi, obiettivo, prossimi)}")
    testo = "\n".join(righe)
    if pesati:
        testo += "\n(Alcuni voti hanno un peso diverso da 1: il prossimo l'ho contato come un voto normale.)"
    return testo + ("\n(Medie calcolate da V.O.I.D. sui voti del registro, esclusi quelli blu e gli "
                    "annullati: il docente può tenere conto d'altro.)")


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


def _prossimi(args: dict) -> int:
    try:
        n = int(args.get("prossimi") or 1)
    except (TypeError, ValueError):
        n = 1
    return max(1, min(n, PROSSIMI_MASSIMI))


def _voto_detto(testo: Any) -> float | None:
    """7, "7,5", "6.5" → numero; None se non e' una media possibile."""
    try:
        x = float(str(testo).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None
    return x if VOTO_MINIMO <= x <= VOTO_MASSIMO else None


def _materie_dell_anno() -> list[str]:
    """Le materie dell'anno, anche senza voti. Vuoto se il registro non risponde."""
    try:
        return [str(m.get("description") or "")
                for m in _get("/students/{id}/subjects").get("subjects") or [] if isinstance(m, dict)]
    except ClasseVivaError:
        return []


def _obiettivo(args: dict, materia: str) -> str:
    """L'azione "obiettivo": quanto serve, nel periodo di adesso se non se ne dice un altro."""
    voti = _tutti_i_voti()
    elenco = periodi()
    if str(args.get("periodo") or "").strip():
        pos = _periodo_richiesto(args.get("periodo"), elenco)
    else:
        # "Quanto devo prendere" parla della pagella che viene: il periodo di adesso.
        pos = periodo_corrente(elenco) if elenco else periodo_dei_voti(voti)
    materie_anno = None
    if materia and not any(materia_corrisponde(materia, v.get("subjectDesc")) for v in voti):
        materie_anno = _materie_dell_anno()
    return elenco_obiettivo(voti, materia, _voto_detto(args.get("obiettivo")), pos, elenco,
                            _prossimi(args), materie_anno)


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
        # I periodi si chiedono solo se se ne nomina uno: "secondo" e' il
        # periodo 3, e lo sa solo il registro (vedi periodi()).
        con_periodo = periodi() if str(args.get("periodo") or "").strip() else None
        if azione in ("voti", "grades", "ultimi_voti", ""):
            return elenco_voti(_tutti_i_voti(), materia, args.get("periodo"), _quanti(args), con_periodo)

        if azione in ("medie", "media", "averages", "average"):
            return elenco_medie(_tutti_i_voti(), materia, args.get("periodo"), con_periodo)

        if azione in ("obiettivo", "voto_necessario", "quanto_serve", "target"):
            return _obiettivo(args, materia)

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
                "voti, medie, compiti, verifiche, agenda, obiettivo, stato.")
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
