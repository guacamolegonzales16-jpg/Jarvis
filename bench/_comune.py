"""
bench/_comune.py
-----------------
I pezzi che servono a tutti i banchi di prova di bench/.

PERCHE' UNA CARTELLA A PARTE
I bench_*.py nella radice misurano una cosa ciascuno (il richiamo, la
trascrizione, le azioni). Questi misurano il programma intero — avvio,
latenza di una risposta vera, fluidita' dell'HUD, memoria nelle sessioni
lunghe — e non toccano una riga del codice del progetto: tutto quello
che serve a misurare lo si aggancia da fuori, a processo avviato.

I RISULTATI
Ogni banco scrive un JSON in bench/risultati/, con data e ora nel nome e
una copia "<nome>-ultimo.json". La cartella e' fuori da git: le risposte
del modello possono citare i ricordi dell'utente.

I DATI VERI RESTANO FUORI
Chi fa girare la sessione Live vera (conversazione.py, perdite.py) lavora
su una COPIA della memoria e del diario, in una cartella temporanea: le
domande del banco non finiscono nelle conversazioni dell'utente, e un
ricordo salvato per sbaglio dal modello muore con la copia.
"""

from __future__ import annotations

import json
import os
import shutil
import statistics
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

RADICE = Path(__file__).resolve().parent.parent
BENCH = Path(__file__).resolve().parent
RISULTATI = BENCH / "risultati"

# I banchi si lanciano dalla radice del repo, ma Python mette in testa a
# sys.path la cartella dello script (bench/): senza questo "import main"
# non troverebbe niente.
if str(RADICE) not in sys.path:
    sys.path.insert(0, str(RADICE))

from core.console import assicura_utf8  # noqa: E402

# Le tabelle hanno linee e accenti: su un'uscita rediretta cp1252 cadrebbe.
assicura_utf8()


def riassunto(valori: list[float], cifre: int = 1) -> dict[str, Any]:
    """Mediana, p95 e compagnia, arrotondati: quello che si legge in tabella."""
    v = sorted(x for x in valori if x is not None)
    if not v:
        return {"n": 0}

    def perc(p: float) -> float:
        # Percentile "nearest rank": su pochi campioni e' onesto, non
        # inventa valori a meta' fra due misure.
        k = max(0, min(len(v) - 1, int(round(p / 100.0 * len(v) + 0.5)) - 1))
        return v[k]

    return {
        "n": len(v),
        "min": round(v[0], cifre),
        "mediana": round(statistics.median(v), cifre),
        "media": round(statistics.fmean(v), cifre),
        "p95": round(perc(95), cifre),
        "max": round(v[-1], cifre),
    }


def salva(nome: str, dati: dict[str, Any]) -> Path:
    """Scrive il risultato e ne tiene una copia "-ultimo" da confrontare."""
    RISULTATI.mkdir(parents=True, exist_ok=True)
    (RISULTATI / ".gitignore").write_text("*\n", encoding="utf-8")
    dati = {"banco": nome, "quando": datetime.now().isoformat(timespec="seconds"),
            "python": sys.version.split()[0], **dati}
    testo = json.dumps(dati, indent=2, ensure_ascii=False, default=str)
    percorso = RISULTATI / f"{nome}-{datetime.now():%Y%m%d-%H%M%S}.json"
    percorso.write_text(testo, encoding="utf-8")
    (RISULTATI / f"{nome}-ultimo.json").write_text(testo, encoding="utf-8")
    return percorso


def stampa_tabella(titolo: str, righe: list[tuple[str, Any]]) -> None:
    print(f"\n{titolo}")
    print("─" * max(20, len(titolo)))
    larga = max((len(r[0]) for r in righe), default=10)
    for chiave, valore in righe:
        print(f"  {chiave:<{larga}}  {valore}")


# ── Dati veri al riparo ──────────────────────────────────────────────────

