"""
actions/gmail_control.py
-------------------------
La posta di Gmail a voce: leggere, cercare, inviare, archiviare.

PERCHE' IMAP E NON L'API UFFICIALE DI GOOGLE
L'API di Gmail e' la strada "giusta" sulla carta, ma qui costerebbe molto
piu' di quanto renda. Chiede un progetto su Google Cloud, la Gmail API da
abilitare, una schermata di consenso da compilare e un Client ID OAuth da
scaricare. E c'e' una trappola che si scopre solo dopo: finche'
l'applicazione resta in stato "Testing" — che e' lo stato di ogni
progetto appena creato — Google fa scadere il token di rinnovo dopo sette
giorni. V.O.I.D. si scollegherebbe da solo una volta a settimana, senza
che nessuno abbia toccato niente, e la cosa si presenta come "la posta
non funziona piu'" invece che come "il token e' scaduto".

IMAP e SMTP con una password per le app fanno le stesse cose — leggere,
cercare, inviare, archiviare — con mezz'ora di configurazione in meno e
senza scadenze. Stanno nella libreria standard di Python, quindi non
aggiungono nemmeno una dipendenza.

IL PREZZO, DETTO CHIARO
Una password per le app non e' una password limitata alla posta: apre
tutta la casella, e vale finche' non la si revoca. Sta in
config/api_keys.json, che e' escluso da git come la chiave di Gemini.
Chi legge quel file puo' leggere e mandare mail a nome dell'utente.

LA RICERCA PARLA LA LINGUA DI GMAIL
Gmail espone via IMAP un'estensione (X-GM-RAW) che accetta la stessa
sintassi della casella di ricerca: "from:amazon is:unread", "ha:
allegato", "dopo:2026/09/01". Non c'e' modo di ricostruirla con i
comandi IMAP standard — quelli conoscono solo "da", "oggetto", "prima
di" — quindi si usa quella e si ripiega su SEARCH quando manca.

STATO DELLE MAIL: SI CAMBIA SOLO SE RICHIESTO
Leggere un messaggio NON lo segna come letto: si scarica con BODY.PEEK,
che per definizione non tocca i flag. La differenza conta perche' questa
casella e' quella vera dell'utente: se V.O.I.D. desse un'occhiata a una
mail di nascosto, quella comparirebbe come letta sul telefono e nessuno
capirebbe perche'. Chi vuole il contrario lo chiede, e c'e' 'mark_read'.
"""

from __future__ import annotations

import email
import html
import imaplib
import re
import smtplib
import ssl
import threading
from email.header import decode_header, make_header
from email.message import EmailMessage, Message
from email.utils import getaddresses, parsedate_to_datetime
from typing import Any

from config import get_config

# ── Dove sta tutto ────────────────────────────────────────────────────
IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465

# Un comando che non torna non deve tenere in ostaggio il pool dei thread
# degli strumenti: e' la stessa ragione di TIMEOUT_COMANDI_S in main.py.
TIMEOUT = 30

# I nomi delle cartelle di Gmail cambiano con la lingua dell'account:
# "[Gmail]/All Mail" per un account in inglese, "[Gmail]/Tutti i
# messaggi" per uno in italiano. Scriverli fissi funzionerebbe su meta'
# delle caselle; si cercano invece per contrassegno speciale (RFC 6154),
# che Gmail mette su tutte quante. Il nome inglese resta come ripiego.
FLAG_TUTTI = "\\All"
FLAG_CESTINO = "\\Trash"
RIPIEGO_TUTTI = "[Gmail]/All Mail"
RIPIEGO_CESTINO = "[Gmail]/Trash"

# Quanto corpo di una mail ha senso leggere ad alta voce. Oltre, si
# ascolta una newsletter per due minuti.
CARATTERI_CORPO = 900
# Quante mail elencare quando non lo si chiede.
QUANTE_PREDEFINITE = 5
QUANTE_MASSIME = 20


class GmailError(RuntimeError):
    """Errore con un messaggio già comprensibile all'utente."""


# ══════════════════════════════════════════════════════════════════════
#  Credenziali
# ══════════════════════════════════════════════════════════════════════

def indirizzo() -> str:
    """L'indirizzo Gmail collegato, o stringa vuota."""
    return str(get_config().get("gmail_address", "") or "").strip()


def password() -> str:
    """La password per le app, senza gli spazi che Google ci mette dentro.

    Google la mostra come quattro gruppi di quattro lettere ("abcd efgh
    ijkl mnop"), e chi la incolla la copia com'e'. IMAP vuole le sedici
    lettere attaccate, e incollarla con gli spazi da' un errore di
    autenticazione che sembra una password sbagliata.
    """
    grezza = str(get_config().get("gmail_app_password", "") or "")
    return grezza.replace(" ", "").strip()


def is_linked() -> bool:
    """Collegamento completo: ci sono sia l'indirizzo sia la password."""
    return bool(indirizzo() and password())


