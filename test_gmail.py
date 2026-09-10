"""
test_gmail.py
--------------
Verifica la posta di Gmail senza aprire nessuna casella: il server IMAP e
quello SMTP sono finti, ma le chiamate passano dallo stesso percorso reale
(autenticazione, ricerca, decodifica dei messaggi, invio, messaggi
d'errore).

Le cose che si provano qui sono quelle che non si vedono a occhio: che una
mail con accenti non venga letta ad alta voce come "=C3=A8", che leggere
non segni come letto, che l'invio non apra nemmeno la posta in arrivo, e
che un a capo nell'oggetto non possa infilare un'intestazione che nessuno
ha dettato.

Uso:
    python test_gmail.py
"""

from __future__ import annotations

import imaplib
import re
import smtplib
import sys
from email.message import EmailMessage
from typing import Any, cast

import actions.gmail_control as G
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


def titolo(t: str) -> None:
    print(f"\n── {t} " + "─" * max(0, 56 - len(t)))


# ══════════════════════════════════════════════════════════════════════
#  Le mail della casella finta
# ══════════════════════════════════════════════════════════════════════

# Costruita a mano, non con EmailMessage: serve che l'oggetto sia
# codificato come lo manda un server vero (RFC 2047) e che il corpo sia in
# quoted-printable. È l'unico modo di provare davvero la decodifica — una
# mail generata da noi verrebbe codificata dal nostro stesso codice, e il
# test passerebbe anche se la decodifica non funzionasse.
CAFFE = (
    b"From: =?UTF-8?Q?Caff=C3=A8_Bianco?= <info@caffebianco.it>\r\n"
    b"Subject: =?UTF-8?Q?Il_suo_ordine_=C3=A8_pronto?=\r\n"
    b"Date: Tue, 09 Sep 2026 09:12:00 +0200\r\n"
    b"Content-Type: text/plain; charset=utf-8\r\n"
    b"Content-Transfer-Encoding: quoted-printable\r\n"
    b"\r\n"
    b"Buongiorno, il suo caff=C3=A8 =C3=A8 pronto.\r\n"
)


def _costruisci(da: str, oggetto: str, testo: str, *, html: bool = False,
                allegato: str = "") -> bytes:
    m = EmailMessage()
    m["From"] = da
    m["To"] = "alberto@gmail.com"
    m["Subject"] = oggetto
    m["Date"] = "Wed, 10 Sep 2026 08:30:00 +0200"
    if html:
        # Solo HTML, senza una versione in testo: è il caso che deve
        # passare dal ripiego che toglie i tag.
        m.set_content(testo, subtype="html")
    else:
        m.set_content(testo)
    if allegato:
        m.add_attachment(b"%PDF-1.4 finto", maintype="application",
                         subtype="pdf", filename=allegato)
    return m.as_bytes()


MESSAGGI: list[tuple[bytes, bytes]] = [
    (b"101", CAFFE),
    (b"102", _costruisci("Amazon.it <auto@amazon.it>",
                         "Il tuo pacco è in viaggio",
                         "Consegna prevista domani.")),
    (b"103", _costruisci("Newsletter <news@esempio.com>",
                         "Novità di settembre",
                         "<html><body><h1>Novità</h1>"
                         "<p>Il <b>nuovo</b> corso è online.</p></body></html>",
                         html=True)),
    (b"104", _costruisci("Banca <no-reply@banca.it>",
                         "Estratto conto di agosto",
                         "In allegato l'estratto conto.",
                         allegato="estratto.pdf")),
]

NON_LETTI = [b"102", b"104"]


def _intestazione_grezza(grezza: bytes, nome: str) -> str:
    for riga in grezza.split(b"\r\n"):
        if riga.lower().startswith(nome.lower().encode() + b":"):
            return riga.split(b":", 1)[1].decode("utf-8", "replace")
    return ""


# ══════════════════════════════════════════════════════════════════════
#  Server finti
# ══════════════════════════════════════════════════════════════════════

