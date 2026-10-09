"""
core/azioni_irreversibili.py
----------------------------
Le azioni che non si possono disfare, in un posto solo.

PERCHE'
Una mail partita, un messaggio mandato, un'app chiusa con il lavoro non
salvato, il computer spento: dopo, non si torna indietro. Fino al
2026-09-23 ognuna aveva la sua protezione, diversa o nessuna: una frase
nel prompt per la posta, un `confirmed=yes` che scriveva il modello stesso
per lo spegnimento, un blocco solo "in modalità autonoma" per i messaggi e
per Alt+F4, niente per chiudere un'app. Qui c'è l'elenco, e main.py
(`_execute_tool`) chiede per tutte una conferma a voce, **sempre**: dentro e
fuori la modalità autonoma, qualunque cosa dica il modello. La conferma la
gestisce core/conferma.py.

COSA NON C'E', APPOSTA
Il resto di tastiera e mouse — clic, scorrimento, volume, musica, testo
senza Invio, sfogliare i libri dei compiti — si può disfare, e una domanda
a ogni tasto renderebbe V.O.I.D. inutilizzabile (e una conferma data per
abitudine non protegge più niente). pyautogui è il mezzo, non l'azione:
qui si elencano le azioni. Fuori anche il like su TikTok (si toglie) e il
cestino di Gmail (si recupera per 30 giorni).

PER AGGIUNGERNE UNA
Una voce in `AZIONI`: il tool, i valori di `action` che la rendono
irreversibile (None = sempre) e una funzione che dai parametri costruisce
la domanda. La funzione risponde None quando in quel caso non serve (una
mail senza destinatario non parte comunque). Un'azione di questo elenco non
deve essere fra quelle che errori_tool riprova da solo: lo controlla
test_conferma_azioni.py.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any


@dataclass(frozen=True)
class Azione:
    """Un'azione irreversibile riconosciuta: cosa chiedere, e cosa lega la conferma."""

    chiave: str          # "gmail:send": il nome della conferma, e la riga nel registro
    descrizione: str     # "mail a x@y.it, oggetto «Ciao»": per il registro
    domanda: str         # la domanda esatta, che finisce con "Sì o no?"
    dettaglio: str       # tutti i dati che la conferma lega: se ne cambia uno, si richiede


@dataclass(frozen=True)
class Voce:
    tool: str
    azioni: frozenset[str] | None
    costruisci: Callable[[str, dict], Azione | None]
    # Per i tool che capiscono l'azione da soli (computer_settings con la
    # sola `description`): la si ricava prima, o il controllo non la vede.
    prepara: Callable[[dict], dict] | None = None


def _s(args: dict, *chiavi: str) -> str:
    for chiave in chiavi:
        valore = str(args.get(chiave) or "").strip()
        if valore:
            return valore
    return ""


def _davanti() -> tuple[int, str, str]:
    """(finestra, processo, titolo) in primo piano; (0, "", "") se non si sa.

    La finestra (hwnd) lega la conferma: se fra la domanda e il sì il primo
    piano cambia, "chiudi questa" chiuderebbe un'altra cosa, e si richiede.
    """
    try:
        import psutil
        import win32gui
        import win32process
    except ImportError:
        return (0, "", "")
    try:
        h = win32gui.GetForegroundWindow()
        if not h:
            return (0, "", "")
        titolo = win32gui.GetWindowText(h) or ""
        try:
            processo = psutil.Process(win32process.GetWindowThreadProcessId(h)[1]).name().lower()
        except Exception:
            processo = ""
        return (int(h), processo, titolo)
    except Exception:
        return (0, "", "")


def _in_primo_piano(cosa: str = "la finestra") -> tuple[str, str]:
    """("la finestra in primo piano, «titolo»", dettaglio)."""
    h, processo, titolo = _davanti()
    nome = f"{cosa} in primo piano" + (f", «{titolo[:60]}»" if titolo else "")
    return nome, f"{h}|{processo}"


def _app_davanti() -> tuple[int, str, str]:
    """(finestra, processo, titolo) dell'app che l'utente ha davanti; (0, "", "") se non c'e'.

    Non la finestra in primo piano: se li' c'e' V.O.I.D. (l'utente ha appena
    cliccato l'HUD), quella subito sotto. E' quella che chiude close_app
    senza nome (`app_closer.finestra_davanti`), e la domanda deve dire lei.
    """
    try:
        from actions.app_closer import finestra_davanti

        f = finestra_davanti()
    except Exception:
        return (0, "", "")
    return (f.hwnd, f.processo, f.titolo) if f is not None else (0, "", "")


# ── le voci ──────────────────────────────────────────────────────────


