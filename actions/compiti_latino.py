"""
actions/compiti_latino.py
--------------------------
"Fammi i compiti di latino per lunedì": dal registro al libro Il nuovo
Codex (HUB Young), e le soluzioni spiegate in un Word e in un PDF.

PERCHE' UN MODULO A PARTE
I compiti di matematica (actions/compiti_libro.py) sono costruiti attorno
al calcolo: il risultato lo da' SymPy, i passaggi si verificano uno per uno.
Nel latino non c'e' niente da calcolare: una traduzione, un verbo da
volgere al congiuntivo, un complemento da rendere. Qui si riusa tutto il
resto — la consegna (riferimenti), il lettore del libro, la scelta del
modello, il Word e il PDF — e cambia solo il lavoro in mezzo: il modello
legge la pagina e, nella stessa richiesta, svolge ogni frase con la sua
spiegazione (le forme riconosciute, la costruzione, perche' si traduce
cosi'). Chi non ha una risposta si richiede a parte, una volta.

NIENTE CONTROLLO AUTOMATICO, E SI DICE
Per la matematica il file distingue verificato e non verificato. Qui non
c'e' un calcolatore che possa dire se "dia" e' giusto: il file e il
riassunto a voce dicono chiaramente che le traduzioni vanno rilette, e i
dubbi del modello (una parola che non si legge, due traduzioni possibili)
finiscono segnati accanto all'esercizio.

LA NUMERAZIONE RICOMINCIA
Nel Codex gli esercizi si numerano da 1 in ogni pagina e in ogni sezione
(visto il 2026-09-26: a pagina 336 ci sono gli esercizi 1-5 della lectio
prima, a pagina 337 di nuovo 1-4). Quindi un esercizio si cerca SOLO nella
pagina della consegna: se non c'e', e' "non trovato", mai "l'esercizio 1
della pagina dopo", che sarebbe un altro compito. La pagina dopo serve
soltanto a finire un esercizio che comincia in fondo e continua li'.
"""

from __future__ import annotations

import re
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable

from actions.compiti_libro import (
    CARTELLA,
    ESERCIZI_MASSIMI,
    ESERCIZI_PER_RICHIESTA,
    LAVORI_IN_PARALLELO,
    METODO_A_VOCE,
    MOTORI,
    CompitiError,
    Riga,
    _numero_stampato,
    _scrivi_docx,
    chiedi_json,
    con_neretto,
    nome_file,
    riferimenti,
    scrivi_pdf,
)
from actions import compiti_libro
from actions.lettore_libri import LettoreError, Tempi, misura
from actions.libri import Libro, normalizza, pagina_vicina
from actions.riassunto import ModelliOccupati, QuotaFinita, RiassuntoError


def e_latino(materia: str, libro: Libro | None = None) -> bool:
    """Vero se i compiti sono di latino: lo dice la materia, o il libro scelto."""
    return "latin" in normalizza(materia) or (libro is not None and "latin" in normalizza(libro.materia))


@dataclass
class Voce:
    """Una frase (o una forma, o un periodo di una versione) dell'esercizio."""
    numero: str
    testo: str
    risposta: str = ""
    spiegazione: str = ""


@dataclass
class EsercizioLatino:
    pagina: str
    numero: str
    consegna: str = ""
    # Il testo intero, solo per una versione (le voci sono i suoi periodi).
    testo: str = ""
    voci: list[Voce] = field(default_factory=list)
    metodo: str = ""
    completo: bool = True
    trovato: bool = False
    dubbi: str = ""
    problema: str = ""

    @property
    def risolto(self) -> bool:
        return bool(self.voci) and all(v.risposta for v in self.voci)


# ══════════════════════════════════════════════════════════════════════
#  Leggere e svolgere
# ══════════════════════════════════════════════════════════════════════