class CopieDatiPersonali:
    """Memoria e diario copiati in una cartella temporanea, e agganciati.

    Va usato PRIMA di importare main: memory_db risolve il percorso alla
    prima apertura, e il diario e' un singleton che si crea al primo uso.
    Si copia invece di partire vuoti perche' il prompt di sistema li
    contiene: con i dati veri la sessione ha la stessa dimensione di quella
    di tutti i giorni, e la latenza misurata e' quella vera.
    """

    def __init__(self) -> None:
        # Le copie delle prove di prima, se sono rimaste: su Windows un file
        # SQLite ancora aperto (il thread di VoidLive lo tiene fino alla
        # fine del processo) non si cancella, e la copia restava in Temp
        # con i dati veri dentro. Quelle ancora in uso non si toccano.
        for vecchia in Path(tempfile.gettempdir()).glob("void-bench-*"):
            shutil.rmtree(vecchia, ignore_errors=True)
        self.cartella = Path(tempfile.mkdtemp(prefix="void-bench-"))

    def __enter__(self) -> CopieDatiPersonali:
        memoria = RADICE / "mark_xlviii_memory.db"
        diario_vero = RADICE / "memory" / "conversazioni.db"
        for origine in (memoria, diario_vero):
            for suffisso in ("", "-wal", "-shm"):
                p = Path(str(origine) + suffisso)
                if p.exists():
                    shutil.copy2(p, self.cartella / p.name)

        import memory_db
        copia_memoria = self.cartella / memoria.name
        memory_db.default_db_path = lambda: copia_memoria  # type: ignore[assignment]

        import core.diario as D
        D._diario = D.Diario(self.cartella / diario_vero.name)

        # La nota dei ricordi nel vault Obsidian: la aggancia get_shared_db(),
        # anche sul database copiato, e il vault e' sincronizzato su un
        # server e condiviso con un'altra persona. Un ricordo detto al banco
        # ("il mio colore preferito e' il verde") ci finirebbe dentro.
        import memory.vault_obsidian as V
        V.collega = lambda db: None  # type: ignore[assignment]

        # Il registro degli strumenti: da li' si decide quali capacita'
        # servono davvero, e le chiamate del banco non sono uso vero.
        from core import registro_tool as RT
        RT._registro = RT.RegistroTool(self.cartella / "registro_tool.db")
        return self

    def __exit__(self, *_: Any) -> None:
        try:
            import core.diario as D
            if D._diario is not None:
                D._diario.chiudi()
        except Exception:
            pass
        try:
            import memory_db
            if memory_db._shared_db is not None:
                memory_db._shared_db.close()
        except Exception:
            pass
        try:
            from core import registro_tool as RT
            if RT._registro is not None:
                RT._registro.chiudi()
        except Exception:
            pass
        shutil.rmtree(self.cartella, ignore_errors=True)


# ── Risorse del processo ─────────────────────────────────────────────────

class CampionatoreRisorse:
    """Una misura al secondo: CPU, RSS, thread, handle. In un thread suo.

    La CPU e' in percento di UN core (100 = un core pieno), come la mostra
    il Task Manager moltiplicato per il numero di core: e' l'unita' con cui
    confrontare macchine diverse.
    """

    def __init__(self, pid: int | None = None, ogni_s: float = 1.0) -> None:
        import psutil
        self._proc = psutil.Process(pid or os.getpid())
        self._ogni = ogni_s
        self._ferma = threading.Event()
        self.campioni: list[dict[str, float]] = []
        self._t0 = time.monotonic()
        self._thread = threading.Thread(target=self._giro, daemon=True, name="bench-risorse")

    def _misura(self) -> dict[str, float]:
        p = self._proc
        with p.oneshot():
            cpu = p.cpu_percent(None)
            mem = p.memory_info()
            figli_cpu = 0.0
            figli_rss = 0
            for f in p.children(recursive=True):
                try:
                    figli_cpu += f.cpu_percent(None)
                    figli_rss += f.memory_info().rss
                except Exception:
                    pass
            return {
                "t": round(time.monotonic() - self._t0, 2),
                "cpu": cpu,
                "cpu_figli": figli_cpu,
                "rss_mb": mem.rss / 2**20,
                "rss_figli_mb": figli_rss / 2**20,
                "privata_mb": getattr(mem, "private", mem.rss) / 2**20,
                "thread": p.num_threads(),
                "handle": getattr(p, "num_handles", lambda: 0)(),
            }

    def _giro(self) -> None:
        self._proc.cpu_percent(None)       # il primo valore di psutil e' sempre 0
        while not self._ferma.wait(self._ogni):
            try:
                self.campioni.append(self._misura())
            except Exception:
                return

    def avvia(self) -> CampionatoreRisorse:
        self._t0 = time.monotonic()
        self._thread.start()
        return self

    def ferma(self) -> None:
        self._ferma.set()
        self._thread.join(timeout=3)

    def riassumi(self, dal_s: float = 0.0, al_s: float | None = None) -> dict[str, Any]:
        c = [x for x in self.campioni if x["t"] >= dal_s and (al_s is None or x["t"] <= al_s)]
        if not c:
            return {"n": 0}
        rss = [x["rss_mb"] for x in c]
        # Pendenza della RSS in MB al minuto, minimi quadrati: una perdita
        # di memoria e' una retta che sale, non un picco.
        pendenza = 0.0
        if len(c) >= 10:
            ts = [x["t"] for x in c]
            mt, mr = statistics.fmean(ts), statistics.fmean(rss)
            den = sum((t - mt) ** 2 for t in ts)
            if den:
                pendenza = sum((t - mt) * (r - mr) for t, r in zip(ts, rss, strict=True)) / den * 60
        return {
            "secondi": round(c[-1]["t"] - c[0]["t"], 1),
            "cpu_percento_un_core": riassunto([x["cpu"] for x in c]),
            "cpu_figli": riassunto([x["cpu_figli"] for x in c]),
            "rss_mb": riassunto(rss),
            "rss_inizio_fine_mb": [round(rss[0], 1), round(rss[-1], 1)],
            "rss_pendenza_mb_min": round(pendenza, 3),
            "privata_mb_fine": round(c[-1]["privata_mb"], 1),
            "thread": [c[0]["thread"], max(x["thread"] for x in c), c[-1]["thread"]],
            "handle": [c[0]["handle"], max(x["handle"] for x in c), c[-1]["handle"]],
        }