def _mail(_azione: str, a: dict) -> Azione | None:
    a_chi, oggetto = _s(a, "to"), _s(a, "subject")
    if not a_chi or not oggetto:
        return None          # gmail la rifiuta da sé, senza mandare niente
    copia, corpo = _s(a, "cc"), _s(a, "body")
    in_copia = f", in copia {copia}" if copia else ""
    testo = f" e questo testo: «{corpo}»" if corpo and len(corpo) <= 160 else ""
    return Azione("gmail:send", f"mail a {a_chi}{in_copia}, oggetto «{oggetto}»",
                  f"Vuoi che invii la mail a {a_chi}{in_copia} con oggetto «{oggetto}»{testo}? Sì o no?",
                  "|".join((a_chi, copia, oggetto, corpo)))


def _messaggio(_azione: str, a: dict) -> Azione | None:
    chi, testo = _s(a, "receiver"), _s(a, "message_text")
    if not chi or not testo:
        return None          # send_message si ferma da sé
    dove = _s(a, "platform") or "WhatsApp"
    return Azione("send_message", f"messaggio {dove} a {chi} ({len(testo)} caratteri)",
                  f"Vuoi che mandi a {chi} su {dove} questo messaggio: «{testo[:160]}»? Sì o no?",
                  "|".join((chi, dove.lower(), testo)))


def _impegno(_azione: str, a: dict) -> Azione | None:
    quale, cerca = _s(a, "event_id"), _s(a, "query")
    if quale.isdigit():
        chi = f"numero {quale} dell'elenco che ti ho appena letto"
    elif cerca:
        chi = f"«{cerca}»"
    elif quale:
        chi = f"con codice {quale[:24]}"
    else:
        return None          # senza un impegno calendar non cancella niente
    return Azione("calendar:delete", f"impegno {chi}",
                  f"Vuoi che cancelli dal calendario l'impegno {chi}? Sì o no?",
                  "|".join((quale, cerca, _s(a, "calendar"))))


def _chiudi_app(_azione: str, a: dict) -> Azione:
    nome = _s(a, "value", "app_name")
    forza = str(a.get("force", "")).strip().lower() in ("true", "1", "yes")
    if nome:
        cosa, lega = nome, nome.lower()
    else:
        h, processo, titolo = _app_davanti()
        cosa = f"la finestra «{titolo[:60]}»" if titolo else "la finestra in primo piano"
        lega = f"{h}|{processo}"
    avviso = ", forzando la chiusura: il lavoro non salvato andrà perso" if forza else ""
    return Azione("computer_settings:close_app", f"chiudere {cosa}" + (" (forzata)" if forza else ""),
                  f"Vuoi che chiuda {cosa}{avviso}? Sì o no?", f"{lega}|{forza}")


def _chiudi_finestra(azione: str, _a: dict) -> Azione:
    cosa, lega = _in_primo_piano("la scheda" if azione == "close_tab" else "la finestra")
    return Azione(f"computer_settings:{azione}", f"chiudere {cosa}",
                  f"Vuoi che chiuda {cosa}? Sì o no?", lega)


def _spegni_pc(azione: str, _a: dict) -> Azione:
    verbo = "riavvii" if azione == "restart" else "spenga"
    return Azione(f"computer_settings:{azione}", f"{'riavvio' if azione == 'restart' else 'spegnimento'} del PC",
                  f"Vuoi che {verbo} il computer? Quello che non è salvato andrà perso. Sì o no?", azione)


def _chiudi_browser(azione: str, a: dict) -> Azione:
    browser = _s(a, "browser") or "browser"
    cosa = {"close_tab": f"la scheda attiva di {browser}",
            "close": f"{browser}",
            "close_all": "tutti i browser che ho aperto"}[azione]
    return Azione(f"browser_control:{azione}", f"chiudere {cosa}",
                  f"Vuoi che chiuda {cosa}? Sì o no?", f"{azione}|{browser.lower()}")


# Le combinazioni che chiudono qualcosa: la finestra, la scheda, l'app.
CHIUSURE = (
    frozenset({"alt", "f4"}),
    frozenset({"ctrl", "w"}),
    frozenset({"ctrl", "f4"}),
    frozenset({"ctrl", "shift", "w"}),
    frozenset({"ctrl", "q"}),
)


def _tasti_che_chiudono(azione: str, a: dict) -> Azione | None:
    from actions.input_sicuro import tasti_di

    tasti = tasti_di(a.get("keys", ""))
    if tasti not in CHIUSURE:
        return None
    etichetta = "+".join(sorted(tasti))
    cosa, lega = _in_primo_piano()
    return Azione(f"computer_control:{azione}", f"{etichetta} su {cosa}",
                  f"Vuoi che prema {etichetta}, che chiude {cosa}? Sì o no?", f"{etichetta}|{lega}")