_REGOLE_SVOLGIMENTO = """- 'metodo': prima delle voci, in due o tre frasi, che cosa allena
  l'esercizio, la regola che serve e l'errore tipico da non fare (per
  esempio: il congiuntivo esortativo si nega con ne, non con non);
- 'voci': le frasi o le forme numerate dell'esercizio, una per voce, con:
  * 'numero': 1, 2, 3... come stampato (per una versione, una voce per
    periodo, numerate da 1);
  * 'testo': copiato ESATTAMENTE com'e' stampato, latino compreso, con le
    quantita' (ā, ă) se ci sono; le parole evidenziate (in grassetto o
    colorate) fra ** **, per esempio "Bona praecepta magister discipulis
    **det**!"; gli spazi da riempire come …;
  * 'risposta': la soluzione come la si scrive sul quaderno. Per una
    traduzione, la traduzione intera; per un completamento, la frase
    completa con le parole aggiunte fra ** **; per un'analisi, l'analisi
    (modo, tempo, diatesi, persona, numero; oppure caso, genere, numero)
    e la traduzione;
  * 'spiegazione': come ci si arriva, per chi deve capirlo e rifarlo: le
    forme riconosciute (il paradigma del verbo, caso e funzione dei nomi),
    la costruzione e perche' si traduce cosi'. Due o tre frasi, niente
    markdown oltre a ** **.
Traduzioni in italiano corretto e naturale, fedeli al latino. In latino
(dall'italiano) usa le costruzioni che si studiano a scuola, e quelle che
la consegna nomina. Se non sai risolvere una voce, lascia vuota la
risposta invece di inventare."""

_ISTRUZIONI_LETTURA = """{immagini} di un libro di esercizi di latino per il liceo, aperto nel
lettore digitale. La consegna dell'insegnante e': «{consegna}».

Cerca nella pagina {pagina}{dove} gli esercizi con questi numeri: {numeri}.
In questo libro la numerazione ricomincia in ogni pagina e in ogni sezione:
prendi SOLO quelli della pagina {pagina}. Se nella pagina due esercizi hanno
lo stesso numero (in due sezioni diverse), scegli quello della sezione che
la consegna nomina o descrive, e scrivi in 'dubbi' quale hai scelto e
perche'. Per esempio "esercizi 1 e 2 dall'italiano" sono quelli della
sezione in italiano (come "Ripasso della sintassi italiana"), non gli
esercizi 1 e 2 di latino della stessa pagina.{seconda}

Per ognuno trascrivi e svolgi:
- 'numero': il numero dell'esercizio;
- 'consegna': l'istruzione stampata ("Traduci le seguenti frasi."), copiata
  esattamente;
- 'testo': solo per un testo unico non diviso in frasi numerate (una
  versione): il testo intero, copiato esattamente; altrimenti vuoto;
{regole}
- 'completo': false se l'esercizio continua oltre la pagina che vedi o e'
  tagliato dal bordo;
- 'dubbi': parole che non si leggono bene, frasi che si possono tradurre in
  due modi, un esercizio che hai dovuto scegliere; vuoto se non ce ne sono.
'pagina_visibile' e' il numero di pagina stampato sulla prima immagine, se
si legge; 'non_trovati' i numeri che nella pagina {pagina} non ci sono."""

_SECONDA = """
La seconda immagine e' la pagina {dopo}: serve SOLO a finire un esercizio
che comincia nella pagina {pagina} e continua li'. Non prendere esercizi
che cominciano nella pagina {dopo}."""

_ISTRUZIONI_SOLUZIONE = """Svolgi {quali} di latino, come li scriverebbe sul quaderno un bravo
studente di liceo, spiegati in modo che chi li legge capisca il perche'.
La consegna dell'insegnante e': «{consegna}».

{esercizi}

Per ogni esercizio, in 'numero' il suo numero come e' scritto qui sopra, e:
{regole}"""

_FORMA_VOCI = ('"metodo": "...", "voci": [{"numero": "1", "testo": "...", "risposta": "...", '
               '"spiegazione": "..."}]')