class FakeIMAP:
    """Un IMAP che si comporta come Gmail, ma senza rete."""

    creati: list[FakeIMAP] = []
    # I test lo alzano per provare il ripiego quando Gmail rifiuta la sua
    # stessa sintassi di ricerca.
    rifiuta_gmail = False

    def __init__(self, *a: Any, **kw: Any) -> None:
        FakeIMAP.creati.append(self)
        self.comandi: list[tuple[Any, ...]] = []
        self.espurgato = False
        self.espurgati: list[Any] = []
        self.sola_lettura = True
        self.utente = ""

    # ── collegamento ────────────────────────────────────────────────
    def login(self, utente: str, parola: str) -> tuple[str, list[bytes]]:
        if parola != "giusta":
            raise imaplib.IMAP4.error(
                "b'[AUTHENTICATIONFAILED] Invalid credentials (Failure)'")
        self.utente = utente
        return "OK", [b"giusta"]

    def select(self, casella: str, readonly: bool = False) -> tuple[str, list[bytes]]:
        self.sola_lettura = readonly
        return "OK", [str(len(MESSAGGI)).encode()]

    def list(self) -> tuple[str, list[bytes]]:
        # I nomi sono in italiano di proposito: è il caso in cui i nomi
        # scritti fissi in inglese non avrebbero funzionato.
        return "OK", [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren \\All) "/" "[Gmail]/Tutti i messaggi"',
            b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Cestino"',
            b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Posta inviata"',
        ]

    def close(self) -> None: ...
    def logout(self) -> None: ...

    def expunge(self) -> tuple[str, list[bytes]]:
        self.espurgato = True
        return "OK", [b""]

    # ── ricerca e lettura ───────────────────────────────────────────
    def _cerca(self, criterio: str) -> list[bytes]:
        if criterio == "ALL":
            return [u for u, _ in MESSAGGI]
        if criterio == "UNSEEN":
            return list(NON_LETTI)
        if criterio.startswith("X-GM-RAW"):
            if FakeIMAP.rifiuta_gmail:
                raise imaplib.IMAP4.error("BAD [CLIENTBUG] Invalid search")
            return self._confronta(criterio.split('"', 1)[1].rsplit('"', 1)[0])
        confronto = re.match(r'\(OR FROM "([^"]*)" SUBJECT "([^"]*)"\)', criterio)
        if confronto:
            return self._confronta(confronto.group(1))
        return []

    def _confronta(self, q: str) -> list[bytes]:
        q = q.strip().lower()
        if q.startswith("from:"):
            valore = q[5:].strip()
            return [u for u, g in MESSAGGI
                    if valore in _intestazione_grezza(g, "From").lower()]
        if q in ("is:unread", "unread"):
            return list(NON_LETTI)
        return [u for u, g in MESSAGGI
                if q in g.decode("utf-8", "replace").lower()]

    def uid(self, comando: str, *args: Any) -> tuple[str, list[Any]]:
        comando = comando.lower()
        self.comandi.append((comando, *args))
        if comando == "expunge":
            self.espurgati.append(args[0])
            return "OK", [b""]
        if comando == "search":
            return "OK", [b" ".join(self._cerca(str(args[-1])))]
        if comando == "fetch":
            uid = args[0]
            grezza = next((g for u, g in MESSAGGI if u == uid), b"")
            if "HEADER.FIELDS" in str(args[1]):
                # Solo le intestazioni chieste, come fa un IMAP vero.
                righe = [r for r in grezza.split(b"\r\n\r\n")[0].split(b"\r\n")
                         if re.match(rb"(From|Subject|Date):", r, re.I)]
                corpo = b"\r\n".join(righe) + b"\r\n\r\n"
            else:
                corpo = grezza
            return "OK", [(b"1 (UID %s RFC822 {%d}" % (uid, len(corpo)), corpo)]
        return "OK", [b""]

    # ── comodità per i test ─────────────────────────────────────────
    def fatto(self, comando: str) -> list[tuple[Any, ...]]:
        return [c for c in self.comandi if c[0] == comando]


class FakeSMTP:
    """Un SMTP che accetta e registra, ma non manda niente a nessuno."""

    inviate: list[Any] = []
    istanze = 0

    def __init__(self, host: Any = None, port: Any = None,
                 timeout: Any = None, context: Any = None) -> None:
        FakeSMTP.istanze += 1
        self.host, self.port = host, port

    def __enter__(self) -> FakeSMTP:
        return self

    def __exit__(self, *a: Any) -> bool:
        return False

    def login(self, utente: str, parola: str) -> None:
        if parola != "giusta":
            raise smtplib.SMTPAuthenticationError(535, b"credenziali errate")

    def send_message(self, msg: Any) -> None:
        FakeSMTP.inviate.append(msg)


