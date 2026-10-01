"""I comandi piccoli, uno strumento ciascuno: scrivere, cliccare, scorrere,
volume, tasti della musica, siti, ricerche e appunti.

Gli strumenti sono `digita_testo`, `muovi_e_clicca`, `scorri_pagina`,
`regola_volume`, `controlla_musica`, `apri_sito_web`, `ricerca_rapida`,
`leggi_appunti` e `scrivi_appunti`: main.py li chiama con i loro
parametri, e questi sono i loro nomi.

Il testo che arriva dal modello puo' venire da una pagina o da una
schermata, non dall'utente: scriverlo con la tastiera o metterlo negli
appunti passa dalla guardia di actions/input_sicuro.py. Un clic e uno
scorrimento no: chiedere un si' per ognuno renderebbe V.O.I.D. inservibile,
e da soli non fanno partire niente.
"""

from __future__ import annotations

import re
import time
import webbrowser
from urllib.parse import quote_plus, urlsplit

import pyperclip

from actions.input_sicuro import guardia_testo
from core.pigro import pyautogui
from core.tastiera import scrivi

# Prima di scrivere: il tempo di lasciare il primo piano alla finestra giusta.
PAUSA_PRIMA_DI_SCRIVERE_S = 1.0
SCORRIMENTO_MASSIMO = 3000
# Ogni pressione del tasto del volume di Windows vale 2 punti su 100.
PUNTI_PER_TASTO = 2

SITI = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "wikipedia": "https://it.wikipedia.org",
}
RICERCHE = {
    "google": "https://www.google.com/search?q={}",
    "youtube": "https://www.youtube.com/results?search_query={}",
    "wikipedia": "https://it.wikipedia.org/w/index.php?search={}",
}
# Quello che i tasti multimediali sanno fare, nei modi in cui lo dice il modello.
TASTI_MUSICA = {
    "playpause": {"play_pausa", "pausa", "play", "pause", "stop", "toggle", "riprendi"},
    "nexttrack": {"prossimo", "prossima", "avanti", "next", "skip", "successiva"},
    "prevtrack": {"precedente", "indietro", "prev", "previous", "back"},
}


def apri_nel_browser(indirizzo: str) -> None:
    """Il browser predefinito. Le prove lo sostituiscono."""
    webbrowser.open(indirizzo)


# ── tastiera ─────────────────────────────────────────────────────────

def digita_testo(testo: str) -> str:
    """Scrive `testo` nella finestra in primo piano e preme Invio (in un terminale, la riga parte)."""
    fermati = guardia_testo("digita_testo", testo)
    if fermati:
        return fermati
    time.sleep(PAUSA_PRIMA_DI_SCRIVERE_S)
    try:
        scrivi(testo)     # tutto insieme, accenti compresi (core/tastiera.py)
    except OSError as e:
        return f"Non sono riuscito a scrivere: {e}."
    pyautogui.press("enter")
    return f"Ho scritto «{testo}» e premuto Invio."


# ── mouse ────────────────────────────────────────────────────────────

def muovi_e_clicca(x: int, y: int, doppio_clic: bool = False) -> str:
    try:
        x, y = int(x), int(y)
    except (TypeError, ValueError):
        return "Le coordinate devono essere numeri."
    larghezza, altezza = pyautogui.size()
    if not (0 <= x < larghezza and 0 <= y < altezza):
        return f"({x}, {y}) è fuori dallo schermo, che è {larghezza}x{altezza}."
    pyautogui.moveTo(x, y, duration=0.3)
    pyautogui.click(clicks=2 if doppio_clic else 1)
    return f"{'Doppio clic' if doppio_clic else 'Clic'} in ({x}, {y})."


def scorri_pagina(direzione: str, quantita: int = 100) -> str:
    verso = str(direzione or "").strip().lower()
    if verso in ("giu", "giù", "down", "basso", "sotto"):
        segno, detto = -1, "giù"
    elif verso in ("su", "up", "alto", "sopra"):
        segno, detto = 1, "su"
    else:
        return f"Scorro «su» o «giù», non «{direzione}»."
    try:
        quanto = max(1, min(SCORRIMENTO_MASSIMO, int(quantita)))
    except (TypeError, ValueError):
        quanto = 100
    pyautogui.scroll(segno * quanto)
    return f"Scorso {detto} di {quanto}."


