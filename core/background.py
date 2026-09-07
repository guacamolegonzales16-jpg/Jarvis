"""
core/background.py
-------------------
Lancia un'attività in sottofondo e la tiene in vita.

IL PROBLEMA
asyncio conserva solo un riferimento DEBOLE alle attività che crea. Chi
scrive `asyncio.create_task(qualcosa())` senza tenersi il risultato sta
consegnando quell'attività al raccoglitore di memoria: se questo passa
mentre l'attività è ferma ad aspettare, se la porta via a metà.

Non è teoria: è documentato nella libreria standard, e in V.O.I.D.
riguardava fra le altre cose i promemoria, che aspettano dormendo per
minuti o ore. Un promemoria perso così non lascia traccia — nessun
errore, nessun messaggio: semplicemente non suona.

IN PIÙ
Un'attività in sottofondo che va in errore muore in silenzio, e l'errore
resta dentro l'oggetto finché qualcuno non lo guarda: nessuno lo guarda
mai. Qui invece si stampa, così un guasto si vede quando succede.
"""

from __future__ import annotations

import asyncio
from typing import Any, Coroutine

# I riferimenti forti alle attività in corso. Si tolgono da soli appena
# l'attività finisce, quindi l'insieme resta della dimensione del lavoro
# davvero in corso.
_VIVE: set[asyncio.Task[Any]] = set()


def _riporta(task: asyncio.Task[Any]) -> None:
    _VIVE.discard(task)
    if task.cancelled():
        return
    errore = task.exception()
    if errore is not None:
        nome = task.get_name()
        print(f"[VOID] ⚠️  Attività in sottofondo interrotta ({nome}): "
              f"{type(errore).__name__}: {errore}")


def in_sottofondo(coro: Coroutine[Any, Any, Any],
                  nome: str = "") -> asyncio.Task[Any]:
    """Come asyncio.create_task, ma l'attività non svanisce per strada."""
    task = asyncio.create_task(coro, name=nome or getattr(coro, "__name__", ""))
    _VIVE.add(task)
    task.add_done_callback(_riporta)
    return task


def quante_vive() -> int:
    """Quante attività in sottofondo sono in corso adesso."""
    return len(_VIVE)