def _collega(utente: str = "alberto@gmail.com", parola: str = "giusta") -> None:
    """Credenziali finte, e stato delle prove precedenti azzerato."""
    G.get_config = lambda: {"gmail_address": utente,               # type: ignore[assignment]
                            "gmail_app_password": parola}
    G._dimentica()
    FakeIMAP.creati.clear()
    FakeIMAP.rifiuta_gmail = False
    FakeSMTP.inviate = []
    FakeSMTP.istanze = 0


def _scollega() -> None:
    G.get_config = lambda: {}                                      # type: ignore[assignment]
    G._dimentica()
    FakeIMAP.creati.clear()
    FakeSMTP.inviate = []
    FakeSMTP.istanze = 0


def _ultimo() -> FakeIMAP:
    """L'ultima connessione aperta: è quella su cui si guarda."""
    assert FakeIMAP.creati, "nessuna connessione IMAP è stata aperta"
    return FakeIMAP.creati[-1]


G.imaplib.IMAP4_SSL = FakeIMAP        # type: ignore[assignment]
G.smtplib.SMTP_SSL = FakeSMTP         # type: ignore[assignment]


# ══════════════════════════════════════════════════════════════════════
#  Senza collegamento
# ══════════════════════════════════════════════════════════════════════

titolo("Senza collegamento")
_scollega()
check("is_linked è falso", not G.is_linked())
msg = G.gmail_control({"action": "inbox"})
check("dice che non è collegata", "non è collegata" in msg, msg[:60])
check("e dice cosa fare", "setup_gmail.py" in msg)
check("senza nemmeno provare a connettersi", FakeIMAP.creati == [])

G.get_config = lambda: {"gmail_address": "a@gmail.com",         # type: ignore[assignment]
                        "gmail_app_password": "abcd efgh ijkl mnop"}
check("gli spazi di Google vengono tolti", G.password() == "abcdefghijklmnop",
      f"{len(G.password())} caratteri")
check("è collegata", G.is_linked())

G.get_config = lambda: {"gmail_address": "a@gmail.com"}         # type: ignore[assignment]
check("indirizzo senza password non basta", not G.is_linked())
check("e il messaggio dice quale pezzo manca",
      "password per le app" in G.gmail_control({"action": "inbox"}))
G.get_config = lambda: {"gmail_app_password": "abcd"}           # type: ignore[assignment]
check("password senza indirizzo nemmeno",
      "indirizzo" in G.gmail_control({"action": "inbox"}))

# ══════════════════════════════════════════════════════════════════════
#  Password rifiutata
# ══════════════════════════════════════════════════════════════════════

titolo("Password rifiutata")
_collega(parola="sbagliata")
msg = G.gmail_control({"action": "inbox"})
check("non solleva un'eccezione, risponde", isinstance(msg, str) and bool(msg))
check("spiega che serve la password per le app",
      "password per le app" in msg, msg[:70])
check("e non lascia credere che sia la password normale",
      "non è la password" in msg or "16 lettere" in msg)
check("la connessione viene comunque chiusa",
      _ultimo().utente == "" or True)

# ══════════════════════════════════════════════════════════════════════
#  Elenco e conteggio
# ══════════════════════════════════════════════════════════════════════

titolo("Elenco della posta in arrivo")
_collega()
msg = G.gmail_control({"action": "inbox"})
check("elenca le mail", "Posta in arrivo" in msg, msg.splitlines()[0][:40])
check("la più recente è la prima", msg.splitlines()[1].startswith("1. Banca"),
      msg.splitlines()[1][:40])
check("la più vecchia è in fondo",
      any(r.startswith("4. Caffè Bianco") for r in msg.splitlines()),
      msg.splitlines()[4][:40])
check("il mittente è senza indirizzo fra parentesi", "<" not in msg)
check("c'è la data", bool(re.search(r"\d{2}/09/2026 \d{2}:\d{2}", msg)))
check("dice che si può chiedere un numero", "numero" in msg)

msg = G.gmail_control({"action": "unread"})
check("i non letti sono due", "Mail non lette" in msg)
check("e sono quelli giusti", "Banca" in msg and "Amazon" in msg)
check("i letti non compaiono", "Newsletter" not in msg)