def _spiega_mancanza() -> str:
    """Cosa manca perche' la posta funzioni, detto in modo utile."""
    if not indirizzo() and not password():
        return ("La posta non è collegata: mancano l'indirizzo e la "
                "password per le app in config/api_keys.json. Si collega "
                "una volta sola, lanciando: python setup_gmail.py")
    if not indirizzo():
        return ("Manca l'indirizzo Gmail in config/api_keys.json "
                "(voce \"gmail_address\"): la password c'è, ma non so "
                "quale casella aprire.")
    return ("Manca la password per le app in config/api_keys.json "
            "(voce \"gmail_app_password\"). Non è la password normale "
            "dell'account: si genera su myaccount.google.com → Sicurezza "
            "→ Password per le app, e serve la verifica in due passaggi "
            "attiva. Lanciando python setup_gmail.py viene spiegato.")


def _errore_autenticazione() -> GmailError:
    return GmailError(
        "Gmail ha rifiutato l'accesso. Le cause sono due, quasi sempre: "
        "la password in config/api_keys.json non è una password per le "
        "app (dev'essere quella da 16 lettere generata su "
        "myaccount.google.com → Sicurezza), oppure è stata revocata. "
        "Se ne genera una nuova, va rimessa lì."
    )


def _errore_rete(e: Exception) -> GmailError:
    return GmailError(
        f"Gmail non risponde: {type(e).__name__}. Controlla che il "
        f"computer sia in rete."
    )


# ══════════════════════════════════════════════════════════════════════
#  Collegamento
# ══════════════════════════════════════════════════════════════════════

def _apri(readonly: bool = True) -> imaplib.IMAP4_SSL:
    """Apre la casella e ci si mette dentro sulla posta in arrivo.

    `readonly=False` serve per le azioni che cambiano qualcosa (archiviare,
    segnare come letto, cestinare). IMAP permette di aprire una casella in
    sola lettura, e in quel caso ogni STORE risponde di no: aprirla
    scrivibile solo quando serve è più onesto che aprirla scrivibile
    sempre.
    """
    try:
        m = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, timeout=TIMEOUT)
    except (OSError, ssl.SSLError) as e:
        raise _errore_rete(e) from e
    try:
        m.login(indirizzo(), password())
    except imaplib.IMAP4.error as e:
        try:
            m.logout()
        except Exception:
            pass
        raise _errore_autenticazione() from e
    except (OSError, ssl.SSLError) as e:
        raise _errore_rete(e) from e
    try:
        m.select("INBOX", readonly=readonly)
    except imaplib.IMAP4.error as e:
        raise GmailError(f"Non riesco ad aprire la posta in arrivo: {e}") from e
    return m


def _chiudi(m: imaplib.IMAP4_SSL) -> None:
    """Chiude senza far fallire l'azione se la chiusura va storta."""
    try:
        m.close()
    except Exception:
        pass
    try:
        m.logout()
    except Exception:
        pass


def _uid(m: imaplib.IMAP4_SSL, comando: str, *args: Any) -> tuple[str, list[Any]]:
    """Chiama UID passandogli gli argomenti come li vuole IMAP.

    imaplib accetta None — per saltare un argomento — e bytes, che è la
    forma in cui arrivano gli identificativi da SEARCH. I suoi tipi
    dichiarati però parlano solo di str: passando di qui l'inconveniente
    resta in un punto solo invece che sparso per tutto il file.
    """
    return m.uid(comando, *args)


def _errore_comando(e: Exception, cosa: str) -> GmailError:
    """Traduce il rifiuto di Gmail in una frase che si capisce."""
    testo = str(e)
    if "AUTHENTICATIONFAILED" in testo or "Invalid credentials" in testo:
        return _errore_autenticazione()
    if "No such message" in testo or "Invalid messageset" in testo:
        return GmailError("Quella mail non c'è più: sarà stata spostata o "
                          "cancellata da un altro dispositivo.")
    return GmailError(f"Gmail non ha accettato di {cosa}: {testo}")


# ══════════════════════════════════════════════════════════════════════
#  Lettura dei pezzi di mail
# ══════════════════════════════════════════════════════════════════════

def _intestazione(valore: Any) -> str:
    """Decodifica un'intestazione MIME in testo leggibile.

    Un oggetto con accenti o emoji arriva codificato ("=?UTF-8?Q?Caff=C3=
    A8?="): senza decodifica, V.O.I.D. leggerebbe quella roba ad alta voce.
    """
    if not valore:
        return ""
    try:
        return str(make_header(decode_header(str(valore)))).strip()
    except Exception:
        return str(valore).strip()


def _data_leggibile(valore: Any) -> str:
    """Data dell'intestazione nel formato che si legge a voce."""
    if not valore:
        return ""
    try:
        quando = parsedate_to_datetime(str(valore))
        if quando.tzinfo is not None:
            quando = quando.astimezone()
        return quando.strftime("%d/%m/%Y %H:%M")
    except Exception:
        return str(valore)


