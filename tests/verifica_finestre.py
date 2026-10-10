"""
tests/verifica_finestre.py
--------------------------
Lo strumento `finestre` su finestre vere, a mano: non lo lancia run_tests.py.

Apre tre finestre sue in un processo a parte («Zqxprova Uno», «Due» e
«Tre», che alla X non si chiude, come un'app che chiede di salvare) e le
fa passare da actions/gestione_finestre.py: l'elenco, una meta' e un
angolo misurati col bordo invisibile, affiancate, ridotte, rimesse,
ingrandite, chiuse. Prima di ogni azione controlla che le finestre trovate
dal nome siano davvero le sue, e si ferma se non lo sono: le finestre
dell'utente non si toccano. Alla fine il processo delle prove si chiude
comunque.

Le misure servono la scala dello schermo vera e le app vere: lo schermo
finto di test_finestre.py non le puo' provare.

Uso:
    python tests/verifica_finestre.py
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import actions.app_closer as AC  # noqa: E402
import actions.gestione_finestre as G  # noqa: E402
from core.console import assicura_utf8  # noqa: E402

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


FINESTRE = r"""
import tkinter as tk
radice = tk.Tk()
radice.withdraw()
for titolo, chiudibile in (("Zqxprova Uno", True), ("Zqxprova Due", True), ("Zqxprova Tre", False)):
    f = tk.Toplevel(radice)
    f.title(titolo)
    f.geometry("520x360+200+200")
    tk.Label(f, text=titolo + " - prova di V.O.I.D., si chiude da sola").pack(expand=True)
    if chiudibile:
        f.protocol("WM_DELETE_WINDOW", f.destroy)
    else:
        f.protocol("WM_DELETE_WINDOW", lambda: None)
