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
from collections.abc import Sequence
from pathlib import Path
from typing import Any

PERCORSO = Path(__file__).resolve().parent.parent / "config" / "libri.json"

# UNA PAGINA NON E' SEMPRE UN NUMERO
# Biologia.azzurro numera le pagine per sezione: B24, B25. Il riquadro del
# lettore accetta proprio quella scritta, e un 24 da solo lo rifiuta. Una
# pagina qui e' quindi un'etichetta: una lettera facoltativa e un numero.
_ETICHETTA = re.compile(r"^\s*([A-Za-z]{0,2})\s*(\d{1,4})\s*$")


def parti_pagina(pagina: Any) -> tuple[str, int] | None:
    """"B24" → ("B", 24); 1131 → ("", 1131); None se non e' una pagina."""
    trovato = _ETICHETTA.match(str(pagina or ""))
    if trovato is None:
        return None
    return trovato.group(1).upper(), int(trovato.group(2))


def etichetta(pagina: Any) -> str:
    """La pagina come si scrive nel riquadro del lettore: "B24", "1131"."""
    parti = parti_pagina(pagina)
    return f"{parti[0]}{parti[1]}" if parti else str(pagina or "").strip()


def pagina_vicina(pagina: Any, passo: int = 1) -> str:
    """La pagina `passo` piu' in la', con la stessa lettera: "B24" → "B25"."""
    parti = parti_pagina(pagina)
    if parti is None:
        return str(pagina)
    return f"{parti[0]}{max(0, parti[1] + passo)}"


def pagina_pari(pagina: Any) -> str:
    """La pagina di sinistra della coppia aperta: "B25" → "B24"."""
    parti = parti_pagina(pagina)
    if parti is None:
        return str(pagina)
    lettera, numero = parti
    return f"{lettera}{numero if numero % 2 == 0 else numero - 1}"


def stessa_pagina(a: Any, b: Any) -> bool:
    """Vero se due scritture indicano la stessa pagina ("b24" e "B24")."""
    return etichetta(a).upper() == etichetta(b).upper()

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
    # Gli intervalli di pagine del libro, come etichette: (("1", "740"),)
    # oppure (("B1", "B300"), ("C1", "C40")) per i libri divisi in sezioni.
    pagine: tuple[tuple[str, str], ...] | None = None
    isbn: str = ""

    @property
    def nome(self) -> str:
        """Come lo si dice all'utente: titolo e, se c'e', il volume."""
        return f"{self.titolo} — {self.sottotitolo}" if self.sottotitolo else self.titolo

    def nomi(self) -> set[str]:
        """Tutti i modi esatti di chiamarlo, normalizzati."""
        return {n for n in (normalizza(x) for x in (*self.alias, self.id.replace("_", " "), self.titolo,
                                                     f"{self.titolo} {self.sottotitolo}")) if n}

    def ha_pagina(self, pagina: Any) -> bool | None:
        """Vero/falso se il libro dice quali pagine ha; None se non lo dice."""
        if not self.pagine:
            return None
        cercata = parti_pagina(pagina)
        if cercata is None:
            return None
        for primo, ultimo in self.pagine:
            a, b = parti_pagina(primo), parti_pagina(ultimo)
            if a is None or b is None or a[0] != cercata[0]:
                continue
            if a[1] <= cercata[1] <= b[1]:
                return True
        return False

    @property
    def pagine_dette(self) -> str:
        """Gli intervalli come si dicono all'utente: "da 1 a 740"."""
        return ", ".join(f"da {a} a {b}" for a, b in self.pagine or ())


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


def _intervalli(pagine: Any) -> tuple[tuple[str, str], ...] | None:
    """Gli intervalli di libri.json: [1, 740], ["B1", "B300"] o un elenco di coppie."""
    if not isinstance(pagine, list) or not pagine:
        return None
    coppie = pagine if isinstance(pagine[0], list) else [pagine]
    fuori = []
    for coppia in coppie:
        if not isinstance(coppia, list) or len(coppia) != 2:
            continue
        a, b = parti_pagina(coppia[0]), parti_pagina(coppia[1])
        if a is None or b is None or a[0] != b[0]:
            continue
        primo, ultimo = sorted((a[1], b[1]))
        fuori.append((f"{a[0]}{primo}", f"{a[0]}{ultimo}"))
    return tuple(fuori) or None


def _libro(grezzo: dict[str, Any]) -> Libro:
    intervallo = _intervalli(grezzo.get("pagine"))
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


def scegli(detto: str, materia: str = "", pagine: Sequence[Any] = (),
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


def _controlla_pagine(libro: Libro, pagine: Sequence[Any]) -> Scelta:
    fuori = [p for p in pagine if libro.ha_pagina(p) is False]
    if fuori and libro.pagine:
        return Scelta(errore=(f"la pagina {etichetta(fuori[0])} non è in «{libro.nome}», che va "
                              f"{libro.pagine_dette}: forse è un altro libro"), candidati=[libro])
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
    # La libreria puo' scrivere piu' di libri.json: un "con ..." in coda al
    # sottotitolo (Chimica più, sulla copertina, continua con "con Gli
    # elementi chimici basteranno?"). Se il titolo registrato c'e' tutto,
    # dal principio, e' lui: la somiglianza da sola, con la coda, scendeva
    # sotto SOGLIA_TITOLO e il libro non si cliccava. Due libri con la
    # stessa testa restano due candidati pari, e allora non si clicca.
    if a.startswith(b + " "):
        return 0.95
    return SequenceMatcher(None, a, b).ratio()
