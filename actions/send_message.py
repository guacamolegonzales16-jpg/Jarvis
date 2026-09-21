import subprocess
import time
from typing import Any, cast

# pyautogui pesa 174 ms all'avvio e serve solo se si clicca davvero:
# si carica al primo uso. FAILSAFE e PAUSE stanno in core/pigro.py.
from core.pigro import PYAUTOGUI_C_E as _PYAUTOGUI, pyautogui

try:
    import pyperclip
    _PYPERCLIP = True
except ImportError:
    pyperclip = cast(Any, None)
    _PYPERCLIP = False

def _get_os() -> str:
    """Il sistema su cui si sta girando, secondo la configurazione.

    Passa da config: là la lettura è messa in memoria, e il valore
    predefinito è il sistema vero invece di "windows" a occhi chiusi.
    """
    try:
        from config import get_os
        return get_os()
    except Exception:
        return "windows"


def _require_pyautogui():
    if not _PYAUTOGUI:
        raise RuntimeError("PyAutoGUI non è installato. Si installa con: pip install pyautogui")


def _paste_text(text: str) -> None:
    _require_pyautogui()

    os_name = _get_os()
    paste_hotkey = ("command", "v") if os_name == "mac" else ("ctrl", "v")

    if _PYPERCLIP:
        pyperclip.copy(text)
        time.sleep(0.15)
        pyautogui.hotkey(*paste_hotkey)
        time.sleep(0.1)
    else:
        pyautogui.write(text, interval=0.03)


def _clear_and_paste(text: str) -> None:
    _require_pyautogui()
    os_name = _get_os()
    select_all = ("command", "a") if os_name == "mac" else ("ctrl", "a")
    pyautogui.hotkey(*select_all)
    time.sleep(0.1)
    pyautogui.press("delete")
    time.sleep(0.1)
    _paste_text(text)

# ── Finestre già aperte ──────────────────────────────────────────────────
# Riaprire un'applicazione che è già lì non è solo inelegante: passare
# ogni volta dal menu Start costa quasi quattro secondi, a volte apre una
# seconda copia e, se il menu non risponde, il nome del destinatario
# finisce digitato in qualunque cosa avesse il fuoco.

try:
    import win32con
    import win32gui
    _WIN32 = True
except ImportError:
    win32con = cast(Any, None)
    win32gui = cast(Any, None)
    _WIN32 = False

# Una scheda del browser intitolata "WhatsApp Web" vale come ultima
# risorsa, non come prima scelta: l'applicazione vera si comanda meglio.
_BROWSER = (
    "google chrome", "mozilla firefox", "microsoft edge", "opera",
    "brave", "chromium", "vivaldi",
)


def _finestre() -> list[tuple[int, str]]:
    """Finestre visibili con un titolo, così come le vede l'utente."""
    if not _WIN32:
        return []
    trovate: list[tuple[int, str]] = []

    def raccogli(hwnd: int, _) -> None:
        if not win32gui.IsWindowVisible(hwnd):
            return
        titolo = win32gui.GetWindowText(hwnd)
        if not titolo.strip():
            return
        sinistra, alto, destra, basso = win32gui.GetWindowRect(hwnd)
        if destra - sinistra < 200 or basso - alto < 200:
            return          # finestre di servizio, non hanno interfaccia
        trovate.append((hwnd, titolo))

    try:
        win32gui.EnumWindows(raccogli, None)
    except Exception:
        return []
    return trovate


def _punteggio(titolo: str, app: str) -> int:
    """Quanto una finestra somiglia all'applicazione cercata. 0 = niente."""
    t = titolo.strip().lower()
    a = app.strip().lower()
    if not a or a not in t:
        return 0
    if t == a:
        return 3                                   # "WhatsApp"
    if any(b in t for b in _BROWSER):
        return 1                                   # "WhatsApp Web — Opera"
    if t.endswith(f"- {a}") or t.startswith(f"{a} "):
        return 2                                   # "#canale - Discord"
    return 2


def _cerca_finestra(app: str) -> int | None:
    """Handle della finestra aperta che meglio corrisponde, se c'è."""
    candidate = [(_punteggio(t, app), h) for h, t in _finestre()]
    candidate = [c for c in candidate if c[0] > 0]
    if not candidate:
        return None
    return max(candidate)[1]


