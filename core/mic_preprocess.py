"""
core/mic_preprocess.py
-----------------------
Due accorgimenti sul microfono che cambiano molto quanto V.O.I.D. capisce,
soprattutto sui nomi propri — che non si possono indovinare dal contesto e
o si sentono bene o si sbagliano.

PRE-RULLO
Il microfono comincia ad arrivare a Gemini solo dopo il richiamo, ma il
richiamo si riconosce a parola finita: chi dice "ok void" e prosegue senza
fermarsi perdeva le parole subito successive.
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

# DA DOVE COMINCIA IL COMANDO
# Il riconoscitore si accorge del richiamo in ritardo rispetto a quando
# "void" e' finito: misurato su 68 richiami del banco, fra 80 e 336 ms
# (mediana 216). Prima si consegnava l'audio da 150 ms DOPO quell'istante,
# e chi dice il comando senza fermarsi ne perdeva sempre l'inizio: sulle
# stesse frasi mandate a Gemini, la prima parola arrivava giusta 1 volta
# su 16 ("a domani a Pontedera", "dammi di chiamare Alberto").
#
# Adesso si recupera da prima: ANTICIPO_RICHIAMO_S copre il 90% dei
# ritardi misurati, e nel resto si perdono al piu' 6 ms. Prima parola
# giusta: 13 su 16 (python bench_trascrizione.py --richiamo).
ANTICIPO_RICHIAMO_S = 0.33

# Recuperare da prima pero' consegna anche la coda di "void", e chi chiama
# e poi aspetta manderebbe a Gemini un frammento ("ind", sentito davvero)
# a cui rispondere. Quindi si aspetta ancora un momento dopo il richiamo,
# per vedere se fra "void" e il comando c'e' stata una pausa: se c'e', si
# parte da dopo la pausa e il frammento resta fuori.
ATTESA_DOPO_RICHIAMO_S = 0.20

# Cos'e' una pausa: sei blocchi di fila (circa 190 ms) di silenzio. Tre
# non bastavano, misurato: la doppia "tt" di "metti" fa da sola un buco di
# 100 ms, e la "sp" di "apri Spotify" ha cosi' poca energia da sembrare
# silenzio per quattro blocchi — scambiata per pausa, tagliava "apri".
# Nessuna consonante arriva a 190 ms; chi chiama e aspetta si ferma di piu'.
PAUSA_BLOCCHI = 6

# Silenzio vuol dire sotto l'8% della voce appena sentita, oppure non
# oltre una volta e mezza il rumore di fondo. La seconda serve col rumore:
# li' il guadagno automatico alza anche il fondo, e misurato il silenzio
# arrivava a meta' del picco della voce — nessuna soglia sul solo picco
# lo separa.
PAUSA_RAPPORTO = 0.08
PAUSA_SUL_FONDO = 1.6

# Il fondo pero' vale solo se e' davvero sotto la voce. Se il pre-rullo e'
# tutto parlato (chi dice "ok void" in mezzo a una frase, senza fermarsi
# prima) il "fondo" misurato e' la voce stessa: la soglia salirebbe sopra
# ogni blocco, tutto sembrerebbe silenzio, e il comando verrebbe tagliato
# via intero — l'ha trovato il test, non l'uso. Con questo tetto la soglia
# non supera mai un terzo abbondante della voce. Il prezzo: in una stanza
# molto rumorosa, dove il silenzio arriva a meta' della voce, la pausa non
# si riconosce e parte la coda di "void" come prima. Fra tagliare un
# comando e lasciar passare un frammento, si sceglie il frammento.
PAUSA_TETTO = 0.35

# La pausa conta solo se comincia prima di questo tanto dopo il
# richiamo: una pausa piu' tardi e' dentro il comando, e tagliare li'
# butterebbe via proprio le prime parole.
PAUSA_ENTRO_S = 0.10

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
        return [pcm for _, pcm in self.drain_con_tempi(istante)]

    def drain_con_tempi(self, istante: float) -> list[tuple[float, bytes]]:
        """Come drain_since, ma ogni blocco con il suo istante.

        Si svuota un blocco per volta e non con clear(): chi scrive (il
        thread del microfono) e chi svuota possono non essere lo stesso
        thread, e un blocco arrivato fra la lettura e clear() sparirebbe
        senza che nessuno l'abbia consegnato.
        """
        fuori: list[tuple[float, bytes]] = []
        buf = self._buf
        while buf:
            t, pcm = buf.popleft()
            if t >= istante:
                fuori.append((t, pcm))
        return fuori

    def clear(self) -> None:
        self._buf.clear()

    def __len__(self) -> int:
        return len(self._buf)


def _rms(pcm: bytes) -> float:
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    return float(np.sqrt((x * x).mean())) if x.size else 0.0


def inizio_comando(blocchi: list[tuple[float, bytes]], richiamo_at: float) -> int:
    """Da quale blocco comincia l'audio da mandare a Gemini.

    `blocchi` e' tutto il pre-rullo svuotato, ognuno con l'istante in cui
    e' arrivato, fino a ATTESA_DOPO_RICHIAMO_S dopo il richiamo. Si
    consegna da ANTICIPO_RICHIAMO_S prima del richiamo; ma se li' in testa
    c'e' una pausa vera (vedi PAUSA_*) si parte da dopo la pausa, perche'
    prima c'era solo la coda di "void". Se non c'e', chi ha chiamato ha
    proseguito senza fermarsi e si manda tutto: in testa c'e' un pezzo di
    "void", ma attaccato al comando e non da solo, e a Gemini non da'
    fastidio (verificato con bench_trascrizione.py --richiamo).

    Il blocchi prima della finestra non si consegnano, ma servono: sono il
    modo di sapere quanto e' rumorosa la stanza.
    """
    if not blocchi:
        return 0
    livelli = [_rms(pcm) for _, pcm in blocchi]
    da = next((i for i, (t, _) in enumerate(blocchi)
               if t >= richiamo_at - ANTICIPO_RICHIAMO_S), len(blocchi))
    finestra = livelli[da:]
    if not finestra:
        return da
    voce = max(finestra)
    if voce <= 0.0:
        return len(blocchi)                      # solo silenzio: niente da mandare
    # Il fondo e' il livello dei blocchi piu' quieti di tutto il pre-rullo:
    # un decimo, non il minimo, che un blocco di silenzio digitale basta
    # a portare a zero.
    fondo = float(np.percentile(livelli, 10))
    soglia = voce * PAUSA_RAPPORTO
    if fondo * PAUSA_SUL_FONDO <= voce * PAUSA_TETTO:
        soglia = max(soglia, fondo * PAUSA_SUL_FONDO)
    di_fila = 0
    for i in range(da, len(blocchi)):
        if livelli[i] < soglia:
            di_fila += 1
            inizio_pausa = blocchi[i - di_fila + 1][0]
            if di_fila >= PAUSA_BLOCCHI and inizio_pausa <= richiamo_at + PAUSA_ENTRO_S:
                # Si continua a scorrere finche' la pausa dura: si parte
                # dal primo blocco con di nuovo voce.
                j = i + 1
                while j < len(blocchi) and livelli[j] < soglia:
                    j += 1
                return j
        else:
            di_fila = 0
    return da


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
