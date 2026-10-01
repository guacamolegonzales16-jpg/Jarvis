"""
memory_mcp_server.py
--------------------
I quattro strumenti della memoria come server MCP: memory_set,
memory_get, memory_search, memory_delete, sopra il magazzino di
memory_db.py.

Chi lo usa: memory_bridge.py, che apre un client MCP nello stesso
processo (niente porte), legge le dichiarazioni per la sessione Live e le
gira le chiamate di Gemini. Le descrizioni qui sotto sono quello che
Gemini legge per decidere quando chiamarli.

Il magazzino si chiede a ogni chiamata (`get_shared_db()`), non
all'import: le prove che si fanno un database usa e getta lo assegnano
prima di chiamare, e importare questo file non apre il database vero.

Da solo (`python memory_mcp_server.py`) parte su stdio, per provarlo con
un altro client MCP.
"""

from __future__ import annotations

from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field

from memory_db import MemoryDB, get_shared_db

RISULTATI_MASSIMI = 20

mcp = FastMCP("abyss-vii-memory")


def _magazzino() -> MemoryDB:
    return get_shared_db()


@mcp.tool
def memory_set(
    key: Annotated[str, Field(description="Nome breve e stabile del ricordo, es. 'nome_utente', 'progetto_attivo'.")],
    value: Annotated[str, Field(description="Cosa ricordare, in parole semplici.")],
    category: Annotated[str, Field(description="Il gruppo: es. 'identity', 'preferences', 'projects', "
                                               "'relationships'.")] = "general",
) -> str:
    """Salva un fatto da ricordare anche nelle prossime conversazioni, o aggiorna quello con la stessa chiave.

    Per i fatti stabili detti dall'utente: chi e', cosa preferisce, a cosa
    lavora, le persone di cui parla, le decisioni prese. Non per le
    chiacchiere del momento.
    """
    ricordo = _magazzino().set(key, value, category=category)
    return f"Salvato in [{ricordo.category}] {ricordo.key}: {ricordo.value}"


@mcp.tool
def memory_get(
    key: Annotated[str, Field(description="La chiave esatta con cui il ricordo e' stato salvato.")],
    category: Annotated[str, Field(description="Il gruppo; vuoto = tutti, e vince il ricordo piu' recente.")] = "",
) -> str:
    """Rilegge un ricordo di cui si conosce la chiave esatta. Senza la chiave, usa memory_search."""
    ricordo = _magazzino().get(key, category=category or None)
    if ricordo is None:
        return f"Nessun ricordo con la chiave «{key}»."
    return f"[{ricordo.category}] {ricordo.key}: {ricordo.value} (aggiornato il {ricordo.updated_at[:10]})"


@mcp.tool
def memory_search(
    query: Annotated[str, Field(description="Le parole da cercare; valgono anche come inizio di parola.")],
    limit: Annotated[int, Field(description=f"Quanti ricordi al massimo (1-{RISULTATI_MASSIMI}).")] = 5,
) -> str:
    """Cerca nei ricordi per parole, nella chiave, nel valore o nel gruppo.

    Da usare prima di dire "non lo so" su qualcosa di personale dell'utente
    (persone, progetti, gusti, cose dette in passato).
    """
    trovati = _magazzino().search(query, limit=max(1, min(RISULTATI_MASSIMI, limit)))
    if not trovati:
        return f"Nessun ricordo trovato per «{query}»."
    return "\n".join(f"- [{r.category}] {r.key}: {r.value}" for r in trovati)


@mcp.tool
def memory_delete(
    key: Annotated[str, Field(description="La chiave del ricordo da togliere.")],
    category: Annotated[str, Field(description="Il gruppo; vuoto = toglie ogni ricordo con quella chiave.")] = "",
) -> str:
    """Toglie un ricordo, quando l'utente dice che non vale piu' o chiede di dimenticarlo. Non si torna indietro."""
    tolti = _magazzino().delete(key, category=category or None)
    if tolti == 0:
        return f"Nessun ricordo da cancellare con la chiave «{key}»."
    quanti = "Cancellato 1 ricordo" if tolti == 1 else f"Cancellati {tolti} ricordi"
    return f"{quanti} con la chiave «{key}»."


if __name__ == "__main__":
    mcp.run()
