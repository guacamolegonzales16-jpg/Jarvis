"""
test_memory_server.py
----------------------
Smoke test: verifica che memory_db.py e memory_mcp_server.py funzionino
sulla tua macchina prima di collegarli a Gemini Live.

Uso:
    pip install -r requirements.txt
    python3 test_memory_server.py

Se stampa "OK - tutti i test passati" alla fine, il pezzo Memory DB è pronto.

Nota: il test non cancella mai il file del database a livello di sistema
operativo (niente os.remove). Crea ed elimina i propri dati di prova
passando dai tool stessi (memory_set / memory_delete), sotto una
categoria dedicata "smoke_test" che non tocca i tuoi ricordi reali.
Questo evita i problemi di file "in uso da un altro processo" che si
vedono su Windows quando si prova a cancellare un file mentre una
connessione al database e' ancora aperta.
"""

import asyncio

from fastmcp import Client

# ── LA MEMORIA DI QUESTA PROVA E' USA E GETTA ─────────────────────────
# Senza questo dirottamento la prova scrive nel database dei ricordi VERI
# (mark_xlviii_memory.db): `memory_mcp_server` chiama `get_shared_db()`, che
# apre il percorso di produzione. Qui i ricordi si scrivono e si cancellano,
# quindi in condizioni normali non resta niente — ma una prova interrotta a
# meta' lascia un fatto inventato dentro la memoria dell'utente, e V.O.I.D.
# lo rileggerebbe come vero. Va messo PRIMA di importare il server.
import tempfile as _tempfile  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(
    _Path(_tempfile.mkdtemp(prefix="void_test_memoria_")) / "memoria.db")

from memory_mcp_server import mcp  # noqa: E402
from core.console import assicura_utf8  # noqa: E402

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

TEST_KEY = "smoke_test_progetto_attivo"
TEST_CATEGORY = "smoke_test"


async def main():
    async with Client(mcp) as client:
        tools = await client.list_tools()
        names = sorted(t.name for t in tools)
        assert names == [
            "memory_delete",
            "memory_get",
            "memory_search",
            "memory_set",
        ], f"Tool inattesi: {names}"
        print("Tool esposti:", names)

        await client.call_tool(
            "memory_set",
            {"key": TEST_KEY, "value": "Mark-XLVIII", "category": TEST_CATEGORY},
        )
        got = await client.call_tool(
            "memory_get", {"key": TEST_KEY, "category": TEST_CATEGORY}
        )
        assert "Mark-XLVIII" in got.data
        print("SET/GET ->", got.data)

        found = await client.call_tool("memory_search", {"query": "Mark-XLVIII"})
        assert "Mark-XLVIII" in found.data
        print("SEARCH ->", found.data)

        deleted = await client.call_tool(
            "memory_delete", {"key": TEST_KEY, "category": TEST_CATEGORY}
        )
        print("DELETE ->", deleted.data)

        gone = await client.call_tool(
            "memory_get", {"key": TEST_KEY, "category": TEST_CATEGORY}
        )
        assert "Nessun ricordo" in gone.data
        print("Verifica cancellazione ->", gone.data)

    print("\nOK - tutti i test passati")


if __name__ == "__main__":
    asyncio.run(main())
