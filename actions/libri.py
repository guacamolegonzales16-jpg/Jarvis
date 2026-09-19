"""
actions/libri.py
-----------------
Quale libro aprire: dall'elenco in config/libri.json, non a intuito.

IL GUASTO
Prima V.O.I.D. chiedeva al modello, sulla fotografia della libreria, di
cliccare "il libro il cui titolo corrisponde alla materia". Nella
libreria di laZ Ebook ci sono DUE libri di matematica (Matematica
multimediale.blu, Volume 1 e Volume 2): visto il 2026-09-19, chiesta la
pagina 1131, il modello ha aperto il Volume 1, che finisce a pagina 619.
Un libro sbagliato non e' un errore che si vede: e' un compito diverso.

COME SI SCEGLIE ADESSO
1. Corrispondenza esatta sui nomi del libro (alias, titolo, id), dopo
   aver tolto maiuscole, accenti e punteggiatura. Un nome che vale per
   due libri si restringe con le pagine della consegna, se i libri
   dicono quali pagine hanno; altrimenti si chiede.
2. Solo se nessun nome coincide, la somiglianza. Punteggio basso o due
   candidati vicini: si chiede a voce, non si tira a indovinare.
   Nessun candidato: si dice che quel libro non c'e'.
La scelta produce il titolo ESATTO, e nella libreria si clicca il
pulsante sotto quel titolo (actions/lettore_libri.py): il modello legge
i titoli, la decisione la prende il codice.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

PERCORSO = Path(__file__).resolve().parent.parent / "config" / "libri.json"

# Sopra questo la somiglianza basta per scegliere da sola; sotto si chiede.
SOGLIA_SICURA = 0.85
# Sotto questo non e' nemmeno un candidato: il libro non c'e'.
SOGLIA_CANDIDATO = 0.7
# Due candidati piu' vicini di cosi' sono indistinguibili: si chiede.
DISTACCO_MINIMO = 0.1


class LibriError(RuntimeError):
    """libri.json illeggibile: un messaggio gia' comprensibile all'utente."""


@dataclass(frozen=True)
class Libro:
    id: str
    titolo: str
    sottotitolo: str = ""
    materia: str = ""
    app: str = "laz"
    alias: tuple[str, ...] = ()
    pagine: tuple[int, int] | None = None
    isbn: str = ""

    @property
    def nome(self) -> str:
        """Come lo si dice all'utente: titolo e, se c'e', il volume."""
        return f"{self.titolo} — {self.sottotitolo}" if self.sottotitolo else self.titolo

    def nomi(self) -> set[str]:
        """Tutti i modi esatti di chiamarlo, normalizzati."""
        return {n for n in (normalizza(x) for x in (*self.alias, self.id.replace("_", " "), self.titolo,
                                                     f"{self.titolo} {self.sottotitolo}")) if n}

    def ha_pagina(self, pagina: int) -> bool | None:
        """Vero/falso se il libro dice quali pagine ha; None se non lo dice."""
        if self.pagine is None:
            return None
        return self.pagine[0] <= pagina <= self.pagine[1]


@dataclass
class Scelta:
    """Il libro scelto, oppure la domanda da fare, oppure l'errore da dire.

    Tutti vuoti: libri.json non c'e' e si fa come prima (per materia).
    """
    libro: Libro | None = None
    domanda: str = ""
    errore: str = ""
    candidati: list[Libro] = field(default_factory=list)


