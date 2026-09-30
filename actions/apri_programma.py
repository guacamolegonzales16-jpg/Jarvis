"""Aprire un programma per nome: lo strumento `open_app`.

La strada vera e' l'indice dei programmi installati (actions/app_launcher.py):
menu Start, App Paths del registro, app dello Store. Sa dire se ha aperto
qualcosa, e perche' no ("non c'e' fra i 177 installati").

Qui c'e' quello che l'indice non sa:
- i nomi con cui li chiama chi parla e che nel menu Start non ci sono
  ("vscode", "gestione attività", "prompt dei comandi"): `SINONIMI` li porta
  ai nomi che l'indice o Windows conoscono, e si provano dopo il nome detto;
- i programmi di sistema che non stanno nel menu Start ma nel PATH (cmd,
  powershell, regedit): si aprono per nome, **mai per percorso** — un
  percorso che arriva dal modello potrebbe essere un .exe scaricato;
- le pagine aperte per indirizzo (ms-settings:, steam:), solo da un elenco
  chiuso di protocolli: un protocollo qualunque puo' far partire programmi
  con i suoi argomenti (ms-msdt: e' stato un modo di attaccare Windows).

Per aprire si usa la shell di Windows (os.startfile), come un doppio clic:
una console come cmd deve comparire, e la Popen di main.py le toglierebbe
la finestra.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import time
import unicodedata
from typing import Any

from actions.app_launcher import prova_lancio

WINDOWS = platform.system() == "Windows"

# Nome detto (ripulito da `chiave`) -> nomi da provare, in ordine.
SINONIMI: dict[str, tuple[str, ...]] = {
    "vscode": ("Visual Studio Code", "code"),
    "vs code": ("Visual Studio Code", "code"),
    "code": ("Visual Studio Code", "code"),
    "word": ("Word", "winword"),
    "excel": ("Excel", "excel"),
    "powerpoint": ("PowerPoint", "powerpnt"),
    "chrome": ("Google Chrome", "chrome"),
    "edge": ("Microsoft Edge", "msedge"),
    "teams": ("Microsoft Teams",),
    "epic": ("Epic Games Launcher",),
    "epic games": ("Epic Games Launcher",),
    "terminale": ("Terminale", "Terminal", "wt"),
    "terminal": ("Terminale", "Terminal", "wt"),
    "prompt dei comandi": ("cmd",),
    "riga di comando": ("cmd",),
    "esplora risorse": ("explorer",),
    "esplora file": ("explorer",),
    "file explorer": ("explorer",),
    "gestione attivita": ("taskmgr",),
    "task manager": ("taskmgr",),
    "calcolatrice": ("Calcolatrice", "calc"),
    "calculator": ("Calcolatrice", "calc"),
    "blocco note": ("Blocco note", "notepad"),
    "notepad": ("Blocco note", "notepad"),
    "paint": ("Paint", "mspaint"),
    "impostazioni": ("ms-settings:",),
    "settings": ("ms-settings:",),
    "store": ("ms-windows-store:",),
    "microsoft store": ("ms-windows-store:",),
}

# I protocolli che si aprono per indirizzo. Tutti gli altri no.
PROTOCOLLI = frozenset({"ms-settings", "ms-windows-store", "steam", "spotify", "discord", "whatsapp"})
_INDIRIZZO = re.compile(r"^([a-z][a-z-]*):([A-Za-z0-9/._-]*)$")
# Uno schema qualunque ("file:", "ms-msdt:"), non una lettera di unita' ("C:").
_SCHEMA = re.compile(r"^[a-z][a-z0-9+.-]+:", re.IGNORECASE)
# Un nome da cercare nel PATH: niente barre, niente due punti, niente ..
_NOME_SEMPLICE = re.compile(r"^[\w][\w .+-]*$")

# Dopo un lancio fuori dall'indice si lascia un secondo al programma per
# comparire: lo strumento dopo (tastiera, schermo) lo deve trovare.
ATTESA_DOPO_LANCIO_S = 1.0


def chiave(nome: str) -> str:
    """"Gestione  Attività" -> "gestione attivita"."""
    senza_accenti = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return " ".join(senza_accenti.lower().split())


def candidati(nome: str) -> list[str]:
    """Il nome detto, poi i suoi sinonimi, senza doppioni."""
    visti: list[str] = []
    for c in (nome, *SINONIMI.get(chiave(nome), ())):
        if c.lower() not in (v.lower() for v in visti):
            visti.append(c)
    return visti


def e_un_indirizzo(testo: str) -> bool:
    return _SCHEMA.match(testo.strip()) is not None


def indirizzo_ammesso(testo: str) -> bool:
    trovato = _INDIRIZZO.match(testo.strip())
    return trovato is not None and trovato.group(1).lower() in PROTOCOLLI


def _nel_path(nome: str) -> str | None:
    if not _NOME_SEMPLICE.match(nome) or ".." in nome:
        return None
    return shutil.which(nome)


def _apri_con_la_shell(cosa: str) -> None:
    """Come un doppio clic. Le prove la sostituiscono."""
    os.startfile(cosa)  # type: ignore[attr-defined]  # solo Windows


def apri_programma(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    """Apre il programma `app_name` e dice com'e' andata."""
    nome = str((parameters or {}).get("app_name") or "").strip()
    if not nome:
        return "Non mi hai detto quale programma aprire."
    if not WINDOWS:
        return "Aprire i programmi per nome funziona solo su Windows."
    if player is not None:
        player.write_log(f"[open_app] {nome}")

    prove = candidati(nome)
    primo_motivo = ""
    for c in prove:
        if e_un_indirizzo(c):
            continue                     # un indirizzo non e' nell'indice
        riuscito, messaggio = prova_lancio(c)
        if riuscito:
            return messaggio
        primo_motivo = primo_motivo or messaggio

    for c in prove:
        if indirizzo_ammesso(c):
            bersaglio: str | None = c.strip()
        else:
            bersaglio = _nel_path(c)
        if bersaglio is None:
            continue
        try:
            _apri_con_la_shell(bersaglio)
        except OSError as e:
            print(f"[open_app] {bersaglio}: {type(e).__name__}: {e}")
            return f"Non sono riuscito ad aprire {nome}: Windows ha risposto «{e.strerror or e}»."
        print(f"[open_app] {nome!r} aperto fuori dall'indice: {bersaglio}")
        time.sleep(ATTESA_DOPO_LANCIO_S)
        return f"Ho aperto {nome}."

    if e_un_indirizzo(nome):
        return f"Non apro «{nome}»: per indirizzo apro solo le pagine di impostazioni, Store e poche app note."
    return primo_motivo or f"Non ho trovato {nome} fra i programmi installati."