_FORMA_LETTURA = ('{"pagina_visibile": "337", "esercizi": [{"numero": "1", "consegna": "...", "testo": "", '
                  + _FORMA_VOCI + ', "completo": true, "dubbi": ""}], "non_trovati": []}')
_FORMA_SOLUZIONI = '{"esercizi": [{"numero": "1", ' + _FORMA_VOCI + "}]}"


def _schema_voci(gt: Any) -> dict[str, Any]:
    testo = gt.Schema(type=gt.Type.STRING)
    return {"metodo": testo, "voci": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(
        type=gt.Type.OBJECT,
        properties={"numero": testo, "testo": testo, "risposta": testo, "spiegazione": testo},
        required=["numero", "testo", "risposta"]))}


def _schema_lettura(gt: Any) -> Any:
    testo = gt.Schema(type=gt.Type.STRING)
    return gt.Schema(type=gt.Type.OBJECT, properties={
        "pagina_visibile": gt.Schema(type=gt.Type.STRING, nullable=True),
        "esercizi": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.OBJECT, properties={
            "numero": testo, "consegna": testo, "testo": testo, **_schema_voci(gt),
            "completo": gt.Schema(type=gt.Type.BOOLEAN), "dubbi": testo},
            required=["numero", "voci", "completo"])),
        "non_trovati": gt.Schema(type=gt.Type.ARRAY, items=testo),
    }, required=["esercizi", "non_trovati"])


def _schema_soluzioni(gt: Any) -> Any:
    testo = gt.Schema(type=gt.Type.STRING)
    return gt.Schema(type=gt.Type.OBJECT, properties={
        "esercizi": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.OBJECT, properties={
            "numero": testo, **_schema_voci(gt)}, required=["numero", "voci"]))},
        required=["esercizi"])


def _numero(valore: Any) -> str:
    return str(valore or "").strip().lower().rstrip(".")


def _voci(grezze: Any) -> list[Voce]:
    fuori = []
    for v in grezze if isinstance(grezze, list) else []:
        if isinstance(v, dict) and str(v.get("testo") or "").strip():
            fuori.append(Voce(_numero(v.get("numero")), str(v["testo"]).strip(),
                              str(v.get("risposta") or "").strip(), str(v.get("spiegazione") or "").strip()))
    return fuori


def leggi_e_svolgi(png: bytes, pagina: str, numeri: list[str], consegna: str,
                   dopo: tuple[str, bytes] | None = None, motore: str = "gemini") -> dict[str, EsercizioLatino]:
    """Gli esercizi della pagina, trascritti e svolti in una richiesta, per numero.

    `dopo` e' la pagina seguente, solo per finire un esercizio che continua.
    """
    parti: list[str | bytes] = [png]
    if dopo is not None:
        parti += [f"Immagine 1: pagina {pagina}.", dopo[1], f"Immagine 2: pagina {dopo[0]}."]
    istruzioni = _ISTRUZIONI_LETTURA.format(
        immagini=("Queste sono le fotografie di due pagine" if dopo is not None
                  else "Questa e' la fotografia di una pagina"),
        consegna=consegna, pagina=pagina, numeri=", ".join(numeri),
        dove=" (la prima immagine)" if dopo is not None else "",
        seconda=_SECONDA.format(dopo=dopo[0], pagina=pagina) if dopo is not None else "",
        regole=_REGOLE_SVOLGIMENTO)
    # Qui il modello non trascrive soltanto: traduce, e per tradurre bene
    # deve pensare. Niente ragionamento corto, a differenza della lettura
    # della matematica, dove il risultato lo da' il calcolo. E niente tetto
    # corto sui primi modelli (lungo): nel primo giro vero, il 2026-09-26,
    # gemini-3-flash-preview e' stato tagliato a 30 s per due volte, e la
    # pagina 340 l'ha svolta flash-lite, con due errori su otto frasi.
    dati = chiedi_json(motore, [*parti, istruzioni], _schema_lettura, _FORMA_LETTURA, 0.2, veloce=False,
                       alta_risoluzione=True, lungo=True)
    _numero_stampato(dati, "pagina_visibile", pagina)
    trovati: dict[str, EsercizioLatino] = {}
    for e in dati.get("esercizi") or []:
        if not isinstance(e, dict):
            continue
        numero = _numero(e.get("numero"))
        voci = _voci(e.get("voci"))
        testo = str(e.get("testo") or "").strip()
        if numero in numeri and (voci or testo):
            trovati[numero] = EsercizioLatino(
                pagina, numero, str(e.get("consegna") or "").strip(), testo, voci,
                str(e.get("metodo") or "").strip(), bool(e.get("completo", True)), True,
                str(e.get("dubbi") or "").strip())
    return trovati


