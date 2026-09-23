"""
core/registro_tool.py
---------------------
Quali strumenti V.O.I.D. usa davvero, quanto ci mettono e come finiscono.

PERCHE'
Il 2026-09-20, dovendo decidere se una capacità tolta dal tool del
desktop servisse ancora, non c'era modo di saperlo: il diario
(`core/diario.py`) registra **quello che è stato detto**, non quale
strumento è partito. Nessun log delle chiamate significa decidere a
memoria — cioè a sensazione — cosa aggiungere e cosa togliere.

Qui si tiene il registro delle chiamate, e basta quello: **data e ora,
nome del tool, esito, durata**. Fra una settimana si rilegge e si vede
quali strumenti non parte mai nessuno, quali falliscono, quali sono
lenti e quali vengono rifiutati di continuo — quest'ultimo caso è il
segnale che manca una capacità, perché vuol dire che l'utente la chiede
e V.O.I.D. risponde di no.

COSA NON CI FINISCE
I **parametri no**: dentro ci passano testi da digitare, nomi di file,
indirizzi email, ricerche, pezzi di conversazione. Un registro di quelli
sarebbe una seconda copia della vita dell'utente, con nessun motivo per
esistere. L'unica eccezione è il campo `azione`, e solo quando è il nome
di una voce di un elenco chiuso (`sfondo`, `type`, `hotkey`…): è una
parola scelta da noi, non un dato — e senza si saprebbe solo che
"desktop_control" è stato chiamato, che è quasi come non sapere niente.
`_azione_sicura` la lascia passare solo se è un identificatore corto,
minuscolo, senza spazi: qualunque altra cosa viene buttata.

PERCHE' NON RALLENTA LA VOCE
Scrivere su SQLite vuol dire toccare il disco, e chi chiama `registra()`
è il ciclo asyncio — quello che non deve mai fermarsi, o il websocket
smette di rispondere ai ping e la sessione cade. Quindi `registra()` non
scrive: mette una riga in coda e torna subito (misurato: microsecondi).
A scrivere è un thread suo, che si sveglia, svuota la coda in una sola
transazione e si riaddormenta. Se la coda fosse piena — cioè se il disco
fosse fermo — le righe si **buttano** invece di aspettare: un registro
non vale un'esitazione nella voce, e quante se ne sono perse si sa
(`perse`).

LA ROTAZIONE
Le righe più vecchie di `GIORNI_DA_TENERE` spariscono alla partenza. Un
anno di chiamate sono poche centinaia di migliaia di righe da quattro
campi: il file resta piccolo, ma non cresce per sempre.
"""

from __future__ import annotations

import queue
import re
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ARCHIVIO = BASE_DIR / "memory" / "registro_tool.db"

# Quanto passato si tiene.
GIORNI_DA_TENERE = 180

# Quante righe possono aspettare il disco prima di cominciare a buttarle.
# Una sessione intensa fa qualche centinaio di chiamate: 5000 è tanto.
CODA_MASSIMA = 5000

# Gli esiti, che sono tre e non di più: così una query per contare i
# rifiuti non deve indovinare come è stata scritta la parola.
OK = "ok"
ERRORE = "errore"
RIFIUTATO = "rifiutato"

# Un'azione è il nome di una voce di un elenco chiuso, scritto da noi.
_AZIONE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")

# Le due tabelle e come ci si scrive: il thread che svuota la coda non
# deve sapere niente d'altro.
_INSERIMENTI = {
    "chiamate": ("INSERT INTO chiamate (quando, nome, azione, esito, durata_ms) "
                 "VALUES (?, ?, ?, ?, ?)"),
    "modelli": ("INSERT INTO modelli (quando, modello, esito, durata_ms) "
                "VALUES (?, ?, ?, ?)"),
}

# Le frasi con cui i tool dicono di essersi rifiutati. Stanno qui tutte
# insieme apposta: se domani un tool cambia il suo "no", si aggiorna in
# un punto solo invece di scoprire fra un mese che i rifiuti non si
# contano più. (Vedi core/conferma.py e actions/desktop.py.)
_SEGNI_DI_RIFIUTO = (
    "NON L'HO FATTO",          # conferma dell'utente mancante (input_sicuro)
    "Non so fare",             # azione fuori dall'elenco chiuso (desktop)
    "Chiedigli il permesso",   # azione rischiosa decisa in autonomia
    "non è una delle cose che posso fare",
    "LEZIONE NON",             # impara senza la voce dell'utente, o una lezione che non passa
)
_SEGNI_DI_ERRORE = (
    "failed:",
    "non ha risposto entro",
    "Execution error",
)


