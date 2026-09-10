"""
migra_memoria_json.py
---------------------
Sposta i ricordi dal vecchio file JSON (`memory/long_term.json`) nel
database SQLite condiviso (`mark_xlviii_memory.db`), che dal 2026-09-08 e'
l'unico magazzino della memoria di Mark-XLVIII.

Serve una volta sola per computer. E' scritto per poter essere rieseguito
senza danni: una voce gia' presente nel database con lo stesso valore non
viene toccata, e il JSON non viene mai cancellato — al massimo rinominato
in `long_term.json.migrato`, cosi' resta come rete di sicurezza.

    .venv/Scripts/python.exe migra_memoria_json.py            # migra
    .venv/Scripts/python.exe migra_memoria_json.py --prova    # solo elenco
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from memory_db import get_shared_db

JSON_PATH = Path(__file__).resolve().parent / "memory" / "long_term.json"


def voci_dal_json(percorso: Path) -> list[tuple[str, str, str]]:
    """Legge il JSON e restituisce le triple (categoria, chiave, valore)."""
    if not percorso.exists():
        return []
    dati = json.loads(percorso.read_text(encoding="utf-8"))
    if not isinstance(dati, dict):
        return []

    triple: list[tuple[str, str, str]] = []
    for categoria, voci in dati.items():
        if not isinstance(voci, dict):
            continue
        for chiave, voce in voci.items():
            valore = voce.get("value") if isinstance(voce, dict) else voce
            if isinstance(valore, str) and valore.strip():
                triple.append((str(categoria), str(chiave), valore.strip()))
    return triple


def main() -> int:
    prova = "--prova" in sys.argv

    triple = voci_dal_json(JSON_PATH)
    if not triple:
        print(f"Niente da migrare: {JSON_PATH} non esiste o e' vuoto.")
        return 0

    db = get_shared_db()
    nuove, gia_presenti = 0, 0

    for categoria, chiave, valore in triple:
        esistente = db.get(chiave, category=categoria)
        if esistente is not None and esistente.value == valore:
            gia_presenti += 1
            print(f"  = [{categoria}] {chiave}  (gia' nel database)")
            continue
        print(f"  {'~' if prova else '+'} [{categoria}] {chiave}: {valore}")
        if not prova:
            db.set(chiave, valore, category=categoria)
            nuove += 1

    if prova:
        print(f"\nProva: {len(triple)} voci nel JSON, {gia_presenti} gia' migrate.")
        return 0

    archivio = JSON_PATH.with_suffix(".json.migrato")
    JSON_PATH.rename(archivio)
    print(f"\nMigrate {nuove} voci ({gia_presenti} c'erano gia').")
    print(f"Il vecchio file e' ora {archivio.name}: non viene piu' letto da nessuno.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
