"""
actions/verifica_simulata/documento.py
--------------------------------------
I due PDF: il testo per lo studente e le soluzioni.

Si riusa tutto quello dei compiti (actions/compiti_libro.py): le righe
(tipo, testo) che diventano il PDF con scrivi_pdf, la notazione riportata a
quella del quaderno, i passaggi con il segno della verifica (✓, ⚠, non
verificabile) e le note sotto ogni esercizio. Cosi' una verifica simulata e
un compito corretto si leggono allo stesso modo.

Il testo per lo studente non ha niente che anticipi la soluzione: ne' il
risultato, ne' "Come si ragiona", ne' i tipi di errore allenati.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

from actions.compiti_libro import (
    LEGENDA,
    Esercizio,
    Riga,
    _note_passaggi,
    cartella_documenti,
    formula_leggibile,
    leggibile,
    passi_mostrati,
    righe_passo,
    scrivi_pdf,
)
from actions.verifica_passaggi import Passo
from actions.verifica_simulata.argomenti import TIPI_ERRORE, nome_argomenti
from actions.verifica_simulata.generatore import Verifica
from actions.verifica_simulata.modelli import Bozza

CARTELLA = "V.O.I.D. Verifiche"


class DocumentoError(RuntimeError):
    """Il PDF non si puo' scrivere: il messaggio e' gia' per l'utente."""


def _bella(testo: str) -> str:
    """Una formula come sul quaderno, con le costanti C₁ e C₂."""
    return formula_leggibile(testo).replace("C_1", "C₁").replace("C_2", "C₂")


def _risultato(b: Bozza) -> str:
    return "     ".join(_bella(p.strip()) for p in b.risultato.split(";;"))


def minuti(v: Verifica) -> int:
    """Il tempo consigliato: un esercizio facile 5 minuti, uno difficile 12, a multipli di 5."""
    totale = sum(3 + 1.8 * b.difficolta for b in v.esercizi)
    return max(15, int(round(totale / 5.0)) * 5)


def _intestazione(v: Verifica, studente: str, giorno: date) -> list[Riga]:
    return [("campo", f"Studente: {studente or '______________'}"),
            ("campo", f"Data: {giorno.strftime('%d/%m/%Y')}"),
            ("campo", f"Livello: {v.livello} · {len(v.esercizi)} esercizi · tempo consigliato: {minuti(v)} minuti")]


def _consegna(b: Bozza) -> Riga:
    return ("testo", b.consegna + (":" if b.testo else "."))


def righe_testo(v: Verifica, studente: str, giorno: date) -> list[Riga]:
    """Il testo della verifica: consegne e formule, nient'altro."""
    righe: list[Riga] = [("titolo", f"Verifica simulata — {nome_argomenti(v.argomenti)}"),
                         *_intestazione(v, studente, giorno),
                         ("legenda", "Scrivi tutti i passaggi: conta il ragionamento, non solo il risultato. Gli "
                                     "esercizi sono in ordine di difficoltà.")]
    for i, b in enumerate(v.esercizi, 1):
        righe.append(("sezione", f"Esercizio {i}"))
        righe.append(_consegna(b))
        if b.testo:
            righe.append(("formula", _bella(b.testo)))
    return righe


def esercizio_di(i: int, b: Bozza) -> Esercizio:
    """La bozza come Esercizio dei compiti, per riusarne le note e i passaggi."""
    passi = [Passo(p.spiegazione, p.espressione.replace("C_1", "C₁").replace("C_2", "C₂"), p.punto, p.a_parte,
                   p.stato, p.perche) for p in b.passi]
    return Esercizio("", str(i), b.testo, b.consegna, True, True, passi, b.risultato, True, metodo=b.metodo,
                     coerenza=b.coerenza, incoerenza=b.incoerenza, tentativi=1)


