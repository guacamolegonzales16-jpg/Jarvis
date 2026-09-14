"""
test_registro.py
-----------------
Verifica la chat in basso nell'HUD: che le risposte si tengano intere, e
che scorrendo si arrivi davvero alla prima battuta e si torni all'ultima.

Prima era un'etichetta con le ultime quattro righe tagliate a 110
caratteri: una risposta di V.O.I.D. arrivava mozzata e dopo quattro
battute spariva. Qui si controlla la parte che decide cosa si vede —
spezzare, scegliere la finestra di righe, sbiadire — senza aprire
finestre: sono funzioni pure.

Uso:
    python test_registro.py
"""

from __future__ import annotations

import sys

from core.console import assicura_utf8
from ui import (
    REGISTRO_ALPHA_FONDO,
    REGISTRO_ALPHA_MINIMA,
    REGISTRO_MASSIMO,
    alpha_a_riposo,
    finestra,
    spezza,
)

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


# ── 1. le risposte restano intere ────────────────────────────────────
print("\n[1] spezzare una risposta")

lunga = ("V.O.I.D.: " + "una risposta che supera di molto i centodieci caratteri "
         "e che prima arrivava tagliata a meta' frase senza avvisare nessuno. " * 3)
righe = spezza(lunga, 60)
check("una risposta lunga va a capo invece di essere tagliata", len(righe) > 2,
      f"({len(righe)} righe)")
check("nessuna riga supera la colonna", all(len(r) <= 60 for r in righe))
check("rimessa insieme e' identica, parola per parola",
      " ".join(righe).split() == lunga.split())
check("una battuta vuota occupa comunque una riga", spezza("", 60) == [""])
check("una parola piu' lunga della colonna viene spezzata, non persa",
      "".join(spezza("x" * 150, 60)) == "x" * 150)


# ── 2. quali righe si vedono ─────────────────────────────────────────
print("\n[2] la finestra di righe")

check("a riposo si vedono le ultime", finestra(100, 8, 0) == (92, 100, 0))
check("risalendo si vedono quelle prima", finestra(100, 8, 10) == (82, 90, 10))
check("non si risale oltre la prima battuta", finestra(100, 8, 500) == (0, 8, 92))
check("non si scende sotto l'ultima", finestra(100, 8, -30) == (92, 100, 0))
check("con poche battute si vede tutto", finestra(3, 8, 5) == (0, 3, 0))
check("con la chat vuota non si rompe niente", finestra(0, 8, 4) == (0, 0, 0))


# ── 3. a riposo sbiadisce, ma non sparisce del tutto ─────────────────
print("\n[3] la dissolvenza a riposo")

check("la riga in fondo e' la piu' accesa", alpha_a_riposo(0) == REGISTRO_ALPHA_FONDO)
check("salendo si spegne", alpha_a_riposo(3) < alpha_a_riposo(1) < alpha_a_riposo(0))
check("ma non sotto il minimo", alpha_a_riposo(60) == REGISTRO_ALPHA_MINIMA)


# ── 4. memoria ───────────────────────────────────────────────────────
print("\n[4] quanto si ricorda")

check("abbastanza per una sessione lunga", REGISTRO_MASSIMO >= 200,
      f"({REGISTRO_MASSIMO} battute)")


print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
