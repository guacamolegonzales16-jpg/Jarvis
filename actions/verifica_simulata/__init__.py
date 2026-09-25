"""
actions/verifica_simulata
-------------------------
"Prepara una verifica simulata sulle disequazioni fratte per Luca, livello
medio": esercizi generati da template, controllati da SymPy in modo
indipendente, due PDF (testo e soluzioni) e una scheda dello studente con i
suoi errori frequenti.

Il pacchetto si importa senza SymPy: i conti stanno nel processo a parte
(lavoratore.py), che importa questo file a ogni avvio — quindi qui non si
importa niente.
"""

from __future__ import annotations

from typing import Any


def verifica_simulata(parameters: dict | None = None, response: Any = None, player: Any = None,
                      session_memory: Any = None) -> str:
    """Lo strumento: vedi strumento.py."""
    from actions.verifica_simulata.strumento import esegui

    return esegui(parameters or {}, player)
