"""
test_vista_memoria.py
---------------------
La vista per gruppi dei ricordi (memory/memory_manager.py), su un
database usa e getta. Il giro con i tool MCP lo prova
test_memoria_unificata.py; qui i dettagli:

- load_memory ha sempre i sei gruppi di base, e senza database non solleva;
- update_memory: valori semplici, nell'involucro, annidati (chiave
  puntata), vuoti saltati, troppo lunghi tagliati; un valore uguale non si
  riscrive; un ricordo che non si salva non ferma gli altri;
- forget con e senza gruppo;
- il blocco del prompt: identita' nell'ordine giusto, i nomi mai (anche
  in chiavi composte), quanti ricordi per gruppo, le note libere, le
  lezioni fuori, il tetto dei 2000 caratteri.

Uso:
    python test_vista_memoria.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import memory_db
from core.console import assicura_utf8

assicura_utf8()
CARTELLA = Path(tempfile.mkdtemp(prefix="void_test_vista_memoria_"))
memory_db._shared_db = memory_db.MemoryDB(CARTELLA / "memoria.db")

from memory import memory_manager as MM  # noqa: E402

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


db = memory_db._shared_db

print("--- 1. leggere ---")
m = MM.load_memory()
check("vuota: i sei gruppi, vuoti", m == {g: {} for g in MM.BASE_CATEGORIES}, str(m))
db.set("citta", "Bacoli", category="identity")
db.set("rituale", "te' alle 23", category="patterns")
m = MM.load_memory()
check("ogni voce: valore e data", m["identity"]["citta"]["value"] == "Bacoli"
      and len(m["identity"]["citta"]["updated"]) == 10)
check("anche i gruppi liberi", m["patterns"]["rituale"]["value"] == "te' alle 23")
vero = memory_db._shared_db


class Rotto:
    def all(self) -> list:
        raise RuntimeError("database rotto")


memory_db._shared_db = Rotto()  # type: ignore[assignment]
check("database rotto: i gruppi vuoti, niente eccezioni", MM.load_memory() == {g: {} for g in MM.BASE_CATEGORIES})
memory_db._shared_db = vero

print("--- 2. salvare ---")
m = MM.update_memory({"preferences": {"musica": "rock", "colore": {"value": "blu"}, "casa": {"citta": "Bacoli",
                                                                                        "piano": {"numero": 3}},
                                      "vuoto": "  ", "niente": None}})
p = m["preferences"]
check("semplice e nell'involucro", p["musica"]["value"] == "rock" and p["colore"]["value"] == "blu")
check("annidato: chiave puntata", p["casa.citta"]["value"] == "Bacoli" and p["casa.piano.numero"]["value"] == "3",
      str(sorted(p)))
check("vuoti e None saltati", "vuoto" not in p and "niente" not in p)
lungo = "parola " * 100
MM.update_memory({"notes": {"lungo": lungo}})
salvato = MM.load_memory()["notes"]["lungo"]["value"]
check("troppo lungo: tagliato col segno", len(salvato) <= MM.MAX_VALUE_LENGTH + 1 and salvato.endswith("…"),
      str(len(salvato)))
check("un valore corto resta intero", MM.load_memory()["preferences"]["musica"]["value"] == "rock")
prima = db.get("musica", category="preferences")
import time  # noqa: E402

time.sleep(0.01)
MM.update_memory({"preferences": {"musica": "rock"}})
dopo = db.get("musica", category="preferences")
check("uguale: non si riscrive (la data dice quando e' cambiato)", prima is not None and dopo is not None
      and prima.updated_at == dopo.updated_at)
MM.update_memory({"preferences": {"musica": "jazz"}})
cambiato = db.get("musica", category="preferences")
check("diverso: si riscrive", cambiato is not None and cambiato.value == "jazz" and dopo is not None
      and cambiato.updated_at > dopo.updated_at)
MM.update_memory({"  ": {"senza_gruppo": "x"}, "preferences": "non un dizionario"})
check("gruppo vuoto: notes; voci non dizionario ignorate", db.get("senza_gruppo", category="notes") is not None)
check("niente da salvare: restituisce la memoria", "preferences" in MM.update_memory({}) and "notes" in
      MM.update_memory(None))  # type: ignore[arg-type]
vero_set = db.set


def set_capriccioso(key: str, value: str, category: str = "general") -> memory_db.MemoryEntry:
    if key == "guasto":
        raise RuntimeError("disco pieno")
    return vero_set(key, value, category=category)


db.set = set_capriccioso  # type: ignore[method-assign]
MM.update_memory({"notes": {"guasto": "a", "dopo_il_guasto": "b"}})
db.set = vero_set  # type: ignore[method-assign]
check("un ricordo che non si salva non ferma gli altri", db.get("dopo_il_guasto", category="notes") is not None)

print("--- 3. dimenticare ---")
db.set("x", "1", category="notes")
db.set("x", "2", category="patterns")
check("col gruppo", MM.forget("x", "notes") == "Tolto: notes/x" and db.get("x") is not None)
check("senza gruppo: tutti", MM.forget("x", "") == "Tolto: /x" and db.get("x") is None)
check("che non c'era", MM.forget("x", "notes") == "Non c'era: notes/x")

print("--- 4. nel prompt ---")
check("niente memoria: niente blocco", MM.format_memory_for_prompt(None) == "" and MM.format_memory_for_prompt({}) == "")
check("solo gruppi vuoti: niente blocco", MM.format_memory_for_prompt({g: {} for g in MM.BASE_CATEGORIES}) == "")
finta = {
    "identity": {"hobby": {"value": "scacchi"}, "city": {"value": "Bacoli"}, "age": {"value": "16"},
                 "user_name": {"value": "Simone"}, "creator.nome": {"value": "Judith"}, "vuota": {"value": ""}},
    "preferences": {f"p{i:02d}": {"value": f"gusto {i}"} for i in range(20)},
    "relationships": {"amico_migliore": {"value": "Luca, compagno di banco"}, "nickname_di_luca": {"value": "Lu"}},
    "notes": {f"n{i}": {"value": f"nota {i}"} for i in range(10)},
    "patterns": {f"r{i}": {"value": f"rito {i}"} for i in range(10)},
    "amici": {"nickname_online": {"value": "Zorro99"}},
    "lezioni": {"L123456": {"value": "fai i compiti da solo"}},
}
testo = MM.format_memory_for_prompt(finta)
righe = testo.splitlines()
check("comincia col titolo e finisce a capo", righe[0].startswith("[COSA SAI DI QUESTA PERSONA") and testo.endswith("\n"))
check("identita': prima eta' e citta', poi il resto", righe[1:4] == ["Age: 16", "City: Bacoli", "Hobby: scacchi"],
      str(righe[1:4]))
check("i nomi mai, nemmeno in chiavi composte", all(n not in testo for n in ("Simone", "Judith", "Lu\n", "Lu ", "Zorro")),
      testo)
check("ma il resto della persona si'", "Luca, compagno di banco" in testo)
check("un valore vuoto non fa riga", "Vuota" not in testo)
check("gusti: al massimo quindici", "gusto 14" in testo and "gusto 15" not in testo)
check("con il titolo del gruppo", "Gusti e abitudini:" in testo and "Persone della sua vita:" in testo)
check("un gruppo vuoto non ha titolo", "Desideri e piani:" not in testo and "Progetti e obiettivi:" not in testo)
check("note e gruppi liberi: otto per gruppo", "nota 7" in testo and "nota 8" not in testo and "rito 7" in testo
      and "rito 8" not in testo)
check("le lezioni no (hanno un blocco loro)", "fai i compiti" not in testo)
check("i gruppi liberi dopo notes, e in tutto sedici", testo.count("  - n") == 8 and testo.count("  - r") == 8)
grande = {"notes": {f"chiave{i}": {"value": "x" * 300} for i in range(8)},
          "preferences": {f"g{i}": {"value": "y" * 300} for i in range(15)}}
testo = MM.format_memory_for_prompt(grande)
check("al massimo duemila caratteri", len(testo) <= MM.MASSIMO_PROMPT + 1 and testo.endswith("…\n"), str(len(testo)))
check("quello che c'e' nel database finisce nel prompt", "Bacoli" in MM.format_memory_for_prompt(MM.load_memory()))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
