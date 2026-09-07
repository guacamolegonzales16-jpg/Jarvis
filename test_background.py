"""
test_background.py
-------------------
Verifica che le attività lanciate in sottofondo non possano sparire.

asyncio tiene solo un riferimento debole alle attività: chi lancia e
dimentica sta consegnando il proprio lavoro al raccoglitore di memoria.
Per un promemoria che aspetta un'ora, sparire vuol dire non suonare —
senza un errore, senza una riga di log, senza nulla.

Uso:
    python test_background.py
"""

from __future__ import annotations

import ast
import asyncio
import gc
import io
import sys
from contextlib import redirect_stdout

from core.background import in_sottofondo, quante_vive
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# ── 1. l'attività resta in vita ──────────────────────────────────────────

async def prova_riferimenti() -> tuple[bool, bool, int, int]:
    finita = False

    async def lenta() -> None:
        nonlocal finita
        await asyncio.sleep(0.05)
        finita = True

    prima = quante_vive()
    in_sottofondo(lenta(), "lenta")      # nessuno tiene il risultato
    durante = quante_vive()

    # Il caso che conta: il raccoglitore passa mentre l'attività dorme.
    gc.collect()
    trattenuta = quante_vive() > prima

    await asyncio.sleep(0.2)
    return finita, trattenuta, durante - prima, quante_vive() - prima


print("--- 1. quello che si lancia non svanisce ---")
finita, trattenuta, aperte, residue = asyncio.run(prova_riferimenti())
check("l'attività viene registrata", aperte == 1, f"({aperte})")
check("sopravvive al raccoglitore di memoria", trattenuta)
check("arriva davvero in fondo", finita)
check("a fine corsa si toglie di mezzo", residue == 0, f"({residue} residue)")


# ── 2. i guasti si vedono ────────────────────────────────────────────────

async def prova_errore() -> str:
    async def scoppia() -> None:
        raise ValueError("qualcosa è andato storto")

    buf = io.StringIO()
    with redirect_stdout(buf):
        in_sottofondo(scoppia(), "prova-guasto")
        await asyncio.sleep(0.05)
    return buf.getvalue()


print("--- 2. un'attività che va in errore non muore in silenzio ---")
uscita = asyncio.run(prova_errore())
check("il guasto viene stampato", "ValueError" in uscita, uscita.strip()[:70])
check("dice quale attività era", "prova-guasto" in uscita)
check("riporta il messaggio", "storto" in uscita)


async def prova_annullata() -> str:
    async def dorme() -> None:
        await asyncio.sleep(10)

    buf = io.StringIO()
    with redirect_stdout(buf):
        t = in_sottofondo(dorme(), "dormiente")
        await asyncio.sleep(0)
        t.cancel()
        await asyncio.sleep(0.05)
    return buf.getvalue()


print("--- 3. chiudere non è un guasto ---")
check("annullare non stampa errori", asyncio.run(prova_annullata()).strip() == "",
      asyncio.run(prova_annullata()).strip()[:60])


# ── 4. nessuno lancia più attività allo sbaraglio ────────────────────────

print("--- 4. nel codice non restano attività orfane ---")

SORGENTI = ("main.py", "dashboard/server.py", "actions/screen_processor.py",
            "ui.py")


def create_task_nudi(percorso: str) -> list[int]:
    """Righe con asyncio.create_task(...) senza tenerne il risultato."""
    with open(percorso, encoding="utf-8") as f:
        albero = ast.parse(f.read())
    righe = []
    for nodo in ast.walk(albero):
        # Solo le chiamate "a vuoto": se il risultato viene assegnato o
        # atteso, il riferimento c'e' gia'.
        if not isinstance(nodo, ast.Expr) or not isinstance(nodo.value, ast.Call):
            continue
        f_ = nodo.value.func
        if (isinstance(f_, ast.Attribute) and f_.attr == "create_task"
                and isinstance(f_.value, ast.Name) and f_.value.id == "asyncio"):
            righe.append(nodo.lineno)
    return righe


for percorso in SORGENTI:
    righe = create_task_nudi(percorso)
    check(f"{percorso}: nessuna create_task orfana", righe == [], str(righe))


def conta_avvii(percorso: str, metodo: str) -> int:
    with open(percorso, encoding="utf-8") as f:
        testo = f.read()
    return testo.count(f"self.{metodo}()")


print("--- 5. il consumatore dei comandi è uno solo ---")
# Girava sia per tutta la vita del programma sia dentro ogni sessione:
# due consumatori sulla stessa coda, e i comandi del telefono finivano
# all'uno o all'altro a caso.
avvii = conta_avvii("main.py", "_process_dashboard_commands")
check("avviato una volta sola", avvii == 1, f"({avvii} avvii)")

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
