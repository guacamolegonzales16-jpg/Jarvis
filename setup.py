import subprocess
import sys
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

print("Installing requirements...")
subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"], check=True)

print("Installing Playwright browsers...")
subprocess.run([sys.executable, "-m", "playwright", "install"], check=True)

# Il modello del richiamo vocale: senza, V.O.I.D. resta sempre in ascolto
# invece di aspettare di essere chiamato. Non è fatale, quindi qui un
# fallimento non ferma l'installazione.
print("Downloading wake-word model...")
subprocess.run([sys.executable, "setup_wakeword.py"], check=False)

print("\n✅ Setup complete! Run 'python main.py' to start V.O.I.D.")