def _bytes_della_risposta(dati: Any) -> bytes:
    """Estrae il contenuto vero da una risposta FETCH di imaplib.

    imaplib incapsula ogni risposta in una tupla il cui secondo elemento
    sono i byte richiesti; gli altri elementi sono la riga di stato. Cercare
    la tupla invece di prendere il primo elemento evita di pescare i byte
    del protocollo al posto del messaggio.
    """
    for pezzo in dati or []:
        if (isinstance(pezzo, tuple) and len(pezzo) >= 2
                and isinstance(pezzo[1], (bytes, bytearray))):
            return bytes(pezzo[1])
    return b""


def _decodifica_parte(parte: Message) -> str:
    """Il testo di una parte MIME, nel suo charset dichiarato."""
    grezzo: bytes | None
    try:
        caricato = parte.get_payload(decode=True)
    except Exception:
        caricato = None
    # Non ci si fida del tipo dichiarato: get_payload(decode=True) di
    # solito restituisce bytes, ma su una parte malformata può
    # restituire altro. Il controllo è quello che rende sicuro il
    # .decode() qui sotto.
    grezzo = bytes(caricato) if isinstance(caricato, (bytes, bytearray)) else None
    if grezzo is None:
        valore = parte.get_payload()
        return valore if isinstance(valore, str) else ""
    charset = parte.get_content_charset() or "utf-8"
    try:
        return grezzo.decode(charset, errors="replace")
    except (LookupError, UnicodeDecodeError):
        return grezzo.decode("utf-8", errors="replace")


def _da_html(testo: str) -> str:
    """Testo leggibile da una mail scritta in HTML.

    Non serve un parser vero — qui non si deve conservare nulla, solo
    togliere di mezzo il markup perché venga letto ad alta voce. I tag
    diventano spazi e non stringhe vuote, altrimenti "Ciao<b>Alberto</b>"
    suonerebbe "CiaoAlberto".
    """
    testo = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", testo)
    testo = re.sub(r"(?i)<br\s*/?>", "\n", testo)
    testo = re.sub(r"(?i)</(p|div|tr|li|h[1-6])>", "\n", testo)
    testo = re.sub(r"<[^>]+>", " ", testo)
    return html.unescape(testo)


def _corpo(msg: Message) -> str:
    """Il corpo della mail, preferendo la versione in testo semplice.

    Le mail moderne arrivano in due versioni, testo e HTML. Si prende
    quella in testo: è già fatta per essere letta, mentre dall'HTML
    restano comunque briciole di impaginazione. L'HTML si usa solo se
    l'altra non c'è.
    """
    if msg.is_multipart():
        for parte in msg.walk():
            disposizione = str(parte.get("Content-Disposition") or "")
            if parte.get_content_type() == "text/plain" and "attachment" not in disposizione:
                return _decodifica_parte(parte)
        for parte in msg.walk():
            if parte.get_content_type() == "text/html":
                return _da_html(_decodifica_parte(parte))
        return ""
    if msg.get_content_type() == "text/html":
        return _da_html(_decodifica_parte(msg))
    return _decodifica_parte(msg)


def _pulisci(testo: str) -> str:
    """Righe vuote in eccesso e spazi doppi via: si legge molto meglio."""
    testo = testo.replace("\r\n", "\n").replace("\r", "\n")
    righe = [r.strip() for r in testo.split("\n")]
    fuori: list[str] = []
    for riga in righe:
        if riga or (fuori and fuori[-1]):
            fuori.append(riga)
    return "\n".join(fuori).strip()


def _allegati(msg: Message) -> list[str]:
    """I nomi degli allegati, da dire all'utente: sono invisibili a voce."""
    nomi: list[str] = []
    for parte in msg.walk():
        if str(parte.get("Content-Disposition") or "").startswith("attachment"):
            nome = _intestazione(parte.get_filename())
            if nome:
                nomi.append(nome)
    return nomi


def _mittente(valore: str) -> str:
    """Da "Amazon.it <auto@amazon.it>" a "Amazon.it"."""
    indirizzi = getaddresses([valore])
    if indirizzi:
        nome, via = indirizzi[0]
        if nome:
            return nome
        return via
    return valore


# ══════════════════════════════════════════════════════════════════════
#  Cartelle speciali
# ══════════════════════════════════════════════════════════════════════

def _cartella_per_flag(m: imaplib.IMAP4_SSL, flag: str, ripiego: str) -> str:
    """Trova "Tutti i messaggi" e "Cestino" qualunque sia la lingua.

    Il nome di queste cartelle dipende dalla lingua dell'account, quindi
    scriverlo fisso significa funzionare su alcune caselle e non su
    altre. Il contrassegno speciale invece c'è sempre.
    """
    try:
        _tipo, dati = m.list()
    except Exception:
        return ripiego
    for riga in dati or []:
        testo = (riga.decode("utf-8", "replace")
                 if isinstance(riga, (bytes, bytearray)) else str(riga))
        contrassegni = re.search(r"\(([^)]*)\)", testo)
        nome = re.search(r'"([^"]*)"\s*$', testo)
        if nome and contrassegni and flag in contrassegni.group(1):
            return nome.group(1)
    return ripiego


