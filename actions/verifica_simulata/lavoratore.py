"""
actions/verifica_simulata/lavoratore.py
---------------------------------------
Il processo a parte che costruisce e controlla gli esercizi.

PERCHE' A PARTE
Il controllo di un esercizio e' SymPy puro — dsolve, integrate, insiemi di
soluzioni — e un conto che si pianta non si interrompe da dentro un thread:
terrebbe il GIL, e con lui la voce di V.O.I.D. E' la stessa ragione del
processo dei passaggi (verifica_passaggi.Verificatore), e il meccanismo e'
quello: un processo con SymPy gia' caricato, una richiesta JSON per riga, un
tetto di tempo per esercizio. Oltre il tetto il processo si uccide,
l'esercizio conta come un tentativo fallito, e il prossimo ne fa partire uno
nuovo.
"""

from __future__ import annotations

import atexit
import os
import sys
import threading
from typing import Any

from actions.verifica_passaggi import Verificatore

# Quanto puo' durare costruire e controllare un esercizio. Misurato: da 0,1 a
# 2 s i piu' lenti (equazioni differenziali), di solito sotto il mezzo secondo.
TETTO_ESERCIZIO_S = 20.0

_lavoratore: Verificatore | None = None
_uno = threading.Lock()


def lavoratore() -> Verificatore:
    """L'unico processo degli esercizi."""
    global _lavoratore
    with _uno:
        if _lavoratore is None:
            _lavoratore = Verificatore(TETTO_ESERCIZIO_S, modulo="actions.verifica_simulata.lavoratore")
            atexit.register(_lavoratore.chiudi)
        return _lavoratore


def prova_nel_lavoratore(modello: str, livello: str, seme: int) -> dict[str, Any]:
    """Come controllo.prova_modello, ma nel processo a parte."""
    r, perche = lavoratore().richiedi({"modello": modello, "livello": livello, "seme": seme})
    if r is None:
        return {"ok": False, "motivo": f"controllo non riuscito: {perche.replace('dei passaggi ', '')}"}
    if "errore" in r:
        return {"ok": False, "motivo": f"controllo non riuscito ({r['errore']})"}
    return r


def _servi() -> None:
    import sympy  # noqa: F401 — si paga qui, una volta, prima di dirsi pronti

    from actions.verifica_passaggi import servi
    from actions.verifica_simulata.controllo import prova_modello

    servi(lambda r: prova_modello(str(r.get("modello", "")), str(r.get("livello", "")), int(r.get("seme", 0))))


if __name__ == "__main__" and "--lavoratore" in sys.argv:
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    _servi()