def _in_primo_piano() -> str:
    if not _WIN32:
        return ""
    try:
        return win32gui.GetWindowText(win32gui.GetForegroundWindow())
    except Exception:
        return ""


def _porta_avanti(hwnd: int) -> bool:
    """Porta la finestra in primo piano e verifica che ci sia arrivata."""
    if not _WIN32:
        return False
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        # Windows nega il primo piano a un processo che non ha l'ultimo
        # input dell'utente. Un tasto neutro basta a farci passare.
        if _PYAUTOGUI:
            pyautogui.press("alt")
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass                # il controllo qui sotto dice com'è finita

    for _ in range(12):
        try:
            if win32gui.GetForegroundWindow() == hwnd:
                return True
        except Exception:
            return False
        time.sleep(0.12)
    return False


def _attiva_o_avvia(app_name: str) -> str:
    """'attivata' se era già aperta, 'avviata' se l'ha aperta ora, '' se no."""
    hwnd = _cerca_finestra(app_name)
    if hwnd is not None and _porta_avanti(hwnd):
        print(f"[SendMessage] 🪟 {app_name} era già aperta")
        return "attivata"

    if not _open_app(app_name):
        return ""

    # Dopo l'avvio la finestra non c'è subito: si aspetta che compaia
    # invece di digitare nel vuoto.
    for _ in range(20):
        hwnd = _cerca_finestra(app_name)
        if hwnd is not None and _porta_avanti(hwnd):
            return "avviata"
        time.sleep(0.25)
    return "avviata" if not _WIN32 else ""


def _fuoco_giusto(app_name: str) -> bool:
    """Su Windows si controlla davvero dove finiranno i tasti."""
    if not _WIN32:
        return True
    return _punteggio(_in_primo_piano(), app_name) > 0


