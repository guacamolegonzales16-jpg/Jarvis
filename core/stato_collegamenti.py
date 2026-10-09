"""
core/stato_collegamenti.py
---------------------------
I collegamenti di V.O.I.D. con i servizi e gli account dell'utente, e se
funzionano adesso. Li mostra l'indice COLLEGAMENTI del menu delle
impostazioni dell'HUD (MenuImpostazioni in ui.py), con una spunta verde o
una x rossa accanto a ogni nome.

DIRE IL VERO
Chiesto dall'utente il 2026-10-09: il menu deve rispecchiare la realta'.
Quindi "collegato" non vuol dire "c'e' la password nel file", che e' quello
che dicono gli is_linked() dei moduli: una password per le app revocata, un
token di Spotify scaduto o una chiave di itch.io rigenerata lasciano il file
com'era, e il servizio dice di no. Per i servizi in rete si bussa davvero,
con la richiesta piu' leggera che dice se la porta si apre:

- ClasseViva: una lettura autenticata (i periodi dell'anno). Non un login a
  ogni controllo: la sessione del modulo tiene il token finche' vale, e un
  login respinto mette in pausa i tentativi (classeviva_control.in_pausa),
  che qui si rispetta come altrove.
- Google Calendar: l'elenco dei calendari, per la strada in uso (ponte o API).
- Gmail: si entra nella casella in sola lettura e si esce.
- Spotify: chi e' l'utente (/me), rinnovando il token se serve.
- itch.io: l'elenco dei progetti, con la chiave.

Gli altri si guardano in casa, perche' e' li' che sta la verita':

- Gemini: la sessione Live di adesso. La conosce solo VoidLive, che la
  presenta con imposta_voce(); senza, la voce non e' partita.
- Discord: il bot connesso adesso (discord_bot/bot.py, collegato()).

Fuori: Claude Code (i compiti), perche' l'unico modo
di sapere se risponde e' fargli una domanda, che si paga col piano.

FUORI DAL CICLO DI QT
Ogni controllo gira in un thread suo, tutti insieme, e il risultato arriva a
chi l'ha chiesto con una richiamata (per l'HUD: un segnale di Qt, che lo
porta nel suo thread). Ognuno ha un tetto, TETTO_S: passato quello si dice
"non risponde", e se la risposta arriva dopo si dice anche quella, perche' e'
la piu' vera (a meno che nel frattempo ne sia partito un altro, che sara'
piu' nuovo). Un controllo per servizio alla volta: aprire e chiudere la
pagina di corsa non moltiplica le richieste, chi arriva dopo aspetta
l'esito di quello in corso. Niente cache: ogni apertura della pagina guarda
di nuovo, perche' un esito di un minuto fa e' gia' un ricordo.

Il testo di un'eccezione qualunque non arriva all'HUD (puo' portarsi dietro
un indirizzo, e quello del ponte del calendario vale come una password): va
nel registro, e all'HUD il suo tipo. Gli errori dei moduli invece sono
scritti apposta per l'utente, e passano.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Esito:
    """Com'e' andato un controllo: collegato o no, e perche', detto all'utente."""

    collegato: bool
    perche: str


# I collegamenti nell'ordine del menu: la chiave, e il nome che si legge.
COLLEGAMENTI: tuple[tuple[str, str], ...] = (
    ("gemini", "GEMINI"),
    ("classeviva", "CLASSEVIVA"),
    ("calendar", "GOOGLE CALENDAR"),
    ("gmail", "GMAIL"),
    ("spotify", "SPOTIFY"),
    ("itch", "ITCH.IO"),
    ("discord", "DISCORD"),
)

# Oltre questo un controllo "non risponde". Le richieste di rete dei moduli
# hanno i loro timeout (15 s Spotify e itch.io, quello di imaplib per Gmail):
# questo e' il tetto di tutto il giro, rinnovo del token compreso.
TETTO_S = 20.0


# ══════════════════════════════════════════════════════════════════════
#  Gemini: la voce di adesso, che conosce solo VoidLive
# ══════════════════════════════════════════════════════════════════════

_voce: Callable[[], Esito] | None = None


def imposta_voce(funzione: Callable[[], Esito] | None) -> None:
    """Chi sa se la sessione Live c'e' (VoidLive, in main.py). None la toglie."""
    global _voce
    _voce = funzione


def esito_voce(sessione: Any, modello: str) -> Esito:
    """Lo stato della voce, dalla sessione di adesso e dal modello in uso."""
    if sessione is not None:
        return Esito(True, f"la voce è collegata a {modello}")
    return Esito(False, "la voce non è collegata adesso: si sta ricollegando, o è sospesa")


def _gemini() -> Esito:
    funzione = _voce
    if funzione is None:
        return Esito(False, "la voce non è partita")
    return funzione()


# ══════════════════════════════════════════════════════════════════════
#  I servizi in rete: si bussa davvero
# ══════════════════════════════════════════════════════════════════════

def _classeviva() -> Esito:
    from actions import classeviva_control as CV

    if not CV.is_linked():
        return Esito(False, "non collegato: python setup_classeviva.py")
    try:
        CV._get("/students/{id}/periods")
    except CV.ClasseVivaError as e:
        return Esito(False, str(e))
    return Esito(True, "il registro risponde")


def _calendar() -> Esito:
    from actions import calendar_control as GC

    if not GC.is_linked():
        return Esito(False, "non collegato: python setup_calendar_bridge.py")
    try:
        GC._api("GET", "/users/me/calendarList")
    except GC.CalendarError as e:
        return Esito(False, str(e))
    return Esito(True, "risponde dal ponte Apps Script" if GC.usa_ponte() else "risponde dall'API di Google")


def _gmail() -> Esito:
    from actions import gmail_control as GM

    if not GM.is_linked():
        return Esito(False, "non collegata: python setup_gmail.py")
    try:
        GM._chiudi(GM._apri(readonly=True))
    except GM.GmailError as e:
        return Esito(False, str(e))
    return Esito(True, f"la casella {GM.indirizzo()} si apre")


def _spotify() -> Esito:
    from actions import spotify_control as SP

    if not SP.is_linked():
        return Esito(False, "non collegato: python setup_spotify.py")
    try:
        SP._api("GET", "/me")
    except SP.SpotifyError as e:
        return Esito(False, str(e))
    return Esito(True, "l'account risponde")


def _itch() -> Esito:
    from actions import itch_control as IT

    if not IT.collegato():
        return Esito(False, "non collegato: python setup_itch.py")
    try:
        quanti = len(IT.progetti())
    except IT.ItchError as e:
        return Esito(False, str(e))
    return Esito(True, f"la chiave vale ({quanti} {'progetto' if quanti == 1 else 'progetti'})")


# ══════════════════════════════════════════════════════════════════════
#  Quelli che si guardano in casa
# ══════════════════════════════════════════════════════════════════════

def _da_env(nome: str) -> str:
    """Una variabile dell'ambiente o di .env, senza toccare os.environ.

    Non load_dotenv, come fa il bot all'avvio: una variabile d'ambiente vera
    vince su .env (config.get_config), e una messa li' da un controllo non
    cambierebbe piu' quando l'utente riscrive .env.
    """
    import os

    from config import _leggi_env

    return str(os.environ.get(nome) or _leggi_env().get(nome) or "").strip()


def _discord() -> Esito:
    from discord_bot import bot as DB

    if DB.collegato():
        return Esito(True, "il bot è connesso")
    if not _da_env("DISCORD_BOT_TOKEN"):
        return Esito(False, "manca DISCORD_BOT_TOKEN in .env")
    if not _da_env("DISCORD_OWNER_ID").isdigit():
        return Esito(False, "manca DISCORD_OWNER_ID in .env: il bot non parte")
    return Esito(False, "il bot non è connesso adesso")


# Chi controlla cosa. Le prove lo sostituiscono: nessuna bussa ai servizi veri.
_VERIFICHE: dict[str, Callable[[], Esito]] = {
    "gemini": _gemini,
    "classeviva": _classeviva,
    "calendar": _calendar,
    "gmail": _gmail,
    "spotify": _spotify,
    "itch": _itch,
    "discord": _discord,
}


def verifica(chiave: str) -> Esito:
    """Un controllo, bloccante: non dal ciclo di Qt ne' da quello di asyncio.

    Non solleva mai: un guasto e' un "no", col tipo dell'eccezione, e il
    testo va solo nel registro (vedi in testa al modulo).
    """
    funzione = _VERIFICHE.get(chiave)
    if funzione is None:
        return Esito(False, "collegamento sconosciuto")
    try:
        return funzione()
    except Exception as e:  # noqa: BLE001 — rete, pacchetto mancante, risposta strana: e' un "no"
        print(f"[Collegamenti] {chiave}: {type(e).__name__}: {e}")
        return Esito(False, f"non risponde ({type(e).__name__})")


# ══════════════════════════════════════════════════════════════════════
#  In sottofondo, tutti insieme
# ══════════════════════════════════════════════════════════════════════

Richiamata = Callable[[str, Esito], object]

_lucchetto = threading.Lock()
# I controlli in corso: per ognuno, chi aspetta il suo esito.
_in_corso: dict[str, list[Richiamata]] = {}


def verifica_tutti(su_esito: Richiamata) -> None:
    """Fa partire il controllo di ogni collegamento; gli esiti arrivano a `su_esito(chiave, esito)`.

    `su_esito` si chiama da un altro thread, e con il lucchetto del modulo
    tenuto (cosi' "non risponde" e la risposta arrivata tardi non si
    scavalcano): deve solo consegnare, come fa emit() di un segnale di Qt.
    """
    for chiave, _ in COLLEGAMENTI:
        verifica_in_sottofondo(chiave, su_esito)


def verifica_in_sottofondo(chiave: str, su_esito: Richiamata) -> None:
    """Il controllo di un collegamento in un thread; se ce n'e' gia' uno in corso, si aspetta il suo."""
    with _lucchetto:
        attese = _in_corso.get(chiave)
        if attese is not None:
            if su_esito not in attese:
                attese.append(su_esito)
            return
        attese = _in_corso[chiave] = [su_esito]
    threading.Thread(target=_controlla, args=(chiave, attese), daemon=True,
                     name=f"collegamento-{chiave}").start()


