"""I due segnali di V.O.I.D.: «ti sento» e «torno a dormire».

PERCHE'
Nel diario, fra il 2026-09-14 e il 2026-10-04, quindici volte in nove
giorni diversi l'utente ha chiamato V.O.I.D. e poi gli ha chiesto «mi
senti?», e ogni volta la risposta era «la sento perfettamente». Il richiamo
era andato a segno, ma l'unico modo di saperlo era guardare l'HUD, e chi
parla da un'altra stanza o non lo guarda chiedeva: un giro di Gemini e un
pezzo di quota per sapere una cosa che V.O.I.D. sa gia'. Adesso, appena
riconosce il nome, suona due note che salgono; quando la finestra d'ascolto
si chiude e torna dormiente, due note che scendono, piu' piano: da li' in
poi serve di nuovo il nome.

COME SUONANO
Due note brevi, una quinta (660 e 990 Hz), con l'attacco morbido e la coda
che si spegne come una campanella, e niente scatti: ogni nota parte e
finisce a zero. In tutto meno di due decimi di secondo, e piano (la voce di
Gemini arriva a fondo scala, questi no): devono dire "ci sono", non
coprire chi sta per parlare.

DA DOVE
Dalla stessa uscita della voce, alla stessa frequenza (main.py, HZ_VOCE):
l'uscita e' gia' aperta, quindi il segnale parte con la sua latenza (85 ms)
e non con quella di un flusso nuovo. Ma un segnale non e' la voce: e' un
`Segnale`, e main.py non lo fa contare come V.O.I.D. che parla (stato,
massa, fine della frase).
"""

from __future__ import annotations

import numpy as np

# Le note, in Hz: una quinta giusta, che si sente come "si'" salendo e
# come "fine" scendendo.
BASSA, ALTA = 660.0, 990.0
NOTA_S = 0.085
ATTACCO_S = 0.004
# Quanto in fretta si spegne la campanella: dopo NOTA_S resta un decimo.
DECADIMENTO_S = 0.037
# Gli ultimi millisecondi vanno a zero di sicuro: niente scatto in coda.
CHIUSURA_S = 0.006
# Il picco, rispetto al fondo scala: -16 dBFS il primo, -20 il secondo.
VOLUME_TI_SENTO = 0.16
VOLUME_A_DORMIRE = 0.10


class Segnale(bytes):
    """Un segnale di V.O.I.D., non la sua voce: PCM a 16 bit, mono.

    Passa dalla coda della voce perche' l'uscita e' una sola, ma chi lo
    suona lo riconosce dal tipo e non lo tratta come parlato.
    """


def _nota(frequenza: float, hz: int, volume: float) -> np.ndarray:
    t = np.arange(int(NOTA_S * hz)) / hz
    inviluppo = np.minimum(t / ATTACCO_S, 1.0) * np.exp(-t / DECADIMENTO_S)
    coda = int(CHIUSURA_S * hz)
    inviluppo[-coda:] *= np.linspace(1.0, 0.0, coda)
    return volume * inviluppo * np.sin(2 * np.pi * frequenza * t)


def _segnale(frequenze: tuple[float, ...], hz: int, volume: float) -> Segnale:
    onda = np.concatenate([_nota(f, hz, volume) for f in frequenze])
    return Segnale((onda * 32767).astype("<i2").tobytes())


def ti_sento(hz: int) -> Segnale:
    """Due note che salgono: il nome e' stato riconosciuto, adesso ascolta."""
    return _segnale((BASSA, ALTA), hz, VOLUME_TI_SENTO)


def a_dormire(hz: int) -> Segnale:
    """Due note che scendono, piu' piano: la finestra d'ascolto si e' chiusa."""
    return _segnale((ALTA, BASSA), hz, VOLUME_A_DORMIRE)