def _open_app(app_name: str) -> bool:
    _require_pyautogui()
    os_name = _get_os()

    try:
        if os_name == "windows":
            pyautogui.press("win")
            time.sleep(0.5)
            _paste_text(app_name)
            time.sleep(0.6)
            pyautogui.press("enter")
            time.sleep(2.5)
            return True

        elif os_name == "mac":
            result = subprocess.run(
                ["open", "-a", app_name],
                capture_output=True, text=True, timeout=10,
            )
            if result.returncode != 0:
                result = subprocess.run(
                    ["open", "-a", f"{app_name}.app"],
                    capture_output=True, text=True, timeout=10,
                )
            time.sleep(2.5)
            return result.returncode == 0

        else: 
            launched = False
            for launcher in [
                ["gtk-launch", app_name.lower()],
                [app_name.lower()],
            ]:
                try:
                    subprocess.Popen(
                        launcher,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    launched = True
                    break
                except FileNotFoundError:
                    continue
            time.sleep(2.5)
            return launched

    except Exception as e:
        print(f"[SendMessage] ⚠️ Could not open {app_name}: {e}")
        return False


def _open_browser_url(url: str) -> bool:
    import webbrowser
    try:
        webbrowser.open(url)
        time.sleep(4.0) 
        return True
    except Exception as e:
        print(f"[SendMessage] ⚠️ Could not open browser: {e}")
        return False

def _search_in_app(query: str) -> None:
    _require_pyautogui()
    os_name = _get_os()
    search_hotkey = ("command", "f") if os_name == "mac" else ("ctrl", "f")

    pyautogui.hotkey(*search_hotkey)
    time.sleep(0.5)
    _clear_and_paste(query)
    time.sleep(1.0)

def _desktop_send(app_name: str, receiver: str, message: str) -> str:
    stato = _attiva_o_avvia(app_name)
    if not stato:
        return f"Non riesco ad aprire {app_name}."

    # Un'applicazione già aperta è pronta subito; una appena avviata ha
    # ancora la finestra da disegnare.
    time.sleep(0.4 if stato == "attivata" else 1.0)

    # Da qui in poi si digita: se il fuoco non è dove crediamo, il nome del
    # destinatario e il messaggio finirebbero in un'altra finestra.
    if not _fuoco_giusto(app_name):
        return (f"{app_name} non è in primo piano: non ho scritto niente, "
                "per non mandare il messaggio nella finestra sbagliata.")

    _search_in_app(receiver)
    pyautogui.press("enter")
    time.sleep(0.8)

    _paste_text(message)
    time.sleep(0.2)
    pyautogui.press("enter")
    time.sleep(0.3)
    return f"Messaggio mandato a {receiver} su {app_name}."

def _send_whatsapp(receiver: str, message: str) -> str:
    return _desktop_send("WhatsApp", receiver, message)

def _send_telegram(receiver: str, message: str) -> str:
    return _desktop_send("Telegram", receiver, message)

def _send_signal(receiver: str, message: str) -> str:
    return _desktop_send("Signal", receiver, message)


def _send_discord(receiver: str, message: str) -> str:
    return _desktop_send("Discord", receiver, message)


def _send_instagram(receiver: str, message: str) -> str:
    _require_pyautogui()

    if not _open_browser_url("https://www.instagram.com/direct/new/"):
        return "Non riesco ad aprire Instagram nel browser."

    _paste_text(receiver)
    time.sleep(1.5)

    pyautogui.press("down")
    time.sleep(0.3)
    pyautogui.press("enter")   
    time.sleep(0.4)

    for _ in range(4):
        pyautogui.press("tab")
        time.sleep(0.15)
    pyautogui.press("enter")
    time.sleep(2.0)

    _paste_text(message)
    time.sleep(0.2)
    pyautogui.press("enter")
    time.sleep(0.3)

    return f"Messaggio mandato a {receiver} su Instagram."


def _send_messenger(receiver: str, message: str) -> str:
    _require_pyautogui()

    if not _open_browser_url("https://www.messenger.com/"):
        return "Non riesco ad aprire Messenger nel browser."


    _search_in_app(receiver)
    time.sleep(0.5)
    pyautogui.press("down")
    time.sleep(0.3)
    pyautogui.press("enter")
    time.sleep(1.0)

    _paste_text(message)
    time.sleep(0.2)
    pyautogui.press("enter")
    time.sleep(0.3)

    return f"Messaggio mandato a {receiver} su Messenger."

_PLATFORM_MAP = [
    ({"whatsapp", "wp", "wapp"},              _send_whatsapp),
    ({"telegram", "tg"},                      _send_telegram),
    ({"instagram", "ig", "insta"},            _send_instagram),
    ({"signal"},                               _send_signal),
    ({"discord"},                              _send_discord),
    ({"messenger", "facebook", "fb"},         _send_messenger),
]


def _resolve_platform(platform_str: str):
    """Sceglie l'applicazione. Le sigle valgono solo se dette da sole.

    Cercare le sigle dentro la parola le fa scattare a sproposito: "ig" sta
    dentro "s-ig-nal", e un messaggio su Signal finiva su Instagram.
    """
    key = "".join(c for c in platform_str.lower() if c.isalpha())

    for keywords, handler in _PLATFORM_MAP:
        if key in keywords:
            return handler

    # Solo i nomi per esteso si cercano dentro la frase, così "mandalo su
    # whatsapp" continua a funzionare senza il rischio delle sigle.
    for keywords, handler in _PLATFORM_MAP:
        if any(len(k) >= 5 and k in key for k in keywords):
            return handler

    return lambda r, m: _desktop_send(platform_str.strip().title(), r, m)


def send_message(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params       = parameters or {}
    receiver     = params.get("receiver", "").strip()
    message_text = params.get("message_text", "").strip()
    platform     = params.get("platform", "whatsapp").strip()

    if not receiver:
        return "Non mi hai detto a chi."
    if not message_text:
        return "Non mi hai detto che cosa scrivere."
    if not _PYAUTOGUI:
        return "PyAutoGUI non è installato: non posso usare mouse e tastiera."

    preview = message_text[:50] + ("…" if len(message_text) > 50 else "")
    print(f"[SendMessage] 📨 {platform} → {receiver}: {preview}")
    if player:
        player.write_log(f"[msg] {platform} → {receiver}")

    try:
        handler = _resolve_platform(platform)
        result  = handler(receiver, message_text)
    except Exception as e:
        result = f"Non riesco a mandare il messaggio: {e}"

    # "mandato" e' la parola delle risposte riuscite (_desktop_send e
    # compagnia). Cercava "sent", e tradotte le risposte in italiano il
    # segno di spunta non sarebbe mai piu' comparso.
    print(f"[SendMessage] {'✅' if 'mandato' in result.lower() else '❌'} {result}")
    if player:
        player.write_log(f"[msg] {result}")

    return result