def _blocco(es: EsercizioLatino) -> str:
    righe = [f"Esercizio {es.numero} (pagina {es.pagina}). {es.consegna}".rstrip()]
    if es.testo:
        righe.append(es.testo)
    righe += [f"{v.numero}. {v.testo}" if v.numero else v.testo for v in es.voci]
    return "\n".join(righe)


def svolgi_gruppo(gruppo: list[EsercizioLatino], consegna: str, motore: str = "gemini") -> list[EsercizioLatino]:
    """Svolge chi e' stato letto senza risposte. Restituisce chi resta senza."""
    if not gruppo:
        return []
    risposta = chiedi_json(motore, [_ISTRUZIONI_SOLUZIONE.format(
        quali="questo esercizio" if len(gruppo) == 1 else "questi esercizi", consegna=consegna,
        esercizi="\n\n".join(_blocco(es) for es in gruppo), regole=_REGOLE_SVOLGIMENTO)],
        _schema_soluzioni, _FORMA_SOLUZIONI, 0.2, veloce=False, lungo=True)
    scritti = {_numero(s.get("numero")): s for s in risposta.get("esercizi") or [] if isinstance(s, dict)}
    if len(gruppo) == 1 and len(scritti) == 1:
        scritti = {gruppo[0].numero: next(iter(scritti.values()))}
    mancanti = []
    for es in gruppo:
        voci = _voci((scritti.get(es.numero) or {}).get("voci"))
        if not voci or not all(v.risposta for v in voci):
            mancanti.append(es)
            continue
        es.voci = voci
        es.metodo = str(scritti[es.numero].get("metodo") or "").strip() or es.metodo
    return mancanti


# ══════════════════════════════════════════════════════════════════════
#  Il file
# ══════════════════════════════════════════════════════════════════════

def righe_documento(esercizi: list[EsercizioLatino], consegna: str, giorno: date | None,
                    libro: str = "", motore: str = "gemini") -> list[Riga]:
    per = f" — per {giorno.strftime('%d/%m/%Y')}" if giorno else ""
    righe: list[Riga] = [("titolo", f"Compiti di latino{per}")]
    if consegna:
        righe.append(("campo", f"Consegna: {consegna}"))
    if libro:
        righe.append(("campo", f"Libro: {libro}"))
    righe.append(("legenda", f"Traduzioni e analisi scritte da {MOTORI.get(motore, motore)}. Per il latino non "
                             "c'è un controllo automatico come il calcolo per la matematica: rileggile prima di "
                             "copiarle, soprattutto dove c'è una nota."))
    for es in esercizi:
        righe.append(("sezione", f"Pag. {es.pagina} — Esercizio {es.numero}"))
        if not es.trovato:
            righe.append(("nota_attenzione", es.problema or f"Non l'ho trovato a pagina {es.pagina}."))
            continue
        if es.consegna:
            righe.append(("testo", es.consegna))
        if not es.completo:
            righe.append(("nota_attenzione", "L'esercizio continuava oltre la pagina: controlla sul libro che "
                                             "ci sia tutto."))
        if es.metodo:
            righe.append(("metodo", f"Come si ragiona: {es.metodo}"))
        if es.testo:
            righe += [("sottosezione", "Testo"), ("voce", es.testo)]
        righe.append(("sottosezione", "Svolgimento"))
        for v in es.voci:
            righe.append(("voce", f"{v.numero}. {v.testo}" if v.numero else v.testo))
            if v.risposta:
                righe.append(("risposta_voce", f"→ {v.risposta}"))
            else:
                righe.append(("nota_attenzione", "Non risolta: va fatta a mano."))
            if v.spiegazione:
                righe.append(("spiegazione", v.spiegazione))
        if es.testo and all(v.risposta for v in es.voci):
            # Una versione si ricopia intera: la traduzione di seguito,
            # oltre che periodo per periodo.
            righe += [("sottosezione", "Traduzione completa"),
                      ("risposta_voce", " ".join(v.risposta for v in es.voci))]
        if es.dubbi:
            righe.append(("nota_attenzione", f"Da controllare: {es.dubbi}"))
        if es.problema:
            righe.append(("nota_attenzione", es.problema))
    return righe


