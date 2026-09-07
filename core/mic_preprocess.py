"""
core/mic_preprocess.py
-----------------------
Due accorgimenti sul microfono che cambiano molto quanto V.O.I.D. capisce,
soprattutto sui nomi propri — che non si possono indovinare dal contesto e
o si sentono bene o si sbagliano.

PRE-RULLO
Il microfono comincia ad arrivare a Gemini solo dopo il battito, e il
battito viene confermato ~450 ms dopo essere avvenuto (serve il silenzio
per distinguerlo da un rumore ripetuto). Chi batte e parla subito perdeva
quel mezzo secondo, cioè quasi sempre la prima parola.
Qui si tiene sempre in memoria l'ultimo secondo abbondante di audio, anche
da dormienti, e lo si consegna in blocco appena l'ascolto si apre. Gemini
riceve così la frase dall'inizio, e in più ha il pre-rullo che il suo
rilevatore di voce si aspetta per non tagliare la prima sillaba.

GUADAGNO AUTOMATICO
Un microfono tenuto basso produce una registrazione debole, e su un
segnale debole il riconoscimento sbaglia per primo proprio sui nomi. Il
livello viene misurato sul parlato e riportato in una fascia utile, con un
limitatore morbido che evita di distorcere invece di aiutare.
"""

from __future__ import annotations

from collections import deque

import numpy as np

# Quanto audio tenere da parte prima dell'attivazione.
PREROLL_S = 1.4

# Il transiente del battito non serve a Gemini: si scarta questo tanto di
# audio a partire dall'istante del colpo, e si tiene tutto il resto.
CLAP_SKIP_S = 0.18

# Dove si vuole che arrivino i picchi del parlato, in scala 0..1.
TARGET_PEAK = 0.45

# Oltre questo il rumore di fondo diventerebbe più fastidioso del guadagno.
MAX_GAIN = 8.0

# Sotto questo livello il blocco è silenzio: non deve influenzare la misura.
SPEECH_FLOOR = 0.02


class PreRoll:
    """Anello con l'audio più recente, da consegnare all'apertura."""

    def __init__(self, sample_rate: int = 16000, seconds: float = PREROLL_S,
                 block_samples: int = 1024) -> None:
        durata_blocco = block_samples / sample_rate
        self._max = max(2, int(seconds / durata_blocco))
        self._buf: deque[tuple[float, bytes]] = deque(maxlen=self._max)

    def push(self, pcm: bytes, now: float) -> None:
        self._buf.append((now, pcm))

    def drain_since(self, istante: float) -> list[bytes]:
        """Blocchi registrati da `istante` in poi. Svuota l'anello."""
        fuori = [pcm for t, pcm in self._buf if t >= istante]
        self._buf.clear()
        return fuori

    def clear(self) -> None:
        self._buf.clear()

    def __len__(self) -> int:
        return len(self._buf)


# Su quanti blocchi di parlato si misura il livello. Circa due secondi:
# abbastanza da non inseguire la singola sillaba, abbastanza pochi da
# adattarsi entro la prima frase.
GAIN_WINDOW = 30


class AutoGain:
    """Riporta il parlato a un livello utile, senza distorcerlo.

    Il riferimento è il picco massimo del parlato recente, non una media
    mobile: una media parte da un valore arbitrario e ci mette secondi ad
    arrivare al vero: troppo tardi, la prima frase è già passata.
    """

    def __init__(self, target_peak: float = TARGET_PEAK,
                 max_gain: float = MAX_GAIN,
                 speech_floor: float = SPEECH_FLOOR) -> None:
        self.target_peak = target_peak
        self.max_gain = max_gain
        self.speech_floor = speech_floor
        self._picchi: deque[float] = deque(maxlen=GAIN_WINDOW)
        self.gain = 1.0

    def process(self, pcm: bytes) -> bytes:
        """Applica il guadagno e aggiorna la misura sul parlato."""
        if not pcm:
            return pcm
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        if x.size == 0:
            return pcm

        picco = float(np.abs(x).max())

        # Solo il parlato entra nella misura: contando anche il silenzio il
        # riferimento crollerebbe e il guadagno esploderebbe sul rumore.
        if picco > self.speech_floor:
            self._picchi.append(picco)
            riferimento = max(self._picchi)
            desiderato = float(np.clip(
                self.target_peak / max(riferimento, 1e-4), 1.0, self.max_gain))
            # Salita svelta, discesa più cauta: meglio adattarsi subito a
            # una voce bassa che restare indietro per mezza frase.
            k = 0.45 if desiderato > self.gain else 0.15
            self.gain += (desiderato - self.gain) * k

        if self.gain <= 1.01:
            return pcm

        y = x * self.gain
        # Limitatore sul blocco intero: se il picco sfora, si riscala tutto
        # in proporzione. Comprimere campione per campione deformerebbe
        # l'onda, ed è proprio la distorsione a far sbagliare le parole.
        picco_uscita = float(np.abs(y).max())
        if picco_uscita > 0.95:
            y *= 0.95 / picco_uscita
        return (y * 32767).astype(np.int16).tobytes()

    def reset(self) -> None:
        self._picchi.clear()
        self.gain = 1.0
