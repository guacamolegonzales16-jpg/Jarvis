"""
tests/_prove.py
---------------
Le suite scritte per pytest (funzioni test_* con assert) che girano anche
senza: run_tests.py le lancia come script, e pytest nel venv non c'e'.

In fondo a una suite:

    if __name__ == "__main__":
        esegui(globals())

Ogni funzione test_* gira nell'ordine in cui e' scritta; stampa OK o FAIL
con il traceback, ed esce con 1 se una fallisce.
"""

from __future__ import annotations

import sys
import time
import traceback
from typing import Any


def esegui(spazio: dict[str, Any]) -> None:
    fallite = passate = 0
    for nome, prova in list(spazio.items()):
        if not nome.startswith("test_") or not callable(prova):
            continue
        t0 = time.perf_counter()
        try:
            prova()
        except Exception:
            fallite += 1
            print(f"  FAIL {nome}")
            traceback.print_exc()
            continue
        passate += 1
        print(f"  OK   {nome} ({(time.perf_counter() - t0) * 1000:.0f} ms)")
    print(f"\n{passate} passate, {fallite} fallite")
    sys.exit(1 if fallite else 0)
