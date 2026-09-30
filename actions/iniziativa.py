"""Quando V.O.I.D. parla di sua iniziativa, e con che cosa in mano.

Dopo un lungo silenzio dell'utente, a V.O.I.D. sveglio, si manda a Gemini
un messaggio [INIZIATIVA] con l'ora, da quanto l'utente tace e quello che
la memoria sa di lui, e V.O.I.D. gli dice qualcosa di utile in poche
parole (un impegno, un progetto, l'ora tarda). Nessuna regola scritta qui
su *cosa* dire: lo sceglie il modello.

Qui si decide solo *quando*: dopo `SILENZIO_S` di silenzio dell'utente, e
non prima di `PAUSA_S` dall'ultima volta. In pratica succede poco: da
dormiente V.O.I.D. non parla da se' (lo controlla main.py), e la finestra
d'ascolto dura secondi. Serve quando V.O.I.D. e' sempre in ascolto (senza
il modello del richiamo).
"""

from __future__ import annotations

import time
from datetime import datetime

SILENZIO_S = 15 * 60
PAUSA_S = 10 * 60

GIORNI = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
        "settembre", "ottobre", "novembre", "dicembre")


def ora_detta(adesso: datetime) -> str:
    """"mercoledì 30 settembre 2026, 21:40"."""
    return f"{GIORNI[adesso.weekday()]} {adesso.day} {MESI[adesso.month - 1]} {adesso.year}, {adesso:%H:%M}"


class Iniziativa:
    """Il conto del silenzio e dell'ultima volta. Gli orologi sono monotonic."""

    def __init__(self, silenzio_s: float = SILENZIO_S, pausa_s: float = PAUSA_S) -> None:
        self.silenzio_s = silenzio_s
        self.pausa_s = pausa_s
        self._ultima: float | None = None

    def pronta(self, ultimo_parlato: float, adesso: float | None = None) -> bool:
        """L'utente tace da abbastanza, e dall'ultima iniziativa e' passato abbastanza?"""
        ora = time.monotonic() if adesso is None else adesso
        if ora - ultimo_parlato < self.silenzio_s:
            return False
        return self._ultima is None or ora - self._ultima >= self.pausa_s

    def segna(self, adesso: float | None = None) -> None:
        self._ultima = time.monotonic() if adesso is None else adesso

    def messaggio(self, memoria_nel_prompt: str, ultimo_parlato: float,
                  adesso: float | None = None, orologio: datetime | None = None) -> str:
        """Il testo per Gemini. `memoria_nel_prompt` e' la memoria gia' scritta per il prompt."""
        ora = time.monotonic() if adesso is None else adesso
        minuti = max(0, int((ora - ultimo_parlato) // 60))
        return "\n".join([
            "[INIZIATIVA] Messaggio del programma, non dell'utente.",
            f"Adesso: {ora_detta(orologio or datetime.now())}.",
            f"L'utente non parla da {minuti} minuti.",
            "Quello che sai di lui:",
            memoria_nel_prompt.strip() or "(ancora niente)",
            "Digli qualcosa di utile, a proposito o premuroso per questo momento (l'ora, un "
            "impegno, un progetto), in una-tre frasi brevi, nella sua lingua, come chi se ne "
            "accorge da sé. Non leggere l'etichetta e non chiamare strumenti.",
        ])
