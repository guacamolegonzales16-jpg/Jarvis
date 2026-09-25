"""
test_verifica_generatore.py
---------------------------
Il generatore delle verifiche simulate (actions/verifica_simulata):

  - un test per ogni argomento supportato: una verifica vera, con il
    controllo indipendente di SymPy, da 6 a 8 esercizi tutti dell'argomento;
  - la difficolta' crescente, a ogni livello e per ogni argomento;
  - i risultati "puliti" (interi o frazioni piccole, niente decimali);
  - lo stesso seme da' la stessa verifica;
  - un argomento non supportato si rifiuta.

    python test_verifica_generatore.py      (oppure pytest)
"""

from __future__ import annotations

import re
from dataclasses import asdict
from fractions import Fraction
from typing import Any

from actions.verifica_passaggi import VERIFICATO
from actions.verifica_simulata.argomenti import (
    ARGOMENTI,
    TIPI_ERRORE,
    ArgomentoNonSupportato,
    riconosci_argomento,
)
from actions.verifica_simulata.controllo import prova_modello
from actions.verifica_simulata.generatore import MASSIMO, MINIMO, prepara_verifica
from actions.verifica_simulata.modelli import CATALOGO, LIVELLI, costruisci
from core.console import assicura_utf8
from tests._prove import esegui

assicura_utf8()


def _solo_costruzione(modello: str, livello: str, seme: int) -> dict[str, Any]:
    """Una "prova" che costruisce e basta: per i test che guardano solo la scelta e l'ordine."""
    return {"ok": True, "bozza": asdict(costruisci(modello, livello, seme))}


# ── Un test per argomento ────────────────────────────────────────────

def _per_argomento(chiave: str):
    def prova() -> None:
        v = prepara_verifica([chiave], "medio", seme=7, prova=prova_modello)
        assert not v.scartati, v.scartati
        assert MINIMO <= len(v.esercizi) <= MASSIMO, len(v.esercizi)
        for b in v.esercizi:
            assert b.argomento == chiave, (b.modello, b.argomento)
            assert b.risultato and b.metodo, b.modello
            assert any(p.stato == VERIFICATO for p in b.passi), (b.modello, [p.stato for p in b.passi])
    prova.__name__ = f"test_argomento_{chiave}"
    return prova


for _chiave in ARGOMENTI:
    globals()[f"test_argomento_{_chiave}"] = _per_argomento(_chiave)


# ── Difficolta' crescente ────────────────────────────────────────────

def test_difficolta_crescente() -> None:
    medie: dict[str, list[float]] = {livello: [] for livello in LIVELLI}
    for chiave in ARGOMENTI:
        for livello in LIVELLI:
            v = prepara_verifica([chiave], livello, seme=11, prova=_solo_costruzione)
            d = [b.difficolta for b in v.esercizi]
            basi = [CATALOGO[b.modello].base for b in v.esercizi]
            assert d == sorted(d), (chiave, livello, d)
            assert basi == sorted(basi), (chiave, livello, basi)       # anche il tipo di esercizio sale
            assert d[-1] > d[0], (chiave, livello, d)
            medie[livello].append(sum(d) / len(d))
    m = {livello: sum(v) / len(v) for livello, v in medie.items()}
    assert m["facile"] < m["medio"] < m["difficile"], m


def test_numero_di_esercizi() -> None:
    for livello, atteso in (("facile", 6), ("medio", 7), ("difficile", 8)):
        v = prepara_verifica(["limiti"], livello, seme=1, prova=_solo_costruzione)
        assert len(v.esercizi) == atteso, (livello, len(v.esercizi))
    for chiesti, atteso in ((3, 6), (20, 8), (7, 7)):
        v = prepara_verifica(["limiti"], "medio", chiesti, seme=1, prova=_solo_costruzione)
        assert len(v.esercizi) == atteso, (chiesti, len(v.esercizi))


# ── Risultati puliti, e niente copiato da un libro ───────────────────

_NUMERO = re.compile(r"(?<![\w.])(\d+)(?:/(\d+))?(?![\w.])")


def test_risultati_puliti() -> None:
    for id_ in CATALOGO:
        for livello in LIVELLI:
            for seme in range(4):
                b = costruisci(id_, livello, seme)
                assert "." not in re.sub(r"[A-Za-z]\.", "", b.risultato), (id_, b.risultato)   # niente decimali
                for num, den in _NUMERO.findall(b.risultato):
                    valore = Fraction(int(num), int(den) if den else 1)
                    assert valore.denominator <= 16 and valore.numerator <= 2000, (id_, b.risultato)


def test_stesso_seme_stessa_verifica() -> None:
    a = prepara_verifica(["disequazioni_fratte", "limiti"], "medio", seme=123, prova=_solo_costruzione)
    b = prepara_verifica(["disequazioni_fratte", "limiti"], "medio", seme=123, prova=_solo_costruzione)
    c = prepara_verifica(["disequazioni_fratte", "limiti"], "medio", seme=124, prova=_solo_costruzione)
    testi = [(e.consegna, e.testo) for e in a.esercizi]
    assert testi == [(e.consegna, e.testo) for e in b.esercizi]
    assert testi != [(e.consegna, e.testo) for e in c.esercizi]


def test_ogni_tipo_di_errore_ha_un_template() -> None:
    allenati = {t for m in CATALOGO.values() for t in m.tipi_errore}
    assert set(TIPI_ERRORE) <= allenati, set(TIPI_ERRORE) - allenati
    assert allenati <= set(TIPI_ERRORE), allenati - set(TIPI_ERRORE)
    assert {m.argomento for m in CATALOGO.values()} == set(ARGOMENTI)


# ── Argomenti supportati e no ────────────────────────────────────────

def test_argomenti_riconosciuti() -> None:
    assert riconosci_argomento("disequazioni fratte") == ["disequazioni_fratte"]
    assert riconosci_argomento("le derivate e gli integrali") == ["derivate", "integrali"]
    assert riconosci_argomento("geometria analitica") == ["rette", "parabole", "circonferenze"]
    assert riconosci_argomento("equazioni_differenziali") == ["equazioni_differenziali"]
    assert riconosci_argomento("Sistemi di disequazioni") == ["sistemi_disequazioni"]
    assert len(riconosci_argomento("equazioni e disequazioni")) == 6


def test_argomento_non_supportato() -> None:
    for detto in ("trigonometria", "disequazioni goniometriche", "equazioni esponenziali", "probabilità",
                  "derivate e statistica", ""):
        try:
            riconosci_argomento(detto)
        except ArgomentoNonSupportato:
            continue
        raise AssertionError(f"«{detto}» è stato accettato")


if __name__ == "__main__":
    esegui(globals())
