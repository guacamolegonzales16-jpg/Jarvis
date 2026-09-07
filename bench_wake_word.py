"""
bench_wake_word.py
-------------------
Misura quanto bene V.O.I.D. sente di essere chiamato.

Non è un test da passare o fallire: è il banco con cui sono state scelte
le parole accettate e il guadagno automatico. Serve quando si cambia
qualcosa nel richiamo e si vuole sapere se è migliorato davvero, invece
di deciderlo a orecchio dopo tre prove.

Come funziona: sintetizza sette modi di chiamare V.O.I.D. e dodici frasi
di conversazione normale con la voce italiana di Windows, ognuna a tre
velocità, poi le rigioca in cinque condizioni di microfono (vicino,
lontano, molto lontano, con rumore, lontano e con rumore). In tutto 285
registrazioni, passate per la stessa catena che usa main.py.

Due numeri contano:
  - richiami riconosciuti: quante volte si sveglia quando lo chiami;
  - falsi richiami: quante volte si sveglia mentre parli d'altro.

Il secondo è il più importante: un assistente che si perde una chiamata
su dieci si richiama, uno che si intromette nelle conversazioni si
spegne.

Uso:
    python bench_wake_word.py            misura la configurazione attuale
    python bench_wake_word.py --dettagli elenca anche i casi mancati
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import wave
from collections import Counter
from pathlib import Path

import numpy as np

from core.mic_preprocess import AutoGain
from core.wake_word import (
    WAKE_PHRASES,
    WEAK_WORDS,
    WakeWordDetector,
    describe_model,
    model_present,
)
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

SR = 16000
BLOCK = 1024
VOCE = "Microsoft Elsa Desktop"

RICHIAMI = [
    "ok void",
    "ok void accendi la musica",
    "ok void che ore sono",
    "ok void metti una canzone dei Maneskin",
    "okei void",
    "hey void",
    "ok void, aspetta",
]

CONVERSAZIONE = [
    "vuoi che ti aiuti con questo",
    "voi due cosa avete deciso",
    "poi ci vediamo domani sera",
    "puoi passarmi il telefono per favore",
    "noi andiamo avanti cosi",
    "ok allora facciamo domani mattina",
    "ok vediamo cosa dice il capo",
    "ok va bene, ci sentiamo poi",
    "ok grazie mille, sei stato gentile",
    "senti poi vuoi che chiami voi o ci pensi tu",
    "questo lo vediamo dopo, adesso ho da fare",
    "ok perfetto, allora a domani",
]

VELOCITA = (-2, 0, 2)

_PS = """
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice('__VOCE__')
$s.Rate = __RATE__
$s.SetOutputToWaveFile('__FILE__')
$s.Speak('__TESTO__')
$s.Dispose()
"""


def _sintetizza(testo: str, rate: int, dove: Path) -> bool:
    if dove.exists():
        return True
    ps = (_PS.replace("__VOCE__", VOCE).replace("__RATE__", str(rate))
             .replace("__FILE__", str(dove)).replace("__TESTO__", testo))
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, timeout=90)
        return r.returncode == 0 and dove.exists()
    except Exception:
        return False


def _leggi(p: Path) -> np.ndarray:
    with wave.open(str(p)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        sr, canali = w.getframerate(), w.getnchannels()
    x = x.astype(np.float32)
    if canali > 1:
        x = x.reshape(-1, canali).mean(axis=1)
    if sr != SR:
        n = int(len(x) * SR / sr)
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    return x / 32768.0


_rng = np.random.default_rng(11)


def _condizioni(x: np.ndarray) -> list[tuple[str, np.ndarray]]:
    """La stessa frase con microfono vicino, lontano, in mezzo al rumore."""
    quiete = np.zeros(int(SR * 0.5), dtype=np.float32)

    def intorno(y: np.ndarray) -> np.ndarray:
        return np.concatenate([quiete, y.astype(np.float32), quiete])

    def fruscio(n: int, s: float) -> np.ndarray:
        return _rng.normal(0, s, n).astype(np.float32)

    return [
        ("vicino",          intorno(x)),
        ("lontano",         intorno(x * 0.18)),
        ("molto lontano",   intorno(x * 0.07)),
        ("con rumore",      intorno(x + fruscio(len(x), 0.01))),
        ("lontano+rumore",  intorno(x * 0.18 + fruscio(len(x), 0.006))),
    ]


def _blocchi(x: np.ndarray) -> list[bytes]:
    y = (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()
    return [y[i:i + BLOCK * 2] for i in range(0, len(y), BLOCK * 2)]


def _catena(blocchi: list[bytes]) -> tuple[bool, str]:
    """La stessa catena di main.py: guadagno, poi riconoscitore."""
    d = WakeWordDetector(SR)
    g = AutoGain()
    t = 0.0
    for b in blocchi:
        t += 0.064
        if d.feed(g.process(b), now=t):
            return True, d.last_text
    return False, d.last_text


def main() -> int:
    dettagli = "--dettagli" in sys.argv

    if not model_present():
        print("Manca il modello vocale. Lancia: python setup_wakeword.py")
        return 1

    print(f"\nModello: {describe_model()}")
    print(f"Coppie accettate: {len(WAKE_PHRASES)} "
          f"(+ {', '.join(WEAK_WORDS)} solo a frase chiusa)\n")

    with tempfile.TemporaryDirectory() as tmp:
        cartella = Path(tmp)
        if not _sintetizza("prova", 0, cartella / "prova.wav"):
            print(f"Serve la voce italiana di Windows ({VOCE}).")
            return 1

        registrazioni: list[tuple[str, np.ndarray, bool]] = []
        for gruppo, frasi, atteso in (("r", RICHIAMI, True),
                                      ("c", CONVERSAZIONE, False)):
            for i, frase in enumerate(frasi):
                for rate in VELOCITA:
                    f = cartella / f"{gruppo}{i}_{rate}.wav"
                    if _sintetizza(frase, rate, f):
                        registrazioni.append((frase, _leggi(f), atteso))

        print(f"{len(registrazioni)} registrazioni x "
              f"{len(_condizioni(registrazioni[0][1]))} condizioni: misuro…\n")

        riconosciuti = totale_richiami = 0
        falsi = totale_frasi = 0
        mancati: Counter[str] = Counter()
        intrusioni: Counter[str] = Counter()
        per_condizione: dict[str, list[int]] = {}

        for frase, x, atteso in registrazioni:
            for cond, y in _condizioni(x):
                sveglio, testo = _catena(_blocchi(y))
                conta = per_condizione.setdefault(cond, [0, 0])
                if atteso:
                    totale_richiami += 1
                    conta[1] += 1
                    if sveglio:
                        riconosciuti += 1
                        conta[0] += 1
                    else:
                        mancati[frase] += 1
                        if dettagli:
                            print(f"   manca  «{frase}» / {cond} → {testo!r}")
                else:
                    totale_frasi += 1
                    if sveglio:
                        falsi += 1
                        intrusioni[frase] += 1
                        if dettagli:
                            print(f"   FALSO  «{frase}» / {cond} → {testo!r}")

    print(f"\n  richiami riconosciuti : {riconosciuti}/{totale_richiami} "
          f"({100 * riconosciuti / max(totale_richiami, 1):.0f}%)")
    print(f"  falsi richiami        : {falsi}/{totale_frasi} "
          f"({100 * falsi / max(totale_frasi, 1):.1f}%)")

    print("\n  per condizione di microfono:")
    for cond, (presi, tot) in per_condizione.items():
        print(f"    {cond:<16} {presi}/{tot}")

    if mancati:
        print("\n  chiamate perse:")
        for frase, n in mancati.most_common():
            print(f"    {n}x  «{frase}»")
    if intrusioni:
        print("\n  si è intromesso in:")
        for frase, n in intrusioni.most_common():
            print(f"    {n}x  «{frase}»")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