# Le app in cui "scrivi e premi Invio" vuol dire "manda un messaggio".
# Per processo (le app installate) e per titolo (le versioni web nel browser).
APP_MESSAGGI_PROCESSI = {
    "whatsapp.exe": "WhatsApp", "whatsapp.root.exe": "WhatsApp", "telegram.exe": "Telegram",
    "discord.exe": "Discord", "signal.exe": "Signal", "slack.exe": "Slack",
    "ms-teams.exe": "Teams", "teams.exe": "Teams", "skype.exe": "Skype",
    "messenger.exe": "Messenger", "viber.exe": "Viber",
}
APP_MESSAGGI_TITOLI = {
    "whatsapp": "WhatsApp", "telegram": "Telegram", "discord": "Discord", "messenger": "Messenger",
    "signal": "Signal", "slack": "Slack", "microsoft teams": "Teams", "skype": "Skype",
    "instagram": "Instagram", "viber": "Viber",
}


def app_di_messaggi(processo: str, titolo: str) -> str:
    """Il nome dell'app di messaggi in primo piano, o "" se non lo è."""
    if processo in APP_MESSAGGI_PROCESSI:
        return APP_MESSAGGI_PROCESSI[processo]
    t = titolo.lower()
    return next((nome for chiave, nome in APP_MESSAGGI_TITOLI.items() if chiave in t), "")


def _digita_in_chat(_azione: str, a: dict) -> Azione | None:
    testo = _s(a, "testo")
    if not testo:
        return None
    h, processo, titolo = _davanti()
    app = app_di_messaggi(processo, titolo)
    if not app:
        return None          # fuori da una chat, l'Invio non manda niente a nessuno
    return Azione("digita_testo", f"testo + Invio in {app} ({len(testo)} caratteri)",
                  f"Vuoi che scriva «{testo[:160]}» in {app} e prema Invio, cioè che lo mandi? Sì o no?",
                  f"{testo}|{h}|{processo}")


def _scrivi_e_invia(_azione: str, a: dict) -> Azione | None:
    """computer_settings type_text con Invio: in un'app di messaggi e' mandare un messaggio, come digita_testo."""
    if str(a.get("press_enter", "")).strip().lower() not in ("true", "1", "yes"):
        return None
    come_digita = _digita_in_chat(_azione, {"testo": _s(a, "value", "text")})
    return None if come_digita is None else replace(come_digita, chiave="computer_settings:type_text")


def _scheda_studente(_azione: str, a: dict) -> Azione | None:
    chi = _s(a, "studente")
    if not chi:
        return None          # senza un nome verifica_simulata non cancella niente
    return Azione("verifica_simulata:cancella_scheda", f"scheda dello studente {chi}",
                  f"Vuoi che cancelli la scheda di {chi}, con gli argomenti e gli errori registrati? Non si potrà "
                  "recuperare. Sì o no?", chi.lower())


def _esegui_codice(azione: str, a: dict) -> Azione | None:
    """Eseguire un programma: puo' fare qualunque cosa, e il nome del file lo sceglie il modello."""
    from pathlib import Path

    if azione == "run":
        file = _s(a, "file_path")
        if not file:
            return None      # senza file code_helper non esegue niente
        return Azione("code_helper:run", f"eseguire {file}",
                      f"Vuoi che esegua il programma {Path(file).name}? Sì o no?", file.lower())
    cosa = _s(a, "description")
    if not cosa:
        return None
    return Azione("code_helper:build", f"scrivere ed eseguire un programma: {cosa[:80]}",
                  f"Vuoi che scriva un programma che «{cosa[:160]}» e lo esegua per provarlo? Sì o no?",
                  cosa.lower())


def _progetto(_azione: str, a: dict) -> Azione | None:
    """dev_agent: scrive un progetto, installa pacchetti e lo esegue."""
    cosa = _s(a, "description")
    if not cosa:
        return None          # senza descrizione dev_agent non fa niente
    lingua = _s(a, "language") or "python"
    return Azione("dev_agent:build", f"progetto {lingua}: {cosa[:80]}",
                  f"Vuoi che scriva un progetto {lingua} che «{cosa[:160]}», installi i pacchetti che servono e "
                  "lo esegua per provarlo? Sì o no?", f"{lingua}|{cosa.lower()}")


def _spegni_dopo_i_download(_azione: str, a: dict) -> Azione | None:
    """game_updater con shutdown_when_done: spegne il PC quando Steam finisce di scaricare."""
    chiesto = a.get("shutdown_when_done")
    if not (chiesto is True or str(chiesto).strip().lower() in ("true", "1", "yes", "si", "sì")):
        return None
    if _s(a, "platform").lower() == "epic":
        return None          # si guarda solo Steam: con Epic da solo non si spegne niente
    gioco = _s(a, "game_name")
    dopo = f"il download di {gioco}" if gioco else "i download di Steam"
    return Azione("game_updater:shutdown", f"spegnimento del PC dopo {dopo}",
                  f"Vuoi che spenga il computer quando è finito {dopo}? Sì o no?", gioco.lower())