def normalizza(testo: Any) -> str:
    """"Matematica.blu — Volume 2!" → "matematica blu volume 2"."""
    t = unicodedata.normalize("NFKD", str(testo or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _libro(grezzo: dict[str, Any]) -> Libro:
    pagine = grezzo.get("pagine")
    intervallo = None
    if isinstance(pagine, list) and len(pagine) == 2 and all(isinstance(p, int) for p in pagine):
        intervallo = (min(pagine), max(pagine))
    return Libro(id=str(grezzo["id"]), titolo=str(grezzo["titolo"]),
                 sottotitolo=str(grezzo.get("sottotitolo") or ""), materia=str(grezzo.get("materia") or ""),
                 app=str(grezzo.get("app") or "laz").lower(),
                 alias=tuple(str(a) for a in grezzo.get("alias") or []), pagine=intervallo,
                 isbn=str(grezzo.get("isbn") or ""))


def carica(percorso: Path | None = None) -> list[Libro]:
    """I libri di libri.json; lista vuota se il file non c'e'.

    Si rilegge a ogni richiesta: e' piccolo, e chi lo corregge non deve
    riavviare V.O.I.D. per vedere la correzione.
    """
    percorso = percorso or PERCORSO
    if not percorso.exists():
        return []
    try:
        dati = json.loads(percorso.read_text(encoding="utf-8"))
        return [_libro(g) for g in dati.get("libri") or [] if isinstance(g, dict)]
    except (ValueError, KeyError, TypeError, OSError) as e:
        raise LibriError(f"il file config/libri.json non si legge ({type(e).__name__}: {e})") from None


def _domanda(candidati: list[Libro], detto: str) -> str:
    elenco = " oppure ".join(f"«{b.nome}» (libro = {b.id})" for b in candidati)
    return (f"NON HO ANCORA COMINCIATO: «{detto}» può essere più di un libro. Chiedi all'utente, in una frase, "
            f"quale: {elenco}. Quando ha scelto, richiama compiti_libro con gli stessi dati e 'libro' = l'id "
            "del libro scelto.")


def _conferma(libro: Libro, detto: str) -> str:
    return (f"NON HO ANCORA COMINCIATO: non ho un libro che si chiami «{detto}»; il più simile è «{libro.nome}». "
            "Chiedi all'utente, in una frase, se intende quello. Se sì, richiama compiti_libro con gli stessi "
            f"dati e 'libro' = {libro.id}; se no, fatti dire il titolo.")


def _somiglianza(q: str, libro: Libro) -> float:
    """La somiglianza col nome piu' vicino; i numeri contano piu' delle lettere.

    "matematica 3" e "matematica 2" differiscono per un carattere solo, ma
    sono libri diversi: un numero detto che il libro non ha pesa.
    """
    punteggio = max((SequenceMatcher(None, q, n).ratio() for n in libro.nomi()), default=0.0)
    detti = set(re.findall(r"\d+", q))
    if detti and not detti <= {c for n in libro.nomi() for c in re.findall(r"\d+", n)}:
        punteggio *= 0.7
    return punteggio


def scegli(detto: str, materia: str = "", pagine: list[int] | tuple[int, ...] = (),
           libri: list[Libro] | None = None) -> Scelta:
    """Il libro per `detto` (il nome del libro, o in mancanza la materia).

    `pagine` sono quelle della consegna: servono a scegliere fra due libri
    con lo stesso nome e a dire subito se la pagina nel libro non c'e'.
    """
    libri = carica() if libri is None else libri
    if not libri:
        return Scelta()
    parola = (detto or materia or "").strip()
    q = normalizza(parola)
    if not q:
        return Scelta(errore="non so di quale libro si tratta")

    esatti = [b for b in libri if q in b.nomi()]
    if len(esatti) > 1 and pagine:
        # Due volumi con lo stesso nome: la pagina della consegna decide,
        # ma solo se il libro dice quali pagine ha. Un libro che non lo
        # dice resta in gara: non si esclude per un'ipotesi.
        esatti = [b for b in esatti if all(b.ha_pagina(p) is not False for p in pagine)] or esatti
    if len(esatti) == 1:
        return _controlla_pagine(esatti[0], pagine)
    if len(esatti) > 1:
        return Scelta(domanda=_domanda(esatti, parola), candidati=esatti)

    punti = sorted(((_somiglianza(q, b), b) for b in libri), key=lambda x: x[0], reverse=True)
    vicini = [b for s, b in punti if s >= SOGLIA_CANDIDATO and s >= punti[0][0] - DISTACCO_MINIMO]
    if len(vicini) > 1 and pagine:
        # Come per i nomi esatti: fra candidati simili decide la pagina.
        vicini = [b for b in vicini if all(b.ha_pagina(p) is not False for p in pagine)] or vicini
    if not vicini:
        elenco = ", ".join(f"«{b.nome}»" for b in libri)
        return Scelta(errore=f"non ho un libro «{parola}»: in config/libri.json ci sono {elenco}")
    if len(vicini) > 1:
        return Scelta(domanda=_domanda(vicini, parola), candidati=vicini)
    migliore, punteggio = vicini[0], punti[0][0]
    if punteggio < SOGLIA_SICURA:
        return Scelta(domanda=_conferma(migliore, parola), candidati=[migliore])
    return _controlla_pagine(migliore, pagine)


def _controlla_pagine(libro: Libro, pagine: list[int] | tuple[int, ...]) -> Scelta:
    fuori = [p for p in pagine if libro.ha_pagina(p) is False]
    if fuori and libro.pagine is not None:
        return Scelta(errore=(f"la pagina {fuori[0]} non è in «{libro.nome}», che va da pagina {libro.pagine[0]} "
                              f"a {libro.pagine[1]}: forse è un altro libro"), candidati=[libro])
    return Scelta(libro=libro)


def per_id(identificativo: str, libri: list[Libro] | None = None) -> Libro | None:
    libri = carica() if libri is None else libri
    return next((b for b in libri if b.id == identificativo), None)


def titolo_coincide(letto: Any, libro: Libro) -> float:
    """Quanto il titolo letto nella libreria somiglia a quello del libro (0..1).

    Il modello legge titolo e sottotitolo scritti sotto la copertina;
    qui si confrontano con quelli di libri.json. Il sottotitolo conta:
    e' l'unica cosa che distingue il Volume 1 dal Volume 2.
    """
    a, b = normalizza(letto), normalizza(f"{libro.titolo} {libro.sottotitolo}")
    if not a:
        return 0.0
    if a == b:
        return 1.0
    # "Volume 1" e "Volume 2" si somigliano al 98%: fra due volumi decide
    # il numero, e un numero diverso vuol dire un altro libro.
    if set(re.findall(r"\d+", a)) != set(re.findall(r"\d+", b)):
        return 0.0
    return SequenceMatcher(None, a, b).ratio()