def scrivi_documento(esercizi: list[EsercizioLatino], materia: str, consegna: str, giorno: date | None,
                     cartella: Path | None = None, libro: str = "",
                     motore: str = "gemini") -> tuple[Path, Path | None]:
    # Dal modulo, non dal nome importato: chi la sostituisce la' (il banco
    # dei compiti, per non scrivere in Documenti) deve valere anche qui.
    cartella = cartella or compiti_libro.cartella_documenti() / CARTELLA
    cartella.mkdir(parents=True, exist_ok=True)
    righe = righe_documento(esercizi, consegna, giorno, libro, motore)
    percorso = nome_file(materia or "latino", giorno, cartella)
    _scrivi_docx(righe, percorso)
    return percorso, scrivi_pdf(righe, percorso.with_suffix(".pdf"))


# ══════════════════════════════════════════════════════════════════════
#  Il lavoro intero
# ══════════════════════════════════════════════════════════════════════

# Quanto delle risposte di un esercizio va nel messaggio a voce: serve a
# spiegarlo se l'utente lo chiede, il resto e' nel file.
RISPOSTE_A_VOCE = 500
_DA_STUDIARE = re.compile(r"\b(?:studia|ripet|impar|ripass|legge)", re.IGNORECASE)


def _a_voce(testo: str) -> str:
    """"Il maestro **dia** ai..." → "Il maestro «dia» ai..."."""
    return "".join(f"«{pezzo}»" if neretto else pezzo for pezzo, neretto in con_neretto(testo))


def _spiegazioni_dette(fatti: list[EsercizioLatino]) -> str:
    righe = []
    for e in fatti:
        metodo = " ".join(e.metodo.split())
        if len(metodo) > METODO_A_VOCE:
            metodo = metodo[:METODO_A_VOCE].rsplit(" ", 1)[0] + "…"
        # Il neretto a voce diventa «virgolette»: in un "sottolinea il
        # complemento" la risposta e' proprio la parte in neretto, e togliendo
        # gli asterischi restava la frase intera, senza la soluzione.
        risposte = "; ".join(f"{v.numero + '. ' if v.numero else ''}{_a_voce(v.risposta)}" for v in e.voci
                             if v.risposta)
        if len(risposte) > RISPOSTE_A_VOCE:
            risposte = risposte[:RISPOSTE_A_VOCE].rsplit(" ", 1)[0] + "…"
        detto = " ".join(p for p in (metodo, f"Risposte: {risposte}." if risposte else "") if p)
        righe.append(f"Esercizio {e.numero} (pagina {e.pagina}): {detto}")
    if not righe:
        return ""
    return "\nPer spiegarli, se l'utente lo chiede:\n" + "\n".join(righe)


def _da_studiare(consegna: str) -> str:
    """La parte della consegna da studiare, che i compiti non fanno."""
    from actions.studio_libro import pagine_da_studiare

    if not _DA_STUDIARE.search(consegna or ""):
        return ""
    pagine = pagine_da_studiare(consegna)
    dove = f" (pagine {', '.join(str(p) for p in pagine)})" if pagine else ""
    return (f". Nella consegna c'è anche da studiare{dove}: quello non l'ho fatto, ma posso spiegare quelle "
            "pagine se l'utente vuole")


