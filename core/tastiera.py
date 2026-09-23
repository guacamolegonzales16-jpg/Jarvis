"""
core/tastiera.py
-----------------
Scrivere un testo nella finestra in primo piano, accenti compresi, in un
colpo solo.

IL DIFETTO
pyautogui.write/typewrite scrivono premendo un tasto per carattere, e per
i caratteri che non sono tasti della tastiera americana non fanno NIENTE:
`pyautogui.isValidKey("è")` e' falso, e `_keyDown` esce senza dire nulla.
Verificato il 2026-09-23 su è é à ì ò ù È €: "perché è così" diventava
"perch  cos". Per un assistente che parla italiano non e' un dettaglio.
E andavano piano apposta: 50 ms per carattere in digita_testo (tre secondi
per una frase di sessanta caratteri), 30-40 in computer_control.

LA STRADA
SendInput con KEYEVENTF_UNICODE manda il CARATTERE, non il tasto: la
finestra riceve la lettera com'e', qualunque sia la tastiera installata.
A capo e tabulazione restano tasti veri (Invio, Tab), come li premeva
pyautogui. Fuori da Windows si torna a pyautogui.

I limiti sono quelli di prima: la finestra in primo piano riceve i tasti
(chi chiama deve assicurarsi che sia quella giusta), e Windows non lascia
scrivere in una finestra di un programma avviato come amministratore.
"""

from __future__ import annotations

import sys
import time

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_RETURN = 0x0D
VK_TAB = 0x09
# Eventi per chiamata a SendInput: una frase intera sta in un blocco o due.
# Blocchi piccoli, con una pausa minima, per non riempire in un istante la
# coda d'ingresso di un'app lenta.
EVENTI_PER_BLOCCO = 64
PAUSA_FRA_BLOCCHI_S = 0.005

_TASTI = {"\n": VK_RETURN, "\t": VK_TAB}


def eventi(testo: str) -> list[tuple[int, int, int]]:
    """Gli eventi da mandare, come (wVk, wScan, dwFlags), in ordine.

    Ogni carattere e' una pressione e un rilascio. Un carattere fuori dal
    piano base (un'emoji) diventa due unita' UTF-16, come se lo aspetta
    Windows.
    """
    fuori: list[tuple[int, int, int]] = []
    for c in testo.replace("\r\n", "\n").replace("\r", "\n"):
        tasto = _TASTI.get(c)
        if tasto is not None:
            fuori += [(tasto, 0, 0), (tasto, 0, KEYEVENTF_KEYUP)]
            continue
        codifica = c.encode("utf-16-le")
        for i in range(0, len(codifica), 2):
            unita = int.from_bytes(codifica[i:i + 2], "little")
            fuori += [(0, unita, KEYEVENTF_UNICODE), (0, unita, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    return fuori


def _strutture():  # type: ignore[no-untyped-def]
    """Le strutture di SendInput. INPUT e' un'unione: la sua dimensione e'
    quella del membro piu' grande (MOUSEINPUT), e SendInput rifiuta tutto
    (restituisce 0) se cbSize non e' quella giusta."""
    import ctypes
    from ctypes import wintypes

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    return ctypes, INPUT


def _manda(voci: list[tuple[int, int, int]]) -> int:
    """SendInput di un blocco di eventi da tastiera: quanti ne ha accettati."""
    ctypes, INPUT = _strutture()
    serie = (INPUT * len(voci))()
    for i, (vk, scan, flag) in enumerate(voci):
        serie[i].type = INPUT_KEYBOARD
        serie[i].u.ki.wVk = vk
        serie[i].u.ki.wScan = scan
        serie[i].u.ki.dwFlags = flag
    return int(ctypes.windll.user32.SendInput(len(voci), serie, ctypes.sizeof(INPUT)))


def scrivi(testo: str) -> None:
    """Scrive `testo` nella finestra in primo piano. Solleva OSError se
    Windows rifiuta gli eventi (per esempio: finestra da amministratore)."""
    if not testo:
        return
    if sys.platform != "win32":
        import pyautogui
        pyautogui.write(testo, interval=0.01)
        return
    tutti = eventi(testo)
    for inizio in range(0, len(tutti), EVENTI_PER_BLOCCO):
        blocco = tutti[inizio:inizio + EVENTI_PER_BLOCCO]
        if _manda(blocco) != len(blocco):
            raise OSError("Windows non ha accettato i tasti (la finestra in primo piano "
                          "potrebbe essere di un programma avviato come amministratore)")
        if inizio + EVENTI_PER_BLOCCO < len(tutti):
            time.sleep(PAUSA_FRA_BLOCCHI_S)


def dimensione_accettata() -> bool:
    """Vero se SendInput accetta la nostra INPUT: si prova con uno spostamento
    del mouse di zero pixel, che non muove niente e non scrive niente."""
    if sys.platform != "win32":
        return True
    ctypes, INPUT = _strutture()
    evento = INPUT()
    evento.type = INPUT_MOUSE
    evento.u.mi.dwFlags = 0x0001        # MOUSEEVENTF_MOVE, relativo, di 0 e 0
    return int(ctypes.windll.user32.SendInput(1, ctypes.byref(evento), ctypes.sizeof(INPUT))) == 1
