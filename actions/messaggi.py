"""Mandare un messaggio: lo strumento `send_message`.

«Scrivi a Marco su WhatsApp che arrivo tra dieci minuti.» Quando la
chiamata arriva qui l'utente ha gia' detto si' a voce
(core/azioni_irreversibili.py): qui si manda e basta, ma senza mai
scrivere nel posto sbagliato.

- **WhatsApp, Telegram, Signal, Discord** (e un'app che non si conosce,
  provata col suo nome) sono app del computer: se la finestra c'e' gia'
  si porta davanti, altrimenti l'app si apre dall'elenco dei programmi
  installati (actions/app_launcher.py) e si aspetta la sua finestra. Poi
  Ctrl+F, il nome, Invio, il messaggio, Invio.
- **Instagram e Messenger** si usano dal browser, coi collegamenti diretti
  alla chat (ig.me/m/<utente>, m.me/<utente>): per quelli serve il nome
  utente, non quello che si vede nella chat.
- **Prima di ogni tasto si guarda chi c'e' davanti.** Se non e' l'app del
  messaggio ci si ferma: un nome o un messaggio scritti nella finestra
  sbagliata sono peggio di un messaggio non mandato.
- Il testo si incolla (accenti e emoji compresi) e gli appunti tornano
  com'erano.
"""

from __future__ import annotations

import re
import time
import unicodedata
import webbrowser
from typing import Any
from urllib.parse import quote

from core import finestre
from core.pigro import pyautogui

APP = {"whatsapp": "WhatsApp", "telegram": "Telegram", "signal": "Signal", "discord": "Discord"}
WEB = {"instagram": ("Instagram", "https://ig.me/m/{}"), "messenger": ("Messenger", "https://m.me/{}")}
# Le sigle valgono solo come parola intera: "ig" sta dentro "signal".
SIGLE = {"wp": "whatsapp", "wa": "whatsapp", "wapp": "whatsapp", "tg": "telegram", "ig": "instagram",
         "insta": "instagram", "fb": "messenger", "facebook": "messenger"}
BROWSER = ("chrome", "firefox", "edge", "opera", "brave", "chromium", "vivaldi")
NOME_UTENTE = re.compile(r"@?([A-Za-z0-9._]{1,30})")

ATTESA_FINESTRA_S = 8.0       # quanto aspettare la finestra di un'app appena aperta
ATTESA_RICERCA_S = 1.0        # il tempo di mostrare i risultati della ricerca
ATTESA_CHAT_S = 0.8           # il tempo di aprire la chat scelta
ATTESA_PAGINA_S = 8.0         # una chat nel browser


def _semplice(testo: str) -> str:
    return unicodedata.normalize("NFKD", str(testo)).encode("ascii", "ignore").decode().lower()


def piattaforma(detta: str) -> str:
    """«su WhatsApp», «wp», «Signal» -> «whatsapp», «whatsapp», «signal». Un nome che non si conosce resta com'e'."""
    parole = re.findall(r"[a-z]+", _semplice(detta))
    for parola in parole:
        if parola in SIGLE:
            return SIGLE[parola]
        if parola in APP or parola in WEB:
            return parola
    unite = "".join(parole)
    for nome in (*APP, *WEB):
        if nome in unite:
            return nome
    return " ".join(parole) or "whatsapp"


# ══════════════════════════════════════════════════════════════════════
#  Le finestre
# ══════════════════════════════════════════════════════════════════════

def somiglianza(titolo: str, app: str) -> int:
    """Quanto una finestra e' quell'app: 3 l'app stessa, 2 una sua finestra, 1 una scheda del browser, 0 no."""
    t, a = _semplice(titolo).strip(), _semplice(app).strip()
    if not a or a not in t:
        return 0
    if t == a:
        return 3
    return 1 if any(b in t for b in BROWSER) else 2


def finestra_di(app: str) -> finestre.Finestra | None:
    """La finestra che e' piu' quell'app; a parita', quella piu' davanti."""
    migliore, punti = None, 0
    for f in finestre.visibili():
        p = somiglianza(f.titolo, app)
        if p > punti:
            migliore, punti = f, p
    return migliore


def davanti() -> str:
    """Il titolo della finestra in primo piano."""
    import win32gui

    return win32gui.GetWindowText(win32gui.GetForegroundWindow())


