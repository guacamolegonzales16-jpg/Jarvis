"""
test_memoria_db.py
------------------
Il magazzino dei ricordi (memory_db.py), su database usa e getta.

Qui si prova che:
- un ricordo e' (categoria, chiave) -> valore: salvarlo di nuovo lo
  aggiorna (stesso id, stessa data di nascita, data di modifica nuova);
- leggere con la categoria e' esatto, senza prende il piu' recente;
- cancellare con la categoria toglie quello, senza tutti quelli con quella
  chiave, e dice quanti;
- gli osservatori sentono ogni salvataggio e ogni cancellazione riuscita,
  non quelle a vuoto; uno che si rompe non fa fallire il salvataggio; sono
  chiamati fuori dal lucchetto (uno che rilegge il database non si blocca);
- elenchi per categoria e di tutto, dal piu' recente, con il tetto;
- la ricerca trova le parole anche dall'inizio ("prog" -> "progetto"),
  tutte quelle dette, senza maiuscole, anche nella categoria; segni strani
  non la rompono; dopo una modifica trova il valore nuovo e non il vecchio;
- il file resta: riaperto, i ricordi ci sono; e' in WAL; un database fatto
  dalla versione di prima si apre e si cerca;
- dieci thread che salvano insieme non perdono niente;
- il percorso e' assoluto, accanto al modulo (o all'eseguibile, impacchettato);
- l'istanza condivisa e' una sola, e collega il vault una volta.

Uso:
    python test_memoria_db.py
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

import memory_db as M
from core.console import assicura_utf8

assicura_utf8()

CARTELLA = Path(tempfile.mkdtemp(prefix="void_test_memoria_db_"))
# Nessuno deve arrivare al database vero: l'istanza condivisa si costruisce su una copia.
M.default_db_path = lambda: CARTELLA / "condiviso.db"  # type: ignore[assignment]
ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


print("--- 1. salvare e leggere ---")
db = M.MemoryDB(CARTELLA / "uno.db")
e = db.set("nome", "Alberto", category="identity")
check("salvato", e.category == "identity" and e.key == "nome" and e.value == "Alberto" and e.id > 0)
check("le due date uguali alla nascita", e.created_at == e.updated_at and "T" in e.created_at)
check("to_dict", e.to_dict() == {"id": e.id, "category": "identity", "key": "nome", "value": "Alberto",
                                  "created_at": e.created_at, "updated_at": e.updated_at})
check("senza categoria: general", db.set("x", "1").category == "general")
time.sleep(0.01)
e2 = db.set("nome", "Alberto R.", category="identity")
check("risalvato: aggiornato, stesso id", e2.id == e.id and e2.value == "Alberto R.")
check("nato quando era nato, modificato adesso", e2.created_at == e.created_at and e2.updated_at > e.updated_at)
check("non raddoppiato", len(db.list_by_category("identity")) == 1)
check("stessa chiave in un'altra categoria: un altro ricordo", db.set("nome", "Void", category="progetti").id != e.id)
check("leggere con la categoria", (r := db.get("nome", category="identity")) is not None and r.value == "Alberto R.")
check("senza categoria: il piu' recente", (r := db.get("nome")) is not None and r.value == "Void")
check("una chiave che non c'e'", db.get("niente") is None and db.get("nome", category="altro") is None)
check("la chiave e' esatta", db.get("NOME", category="identity") is None)

print("--- 2. cancellare ---")
db.set("colore", "blu", category="gusti")
db.set("colore", "rosso", category="auto")
check("con la categoria: solo quello", db.delete("colore", category="auto") == 1 and db.get("colore") is not None)
db.set("colore", "rosso", category="auto")
check("senza: tutti quelli con la chiave", db.delete("colore") == 2 and db.get("colore") is None)
check("niente da cancellare: zero", db.delete("colore") == 0)

print("--- 3. osservatori ---")
sentiti: list[str] = []
db.aggiungi_osservatore(lambda: sentiti.append("a"))
db.set("k", "v")
check("sentono un salvataggio", sentiti == ["a"])
db.delete("k")
check("e una cancellazione", sentiti == ["a", "a"])
db.delete("k")
check("non una cancellazione a vuoto", sentiti == ["a", "a"])


def rotto() -> None:
    raise RuntimeError("osservatore rotto")


db.aggiungi_osservatore(rotto)
letti: list[int] = []
db.aggiungi_osservatore(lambda: letti.append(len(db.all())))
finito = threading.Event()


def salva() -> None:
    try:
        db.set("k2", "v2")
    finally:
        finito.set()


threading.Thread(target=salva, daemon=True).start()
check("uno rotto non ferma il salvataggio, chi rilegge non si blocca", finito.wait(5) and letti != []
      and db.get("k2") is not None)
check("e gli altri osservatori sentono lo stesso", sentiti.count("a") == 3)

print("--- 4. elenchi ---")
db2 = M.MemoryDB(CARTELLA / "due.db")
for i in range(5):
    db2.set(f"p{i}", f"valore {i}", category="progetti")
    time.sleep(0.002)
db2.set("altro", "x", category="note")
check("per categoria, dal piu' recente", [x.key for x in db2.list_by_category("progetti")] == ["p4", "p3", "p2", "p1", "p0"])
check("con il tetto", [x.key for x in db2.list_by_category("progetti", limit=2)] == ["p4", "p3"])
check("tutto, dal piu' recente", [x.key for x in db2.all()][:2] == ["altro", "p4"] and len(db2.all()) == 6)
check("tutto con il tetto", len(db2.all(limit=3)) == 3)
check("una categoria vuota", db2.list_by_category("vuota") == [])

print("--- 5. ricerca ---")
db3 = M.MemoryDB(CARTELLA / "tre.db")
db3.set("progetto_principale", "V.O.I.D., un assistente vocale", category="projects")
db3.set("cane", "si chiama Pippo ed e' un beagle", category="relationships")
db3.set("musica", "ascolta rock italiano", category="preferences")
db3.set("scuola", "liceo scientifico, terza", category="identity")
check("vuota: niente", db3.search("") == [] and db3.search("   ") == [])
check("una parola dall'inizio", [x.key for x in db3.search("prog")] == ["progetto_principale"])
check("nel valore", [x.key for x in db3.search("beagle")] == ["cane"])
check("senza maiuscole", [x.key for x in db3.search("PIPPO")] == ["cane"])
check("una virgoletta in mezzo si ignora", [x.key for x in db3.search('Pip"po')] == ["cane"])
check("un trattino unisce due parole", [x.key for x in db3.search("rock-italiano")] == ["musica"])
check("dall'inizio della parola, non da meta'", db3.search("getto") == [])
try:
    db3.search("pip\x00po")
    check("un carattere nullo non la rompe", True)
except Exception as ex:  # noqa: BLE001
    check("un carattere nullo non la rompe", False, f"{type(ex).__name__}: {ex}")
check("tutte le parole dette", [x.key for x in db3.search("rock italiano")] == ["musica"]
      and db3.search("rock beagle") == [])
check("anche nella categoria", "scuola" in [x.key for x in db3.search("identity")])
for strana in ('"', "pip\"po", "(", "a OR", "-", "*", "NEAR(", ":", "rock'n'roll", "AND"):
    try:
        db3.search(strana)
        riuscita = True
    except Exception as ex:  # noqa: BLE001
        riuscita = False
        print("   ", strana, type(ex).__name__, ex)
    check(f"un segno strano non la rompe: {strana!r}", riuscita)
check("con il tetto", len(db3.search("a", limit=1)) <= 1)
db3.set("cane", "si chiama Fido", category="relationships")
check("dopo una modifica trova il nuovo", [x.key for x in db3.search("fido")] == ["cane"])
check("e non il vecchio", db3.search("beagle") == [])
db3.delete("cane")
check("dopo una cancellazione non lo trova", db3.search("fido") == [])
for i in range(8):
    db3.set(f"nota{i}", "parola comune")
check("di solito cinque", len(db3.search("comune")) == 5)
controllo = sqlite3.connect(CARTELLA / "tre.db")
try:
    controllo.execute("INSERT INTO memories_fts (memories_fts, rank) VALUES ('integrity-check', 1)")
    check("l'indice e' uguale ai ricordi, dopo modifiche e cancellazioni", True)
except sqlite3.DatabaseError as ex:
    check("l'indice e' uguale ai ricordi, dopo modifiche e cancellazioni", False, str(ex))
controllo.close()

# Un SQLite senza FTS5: si cerca con LIKE, con le stesse regole.
vero_indice = M._INDICE_TESTO
M._INDICE_TESTO = "CREATE VIRTUAL TABLE memories_fts USING modulo_che_non_esiste(a);"
try:
    senza = M.MemoryDB(CARTELLA / "senza_indice.db")
finally:
    M._INDICE_TESTO = vero_indice
senza.set("cane", "si chiama Pippo", category="relationships")
senza.set("musica", "rock italiano", category="preferences")
check("senza indice: si trova lo stesso", [x.key for x in senza.search("PIPPO")] == ["cane"])
check("senza indice: tutte le parole", [x.key for x in senza.search("italiano rock")] == ["musica"]
      and senza.search("rock pippo") == [])
check("senza indice: anche la categoria", [x.key for x in senza.search("relation")] == ["cane"])
senza.close()

print("--- 6. il file ---")
db.close()
riaperto = M.MemoryDB(CARTELLA / "uno.db")
check("riaperto, i ricordi ci sono", (r := riaperto.get("nome", category="identity")) is not None and r.value == "Alberto R.")
check("e si cercano", [x.key for x in riaperto.search("alberto")] == ["nome"])
modo = sqlite3.connect(CARTELLA / "uno.db").execute("PRAGMA journal_mode").fetchone()[0]
check("in WAL", modo == "wal", modo)
check("il percorso scritto", str(riaperto.db_path).endswith("uno.db"))
riaperto.close()

# Un database com'era fatto dalla versione di prima: stesse tabelle, stessi nomi.
vecchio = CARTELLA / "vecchio.db"
c = sqlite3.connect(vecchio)
c.executescript("""
CREATE TABLE memories (id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL, key TEXT NOT NULL,
    value TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(category, key));