def _chiudi_finestre(_azione: str, a: dict) -> Azione | None:
    """finestre close: una o piu' app, "tutte tranne", o quella davanti.

    La domanda dice l'elenco esatto, e il si' vale per quelle finestre: se fra
    la domanda e il si' se ne apre o se ne chiude una, si richiede. Senza
    niente da chiudere non si chiede: lo strumento dice che non c'e'.
    """
    from actions.gestione_finestre import domanda_chiusura

    trovata = domanda_chiusura(a)
    if trovata is None:
        return None
    domanda, cosa, lega = trovata
    return Azione("finestre:close", f"chiudere {cosa}", domanda, lega)


def _risolvi_code_helper(args: dict) -> dict:
    """`auto` diventa l'azione vera, o un "run" chiesto a parole non si riconoscerebbe."""
    from actions.codice import azione_da

    return {**args, "action": azione_da(args)}


def _risolvi_computer_settings(args: dict) -> dict:
    from actions.impostazioni_pc import risolvi_azione

    return risolvi_azione(args)


AZIONI: tuple[Voce, ...] = (
    Voce("gmail", frozenset({"send", "invia", "manda", "scrivi"}), _mail),
    Voce("send_message", None, _messaggio),
    Voce("calendar", frozenset({"delete", "cancella", "elimina", "rimuovi", "annulla"}), _impegno),
    Voce("computer_settings", frozenset({"close_app", "quit_app", "close_application", "kill_app"}),
         _chiudi_app, prepara=_risolvi_computer_settings),
    Voce("computer_settings", frozenset({"close_window", "close_tab"}), _chiudi_finestra,
         prepara=_risolvi_computer_settings),
    Voce("computer_settings", frozenset({"restart", "shutdown"}), _spegni_pc,
         prepara=_risolvi_computer_settings),
    Voce("computer_settings", frozenset({"type_text", "type", "write", "write_on_screen"}), _scrivi_e_invia,
         prepara=_risolvi_computer_settings),
    Voce("browser_control", frozenset({"close_tab", "close", "close_all"}), _chiudi_browser),
    Voce("finestre", frozenset({"close"}), _chiudi_finestre),
    Voce("computer_control", frozenset({"hotkey"}), _tasti_che_chiudono),
    Voce("digita_testo", None, _digita_in_chat),
    Voce("verifica_simulata", frozenset({"cancella_scheda"}), _scheda_studente),
    Voce("code_helper", frozenset({"run", "build"}), _esegui_codice, prepara=_risolvi_code_helper),
    Voce("dev_agent", None, _progetto),
    Voce("game_updater", frozenset({"", "update", "install"}), _spegni_dopo_i_download),
)

# Per la strada veloce: un tool che non e' qui non paga niente.
TOOL = frozenset(v.tool for v in AZIONI)


def _nome_azione(args: dict) -> str:
    # Come la normalizzano i tool (computer_settings e' il piu' largo).
    return str(args.get("action", "") or "").strip().lower().replace(" ", "_").replace("-", "_")


def da_preparare(tool: str, args: dict) -> Callable[[dict], dict] | None:
    """La preparazione da fare prima di `trova`, se questo tool ne ha una e serve.

    Serve quando l'azione non e' detta, o e' `auto` (code_helper): allora la
    decide il tool dalle parole, e il controllo deve vedere la stessa.
    """
    if tool not in TOOL or _nome_azione(args) not in ("", "auto"):
        return None
    return next((v.prepara for v in AZIONI if v.tool == tool and v.prepara), None)


def trova(tool: str, args: Any) -> Azione | None:
    """L'azione irreversibile che questa chiamata farebbe, o None.

    Se costruire la domanda fallisce, si chiede lo stesso con una domanda
    generica: un errore qui non deve far passare l'azione senza conferma.
    """
    if tool not in TOOL:
        return None
    args = args if isinstance(args, dict) else {}
    azione = _nome_azione(args)
    for voce in AZIONI:
        if voce.tool != tool or (voce.azioni is not None and azione not in voce.azioni):
            continue
        try:
            trovata = voce.costruisci(azione, args)
        except Exception as e:
            print(f"[Conferma] ⚠️ {tool}:{azione}: domanda non costruita ({type(e).__name__}: {e})")
            trovata = Azione(f"{tool}:{azione}", f"{tool} {azione}",
                             f"Vuoi davvero che esegua «{tool} {azione}»? Sì o no?",
                             repr(sorted((str(k), str(v)) for k, v in args.items())))
        if trovata is not None:
            return trovata
    return None