def apri_app(nome: str) -> bool:
    from actions.app_launcher import prova_lancio

    riuscito, _ = prova_lancio(nome)
    return riuscito


def apri_pagina(indirizzo: str) -> None:
    webbrowser.open(indirizzo)


def aspetta(secondi: float) -> None:
    time.sleep(secondi)


# ══════════════════════════════════════════════════════════════════════
#  La tastiera
# ══════════════════════════════════════════════════════════════════════

def incolla(testo: str) -> None:
    """Il testo dagli appunti, che poi tornano com'erano."""
    import pyperclip

    prima = pyperclip.paste()
    pyperclip.copy(testo)
    aspetta(0.1)
    pyautogui.hotkey("ctrl", "v")
    aspetta(0.15)
    pyperclip.copy(prima)


def _porta_davanti_app(app: str) -> bool:
    """La finestra dell'app davanti, aprendo l'app se non c'e'. Vero se adesso e' davanti."""
    f = finestra_di(app)
    if f is None:
        if not apri_app(app):
            return False
        fine = time.monotonic() + ATTESA_FINESTRA_S
        while (f := finestra_di(app)) is None and time.monotonic() < fine:
            aspetta(0.25)
        if f is None:
            return False
        aspetta(1.0)     # appena aperta: la finestra c'e', l'interno si sta ancora disegnando
    return finestre.porta_davanti(f.hwnd) and somiglianza(davanti(), app) > 0


def manda_da_app(app: str, a_chi: str, testo: str) -> str:
    if not _porta_davanti_app(app):
        return f"Non riesco a portare davanti {app}: non ho scritto niente."
    pyautogui.hotkey("ctrl", "f")
    aspetta(0.4)
    pyautogui.hotkey("ctrl", "a")
    incolla(a_chi)
    aspetta(ATTESA_RICERCA_S)
    pyautogui.press("enter")
    aspetta(ATTESA_CHAT_S)
    if somiglianza(davanti(), app) == 0:
        return (f"Dopo aver cercato {a_chi} davanti non c'era più {app}: il messaggio non l'ho scritto, "
                "per non mandarlo nella finestra sbagliata.")
    incolla(testo)
    pyautogui.press("enter")
    return f"Messaggio mandato a {a_chi} su {app}."


def manda_dal_browser(quale: str, a_chi: str, testo: str) -> str:
    nome, indirizzo = WEB[quale]
    utente = NOME_UTENTE.fullmatch(a_chi.strip())
    if utente is None:
        return (f"Su {nome} mi serve il nome utente di {a_chi} (quello dopo la @, senza spazi): "
                "con quello apro direttamente la chat.")
    apri_pagina(indirizzo.format(quote(utente.group(1))))
    fine = time.monotonic() + ATTESA_PAGINA_S
    while somiglianza(davanti(), nome) == 0 and time.monotonic() < fine:
        aspetta(0.25)
    if somiglianza(davanti(), nome) == 0:
        return f"La chat di {nome} non è arrivata davanti: non ho scritto niente."
    aspetta(1.5)     # la pagina c'e', la casella del messaggio arriva dopo
    incolla(testo)
    pyautogui.press("enter")
    return f"Messaggio mandato a {utente.group(1)} su {nome}."


# ══════════════════════════════════════════════════════════════════════
#  Lo strumento
# ══════════════════════════════════════════════════════════════════════

def send_message(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    par = parameters or {}
    a_chi = str(par.get("receiver") or "").strip()
    testo = str(par.get("message_text") or "").strip()
    quale = piattaforma(str(par.get("platform") or "whatsapp"))
    if not a_chi:
        return "Non mi hai detto a chi scrivere."
    if not testo:
        return "Non mi hai detto cosa scrivere."
    if player is not None:
        player.write_log(f"[Messaggio] {quale} → {a_chi}")
    try:
        if quale in WEB:
            esito = manda_dal_browser(quale, a_chi, testo)
        else:
            esito = manda_da_app(APP.get(quale, quale.title()), a_chi, testo)
    except Exception as e:  # noqa: BLE001 — finestre, appunti, tastiera: si dice cosa e' andato storto
        esito = f"Non sono riuscito a mandare il messaggio: {type(e).__name__}: {e}"
    print(f"[Messaggio] {esito}")
    if player is not None:
        player.write_log(f"[Messaggio] {esito}")
    return esito
