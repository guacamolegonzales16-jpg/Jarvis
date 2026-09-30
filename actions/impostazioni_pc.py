"""Un comando al computer: lo strumento `computer_settings`.

Volume, luminosita', schermo, finestre, schede, zoom, appunti, tasti,
scrivere, tema scuro, Wi-Fi, bloccare, riavviare, spegnere, chiudere
un'app. Una richiesta arriva con `action` (e `value`), o solo con
`description` a parole: allora l'azione si capisce prima dalle parole note
(`capisci`, subito), e solo se non basta da Gemini (`dal_modello`).

**Tutto quello che preme tasti o scrive passa dalla guardia** di
actions/input_sicuro.py, come `computer_control`: in un terminale, con
Win+R o con un testo che contiene comandi un tasto e' un comando, e li'
si chiede un si' all'utente. Prima `type_text`, `press_key` e `open_run`
di questo strumento la saltavano: "apri Esegui" e poi "scrivi powershell…"
e "premi Invio" arrivavano a eseguire un comando senza domande.

Chiudere un'app, riavviare e spegnere chiedono un si' a voce prima di
arrivare qui (core/azioni_irreversibili.py, che usa `risolvi_azione`).

I tasti multimediali (volume, play/pausa) si mandano con keybd_event: e'
istantaneo, e il volume a un valore preciso si fa scendendo a zero e
risalendo di due punti per tasto, com'e' il passo di Windows.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import unicodedata
from typing import Any

from core.pigro import pyautogui

# Le scorciatoie di Windows: azione -> tasti.
SCORCIATOIE: dict[str, tuple[str, ...]] = {
    "close_window": ("ctrl", "w"), "close_tab": ("ctrl", "w"), "new_tab": ("ctrl", "t"),
    "next_tab": ("ctrl", "tab"), "prev_tab": ("ctrl", "shift", "tab"), "full_screen": ("f11",),
    "minimize": ("win", "down"), "maximize": ("win", "up"), "snap_left": ("win", "left"),
    "snap_right": ("win", "right"), "switch_window": ("alt", "tab"), "show_desktop": ("win", "d"),
    "focus_search": ("ctrl", "l"), "refresh_page": ("f5",), "go_back": ("alt", "left"),
    "go_forward": ("alt", "right"), "zoom_in": ("ctrl", "+"), "zoom_out": ("ctrl", "-"), "zoom_reset": ("ctrl", "0"),
    "find_on_page": ("ctrl", "f"), "scroll_top": ("ctrl", "home"), "scroll_bottom": ("ctrl", "end"),
    "page_up": ("pageup",), "page_down": ("pagedown",), "copy": ("ctrl", "c"), "paste": ("ctrl", "v"),
    "cut": ("ctrl", "x"), "undo": ("ctrl", "z"), "redo": ("ctrl", "y"), "select_all": ("ctrl", "a"),
    "save": ("ctrl", "s"), "enter": ("enter",), "escape": ("esc",), "screenshot": ("win", "shift", "s"),
    "open_run": ("win", "r"), "file_explorer": ("win", "e"),
}
SINONIMI = {
    "fullscreen": "full_screen", "reload": "refresh_page", "unmute": "mute", "toggle_mute": "mute",
    "screen_off": "sleep_display", "play_pause": "pause_video", "quit_app": "close_app",
    "close_application": "close_app", "kill_app": "close_app", "write_on_screen": "type_text", "type": "type_text",
    "write": "type_text", "refresh_n": "reload_n", "reload_page_n": "reload_n",
}
SPECIALI = ("volume_up", "volume_down", "mute", "volume_set", "brightness_up", "brightness_down", "sleep_display",
            "pause_video", "close_app", "task_manager", "reload_n", "scroll_up", "scroll_down", "lock_screen",
            "open_settings", "dark_mode", "toggle_wifi", "restart", "shutdown", "type_text", "press_key")
AZIONI = tuple(sorted({*SCORCIATOIE, *SPECIALI}))

# Le frasi piu' comuni, riconosciute senza chiedere a Gemini: (parole, azione).
FRASI: tuple[tuple[tuple[str, ...], str], ...] = (
    (("alza il volume", "volume su", "piu forte", "aumenta il volume"), "volume_up"),
    (("abbassa il volume", "volume giu", "piu piano", "diminuisci il volume"), "volume_down"),
    (("togli il muto", "muto", "silenzia", "togli l'audio"), "mute"),
    (("alza la luminosita", "piu luminoso", "aumenta la luminosita"), "brightness_up"),
    (("abbassa la luminosita", "meno luminoso", "diminuisci la luminosita"), "brightness_down"),
    (("schermo intero",), "full_screen"), (("riduci a icona", "minimizza"), "minimize"),
    (("ingrandisci la finestra", "massimizza"), "maximize"), (("mostra il desktop",), "show_desktop"),
    (("blocca il computer", "blocca il pc", "blocca lo schermo"), "lock_screen"),
    (("spegni lo schermo",), "sleep_display"), (("tema scuro", "modalita scura", "dark mode"), "dark_mode"),
    (("gestione attivita", "task manager"), "task_manager"), (("impostazioni di windows", "apri le impostazioni"), "open_settings"),
    (("riavvia il computer", "riavvia il pc"), "restart"), (("spegni il computer", "spegni il pc"), "shutdown"),
    (("nuova scheda",), "new_tab"), (("chiudi la scheda",), "close_tab"), (("ricarica la pagina", "aggiorna la pagina"), "refresh_page"),
    (("fai uno screenshot", "cattura lo schermo"), "screenshot"), (("metti in pausa", "pausa il video", "riprendi il video"), "pause_video"),
)

VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP, VK_MEDIA_PLAY_PAUSE = 0xAD, 0xAE, 0xAF, 0xB3


class ImpostazioniError(ValueError):
    pass


def _piano(testo: str) -> str:
    return " ".join(unicodedata.normalize("NFKD", testo).encode("ascii", "ignore").decode().lower().split())


def normalizza(azione: Any) -> str:
    nome = str(azione or "").strip().lower().replace(" ", "_").replace("-", "_")
    return SINONIMI.get(nome, nome)


# ══════════════════════════════════════════════════════════════════════
#  Capire l'azione dalle parole
# ══════════════════════════════════════════════════════════════════════

def capisci(descrizione: str) -> dict[str, Any] | None:
    """Le frasi note, senza Gemini. "chiudi Discord" -> close_app con value Discord."""
    frase = _piano(descrizione)
    chiudi = re.fullmatch(r"(?:chiudi|termina|esci da)\s+(?!la scheda|la finestra|questa)(.+)", frase)
    if chiudi:
        return {"action": "close_app", "value": descrizione.strip().split(maxsplit=1)[1].removeprefix("da ").strip()}
    volume = re.search(r"volume (?:a|al) (\d{1,3})", frase)
    if volume:
        return {"action": "volume_set", "value": int(volume.group(1))}
    for parole, azione in FRASI:
        if any(p in frase for p in parole):
            return {"action": azione, "value": None}
    return None


def dal_modello(descrizione: str) -> dict[str, Any]:
    """Quando le parole note non bastano: Gemini sceglie fra le azioni. Le prove la sostituiscono."""
    from google.genai import types

    from core.client_ia import client_genai

    risposta = client_genai(15_000).models.generate_content(
        model="gemini-3.1-flash-lite",
        contents=(f"Comando dell'utente: «{descrizione}». Scegli l'azione migliore fra: {', '.join(AZIONI)}. "
                  'JSON: {"action": "...", "value": ...}; value e\' il volume 0-100 per volume_set, il testo per '
                  "type_text, il tasto per press_key, quante volte per reload_n, il nome dell'app per close_app "
                  "(null = la finestra davanti), altrimenti null."),
        config=types.GenerateContentConfig(response_mime_type="application/json"))
    try:
        dati = json.loads(risposta.text or "{}")
    except ValueError:
        return {"action": "", "value": None}
    return dati if isinstance(dati, dict) else {"action": "", "value": None}


def risolvi_azione(params: dict[str, Any]) -> dict[str, Any]:
    """I parametri con `action` (e `value`) ricavati da `description` se mancavano.

    main.py la chiama prima del controllo delle azioni irreversibili: con la
    sola descrizione, "chiudi Discord" non si riconoscerebbe come una
    chiusura. computer_settings() trova poi l'azione gia' scritta.
    """
    p = dict(params or {})
    descrizione = str(p.get("description") or "").strip()
    if str(p.get("action") or "").strip() or not descrizione:
        return p
    capita = capisci(descrizione)
    if capita is None:
        try:
            capita = dal_modello(descrizione)
        except Exception as e:  # noqa: BLE001 — Gemini giu': si dice che non si e' capito
            print(f"[Impostazioni] azione non capita da Gemini: {type(e).__name__}: {e}")
            capita = {"action": "", "value": None}
    p["action"] = str(capita.get("action") or "")
    if p.get("value") is None:
        p["value"] = capita.get("value")
    return p


# ══════════════════════════════════════════════════════════════════════
#  Le azioni vere
# ══════════════════════════════════════════════════════════════════════

def tasto_multimediale(vk: int, volte: int = 1) -> None:
    """Le prove la sostituiscono."""
    import ctypes

    for _ in range(volte):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 0x0002, 0)


def luminosita(di_quanto: int) -> str:
    """La luminosita' dello schermo interno (i portatili), via WMI. Gli schermi esterni non la espongono."""
    import win32com.client

    wmi = win32com.client.GetObject("winmgmts:\\\\.\\root\\WMI")
    attuali = list(wmi.ExecQuery("SELECT CurrentBrightness FROM WmiMonitorBrightness"))
    metodi = list(wmi.ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods"))
    if not attuali or not metodi:
        return "Questo schermo non lascia cambiare la luminosità da Windows (succede con i monitor esterni)."
    nuova = max(0, min(100, int(attuali[0].CurrentBrightness) + di_quanto))
    metodi[0].WmiSetBrightness(1, nuova)
    return f"Luminosità al {nuova}%."


def tema_scuro() -> str:
    import ctypes
    import winreg

    chiave = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, chiave, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
        chiaro = int(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
        for nome in ("AppsUseLightTheme", "SystemUsesLightTheme"):
            winreg.SetValueEx(k, nome, 0, winreg.REG_DWORD, 0 if chiaro else 1)
    # WM_SETTINGCHANGE "ImmersiveColorSet": le finestre aperte cambiano tema subito.
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 1000, None)
    return "Tema scuro attivato." if chiaro else "Tema chiaro attivato."


def programma(comando: list[str]) -> subprocess.CompletedProcess[str]:
    """Un comando di sistema fisso (mai con parti dal modello). Le prove lo sostituiscono."""
    return subprocess.run(comando, capture_output=True, text=True, timeout=20)


def wifi() -> str:
    stato = programma(["netsh", "interface", "show", "interface"]).stdout
    riga = next((r for r in stato.splitlines() if re.search(r"wi-?fi|wireless|wlan", r, re.IGNORECASE)), "")
    if not riga:
        return "Non trovo una scheda Wi-Fi su questo computer."
    nome = re.split(r"\s{2,}", riga.strip())[-1]
    acceso = bool(re.search(r"\b(enabled|abilitat)", riga, re.IGNORECASE))
    fatto = programma(["netsh", "interface", "set", "interface", f"name={nome}",
                       f"admin={'disabled' if acceso else 'enabled'}"])
    if fatto.returncode != 0:
        return ("Windows non mi lascia accendere o spegnere il Wi-Fi: serve l'amministratore. Si fa dal pannello "
                "delle impostazioni rapide (Win+A).")
    return "Wi-Fi spento." if acceso else "Wi-Fi acceso."


def _guardia_tasti(azione: str, tasti: tuple[str, ...]) -> str | None:
    from actions.input_sicuro import guardia_tasti
    return guardia_tasti(f"computer_settings:{azione}", "+".join(tasti))


def _esegui(azione: str, valore: Any, p: dict[str, Any]) -> str:
    if azione in SCORCIATOIE:
        tasti = SCORCIATOIE[azione]
        fermati = _guardia_tasti(azione, tasti)
        if fermati:
            return fermati
        pyautogui.hotkey(*tasti)
        return f"Fatto ({'+'.join(tasti)})."
    if azione == "volume_up":
        tasto_multimediale(VK_VOLUME_UP, 5)
        return "Volume più alto."
    if azione == "volume_down":
        tasto_multimediale(VK_VOLUME_DOWN, 5)
        return "Volume più basso."
    if azione == "mute":
        tasto_multimediale(VK_VOLUME_MUTE)
        return "Audio disattivato o riattivato."
    if azione == "volume_set":
        try:
            quanto = max(0, min(100, int(float(valore if valore is not None else 50))))
        except (TypeError, ValueError):
            raise ImpostazioniError("il volume va detto come numero da 0 a 100") from None
        tasto_multimediale(VK_VOLUME_DOWN, 50)
        tasto_multimediale(VK_VOLUME_UP, quanto // 2)
        return f"Volume al {quanto - quanto % 2}%."
    if azione in ("brightness_up", "brightness_down"):
        return luminosita(10 if azione == "brightness_up" else -10)
    if azione == "sleep_display":
        import ctypes
        ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)
        return "Schermo spento: si riaccende muovendo il mouse."
    if azione == "pause_video":
        tasto_multimediale(VK_MEDIA_PLAY_PAUSE)
        return "Play/pausa."
    if azione == "close_app":
        from actions.app_closer import chiudi_app, chiudi_finestra_in_primo_piano
        nome = str(valore or p.get("app_name") or "").strip()
        forza = str(p.get("force", "")).lower() in ("true", "1", "yes")
        return chiudi_app(nome, forza=forza) if nome else chiudi_finestra_in_primo_piano()
    if azione == "task_manager":
        subprocess.Popen(["taskmgr.exe"])
        return "Ho aperto Gestione attività."
    if azione == "reload_n":
        volte = max(1, min(20, int(valore or 1)))
        fermati = _guardia_tasti(azione, ("f5",))
        if fermati:
            return fermati
        for _ in range(volte):
            pyautogui.press("f5")
            time.sleep(0.8)
        return f"Ho ricaricato la pagina {volte} volte."
    if azione in ("scroll_up", "scroll_down"):
        quanto = max(50, min(5000, int(valore or 500)))
        pyautogui.scroll(quanto if azione == "scroll_up" else -quanto)
        return "Ho fatto scorrere."
    if azione == "lock_screen":
        import ctypes
        ctypes.windll.user32.LockWorkStation()
        return "Computer bloccato."
    if azione == "open_settings":
        os.startfile("ms-settings:")  # type: ignore[attr-defined]  # solo Windows
        return "Ho aperto le impostazioni di Windows."
    if azione == "dark_mode":
        return tema_scuro()
    if azione == "toggle_wifi":
        return wifi()
    if azione in ("restart", "shutdown"):
        fatto = programma(["shutdown", "/r" if azione == "restart" else "/s", "/t", "10"])
        if fatto.returncode != 0:
            return f"Windows non ha accettato: {(fatto.stderr or fatto.stdout).strip()[:120]}"
        return ("Il computer si riavvia fra 10 secondi." if azione == "restart"
                else "Il computer si spegne fra 10 secondi.")
    if azione == "type_text":
        testo = str(valore or p.get("text") or "")
        if not testo.strip():
            raise ImpostazioniError("non mi hai detto che cosa scrivere")
        from actions.input_sicuro import guardia_testo
        fermati = guardia_testo("computer_settings:type_text", testo)
        if fermati:
            return fermati
        invio = str(p.get("press_enter", "false")).lower() in ("true", "1", "yes")
        if invio:
            fermati = _guardia_tasti("type_text", ("enter",))
            if fermati:
                return fermati
        from core.tastiera import scrivi
        scrivi(testo)
        if invio:
            time.sleep(0.1)
            pyautogui.press("enter")
        return f"Ho scritto: {testo[:80]}"
    if azione == "press_key":
        tasto = str(valore or p.get("key") or "").strip().lower()
        if not tasto:
            raise ImpostazioniError("non mi hai detto quale tasto")
        fermati = _guardia_tasti(azione, (tasto,))
        if fermati:
            return fermati
        pyautogui.press(tasto)
        return f"Ho premuto {tasto}."
    return f"Non conosco l'azione «{azione}»."


def computer_settings(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    p = risolvi_azione(parameters or {})
    azione = normalizza(p.get("action"))
    if not azione:
        return "Non ho capito che cosa fare sul computer."
    if not pyautogui and azione not in ("close_app", "lock_screen", "open_settings", "dark_mode", "toggle_wifi",
                                        "restart", "shutdown", "task_manager", "brightness_up", "brightness_down"):
        return "Manca PyAutoGUI: pip install -r requirements.txt"
    if player is not None:
        player.write_log(f"[Impostazioni] {azione}")
    try:
        return _esegui(azione, p.get("value"), p)
    except ImpostazioniError as e:
        return f"Non l'ho fatto: {e}."
