"""
test_memory_server.py
---------------------
I quattro strumenti della memoria (memory_mcp_server.py) attraverso un
client MCP vero, nello stesso processo, su un database usa e getta.

Qui si prova che:
- gli strumenti sono quei quattro, con quei parametri (obbligatori e no) e
  con una descrizione, che e' quello che Gemini legge;
- salvare dice cosa ha salvato, e senza gruppo va in "general";
- rileggere: con il gruppo, senza (vince il piu' recente), e una chiave
  che non c'e';
- cercare: per parole, con il tetto (al massimo venti, almeno uno), e
  niente trovato;
- cancellare: uno, tutti quelli con la chiave, nessuno;
- importare il server non apre il database: lo chiede a ogni chiamata.

Uso:
    python test_memory_server.py
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

import memory_db
from core.console import assicura_utf8

assicura_utf8()

# Mai il database vero: anche solo importare il server non deve aprirlo.
CARTELLA = Path(tempfile.mkdtemp(prefix="void_test_memory_server_"))
memory_db.default_db_path = lambda: CARTELLA / "non_aperto.db"  # type: ignore[assignment]

from fastmcp import Client  # noqa: E402

import memory_mcp_server as S  # noqa: E402

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


check("importare non apre il database", memory_db._shared_db is None and not (CARTELLA / "non_aperto.db").exists())
memory_db._shared_db = memory_db.MemoryDB(CARTELLA / "memoria.db")


async def main() -> None:
    async with Client(S.mcp) as client:
        async def chiama(nome: str, **argomenti: object) -> str:
            return str((await client.call_tool(nome, argomenti)).data)

        print("--- 1. gli strumenti ---")
        strumenti = {t.name: t for t in await client.list_tools()}
        check("i quattro", set(strumenti) == {"memory_set", "memory_get", "memory_search", "memory_delete"},
              str(sorted(strumenti)))
        richiesti = {n: set((t.input_schema or {}).get("required", [])) for n, t in strumenti.items()}
        check("parametri obbligatori", richiesti == {"memory_set": {"key", "value"}, "memory_get": {"key"},
                                                     "memory_search": {"query"}, "memory_delete": {"key"}},
              str(richiesti))
        proprieta = {n: set((t.input_schema or {}).get("properties", {})) for n, t in strumenti.items()}
        check("e tutti i parametri", proprieta == {"memory_set": {"key", "value", "category"},
                                                  "memory_get": {"key", "category"},
                                                  "memory_search": {"query", "limit"},
                                                  "memory_delete": {"key", "category"}}, str(proprieta))
        check("ognuno con una descrizione", all(len(t.description or "") > 40 for t in strumenti.values()))
        check("e i parametri pure", all(p.get("description") for t in strumenti.values()
                                        for p in (t.input_schema or {}).get("properties", {}).values()))
        check("memory_search dice di cercare prima di non sapere",
              "non lo so" in (strumenti["memory_search"].description or ""))

        print("--- 2. salvare e rileggere ---")
        r = await chiama("memory_set", key="nome_utente", value="Alberto", category="identity")
        check("salvato, e lo dice", r == "Salvato in [identity] nome_utente: Alberto", r)
        r = await chiama("memory_set", key="nome_utente", value="un altro")
        check("senza gruppo: general", r == "Salvato in [general] nome_utente: un altro", r)
        r = await chiama("memory_get", key="nome_utente", category="identity")
        check("rilegge col gruppo", r.startswith("[identity] nome_utente: Alberto (aggiornato il 20"), r)
        r = await chiama("memory_get", key="nome_utente")
        check("senza gruppo: il piu' recente", r.startswith("[general] nome_utente: un altro"), r)
        r = await chiama("memory_get", key="sconosciuta")
        check("una chiave che non c'e'", r == "Nessun ricordo con la chiave «sconosciuta».", r)

        print("--- 3. cercare ---")
        for i in range(25):
            await chiama("memory_set", key=f"gatto{i}", value="un gatto rosso", category="animali")
        r = await chiama("memory_search", query="gatto ross")
        check("per parole, cinque se non si dice", r.count("\n") == 4 and r.startswith("- [animali] gatto"), r[:60])
        check("al massimo venti", (await chiama("memory_search", query="gatto", limit=100)).count("\n") == 19)
        r = await chiama("memory_search", query="gatto", limit=0)
        check("almeno uno", r.count("\n") == 0 and r.startswith("- [animali] gatto"), r)
        r = await chiama("memory_search", query="giraffa")
        check("niente trovato", r == "Nessun ricordo trovato per «giraffa».", r)

        print("--- 4. cancellare ---")
        r = await chiama("memory_delete", key="nome_utente", category="general")
        check("uno", r == "Cancellato 1 ricordo con la chiave «nome_utente».", r)
        await chiama("memory_set", key="nome_utente", value="di nuovo", category="altro")
        r = await chiama("memory_delete", key="nome_utente")
        check("senza gruppo: tutti", r == "Cancellati 2 ricordi con la chiave «nome_utente».", r)
        r = await chiama("memory_delete", key="nome_utente")
        check("nessuno", r == "Nessun ricordo da cancellare con la chiave «nome_utente».", r)


asyncio.run(main())
check("il database vero non e' stato aperto", not (CARTELLA / "non_aperto.db").exists())
print(f"\n{ok} superati, {fail} falliti")
if not fail:
    print("OK - tutti i test passati")
sys.exit(1 if fail else 0)