CREATE VIRTUAL TABLE memories_fts USING fts5(key, value, category, content='memories', content_rowid='id');
CREATE TRIGGER memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, key, value, category) VALUES (new.id, new.key, new.value, new.category); END;
CREATE TRIGGER memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, key, value, category)
    VALUES ('delete', old.id, old.key, old.value, old.category); END;
CREATE TRIGGER memories_au AFTER UPDATE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, key, value, category)
    VALUES ('delete', old.id, old.key, old.value, old.category);
    INSERT INTO memories_fts(rowid, key, value, category) VALUES (new.id, new.key, new.value, new.category); END;
INSERT INTO memories (category, key, value, created_at, updated_at)
    VALUES ('identity', 'citta', 'vive a Torino', '2026-09-08T10:00:00+00:00', '2026-09-08T10:00:00+00:00');
""")
c.commit()
c.close()
db4 = M.MemoryDB(vecchio)
check("un database di prima si legge", (r := db4.get("citta")) is not None and r.value == "vive a Torino")
check("e si cerca", [x.key for x in db4.search("torino")] == ["citta"])
db4.set("citta", "vive a Milano", category="identity")
check("e si aggiorna con l'indice a posto", [x.key for x in db4.search("milano")] == ["citta"] and db4.search("torino") == [])
db4.close()

print("--- 7. thread ---")
db5 = M.MemoryDB(CARTELLA / "cinque.db")
errori: list[BaseException] = []


def scrivi(n: int) -> None:
    try:
        for i in range(30):
            db5.set(f"t{n}_{i}", f"valore {n} {i}", category=f"thread{n % 3}")
            db5.search("valore")
    except BaseException as ex:  # noqa: BLE001
        errori.append(ex)


fili = [threading.Thread(target=scrivi, args=(n,)) for n in range(10)]
for f in fili:
    f.start()
for f in fili:
    f.join(30)
check("dieci thread insieme: niente errori", not errori, str(errori[:1]))
check("e niente perso", len(db5.all(limit=1000)) == 300)

print("--- 8. dove sta, e l'istanza condivisa ---")
import importlib  # noqa: E402

importlib.reload(M)
percorso = M.default_db_path()
check("percorso assoluto, accanto al modulo", percorso.is_absolute() and percorso.parent == Path(str(M.__file__)).resolve().parent
      and percorso.name == "abyss_vii_memory.db", str(percorso))
sys.frozen = True  # type: ignore[attr-defined]
try:
    check("impacchettato: accanto all'eseguibile", M.default_db_path() == Path(sys.executable).parent / "abyss_vii_memory.db")
finally:
    del sys.frozen  # type: ignore[attr-defined]
M.default_db_path = lambda: CARTELLA / "condiviso.db"  # type: ignore[assignment]
collegati: list[object] = []
sys.modules["memory.vault_obsidian"] = types.SimpleNamespace(collega=collegati.append)  # type: ignore[assignment]
try:
    M._shared_db = None
    primo = M.get_shared_db()
    secondo = M.get_shared_db()
    check("una sola istanza", primo is secondo and Path(primo.db_path) == CARTELLA / "condiviso.db")
    check("collegata al vault una volta", collegati == [primo])
    M._shared_db = None
    sys.modules["memory.vault_obsidian"] = types.SimpleNamespace(  # type: ignore[assignment]
        collega=lambda d: (_ for _ in ()).throw(RuntimeError("vault rotto")))
    check("un vault rotto non impedisce la memoria", M.get_shared_db() is not None)
    contate: list[object] = []
    M._shared_db = None
    vero_costruttore = M.MemoryDB

    def lento(percorso: object) -> object:
        time.sleep(0.05)
        contate.append(percorso)
        return vero_costruttore(percorso)  # type: ignore[arg-type]

    M.MemoryDB = lento  # type: ignore[assignment,misc]
    risultati: list[object] = []
    fili = [threading.Thread(target=lambda: risultati.append(M.get_shared_db())) for _ in range(5)]
    for f in fili:
        f.start()
    for f in fili:
        f.join(10)
    check("cinque thread insieme: un'istanza sola", len(contate) == 1 and len({id(r) for r in risultati}) == 1)
finally:
    sys.modules.pop("memory.vault_obsidian", None)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
