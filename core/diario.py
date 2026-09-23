"""
core/diario.py
---------------
Il diario delle conversazioni: cosa e' stato detto, da chi, e quando.

PERCHE' NON BASTAVA LA MEMORIA CHE C'ERA
V.O.I.D. sapeva gia' ricordare dei fatti — "si chiama Alberto", "parla
italiano" — perche' li salvava lui quando gli sembravano importanti. E'
una memoria di conclusioni: tiene il risultato e butta via il discorso.

Qui invece si tiene il discorso. Serve a rispondere a domande che con i
soli fatti non si possono nemmeno formulare: "cosa ti avevo chiesto ieri
sera", "come si chiamava quel gioco di cui parlavamo", "l'avevamo gia'
provata questa cosa?". Sono domande sul passato, non sul presente, e
senza un registro di quello che e' stato detto non hanno risposta.

COSA CI FINISCE
Ogni battuta: la trascrizione di quello che dice l'utente e quello che
risponde V.O.I.D., con l'istante e la sessione. Niente audio, niente
schermate: solo testo, in un file che resta su questo computer e non
viene versionato.

COME SI RITROVA
Ricerca a parole (FTS5 di SQLite), che e' la stessa cosa che fa la
memoria dei fatti. Non si carica tutto nel prompt — sarebbero centinaia
di migliaia di parole — ma si da' a V.O.I.D. un riassunto degli ultimi
scambi e uno strumento per cercare quando gli serve.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ARCHIVIO = BASE_DIR / "memory" / "conversazioni.db"

# Battute piu' corte di cosi' non valgono la pena di essere ricordate:
# "si", "ok", "grazie" riempiono l'archivio senza dire niente.
MINIMO_CARATTERI = 4

# Un limite alla lunghezza della singola battuta: una risposta lunghissima
# si ricorda per intero solo nella sua prima parte, che e' quella che
# contiene di cosa si stava parlando.
MASSIMO_CARATTERI = 4000


class Diario:
    """L'archivio delle conversazioni. Una istanza per programma."""

    def __init__(self, percorso: str | Path = ARCHIVIO) -> None:
        self.percorso = Path(percorso)
        self.percorso.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # Ci scrivono il thread della sessione e quello degli strumenti.
        self._conn = sqlite3.connect(str(self.percorso), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self.ricerca_piena = self._prepara()

    # ------------------------------------------------------------------

    def _prepara(self) -> bool:
        with self._lock, self._conn:
            # SQLite di norma aspetta che il disco confermi ogni singola
            # scrittura. Per un registro di conversazioni non serve: nel
            # caso peggiore — la corrente che va via nell'istante esatto —
            # si perdono le ultime battute, non l'archivio. In cambio la
            # scrittura costa un terzo, e queste sono chiamate che
            # avvengono mentre V.O.I.D. sta parlando.
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("""
                CREATE TABLE IF NOT EXISTS scambi (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    quando TEXT NOT NULL,
                    sessione TEXT NOT NULL,
                    chi TEXT NOT NULL,
                    testo TEXT NOT NULL
                )
            """)
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_scambi_quando ON scambi(quando)")

            try:
                self._conn.execute("""
                    CREATE VIRTUAL TABLE IF NOT EXISTS scambi_fts
                    USING fts5(testo, content='scambi', content_rowid='id')
                """)
                self._conn.executescript("""
                    CREATE TRIGGER IF NOT EXISTS scambi_ai AFTER INSERT ON scambi BEGIN
                        INSERT INTO scambi_fts(rowid, testo) VALUES (new.id, new.testo);
                    END;
                    CREATE TRIGGER IF NOT EXISTS scambi_ad AFTER DELETE ON scambi BEGIN
                        INSERT INTO scambi_fts(scambi_fts, rowid, testo)
                        VALUES ('delete', old.id, old.testo);
                    END;
                """)
                return True
            except sqlite3.OperationalError:
                # SQLite senza FTS5: si cerca con LIKE, piu' grezzo ma c'e'.
                return False

    # ------------------------------------------------------------------

    def annota(self, chi: str, testo: str, sessione: str = "") -> bool:
        """Registra una battuta. False se non valeva la pena."""
        testo = (testo or "").strip()
        if len(testo) < MINIMO_CARATTERI:
            return False
        testo = testo[:MASSIMO_CARATTERI]
        try:
            with self._lock, self._conn:
                self._conn.execute(
                    "INSERT INTO scambi (quando, sessione, chi, testo) "
                    "VALUES (?, ?, ?, ?)",
                    (datetime.now().isoformat(timespec="seconds"),
                     sessione, chi, testo))
            return True
        except sqlite3.Error:
            return False

    # ------------------------------------------------------------------

    @staticmethod
    def _query_fts(domanda: str) -> str:
        """Le parole della domanda, in una forma che FTS5 accetta."""
        parole = re.findall(r"\w{3,}", domanda.lower(), re.UNICODE)
        if not parole:
            return ""
        # OR invece di AND: si cerca un ricordo, non un documento esatto.
        return " OR ".join(f'"{p}"' for p in parole[:12])

    def cerca(self, domanda: str, limite: int = 8) -> list[dict]:
        """Le battute che parlano di questo, dalla piu' recente."""
        domanda = (domanda or "").strip()
        if not domanda:
            return []
        try:
            with self._lock:
                if self.ricerca_piena:
                    q = self._query_fts(domanda)
                    if not q:
                        return []
                    righe = self._conn.execute("""
                        SELECT s.quando, s.chi, s.testo
                        FROM scambi_fts f JOIN scambi s ON s.id = f.rowid
                        WHERE scambi_fts MATCH ?
                        ORDER BY s.id DESC LIMIT ?
                    """, (q, limite)).fetchall()
                else:
                    righe = self._conn.execute("""
                        SELECT quando, chi, testo FROM scambi
                        WHERE testo LIKE ? ORDER BY id DESC LIMIT ?
                    """, (f"%{domanda}%", limite)).fetchall()
            return [dict(r) for r in righe]
        except sqlite3.Error:
            return []

    def recenti(self, limite: int = 12) -> list[dict]:
        """Le ultime battute, in ordine di conversazione."""
        try:
            with self._lock:
                righe = self._conn.execute(
                    "SELECT quando, chi, testo FROM scambi "
                    "ORDER BY id DESC LIMIT ?", (limite,)).fetchall()
            return [dict(r) for r in reversed(righe)]
        except sqlite3.Error:
            return []

    def dopo(self, da_id: int, limite: int = 2000) -> list[dict]:
        """Le battute venute dopo `da_id`, con il loro numero, dalla piu' vecchia.

        Il numero serve al ripasso (core/ripasso.py): ogni lezione deve citare
        la battuta dell'utente da cui nasce, e il codice la ricontrolla qui.
        """
        try:
            with self._lock:
                righe = self._conn.execute(
                    "SELECT id, quando, chi, testo FROM scambi WHERE id > ? "
                    "ORDER BY id DESC LIMIT ?", (da_id, limite)).fetchall()
            return [dict(r) for r in reversed(righe)]
        except sqlite3.Error:
            return []

    def quante(self) -> int:
        try:
            with self._lock:
                return int(self._conn.execute(
                    "SELECT COUNT(*) FROM scambi").fetchone()[0])
        except sqlite3.Error:
            return 0

    def giorni_attivi(self, entro_giorni: int = 30) -> list[tuple[str, int]]:
        """(giorno, quante battute), per dire di cosa si e' parlato e quando."""
        da = (datetime.now() - timedelta(days=entro_giorni)).isoformat()
        try:
            with self._lock:
                righe = self._conn.execute("""
                    SELECT substr(quando, 1, 10) AS giorno, COUNT(*) AS quante
                    FROM scambi WHERE quando >= ?
                    GROUP BY giorno ORDER BY giorno DESC
                """, (da,)).fetchall()
            return [(r["giorno"], r["quante"]) for r in righe]
        except sqlite3.Error:
            return []

    # ------------------------------------------------------------------

    def per_il_prompt(self, quante: int = 8) -> str:
        """Il pezzo di contesto da mettere nel prompt di sistema.

        Corto di proposito: le ultime battute servono a non ricominciare
        da zero a ogni riavvio, il resto si cerca quando serve. Riversare
        l'archivio nel prompt costerebbe una fortuna e servirebbe a poco.
        """
        totale = self.quante()
        if totale == 0:
            return ""

        righe = ["[CONVERSAZIONI PRECEDENTI]",
                 f"Hai un archivio di {totale} battute delle vostre "
                 "conversazioni passate."]

        giorni = self.giorni_attivi(30)
        if len(giorni) > 1:
            elenco = ", ".join(f"{g} ({n})" for g, n in giorni[:6])
            righe.append(f"Giorni in cui vi siete parlati: {elenco}.")

        ultime = self.recenti(quante)
        if ultime:
            righe.append("Le ultime cose che vi siete detti:")
            for r in ultime:
                chi = "Utente" if r["chi"] == "utente" else "Tu"
                quando = r["quando"][:16].replace("T", " ")
                testo = r["testo"].replace("\n", " ")[:220]
                righe.append(f"  [{quando}] {chi}: {testo}")

        righe.append(
            "Per tutto il resto usa lo strumento 'conversazioni': cercalo "
            "SEMPRE prima di dire che non ricordi qualcosa.")
        return "\n".join(righe)

    def chiudi(self) -> None:
        try:
            self._conn.close()
        except sqlite3.Error:
            pass


# Un solo diario per programma, aperto alla prima richiesta.
_diario: Diario | None = None
_apertura = threading.Lock()


def diario() -> Diario:
    global _diario
    with _apertura:
        if _diario is None:
            _diario = Diario()
        return _diario
