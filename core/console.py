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

import sys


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