# ══════════════════════════════════════════════════════════════════════
#  Elenchi e ricerca
# ══════════════════════════════════════════════════════════════════════

def _uids(m: imaplib.IMAP4_SSL, criterio: str) -> list[bytes]:
    """Gli identificativi che soddisfano un criterio, dal più recente.

    IMAP risponde in ordine di arrivo, quindi si rovescia: l'utente chiede
    "le ultime", e le ultime sono in fondo.
    """
    try:
        _tipo, dati = _uid(m, "search", None, criterio)
    except imaplib.IMAP4.error as e:
        raise _errore_comando(e, "cercare") from e
    if not dati or not dati[0]:
        return []
    return list(reversed(dati[0].split()))


def _uids_per_query(m: imaplib.IMAP4_SSL, query: str) -> list[bytes]:
    """Cerca con la sintassi di Gmail, con ripiego su quella di IMAP.

    X-GM-RAW è un'estensione di Gmail: un server IMAP qualsiasi non la
    conosce. Qui il server è sempre Gmail, ma il ripiego evita che una
    casella Workspace con restrizioni trasformi la ricerca in un errore
    illeggibile.
    """
    for criterio in (_criterio_gmail(query), criterio_imap(query)):
        if criterio is None:
            continue
        try:
            uids = _uids(m, criterio)
        except GmailError:
            continue
        return uids
    return []


def _senza_controlli(testo: str) -> str:
    """Toglie i caratteri di controllo da un testo che finisce in un comando.

    imaplib rifiuta un comando contenente NUL, CR o LF sollevando
    ValueError: una ricerca con dentro un a capo — che il riconoscimento
    vocale può benissimo produrre — farebbe fallire la chiamata con un
    errore di Python invece che con una risposta comprensibile. Vale
    anche per l'oggetto di una mail: un a capo lì dentro è il modo
    classico di infilare intestazioni che l'utente non ha scritto.
    """
    return re.sub(r"[\x00-\x1f\x7f]", " ", testo)


def _fra_virgolette(testo: str) -> str:
    """Mette una stringa fra virgolette IMAP, con gli escape che servono.

    IMAP è un protocollo a testo: una virgoletta non protetta dentro il
    criterio di ricerca chiude la stringa prima del tempo, e Gmail
    risponde con un errore di sintassi. Un backslash fa la stessa cosa.
    """
    testo = _senza_controlli(testo)
    return '"' + testo.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _criterio_gmail(query: str) -> str | None:
    """La query dell'utente passata a Gmail così com'è."""
    q = query.strip()
    if not q:
        return None
    return "X-GM-RAW " + _fra_virgolette(q)


def criterio_imap(query: str) -> str | None:
    """Ripiego: cerca la stringa nel mittente o nell'oggetto.

    Non è la stessa cosa — la sintassi di Gmail sa dire "non letti con
    allegato", questa no — ma è meglio di un errore.
    """
    q = query.strip()
    if not q:
        return None
    return f"(OR FROM {_fra_virgolette(q)} SUBJECT {_fra_virgolette(q)})"