# ── suono ────────────────────────────────────────────────────────────

def regola_volume(azione: str, valore: int = 10) -> str:
    """'su' e 'giu' di `valore` punti (su 100), 'muto' accende o spegne il muto."""
    cosa = str(azione or "").strip().lower()
    if cosa in ("muto", "mute", "silenzio"):
        pyautogui.press("volumemute")
        return "Muto acceso o spento."
    tasto = {"su": "volumeup", "alza": "volumeup", "up": "volumeup",
             "giu": "volumedown", "giù": "volumedown", "abbassa": "volumedown", "down": "volumedown"}.get(cosa)
    if tasto is None:
        return f"Il volume va «su», «giu» o «muto», non «{azione}»."
    try:
        punti = max(PUNTI_PER_TASTO, min(100, int(valore)))
    except (TypeError, ValueError):
        punti = 10
    pyautogui.press(tasto, presses=punti // PUNTI_PER_TASTO)
    return f"Volume {'alzato' if tasto == 'volumeup' else 'abbassato'} di {punti}."


def controlla_musica(comando: str) -> str:
    """Pausa, avanti, indietro su quello che sta suonando. Scegliere cosa suonare non si puo' da qui."""
    detto = str(comando or "").strip().lower()
    tasto = next((t for t, modi in TASTI_MUSICA.items() if detto in modi), None)
    if tasto is None:
        # Un titolo o un artista: premere play riprenderebbe l'ultima cosa
        # ascoltata, che e' proprio quello che l'utente non ha chiesto.
        return (f"«{comando}» non è un comando del lettore: con i tasti della musica posso mettere in pausa, "
                "riprendere o cambiare traccia. Per una canzone o un artista preciso serve lo strumento spotify.")
    pyautogui.press(tasto)
    return {"playpause": "Pausa o ripresa.", "nexttrack": "Traccia dopo.", "prevtrack": "Traccia prima."}[tasto]


# ── web ──────────────────────────────────────────────────────────────

def apri_sito_web(url: str) -> str:
    detto = str(url or "").strip()
    indirizzo = SITI.get(detto.lower(), detto)
    if not indirizzo:
        return "Dimmi quale sito aprire."
    if "://" not in indirizzo:
        indirizzo = "https://" + indirizzo
    parti = urlsplit(indirizzo)
    # Un host vero ha un punto: «javascript:alert(1)» con https:// davanti non ce l'ha.
    host = parti.hostname or ""
    if parti.scheme not in ("http", "https") or not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+|localhost", host):
        return f"«{detto}» non è l'indirizzo di un sito: apro solo pagine http e https."
    apri_nel_browser(indirizzo)
    return f"Ho aperto {indirizzo}."


def ricerca_rapida(motore: str, query: str) -> str:
    dove = str(motore or "google").strip().lower()
    dove = dove if dove in RICERCHE else "google"
    if not str(query or "").strip():
        return "Dimmi cosa cercare."
    apri_nel_browser(RICERCHE[dove].format(quote_plus(str(query).strip())))
    return f"Ho cercato «{str(query).strip()}» su {dove.capitalize()}."


# ── appunti ──────────────────────────────────────────────────────────

def leggi_appunti() -> str:
    testo = pyperclip.paste()
    if not (testo or "").strip():
        return "Negli appunti non c'è testo."
    return f"Negli appunti c'è:\n{testo}"


def scrivi_appunti(testo: str) -> str:
    """Mette `testo` negli appunti. Passa dalla guardia: un comando li' aspetta solo un Ctrl+V."""
    if not testo:
        return "Non mi hai detto cosa mettere negli appunti."
    fermati = guardia_testo("scrivi_appunti", testo, dove="mettere negli appunti")
    if fermati:
        return fermati
    pyperclip.copy(testo)
    return f"Negli appunti adesso c'è «{testo}»."
