"""
bench/avvio.py
---------------
Quanto ci mette V.O.I.D. a partire, fase per fase.

Due misure diverse, perche' rispondono a domande diverse:

1. `python -X importtime -c "import main"`: chi pesa negli import. Dice
   DOVE intervenire, modulo per modulo.

2. Le fasi vere, nell'ordine in cui le fa main.py, ognuna in un processo
   nuovo (niente moduli gia' in memoria):
     import main  →  finestra (QApplication + MainWindow + primo
     fotogramma)  →  VoidLive(ui) (modello del richiamo)  →  dashboard
     (import + costruzione, che run() fa PRIMA di connettersi)  →  bridge
     della memoria  →  _configurazione_live() (memoria, Spotify, diario)  →
     [--rete] connessione alla sessione Live.
   La somma e' il tempo fra il doppio clic e "V.O.I.D. online".

La connessione alla sessione Live e' facoltativa (--rete): apre e chiude
una sessione senza mandare niente, quindi non genera risposte, ma e' pur
sempre una chiamata all'API.

Uso:
    .venv\\Scripts\\python.exe bench\\avvio.py            5 giri, senza rete Live
    .venv\\Scripts\\python.exe bench\\avvio.py --rete     con la connessione
    .venv\\Scripts\\python.exe bench\\avvio.py --giri 3
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time

from _comune import RADICE, riassunto, salva, stampa_tabella

FASI = ("import_main", "finestra", "primo_fotogramma", "voidlive_init",
        "dashboard", "import_fastmcp", "bridge_memoria", "vocabolario_spotify",
        "build_config", "connessione_live")


def figlio(con_rete: bool) -> None:
    """Il processo misurato: fa le fasi di main.py e stampa i tempi in JSON."""
    t_proc = time.perf_counter()
    tempi: dict[str, float] = {}

    def fase(nome: str, t0: float) -> float:
        adesso = time.perf_counter()
        tempi[nome] = round((adesso - t0) * 1000, 1)
        return adesso

    sys.path.insert(0, str(RADICE))
    os.chdir(RADICE)
    from _comune import CopieDatiPersonali

    with CopieDatiPersonali():
        t = time.perf_counter()
        import main as M
        t = fase("import_main", t)

        ui = M.VoidUI("face.png")
        t = fase("finestra", t)

        # Il primo fotogramma della sfera: e' quando l'utente vede qualcosa.
        from PySide6.QtWidgets import QApplication
        mesh = ui._win._mesh
        dipinto = {"si": False}
        originale = mesh.paintEvent

        def _pe(ev):  # type: ignore[no-untyped-def]
            dipinto["si"] = True
            return originale(ev)

        mesh.paintEvent = _pe  # type: ignore[method-assign]
        limite = time.perf_counter() + 5
        while not dipinto["si"] and time.perf_counter() < limite:
            QApplication.processEvents()
            time.sleep(0.001)
        t = fase("primo_fotogramma", t)

        void = M.VoidLive(ui)
        t = fase("voidlive_init", t)

        # run() fa questo prima di connettersi, in modo sincrono.
        from dashboard.server import Dashboard
        Dashboard()
        t = fase("dashboard", t)

        import asyncio

        async def resto() -> None:
            t1 = time.perf_counter()
            # Il bridge si divide in due: quanto costa importare fastmcp e
            # il server, e quanto aprire il client e chiedere i tool.
            import fastmcp  # noqa: F401
            import memory_mcp_server  # noqa: F401
            t1 = fase("import_fastmcp", t1)
            await void._memory_bridge.start()
            t1 = fase("bridge_memoria", t1)
            # I nomi da Spotify sono rete: si misurano a parte, poi restano
            # in cache e _configurazione_live non li rifa'.
            void._vocabulary_hint()
            t1 = fase("vocabolario_spotify", t1)
            config = void._configurazione_live()
            t1 = fase("build_config", t1)
            tempi["prompt_caratteri"] = len(str(config.system_instruction or ""))
            if con_rete:
                client = M.genai.Client(api_key=M.chiave_gemini())
                async with client.aio.live.connect(model=M.LIVE_MODEL, config=config):
                    fase("connessione_live", t1)
            await void._memory_bridge.stop()

        asyncio.run(resto())

    tempi["totale_processo"] = round((time.perf_counter() - t_proc) * 1000, 1)
    print("TEMPI " + json.dumps(tempi))
    sys.stdout.flush()
    os._exit(0)          # niente distruttori di Qt e sounddevice a fine prova


def import_time() -> dict:
    """I moduli piu' pesanti all'import di main, da -X importtime."""
    r = subprocess.run([sys.executable, "-X", "importtime", "-c", "import main"],
                       cwd=RADICE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace",
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    # Il livello si legge dagli spazi dopo il secondo "|": uno per `main`,
    # tre per quello che main importa direttamente. Ogni modulo pesa la
    # prima volta che viene importato, sotto chi lo importa per primo.
    # L'uscita e' in post-ordine: i figli di un modulo sono le righe a tre
    # spazi subito prima della sua.
    totale = 0
    figli: list[tuple[str, int]] = []
    correnti: list[tuple[str, int]] = []
    for riga in r.stderr.splitlines():
        m = re.match(r"import time:\s+(\d+) \|\s+(\d+) \|( *)(\S+)", riga)
        if not m:
            continue
        spazi, nome, cumulato = len(m.group(3)), m.group(4), int(m.group(2))
        if spazi == 1:
            if nome == "main":
                totale, figli = cumulato, correnti
            correnti = []
        elif spazi == 3:
            correnti.append((nome, cumulato))
    # Raggruppa per pacchetto di primo livello: google.genai e google.auth
    # sono due righe, ma una scelta sola.
    per_pacchetto: dict[str, int] = {}
    for nome, c in figli:
        radice = nome.split(".")[0]
        per_pacchetto[radice] = per_pacchetto.get(radice, 0) + c
    top = sorted(per_pacchetto.items(), key=lambda x: -x[1])[:18]
    return {"totale_ms": round(totale / 1000, 1),
            "top_ms": {k: round(v / 1000, 1) for k, v in top}}


def main() -> int:
    if "--figlio" in sys.argv:
        figlio("--rete" in sys.argv)
        return 0

    giri = 5
    if "--giri" in sys.argv:
        giri = int(sys.argv[sys.argv.index("--giri") + 1])
    con_rete = "--rete" in sys.argv

    print("Import (-X importtime), 3 volte...")
    it = [import_time() for _ in range(3)]
    it_mediano = sorted(it, key=lambda x: x["totale_ms"])[1]

    print(f"Fasi dell'avvio, {giri} processi nuovi{' con connessione Live' if con_rete else ''}...")
    misure: list[dict[str, float]] = []
    for i in range(giri):
        args = [sys.executable, __file__, "--figlio"] + (["--rete"] if con_rete else [])
        r = subprocess.run(args, cwd=RADICE, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=180)
        riga = next((x for x in r.stdout.splitlines() if x.startswith("TEMPI ")), "")
        if not riga:
            print(f"  giro {i + 1}: FALLITO\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
            continue
        m = json.loads(riga[6:])
        misure.append(m)
        print(f"  giro {i + 1}: " + "  ".join(f"{k}={v:.0f}" for k, v in m.items()))

    fasi = {k: riassunto([m[k] for m in misure if k in m], 0) for k in (*FASI, "totale_processo")}
    critico = [sum(m.get(k, 0) for k in FASI) for m in misure]
    risultato = {
        "giri": len(misure),
        "import_time": it_mediano,
        "fasi_ms": fasi,
        "percorso_critico_ms": riassunto(critico, 0),
        "prompt_caratteri": misure[0].get("prompt_caratteri") if misure else None,
        "primo_giro": misure[0] if misure else None,
        "con_rete": con_rete,
    }
    percorso = salva("avvio", risultato)

    stampa_tabella("Import di main.py (mediana di 3)", [
        ("totale", f"{it_mediano['totale_ms']:.0f} ms"),
        *[(k, f"{v:.0f} ms") for k, v in list(it_mediano["top_ms"].items())[:12]],
    ])
    stampa_tabella("Fasi dell'avvio (mediana, ms)", [
        (k, f"{v.get('mediana', '-')}   (min {v.get('min', '-')}, max {v.get('max', '-')})")
        for k, v in fasi.items() if v.get("n")
    ])
    print(f"\nPercorso critico fino a 'online': mediana {risultato['percorso_critico_ms'].get('mediana')} ms")
    print(f"Risultati: {percorso}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
