"""
core/clap_detector.py
----------------------
Riconosce un battito di mani nel flusso del microfono, per usarlo come
gesto di richiamo: V.O.I.D. ascolta solo dopo che l'utente ha battuto.

Come distingue un battito dal resto, senza modelli né librerie esterne.
Un battito ha cinque caratteristiche misurabili, tutte a costo trascurabile:

  1. è FORTE rispetto al rumore di fondo del momento (non a una soglia
     fissa, che sarebbe sbagliata in una stanza silenziosa e inutile in
     una rumorosa);
  2. ha un ATTACCO SECCO: il blocco immediatamente precedente era quieto.
     Questo esclude la voce, che sale gradualmente, e i rumori continui;
  3. è a BANDA LARGA, con molta energia acuta. La voce parlata sta quasi
     tutta sotto il chilohertz; un battito no. Si misura col rapporto fra
     l'energia della derivata prima del segnale e quella del segnale:
     è un passa-alto grezzo che costa una sottrazione per campione;
  4. DECADE SUBITO: il blocco successivo all'impulso è già molto più
     basso. Una tastiera, un oggetto che rotola, delle posate producono
     impulsi altrettanto secchi e acuti, ma non si spengono così;
  5. è ISOLATO. I rumori che fanno scattare per sbaglio un rilevatore
     sono quasi sempre ripetuti in fretta: digitare, tamburellare con le
     dita, rovistare. Al PRIMO impulso i due casi sono indistinguibili,
     quindi non si decide sul momento: si aspetta che torni il silenzio e
     si conta quanti impulsi sono arrivati. Uno o due sono un richiamo,
     tre o più sono rumore, e dopo un rumore si resta sordi un momento
     perché non basti insistere per farcela.
     Costa ISOLATION_S di ritardo prima di aprire l'ascolto: impercettibile,
     visto che dopo aver battuto si parla comunque.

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

# Un battito si spegne in una manciata di millisecondi: il blocco dopo
# l'impulso deve essere gia' molto piu' basso. Una tastiera, un oggetto
# che rotola, un applauso continuato non decadono cosi'.
DECAY_RATIO = 0.35

# Quanti impulsi isolati valgono ancora come richiamo. Oltre questo
# numero e' un rumore ripetuto (digitare, tamburellare, rovistare).
BURST_MAX = 2

# Dopo aver riconosciuto un rumore ripetuto si resta sordi per un po',
# altrimenti basta continuare a fare rumore per far scattare comunque.
BURST_LOCKOUT_S = 2.0

# Quanto silenzio serve dopo l'ultimo impulso per dire che era isolato.
# Piu' lungo del divario fra due battiti volontari (200-350 ms), cosi' un
# doppio battito viene contato come un unico richiamo e non come raffica.
ISOLATION_S = 0.45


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
        decay_ratio: float = DECAY_RATIO,
        burst_max: int = BURST_MAX,
        claps_required: int = 1,
    ) -> None:
        self.sample_rate = sample_rate
        self.peak_over_floor = peak_over_floor
        self.min_peak = min_peak
        self.min_hf_ratio = min_hf_ratio
        self.quiet_before = quiet_before
        self.refractory_s = refractory_s
        self.decay_ratio = decay_ratio
        self.burst_max = burst_max
        # 1 = un battito basta. 2 = doppio battito, molto più difficile da
        # innescare per sbaglio (porta che sbatte, tastiera, tosse).
        self.claps_required = max(1, claps_required)

        self._floor = 0.01          # media mobile del rumore di fondo
        self._prev_rms = 0.0
        self._last_clap = 0.0
        self.last_clap_at = 0.0     # istante dell'ultimo battito accettato

        # Un impulso non viene accettato subito: si aspetta il blocco dopo
        # per vedere se e' davvero decaduto. Qui si tiene quello in attesa.
        self._pending: tuple[float, float] | None = None   # (rms, istante)
        self._impulsi: list[float] = []      # istanti degli impulsi recenti
        self._sordo_fino = 0.0               # blocco dopo un rumore ripetuto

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

        impulso = forte and secco and acuto

        # Il fondo si aggiorna solo sui blocchi tranquilli: includere i
        # battiti lo alzerebbe, rendendo sordo il rilevatore proprio dopo
        # essere stato usato.
        if not impulso and rms < floor * 4.0:
            self._floor = floor * 0.97 + rms * 0.03
            self.noise_floor = self._floor

        # ── conferma del decadimento ─────────────────────────────────
        # Un impulso vale come battito solo se il blocco SUCCESSIVO e'
        # gia' molto piu' basso. E' questo a separare un colpo secco da
        # una tastiera o da un oggetto che rotola: quelli continuano.
        now_colpo: float | None = None
        if self._pending is not None:
            picco_rms, quando = self._pending
            self._pending = None
            if rms <= picco_rms * self.decay_ratio:
                now_colpo = quando
            # se non e' decaduto, l'impulso viene semplicemente scartato

        if impulso:
            # Si mette in attesa: la conferma arriva col blocco dopo.
            self._pending = (rms, now)

        # ── attesa dell'isolamento ───────────────────────────────────
        # Qui sta la differenza fra un battito e un rumore ripetuto, e non
        # si puo' decidere sul momento: al primo impulso i due casi sono
        # identici. Si aspetta che torni il silenzio e si conta quanti
        # impulsi sono arrivati. Uno o due, isolati, sono un richiamo;
        # tre o piu' sono qualcuno che digita, tamburella o rovista.
        #
        # Il prezzo e' ISOLATION_S di ritardo prima di aprire l'ascolto:
        # impercettibile, visto che dopo il battito si parla comunque.
        if now < self._sordo_fino:
            self._impulsi.clear()
            return False

        if now_colpo is not None:
            if now_colpo - self._last_clap >= self.refractory_s:
                self._impulsi.append(now_colpo)
            return False        # mai una risposta immediata: si aspetta

        if not self._impulsi:
            return False
        if now - self._impulsi[-1] < ISOLATION_S:
            return False        # potrebbe ancora arrivarne un altro

        quanti = len(self._impulsi)
        ultimo = self._impulsi[-1]
        self._impulsi.clear()

        if quanti > self.burst_max:
            # Raffica: non era un richiamo. Si resta sordi un momento,
            # altrimenti basta continuare a far rumore per farcela.
            self._sordo_fino = now + BURST_LOCKOUT_S
            return False

        if quanti >= self.claps_required:
            self._last_clap = ultimo
            # Istante reale del colpo, non quello della conferma: serve a
            # recuperare dal pre-rullo tutto ciò che è stato detto nel
            # frattempo, invece di buttarlo.
            self.last_clap_at = ultimo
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
        self._impulsi.clear()
        self._pending = None
        self._sordo_fino = 0.0