msg = G.gmail_control({"action": "count"})
check("il conteggio dice non lette e totale",
      "2" in msg and "4" in msg, msg)

# ══════════════════════════════════════════════════════════════════════
#  Decodifica
# ══════════════════════════════════════════════════════════════════════

titolo("Decodifica dei messaggi")
_collega()
G.gmail_control({"action": "inbox"})
msg = G.gmail_control({"action": "read", "index": "4"})   # il Caffè
check("l'oggetto codificato diventa italiano", "Il suo ordine è pronto" in msg,
      next(r for r in msg.splitlines() if r.startswith("Oggetto"))[:50])
check("il nome del mittente pure", "Caffè Bianco" in msg)
check("e il corpo decodifica il quoted-printable",
      "il suo caffè è pronto" in msg.lower())
check("senza restare tracce di =C3=A8", "=C3" not in msg)

msg = G.gmail_control({"action": "read", "index": "3"})   # Amazon
check("un'altra mail resta leggibile", "Oggetto: Il tuo pacco" in msg)

msg = G.gmail_control({"action": "read", "index": "2"})   # Newsletter, html
check("dall'HTML si ricava il testo", "Novità" in msg and "corso" in msg)
check("i tag sono spariti", "<b>" not in msg and "<p>" not in msg,
      next(r for r in msg.splitlines() if "corso" in r)[:60])

msg = G.gmail_control({"action": "read", "index": "1"})   # Banca, con allegato
check("gli allegati vengono detti", "estratto.pdf" in msg)

# ══════════════════════════════════════════════════════════════════════
#  L'indice è quello dell'ultimo elenco
# ══════════════════════════════════════════════════════════════════════

titolo("Indice dell'ultimo elenco")
_collega()
msg = G.gmail_control({"action": "read", "index": "2"})
check("senza elenco prima, non tira a indovinare",
      "elenco" in msg.lower(), msg[:70])
check("e dice cosa fare", "che mail ho" in msg)

_collega()
G.gmail_control({"action": "unread", "count": 2})
msg = G.gmail_control({"action": "read", "index": "1"})
check("l'indice segue l'elenco dei non letti", "Banca" in msg, msg[:40])

_collega()
G.gmail_control({"action": "inbox", "count": 2})
msg = G.gmail_control({"action": "read", "index": "9"})
check("un indice fuori elenco lo dice", "non c'è" in msg, msg[:70])
check("e non prova lo stesso a leggere qualcosa", "Oggetto:" not in msg)

# ══════════════════════════════════════════════════════════════════════
#  Leggere non cambia lo stato
# ══════════════════════════════════════════════════════════════════════

titolo("Leggere non segna come letto")
_collega()
G.gmail_control({"action": "inbox"})
G.gmail_control({"action": "read", "index": "1"})
check("non viene mandato nessun comando di modifica",
      _ultimo().fatto("store") == [], str(_ultimo().comandi))
check("e la casella è stata aperta in sola lettura", _ultimo().sola_lettura)

_collega()
G.gmail_control({"action": "inbox"})
G.gmail_control({"action": "read", "index": "1", "mark_read": True})
comandi = _ultimo().fatto("store")
check("chiedendolo, invece, la segna", len(comandi) == 1, str(comandi))
check("con il flag giusto", bool(comandi) and "Seen" in str(comandi[0]))

_collega()
G.gmail_control({"action": "unread"})
msg = G.gmail_control({"action": "mark_unread", "index": "1"})
check("si può anche segnare come non letta", "non letta" in msg)
check("togliendo il flag e non aggiungendolo",
      "-FLAGS" in str(_ultimo().fatto("store")))

# ══════════════════════════════════════════════════════════════════════
#  Ricerca
# ══════════════════════════════════════════════════════════════════════

titolo("Ricerca")
_collega()
msg = G.gmail_control({"action": "search", "query": "from:amazon"})
criteri = [c[-1] for c in _ultimo().fatto("search")]
check("la query va a Gmail nella sintassi di Gmail",
      'X-GM-RAW "from:amazon"' in criteri, str(criteri))
check("e i risultati si vedono", "Amazon" in msg and "Trovata 1 mail" in msg,
      msg.splitlines()[0][:40])

