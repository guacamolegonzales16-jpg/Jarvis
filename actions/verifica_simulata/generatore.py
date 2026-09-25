"""
actions/verifica_simulata/generatore.py
---------------------------------------
Quali esercizi mettere in una verifica, e in che ordine.

DIFFICOLTA' CRESCENTE
Ogni template ha una base, da 1 (primo esercizio) a 5 (ultimo); i numeri
scelti e il livello la spostano un po' (modelli.costruisci). Il livello
decide la fascia di basi da cui si pesca — facile da 1 a 3, medio da 2 a 4,
difficile da 3 a 5 — e dentro la fascia si prendono basi distribuite dalla
piu' bassa alla piu' alta. Alla fine gli esercizi si ordinano per
difficolta': il primo e' il piu' facile.

GLI ERRORI DA RIPASSARE
Se lo studente ha errori registrati nella scheda, almeno la meta' degli
esercizi (arrotondata per eccesso) viene da template che allenano quei tipi
di errore, cominciando dal piu' frequente. Si cercano prima nell'argomento
chiesto; se li' non ci sono, si prendono dall'argomento dove l'errore si
allena — la regola e' "meta' sugli errori", non "meta' se capita".
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from collections.abc import Callable
from typing import Any

from actions.verifica_simulata.modelli import CATALOGO, LIVELLI, Bozza, Modello, bozza_da

MINIMO, MASSIMO = 6, 8
# Quante volte si rigenera un esercizio che non passa il controllo.
TENTATIVI = 3
# (modello, livello, seme) → {"ok", "motivo", "bozza"}: costruisce un esercizio e lo controlla.
# Di serie lavoratore.prova_nel_lavoratore; nei test anche controllo.prova_modello.
Prova = Callable[[str, str, int], dict[str, Any]]
_NUMERO = {"facile": 6, "medio": 7, "difficile": 8}
_FASCIA = {"facile": (1.0, 3.0), "medio": (2.0, 4.0), "difficile": (3.0, 5.0)}


@dataclass
class Verifica:
    argomenti: list[str]
    livello: str
    seme: int
    esercizi: list[Bozza] = field(default_factory=list)
    scartati: list[str] = field(default_factory=list)     # posti rimasti vuoti, e perché
    ripasso: list[str] = field(default_factory=list)      # i tipi di errore allenati dalla quota


def numero_esercizi(livello: str, chiesti: int | None = None) -> int:
    if chiesti is None:
        return _NUMERO.get(livello, 7)
    return max(MINIMO, min(MASSIMO, int(chiesti)))


def _nella_fascia(m: Modello, livello: str) -> bool:
    # Verso il basso si allarga di piu': un esercizio facile in apertura sta
    # bene anche in una verifica difficile, uno difficile in una facile no.
    basso, alto = _FASCIA[livello]
    return basso - 1.0 <= m.base <= alto + 0.5


def _piu_vicino(candidati: list[Modello], obiettivo: float, usati: dict[str, int], caso: random.Random) -> Modello:
    # Chi e' gia' stato scelto pesa di piu': a parita' di base, esercizi di tipi diversi.
    return min(candidati, key=lambda m: (abs(m.base - obiettivo) + 0.8 * usati.get(m.id, 0), caso.random()))


def scegli_modelli(argomenti: list[str], livello: str, n: int, errori: list[str],
                   caso: random.Random) -> tuple[list[Modello], list[str]]:
    """(i template da usare, i tipi di errore che la quota allena)."""
    nell_argomento = [m for m in CATALOGO.values() if m.argomento in argomenti]
    if not nell_argomento:
        raise ValueError(f"nessun template per {argomenti}")
    idonei = [m for m in nell_argomento if _nella_fascia(m, livello)] or nell_argomento
    usati: dict[str, int] = {}
    scelti: list[Modello] = []
    allenati: list[str] = []

    quota = math.ceil(n / 2) if errori else 0
    giro = 0
    while len(scelti) < quota and giro < quota * max(1, len(errori)) + len(errori):
        errore = errori[giro % len(errori)]
        giro += 1
        candidati = ([m for m in idonei if errore in m.tipi_errore]
                     or [m for m in nell_argomento if errore in m.tipi_errore]
                     or [m for m in CATALOGO.values() if errore in m.tipi_errore and _nella_fascia(m, livello)]
                     or [m for m in CATALOGO.values() if errore in m.tipi_errore])
        if not candidati:
            continue
        basso, alto = _FASCIA[livello]
        scelto = _piu_vicino(candidati, basso + (alto - basso) * len(scelti) / max(1, n - 1), usati, caso)
        usati[scelto.id] = usati.get(scelto.id, 0) + 1
        scelti.append(scelto)
        if errore not in allenati:
            allenati.append(errore)

    basso, alto = _FASCIA[livello]
    resto = n - len(scelti)
    for i in range(resto):
        obiettivo = basso + (alto - basso) * (i / (resto - 1) if resto > 1 else 0.5)
        scelto = _piu_vicino(idonei, obiettivo, usati, caso)
        usati[scelto.id] = usati.get(scelto.id, 0) + 1
        scelti.append(scelto)
    return scelti, allenati


def genera_verificato(modello: Modello, livello: str, caso: random.Random, prova: Prova,
                      tentativi: int = TENTATIVI) -> tuple[Bozza | None, list[str]]:
    """Fino a `tentativi` esercizi dallo stesso template: il primo che passa il controllo, o i motivi."""
    motivi: list[str] = []
    for _ in range(tentativi):
        r = prova(modello.id, livello, caso.randrange(2 ** 31))
        if r.get("ok") and r.get("bozza"):
            return bozza_da(r["bozza"]), motivi
        motivi.append(str(r.get("motivo") or "controllo non riuscito"))
    return None, motivi


def prepara_verifica(argomenti: list[str], livello: str = "medio", numero: int | None = None,
                     seme: int | None = None, errori: list[str] | None = None,
                     prova: Prova | None = None) -> Verifica:
    """Sceglie, genera e controlla gli esercizi. `prova`: di serie, il processo a parte."""
    if prova is None:
        from actions.verifica_simulata.lavoratore import prova_nel_lavoratore
        prova = prova_nel_lavoratore
    livello = livello if livello in LIVELLI else "medio"
    seme = random.SystemRandom().randrange(10 ** 6) if seme is None else seme
    caso = random.Random(seme)
    n = numero_esercizi(livello, numero)
    modelli, allenati = scegli_modelli(argomenti, livello, n, list(errori or []), caso)
    verifica = Verifica(list(argomenti), livello, seme, ripasso=allenati)
    for m in modelli:
        bozza, motivi = genera_verificato(m, livello, caso, prova)
        if bozza is None:
            print(f"[Verifica] {m.id}: scartato dopo {len(motivi)} tentativi — " + " | ".join(motivi)[:500])
            verifica.scartati.append(f"un esercizio di tipo «{m.id.replace('_', ' ')}»: {motivi[-1] if motivi else ''}")
            continue
        verifica.esercizi.append(bozza)
    verifica.esercizi.sort(key=lambda b: b.difficolta)
    return verifica