def _consegna(attese: list[Richiamata], chiave: str, esito: Esito) -> None:
    """L'esito a tutti quelli che lo aspettano. Chi non lo puo' piu' ricevere
    (un menu chiuso nel frattempo: il suo segnale solleva) non lo toglie agli altri."""
    for richiamata in attese:
        try:
            richiamata(chiave, esito)
        except Exception as e:  # noqa: BLE001 — chi l'ha chiesto non c'e' piu'
            print(f"[Collegamenti] {chiave}: esito non consegnato ({type(e).__name__})")


def _controlla(chiave: str, attese: list[Richiamata]) -> None:
    finito = False

    def tetto() -> None:
        with _lucchetto:
            if finito:
                return
            # Chi apre la pagina da qui in poi ne fa partire uno nuovo:
            # questo e' fermo, e il suo esito arrivera' solo a chi c'era.
            if _in_corso.get(chiave) is attese:
                del _in_corso[chiave]
            _consegna(attese, chiave, Esito(False, f"non risponde da {TETTO_S:.0f} s"))

    timer = threading.Timer(TETTO_S, tetto)
    timer.daemon = True
    timer.start()
    esito = verifica(chiave)
    timer.cancel()
    with _lucchetto:
        finito = True
        if _in_corso.get(chiave) is attese:
            del _in_corso[chiave]
        elif chiave in _in_corso:
            return      # arrivato tardi, e intanto ne e' partito un altro: il suo esito sara' piu' nuovo
        _consegna(attese, chiave, esito)