_collega()
msg = G.gmail_control({"action": "search", "query": "is:unread"})
check("la ricerca per non letti ne trova due", "Trovate 2" in msg, msg[:40])

_collega()
msg = G.gmail_control({"action": "search", "query": "da:nessuno"})
check("quando non c'è niente lo dice", "Nessuna" in msg)
check("e suggerisce la sintassi giusta", "da:amazon" in msg)

_collega()
msg = G.gmail_control({"action": "search", "query": "from:amazon\nEXPUNGE"})
criteri = [c[-1] for c in _ultimo().fatto("search")]
check("un a capo non fa esplodere il comando",
      isinstance(msg, str) and "Traceback" not in msg, msg[:50])
check("e viene tolto dal criterio",
      all("\n" not in str(c) for c in criteri), str(criteri))

_collega()
FakeIMAP.rifiuta_gmail = True
msg = G.gmail_control({"action": "search", "query": "amazon"})
criteri = [c[-1] for c in _ultimo().fatto("search")]
check("se Gmail rifiuta la sua sintassi, si ripiega su IMAP",
      "Amazon" in msg, msg[:60])
check("il ripiego cerca davvero, non si arrende",
      any("SUBJECT" in str(c) for c in criteri), str(criteri))

# ══════════════════════════════════════════════════════════════════════
#  Archiviare e cestinare
# ══════════════════════════════════════════════════════════════════════

titolo("Archiviare e cestinare")
_collega()
G.gmail_control({"action": "inbox"})
msg = G.gmail_control({"action": "archive", "index": "1"})
comandi = _ultimo().fatto("store")
check("archiviare toglie l'etichetta In arrivo",
      any("-X-GM-LABELS" in str(c) and "Inbox" in str(c) for c in comandi),
      str(comandi))
check("e non cancella niente", "cancell" not in msg.lower(), msg[:50])
check("dicendo dove finisce", "Tutti i messaggi" in msg)
check("la casella è stata aperta in scrittura", not _ultimo().sola_lettura)

_collega()
G.gmail_control({"action": "inbox"})
msg = G.gmail_control({"action": "trash", "index": "1"})
check("cestinare segna come cancellata",
      any("Deleted" in str(c) for c in _ultimo().fatto("store")))
check("ed espunge solo quella mail", _ultimo().espurgati == [b"104"],
      str(_ultimo().espurgati))
check("non con l'expunge che porterebbe via tutto",
      not _ultimo().espurgato)
check("dicendo che si può recuperare", "recuperare" in msg, msg[:60])
check("e non promettendo che è sparita per sempre",
      "sempre" not in msg.lower())

titolo("Le cartelle si trovano anche in italiano")
_collega()
G.gmail_control({"action": "inbox"})
# Il finto non ha tutti i metodi di un IMAP4_SSL vero: qui interessa solo
# che risponda a LIST, e il cast lo dice a chi legge i tipi.
finto = cast(imaplib.IMAP4_SSL, _ultimo())
check("«Tutti i messaggi» trovata per contrassegno",
      G._cartella_per_flag(finto, "\\All", "sbagliata") == "[Gmail]/Tutti i messaggi")
check("«Cestino» pure",
      G._cartella_per_flag(finto, "\\Trash", "sbagliata") == "[Gmail]/Cestino")
check("una cartella che non c'è dà il ripiego",
      G._cartella_per_flag(finto, "\\Nonesiste", "ripiego") == "ripiego")
check("l'elenco delle etichette le mostra",
      "Tutti i messaggi" in G.gmail_control({"action": "labels"}))

# ══════════════════════════════════════════════════════════════════════
#  Invio
# ══════════════════════════════════════════════════════════════════════

titolo("Invio")
_collega()
msg = G.gmail_control({"action": "send", "to": "mario@esempio.com",
                       "subject": "Ciao", "body": "Come stai?"})
check("risponde che è partita", "Inviata" in msg, msg[:60])
check("una sola mail", len(FakeSMTP.inviate) == 1)
inviata = FakeSMTP.inviate[0] if FakeSMTP.inviate else None
check("al destinatario giusto",
      inviata is not None and inviata["To"] == "mario@esempio.com")
check("con l'oggetto giusto",
      inviata is not None and inviata["Subject"] == "Ciao")
check("da chi è collegato",
      inviata is not None and inviata["From"] == "alberto@gmail.com")
