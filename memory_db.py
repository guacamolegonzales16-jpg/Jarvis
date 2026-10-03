"""
memory_db.py
------------
Il magazzino dei ricordi di V.O.I.D.: un file SQLite accanto al codice.

Un ricordo e' una coppia (categoria, chiave) con il suo valore e due date,
di nascita e dell'ultima modifica. Le categorie sono libere ("identity",
"projects", "lezioni"...): le sceglie chi salva.

Chi lo usa: i tool MCP memory_get/set/search/delete (memory_mcp_server.py),
la vista a categorie del prompt di sistema (memory/memory_manager.py), le
lezioni (core/lezioni.py) e la nota nel vault Obsidian, che si fa avvisare
a ogni modifica (memory/vault_obsidian.py).

Tre scelte:
- **Le tabelle sono quelle del file che c'e' gia'**: nomi e colonne non si
  toccano, o i ricordi salvati finora non si leggerebbero piu'.
- **La ricerca usa l'indice di testo di SQLite (FTS5)**, tenuto allineato da
  tre trigger: ogni parola cercata vale anche come inizio di parola, e
  servono tutte. Se questo SQLite non ha FTS5, o la frase cercata non e'
  una domanda valida per l'indice, si cerca con LIKE.
- **Una connessione sola, con un lucchetto**: la sessione Live, il thread
  della memoria MCP e il ripasso scrivono da thread diversi. Il file e' in
  WAL, cosi' chi legge non aspetta chi scrive.
"""

from __future__ import annotations

import sqlite3
import sys
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

NOME_FILE = "abyss_vii_memory.db"

# Le colonne del file che c'e' gia', nell'ordine in cui le legge MemoryEntry.
# Nomi e tipi non si cambiano: i ricordi salvati finora stanno li'.
COLONNE = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "category": "TEXT NOT NULL",
    "key": "TEXT NOT NULL",
    "value": "TEXT NOT NULL",
    "created_at": "TEXT NOT NULL",
    "updated_at": "TEXT NOT NULL",
}
_COLONNE = ", ".join(COLONNE)
_TABELLE = (
    f"CREATE TABLE IF NOT EXISTS memories ({', '.join(f'{nome} {tipo}' for nome, tipo in COLONNE.items())},"
    " UNIQUE (category, key));"
    " CREATE INDEX IF NOT EXISTS idx_memories_category ON memories (category);"
)

# L'indice di testo non tiene una copia dei ricordi (content='memories'):
# tre trigger gli dicono cosa e' entrato, uscito o cambiato. Un cambio e'
# un'uscita piu' un'entrata. I nomi dei trigger sono quelli del file che
# c'e' gia': con un nome nuovo "IF NOT EXISTS" ne creerebbe un secondo, e
# ogni ricordo finirebbe nell'indice due volte.
_ENTRA = "INSERT INTO memories_fts (rowid, key, value, category) VALUES (new.id, new.key, new.value, new.category);"
_ESCE = ("INSERT INTO memories_fts (memories_fts, rowid, key, value, category)"
         " VALUES ('delete', old.id, old.key, old.value, old.category);")
_INDICE_TESTO = " ".join([
    "CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts"
    " USING fts5(key, value, category, content='memories', content_rowid='id');",
    *(f"CREATE TRIGGER IF NOT EXISTS memories_{nome} AFTER {quando} ON memories BEGIN {cosa} END;"
      for nome, quando, cosa in (("ai", "INSERT", _ENTRA), ("ad", "DELETE", _ESCE), ("au", "UPDATE", f"{_ESCE} {_ENTRA}"))),
])


@dataclass
class MemoryEntry:
    """Un ricordo com'e' nel file: le colonne di COLONNE, nello stesso ordine."""

    id: int             # il numero della riga, lo stesso nell'indice di testo
    category: str       # "identity", "projects", "lezioni"...: la sceglie chi salva
    key: str            # unica dentro la sua categoria
    value: str          # il ricordo
    created_at: str     # quando e' nato, ISO 8601 in UTC
    updated_at: str     # l'ultima modifica, ISO 8601 in UTC

    def to_dict(self) -> dict:
        return asdict(self)


def domanda_per_indice(testo: str) -> str:
    """«prog rock» -> «"prog"* "rock"*»: ogni parola anche come inizio, e tutte richieste.

    Le virgolette tolte e ogni parola fra virgolette: cosi' "OR", "NEAR(" o
    un trattino non diventano operatori dell'indice.
    """
    parole = (p.replace('"', "") for p in testo.split())
    return " ".join(f'"{p}"*' for p in parole if p)


