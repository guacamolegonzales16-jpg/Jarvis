"""
core/wake_word.py
------------------
Riconosce il richiamo "ok void" nel flusso del microfono: V.O.I.D. apre
l'ascolto solo quando viene chiamato per nome.

PERCHÉ IN LOCALE
Gemini trascrive benissimo, ma per farlo bisogna mandargli l'audio. Se gli
si mandasse tutto il giorno la quota finirebbe in un pomeriggio, e ogni
parola detta in stanza uscirebbe dal computer. Il richiamo si riconosce
qui, offline, e solo dopo si apre il canale.

PERCHÉ UN MODELLO INGLESE
"void" è una parola inglese e sta nel lessico del modello inglese; in
quello italiano non esiste, e un riconoscitore non può restituire una
parola che non conosce. Il modello serve solo a spottare il richiamo: la
conversazione la capisce Gemini, in italiano.

PERCHÉ DUE PAROLE E NON SOLO "VOID"
Misurato, non supposto. Con "void" da sola, un modello inglese sente
"void" anche in "vuoi che ti aiuti", "voi due cosa fate" e "poi ci
vediamo": tre fra le parole italiane più comuni. Il richiamo scatterebbe
di continuo durante una normale conversazione.
Sulle stesse frasi, pretendere la coppia "ok void" non produce nemmeno un
falso richiamo — ed è la ragione per cui ogni assistente vocale usa due
parole invece di una.

GRAMMATICA RISTRETTA
Al riconoscitore si dichiara in anticipo quali parole può produrre. Con un
vocabolario di poche voci l'accuratezza sale molto: tutto il resto finisce
su [unk] e viene ignorato.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR = _base_dir()
MODEL_DIR = BASE_DIR / "models" / "vosk-model-small-en-us-0.15"
MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"

# Le coppie che valgono come richiamo. "ok void" è quella verificata sul
# campo; le altre sono varianti che il riconoscitore può produrre.
WAKE_PHRASES: tuple[tuple[str, ...], ...] = (
    ("ok", "void"),
    ("okay", "void"),
    ("hey", "void"),
)

# Vocabolario del riconoscitore. Le parole vicine non sono decorative:
# servono da esca, per dare a "vuoi", "puoi" e simili un posto dove
# cadere invece di essere forzate su "void".
GRAMMAR = [
    "ok", "okay", "hey", "void",
    "voice", "avoid", "boy", "buoy", "why", "way", "wide", "vow", "we", "you",
    "[unk]",
]

# Dopo un richiamo la parola resta nel riconoscitore per qualche blocco e
# lo riattiverebbe da sola.
COOLDOWN_S = 2.0


class WakeWordUnavailable(RuntimeError):
    """Il riconoscitore non è utilizzabile: manca vosk o il modello."""


def model_present() -> bool:
    return MODEL_DIR.is_dir() and (MODEL_DIR / "am").is_dir()


def download_model(stampa=print) -> bool:
    """Scarica ed estrae il modello: ~41 MB, una volta sola."""
    import io
    import urllib.request
    import zipfile

    if model_present():
        stampa("  Modello già presente.")
        return True
    try:
        stampa(f"  Scarico il modello vocale (~41 MB)\n  {MODEL_URL}")
        dati = urllib.request.urlopen(MODEL_URL, timeout=300).read()
        MODEL_DIR.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(dati)) as z:
            z.extractall(MODEL_DIR.parent)
        stampa("  Modello pronto.")
        return model_present()
    except Exception as e:
        stampa(f"  Scaricamento fallito: {e}")
        return False


def describe_model() -> str:
    if not model_present():
        return "assente"
    tot = sum(
        os.path.getsize(os.path.join(r, f))
        for r, _, fs in os.walk(MODEL_DIR) for f in fs
    )
    return f"{MODEL_DIR.name} ({tot / 1e6:.0f} MB)"


def contains_wake(testo: str,
                  frasi: tuple[tuple[str, ...], ...] = WAKE_PHRASES) -> bool:
    """True se il testo contiene una delle coppie di richiamo, in ordine."""
    parole = testo.lower().split()
    for frase in frasi:
        n = len(frase)
        for i in range(len(parole) - n + 1):
            if tuple(parole[i:i + n]) == frase:
                return True
    return False


class WakeWordDetector:
    """Ascolta il microfono e segnala quando V.O.I.D. viene chiamato."""

    def __init__(self, sample_rate: int = 16000,
                 phrases: tuple[tuple[str, ...], ...] = WAKE_PHRASES,
                 cooldown_s: float = COOLDOWN_S) -> None:
        self.sample_rate = sample_rate
        self.phrases = phrases
        self.cooldown_s = cooldown_s
        self.last_wake_at = 0.0
        self._last_text = ""
        self._parziale = ""

        try:
            import vosk
        except ImportError as e:
            raise WakeWordUnavailable(
                "Manca il pacchetto vosk. Installa con: pip install vosk"
            ) from e

        if not model_present():
            raise WakeWordUnavailable(
                f"Manca il modello vocale in {MODEL_DIR}. "
                "Lancia: python setup_wakeword.py"
            )

        vosk.SetLogLevel(-1)     # vosk è loquace: il log lo fa main
        self._rec = vosk.KaldiRecognizer(
            vosk.Model(str(MODEL_DIR)), sample_rate, json.dumps(GRAMMAR)
        )

    # ------------------------------------------------------------------

    def feed(self, pcm: bytes, now: float | None = None) -> bool:
        """True se in questo blocco V.O.I.D. è stato chiamato."""
        if not pcm:
            return False
        import time as _t
        adesso = _t.monotonic() if now is None else now

        finale = self._rec.AcceptWaveform(pcm)
        if finale:
            testo = json.loads(self._rec.Result()).get("text", "")
            self._parziale = ""
        else:
            testo = json.loads(self._rec.PartialResult()).get("partial", "")
            self._parziale = testo
        if testo:
            self._last_text = testo

        # Zero vuol dire "mai chiamato": senza questa distinzione l'attesa
        # verrebbe contata a partire dall'avvio e il primo richiamo, se
        # arriva subito, andrebbe perso.
        if self.last_wake_at > 0.0 and adesso - self.last_wake_at < self.cooldown_s:
            return False
        if not testo or not contains_wake(testo, self.phrases):
            return False

        self.last_wake_at = adesso
        # Azzerare evita che la stessa coppia, ancora nel buffer, riattivi
        # il richiamo al blocco successivo.
        self._rec.Reset()
        self._parziale = ""
        return True

    @property
    def last_text(self) -> str:
        """Ultima ipotesi: serve a capire i mancati richiami senza indovinare."""
        return self._last_text

    def reset(self) -> None:
        self._rec.Reset()
        self._last_text = ""
        self._parziale = ""
