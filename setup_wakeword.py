"""
setup_wakeword.py
------------------
Prepara il richiamo vocale: V.O.I.D. si sveglia solo quando lo si chiama.
Da lanciare una volta sola.

    python setup_wakeword.py

Servono due cose, e le sistema entrambe questo script:
  1. il pacchetto vosk          (pip install vosk)
  2. un modello vocale, ~41 MB  (scaricato qui, cartella models/)

Il riconoscimento del richiamo avviene sul computer, offline: al
microfono acceso tutto il giorno nessun audio esce da qui finché non si
dice il richiamo. Solo da quel momento la voce arriva a Gemini.

Il richiamo è "ok void" — due parole, non una. Con "void" da sola un
modello inglese sente il richiamo dentro "vuoi", "voi" e "poi", tre
parole italiane comunissime, e V.O.I.D. si sveglierebbe di continuo.
"""

from __future__ import annotations

import sys

from core.wake_word import (
    GRAMMAR,
    MODEL_DIR,
    WAKE_PHRASES,
    describe_model,
    download_model,
    model_present,
)
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()


def main() -> int:
    print("\n=== Richiamo vocale di V.O.I.D. ===\n")

    print("1. Pacchetto vosk")
    try:
        import vosk  # noqa: F401
    except ImportError:
        print("   MANCA. Installalo con:")
        print("       pip install vosk")
        print("   poi rilancia questo script.")
        return 1
    print("   presente.")

    print("\n2. Modello vocale")
    if model_present():
        print(f"   già presente: {describe_model()}")
    else:
        print(f"   assente in {MODEL_DIR}")
        if not download_model(lambda t: print("  " + t.strip())):
            print("\n   Non è riuscito. Puoi scaricarlo a mano da")
            print("   https://alphacephei.com/vosk/models e scompattarlo in")
            print(f"   {MODEL_DIR.parent}")
            return 1

    print("\n3. Prova del riconoscitore")
    try:
        from core.wake_word import WakeWordDetector
        WakeWordDetector(16000)
    except Exception as e:
        print(f"   Non parte: {e}")
        return 1
    print("   parte correttamente.")

    frasi = ", ".join('"' + " ".join(f) + '"' for f in WAKE_PHRASES)
    print(f"\nFatto. Richiamo: {frasi}")
    print(f"Vocabolario del riconoscitore: {len(GRAMMAR)} voci "
          "(tutto il resto viene ignorato).")
    print("\nDa adesso V.O.I.D. resta muto finché non lo chiami.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