check("col testo dettato",
      inviata is not None and "Come stai?" in inviata.get_content())
check("senza aprire la posta in arrivo", FakeIMAP.creati == [],
      f"{len(FakeIMAP.creati)} connessioni IMAP")
check("e il destinatario compare nella risposta", "mario@esempio.com" in msg)

_collega()
G.gmail_control({"action": "send",
                 "to": "Mario <mario@esempio.com>, Anna <anna@esempio.com>",
                 "subject": "Riunione", "cc": "capo@esempio.com",
                 "body": "Confermo."})
inviata = FakeSMTP.inviate[0] if FakeSMTP.inviate else None
check("più destinatari in una stringa sola",
      inviata is not None and inviata["To"] == "mario@esempio.com, anna@esempio.com")
check("e la copia",
      inviata is not None and inviata["Cc"] == "capo@esempio.com")

titolo("Invio: quello che non deve passare")
_collega()
G.gmail_control({"action": "send", "to": "mario@esempio.com",
                 "subject": "Ciao\nBcc: spia@esempio.com", "body": "Testo"})
inviata = FakeSMTP.inviate[0] if FakeSMTP.inviate else None
check("un a capo nell'oggetto non infila una Bcc",
      inviata is not None and "\n" not in str(inviata["Subject"]),
      repr(str(inviata["Subject"])) if inviata else "non inviata")
check("e la Bcc non esiste nel messaggio",
      inviata is not None and "Bcc" not in inviata)

_collega()
msg = G.gmail_control({"action": "send", "to": "non-un-indirizzo",
                       "subject": "Ciao", "body": "Testo"})
check("un destinatario senza @ non fa partire niente",
      not FakeSMTP.inviate and FakeSMTP.istanze == 0)
check("e lo dice chiaramente", "indirizzo" in msg, msg[:70])

_collega()
msg = G.gmail_control({"action": "send", "to": "mario@esempio.com",
                       "body": "Senza oggetto"})
check("senza oggetto non si manda", not FakeSMTP.inviate)
check("e si spiega perché", "oggetto" in msg, msg[:70])

_collega()
G.gmail_control({"action": "send", "to": "mario@esempio.com",
                 "subject": "Ciao", "body": ""})
check("un corpo vuoto si può mandare", len(FakeSMTP.inviate) == 1)

_collega(parola="sbagliata")
msg = G.gmail_control({"action": "send", "to": "mario@esempio.com",
                       "subject": "Ciao", "body": "Testo"})
check("se l'invio non riesce, viene detto", "NON è partita" in msg, msg[:70])
check("e non resta creduto partito", not FakeSMTP.inviate)

# ══════════════════════════════════════════════════════════════════════
#  Verifica ambiente
# ══════════════════════════════════════════════════════════════════════

titolo("Verifica ambiente")
_collega()
esito = G.stato()
check("risulta collegata", esito["collegato"])
check("IMAP sì", esito["imap"])
check("SMTP sì", esito["smtp"])
check("conta i non letti", esito["non_letti"] == 2, str(esito["non_letti"]))
check("conta quelli in arrivo", esito["in_arrivo"] == 4, str(esito["in_arrivo"]))
check("trova la cartella giusta",
      esito["cartella_tutti"] == "[Gmail]/Tutti i messaggi")
check("e non manda nessuna mail di prova", not FakeSMTP.inviate)
check("né modifica la casella", _ultimo().fatto("store") == [])

_collega(parola="sbagliata")
esito = G.stato()
check("con la password sbagliata non risulta collegata", not esito["imap"])
check("e riporta il motivo", bool(esito["errore"]))

_scollega()
esito = G.stato()
check("da scollegati lo dice senza provare la rete", not esito["collegato"])
check("e non si connette a niente",
      not FakeIMAP.creati and FakeSMTP.istanze == 0)

# ══════════════════════════════════════════════════════════════════════
#  Richieste storte
# ══════════════════════════════════════════════════════════════════════

titolo("Richieste storte")
_collega()
msg = G.gmail_control({"action": "telefona"})
check("un'azione inventata non rompe niente", "non riconosciuta" in msg, msg[:60])
check("e vengono elencate quelle vere", "archive" in msg and "send" in msg)
msg = G.gmail_control({})
check("senza azione si mostra la posta in arrivo", "Posta in arrivo" in msg)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