class MemoryDB:
    """I ricordi in un file SQLite. Si puo' usare da piu' thread."""

    def __init__(self, db_path: str | Path = NOME_FILE):
        self.db_path = str(db_path)
        self._lucchetto = threading.Lock()
        # Chiamati dopo ogni modifica riuscita, fuori dal lucchetto.
        self._chi_ascolta: list[Callable[[], None]] = []
        self._db = sqlite3.connect(self.db_path, check_same_thread=False)
        try:
            self._db.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass    # un disco che non lo permette: si va avanti senza
        self._con_indice = self._prepara()

    def _prepara(self) -> bool:
        """Crea le tabelle che mancano. Vero se c'e' l'indice di testo."""
        with self._lucchetto, self._db:
            self._db.executescript(_TABELLE)
            try:
                self._db.executescript(_INDICE_TESTO)
            except sqlite3.OperationalError:
                return False     # SQLite senza FTS5
        return True

    def _leggi(self, sql: str, *argomenti: object) -> list[MemoryEntry]:
        with self._lucchetto:
            return [MemoryEntry(*riga) for riga in self._db.execute(sql, argomenti).fetchall()]

    # ── scrivere ──────────────────────────────────────────────────────

    def set(self, key: str, value: str, category: str = "general") -> MemoryEntry:
        """Salva il ricordo, o aggiorna quello con la stessa categoria e chiave."""
        adesso = datetime.now(timezone.utc).isoformat()
        with self._lucchetto, self._db:
            self._db.execute(
                "INSERT INTO memories (category, key, value, created_at, updated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (category, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (category, key, value, adesso, adesso))
            riga = self._db.execute(f"SELECT {_COLONNE} FROM memories WHERE category = ? AND key = ?",
                                    (category, key)).fetchone()
        self._avvisa()
        return MemoryEntry(*riga)

    def delete(self, key: str, category: str | None = None) -> int:
        """Toglie il ricordo (senza categoria: tutti quelli con quella chiave). Quanti ne ha tolti."""
        with self._lucchetto, self._db:
            if category is None:
                tolti = self._db.execute("DELETE FROM memories WHERE key = ?", (key,)).rowcount
            else:
                tolti = self._db.execute("DELETE FROM memories WHERE category = ? AND key = ?",
                                         (category, key)).rowcount
        if tolti:
            self._avvisa()
        return tolti

    # ── chi vuole sapere quando cambia ────────────────────────────────

    def aggiungi_osservatore(self, funzione: Callable[[], None]) -> None:
        """`funzione()` dopo ogni salvataggio o cancellazione riuscita.

        Si chiama dal thread di chi salva (spesso il ciclo della voce): deve
        tornare subito e rimandare il lavoro vero.
        """
        self._chi_ascolta.append(funzione)

    def _avvisa(self) -> None:
        for funzione in list(self._chi_ascolta):
            try:
                funzione()
            except Exception as e:  # noqa: BLE001 — il ricordo e' gia' salvato: non si torna indietro per lui
                print(f"[Memoria] ⚠️ Osservatore fallito: {e}")

    # ── leggere ───────────────────────────────────────────────────────

    def get(self, key: str, category: str | None = None) -> MemoryEntry | None:
        """Il ricordo con quella chiave; senza categoria, il piu' recente fra tutte."""
        if category is None:
            trovati = self._leggi(f"SELECT {_COLONNE} FROM memories WHERE key = ? ORDER BY updated_at DESC LIMIT 1",
                                  key)
        else:
            trovati = self._leggi(f"SELECT {_COLONNE} FROM memories WHERE category = ? AND key = ?", category, key)
        return trovati[0] if trovati else None

    def list_by_category(self, category: str, limit: int = 50) -> list[MemoryEntry]:
        return self._leggi(f"SELECT {_COLONNE} FROM memories WHERE category = ? ORDER BY updated_at DESC LIMIT ?",
                           category, limit)

    def all(self, limit: int = 500) -> list[MemoryEntry]:
        """Tutti, dal piu' recente: la vista a categorie del prompt li impagina."""
        return self._leggi(f"SELECT {_COLONNE} FROM memories ORDER BY updated_at DESC LIMIT ?", limit)

    def search(self, query: str, limit: int = 5) -> list[MemoryEntry]:
        """I ricordi con tutte le parole di `query`, in chiave, valore o categoria."""
        parole = query.split()
        if not parole:
            return []
        domanda = domanda_per_indice(query)
        if self._con_indice and domanda:
            try:
                return self._leggi(
                    f"SELECT {', '.join('m.' + c for c in _COLONNE.split(', '))} FROM memories AS m "
                    "JOIN memories_fts ON memories_fts.rowid = m.id WHERE memories_fts MATCH ? ORDER BY rank LIMIT ?",
                    domanda, limit)
            except sqlite3.OperationalError:
                pass     # l'indice non capisce la domanda: si cerca a mano
        # LIKE ignora maiuscole e minuscole (delle lettere senza accento).
        condizioni = " AND ".join(["(key LIKE ? OR value LIKE ? OR category LIKE ?)"] * len(parole))
        argomenti = [f"%{p}%" for p in parole for _ in range(3)]
        return self._leggi(f"SELECT {_COLONNE} FROM memories WHERE {condizioni} ORDER BY updated_at DESC LIMIT ?",
                           *argomenti, limit)

    def close(self) -> None:
        self._db.close()


# ══════════════════════════════════════════════════════════════════════
#  Una sola per processo
# ══════════════════════════════════════════════════════════════════════
# Tutte le strade per i ricordi passano di qui (i tool MCP, save_memory, il
# prompt): due connessioni allo stesso file da thread diversi finirebbero
# in "database is locked". Le prove assegnano _shared_db a mano, prima.

_shared_db: MemoryDB | None = None
_lucchetto_condiviso = threading.Lock()


def default_db_path() -> Path:
    """Il file dei ricordi, con il percorso intero.

    Relativo, finiva nella cartella da cui si avviava V.O.I.D.: da un'altra
    cartella i ricordi "sparivano". Impacchettato (PyInstaller), sta
    accanto all'eseguibile.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / NOME_FILE
    return Path(__file__).resolve().parent / NOME_FILE


def get_shared_db() -> MemoryDB:
    """La MemoryDB di tutto il processo, aperta alla prima chiamata."""
    global _shared_db
    with _lucchetto_condiviso:
        if _shared_db is None:
            _shared_db = MemoryDB(default_db_path())
            # La nota leggibile nel vault Obsidian: solo per il database vero,
            # cosi' le prove che si fanno il loro non scrivono nel vault.
            try:
                from memory.vault_obsidian import collega
                collega(_shared_db)
            except Exception as e:  # noqa: BLE001 — senza la nota la memoria funziona lo stesso
                print(f"[Memoria] ⚠️ Nota nel vault Obsidian non collegata: {e}")
        return _shared_db