def _intestazioni(m: imaplib.IMAP4_SSL, uid: bytes) -> dict[str, str]:
    """Mittente, oggetto e data di una mail, senza scaricarla tutta.

    BODY.PEEK[...] e non BODY[...]: il primo non segna la mail come letta.
    """
    try:
        _tipo, dati = _uid(m, "fetch", uid,
                            "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
    except imaplib.IMAP4.error as e:
        raise _errore_comando(e, "leggere le intestazioni") from e
    msg = email.message_from_bytes(_bytes_della_risposta(dati))
    return {
        "da": _intestazione(msg.get("From")),
        "oggetto": _intestazione(msg.get("Subject")) or "(senza oggetto)",
        "data": _data_leggibile(msg.get("Date")),
    }


def _elenca(m: imaplib.IMAP4_SSL, uids: list[bytes], quante: int) -> tuple[str, list[bytes]]:
    """Righe numerate per l'utente, e gli uid corrispondenti.

    La numerazione è quella che l'utente sente ("la seconda"): il numero
    serve al modello per tornare sulla stessa mail subito dopo, e gli uid
    restano qui per non doverli far maneggiare a lui.
    """
    if not uids:
        return "", []
    quante = max(1, min(quante, QUANTE_MASSIME))
    scelti = uids[:quante]
    righe: list[str] = []
    for posizione, uid in enumerate(scelti, start=1):
        info = _intestazioni(m, uid)
        righe.append(f"{posizione}. {_mittente(info['da'])} — "
                     f"{info['oggetto']} ({info['data']})")
    return "\n".join(righe), scelti


# ══════════════════════════════════════════════════════════════════════
#  L'ultimo elenco, per "leggimi la seconda"
# ══════════════════════════════════════════════════════════════════════
#
# Quando V.O.I.D. elenca delle mail e poi l'utente dice "leggimi la
# seconda", la seconda di cosa? Serve ricordare l'ultimo elenco mostrato,
# esattamente come fa un client di posta. Vive qui e non nella sessione
# perché il modello vede solo testo: i numeri che ha davanti sono questi.

_ULTIMO_ELENCO: list[bytes] = []
_ULTIMO_TITOLO: str = ""
_LUCCCHETTO = threading.Lock()


def _ricorda(uids: list[bytes], titolo: str) -> None:
    with _LUCCCHETTO:
        global _ULTIMO_ELENCO, _ULTIMO_TITOLO
        _ULTIMO_ELENCO = list(uids)
        _ULTIMO_TITOLO = titolo


def _ultimo_elenco() -> tuple[list[bytes], str]:
    with _LUCCCHETTO:
        return list(_ULTIMO_ELENCO), _ULTIMO_TITOLO


def _dimentica() -> None:
    """Usato dai test: senza, una suite sporcherebbe la successiva."""
    with _LUCCCHETTO:
        global _ULTIMO_ELENCO, _ULTIMO_TITOLO
        _ULTIMO_ELENCO = []
        _ULTIMO_TITOLO = ""


# ══════════════════════════════════════════════════════════════════════
#  Azioni
# ══════════════════════════════════════════════════════════════════════

def _conta(m: imaplib.IMAP4_SSL) -> str:
    """Quanti non letti e quanti in arrivo."""
    try:
        _t, non_letti = _uid(m, "search", None, "UNSEEN")
        _t, tutti = _uid(m, "search", None, "ALL")
    except imaplib.IMAP4.error as e:
        raise _errore_comando(e, "contare le mail") from e
    quanti_non_letti = len(non_letti[0].split()) if non_letti and non_letti[0] else 0
    quanti = len(tutti[0].split()) if tutti and tutti[0] else 0
    if quanti_non_letti:
        return (f"Hai {quanti_non_letti} mail non lette su {quanti} in "
                f"arrivo.")
    return f"Nessuna mail non letta: in arrivo ce ne sono {quanti}."


def _elenca_azione(m: imaplib.IMAP4_SSL, criterio: str, titolo: str,
                   quante: int) -> str:
    uids = _uids(m, criterio)
    if not uids:
        _ricorda([], titolo)
        return f"Niente da mostrare: {titolo.lower()}."
    righe, scelti = _elenca(m, uids, quante)
    _ricorda(scelti, titolo)
    totale = len(uids)
    # La chiusura c'è sempre, anche quando l'elenco è completo: è quella
    # che dice all'utente che i numeri si possono usare. Senza, dopo un
    # elenco di quattro righe non si sa che si può chiedere "la seconda".
    if totale > len(scelti):
        coda = (f"\n\n(Sono {totale} in tutto, e queste sono le più "
                f"recenti. Dimmi il numero di quella da leggere, o "
                f"\"elencale tutte\".)")
    else:
        coda = "\n\n(Dimmi il numero di quella da leggere.)"
    return f"{titolo}:\n{righe}{coda}"


def _leggi(m: imaplib.IMAP4_SSL, uid: bytes, segna_letto: bool) -> str:
    """Il testo di una mail, pronto da leggere ad alta voce."""
    try:
        _tipo, dati = _uid(m, "fetch", uid, "(BODY.PEEK[])")
    except imaplib.IMAP4.error as e:
        raise _errore_comando(e, "leggere la mail") from e
    grezzo = _bytes_della_risposta(dati)
    if not grezzo:
        raise GmailError("Questa mail risulta vuota.")
    msg = email.message_from_bytes(grezzo)

    corpo = _pulisci(_corpo(msg))
    tagliato = ""
    if len(corpo) > CARATTERI_CORPO:
        corpo = corpo[:CARATTERI_CORPO].rsplit(" ", 1)[0]
        tagliato = ("\n\n(È più lunga: mi sono fermato qui. Dimmi "
                    "\"continua\" e vado avanti.)")
    if not corpo:
        corpo = ("(Questa mail non ha testo: è solo un allegato o "
                 "un'immagine.)")

    pezzi = [f"Da: {_mittente(_intestazione(msg.get('From')))}",
             f"Oggetto: {_intestazione(msg.get('Subject')) or '(senza oggetto)'}",
             f"Data: {_data_leggibile(msg.get('Date'))}"]
    allegati = _allegati(msg)
    if allegati:
        pezzi.append("Allegati: " + ", ".join(allegati))
    pezzi.append("")
    pezzi.append(corpo)

    if segna_letto:
        try:
            _uid(m, "store", uid, "+FLAGS", "(\\Seen)")
        except imaplib.IMAP4.error:
            # Non è un buon motivo per non consegnare il testo: la mail
            # è già scaricata, e dirlo sarebbe solo rumore.
            pass
    return "\n".join(pezzi) + tagliato


def _cerca(m: imaplib.IMAP4_SSL, query: str) -> str:
    if not query.strip():
        raise GmailError("Serve una parola da cercare.")
    uids = _uids_per_query(m, query)
    if not uids:
        _ricorda([], f'Risultati per «{query}»')
        return (f"Nessuna mail per «{query}». La ricerca di Gmail accetta "
                f"frasi come \"da:amazon\", \"oggetto:fattura\", \"dopo:"
                f"2026/01/01\": se all'inizio cercavo una frase intera, "
                f"provo con le parole chiave.")
    righe, scelti = _elenca(m, uids, QUANTE_PREDEFINITE)
    _ricorda(scelti, f'Risultati per «{query}»')
    # Il verbo va accordato: "Trovate 1 mail" si sente subito che è
    # scritto da un programma.
    apertura = (f"Trovata 1 mail per «{query}»" if len(uids) == 1
                else f"Trovate {len(uids)} mail per «{query}»")
    return (f"{apertura}:\n{righe}\n\n"
            f"Dimmi il numero di quella da leggere.")


def _scegli(uid_o_indice: str, indice: str) -> bytes:
    """Dall'indice che l'utente ha davanti all'uid vero.

    Se l'elenco in memoria è vuoto (perché si è appena avviata la
    sessione, o perché l'utente ha detto "leggi la seconda" senza che
    nulla sia stato elencato) non si inventa niente: si dice che non c'è
    un elenco su cui contare.
    """
    elenco, titolo = _ultimo_elenco()
    if not elenco:
        raise GmailError(
            "Non c'è un elenco recente su cui contare: prima dimmi di "
            "elencare le mail (\"che mail ho?\" oppure una ricerca), così "
            "so quali numeri ho davanti."
        )
    try:
        posizione = int(indice or uid_o_indice)
    except (TypeError, ValueError):
        raise GmailError("Serve il numero della mail nell'elenco, non "
                         "un'altra cosa.") from None
    if not 1 <= posizione <= len(elenco):
        raise GmailError(
            f"L'elenco che hai davanti ha {len(elenco)} mail: il numero "
            f"{posizione} non c'è. {titolo}."
        )
    return elenco[posizione - 1]


def _cambia_flag(m: imaplib.IMAP4_SSL, uid: bytes, segno: str, flag: str) -> None:
    try:
        _uid(m, "store", uid, segno, f"({flag})")
    except imaplib.IMAP4.error as e:
        raise _errore_comando(e, "cambiare lo stato della mail") from e


def _archivia(m: imaplib.IMAP4_SSL, uid: bytes) -> str:
    """Toglie dalla posta in arrivo senza cancellare niente.

    È l'archiviazione di Gmail: la mail perde l'etichetta "In arrivo" e
    resta in "Tutti i messaggi". Si fa togliendo l'etichetta, che è
    esattamente quello che fa il pulsante nell'interfaccia — copiarla
    altrove e cancellarla qui sarebbe la stessa cosa fatta in due passi,
    con in mezzo il rischio che il secondo non riesca.
    """
    try:
        _uid(m, "store", uid, "-X-GM-LABELS", "(\\Inbox)")
        return "Archiviata: resta in «Tutti i messaggi», fuori dalla posta in arrivo."
    except imaplib.IMAP4.error:
        # Se l'estensione delle etichette non c'è, si fa la strada lunga.
        tutti = _cartella_per_flag(m, FLAG_TUTTI, RIPIEGO_TUTTI)
        try:
            _uid(m, "copy", uid, _fra_virgolette(tutti))
            _cambia_flag(m, uid, "+FLAGS", "\\Deleted")
            m.expunge()
            return f"Archiviata in «{tutti}»."
        except imaplib.IMAP4.error as e:
            raise _errore_comando(e, "archiviare la mail") from e


def _cestina(m: imaplib.IMAP4_SSL, uid: bytes) -> str:
    """Nel cestino, da cui si può ancora recuperare.

    Non si cancella per davvero: "elimina" a voce non deve poter
    distruggere qualcosa per sempre con una parola fraintesa. Il cestino
    di Gmail si svuota da solo dopo trenta giorni, e nel frattempo si
    torna indietro.
    """
    try:
        _uid(m, "store", uid, "+FLAGS", "(\\Deleted)")
    except imaplib.IMAP4.error as e:
        raise _errore_comando(e, "spostare la mail nel cestino") from e
    # UID EXPUNGE cancella SOLO questa mail. Il semplice EXPUNGE invece
    # cancella tutte quelle segnate come cancellate nella casella, anche
    # quelle che ha segnato qualcun altro — e una parola fraintesa non
    # deve poter portare via più di quello che l'utente ha indicato.
    try:
        _uid(m, "expunge", uid)
    except imaplib.IMAP4.error:
        try:
            m.expunge()
        except imaplib.IMAP4.error:
            pass
    return ("Spostata nel cestino. Resta lì trenta giorni, e si può "
            "recuperare.")


def _etichette(m: imaplib.IMAP4_SSL) -> str:
    try:
        _tipo, dati = m.list()
    except imaplib.IMAP4.error as e:
        raise _errore_comando(e, "elencare le etichette") from e
    nomi: list[str] = []
    for riga in dati or []:
        testo = (riga.decode("utf-8", "replace")
                 if isinstance(riga, (bytes, bytearray)) else str(riga))
        nome = re.search(r'"([^"]*)"\s*$', testo)
        if nome:
            nomi.append(nome.group(1))
    if not nomi:
        return "Non riesco a leggere l'elenco delle etichette."
    return "Etichette:\n" + "\n".join(f"- {n}" for n in nomi)


# ══════════════════════════════════════════════════════════════════════
#  Invio
# ══════════════════════════════════════════════════════════════════════

def _destinatari(grezzo: str) -> list[str]:
    """Gli indirizzi validi contenuti in una stringa, tutti quanti.

    getaddresses e non uno split sulla virgola: "Mario <m@x.it>, Anna
    <a@y.it>" è una stringa sola con dentro due indirizzi.
    """
    fuori = []
    for _nome, via in getaddresses([grezzo]):
        via = via.strip()
        if via and "@" in via:
            fuori.append(via)
    return fuori


def _invia(a: str, oggetto: str, corpo: str, cc: str) -> str:
    """Manda una mail vera. L'unica azione che esce da questo computer."""
    # Prima di qualunque altra cosa: niente a capo dentro indirizzi e
    # oggetto. È il punto in cui si potrebbe infilare un'intestazione
    # che l'utente non ha dettato (un "Bcc:" invisibile, per esempio).
    a, cc, oggetto = _senza_controlli(a), _senza_controlli(cc), _senza_controlli(oggetto)

    destinatari = _destinatari(a)
    if not destinatari:
        raise GmailError("Serve un indirizzo a cui mandarla: quello che "
                         "mi hai dato non ne contiene uno valido.")
    if not (oggetto or "").strip():
        raise GmailError("Serve un oggetto: una mail senza oggetto viene "
                         "spesso cestinata come sospetta.")

    copia = _destinatari(cc)

    msg = EmailMessage()
    msg["From"] = indirizzo()
    msg["To"] = ", ".join(destinatari)
    if copia:
        msg["Cc"] = ", ".join(copia)
    msg["Subject"] = oggetto.strip()
    msg.set_content(corpo or "")

    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=TIMEOUT,
                              context=ssl.create_default_context()) as s:
            s.login(indirizzo(), password())
            s.send_message(msg)
    except smtplib.SMTPAuthenticationError as e:
        # Qui non basta dire che le credenziali sono sbagliate: chi ha
        # appena dettato una mail deve sapere subito, senza doverlo
        # dedurre, che non è partita.
        raise GmailError(f"{_errore_autenticazione()}\n\nLa mail NON è "
                         f"partita: non è stato spedito niente.") from e
    except (smtplib.SMTPException, OSError, ssl.SSLError) as e:
        raise GmailError(
            f"Gmail non ha accettato l'invio: {type(e).__name__}: {e}. "
            f"La mail NON è partita."
        ) from e

    dove = ", ".join(destinatari + copia)
    return f"Inviata a {dove} — oggetto «{oggetto.strip()}»."


