"""La prima installazione di V.O.I.D. su un computer nuovo.

Uso: python setup.py   (con il Python del venv del progetto)

Tre passi: le librerie di requirements.txt, i browser che Playwright
pilota (Chromium e Firefox, per browser_control) e il modello offline del
richiamo «ok void». Gli altri collegamenti (Spotify, Gmail, Calendar,
ClasseViva, itch.io) hanno ognuno il suo setup_*.py.
"""

import subprocess
import sys

from core.console import assicura_utf8

assicura_utf8()   # prima di qualunque print: ci sono le emoji


def passo(titolo: str, comando: list[str], obbligatorio: bool = True) -> None:
    print(f"\n▶ {titolo}")
    esito = subprocess.run(comando, check=False)
    if esito.returncode != 0:
        if obbligatorio:
            sys.exit(f"✗ {titolo}: non riuscito (codice {esito.returncode}).")
        print(f"⚠ {titolo}: non riuscito, ma V.O.I.D. parte lo stesso.")


passo("Le librerie", [sys.executable, "-m", "pip", "install", "-r", "requirements.txt"])
passo("I browser di Playwright", [sys.executable, "-m", "playwright", "install", "chromium", "firefox"])
# Senza il modello V.O.I.D. resta sempre in ascolto invece di aspettare «ok void».
passo("Il modello del richiamo vocale", [sys.executable, "setup_wakeword.py"], obbligatorio=False)
print("\n✅ Fatto. V.O.I.D. si avvia con: python main.py")
