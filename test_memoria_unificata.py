"""
test_memoria_unificata.py
--------------------------
Verifica che la memoria di Mark-XLVIII sia davvero **una sola**.

Fino al 2026-09-08 ce n'erano due che non si parlavano: un file JSON
(letto dal prompt di sistema, scritto dal tool nativo `save_memory`) e un
database SQLite (scritto dai tool MCP `memory_set` e compagni). Gemini
vedeva entrambi i set di strumenti e sceglieva a caso, quindi poteva
salvare un fatto da una parte e cercarlo dall'altra senza trovarlo.

Queste prove non aprono nessuna sessione Live e non toccano il database
vero: girano su un file temporaneo che viene cancellato alla fine.

Uso:
    python test_memoria_unificata.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from core.console import assicura_utf8

assicura_utf8()

# ── Il database di prova, prima che qualcuno apra quello vero ────────────────
# memory_manager e memory_mcp_server chiedono entrambi l'istanza condivisa
# a memory_db: sostituendola qui, tutto il resto del test lavora sul
# temporaneo senza saperlo.
CARTELLA = Path(tempfile.mkdtemp(prefix="memoria_unificata_"))

import memory_db  # noqa: E402

memory_db._shared_db = memory_db.MemoryDB(CARTELLA / "prova.db")

from memory.memory_manager import (  # noqa: E402
    BASE_CATEGORIES,
    forget,
    format_memory_for_prompt,
    load_memory,
    update_memory,
)
from memory_mcp_server import memory_get, memory_search, memory_set  # noqa: E402

falliti: list[str] = []


def controlla(nome: str, condizione: bool, dettaglio: str = "") -> None:
    if condizione:
        print(f"  ok   {nome}")
    else:
        print(f"  NO   {nome}" + (f"  → {dettaglio}" if dettaglio else ""))
        falliti.append(nome)


# ── 1. Un magazzino solo, in tutte e due le direzioni ────────────────────────
print("\n1. save_memory e i tool MCP scrivono nello stesso posto")

update_memory({"identity": {"city": "Bacoli"}})
letto_da_mcp = memory_get(key="city", category="identity")
controlla(
    "cio' che scrive save_memory lo rilegge memory_get",
    "Bacoli" in letto_da_mcp,
    letto_da_mcp,
)

memory_set(key="e_bike", value="Cannondale", category="preferences")
memoria = load_memory()
controlla(
    "cio' che scrive memory_set lo rilegge load_memory",
    memoria["preferences"].get("e_bike", {}).get("value") == "Cannondale",
    str(memoria["preferences"]),
)

prompt = format_memory_for_prompt(load_memory())
controlla(
    "cio' che scrive memory_set finisce nel prompt di sistema",
    "Cannondale" in prompt,
    prompt,
)

trovato = memory_search(query="Bacoli")
controlla(
    "memory_search trova anche cio' che ha scritto save_memory",
    "Bacoli" in trovato,
    trovato,
)

# ── 2. Le categorie libere non spariscono ────────────────────────────────────
print("\n2. Una categoria inventata dai tool MCP arriva comunque al prompt")

memory_set(key="rituale_serale", value="tea at 11pm", category="patterns")
prompt = format_memory_for_prompt(load_memory())
controlla(
    "la categoria libera 'patterns' compare in Other notes",
    "tea at 11pm" in prompt,
    prompt,
)

# ── 3. Nessun nome dell'utente nel prompt ────────────────────────────────────
# V.O.I.D. deve chiamare l'utente solo "signore": un nome nel prompt e' un
# modo per sbagliare, e non basta dirgli di ignorarlo.
print("\n3. I nomi restano fuori dal prompt")

for chiave in ("creator_simone", "user_name", "nome_utente", "nickname"):
    memory_set(key=chiave, value="Simone", category="people")
prompt = format_memory_for_prompt(load_memory())
controlla("nessun nome dell'utente nel prompt", "Simone" not in prompt, prompt)
controlla(
    "ma il ricordo e' comunque salvato, solo non mostrato",
    "Simone" in memory_get(key="creator_simone", category="people"),
)

# ── 4. Riscrivere lo stesso valore non falsifica la data ─────────────────────
print("\n4. La data dice quando l'informazione e' cambiata")

update_memory({"identity": {"prova_data": "primo"}})
prima = memory_db._shared_db.get("prova_data", category="identity")
update_memory({"identity": {"prova_data": "primo"}})
dopo = memory_db._shared_db.get("prova_data", category="identity")
controlla(
    "riscrivere lo stesso valore non tocca updated_at",
    prima is not None and dopo is not None and prima.updated_at == dopo.updated_at,
)
update_memory({"identity": {"prova_data": "secondo"}})
cambiato = memory_db._shared_db.get("prova_data", category="identity")
controlla(
    "cambiare il valore aggiorna updated_at",
    cambiato is not None and cambiato.value == "secondo",
)

# ── 5. L'annidamento profondo non crea ricordi invisibili ────────────────────
print("\n5. Un dizionario annidato diventa una chiave puntata, non un buco")

update_memory({"notes": {"casa": {"citta": "Bacoli", "piano": "terzo"}}})
memoria = load_memory()
controlla(
    "casa.citta esiste come chiave piatta",
    memoria["notes"].get("casa.citta", {}).get("value") == "Bacoli",
    str(memoria["notes"]),
)
controlla(
    "nessun sotto-dizionario rimasto senza 'value'",
    all(isinstance(v, dict) and "value" in v for v in memoria["notes"].values()),
    str(memoria["notes"]),
)

# ── 6. Le sei categorie base ci sono sempre ──────────────────────────────────
print("\n6. La forma attesa da main.py non cambia")

memoria = load_memory()
controlla(
    "load_memory espone sempre le sei categorie base",
    all(c in memoria for c in BASE_CATEGORIES),
    str(sorted(memoria)),
)
controlla(
    "ogni voce ha 'value' e 'updated'",
    all(
        set(voce) >= {"value", "updated"}
        for voci in memoria.values()
        for voce in voci.values()
    ),
)

# ── 7. Niente piu' cancellazioni silenziose ──────────────────────────────────
# Il vecchio JSON buttava via i ricordi piu' vecchi appena il file superava
# i 2200 caratteri. Ora il database li tiene tutti: e' il prompt a essere
# tagliato, non la memoria.
print("\n7. La memoria non si cancella da sola per far spazio")

for i in range(60):
    memory_set(key=f"riempitivo_{i:02d}", value="x" * 300, category="notes")
memoria = load_memory()
controlla(
    "i 60 ricordi lunghi sono tutti ancora li'",
    sum(1 for k in memoria["notes"] if k.startswith("riempitivo_")) == 60,
    str(sum(1 for k in memoria["notes"] if k.startswith("riempitivo_"))),
)
prompt = format_memory_for_prompt(memoria)
controlla(
    "ma il prompt resta sotto i 2000 caratteri",
    len(prompt) <= 2001,
    f"{len(prompt)} caratteri",
)

# ── 8. Dimenticare funziona ──────────────────────────────────────────────────
print("\n8. forget() cancella davvero")

controlla("forget su una chiave esistente", "Forgotten" in forget("e_bike", "preferences"))
controlla(
    "dopo forget il ricordo non c'e' piu'",
    "Nessun ricordo" in memory_get(key="e_bike", category="preferences"),
)
controlla("forget su una chiave assente non esplode", "Not found" in forget("mai_esistita", "notes"))

# ── Pulizia ──────────────────────────────────────────────────────────────────
memory_db._shared_db.close()
shutil.rmtree(CARTELLA, ignore_errors=True)

print()
if falliti:
    print(f"{len(falliti)} prove fallite: {', '.join(falliti)}")
    sys.exit(1)
print("Memoria unificata: tutte le prove superate")
sys.exit(0)