def esito_di(risposta: object) -> str:
    """Com'è finita una chiamata, guardando la risposta che torna a Gemini.

    Non è indovinare: sono le frasi che i tool scrivono di proposito
    quando si fermano, elencate qui sopra.
    """
    testo = str(risposta or "")
    if any(s in testo for s in _SEGNI_DI_RIFIUTO):
        return RIFIUTATO
    if any(s in testo for s in _SEGNI_DI_ERRORE):
        return ERRORE
    return OK


def _azione_sicura(args: object) -> str:
    """Il nome dell'azione, se è una parola di un elenco chiuso. Altrimenti "".

    Tutto il resto dei parametri non si guarda nemmeno: vedi la docstring
    del modulo.
    """
    if not isinstance(args, dict):
        return ""
    for chiave in ("action", "azione"):
        valore = args.get(chiave)
        if isinstance(valore, str):
            pulito = valore.strip().lower()
            if _AZIONE.match(pulito):
                return pulito
    return ""


class RegistroTool:
    """Il registro delle chiamate. Una istanza per programma (`registro()`)."""

    def __init__(self, percorso: str | Path = ARCHIVIO, avvia: bool = True) -> None:
        self.percorso = Path(percorso)
        self.percorso.parent.mkdir(parents=True, exist_ok=True)
        self._coda: queue.Queue[tuple | None] = queue.Queue(maxsize=CODA_MASSIMA)
        self.perse = 0
        self._thread: threading.Thread | None = None
        self._conn: sqlite3.Connection | None = None
        self._pronto = threading.Event()
        if avvia:
            self.avvia()

    # ── il thread che scrive ──────────────────────────────────────────
    def avvia(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._scrivi_sempre, name="registro-tool", daemon=True)
        self._thread.start()

    def _apri(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.percorso))
        # WAL: leggere il registro (anche da un altro processo, per
        # guardarci dentro) non deve mai bloccare chi ci scrive.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chiamate (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                quando   TEXT    NOT NULL,
                nome     TEXT    NOT NULL,
                azione   TEXT    NOT NULL DEFAULT '',
                esito    TEXT    NOT NULL,
                durata_ms INTEGER NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS i_quando ON chiamate(quando)")
        conn.execute("CREATE INDEX IF NOT EXISTS i_nome ON chiamate(nome)")
        # Le richieste ai modelli di Gemini: quale ha risposto, come e in
        # quanto. Serve a mettere per primo, nella catena di
        # actions/riassunto.py, quello che nei fatti risponde piu' spesso
        # e piu' in fretta — invece di quello che sembrava il migliore il
        # giorno in cui e' stata scritta la lista.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS modelli (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                quando   TEXT    NOT NULL,
                modello  TEXT    NOT NULL,
                esito    TEXT    NOT NULL,
                durata_ms INTEGER NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS i_m_quando ON modelli(quando)")
        conn.commit()
        return conn

    def _scrivi_sempre(self) -> None:
        try:
            self._conn = self._apri()
            self._pulisci_vecchie()
        except sqlite3.Error as e:
            # Senza registro V.O.I.D. funziona lo stesso: si dice e si va
            # avanti. Non è una funzione per cui valga la pena fermarsi.
            print(f"[Registro] ⚠️ non riesco ad aprire {self.percorso.name}: {e}")
            self._pronto.set()
            return
        self._pronto.set()

        while True:
            riga = self._coda.get()
            if riga is None:
                break
            righe = [riga]
            # Se ne sono arrivate altre nel frattempo, si scrivono
            # insieme: una transazione invece di dieci.
            chiudere = False
            while len(righe) < 200:
                try:
                    altra = self._coda.get_nowait()
                except queue.Empty:
                    break
                if altra is None:
                    chiudere = True
                    break
                righe.append(altra)
            # Le righe portano il nome della tabella: le chiamate ai tool e
            # le richieste ai modelli finiscono in due registri diversi.
            per_tabella: dict[str, list[tuple]] = {}
            for tabella, valori in righe:
                per_tabella.setdefault(tabella, []).append(valori)
            for tabella, valori in per_tabella.items():
                try:
                    self._conn.executemany(_INSERIMENTI[tabella], valori)
                except (sqlite3.Error, KeyError) as e:
                    print(f"[Registro] ⚠️ scrittura fallita ({tabella}): {e}")
            try:
                self._conn.commit()
            except sqlite3.Error as e:
                print(f"[Registro] ⚠️ commit fallito: {e}")
            if chiudere:
                break

        try:
            if self._conn is not None:
                self._conn.close()
        except sqlite3.Error:
            pass

    def _pulisci_vecchie(self) -> None:
        if self._conn is None:
            return
        limite = (datetime.now() - timedelta(days=GIORNI_DA_TENERE)).isoformat(timespec="seconds")
        self._conn.execute("DELETE FROM chiamate WHERE quando < ?", (limite,))
        self._conn.execute("DELETE FROM modelli WHERE quando < ?", (limite,))
        self._conn.commit()

    # ── l'unica cosa che chiama il ciclo della voce ───────────────────
    def _in_coda(self, tabella: str, valori: tuple) -> None:
        try:
            self._coda.put_nowait((tabella, valori))
        except queue.Full:
            # Il disco non sta dietro: si perde la riga, non il tempo.
            self.perse += 1
        except Exception:
            self.perse += 1

    def registra(self, nome: str, esito: str, durata_ms: float, azione: str = "") -> None:
        """Mette una riga in coda e torna subito. Non solleva mai."""
        self._in_coda("chiamate", (
            datetime.now().isoformat(timespec="seconds"),
            str(nome or "?")[:64],
            str(azione or "")[:32],
            str(esito or OK)[:16],
            int(max(0.0, durata_ms)),
        ))

    def registra_modello(self, modello: str, esito: str, durata_ms: float) -> None:
        """Una richiesta a un modello di Gemini: quale, com'è finita, quanto."""
        self._in_coda("modelli", (
            datetime.now().isoformat(timespec="seconds"),
            str(modello or "?")[:64],
            str(esito or OK)[:16],
            int(max(0.0, durata_ms)),
        ))

    def chiudi(self, attesa: float = 2.0) -> None:
        """Svuota la coda e chiude. Si chiama allo spegnimento."""
        if self._thread is None:
            return
        try:
            self._coda.put_nowait(None)
        except queue.Full:
            return
        self._thread.join(timeout=attesa)
        self._thread = None

    # ── rileggerlo ────────────────────────────────────────────────────
    def attendi_scrittura(self, attesa: float = 2.0) -> None:
        """Aspetta che la coda sia vuota: serve ai test e a chi legge subito."""
        self._pronto.wait(attesa)
        fine = threading.Event()
        scaduto = 0.0
        while not self._coda.empty() and scaduto < attesa:
            fine.wait(0.02)
            scaduto += 0.02

    def riepilogo(self, giorni: int = 7) -> list[dict]:
        """Per ogni tool: quante volte, com'è finita, quanto ci mette (mediana)."""
        da = (datetime.now() - timedelta(days=giorni)).isoformat(timespec="seconds")
        conn = sqlite3.connect(f"file:{self.percorso}?mode=ro", uri=True)
        try:
            conn.row_factory = sqlite3.Row
            righe = conn.execute(
                "SELECT nome, azione, esito, durata_ms FROM chiamate WHERE quando >= ?", (da,)
            ).fetchall()
        except sqlite3.Error:
            return []
        finally:
            conn.close()

        per_nome: dict[str, dict] = {}
        for r in righe:
            v = per_nome.setdefault(r["nome"], {
                "nome": r["nome"], "chiamate": 0, OK: 0, ERRORE: 0, RIFIUTATO: 0,
                "durate": [], "azioni": {},
            })
            v["chiamate"] += 1
            v[r["esito"]] = v.get(r["esito"], 0) + 1
            v["durate"].append(r["durata_ms"])
            if r["azione"]:
                v["azioni"][r["azione"]] = v["azioni"].get(r["azione"], 0) + 1

        fuori = []
        for v in per_nome.values():
            durate = sorted(v.pop("durate"))
            meta = len(durate) // 2
            v["mediana_ms"] = durate[meta] if len(durate) % 2 else (durate[meta - 1] + durate[meta]) // 2
            v["max_ms"] = durate[-1]
            fuori.append(v)
        fuori.sort(key=lambda v: -v["chiamate"])
        return fuori


    # Sotto questo numero di tentativi, un modello non ha ancora detto
    # niente di statistico: tre "pieno" di fila possono essere sfortuna.
    TENTATIVI_MINIMI = 4

    def statistiche_modelli(self, giorni: int = 14) -> dict[str, dict]:
        """Per ogni modello: quante volte, quante hanno risposto, e in quanto.

        `attesa_ms` è il numero che conta per decidere l'ordine della
        catena: la mediana di chi risponde **divisa per** la quota di
        volte che risponde. Un modello velocissimo che però risponde una
        volta su tre, in media costa tre tentativi: quel costo è già
        dentro questo numero, e non si deve bilanciare a mano.
        """
        da = (datetime.now() - timedelta(days=giorni)).isoformat(timespec="seconds")
        try:
            conn = sqlite3.connect(f"file:{self.percorso}?mode=ro", uri=True)
        except sqlite3.Error:
            return {}
        try:
            conn.row_factory = sqlite3.Row
            righe = conn.execute(
                "SELECT modello, esito, durata_ms FROM modelli WHERE quando >= ?", (da,)
            ).fetchall()
        except sqlite3.Error:
            return {}
        finally:
            conn.close()

        grezzi: dict[str, dict] = {}
        for r in righe:
            v = grezzi.setdefault(r["modello"], {"tentativi": 0, "risposte": 0, "durate": []})
            v["tentativi"] += 1
            if r["esito"] == OK:
                v["risposte"] += 1
                v["durate"].append(r["durata_ms"])

        fuori: dict[str, dict] = {}
        for nome, v in grezzi.items():
            durate = sorted(v["durate"])
            if durate:
                meta = len(durate) // 2
                mediana = durate[meta] if len(durate) % 2 else (durate[meta - 1] + durate[meta]) // 2
            else:
                mediana = 0
            tasso = v["risposte"] / v["tentativi"] if v["tentativi"] else 0.0
            fuori[nome] = {
                "modello": nome,
                "tentativi": v["tentativi"],
                "risposte": v["risposte"],
                "tasso": tasso,
                "mediana_ms": mediana,
                # Chi non risponde mai non ha una mediana: va in fondo.
                "attesa_ms": (mediana / tasso) if (tasso > 0 and mediana) else float("inf"),
                "abbastanza": v["tentativi"] >= self.TENTATIVI_MINIMI,
            }
        return fuori

    def ordina_modelli(self, predefiniti: tuple[str, ...], giorni: int = 14) -> tuple[str, ...]:
        """La catena riordinata: davanti chi nei log risponde più spesso e prima.

        Chi non ha abbastanza tentativi resta dov'era: un modello nuovo
        non si giudica da due richieste. L'ordine scritto a mano non
        sparisce, fa da spareggio.
        """
        stat = self.statistiche_modelli(giorni)
        posizione = {m: i for i, m in enumerate(predefiniti)}
        misurati = [m for m in predefiniti if (v := stat.get(m)) and v["abbastanza"]]
        senza_dati = [m for m in predefiniti if m not in misurati]
        misurati.sort(key=lambda m: (stat[m]["attesa_ms"], posizione[m]))
        # Chi risponde va davanti; chi non ha dati lo segue nell'ordine
        # scritto a mano; chi è misurato e non risponde mai finisce in
        # fondo (attesa_ms infinita) — ma resta nella catena, perché
        # domani la quota torna.
        buoni = [m for m in misurati if stat[m]["attesa_ms"] != float("inf")]
        mai = [m for m in misurati if stat[m]["attesa_ms"] == float("inf")]
        return tuple(buoni + senza_dati + mai)