# ══════════════════════════════════════════════════════════════════════
#  Ingresso
# ══════════════════════════════════════════════════════════════════════

def _quante(args: dict) -> int:
    try:
        return int(args.get("count") or QUANTE_PREDEFINITE)
    except (TypeError, ValueError):
        return QUANTE_PREDEFINITE


def gmail_control(parameters: dict | None = None, response=None,
                  player=None) -> str:
    """Esegue un'azione sulla posta. Vedi TOOL_DECLARATIONS in main.py."""
    args = parameters or {}
    azione = str(args.get("action", "") or "").strip().lower()
    query = str(args.get("query", "") or "").strip()
    indice = str(args.get("index", "") or "").strip()
    a = str(args.get("to", "") or "").strip()
    oggetto = str(args.get("subject", "") or "").strip()
    corpo = str(args.get("body", "") or "").strip()
    cc = str(args.get("cc", "") or "").strip()
    segna = bool(args.get("mark_read", False))

    if player is not None:
        try:
            player.write_log(f"[Gmail] {azione} {query or indice or a}".rstrip())
        except Exception:
            pass

    if not is_linked():
        return _spiega_mancanza()

    # L'invio non passa dalla posta in arrivo: si fa prima di aprire
    # qualunque connessione IMAP, così non si paga un collegamento che
    # non serve.
    if azione in ("send", "invia", "manda", "scrivi"):
        try:
            return _invia(a, oggetto, corpo, cc)
        except GmailError as e:
            return str(e)

    # Le azioni elencate qui non cambiano niente nella casella: aprirla
    # in sola lettura è un permesso in meno chiesto per niente. "read"
    # ci sta finché non è l'utente a chiedere di segnarla come letta.
    sola_lettura = (azione in ("inbox", "posta", "ultime", "unread",
                               "non_letti", "da_leggere", "search", "cerca",
                               "trova", "count", "conta", "quante", "labels",
                               "etichette", "cartelle", "read", "leggi",
                               "apri", "")
                    and not segna)

    m: imaplib.IMAP4_SSL | None = None
    try:
        m = _apri(readonly=sola_lettura)

        if azione in ("", "inbox", "posta", "ultime"):
            return _elenca_azione(m, "ALL", "Posta in arrivo", _quante(args))

        if azione in ("unread", "non_letti", "da_leggere"):
            return _elenca_azione(m, "UNSEEN", "Mail non lette", _quante(args))

        if azione in ("count", "conta", "quante"):
            return _conta(m)

        if azione in ("search", "cerca", "trova"):
            return _cerca(m, query)

        if azione in ("labels", "etichette", "cartelle"):
            return _etichette(m)

        if azione in ("read", "leggi", "apri"):
            if query and not indice:
                uids = _uids_per_query(m, query)
                if not uids:
                    return f"Nessuna mail per «{query}»."
                _ricorda(uids[:QUANTE_MASSIME], f'Risultati per «{query}»')
                return _leggi(m, uids[0], segna)
            return _leggi(m, _scegli("", indice or query), segna)

        if azione in ("mark_read", "segna_letto", "letto"):
            _cambia_flag(m, _scegli("", indice or query), "+FLAGS", "\\Seen")
            return "Segnata come letta."

        if azione in ("mark_unread", "segna_non_letto", "non_letto"):
            _cambia_flag(m, _scegli("", indice or query), "-FLAGS", "\\Seen")
            return "Segnata come non letta."

        if azione in ("archive", "archivia"):
            return _archivia(m, _scegli("", indice or query))

        if azione in ("trash", "cestina", "elimina", "cancella"):
            return _cestina(m, _scegli("", indice or query))

        return (f"Azione «{azione}» non riconosciuta. Quelle possibili: "
                f"inbox, unread, search, read, send, archive, trash, "
                f"mark_read, mark_unread, count, labels.")

    except GmailError as e:
        return str(e)
    except (OSError, ssl.SSLError, imaplib.IMAP4.error) as e:
        # Una caduta di rete a metà lavoro — che è il guasto più probabile
        # nell'uso vero — non è un GmailError: senza questa riga uscirebbe
        # come eccezione grezza e V.O.I.D. direbbe "il tool è fallito".
        return str(_errore_rete(e))
    finally:
        if m is not None:
            _chiudi(m)


