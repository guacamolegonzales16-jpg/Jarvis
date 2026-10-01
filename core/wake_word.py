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

QUANTO SENTE DAVVERO
Pretendere la parola "void" esatta faceva svegliare V.O.I.D. solo una
volta su due: un italiano non pronuncia "void" come un americano, e a
mezzo metro dal microfono nemmeno lui capirebbe. Accettare i sosia che il
riconoscitore produce davvero al posto di "void", e dargli l'audio già
riportato a livello, porta i richiami riconosciuti dal 52% all'87% senza
peggiorare i falsi. I numeri si rifanno con: python bench_wake_word.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _base_dir() -> Path:
    """Dove sta models/: la radice del progetto, o accanto all'eseguibile se e' impacchettato."""
    impacchettato = getattr(sys, "frozen", False)
    return Path(sys.executable).parent if impacchettato else Path(__file__).resolve().parents[1]


BASE_DIR = _base_dir()
MODEL_DIR = BASE_DIR / "models" / "vosk-model-small-en-us-0.15"
MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"

# La prima parola del richiamo. "okay" e "ok" sono la stessa cosa detta,
# il riconoscitore sceglie l'una o l'altra a seconda di come suona.
WAKE_PREFIXES = ("ok", "okay", "hey")

# La seconda parola. Non solo "void": detto da un italiano, e ancora di
# più a mezzo metro dal microfono o con la televisione accesa, "void"
# arriva al riconoscitore anche come "we", "boy" o "voice".
#
# Queste tre non sono scelte a orecchio. Su 285 registrazioni di voce
# vera — sette modi di chiamarlo e dodici frasi di conversazione normale,
# ognuna a tre velocità e in cinque condizioni di microfono — accettarle
# porta i richiami riconosciuti dal 58% al 79%, e costa un solo falso
# richiamo su 180 frasi.
#
# "buoy" invece resta fuori: aggiungerebbe un altro 10% di richiami, ma
# fa scattare V.O.I.D. su "ok perfetto", che è una cosa che si dice.
WAKE_WORDS = ("void", "we", "boy", "voice")

# Parole troppo ambigue per valere sempre, ma che valgono se la frase
# finisce lì. "buoy" è quello che il riconoscitore sente più spesso al
# posto di "void", ma è anche quello che sente in "ok perfetto": la
# differenza è che chi dice "ok perfetto" continua a parlare, mentre chi
# chiama V.O.I.D. si ferma e aspetta. Accettarle solo a frase chiusa vale
# altri dodici punti di richiami riconosciuti senza un falso in più.
WEAK_WORDS = ("buoy",)

# Tutte le coppie che valgono come richiamo.
WAKE_PHRASES: tuple[tuple[str, ...], ...] = tuple(
    (prefisso, parola) for prefisso in WAKE_PREFIXES for parola in WAKE_WORDS
)

# Vocabolario del riconoscitore. Le parole non accettate non sono
# decorative: servono da esca, per dare a "vuoi", "poi" e ai loro simili
# un posto dove cadere invece di essere spinti su una parola del richiamo.
# "buoy" è l'esca più preziosa: da sola raccoglie quasi tutti i "ok"
# seguiti da una parola italiana qualsiasi.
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


def is_lone_wake(testo: str) -> bool:
    """True se la frase è finita ed è tutta e sola un richiamo incerto.

    Vale per le parole di WEAK_WORDS, e solo se non c'è nient'altro:
    "okay buoy" e basta è qualcuno che chiama, "okay buoy [unk] [unk]" è
    qualcuno che sta parlando d'altro.
    """
    parole = testo.lower().split()
    return (len(parole) == 2
            and parole[0] in WAKE_PREFIXES
            and parole[1] in WEAK_WORDS)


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
        # Un azzeramento chiesto da un altro thread, che feed() esegue al
        # blocco successivo (vedi reset()).
        self._da_azzerare = False

    # ------------------------------------------------------------------

    def feed(self, pcm: bytes, now: float | None = None) -> bool:
        """True se in questo blocco V.O.I.D. è stato chiamato."""
        if not pcm:
            return False
        import time as _t
        adesso = _t.monotonic() if now is None else now

        if self._da_azzerare:
            self._da_azzerare = False
            self._rec.Reset()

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
        if not testo:
            return False
        # Le parole incerte contano solo su una frase chiusa: da un'ipotesi
        # in corso non si sa ancora se l'utente ha finito di parlare.
        if not (contains_wake(testo, self.phrases)
                or (finale and is_lone_wake(testo))):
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
        """Dimentica quello che ha sentito. Si puo' chiamare da qualunque thread.

        Il riconoscitore di Kaldi non si tocca da due thread insieme: reset()
        arriva dal ciclo asyncio (_disarm, modalita' umana, riconnessione)
        mentre feed() lavora nel thread del microfono, e un Reset() a meta'
        di un AcceptWaveform fa fallire un'asserzione interna ("You must
        call InitDecoding() before AdvanceDecoding") che chiude il processo
        — oppure fa sollevare "Failed to process waveform" dentro la
        callback del microfono. Misurato con due thread per 20 s: il
        processo cade. Quindi qui si chiede soltanto, e l'azzeramento vero
        lo fa feed(), nel suo thread, prima del blocco successivo.
        """
        self._da_azzerare = True
        self._last_text = ""
        self._parziale = ""