radice.after(60000, radice.destroy)
radice.mainloop()
"""

processo = subprocess.Popen([sys.executable, "-c", FINESTRE])


def pid_delle_prove() -> set[int]:
    """Il processo delle prove e i suoi figli: python.exe di un venv e' un lanciatore, il Python vero e' suo figlio."""
    import psutil

    try:
        return {processo.pid} | {p.pid for p in psutil.Process(processo.pid).children(recursive=True)}
    except psutil.Error:
        return {processo.pid}


def nostre(nome: str) -> list[AC.Finestra]:
    """Le finestre trovate da quel nome, solo se sono tutte del processo delle prove."""
    _, trovate = G._cerca(nome)
    if not trovate or any(f.pid not in pid_delle_prove() for f in trovate):
        raise SystemExit(f"«{nome}» ha trovato finestre che non sono delle prove: {trovate}. Mi fermo.")
    return trovate


try:
    fine = time.monotonic() + 10
    while time.monotonic() < fine and sum(f.pid in pid_delle_prove() for f in AC._finestre()) < 3:
        time.sleep(0.2)
    uno, due, tre = (nostre(n)[0].hwnd for n in ("Zqxprova Uno", "Zqxprova Due", "Zqxprova Tre"))

    print("--- l'elenco ---")
    elenco = G.finestre({"action": "list"})
    check("ci sono le tre finestre delle prove", all(t in elenco for t in ("Zqxprova Uno", "Zqxprova Due",
                                                                          "Zqxprova Tre")))
    check("e non c'è l'overlay di NVIDIA", "NVIDIA GeForce Overlay" not in elenco)

    print("--- spostare ---")
    with G._pixel_veri():
        area = G._area_di_lavoro(uno)
    print(f"     area di lavoro: {area}")
    mezzo = area[0] + (area[2] - area[0]) // 2
    nostre("Zqxprova Uno")
    risposta = G.finestre({"action": "move", "apps": ["Zqxprova Uno"], "position": "left"})
    with G._pixel_veri():
        visibile, esterno = G._visibile(uno), G._rettangolo(uno)
    check("a sinistra: la parte che si vede è la metà sinistra", G._vicino(visibile, (area[0], area[1], mezzo,
                                                                                    area[3])), f"{visibile} {risposta}")
    check("  allargata del bordo invisibile", esterno != visibile, f"rettangolo {esterno}")
    nostre("Zqxprova Due")
    G.finestre({"action": "move", "apps": ["Zqxprova Due"], "position": "top_right"})
    with G._pixel_veri():
        visibile = G._visibile(due)
    check("in alto a destra", G._vicino(visibile, (mezzo, area[1], area[2], area[1] + (area[3] - area[1]) // 2)),
          str(visibile))

    print("--- affiancare ---")
    nostre("Zqxprova Tre")
    risposta = G.finestre({"action": "side_by_side", "apps": ["Zqxprova Tre", "Zqxprova Uno"]})
    with G._pixel_veri():
        sinistra, destra = G._visibile(tre), G._visibile(uno)
    check("Tre a sinistra, Uno a destra", G._vicino(sinistra, (area[0], area[1], mezzo, area[3]))
          and G._vicino(destra, (mezzo, area[1], area[2], area[3])), risposta)

    print("--- ridurre, ingrandire, rimettere ---")
    risposta = G.finestre({"action": "minimize", "apps": ["Zqxprova Uno", "Zqxprova Due"]})
    check("ridotte a icona", G._ridotta(uno) and G._ridotta(due), risposta)
    risposta = G.finestre({"action": "restore", "apps": ["Zqxprova Uno"]})
    check("Uno rimessa com'era", not G._ridotta(uno), risposta)
    risposta = G.finestre({"action": "maximize", "apps": ["Zqxprova Uno"]})
    check("Uno ingrandita", G._ingrandita(uno), risposta)
    risposta = G.finestre({"action": "move", "apps": ["Zqxprova Uno"], "position": "right"})
    check("da ingrandita torna normale e va a destra", not G._ingrandita(uno), risposta)

    print("--- rimettere tutto ---")
    G._ridotte_da_me.clear()
    G.finestre({"action": "maximize", "apps": ["Zqxprova Due"]})
    risposta = G.finestre({"action": "minimize", "apps": ["Zqxprova Uno", "Zqxprova Due", "Zqxprova Tre"]})
    check("tre ridotte", all(G._ridotta(h) for h in (uno, due, tre)), risposta)
    # «Tutte» sono quelle ridotte da V.O.I.D.: qui solo le tre delle prove. Se
    # non fosse cosi', rimetterebbe anche le finestre ridotte dell'utente.
    if set(G._ridotte_da_me) != {uno, due, tre}:
        raise SystemExit(f"Ridotte da V.O.I.D.: {G._ridotte_da_me}, non solo le tre delle prove. Mi fermo.")
    risposta = G.finestre({"action": "restore", "all": True})
    check("rimesse tutte e tre, e lo dice", not any(G._ridotta(h) for h in (uno, due, tre))
          and risposta.startswith("Ho rimesso") and "non si è lasciata" not in risposta, risposta)
    check("  Due, che era ingrandita, torna ingrandita", G._ingrandita(due))
    risposta = G.finestre({"action": "move", "apps": ["Zqxprova Due"], "position": "left"})
    check("  e da ingrandita va a sinistra", not G._ingrandita(due) and "non ci è arrivata" not in risposta, risposta)

    print("--- chiudere (senza conferma: le finestre sono delle prove) ---")
    for nome in ("Zqxprova Uno", "Zqxprova Due", "Zqxprova Tre"):
        nostre(nome)
    domanda = G.domanda_chiusura({"apps": ["Zqxprova Uno", "Zqxprova Tre"]})
    print(f"     la domanda sarebbe: {domanda[0] if domanda else None}")
    risposta = G.finestre({"action": "close", "apps": ["Zqxprova Uno", "Zqxprova Tre"]})
    rimaste = {f.hwnd for f in AC._finestre()}
    check("Uno chiusa, Tre resta aperta e lo dice", uno not in rimaste and tre in rimaste
          and "resta aperta" in risposta, risposta)
finally:
    for pid in pid_delle_prove() - {processo.pid}:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=10)
    processo.kill()
    processo.wait(timeout=10)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
