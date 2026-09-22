"""
core/console.py
----------------
Fa in modo che stampare un'emoji non possa far cadere il programma.

I messaggi di servizio di V.O.I.D. contengono emoji (👂 💤 ⚠️). Sulla
console di Windows passano, ma appena l'uscita finisce in un file o in
una pipe torna la codifica locale — cp1252 dalle nostre parti — che di
quei caratteri non sa nulla e solleva UnicodeEncodeError.

Il guaio è dove succede: dentro una print di servizio, spesso in un
gestore di eventi o in un'attività in sottofondo, dove nessuno se lo
aspetta. Il programma non stampa un carattere sbagliato: muore.

Va chiamata una volta all'avvio di ogni programma eseguibile — main.py,
gli script di installazione, le suite di test.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

# Oltre questa dimensione, all'avvio il registro passa a .1 e se ne apre uno
# nuovo: al massimo due file, dieci mega in tutto.
REGISTRO_MASSIMO_BYTE = 5_000_000


def registro_se_senza_console(percorso: Path) -> Path | None:
    """Sotto pythonw le print vanno in `percorso`, invece che nel nulla.

    Il collegamento sul desktop avvia V.O.I.D. con pythonw.exe, che non ha
    console: sys.stdout e sys.stderr sono None, e ogni print — le
    connessioni, gli strumenti, i guasti con la loro traccia — spariva.
    Quando V.O.I.D. smetteva di rispondere non restava niente da leggere
    per capire perche'.

    Con una console vera non fa niente. Torna il percorso, o None.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return None
    try:
        percorso.parent.mkdir(parents=True, exist_ok=True)
        if percorso.exists() and percorso.stat().st_size > REGISTRO_MASSIMO_BYTE:
            os.replace(percorso, percorso.with_name(percorso.name + ".1"))
        # buffering=1: riga per riga, cosi' un'uscita brusca (os._exit) non
        # si porta via le ultime righe, che sono quelle che servono.
        flusso = open(percorso, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return None
    flusso.write(f"\n===== avvio {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
    if sys.stdout is None:
        sys.stdout = flusso
    if sys.stderr is None:
        sys.stderr = flusso
    return percorso


def assicura_utf8() -> None:
    """Porta uscita ed errori in UTF-8, dove si può."""
    for flusso in (sys.stdout, sys.stderr):
        # Non sono per forza file di testo: sotto pythonw, o se qualcuno
        # li ha rimpiazzati, il metodo non c'è proprio.
        riconfigura = getattr(flusso, "reconfigure", None)
        if riconfigura is None:
            continue
        try:
            riconfigura(encoding="utf-8", errors="replace")
        except ValueError:
            pass        # flusso già chiuso, o non riconfigurabile
