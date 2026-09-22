"""
memory_db.py
------------
Memoria a lungo termine di Mark-XLVIII: storage SQLite persistente,
pensato per essere esposto a Gemini Live tramite tool MCP (memory_get,
memory_set, memory_search, memory_delete — vedi memory_mcp_server.py).

Design:
- Ogni ricordo è (category, key) -> value, con timestamp di
  creazione/aggiornamento. category è libera ma pensata per gruppi tipo
  "people", "projects", "learnings", "patterns" (stesse categorie viste
  nel diagramma Obsidian/Claude/MCP).
- La ricerca usa SQLite FTS5 se disponibile nel Python target; se FTS5
  non è compilato (capita su alcune build Linux minimali), il modulo
  passa automaticamente a una ricerca LIKE case-insensitive. Il
  chiamante non deve accorgersene: l'interfaccia di MemoryDB è identica
  in entrambi i casi.
"""

from __future__ import annotations

import sqlite3
import datetime
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass
class MemoryEntry:
    id: int
    category: str
    key: str
    value: str
    created_at: str
    updated_at: str

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "category": self.category,
            "key": self.key,
            "value": self.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class MemoryDB:
    """Storage a lungo termine per Mark-XLVIII, backend SQLite.

    Thread-safe a livello di singola istanza (usa un lock interno),
    perché la sessione Live e uno scheduler (es. APScheduler) potrebbero
    accedere al DB da thread diversi.
    """

    def __init__(self, db_path: str | Path = "mark_xlviii_memory.db"):
        self.db_path = str(db_path)
        self._lock = threading.Lock()
        # Chi vuole sapere quando i ricordi cambiano (la nota nel vault
        # Obsidian, vedi memory/vault_obsidian.py). Chiamati FUORI dal lock.
        self._osservatori: list[Callable[[], None]] = []
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        # WAL: lettori e scrittore non si bloccano a vicenda. Serve perche'
        # la sessione Live scrive mentre il prompt legge.
        try:
            self._conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass  # filesystem che non supporta WAL (rete, alcune sandbox)
        self._fts_enabled = self._init_schema()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------
    def _init_schema(self) -> bool:
        with self._lock, self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(category, key)
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_memories_category "
                "ON memories(category)"
            )

            fts_enabled = True
            try:
                self._conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts
                    USING fts5(key, value, category, content='memories', content_rowid='id')
                    """
                )
                # Trigger per tenere l'indice FTS sincronizzato con la tabella base
                self._conn.executescript(
                    """
                    CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                        INSERT INTO memories_fts(rowid, key, value, category)
                        VALUES (new.id, new.key, new.value, new.category);
                    END;
                    CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                        INSERT INTO memories_fts(memories_fts, rowid, key, value, category)
                        VALUES ('delete', old.id, old.key, old.value, old.category);
                    END;
                    CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
                        INSERT INTO memories_fts(memories_fts, rowid, key, value, category)
                        VALUES ('delete', old.id, old.key, old.value, old.category);
                        INSERT INTO memories_fts(rowid, key, value, category)
                        VALUES (new.id, new.key, new.value, new.category);
                    END;
                    """
                )
            except sqlite3.OperationalError:
                # FTS5 non compilato in questo build di sqlite3: si torna a LIKE.
                fts_enabled = False

            return fts_enabled

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    def set(self, key: str, value: str, category: str = "general") -> MemoryEntry:
        """Crea o aggiorna un ricordo. (category, key) è la chiave univoca."""
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO memories (category, key, value, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(category, key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (category, key, value, now, now),
            )
            row = self._conn.execute(
                "SELECT * FROM memories WHERE category = ? AND key = ?",
                (category, key),
            ).fetchone()
        self._avvisa_osservatori()
        return self._row_to_entry(row)

    def get(self, key: str, category: str | None = None) -> MemoryEntry | None:
        """Recupera un ricordo per chiave esatta. Se category è None cerca
        su tutte le categorie e restituisce il match più recente."""
        with self._lock:
            if category is not None:
                row = self._conn.execute(
                    "SELECT * FROM memories WHERE category = ? AND key = ?",
                    (category, key),
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT * FROM memories WHERE key = ? ORDER BY updated_at DESC LIMIT 1",
                    (key,),
                ).fetchone()
        return self._row_to_entry(row) if row else None

    def delete(self, key: str, category: str | None = None) -> int:
        """Elimina uno o più ricordi. Restituisce quante righe sono state cancellate."""
        with self._lock, self._conn:
            if category is not None:
                cur = self._conn.execute(
                    "DELETE FROM memories WHERE category = ? AND key = ?",
                    (category, key),
                )
            else:
                cur = self._conn.execute("DELETE FROM memories WHERE key = ?", (key,))
        if cur.rowcount:
            self._avvisa_osservatori()
        return cur.rowcount

    # ------------------------------------------------------------------
    # Osservatori
    # ------------------------------------------------------------------
    def aggiungi_osservatore(self, funzione: Callable[[], None]) -> None:
        """`funzione()` verra' chiamata dopo ogni set/delete riuscito.

        Deve ritornare subito (e' chiamata dal thread di chi salva, spesso
        il ciclo asyncio della sessione Live): il lavoro vero va rimandato.
        """
        self._osservatori.append(funzione)

    def _avvisa_osservatori(self) -> None:
        for funzione in list(self._osservatori):
            try:
                funzione()
            except Exception as e:
                # Un osservatore rotto non deve far fallire un salvataggio
                # che nel database e' gia' avvenuto.
                print(f"[Memoria] ⚠️ Osservatore fallito: {e}")

    def list_by_category(self, category: str, limit: int = 50) -> list[MemoryEntry]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM memories WHERE category = ? "
                "ORDER BY updated_at DESC LIMIT ?",
                (category, limit),
            ).fetchall()
        return [self._row_to_entry(r) for r in rows]

    def all(self, limit: int = 500) -> list[MemoryEntry]:
        """Tutti i ricordi, dal piu' recente. Serve alla vista a categorie
        di memory/memory_manager.py, che li impagina nel prompt di sistema."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM memories ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row_to_entry(r) for r in rows]

    # ------------------------------------------------------------------
    # Ricerca
    # ------------------------------------------------------------------
    def search(self, query: str, limit: int = 5) -> list[MemoryEntry]:
        """Ricerca full-text su key+value+category.
        Usa FTS5 se disponibile, altrimenti LIKE case-insensitive."""
        query = query.strip()
        if not query:
            return []

        with self._lock:
            if self._fts_enabled:
                try:
                    rows = self._conn.execute(
                        """
                        SELECT m.* FROM memories m
                        JOIN memories_fts f ON m.id = f.rowid
                        WHERE memories_fts MATCH ?
                        ORDER BY rank
                        LIMIT ?
                        """,
                        (self._to_fts_query(query), limit),
                    ).fetchall()
                    return [self._row_to_entry(r) for r in rows]
                except sqlite3.OperationalError:
                    pass  # query FTS malformata (es. caratteri speciali) -> fallback sotto

            like = f"%{query}%"
            rows = self._conn.execute(
                """
                SELECT * FROM memories
                WHERE key LIKE ? OR value LIKE ? OR category LIKE ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (like, like, like, limit),
            ).fetchall()
            return [self._row_to_entry(r) for r in rows]

    @staticmethod
    def _to_fts_query(query: str) -> str:
        # Ogni parola diventa un prefix match (es. "prog" trova "progetto").
        tokens = [t.replace('"', '') for t in query.split() if t.strip()]
        return " ".join(f'"{t}"*' for t in tokens) if tokens else query

    @staticmethod
    def _row_to_entry(row: sqlite3.Row) -> MemoryEntry:
        return MemoryEntry(
            id=row["id"],
            category=row["category"],
            key=row["key"],
            value=row["value"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def close(self) -> None:
        self._conn.close()


# ----------------------------------------------------------------------
# Istanza condivisa
# ----------------------------------------------------------------------
# Prima esistevano due memorie separate: questo database SQLite (usato dai
# tool MCP memory_set/memory_get/memory_search/memory_delete) e un file
# JSON (memory/long_term.json, usato dal tool nativo save_memory e dal
# prompt di sistema). Gemini vedeva entrambi i set di tool e sceglieva a
# caso, quindi poteva salvare un fatto in un posto e cercarlo nell'altro.
#
# Ora c'e' una sola tana: entrambe le strade passano di qui. Serve una
# sola istanza per processo, perche' due connessioni sqlite sullo stesso
# file possono scontrarsi ("database is locked") quando la sessione Live
# e lo scheduler scrivono insieme.

_shared_db: MemoryDB | None = None
_shared_lock = threading.Lock()


def default_db_path() -> Path:
    """Percorso ASSOLUTO del database, anche impacchettato con PyInstaller.

    Con un percorso relativo il file veniva creato nella working directory
    del processo: avviare V.O.I.D. da una cartella diversa faceva "sparire"
    tutti i ricordi.
    """
    import sys

    if getattr(sys, "frozen", False):
        base = Path(sys.executable).parent
    else:
        base = Path(__file__).resolve().parent
    return base / "mark_xlviii_memory.db"


def get_shared_db() -> MemoryDB:
    """La MemoryDB condivisa da tutto il processo. Creata alla prima chiamata."""
    global _shared_db
    if _shared_db is None:
        with _shared_lock:
            if _shared_db is None:
                _shared_db = MemoryDB(default_db_path())
                # La fotografia leggibile nel vault Obsidian. Solo qui, sul
                # database vero: i test che assegnano _shared_db a mano non
                # arrivano a scrivere nel vault dell'utente.
                try:
                    from memory.vault_obsidian import collega
                    collega(_shared_db)
                except Exception as e:
                    print(f"[Memoria] ⚠️ Nota nel vault Obsidian non collegata: {e}")
    return _shared_db
