"""
test_tastiera.py
-----------------
core/tastiera.py: scrivere un testo, accenti compresi, in un colpo solo.

Non preme MAI un tasto vero: gli eventi si controllano prima di mandarli,
e SendInput e' sostituito. L'unico contatto con Windows e' uno spostamento
del mouse di zero pixel, per sapere che la struttura INPUT ha la
dimensione che SendInput vuole (se e' sbagliata rifiuta tutto, e in
silenzio non si scriverebbe niente).

Uso:
    python test_tastiera.py
"""

from __future__ import annotations

import sys

import core.tastiera as T
from core.console import assicura_utf8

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


U, SU = T.KEYEVENTF_UNICODE, T.KEYEVENTF_UNICODE | T.KEYEVENTF_KEYUP

print("--- 1. il difetto di prima: pyautogui salta le lettere accentate ---")
import pyautogui  # noqa: E402

frase = "perché è così, più o meno: 5 €"
saltate = [c for c in frase if not pyautogui.isValidKey(c) and c != " "]
check("pyautogui non sa scrivere è é ì ù €", set("éèìù€") <= set(saltate), str(saltate))

print("--- 2. qui ogni carattere diventa un evento, e nessuno si perde ---")
ev = T.eventi(frase)
giu = [scan for vk, scan, fl in ev if fl == U]
check("una pressione per carattere", len(giu) == len(frase), f"({len(giu)} su {len(frase)})")
check("e sono proprio quei caratteri", "".join(map(chr, giu)) == frase)
check("ogni pressione ha il suo rilascio", sum(1 for *_x, fl in ev if fl == SU) == len(frase))
check("la è è la è", T.eventi("è") == [(0, 0xE8, U), (0, 0xE8, SU)], str(T.eventi("è")))

print("--- 3. a capo e tabulazione restano tasti veri ---")
check("a capo è Invio", T.eventi("\n") == [(T.VK_RETURN, 0, 0), (T.VK_RETURN, 0, T.KEYEVENTF_KEYUP)])
check("anche scritto alla Windows, una volta sola", T.eventi("\r\n") == T.eventi("\n"))
check("la tabulazione è Tab", T.eventi("\t")[0] == (T.VK_TAB, 0, 0))

print("--- 4. un'emoji sono due unità UTF-16 ---")
emoji = T.eventi("\U0001F600")
check("quattro eventi", len(emoji) == 4, str(emoji))
check("le due metà giuste", [s for _v, s, f in emoji if f == U] == [0xD83D, 0xDE00])

print("--- 5. si manda a blocchi, e un rifiuto non passa in silenzio ---")
mandati: list[int] = []
_manda_vero = T._manda
T._manda = lambda voci: (mandati.append(len(voci)), len(voci))[1]  # type: ignore[assignment]
try:
    T.scrivi("x" * 100)
    check("200 eventi in blocchi da 64", mandati == [64, 64, 64, 8], str(mandati))
    mandati.clear()
    T.scrivi("")
    check("niente testo, niente eventi", mandati == [])
    T._manda = lambda voci: 0  # type: ignore[assignment]
    try:
        T.scrivi("ciao")
        check("se Windows rifiuta lo dice", False)
    except OSError as e:
        check("se Windows rifiuta lo dice", "amministratore" in str(e), str(e)[:60])
finally:
    T._manda = _manda_vero  # type: ignore[assignment]

print("--- 6. Windows accetta la struttura INPUT ---")
_ct, INPUT = T._strutture()
check("INPUT ha la dimensione di Windows a 64 bit", _ct.sizeof(INPUT) == (40 if _ct.sizeof(_ct.c_void_p) == 8 else 28),
      f"({_ct.sizeof(INPUT)} byte)")
check("SendInput la accetta (mouse fermo, zero pixel)", T.dimensione_accettata())

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