_registro: RegistroTool | None = None
_lock = threading.Lock()


def registro() -> RegistroTool:
    """L'unica istanza per processo (come `get_shared_db()` per la memoria)."""
    global _registro
    with _lock:
        if _registro is None:
            _registro = RegistroTool()
        return _registro


def registra(nome: str, esito: str, durata_ms: float, args: object = None) -> None:
    """Scorciatoia: registra una chiamata, ricavando l'azione dai parametri."""
    try:
        registro().registra(nome, esito, durata_ms, _azione_sicura(args))
    except Exception:
        # Il registro non deve poter rompere una chiamata a un tool.
        pass


def registra_modello(modello: str, esito: str, durata_ms: float) -> None:
    """Scorciatoia: una richiesta a un modello di Gemini. Non solleva mai."""
    try:
        registro().registra_modello(modello, esito, durata_ms)
    except Exception:
        pass


def _stampa_riepilogo(giorni: int) -> None:
    """Il registro a schermo. Si legge con:  python -m core.registro_tool 7"""
    from core.console import assicura_utf8

    assicura_utf8()
    voci = RegistroTool(ARCHIVIO, avvia=False).riepilogo(giorni)
    if not voci:
        print(f"Nessuna chiamata negli ultimi {giorni} giorni ({ARCHIVIO}).")
        return
    print(f"Strumenti usati negli ultimi {giorni} giorni\n")
    print(f"{'strumento':<24}{'volte':>7}{'ok':>7}{'err':>6}{'rifiut':>8}{'mediana':>10}{'max':>9}")
    print("-" * 71)
    for v in voci:
        print(f"{v['nome'][:23]:<24}{v['chiamate']:>7}{v[OK]:>7}{v[ERRORE]:>6}"
              f"{v[RIFIUTATO]:>8}{v['mediana_ms']:>9} ms{v['max_ms']:>8} ms")
        # Le azioni rifiutate sono il segnale piu' utile: vuol dire che
        # l'utente la chiede e V.O.I.D. risponde di no.
        if v["azioni"]:
            dettaglio = ", ".join(f"{a}×{n}" for a, n in sorted(v["azioni"].items(), key=lambda x: -x[1])[:6])
            print(f"{'':<24}{dettaglio}")


if __name__ == "__main__":
    import sys

    _stampa_riepilogo(int(sys.argv[1]) if len(sys.argv) > 1 else 7)