# ══════════════════════════════════════════════════════════════════════
#  Verifica ambiente (usata da controlla_tutto.py)
# ══════════════════════════════════════════════════════════════════════

def stato() -> dict[str, Any]:
    """Riepilogo del collegamento, senza cambiare niente nella casella.

    Serve a controlla_tutto.py: apre la posta, conta e chiude. Non
    scarica corpi, non segna niente, non manda niente.
    """
    fuori: dict[str, Any] = {"collegato": False, "indirizzo": indirizzo(),
                             "errore": "", "non_letti": None, "in_arrivo": None,
                             "imap": False, "smtp": False}
    if not is_linked():
        fuori["errore"] = _spiega_mancanza()
        return fuori
    fuori["collegato"] = True

    m: imaplib.IMAP4_SSL | None = None
    try:
        m = _apri(readonly=True)
        fuori["imap"] = True
        _t, non_letti = _uid(m, "search", None, "UNSEEN")
        _t, tutti = _uid(m, "search", None, "ALL")
        fuori["non_letti"] = (len(non_letti[0].split())
                              if non_letti and non_letti[0] else 0)
        fuori["in_arrivo"] = (len(tutti[0].split())
                              if tutti and tutti[0] else 0)
        # Le cartelle speciali si cercano adesso: se l'account è in
        # italiano e i nomi non si trovano, meglio saperlo qui.
        fuori["cartella_tutti"] = _cartella_per_flag(m, FLAG_TUTTI, RIPIEGO_TUTTI)
    except GmailError as e:
        fuori["errore"] = str(e)
    finally:
        if m is not None:
            _chiudi(m)

    # SMTP: ci si connette e si chiude, senza autenticare per davvero
    # oltre il login. Un invio di prova manderebbe una mail vera.
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=TIMEOUT,
                              context=ssl.create_default_context()) as s:
            s.login(indirizzo(), password())
            fuori["smtp"] = True
    except Exception as e:
        fuori["errore"] = fuori["errore"] or (
            f"L'invio non funziona ({type(e).__name__}): la lettura sì, "
            f"ma non potrei mandare mail.")
    return fuori
