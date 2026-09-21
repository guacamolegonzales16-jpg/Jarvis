"""
tests/test_memory_bridge.py
----------------------------
Il server MCP di memoria da solo, senza Gemini e senza main.py: un client
fastmcp in-memory sull'istanza `mcp` di memory_mcp_server.py (stesso
processo, nessuna porta), che elenca i tool e fa un giro completo
salva → cerca → cancella usando i tool stessi.

    venv\\Scripts\\python.exe tests\\test_memory_bridge.py

Il ricordo di prova sta nella categoria "smoke_test" e lo cancella il
test, con memory_delete: niente os.remove sul file del database, che su
Windows resta in uso finche' la connessione SQLite e' aperta. I ricordi
veri non si toccano, e nemmeno si stampano: dalla ricerca si guarda solo
la riga di prova.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# Lanciato come script da tests/, la radice del repo non e' nel percorso.
RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE))

from fastmcp import Client  # noqa: E402

from core.console import assicura_utf8  # noqa: E402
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

# Prima di qualunque print.
assicura_utf8()

ATTESI = {"memory_set", "memory_get", "memory_search", "memory_delete"}
CATEGORIA = "smoke_test"
CHIAVE = "verifica_ponte_memoria"
# Parole che nei ricordi veri non ci sono: la ricerca deve trovare solo questo.
VALORE = "zebra arancione di prova"


async def main() -> int:
    passati = falliti = 0

    def check(nome: str, cond: bool, extra: str = "") -> None:
        nonlocal passati, falliti
        if cond:
            passati += 1
        else:
            falliti += 1
        print(f"  {'OK  ' if cond else 'FAIL'} {nome} {extra}".rstrip())

    async with Client(mcp) as client:
        print("--- tool esposti ---")
        tools = await client.list_tools()
        nomi = {t.name for t in tools}
        check("list_tools() da' i 4 tool di memoria", nomi == ATTESI, str(sorted(nomi)))
        schemi = {t.name: (t.input_schema or {}) for t in tools}
        check("ognuno ha uno schema di parametri a oggetto",
              all(s.get("type") == "object" for s in schemi.values()))
        check("memory_set chiede key e value",
              set(schemi.get("memory_set", {}).get("required", [])) == {"key", "value"})

        # Un giro lasciato a meta' da una prova precedente non deve falsare
        # questo: si parte puliti.
        await client.call_tool("memory_delete", {"key": CHIAVE, "category": CATEGORIA})

        try:
            print("--- salva, cerca, cancella ---")
            r = await client.call_tool("memory_set", {"key": CHIAVE, "value": VALORE, "category": CATEGORIA})
            check("memory_set salva", "Salvato" in r.data and CHIAVE in r.data, repr(r.data))

            r = await client.call_tool("memory_get", {"key": CHIAVE, "category": CATEGORIA})
            check("memory_get lo rilegge", VALORE in r.data)

            r = await client.call_tool("memory_search", {"query": "zebra arancione"})
            righe = [riga for riga in r.data.splitlines() if CHIAVE in riga]
            check("memory_search lo trova per parole, senza la chiave", len(righe) == 1,
                  righe[0] if righe else "(non trovato)")

            r = await client.call_tool("memory_delete", {"key": CHIAVE, "category": CATEGORIA})
            check("memory_delete lo cancella", "Cancellati 1" in r.data, repr(r.data))
        finally:
            # Anche se un controllo sopra e' saltato: il ricordo di prova
            # non deve restare nel database vero.
            await client.call_tool("memory_delete", {"key": CHIAVE, "category": CATEGORIA})

        print("--- dopo la cancellazione ---")
        r = await client.call_tool("memory_get", {"key": CHIAVE, "category": CATEGORIA})
        check("memory_get non lo trova piu'", "Nessun ricordo" in r.data)
        r = await client.call_tool("memory_search", {"query": "zebra arancione"})
        check("e nemmeno memory_search", CHIAVE not in r.data)

    print(f"\n{passati} superati, {falliti} falliti")
    if falliti:
        return 1
    print("OK - server MCP di memoria funzionante")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
