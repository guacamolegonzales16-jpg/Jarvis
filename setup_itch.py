"""
setup_itch.py
--------------
Collega itch.io a V.O.I.D., per le vendite (actions/itch_control.py). Da
lanciare una volta sola, in un terminale:

    venv\\Scripts\\python.exe setup_itch.py

Chiede la chiave API di itch.io "al buio" (non compare mentre la incolli),
prova davvero a leggere i progetti, e SOLO se itch.io la accetta la salva
in .env, accanto agli altri segreti (ITCH_API_KEY, esclusa da git). Una
chiave rifiutata non si salva.

La chiave si fa su itch.io: Settings (le impostazioni dell'account) →
API keys → Generate new API key. Vale come una password: non scriverla in
chat, in un messaggio o in un file che non sia .env. Se la perdi o la
mostri a qualcuno, cancellala da quella pagina e fanne un'altra.

Questo script legge soltanto: non cambia niente su itch.io.
"""

from __future__ import annotations

import getpass
import sys

import httpx

import actions.itch_control as IT
from config import salva_segreto
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()


def chiedi() -> str:
    print("Incolla la chiave API di itch.io (itch.io → Settings → API keys → Generate new API key).")
    print("Non compare mentre la incolli: è normale. Premi Invio alla fine.")
    return getpass.getpass("Chiave: ").strip()


def main() -> int:
    if IT.collegato():
        print("ℹ️  itch.io è già collegato: se incolli una chiave nuova, prende il posto di quella di prima.")
    chiave = chiedi()
    if not chiave:
        print("Nessuna chiave: non ho cambiato niente.")
        return 1
    try:
        elenco = IT.progetti(chiave_api=chiave)
    except IT.ChiaveRifiutata:
        print("❌ itch.io non accetta questa chiave. Controlla di averla copiata intera, o fanne una nuova. "
              "Non l'ho salvata.")
        return 1
    except IT.ItchError as e:
        print(f"❌ {e} Non ho salvato la chiave.")
        return 1
    except httpx.HTTPError as e:
        print(f"❌ itch.io non risponde ({type(e).__name__}): controlla la connessione e riprova. "
              "Non ho salvato la chiave.")
        return 1
    salva_segreto("itch_api_key", chiave)
    print("✅ Chiave accettata e salvata in .env.")
    print(IT.riepilogo(elenco).split("\nGli incassi")[0])
    print("V.O.I.D. guarda le vendite ogni 10 minuti e ti dice quelle nuove alla prima occasione. "
          "Riavvialo perché cominci.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
