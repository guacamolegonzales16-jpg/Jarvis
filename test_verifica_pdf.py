"""
test_verifica_pdf.py
--------------------
I due PDF della verifica simulata (verifica_simulata/documento.py):

  - si scrivono tutti e due, con il nome dello studente e dell'argomento;
  - il testo per lo studente non anticipa niente: niente risultati, niente
    "Come si ragiona", niente tipi di errore;
  - le soluzioni hanno per ogni esercizio "Come si ragiona", i passaggi con
    il segno della verifica e il risultato;
  - dopo una nota che comincia con ✓ la riga seguente si legge (il guasto
    del carattere di riserva in compiti_libro.scrivi_pdf, 2026-09-25).

    python test_verifica_pdf.py      (oppure pytest)
"""

from __future__ import annotations

import re
import tempfile
import zlib
from datetime import date
from pathlib import Path

import actions.verifica_simulata.documento as D
from actions.compiti_libro import scrivi_pdf
from actions.verifica_simulata.controllo import prova_modello
from actions.verifica_simulata.generatore import Verifica, prepara_verifica
from core.console import assicura_utf8
from tests._prove import esegui

assicura_utf8()

# In testa, prima di qualunque chiamata: i PDF non vanno in Documenti.
_CARTELLA = Path(tempfile.mkdtemp(prefix="verifica_pdf_"))
D.cartella_documenti = lambda: _CARTELLA  # type: ignore[assignment]
_GIORNO = date(2026, 9, 25)
_VERIFICA: list[Verifica] = []


def _verifica() -> Verifica:
    if not _VERIFICA:
        _VERIFICA.append(prepara_verifica(["scomposizioni", "derivate", "disequazioni_fratte"], "medio", seme=5,
                                          prova=prova_modello))
    return _VERIFICA[0]


def test_due_pdf() -> None:
    testo, soluzioni = D.scrivi_pdf_verifica(_verifica(), "Luca", _GIORNO)
    for p in (testo, soluzioni):
        assert p.exists() and p.read_bytes().startswith(b"%PDF"), p
        assert p.parent == _CARTELLA / D.CARTELLA and "Luca" in p.name and "2026-09-25" in p.name, p
    assert testo.name.endswith("testo.pdf") and soluzioni.name.endswith("soluzioni.pdf")
    # Una seconda verifica lo stesso giorno non sovrascrive la prima.
    altro, _ = D.scrivi_pdf_verifica(_verifica(), "Luca", _GIORNO)
    assert altro != testo and testo.exists()


def test_testo_senza_soluzioni() -> None:
    v = _verifica()
    righe = D.righe_testo(v, "Luca", _GIORNO)
    tipi = {t for t, _ in righe}
    assert not tipi & {"risultato", "metodo", "passo", "passo_ok", "formula_ok", "nota_ok"}, tipi
    tutto = "\n".join(r for _, r in righe)
    for b in v.esercizi:
        for pezzo in b.risultato.split(";;"):
            bello = D._bella(pezzo.strip())
            assert bello not in tutto or bello in D._bella(b.testo), (b.modello, bello)
    assert "Come si ragiona" not in tutto and "Allena" not in tutto
    assert sum(t == "sezione" for t, _ in righe) == len(v.esercizi)


def test_soluzioni_complete() -> None:
    v = _verifica()
    righe = D.righe_soluzioni(v, "Luca", _GIORNO)
    blocchi = "\n".join(f"{t}\t{r}" for t, r in righe).split("sezione\tEsercizio ")[1:]
    assert len(blocchi) == len(v.esercizi)
    for blocco, b in zip(blocchi, v.esercizi, strict=True):
        assert "metodo\tCome si ragiona: " in blocco, b.modello
        assert f"risultato\tRisultato: {D._risultato(b)}" in blocco, b.modello
        assert re.search(r"^formula_ok|^passo_ok", blocco, re.M), (b.modello, blocco[:300])
        assert "Risultato verificato in modo indipendente" in blocco
    assert "ha sbagliato gli esercizi" in righe[-1][1]


_SEGNI = re.compile(rb"\((?:\\.|[^\\)])*\)|/F(\d+)\s+[\d.]+\s+Tf|\bq\b|\bQ\b|\bT[jJ]\b", re.S)


def _caratteri_dei_testi(pdf: Path) -> list[int]:
    """Il carattere in uso (/Fn) a ogni testo scritto nella pagina.

    Il carattere fa parte dello stato grafico: "q" lo salva e "Q" lo
    rimette com'era. Il guasto stava proprio li': fpdf dichiarava il corsivo
    dentro il blocco q…Q del colore della nota, alla Q il PDF tornava al
    grassetto del titolo, e fpdf credeva di avere ancora il corsivo.
    """
    testi: list[int] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf.read_bytes(), re.S):
        try:
            contenuto = zlib.decompress(m.group(1))
        except zlib.error:
            continue
        in_uso, pila = 0, []
        for segno in _SEGNI.finditer(contenuto):
            parola = segno.group(0)
            if segno.group(1):
                in_uso = int(segno.group(1))
            elif parola == b"q":
                pila.append(in_uso)
            elif parola == b"Q" and pila:
                in_uso = pila.pop()
            elif parola in (b"Tj", b"TJ"):
                testi.append(in_uso)
    return testi


def test_riga_dopo_il_simbolo_si_legge() -> None:
    # I caratteri si registrano in quest'ordine: normale 1, grassetto 2, corsivo 3, poi i simboli.
    percorso = scrivi_pdf([("titolo", "Prova"), ("nota_ok", "✓ Risultato verificato."),
                           ("legenda", "Allena: sbaglia i segni"), ("nota_ok", "senza simbolo")],
                          _CARTELLA / "prova_carattere.pdf")
    assert percorso is not None
    testi = _caratteri_dei_testi(percorso)
    # Titolo in grassetto, poi ✓ (simboli) e il resto della nota in corsivo, poi due righe in corsivo.
    assert testi[0] == 2 and testi[-2:] == [3, 3], f"caratteri in uso: {testi}"


if __name__ == "__main__":
    esegui(globals())
