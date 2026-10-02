"""
bench/avvio_reale.py
---------------------
Avvia main.py davvero, com'e', e cronometra quando arriva online.

avvio.py rifa' le fasi una per una per dire DOVE va il tempo; questo
invece non sa niente di come e' fatto l'avvio: lancia il programma e
guarda cosa stampa. E' la misura "dal doppio clic a online" che resta
valida anche quando l'avvio cambia forma, ed e' anche la prova che il
progetto parte.

Si ferma appena il microfono e' aperto e la riproduzione pronta, prima
che arrivi il saluto: niente voce dalle casse e niente nel diario.

Uso:
    .venv\\Scripts\\python.exe bench\\avvio_reale.py [--giri 3]
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from typing import Any

import psutil

from _comune import RADICE, riassunto, salva, stampa_tabella

SEGNALI = {
    "connected": "[VOID] Connected.",
    "microfono": "Microfono aperto",
    "ricezione": "Ricezione avviata",
    "riproduzione": "Voce pronta",
}


def un_giro(limite_s: float = 90.0) -> dict[str, Any]:
    t0 = time.perf_counter()
    p = subprocess.Popen([sys.executable, "-u", "main.py"], cwd=RADICE,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    visti: dict[str, float] = {}
    righe: list[str] = []
    errori: list[str] = []

    def leggi() -> None:
        assert p.stdout is not None
        for grezza in p.stdout:
            riga = grezza.decode("utf-8", "replace").rstrip()
            righe.append(riga)
            t = time.perf_counter() - t0
            for nome, testo in SEGNALI.items():
                if nome not in visti and testo in riga:
                    visti[nome] = round(t * 1000)
            if "Traceback" in riga or "Error" in riga:
                errori.append(riga[:200])

    threading.Thread(target=leggi, daemon=True).start()
    scadenza = time.perf_counter() + limite_s
    while time.perf_counter() < scadenza and len(visti) < len(SEGNALI) and p.poll() is None:
        time.sleep(0.01)
    # Tutto l'albero: il python del venv su Windows e' un lanciatore che
    # avvia l'interprete vero come processo figlio.
    try:
        radice = psutil.Process(p.pid)
        for f in radice.children(recursive=True):
            f.kill()
        radice.kill()
    except psutil.NoSuchProcess:
        pass
    return {"ms": visti, "partito": len(visti) == len(SEGNALI),
            "errori": errori[:5], "ultime_righe": righe[-6:] if len(visti) < len(SEGNALI) else []}


def main() -> int:
    giri = 3
    if "--giri" in sys.argv:
        giri = int(sys.argv[sys.argv.index("--giri") + 1])
    esiti = []
    for i in range(giri):
        e = un_giro()
        esiti.append(e)
        print(f"  giro {i + 1}: {'OK ' if e['partito'] else 'NON PARTITO'} {e['ms']}"
              + (f"  errori: {e['errori']}" if e["errori"] else ""), flush=True)
        if not e["partito"]:
            print("\n".join(e["ultime_righe"]))
        time.sleep(2)
    risultato = {
        "giri": giri,
        "partiti": sum(1 for e in esiti if e["partito"]),
        **{f"ms_{k}": riassunto([e["ms"][k] for e in esiti if k in e["ms"]], 0) for k in SEGNALI},
        "esiti": esiti,
    }
    percorso = salva("avvio_reale", risultato)
    stampa_tabella("Avvio vero di main.py (ms dal lancio)", [
        ("partiti", f"{risultato['partiti']}/{giri}"),
        *[(k, risultato[f"ms_{k}"]) for k in SEGNALI],
    ])
    print(f"\nRisultati: {percorso}")
    return 0 if risultato["partiti"] == giri else 1


if __name__ == "__main__":
    sys.exit(main())
