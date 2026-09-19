"""
run_tests.py
-------------
Lancia tutte le suite di verifica di V.O.I.D. e riassume com'è andata.

    python run_tests.py           tutte
    python run_tests.py wake      solo quelle il cui nome contiene "wake"
    python run_tests.py -v        mostra anche l'uscita di quelle che passano

Le suite si trovano da sole: ogni file test_*.py di questa cartella e di tests/.
Chi passa non stampa nulla, chi fallisce stampa tutto — così un guasto si
vede subito senza dover scorrere quattrocento righe di righe verdi.

Alcune suite sintetizzano voce vera e ci mettono qualche minuto: il tempo
di ognuna viene riportato, così si sa dove se ne va.
"""

from __future__ import annotations

import glob
import subprocess
import sys
import time

from core.console import assicura_utf8

assicura_utf8()


def suite() -> list[str]:
    # Anche quelle in tests/: stesse regole, lanciate da qui come le altre.
    return sorted(glob.glob("test_*.py")) + sorted(glob.glob("tests/test_*.py"))


def main() -> int:
    argomenti = [a for a in sys.argv[1:] if not a.startswith("-")]
    prolisso = "-v" in sys.argv or "--verbose" in sys.argv

    da_fare = [f for f in suite()
               if not argomenti or any(a.lower() in f.lower() for a in argomenti)]
    if not da_fare:
        print(f"Nessuna suite corrisponde a {argomenti}. Ce ne sono "
              f"{len(suite())}: {', '.join(suite())}")
        return 1

    print(f"\n{len(da_fare)} suite da eseguire\n")
    esiti: list[tuple[str, bool, float, str]] = []

    for nome in da_fare:
        print(f"  {nome:<24} ", end="", flush=True)
        t0 = time.time()
        esito = subprocess.run([sys.executable, nome],
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
        durata = time.time() - t0
        uscita = (esito.stdout or "") + (esito.stderr or "")
        riepilogo = next(
            (r for r in reversed(uscita.strip().splitlines()) if r.strip()), "")
        passata = esito.returncode == 0
        print(f"{'ok  ' if passata else 'FALLITA'} {durata:5.1f}s  {riepilogo[:44]}")
        esiti.append((nome, passata, durata, uscita))

    fallite = [e for e in esiti if not e[1]]
    for nome, _, _, uscita in fallite:
        print(f"\n{'─' * 70}\n{nome}\n{'─' * 70}\n{uscita.rstrip()}")
    if prolisso:
        for nome, passata, _, uscita in esiti:
            if passata:
                print(f"\n{'─' * 70}\n{nome}\n{'─' * 70}\n{uscita.rstrip()}")

    totale = sum(e[2] for e in esiti)
    print(f"\n{len(esiti) - len(fallite)}/{len(esiti)} suite superate "
          f"in {totale:.0f}s")
    if fallite:
        print("Fallite: " + ", ".join(e[0] for e in fallite))
    return 1 if fallite else 0


if __name__ == "__main__":
    sys.exit(main())
