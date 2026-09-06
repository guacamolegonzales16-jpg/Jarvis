"""
memory_mcp_server.py
---------------------
Espone MemoryDB (memory_db.py) come server MCP, con 4 tool:
memory_set, memory_get, memory_search, memory_delete.

Uso diretto (per debug/test rapido, o per collegarlo a Claude Desktop
mettendolo nel suo mcp config):

    python3 memory_mcp_server.py

Uso da Mark-XLVIII (Gemini Live):
questo file NON si connette da solo a Gemini. Va usato come server MCP
"in-process" con un client MCP (es. fastmcp.Client) dal punto che gestisce
la sessione Live: lì recuperi i tool con client.list_tools(), li registri
come function declaration nel config della sessione, e quando arriva una
tool_call da Gemini la giri a client.call_tool(name, args). Quella parte
è il prossimo pezzo ("bridge tool-call nella sessione Live"), non questo file.
"""

from __future__ import annotations

import sys
from pathlib import Path

from fastmcp import FastMCP

from memory_db import MemoryDB


def _base_dir() -> Path:
    """Cartella del progetto, anche quando impacchettato con PyInstaller."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


# Percorso ASSOLUTO: con un percorso relativo il database veniva creato
# nella working directory del processo, quindi avviare Jarvis da una
# cartella diversa faceva "sparire" tutti i ricordi.
DB_PATH = str(_base_dir() / "mark_xlviii_memory.db")

mcp = FastMCP("mark-xlviii-memory")
db = MemoryDB(DB_PATH)


@mcp.tool
def memory_set(key: str, value: str, category: str = "general") -> str:
    """Salva o aggiorna un ricordo a lungo termine.

    Usa questo tool ogni volta che l'utente condivide un'informazione
    che vale la pena ricordare tra una conversazione e l'altra: nomi,
    preferenze, decisioni prese, dettagli di progetti in corso.

    Args:
        key: identificatore breve e stabile del ricordo (es. "nome_utente",
            "progetto_attivo", "preferenza_caffè").
        value: il contenuto da ricordare, in linguaggio naturale.
        category: raggruppamento libero, es. "people", "projects",
            "learnings", "patterns". Default "general".
    """
    entry = db.set(key, value, category=category)
    return f"Salvato in [{entry.category}] '{entry.key}': {entry.value}"


@mcp.tool
def memory_get(key: str, category: str = "") -> str:
    """Recupera un ricordo per chiave esatta.

    Args:
        key: la chiave esatta usata al momento del salvataggio.
        category: se specificata, limita la ricerca a quella categoria.
            Se vuota, cerca su tutte le categorie e prende il più recente.
    """
    entry = db.get(key, category=category or None)
    if entry is None:
        return f"Nessun ricordo trovato per la chiave '{key}'."
    return f"[{entry.category}] {entry.key}: {entry.value} (aggiornato: {entry.updated_at})"


@mcp.tool
def memory_search(query: str, limit: int = 5) -> str:
    """Cerca nella memoria per parole chiave (full-text, non serve la chiave esatta).

    Usa questo tool quando non conosci la chiave precisa ma hai un'idea
    dell'argomento (es. "cerca cosa so sulla e-bike dell'utente").

    Args:
        query: parole chiave da cercare.
        limit: numero massimo di risultati (default 5).
    """
    results = db.search(query, limit=limit)
    if not results:
        return f"Nessun ricordo trovato per '{query}'."
    lines = [f"- [{r.category}] {r.key}: {r.value}" for r in results]
    return "\n".join(lines)


@mcp.tool
def memory_delete(key: str, category: str = "") -> str:
    """Cancella un ricordo. Usa con cautela, l'operazione non è reversibile.

    Args:
        key: la chiave del ricordo da cancellare.
        category: se specificata, cancella solo in quella categoria,
            altrimenti cancella ogni ricordo con quella chiave.
    """
    deleted = db.delete(key, category=category or None)
    if deleted == 0:
        return f"Nessun ricordo da cancellare per la chiave '{key}'."
    return f"Cancellati {deleted} ricordo/i per la chiave '{key}'."


if __name__ == "__main__":
    mcp.run()