def _svolgi_i_rimasti(senza: list[EsercizioLatino], consegna: str, motore: str, tempi: Tempi | None,
                      pool: ThreadPoolExecutor) -> None:
    """Chi e' stato letto senza tutte le risposte: una richiesta a gruppo, una volta."""
    nome = MOTORI.get(motore, "Gemini").split()[0]
    gruppi = [senza[i:i + ESERCIZI_PER_RICHIESTA] for i in range(0, len(senza), ESERCIZI_PER_RICHIESTA)]

    def svolgi_uno(gruppo: list[EsercizioLatino]) -> None:
        try:
            with misura(tempi, f"svolgimento es. {', '.join(e.numero for e in gruppo)}"):
                mancanti = svolgi_gruppo(gruppo, consegna, motore)
        except ModelliOccupati as e:
            perche = ("ha finito la quota di oggi" if isinstance(e, QuotaFinita) else "era troppo occupato")
            for es in gruppo:
                es.problema = f"{nome} {perche} per finirlo: le frasi senza risposta vanno fatte a mano"
            return
        except (RiassuntoError, CompitiError) as e:
            for es in gruppo:
                es.problema = f"Non sono riuscito a finirlo: {e}"
            return
        for es in mancanti:
            es.problema = f"{nome} non ha risolto tutte le frasi: quelle senza risposta vanno fatte a mano"

    for futuro in [pool.submit(svolgi_uno, g) for g in gruppi]:
        futuro.result()


