"""
dashboard/tailscale.py
-----------------------
Tailscale acceso solo mentre il controllo remoto e' collegato.

PERCHE'
Il telefono raggiunge la dashboard da fuori casa con Tailscale Serve
(https://<pc>.ts.net -> 127.0.0.1:8000). L'utente lo vuole acceso solo
quando lo usa: il tasto CONTROLLO REMOTO lo accende, lo stesso tasto (che
allora dice SCOLLEGA REMOTO) lo spegne, e all'avvio e alla chiusura di
V.O.I.D. resta spento. Deciso il 2026-09-19, lo stesso giorno in cui il
sito di ClasseViva ha segnalato l'IP di casa come sospetto.

COME
Con la riga di comando di Tailscale. Misurato il 2026-09-19 su questo
computer: `tailscale down` e `tailscale up` (senza opzioni: rimette su la
configurazione di prima) vanno senza diritti di amministratore, in meno di
mezzo secondo; la configurazione di Serve resta fra uno spegnimento e
l'altro, e il nome .ts.net si legge anche a Tailscale spento.

Senza Tailscale installato non si fa niente, e il controllo remoto resta
quello della rete di casa. Tutto qui dentro chiama un programma esterno:
va chiamato da un thread, mai dal ciclo asyncio ne' da quello di Qt.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

TIMEOUT_S = 20


def eseguibile() -> str | None:
    """Dove sta tailscale.exe: nel PATH, o dove lo mette l'installazione."""
    trovato = shutil.which("tailscale")
    if trovato:
        return trovato
    for cartella in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if cartella:
            candidato = Path(cartella) / "Tailscale" / "tailscale.exe"
            if candidato.exists():
                return str(candidato)
    return None


def _esegui(*argomenti: str) -> subprocess.CompletedProcess[str] | None:
    ts = eseguibile()
    if ts is None:
        return None
    try:
        return subprocess.run([ts, *argomenti], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _json(*argomenti: str) -> dict[str, Any]:
    r = _esegui(*argomenti, "--json")
    if r is None or r.returncode != 0:
        return {}
    try:
        dati = json.loads(r.stdout)
    except ValueError:
        return {}
    return dati if isinstance(dati, dict) else {}


def _errore(r: subprocess.CompletedProcess[str] | None) -> str | None:
    """None se il comando e' andato, altrimenti cosa dire all'utente."""
    if r is None:
        return "Tailscale non risponde (non installato, o il suo servizio e' fermo)"
    if r.returncode != 0:
        testo = (r.stderr or r.stdout).strip().splitlines()
        return f"Tailscale ha rifiutato il comando ({testo[0][:150] if testo else r.returncode})"
    return None


def acceso() -> bool:
    return _json("status").get("BackendState") == "Running"


def accendi() -> str | None:
    """Tailscale su. None se e' andata, altrimenti il perche' no."""
    return _errore(_esegui("up"))


def spegni() -> str | None:
    """Tailscale giu'. None se e' andata, altrimenti il perche' no."""
    return _errore(_esegui("down"))


def indirizzo(porta: int) -> str | None:
    """L'indirizzo https .ts.net che porta alla dashboard, se Serve e' configurato.

    Dalla configurazione di Serve e non dal solo nome del computer: il nome
    c'e' sempre, ma senza la regola che manda a 127.0.0.1:<porta> quel
    indirizzo non porterebbe alla dashboard. Funziona anche a Tailscale
    spento: la configurazione resta.
    """
    web = _json("serve", "status").get("Web")
    if not isinstance(web, dict):
        return None
    for ospite, voce in web.items():
        gestori = (voce or {}).get("Handlers") or {}
        for gestore in gestori.values():
            proxy = str((gestore or {}).get("Proxy") or "")
            if proxy.rstrip("/").endswith(f":{porta}") and ("127.0.0.1" in proxy or "localhost" in proxy):
                nome, _, porta_web = str(ospite).partition(":")
                return f"https://{nome}" + (f":{porta_web}" if porta_web and porta_web != "443" else "")
    return None
