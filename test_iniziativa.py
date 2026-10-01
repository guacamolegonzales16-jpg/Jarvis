"""
test_iniziativa.py
------------------
V.O.I.D. che parla per primo dopo un lungo silenzio (actions/iniziativa.py
e `_prendi_iniziativa` in main.py).

Qui si prova che:
- l'iniziativa e' pronta solo dopo SILENZIO_S di silenzio dell'utente, e
  non prima di PAUSA_S dall'ultima volta;
- il messaggio ha l'etichetta, l'ora detta in italiano, i minuti di
  silenzio veri e la memoria, e chiede di non chiamare strumenti;
- nel giro di main.py non parte da dormiente, mentre V.O.I.D. parla, senza
  connessione, ne' prima del tempo; quando parte passa da
  `_manda_al_modello`, una volta sola, con la memoria scritta per il prompt;
- il prompt sa cos'e' [INIZIATIVA].

Senza rete: la sessione e l'invio sono finti.

Uso:
    python test_iniziativa.py
"""

from __future__ import annotations

import asyncio
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from core.console import assicura_utf8

assicura_utf8()

import actions.iniziativa as I  # noqa: E402

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


print("--- 1. quando e' il momento ---")
ini = I.Iniziativa(silenzio_s=900, pausa_s=600)
check("l'utente ha appena parlato: no", not ini.pronta(1000.0, adesso=1000.0))
check("dopo 14 minuti e 59: no", not ini.pronta(1000.0, adesso=1000.0 + 899))
check("dopo 15 minuti: si'", ini.pronta(1000.0, adesso=1000.0 + 900))
ini.segna(adesso=1900.0)
check("appena presa: no, anche se il silenzio continua", not ini.pronta(1000.0, adesso=1901.0))
check("9 minuti dopo l'ultima: no", not ini.pronta(1000.0, adesso=1900.0 + 599))
check("10 minuti dopo l'ultima: si'", ini.pronta(1000.0, adesso=1900.0 + 600))
check("ma se intanto l'utente ha parlato, di nuovo no", not ini.pronta(2400.0, adesso=2500.0))
check("i valori predefiniti sono 15 e 10 minuti",
      (I.Iniziativa().silenzio_s, I.Iniziativa().pausa_s) == (900, 600))

print("--- 2. il messaggio ---")
testo = I.Iniziativa().messaggio("Identità: si chiama Alberto\nProgetti: Sfera", ultimo_parlato=0.0,
                                 adesso=1260.0, orologio=datetime(2026, 9, 30, 21, 40))
check("comincia con l'etichetta", testo.startswith("[INIZIATIVA]"), testo.splitlines()[0])
check("l'ora in italiano", "mercoledì 30 settembre 2026, 21:40" in testo)
check("i minuti di silenzio veri (21)", "da 21 minuti" in testo)
check("la memoria c'e'", "si chiama Alberto" in testo and "Sfera" in testo)
check("niente strumenti", "non chiamare strumenti" in testo)
vuota = I.Iniziativa().messaggio("  ", 0.0, adesso=60.0, orologio=datetime(2026, 1, 5, 8, 5))
check("memoria vuota: lo dice", "(ancora niente)" in vuota)
check("lunedì 5 gennaio, 08:05", "lunedì 5 gennaio 2026, 08:05" in vuota)

print("--- 3. il giro in main.py ---")
import main as M  # noqa: E402


class Registro:
    def __init__(self) -> None:
        self.righe: list[str] = []

    def write_log(self, riga: str) -> None:
        self.righe.append(riga)


class Finto:
    """Quel che serve a _prendi_iniziativa di VoidLive, e niente di piu'."""

    def __init__(self) -> None:
        self._lucchetto_parla = threading.Lock()
        self._sta_parlando = False
        self.session: Any = object()
        self.sveglio = True
        self._iniziativa = I.Iniziativa(silenzio_s=900, pausa_s=600)
        self._ultima_voce_utente = 0.0
        self._autonomous_context = False
        self.ui = Registro()
        self.mandati: list[tuple[str, str]] = []

    def _is_armed(self) -> bool:
        return self.sveglio

    async def _manda_al_modello(self, testo: str, cosa: str, attesa_s: float = 20.0) -> bool:
        self.mandati.append((testo, cosa))
        return True


M.load_memory = lambda: {"identity": {"name": "Alberto"}}  # type: ignore[assignment]
M.format_memory_for_prompt = lambda m: f"Nome: {m['identity']['name']}"  # type: ignore[assignment]


def gira(finto: Finto, giri: int, adesso: float) -> None:
    """Fa `giri` passi del ciclo, con l'orologio fermo ad `adesso`."""
    fatti = 0

    async def dorme(_s: float) -> None:
        nonlocal fatti
        fatti += 1
        if fatti > giri:
            raise asyncio.CancelledError

    vero_sleep, vero_orologio = M.asyncio.sleep, I.time.monotonic
    M.asyncio.sleep = dorme  # type: ignore[assignment]
    I.time.monotonic = lambda: adesso  # type: ignore[assignment]
    try:
        asyncio.run(M.VoidLive._prendi_iniziativa(finto))  # type: ignore[arg-type]
    except asyncio.CancelledError:
        pass
    finally:
        M.asyncio.sleep = vero_sleep  # type: ignore[assignment]
        I.time.monotonic = vero_orologio  # type: ignore[assignment]


f = Finto()
f.sveglio = False
gira(f, 3, adesso=5000.0)
check("da dormiente non parla", f.mandati == [])
f = Finto()
f._sta_parlando = True
gira(f, 3, adesso=5000.0)
check("mentre V.O.I.D. parla non parla", f.mandati == [])
f = Finto()
f.session = None
gira(f, 3, adesso=5000.0)
check("senza connessione non parla", f.mandati == [])
f = Finto()
gira(f, 3, adesso=600.0)
check("prima di 15 minuti non parla", f.mandati == [])
f = Finto()
gira(f, 5, adesso=5000.0)
check("dopo il silenzio parla, una volta sola in cinque giri", len(f.mandati) == 1, str(len(f.mandati)))
if f.mandati:
    testo, cosa = f.mandati[0]
    check("passa da _manda_al_modello come [INIZIATIVA]", cosa == "[INIZIATIVA]")
    check("con la memoria scritta per il prompt", "Nome: Alberto" in testo)
    check("e i minuti veri (83)", "da 83 minuti" in testo, testo.splitlines()[2])
check("e' un'azione decisa da V.O.I.D., non dall'utente", f._autonomous_context is True)
check("il registro dell'HUD lo dice", len(f.ui.righe) == 1, str(f.ui.righe))

print("--- 4. il prompt ---")
prompt = Path("core/prompt.txt").read_text(encoding="utf-8")
check("il prompt spiega [INIZIATIVA]", "[INIZIATIVA]" in prompt)
check("e non parla piu' dell'etichetta di prima", "PROACTIVE_CHECK" not in prompt)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