def righe_soluzioni(v: Verifica, studente: str, giorno: date) -> list[Riga]:
    """Le soluzioni passo passo, con "Come si ragiona" e i segni della verifica."""
    righe: list[Riga] = [("titolo", f"Soluzioni — verifica simulata: {nome_argomenti(v.argomenti)}"),
                         *_intestazione(v, studente, giorno),
                         ("legenda", LEGENDA),
                         ("legenda", "Ogni risultato è stato ricalcolato con il calcolo simbolico partendo dal solo "
                                     "testo dell'esercizio, senza guardare questa soluzione, e coincide.")]
    if v.ripasso:
        righe.append(("campo", "Errori da ripassare (dalla scheda): "
                               + "; ".join(TIPI_ERRORE.get(t, t) for t in v.ripasso)))
    for i, b in enumerate(v.esercizi, 1):
        es = esercizio_di(i, b)
        righe.append(("sezione", f"Esercizio {i}"))
        righe.append(_consegna(b))
        if b.testo:
            righe.append(("formula", _bella(b.testo)))
        righe.append(("metodo", f"Come si ragiona: {leggibile(b.metodo)}"))
        righe.append(("sottosezione", "Svolgimento"))
        for n, passo in passi_mostrati(es):
            righe.extend(righe_passo(n, passo, es.testo))
        righe.append(("risultato", f"Risultato: {_risultato(b)}"))
        righe.extend(_note_passaggi(es))
        righe.append(("nota_ok", "✓ Risultato verificato in modo indipendente con il calcolo simbolico."))
        if b.tipi_errore:
            righe.append(("legenda", "Allena: " + "; ".join(TIPI_ERRORE.get(t, t) for t in b.tipi_errore)))
    if v.scartati:
        righe.append(("sezione", "Esercizi non inseriti"))
        for motivo in v.scartati:
            righe.append(("nota_attenzione", f"⚠ Non inserito dopo tre tentativi non superati: {motivo}"))
    chi = studente or "lo studente"
    righe.append(("legenda", f"Codice della verifica: {v.seme}. Dopo la correzione, per registrare gli errori nella "
                             f"scheda basta dire, per esempio: «{chi} ha sbagliato gli esercizi 3 e 5»."))
    return righe


def _nomi(studente: str, argomenti: list[str], giorno: date, cartella: Path) -> tuple[Path, Path]:
    base = f"{giorno.isoformat()} {studente or 'Verifica'} - {nome_argomenti(argomenti)}"
    base = re.sub(r'[<>:"/\\|?*]', "", base)[:120].strip()
    testo, soluzioni = cartella / f"{base} - testo.pdf", cartella / f"{base} - soluzioni.pdf"
    n = 2
    while testo.exists() or soluzioni.exists():
        testo, soluzioni = cartella / f"{base} ({n}) - testo.pdf", cartella / f"{base} ({n}) - soluzioni.pdf"
        n += 1
    return testo, soluzioni


def scrivi_pdf_verifica(v: Verifica, studente: str, giorno: date | None = None,
                        cartella: Path | None = None) -> tuple[Path, Path]:
    """Scrive i due PDF e ne restituisce i percorsi (testo, soluzioni)."""
    giorno = giorno or date.today()
    cartella = cartella or cartella_documenti() / CARTELLA
    # fontTools, riducendo i caratteri, avvisa di tabelle che non sa ridurre
    # ("MERG NOT subset"): e' innocuo, e sotto pythonw finirebbe nel registro.
    logging.getLogger("fontTools.subset").setLevel(logging.ERROR)
    cartella.mkdir(parents=True, exist_ok=True)
    percorso_testo, percorso_soluzioni = _nomi(studente, v.argomenti, giorno, cartella)
    testo = scrivi_pdf(righe_testo(v, studente, giorno), percorso_testo)
    soluzioni = scrivi_pdf(righe_soluzioni(v, studente, giorno), percorso_soluzioni)
    if testo is None or soluzioni is None:
        raise DocumentoError("non riesco a scrivere il PDF: manca la libreria fpdf2 o un carattere con i simboli "
                             "matematici")
    return testo, soluzioni