# ── Ritardo del ciclo asyncio ────────────────────────────────────────────

class RitardoLoop:
    """Quanto arriva in ritardo il ciclo degli eventi: un sonno di 10 ms.

    E' la misura che conta per l'audio. Tutto gira su quel ciclo — invio
    del microfono, ricezione, riproduzione, dashboard, Discord — e un
    ritardo di 100 ms qui e' un buco di 100 ms nella voce.
    """

    PASSO_S = 0.010

    def __init__(self) -> None:
        self.ritardi_ms: list[float] = []

    async def gira(self) -> None:
        import asyncio
        while True:
            t0 = time.perf_counter()
            await asyncio.sleep(self.PASSO_S)
            self.ritardi_ms.append((time.perf_counter() - t0 - self.PASSO_S) * 1000)

    def riassumi(self) -> dict[str, Any]:
        r = self.ritardi_ms
        return {
            **riassunto(r, 2),
            "sopra_20ms": sum(1 for x in r if x > 20),
            "sopra_50ms": sum(1 for x in r if x > 50),
            "sopra_100ms": sum(1 for x in r if x > 100),
        }


class CallbackLente:
    """Le callback del ciclo asyncio che lo tengono occupato troppo a lungo.

    asyncio in modalita' debug fa la stessa cosa, ma controlla anche da
    quale thread arriva ogni chiamata e solleva un errore: qui si vuole
    MISURARE il programma com'e', non farlo cadere. Si avvolge
    Handle._run, che e' il punto da cui passa ogni callback e ogni passo
    di ogni coroutine, e si annota chi ha superato la soglia.
    """

    def __init__(self, soglia_ms: float = 20.0) -> None:
        self.soglia = soglia_ms / 1000.0
        self.lente: dict[str, list[float]] = {}
        self._originale: Any = None

    def aggancia(self) -> None:
        import asyncio.events as E
        originale = E.Handle._run
        self._originale = originale
        soglia, lente = self.soglia, self.lente

        def _run(handle):  # type: ignore[no-untyped-def]
            t0 = time.perf_counter()
            try:
                return originale(handle)
            finally:
                dt = time.perf_counter() - t0
                if dt > soglia:
                    try:
                        cb = handle._callback
                        chi = getattr(cb, "__self__", None)
                        # Per un passo di coroutine il nome utile e' quello
                        # della coroutine, non "Task.__step".
                        coro = getattr(chi, "get_coro", lambda: None)() if chi is not None else None
                        nome = (getattr(coro, "__qualname__", None)
                                or getattr(cb, "__qualname__", None) or repr(cb))[:120]
                    except Exception:
                        nome = "?"
                    lente.setdefault(nome, []).append(dt * 1000)

        E.Handle._run = _run  # type: ignore[method-assign]

    def sgancia(self) -> None:
        if self._originale is not None:
            import asyncio.events as E
            E.Handle._run = self._originale  # type: ignore[method-assign]

    def riassumi(self) -> list[dict[str, Any]]:
        fuori = [{"callback": k, "volte": len(v), "max_ms": round(max(v), 1),
                  "totale_ms": round(sum(v), 1)} for k, v in self.lente.items()]
        return sorted(fuori, key=lambda x: -x["max_ms"])[:25]
