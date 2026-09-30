"""Le finestre di Windows: trovarne una per titolo, e portarla davanti.

Lo usano gli strumenti che devono scrivere in un programma preciso
(`computer_control` 'focus_window', i messaggi). Solo win32gui, niente
PowerShell: un titolo che arriva dal modello non diventa mai un comando.

Portare davanti non e' scontato: Windows lo nega a un processo che non ha
ricevuto l'ultimo input dell'utente (e V.O.I.D. lavora mentre l'utente
parla, non mentre tocca la tastiera). Un Alt premuto e lasciato "da
programma" basta a farselo concedere; poi si controlla che la finestra sia
davvero davanti, per un secondo e mezzo, e lo si dice com'e'.
"""

from __future__ import annotations

import time
import unicodedata
from dataclasses import dataclass

ATTESA_PRIMO_PIANO_S = 1.5


@dataclass(frozen=True)
class Finestra:
    hwnd: int
    titolo: str


def _semplice(testo: str) -> str:
    return unicodedata.normalize("NFKD", testo).encode("ascii", "ignore").decode().lower().strip()


def visibili() -> list[Finestra]:
    """Le finestre principali visibili con un titolo, nell'ordine di Windows (davanti prima)."""
    import win32gui

    trovate: list[Finestra] = []

    def guarda(hwnd: int, _: object) -> bool:
        titolo = win32gui.GetWindowText(hwnd)
        if titolo and win32gui.IsWindowVisible(hwnd) and not win32gui.GetParent(hwnd):
            trovate.append(Finestra(hwnd, titolo))
        return True

    win32gui.EnumWindows(guarda, None)
    return trovate


def cerca(parte_del_titolo: str, finestre: list[Finestra] | None = None) -> Finestra | None:
    """La finestra il cui titolo contiene quelle parole (senza maiuscole e accenti); prima quella davanti."""
    cercato = _semplice(parte_del_titolo)
    if not cercato:
        return None
    for f in visibili() if finestre is None else finestre:
        if cercato in _semplice(f.titolo):
            return f
    return None


def _alt_da_programma() -> None:
    import ctypes

    VK_MENU, KEYEVENTF_KEYUP = 0x12, 0x0002
    ctypes.windll.user32.keybd_event(VK_MENU, 0, 0, 0)
    ctypes.windll.user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)


def porta_davanti(hwnd: int) -> bool:
    """Porta davanti la finestra (rimettendola su se e' ridotta a icona). Vero se ci e' arrivata."""
    import win32con
    import win32gui

    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        _alt_da_programma()
        win32gui.SetForegroundWindow(hwnd)
    except Exception as e:  # noqa: BLE001 — pywintypes.error: com'e' finita lo dice il controllo sotto
        print(f"[Finestre] {hwnd}: {e}")
    fine = time.monotonic() + ATTESA_PRIMO_PIANO_S
    while time.monotonic() < fine:
        if win32gui.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.1)
    return False
