# pyautogui pesa 174 ms all'avvio e serve solo se si clicca
# davvero: si carica al primo uso (vedi core/pigro.py).
from core.pigro import pyautogui
import time
import urllib.parse
import webbrowser

import pyperclip

from actions.input_sicuro import guardia_testo
from core.tastiera import scrivi

def digita_testo(testo: str):
    """
    Questa funzione fa sì che V.O.I.D. digiti del testo sulla tastiera
    e prema 'Invio' subito dopo.

    Il testo lo propone il modello, che però legge anche pagine web e
    schermate: prima di premere un tasto passa dalla guardia di
    `input_sicuro` (comandi di sistema, terminale in primo piano). Da
    notare che qui l'Invio è automatico — in un terminale la riga non
    resta scritta, parte.
    """
    fermati = guardia_testo("digita_testo", testo)
    if fermati:
        return fermati

    # Diamo un secondo di tempo prima di iniziare a digitare
    time.sleep(1)

    # Il testo intero in un colpo, accenti compresi (core/tastiera.py).
    # Prima era pyautogui.write a 50 ms per carattere, che le lettere
    # accentate le saltava in silenzio: "perché è così" → "perch  cos".
    try:
        scrivi(testo)
    except OSError as e:
        return f"Non sono riuscito a digitare: {e}."

    # Preme il tasto Invio
    pyautogui.press('enter')
    return f"Ho digitato per te: '{testo}'"
def muovi_e_clicca(x: int, y: int, doppio_clic: bool = False):
    """
    Muove il mouse alle coordinate pixel (x, y) e fa un clic o un doppio clic.
    """
    # Sposta il mouse in modo fluido verso le coordinate
    pyautogui.moveTo(x, y, duration=0.5)
    
    if doppio_clic:
        pyautogui.doubleClick()
        return f"Ho fatto doppio clic alle coordinate X: {x}, Y: {y}"
    else:
        pyautogui.click()
        return f"Ho cliccato alle coordinate X: {x}, Y: {y}"

def scorri_pagina(direzione: str, quantita: int = 100):
    """
    Scorre la finestra attiva verso l'alto ('su') o verso il basso ('giu').
    """
    # Se direzione è "giu", usiamo un valore negativo per scrollare verso il basso
    click_scroll = -quantita if direzione.lower() == "giu" else quantita
    pyautogui.scroll(click_scroll)
    return f"Ho scorso la pagina verso {direzione} di {quantita} unità."

def regola_volume(azione: str, valore: int = 10):
    """
    Regola il volume del sistema.
    'su' -> aumenta il volume
    'giu' -> abbassa il volume
    'muto' -> attiva/disattiva il muto
    """
    azione_pulita = azione.lower()
    
    if azione_pulita == "muto":
        pyautogui.press("volumemute")
        return "Audio disattivato/attivato."
        
    # Calcola quanti scatti di volume fare (ogni scatto di solito è di 2 unità)
    ripetizioni = max(1, valore // 2)
    
    if azione_pulita == "su":
        for _ in range(ripetizioni):
            pyautogui.press("volumeup")
        return f"Volume aumentato di {valore} unità."
        
    elif azione_pulita == "giu":
        for _ in range(ripetizioni):
            pyautogui.press("volumedown")
        return f"Volume abbassato di {valore} unità."
        
    return "Azione volume non riconosciuta."

# Quello che il tasto multimediale NON puo' fare, per quanto glielo si
# chieda: scegliere. Se arriva qui il titolo di una canzone o il nome di
# un artista, premere play riprende l'ultima cosa ascoltata — che e'
# esattamente cio' che l'utente non aveva chiesto, e sembra un capriccio
# invece che un limite.
def _sembra_una_richiesta_di_contenuto(comando: str) -> bool:
    """True se qui dentro c'e' il nome di qualcosa, non un comando."""
    noti = {
        "play_pausa", "pausa", "play", "pause", "stop", "toggle",
        "prossimo", "avanti", "next", "skip",
        "precedente", "indietro", "prev", "previous", "back",
    }
    return comando.strip().lower() not in noti


def controlla_musica(comando: str):
    """
    Controlla la riproduzione multimediale (Spotify, YouTube, ecc.).
    I comandi supportati sono: 'play_pausa', 'prossimo', 'precedente'.

    Non sa scegliere COSA suonare: per quello serve Spotify collegato.
    """
    cmd = comando.lower()
    if _sembra_una_richiesta_di_contenuto(comando):
        return (f"«{comando}» non e' un comando del lettore: da qui posso "
                "solo mettere in pausa o cambiare traccia. Per far partire "
                "una canzone o un artista in particolare serve lo strumento "
                "spotify.")
    if cmd in ["play_pausa", "pausa", "play"]:
        pyautogui.press("playpause")
        return "Riproduzione messa in pausa o avviata."
    elif cmd in ["prossimo", "avanti", "next"]:
        pyautogui.press("nexttrack")
        return "Traccia successiva avviata."
    elif cmd in ["precedente", "indietro", "prev"]:
        pyautogui.press("prevtrack")
        return "Traccia precedente avviata."
        
    return f"Comando musica '{comando}' non riconosciuto."

def apri_sito_web(url: str):
    """
    Aperto un URL specifico o un sito web predefinito (es. 'youtube', 'google', 'github').
    """
    url_pulito = url.lower().strip()
    
    # Scorciatoie intelligenti per i siti più comuni
    siti = {
        "youtube": "https://www.youtube.com",
        "google": "https://www.google.com",
        "github": "https://github.com",
        "gmail": "https://mail.google.com",
        "wikipedia": "https://it.wikipedia.org"
    }
    
    # Se l'utente ha detto il nome di una scorciatoia, usa l'URL corrispondente
    target_url = siti.get(url_pulito, url)
    
    # Se non inizia con http, aggiungilo per sicurezza
    if not target_url.startswith("http://") and not target_url.startswith("https://"):
        target_url = "https://" + target_url
        
    webbrowser.open(target_url)
    return f"Ho aperto il sito web: {target_url}"

def ricerca_rapida(motore: str, query: str):
    """
    Effettua una ricerca rapida su Google, YouTube o Wikipedia.
    """
    motore_pulito = motore.lower().strip()
    query_codificata = urllib.parse.quote(query)
    
    if motore_pulito == "youtube":
        url = f"https://www.youtube.com/results?search_query={query_codificata}"
    elif motore_pulito == "wikipedia":
        url = f"https://it.wikipedia.org/w/index.php?search={query_codificata}"
    else:
        # Default su Google
        url = f"https://www.google.com/search?q={query_codificata}"
        
    webbrowser.open(url)
    return f"Ho cercato '{query}' su {motore_pulito}."

def leggi_appunti():
    """
    Legge il testo attualmente memorizzato negli appunti (clipboard).
    """
    testo = pyperclip.paste()
    if testo and testo.strip():
        return f"Contenuto degli appunti:\n{testo}"
    return "Gli appunti sono vuoti o non contengono testo leggibile."

def scrivi_appunti(testo: str):
    """
    Scrive o copia un testo specifico all'interno degli appunti.

    Anche gli appunti passano dalla guardia: un comando messo lì dentro
    aspetta solo un Ctrl+V — che può darlo il modello con un altro tool,
    o l'utente senza sapere cosa ci ha trovato.
    """
    if not testo:
        return "Nessun testo fornito da inserire negli appunti."
    fermati = guardia_testo("scrivi_appunti", testo, dove="mettere negli appunti")
    if fermati:
        return fermati
    pyperclip.copy(testo)
    return f"Ho copiato negli appunti: '{testo}'"
