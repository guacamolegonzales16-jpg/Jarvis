"""
core/clap_detector.py
----------------------
Riconosce un battito di mani nel flusso del microfono, per usarlo come
gesto di richiamo: V.O.I.D. ascolta solo dopo che l'utente ha battuto.

Come distingue un battito dal resto, senza modelli né librerie esterne.
Un battito ha tre caratteristiche misurabili in pochi microsecondi:

  1. è FORTE rispetto al rumore di fondo del momento (non a una soglia
     fissa, che sarebbe sbagliata in una stanza silenziosa e inutile in
     una rumorosa);
  2. ha un ATTACCO SECCO: il blocco immediatamente precedente era quieto.
     Questo esclude la voce, che sale gradualmente, e i rumori continui;
  3. è a BANDA LARGA, con molta energia acuta. La voce parlata sta quasi
     tutta sotto il chilohertz; un battito no. Si misura col rapporto fra
     l'energia della derivata prima del segnale e quella del segnale:
     è un passa-alto grezzo che costa una sottrazione per campione.

Le soglie qui sotto sono un punto di partenza ragionevole ma dipendono
dal microfono e dalla stanza. `calibrate_clap.py` le misura sul posto e
dice quali valori scrivere.
"""

from __future__ import annotations

import time

import numpy as np

# Un battito deve superare il fondo di questo fattore.
PEAK_OVER_FLOOR = 6.0

# ...e comunque non scendere sotto questo livello assoluto (0..1), per non
# far scattare il rilevamento su fruscii in una stanza silenziosissima.
MIN_PEAK = 0.12

# Rapporto minimo fra energia acuta ed energia totale. La voce parlata sta
# tipicamente sotto 0.20, un battito ben oltre.
MIN_HF_RATIO = 0.30

# Il blocco precedente doveva essere quieto: è questo a rendere l'attacco
# "secco" e a escludere i rumori continui.
QUIET_BEFORE = 3.0

# Due battiti più vicini di così sono lo stesso evento (o l'eco).
REFRACTORY_S = 0.25

# Sopra questo multiplo del fondo si considera che qualcuno stia parlando.
SPEECH_OVER_FLOOR = 2.5


class ClapDetector:
    """Analizza blocchi PCM 16 bit mono e segnala i battiti di mani."""

    def __init__(
        self,
        sample_rate: int = 16000,
        peak_over_floor: float = PEAK_OVER_FLOOR,
        min_peak: float = MIN_PEAK,
        min_hf_ratio: float = MIN_HF_RATIO,
        quiet_before: float = QUIET_BEFORE,
        refractory_s: float = REFRACTORY_S,
        claps_required: int = 1,
        multi_window_s: float = 0.8,
    ) -> None:
        self.sample_rate = sample_rate
        self.peak_over_floor = peak_over_floor
        self.min_peak = min_peak
        self.min_hf_ratio = min_hf_ratio
        self.quiet_before = quiet_before
        self.refractory_s = refractory_s
        # 1 = un battito basta. 2 = doppio battito, molto più difficile da
        # innescare per sbaglio (porta che sbatte, tastiera, tosse).
        self.claps_required = max(1, claps_required)
        self.multi_window_s = multi_window_s

        self._floor = 0.01          # media mobile del rumore di fondo
        self._prev_rms = 0.0
        self._last_clap = 0.0
        self._recent: list[float] = []

        # Ultime misure, utili per la calibrazione e per capire i mancati
        # riconoscimenti senza dover strumentare il chiamante.
        self.last_peak = 0.0
        self.last_rms = 0.0
        self.last_hf_ratio = 0.0
        self.noise_floor = self._floor

    # ------------------------------------------------------------------

    def feed(self, pcm: bytes, now: float | None = None) -> bool:
        """True se questo blocco contiene un battito (o l'ultimo di una serie).

        Va chiamata su ogni blocco del microfono, anche quando V.O.I.D. è
        dormiente: è proprio lì che serve.
        """
        if not pcm:
            return False

        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        if x.size < 8:
            return False

        peak = float(np.abs(x).max())
        rms = float(np.sqrt(np.mean(x * x)))
        mean_abs = float(np.mean(np.abs(x))) + 1e-9
        hf = float(np.mean(np.abs(np.diff(x))))
        hf_ratio = hf / mean_abs

        self.last_peak, self.last_rms, self.last_hf_ratio = peak, rms, hf_ratio

        prev_rms = self._prev_rms
        self._prev_rms = rms

        floor = self._floor
        self.noise_floor = floor

        now = time.monotonic() if now is None else now

        forte = peak > max(self.min_peak, floor * self.peak_over_floor)
        secco = prev_rms < max(floor * self.quiet_before, 1e-4)
        acuto = hf_ratio > self.min_hf_ratio

        colpo = forte and secco and acuto

        # Il fondo si aggiorna solo sui blocchi tranquilli: includere i
        # battiti lo alzerebbe, rendendo sordo il rilevatore proprio dopo
        # essere stato usato.
        if not colpo and rms < floor * 4.0:
            self._floor = floor * 0.97 + rms * 0.03
            self.noise_floor = self._floor

        if not colpo:
            return False
        if now - self._last_clap < self.refractory_s:
            return False

        self._last_clap = now

        if self.claps_required == 1:
            return True

        # Conteggio per il doppio battito: si tengono solo i colpi recenti.
        self._recent = [t for t in self._recent if now - t <= self.multi_window_s]
        self._recent.append(now)
        if len(self._recent) >= self.claps_required:
            self._recent.clear()
            return True
        return False

    # ------------------------------------------------------------------

    def is_speech(self) -> bool:
        """True se l'ultimo blocco somigliava a parlato, non a silenzio.

        Serve a tenere aperta la finestra d'ascolto mentre l'utente parla,
        invece di chiuderla a metà frase.
        """
        return self.last_rms > max(self._floor * SPEECH_OVER_FLOOR, 0.006)

    def reset(self) -> None:
        self._prev_rms = 0.0
        self._recent.clear()
