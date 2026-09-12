"""
core/ascolto_continuo.py
-------------------------
Interrompere V.O.I.D. parlandogli sopra, senza che si interrompa da solo.

IL PROBLEMA
A microfono sempre aperto, mentre V.O.I.D. parla il microfono sente
V.O.I.D.: se si desse quell'audio a Gemini, il suo rilevatore di voce
sentirebbe qualcuno parlare e taglierebbe la frase a meta'. L'assistente
si interromperebbe da solo, ogni volta, dopo mezza parola. Con le cuffie
il problema non esiste; con gli altoparlanti e' garantito.

LA SOLUZIONE, E PERCHE' QUESTA
Non si manda niente a Gemini finche' non si e' ragionevolmente sicuri che
stia parlando una persona. La sicurezza si costruisce cosi': si sa
esattamente quanto forte sta suonando l'altoparlante (l'inviluppo
dell'audio in uscita lo calcola gia' _send_voice_envelope), e si misura
quanto forte sente il microfono. Il rapporto fra i due e' l'accoppiamento
della stanza: quanto dell'altoparlante torna dentro al microfono. Non si
puo' sapere in anticipo — dipende dal volume, dalla distanza, dal fatto
che siano casse o cuffie — quindi si impara, e si impara solo quando si
crede di sentire eco, mai mentre si sta per dichiarare un'interruzione:
altrimenti la voce dell'utente diventerebbe il nuovo metro dell'eco e la
volta dopo non basterebbe piu' urlare.

Serve un colpo solo? No: una porta che sbatte supera qualunque soglia.
Serve che il livello resti alto per qualche decimo di secondo — meno di
quanto duri una sillaba non conta come volerlo interrompere.

E i primi decimi di secondo di una risposta sono protetti: quando la
frase e' appena cominciata l'eco non e' ancora misurata, ed e' proprio
l'istante in cui una falsa interruzione fa piu' danno.

Qui non c'e' niente di Qt ne' di audio: entrano numeri, esce un
booleano. Per questo si puo' provare (test_modalita_umana.py).
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

# Sotto questo livello RMS (scala 0..1) non c'e' voce che tenga: e' il
# rumore di fondo di una stanza silenziosa con il microfono aperto.
SOGLIA_MINIMA = 0.015

# Quanto il microfono deve superare l'eco atteso perche' si creda a una
# voce vera. Due volte e mezzo: l'eco di un altoparlante a volume normale
# arriva molto piu' basso di chi parla vicino al microfono.
MARGINE_ECO = 2.5

# Per quanti blocchi di fila. A 512 campioni su 16 kHz un blocco e' 32 ms,
# quindi sette sono circa 220 ms: una sillaba intera, non un tonfo.
BLOCCHI_NECESSARI = 7

# All'inizio di una risposta non si interrompe: l'eco non e' ancora
# misurata su questa frase, e tagliare la prima parola e' il modo piu'
# sicuro di rendere la modalita' inusabile.
RITARDO_INIZIALE_S = 0.35

# Ogni quanto si dimezza il livello d'uscita ricordato. L'audio parte
# dalla scheda con un po' di ritardo e torna dal microfono ancora dopo:
# tenerne memoria per qualche decimo copre lo sfasamento senza rendere
# sordo il rilevatore durante le pause fra le parole.
MEZZA_VITA_USCITA_S = 0.25

# L'accoppiamento si alza piano e non oltre un tetto: se lo si lasciasse
# correre, un microfono attaccato alla cassa renderebbe impossibile
# qualunque interruzione.
SALITA_ACCOPPIAMENTO = 0.08

# Dentro il ritardo di grazia si alza molto piu' in fretta. Li' non e'
# una difesa, e' una misura: quello che il microfono sente nei primi
# decimi di una risposta e' l'eco della risposta, perche' l'interruzione
# in quei decimi non e' ammessa comunque. Senza questa fretta la
# sentinella parte da zero, prende la prima eco per una voce e
# interrompe V.O.I.D. a ogni singola frase — il difetto che questa
# classe esiste per evitare.
SALITA_IN_GRAZIA = 0.35

ACCOPPIAMENTO_MASSIMO = 2.0


def rms(pcm: bytes) -> float:
    """Livello medio del blocco, in scala 0..1. Vuoto vale zero."""
    if not pcm:
        return 0.0
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    if x.size == 0:
        return 0.0
    return float(np.sqrt((x * x).mean()))


class SentinellaVoce:
    """Guarda il microfono mentre V.O.I.D. parla e dice quando smettere.

    Uso previsto, dal thread audio:
        s.inizio_risposta(t)      quando V.O.I.D. comincia a parlare
        s.uscita(livelli)         a ogni blocco mandato all'altoparlante
        s.blocco(rms, t)          a ogni blocco arrivato dal microfono
        s.fine_risposta()         quando ha finito
    """

    def __init__(self, soglia_minima: float = SOGLIA_MINIMA,
                 margine: float = MARGINE_ECO,
                 blocchi: int = BLOCCHI_NECESSARI,
                 ritardo_s: float = RITARDO_INIZIALE_S) -> None:
        self.soglia_minima = soglia_minima
        self.margine = margine
        self.blocchi = blocchi
        self.ritardo_s = ritardo_s

        # Quanto dell'altoparlante torna nel microfono. Si impara durante
        # l'uso e resta valido per tutta la modalita': e' una proprieta'
        # della stanza, non della singola frase.
        self.accoppiamento = 0.0

        self._uscita = 0.0        # livello dell'ultimo audio riprodotto
        self._uscita_t = 0.0      # quando e' stato misurato
        self._consecutivi = 0
        self._inizio = 0.0
        self._attiva = False

    # ── ciclo della risposta ──────────────────────────────────────────

    def inizio_risposta(self, adesso: float) -> None:
        """V.O.I.D. ha cominciato a parlare: da qui parte il ritardo."""
        if self._attiva:
            return                # la risposta era gia' in corso
        self._attiva = True
        self._inizio = adesso
        self._consecutivi = 0

    def fine_risposta(self) -> None:
        """Ha finito: da adesso il microfono vale come sempre."""
        self._attiva = False
        self._consecutivi = 0
        self._uscita = 0.0

    def azzera(self) -> None:
        """Dimentica anche l'accoppiamento: si entra in una stanza nuova."""
        self.fine_risposta()
        self.accoppiamento = 0.0

    # ── misure ────────────────────────────────────────────────────────

    def uscita(self, livelli: Sequence[float], adesso: float) -> None:
        """Livello dell'audio che sta andando all'altoparlante."""
        if not livelli:
            return
        picco = max(livelli)
        # Si tiene il piu' alto fra quello nuovo e quello che resta del
        # vecchio: durante una sillaba il livello sale e scende in fretta,
        # e l'eco che torna e' quella del picco, non dell'ultimo campione.
        self._uscita = max(picco, self._uscita_ora(adesso))
        self._uscita_t = adesso

    def _uscita_ora(self, adesso: float) -> float:
        """Il livello d'uscita ricordato, sbiadito dal tempo passato."""
        if self._uscita <= 0.0:
            return 0.0
        passato = max(0.0, adesso - self._uscita_t)
        return self._uscita * 0.5 ** (passato / MEZZA_VITA_USCITA_S)

    def soglia(self, adesso: float) -> float:
        """Quanto deve fare il microfono, adesso, per essere creduto."""
        atteso = self.accoppiamento * self._uscita_ora(adesso)
        return max(self.soglia_minima, atteso * self.margine)

    # ── la decisione ──────────────────────────────────────────────────

    def blocco(self, livello: float, adesso: float) -> bool:
        """True se sta parlando una persona e V.O.I.D. deve fermarsi."""
        if not self._attiva:
            return False

        in_grazia = adesso - self._inizio < self.ritardo_s
        soglia = self.soglia(adesso)

        # Si impara quando si crede di sentire eco, e sempre dentro il
        # ritardo di grazia: sopra la soglia e fuori dalla grazia, no,
        # altrimenti sarebbe la voce dell'utente a fare da metro e la
        # volta dopo non basterebbe piu' nemmeno urlare.
        if in_grazia or livello <= soglia:
            uscita = self._uscita_ora(adesso)
            if uscita > 1e-4:
                osservato = livello / uscita
                if osservato > self.accoppiamento:
                    salita = SALITA_IN_GRAZIA if in_grazia else SALITA_ACCOPPIAMENTO
                    self.accoppiamento = min(
                        ACCOPPIAMENTO_MASSIMO,
                        self.accoppiamento
                        + (osservato - self.accoppiamento) * salita,
                    )

        if livello <= soglia:
            self._consecutivi = 0
            return False

        if in_grazia:
            # Troppo presto: non si conta nemmeno, cosi' un rumore
            # sull'attacco della frase non si accumula verso la soglia.
            return False

        self._consecutivi += 1
        if self._consecutivi < self.blocchi:
            return False
        self._consecutivi = 0
        return True