def svolgi(consegna: str, materia: str, giorno: date | None, fotografa_pagina: Callable[[str], bytes | None],
           cartella: Path | None = None, avanzamento: Callable[[str], None] | None = None,
           motore: str = "gemini", tempi: Tempi | None = None,
           a_voce: Callable[[str], None] | None = None, fermati: threading.Event | None = None,
           libro: str = "", fine_schermo: Callable[[], object] | None = None) -> tuple[Path, str]:
    """Come compiti_libro.svolgi, per il latino: (percorso del file, riassunto da dire).

    Lo schermo si usa prima di tutto il resto e si libera subito: per ogni
    pagina della consegna si fotografa lei e la seguente (la seconda serve
    solo se un esercizio continua), poi mouse e tastiera tornano all'utente
    e si aspetta soltanto il modello.
    """
    rif = [r for r in riferimenti(consegna) if r.numeri]
    if not rif:
        raise CompitiError("nella consegna non ci sono esercizi con pagina e numero da svolgere")
    totale = sum(len(r.numeri) for r in rif)
    if totale > ESERCIZI_MASSIMI:
        raise CompitiError(f"sono {totale} esercizi: troppi per farli in una volta, dimmi quali")

    def di(testo: str) -> None:
        if avanzamento is not None:
            avanzamento(testo)

    def dillo(testo: str) -> None:
        if a_voce is not None:
            try:
                a_voce(testo)
            except Exception as e:  # noqa: BLE001 — un avviso perso non ferma i compiti
                print(f"[COMPITI] aggiornamento a voce non riuscito: {e}")

    def controlla() -> None:
        if fermati is not None and fermati.is_set():
            raise CompitiError("ci stava mettendo troppo e mi sono fermato")

    chieste = {r.pagina for r in rif}
    foto: dict[str, bytes | None] = {}
    for r in rif:
        controlla()
        di(f"sfoglio il libro a pagina {r.pagina}")
        foto[r.pagina] = fotografa_pagina(r.pagina)
        if foto[r.pagina] is None:
            raise CompitiError(f"non riesco a vedere pagina {r.pagina} nel libro")
    for r in rif:
        seguente = pagina_vicina(r.pagina)
        if seguente in foto or seguente in chieste:
            continue
        controlla()
        try:
            foto[seguente] = fotografa_pagina(seguente)
        except LettoreError as e:
            # In fondo al libro la pagina dopo non c'e': si va avanti senza.
            print(f"[COMPITI] pagina {seguente} non fotografata: {e}")
            foto[seguente] = None
    if fine_schermo is not None:
        fine_schermo()
    dillo(f"ho fotografato le pagine: ora leggo e svolgo {totale} esercizi, puoi usare di nuovo il computer")

    letti: dict[tuple[str, str], EsercizioLatino] = {}
    pool = ThreadPoolExecutor(max_workers=LAVORI_IN_PARALLELO)
    try:
        def leggi(pagina: str, numeri: list[str], dopo: tuple[str, bytes] | None) -> dict[str, EsercizioLatino]:
            controlla()
            with misura(tempi, f"lettura e svolgimento pag {pagina}"):
                png = foto[pagina]
                assert png is not None
                return leggi_e_svolgi(png, pagina, numeri, consegna, dopo, motore)

        letture: list[tuple[str, Future[dict[str, EsercizioLatino]]]] = [
            (r.pagina, pool.submit(leggi, r.pagina, r.numeri, None)) for r in rif]
        seconde: list[tuple[str, Future[dict[str, EsercizioLatino]]]] = []
        for pagina, futuro in letture:
            trovati = futuro.result()
            for numero, es in trovati.items():
                letti[(pagina, numero)] = es
            incompleti = [n for n, es in trovati.items() if not es.completo]
            seguente = pagina_vicina(pagina)
            if incompleti and (png_dopo := foto.get(seguente)) is not None:
                di(f"{', '.join(incompleti)} continua a pagina {seguente}: lo rileggo con quella")
                seconde.append((pagina, pool.submit(leggi, pagina, incompleti, (seguente, png_dopo))))
        for pagina, futuro in seconde:
            try:
                trovati = futuro.result()
            except (RiassuntoError, CompitiError) as e:
                print(f"[COMPITI] seconda lettura di pag {pagina} non riuscita: {e}")
                continue
            for numero, es in trovati.items():
                if es.voci:
                    letti[(pagina, numero)] = es

        senza = [es for es in letti.values() if not es.risolto]
        if senza:
            di(f"finisco {', '.join(e.numero for e in senza)}")
            _svolgi_i_rimasti(senza, consegna, motore, tempi, pool)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)

    esercizi = [letti.get((r.pagina, n)) or EsercizioLatino(
        r.pagina, n, problema=f"Non l'ho trovato a pagina {r.pagina}: in questo libro ogni pagina ricomincia "
                              "da 1, quindi non l'ho cercato nella pagina dopo.")
        for r in rif for n in r.numeri]
    with misura(tempi, "risposta finale (Word e PDF)"):
        percorso, pdf = scrivi_documento(esercizi, materia, consegna, giorno, cartella, libro, motore)

    fatti = [e for e in esercizi if e.trovato and e.voci]
    riassunto = f"Ho svolto {len(fatti)} esercizi di latino su {len(esercizi)}"
    nome = MOTORI.get(motore, motore)
    riassunto += (f". Traduzioni e analisi le ha scritte {nome}: per il latino non c'è un controllo automatico "
                  "come per la matematica, quindi vanno rilette prima di copiarle")
    con_dubbi = [e.numero for e in fatti if e.dubbi]
    if con_dubbi:
        riassunto += f"; per {', '.join(con_dubbi)} c'è una nota da controllare nel file"
    problemi = [f"{e.numero}: {e.problema.rstrip('.')}" for e in esercizi if e.problema]
    if problemi:
        riassunto += ". Problemi: " + "; ".join(problemi)
    riassunto += _da_studiare(consegna)
    file = f"{pdf.name} e {percorso.name}" if pdf is not None else percorso.name
    return percorso, (f"{riassunto}. Ho salvato {file} nella cartella Documenti\\{CARTELLA}."
                      + _spiegazioni_dette(fatti))
