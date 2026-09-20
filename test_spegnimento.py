"""
test_spegnimento.py
--------------------
"Spegniti" chiude le cose per bene, in ordine, e comunque entro dieci
secondi.

Prima c'era os._exit(0) dopo un secondo: usciva senza passare da nessuna
delle chiusure. La più grave è il controllo remoto — Tailscale restava
acceso, cioè il computer restava raggiungibile da fuori mentre l'utente
pensava di aver spento tutto — ma restavano aperti anche il client MCP
della memoria e la sessione Live.

Qui non si spegne niente davvero: V.O.I.D. non viene avviato, i pezzi
sono finti e l'uscita forzata è sostituita da una bandierina.

Uso:
    python test_spegnimento.py
"""

from __future__ import annotations

import sys
import time
import types
from typing import Any

import main as M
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


def finto_void(lento: str = "", rompe: str = "") -> tuple[Any, list[str]]:
    """Un V.O.I.D. finto: registra cosa è stato chiuso, e in che ordine.

    `lento` è il pezzo che ci mette troppo, `rompe` quello che va in errore.
    """
    fatti: list[str] = []
    void = types.SimpleNamespace()

    def chiusura(nome: str):
        def _chiudi(*a: Any, **k: Any) -> None:
            if rompe == nome:
                raise RuntimeError(f"{nome} non risponde")
            if lento == nome:
                time.sleep(3.0)
            fatti.append(nome)
        return _chiudi

    void.tailscale_alla_chiusura = chiusura("tailscale")
    void._chiudi_memoria = chiusura("memoria")
    void._chiudi_sessione = chiusura("sessione")
    void._chiudi_finestra = chiusura("finestra")
    void.ATTESA_SPEGNIMENTO_S = 4.0
    void.SALUTO_S = 0.1
    void.spegni_ordinato = types.MethodType(M.VoidLive.spegni_ordinato, void)
    return void, fatti


print("--- 1. l'ordine delle chiusure ---")
uscite: list[int] = []
import os as _os  # noqa: E402

vero_os_exit = _os._exit
_os._exit = lambda codice=0: uscite.append(codice)  # type: ignore[assignment]
try:
    void, fatti = finto_void()
    inizio = time.monotonic()
    void.spegni_ordinato()
    durata = time.monotonic() - inizio
    check("chiude tutto, in ordine: prima il controllo remoto, poi memoria, sessione, finestra",
          fatti == ["tailscale", "memoria", "sessione", "finestra"], f"({fatti})")
    check("e alla fine esce", uscite == [0], f"({uscite})")
    check("in un tempo ragionevole", durata < 2.0, f"({durata:.1f}s)")

    print("--- 2. se una chiusura va in errore, le altre si fanno lo stesso ---")
    for rotto in ("tailscale", "memoria", "sessione", "finestra"):
        uscite.clear()
        void, fatti = finto_void(rompe=rotto)
        void.spegni_ordinato()
        atteso = [n for n in ("tailscale", "memoria", "sessione", "finestra") if n != rotto]
        check(f"«{rotto}» in errore: gli altri chiudono e si esce comunque",
              fatti == atteso and uscite == [0], f"({fatti}, uscite {uscite})")

    print("--- 3. il tetto di tempo ---")
    uscite.clear()
    void, fatti = finto_void(lento="memoria")
    void.ATTESA_SPEGNIMENTO_S = 2.0
    inizio = time.monotonic()
    void.spegni_ordinato()
    durata = time.monotonic() - inizio
    check("una chiusura lenta non impedisce l'uscita", uscite == [0], f"({uscite})")
    check("e quelle dopo il tempo scaduto si saltano, senza aspettare all'infinito",
          durata < 6.0 and "finestra" not in fatti, f"({durata:.1f}s, {fatti})")
finally:
    _os._exit = vero_os_exit  # type: ignore[assignment]

print("--- 4. il tool «spegniti» ---")
sorgente = __import__("pathlib").Path(M.__file__).read_text(encoding="utf-8")
pezzo = sorgente[sorgente.index('elif name == "shutdown_void"'):][:700]
check("non c'è più os._exit dentro il tool", "os._exit" not in pezzo, f"({pezzo[:80]})")
check("parte lo spegnimento ordinato", "spegni_ordinato" in pezzo)
check("e il saluto è in italiano", "Saluta l'utente in italiano" in pezzo and "Goodbye" not in sorgente)
check("il tetto è di dieci secondi", M.VoidLive.ATTESA_SPEGNIMENTO_S == 10.0)
for pezzo_chiuso in ("_chiudi_memoria", "_chiudi_sessione", "_chiudi_finestra", "tailscale_alla_chiusura"):
    check(f"c'è la chiusura di {pezzo_chiuso}", hasattr(M.VoidLive, pezzo_chiuso))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
