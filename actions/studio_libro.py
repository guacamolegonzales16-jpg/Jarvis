"""
actions/studio_libro.py
------------------------
"Fammi il riassunto delle pagine di italiano per domani": dal registro alle
pagine, dal libro a un riassunto con le spiegazioni, in un file Word e a voce.

COME FUNZIONA
1. Le pagine. Dal registro ("Italiano: studiare da pag 9 a pag 12") o
   dette a voce ("pagine 180-185"). Nel registro di questa classe i
   compiti di latino stanno sotto la stessa materia di italiano, con o
   senza "Latino:" davanti: chiesto italiano si scartano, chiesto latino
   si prendono solo loro (actions/materia_compito.py).
2. Il libro. Il lettore giusto per la materia (actions/lettore_libri.py:
   letteratura su myBSmart, latino su HUB Young) sfoglia e fotografa le pagine. Solo quelle
   assegnate: il libro non si scarica e non si estrae.
3. Il modello — quello scelto dall'utente, come per i compiti — legge le
   fotografie e scrive gli appunti: riassunto, sezioni, concetti chiave,
   spiegazione semplice, parole da sapere, domande per ripassare. Con
   parole sue: le citazioni del libro restano brevi, un verso o una frase
   quando servono a spiegare.
4. Il file va in Documenti\\V.O.I.D. Studio; il riassunto e la
   spiegazione arrivano a V.O.I.D. come messaggio [STUDIO], cosi' li dice
   a voce e dopo puo' rispondere alle domande su quelle pagine.

LE PAGINE A GRUPPI
Fino a sei pagine in una richiesta sola, che scrive tutto; oltre, gruppi
da sei letti in parallelo e poi una richiesta che mette insieme gli
appunti. Il perche' e' lo stesso dei compiti: con la quota gratuita di
Gemini ogni richiesta conta, e in parallelo si aspetta meno.
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable

from actions.compiti_libro import (_CLAUDE, CompitiError, DomandaConsegna, _in_corso, _maiuscola, _precarica, apri_file,
                                   cartella_documenti, chiedi_json, consegne_dal_registro, domanda_incerti,
                                   motore_detto)
from actions.libri import LibriError
from actions.libri import scegli as scegli_libro
from actions.riassunto import RiassuntoError

CARTELLA = "V.O.I.D. Studio"
PAGINE_MASSIME = 24
PAGINE_PER_RICHIESTA = 6


class StudioError(RuntimeError):
    """Errore con un messaggio già comprensibile all'utente."""


# ══════════════════════════════════════════════════════════════════════
#  1. Quali pagine
# ══════════════════════════════════════════════════════════════════════

_NUM = r"(\d{1,4})"
_PAG = r"(?:pagine|pagina|pagg?|pp|p)\.?\s*"
# "da pag 9 a pag 12", "da pag3 a pag5", "dalla pagina 9 alla 12", "da p. 9 a 12"
_DA_A = re.compile(rf"\bdal?l?a?\s*{_PAG}{_NUM}\s*(?:a|alla|fino\s+a(?:lla)?)\s*(?:{_PAG})?{_NUM}", re.IGNORECASE)
# "pagg. 180-185", "pag 180 - 185", "pp. 3/5"
_INTERVALLO = re.compile(rf"\b{_PAG}{_NUM}\s*[-–/]\s*{_NUM}", re.IGNORECASE)
# "pag 180", "pag 180, 182 e 184"
_ELENCO = re.compile(rf"\b{_PAG}{_NUM}((?:\s*(?:,|;|\be\b)\s*\d{{1,4}}(?![-–/\d]))*)", re.IGNORECASE)


def pagine_da_studiare(testo: str) -> list[int]:
    """Le pagine scritte in una consegna, in ordine e senza doppioni."""
    t = testo or ""
    pagine: list[int] = []

    def aggiungi(a: int, b: int) -> None:
        if a > b or b - a >= PAGINE_MASSIME * 4:
            return
        pagine.extend(range(a, b + 1))

    for regola in (_DA_A, _INTERVALLO):
        for m in regola.finditer(t):
            aggiungi(int(m.group(1)), int(m.group(2)))
        t = regola.sub(" ", t)
    for m in _ELENCO.finditer(t):
        pagine.append(int(m.group(1)))
        pagine.extend(int(n) for n in re.findall(r"\d{1,4}", m.group(2) or ""))
    return sorted(dict.fromkeys(pagine))


_ALTRE_MATERIE = ("latino", "greco", "storia", "geografia", "grammatica", "inglese", "filosofia")


def della_materia(testo: str, materia: str) -> bool:
    """Scarta "Latino: ..." quando si chiede italiano: stessa materia nel registro."""
    m = re.match(r"\s*([A-Za-zÀ-ÿ]+)\s*:", testo or "")
    if not m:
        return True
    etichetta = m.group(1).lower()
    richiesta = (materia or "").lower()
    if etichetta[:5] in richiesta or richiesta[:5] in etichetta:
        return True
    if etichetta in ("italiano", "letteratura") and any(p in richiesta for p in ("ital", "letter")):
        return True
    return etichetta not in _ALTRE_MATERIE


# ══════════════════════════════════════════════════════════════════════
#  2. Gli appunti
# ══════════════════════════════════════════════════════════════════════

# SPIEGAZIONI DETTAGLIATE
# La prima versione chiedeva "la spiegazione semplice dei punti piu'
# difficili": ne usciva un paragrafo solo, e l'utente ha chiesto
# spiegazioni "un po' piu' dettagliate". Ora ci sono una spiegazione
# generale di piu' paragrafi e gli approfondimenti, uno per punto
# difficile, con il perche', un esempio e l'errore da evitare. Il contesto
# che il modello conosce e il libro non dice e' ammesso — spiega meglio —
# ma va distinto da quello che c'e' scritto nelle pagine.
_REGOLE = """Regole:
- scrivi in italiano, con parole tue, per uno studente di liceo che deve
  studiare queste pagine e poi esserne interrogato: chiaro, preciso e
  DETTAGLIATO. Non limitarti a elencare: spiega i perche', le cause e le
  conseguenze, i collegamenti fra le cose;
- puoi aggiungere contesto che conosci (storia, altri autori, significato
  delle parole) quando aiuta a capire, ma senza contraddire il libro e
  dicendo che e' un'aggiunta ("in piu' del libro: ...");
- non ricopiare il libro: le citazioni restano brevi (un verso, una frase)
  e solo quando servono a spiegare;
- se una parte non si legge o manca, dillo invece di inventare;
- niente markdown, niente asterischi."""

# Le parti di una richiesta. Ogni parte chiede solo i suoi campi, e le
# parti partono insieme (vedi _PARTI).
_CAMPI = {
    "pagine_lette": """- 'pagine_lette': per ogni immagine, il numero di pagina stampato (vuoto se
  non si legge);""",
    "titolo": "- 'titolo': l'argomento delle pagine, in poche parole;",
    "riassunto": "- 'riassunto': il riassunto di tutto, 12-20 frasi;",
    "sezioni": """- 'sezioni': una per ogni paragrafo o testo del libro, con 'titolo',
  'pagine' (per esempio "9-10"), 'riassunto' (6-10 frasi, con i fatti, le
  date, i nomi e i perche' che il libro da') e 'concetti' (i concetti
  chiave, ognuno una frase completa che si capisce da sola);""",
    "parole": """- 'parole': le parole e i termini da sapere, con il significato spiegato
  bene (una o due frasi, non un sinonimo);""",
    "domande": """- 'domande': 6-10 domande per ripassare, come quelle di un'interrogazione,
  ognuna con una risposta di 2-4 frasi, come la darebbe uno studente
  preparato.""",
}

_ISTRUZIONI_PARTE = """Queste sono le fotografie delle pagine {pagine} del libro di {materia}
assegnate da studiare{consegna}.
{domanda}
Gli appunti di queste pagine si scrivono in piu' richieste che lavorano
insieme: tu scrivi SOLTANTO i campi qui sotto, il resto lo scrivono le altre.
{campi}
{regole}"""

_ISTRUZIONI_APPUNTI = """Queste sono le fotografie delle pagine {pagine} del libro di {materia}.
Fanno parte di un gruppo piu' grande di pagine da studiare{consegna}.
Scrivi gli appunti di queste pagine:
- 'pagine_lette': per ogni immagine, il numero di pagina stampato;
- 'sezioni': una per ogni paragrafo o testo, con 'titolo', 'pagine',
  'riassunto' (6-10 frasi, con i fatti, le date, i nomi e i perche') e
  'concetti' (frasi complete);
- 'parole': i termini da sapere, con il significato spiegato bene.
{regole}"""

_ISTRUZIONI_SINTESI = """Questi sono gli appunti, sezione per sezione, delle pagine {pagine} del
libro di {materia} assegnate da studiare{consegna}.
{domanda}
{appunti}

Scrivi:
- 'titolo': l'argomento, in poche parole;
- 'riassunto': il riassunto di tutto, 12-20 frasi;
{spiegazioni}
- 'domande': 6-10 domande per ripassare, con risposte di 2-4 frasi.
{regole}"""

# I paragrafi sono una LISTA, non un testo con le righe vuote: chiesto come
# testo unico, Claude l'ha chiuso con "] come se fosse una lista, e il JSON
# non si leggeva piu' (visto il 2026-09-16, dodicimila caratteri buttati).
_SPIEGAZIONI = """- 'spiegazione': la spiegazione dettagliata, come la farebbe un bravo
  professore in classe: il quadro generale, come si collegano le parti e
  perche' questi argomenti contano; una lista di 3-5 paragrafi, ogni
  elemento un paragrafo. Se sopra c'e' una domanda dell'utente, questa e'
  la risposta completa a quella domanda;
- 'approfondimenti': i 3-6 punti piu' importanti o piu' difficili, ognuno
  con 'argomento' e 'paragrafi' (una lista di 2-3 paragrafi): che cosa
  significa, perche' succede o perche' conta, un esempio concreto o un
  collegamento (con altri autori, con il periodo storico, con l'oggi), e
  l'errore tipico da evitare all'interrogazione."""

_ESEMPI: dict[str, Any] = {
    "pagine_lette": ["9", "10"],
    "titolo": "...",
    "riassunto": "...",
    "sezioni": [{"titolo": "...", "pagine": "9-10", "riassunto": "...", "concetti": ["..."]}],
    "spiegazione": ["primo paragrafo", "secondo paragrafo"],
    "approfondimenti": [{"argomento": "...", "paragrafi": ["primo paragrafo", "secondo paragrafo"]}],
    "parole": [{"parola": "...", "significato": "..."}],
    "domande": [{"domanda": "...", "risposta": "..."}],
}


def _forma(quali: tuple[str, ...]) -> str:
    return json.dumps({k: _ESEMPI[k] for k in quali}, ensure_ascii=False)


def _istruzioni_parte(quali: tuple[str, ...], **extra: str) -> str:
    campi = [_SPIEGAZIONI if k == "spiegazione" else _CAMPI[k] for k in quali if k != "approfondimenti"]
    return _ISTRUZIONI_PARTE.format(campi="\n".join(campi), **extra)


_FORMA_APPUNTI = ('{"pagine_lette": ["9", "10"], "sezioni": [{"titolo": "...", "pagine": "9-10", "riassunto": "...", '
                  '"concetti": ["..."]}], "parole": [{"parola": "...", "significato": "..."}]}')
_FORMA_SINTESI = ('{"titolo": "...", "riassunto": "...", "spiegazione": ["primo paragrafo", "secondo paragrafo"], '
                  '"approfondimenti": [{"argomento": "...", "paragrafi": ["..."]}], "domande": [{"domanda": "...", "risposta": "..."}]}')


def _schema(gt: Any, quali: tuple[str, ...]) -> Any:
    testo = gt.Schema(type=gt.Type.STRING)
    lista_testi = gt.Schema(type=gt.Type.ARRAY, items=testo)
    campi = {
        "pagine_lette": lista_testi,
        "titolo": testo,
        "riassunto": testo,
        "sezioni": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.OBJECT, properties={
            "titolo": testo, "pagine": testo, "riassunto": testo, "concetti": lista_testi},
            required=["titolo", "riassunto", "concetti"])),
        "spiegazione": lista_testi,
        "approfondimenti": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.OBJECT, properties={
            "argomento": testo, "paragrafi": lista_testi}, required=["argomento", "paragrafi"])),
        "parole": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.OBJECT, properties={
            "parola": testo, "significato": testo}, required=["parola", "significato"])),
        "domande": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.OBJECT, properties={
            "domanda": testo, "risposta": testo}, required=["domanda", "risposta"])),
    }
    return gt.Schema(type=gt.Type.OBJECT, properties={k: campi[k] for k in quali}, required=list(quali))


# Una pagina di appunti dettagliati sono migliaia di parole, e un modello le
# scrive una dopo l'altra: con tutto in una richiesta, quattro pagine
# costavano tre minuti (misurato il 2026-09-16 con Claude Sonnet, contro i
# 39 secondi degli appunti brevi); in due richieste insieme, 2 minuti e 16.
# In tre parti che partono insieme — gli appunti, il ripasso, le
# spiegazioni — si aspetta la piu' lunga, non la somma.
_PARTI: tuple[tuple[str, ...], ...] = (
    ("pagine_lette", "titolo", "riassunto", "sezioni"),
    ("pagine_lette", "parole", "domande"),
    ("pagine_lette", "spiegazione", "approfondimenti"),
)
_QUALI_APPUNTI = ("pagine_lette", "sezioni", "parole")
_QUALI_SINTESI = ("titolo", "riassunto", "spiegazione", "approfondimenti", "domande")


@dataclass
class Appunti:
    materia: str
    pagine: list[int]
    consegna: str = ""
    domanda: str = ""
    titolo: str = ""
    riassunto: str = ""
    sezioni: list[dict[str, Any]] = field(default_factory=list)
    spiegazione: str = ""
    approfondimenti: list[dict[str, str]] = field(default_factory=list)
    parole: list[dict[str, str]] = field(default_factory=list)
    domande: list[dict[str, str]] = field(default_factory=list)
    mancanti: list[int] = field(default_factory=list)


def _intervalli(pagine: list[int]) -> str:
    """[9, 10, 11, 12, 15] → "9-12, 15"."""
    pezzi: list[str] = []
    for n in pagine:
        if pezzi and n == int(pezzi[-1].split("-")[-1]) + 1:
            pezzi[-1] = f"{pezzi[-1].split('-')[0]}-{n}"
        else:
            pezzi.append(str(n))
    return ", ".join(pezzi)


def _controlla_pagine(dati: dict[str, Any], attese: list[int]) -> None:
    # Come nei compiti: un riassunto della pagina sbagliata e' fatto bene e
    # serve a niente. Se il numero stampato si legge ed e' un altro, stop.
    lette = dati.get("pagine_lette") or []
    for attesa, letta in zip(attese, lette, strict=False):
        cifre = re.sub(r"\D", "", str(letta or ""))
        if cifre and int(cifre) != attesa:
            raise StudioError(f"la fotografia mostra pagina {cifre}, non {attesa}: il lettore non è andato alla "
                              "pagina giusta")


def _unisci(valore: Any) -> str:
    """Una lista di paragrafi (o un testo solo) come testo a paragrafi."""
    if isinstance(valore, list):
        return "\n\n".join(_testi(valore))
    return str(valore or "").strip()


def _testi(valore: Any) -> list[str]:
    return [str(v).strip() for v in valore or [] if str(v).strip()]


def _coppie(valore: Any, a: str, b: str) -> list[dict[str, str]]:
    return [{a: str(v.get(a, "")).strip(), b: str(v.get(b, "")).strip()}
            for v in valore or [] if isinstance(v, dict) and str(v.get(a, "")).strip()]


def _sezioni(valore: Any) -> list[dict[str, Any]]:
    return [{"titolo": str(s.get("titolo", "")).strip(), "pagine": str(s.get("pagine", "")).strip(),
             "riassunto": str(s.get("riassunto", "")).strip(), "concetti": _testi(s.get("concetti"))}
            for s in valore or [] if isinstance(s, dict) and str(s.get("riassunto", "")).strip()]


def scrivi_appunti(immagini: dict[int, bytes], materia: str, motore: str, consegna: str = "",
                   domanda: str = "") -> Appunti:
    """Dalle fotografie agli appunti. `immagini` pagina → png, in ordine."""
    pagine = sorted(immagini)
    ap = Appunti(materia, pagine, consegna, domanda)
    extra = {
        "materia": materia or "letteratura",
        "consegna": f" (consegna del professore: «{consegna}»)" if consegna else "",
        "domanda": f"Domanda dell'utente su queste pagine: {domanda}\n" if domanda else "",
        "regole": _REGOLE,
        "spiegazioni": _SPIEGAZIONI,
    }

    def parti(gruppo: list[int], istruzioni: str) -> list[str | bytes]:
        fuori: list[str | bytes] = []
        for i, n in enumerate(gruppo, 1):
            fuori += [immagini[n], f"Immagine {i}: pagina {n}."]
        return [*fuori, istruzioni]

    gruppi = [pagine[i:i + PAGINE_PER_RICHIESTA] for i in range(0, len(pagine), PAGINE_PER_RICHIESTA)]
    if len(gruppi) == 1:
        def una_parte(quali: tuple[str, ...]) -> dict[str, Any]:
            risposta = chiedi_json(
                motore, parti(pagine, _istruzioni_parte(quali, pagine=_intervalli(pagine), **extra)),
                lambda gt: _schema(gt, quali), _forma(quali), 0.3, False, True)
            _controlla_pagine(risposta, pagine)
            return {k: risposta.get(k) for k in quali}

        with ThreadPoolExecutor(max_workers=len(_PARTI)) as pool:
            dati = {}
            for risposta in pool.map(una_parte, _PARTI):
                dati.update(risposta)
        ap.sezioni = _sezioni(dati.get("sezioni"))
        ap.parole = _coppie(dati.get("parole"), "parola", "significato")
    else:
        def un_gruppo(gruppo: list[int]) -> dict[str, Any]:
            dati = chiedi_json(motore, parti(gruppo, _ISTRUZIONI_APPUNTI.format(pagine=_intervalli(gruppo), **extra)),
                               lambda gt: _schema(gt, _QUALI_APPUNTI), _FORMA_APPUNTI, 0.3, veloce=True,
                               alta_risoluzione=True)
            _controlla_pagine(dati, gruppo)
            return dati

        with ThreadPoolExecutor(max_workers=3) as pool:
            parziali = list(pool.map(un_gruppo, gruppi))
        for p in parziali:
            ap.sezioni += _sezioni(p.get("sezioni"))
            ap.parole += _coppie(p.get("parole"), "parola", "significato")
        testo_appunti = "\n\n".join(
            f"[{s['pagine']}] {s['titolo']}\n{s['riassunto']}\nConcetti: " + "; ".join(s["concetti"])
            for s in ap.sezioni)
        dati = chiedi_json(motore, [_ISTRUZIONI_SINTESI.format(pagine=_intervalli(pagine), appunti=testo_appunti,
                                                               **extra)],
                           lambda gt: _schema(gt, _QUALI_SINTESI), _FORMA_SINTESI, 0.3, veloce=False)
    ap.titolo = str(dati.get("titolo") or "").strip()
    ap.riassunto = str(dati.get("riassunto") or "").strip()
    ap.spiegazione = _unisci(dati.get("spiegazione"))
    ap.approfondimenti = [{"argomento": str(a.get("argomento", "")).strip(),
                           "spiegazione": _unisci(a.get("paragrafi") or a.get("spiegazione"))}
                          for a in dati.get("approfondimenti") or []
                          if isinstance(a, dict) and str(a.get("argomento", "")).strip()]
    ap.domande = _coppie(dati.get("domande"), "domanda", "risposta")
    if not ap.riassunto and not ap.sezioni:
        raise StudioError("il modello non ha scritto gli appunti")
    return ap


# ══════════════════════════════════════════════════════════════════════
#  3. Il documento
# ══════════════════════════════════════════════════════════════════════

def nome_file(ap: Appunti, giorno: date | None, cartella: Path) -> Path:
    base = (f"{(giorno or date.today()).isoformat()} {_maiuscola(ap.materia.strip()) or 'Studio'} "
            f"pag {_intervalli(ap.pagine).replace(', ', ' ')}")
    base = re.sub(r'[<>:"/\\|?*]', "", base)[:120]
    percorso = cartella / f"{base}.docx"
    n = 2
    while percorso.exists():
        percorso = cartella / f"{base} ({n}).docx"
        n += 1
    return percorso


def _paragrafi(doc: Any, testo: str) -> None:
    """Un paragrafo del documento per ogni paragrafo del testo: una
    spiegazione di tre paragrafi tutta attaccata non si studia."""
    for pezzo in re.split(r"\n\s*\n|\n", testo):
        if pezzo.strip():
            doc.add_paragraph(pezzo.strip())


def scrivi_documento(ap: Appunti, giorno: date | None, cartella: Path | None = None) -> Path:
    from docx import Document
    from docx.shared import Pt, RGBColor

    cartella = cartella or cartella_documenti() / CARTELLA
    cartella.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.add_heading(ap.titolo or f"{_maiuscola(ap.materia)}: pagine {_intervalli(ap.pagine)}", level=0)
    info = doc.add_paragraph()
    info.add_run(f"{_maiuscola(ap.materia)} — pagine {_intervalli(ap.pagine)}").italic = True
    if giorno:
        info.add_run(f" — per {giorno.strftime('%d/%m/%Y')}").italic = True
    if ap.consegna:
        p = doc.add_paragraph()
        p.add_run("Consegna: ").bold = True
        p.add_run(ap.consegna)
    if ap.mancanti:
        avviso = doc.add_paragraph().add_run(
            f"⚠ Non sono riuscito a leggere le pagine {_intervalli(ap.mancanti)}: studiale dal libro.")
        avviso.font.color.rgb = RGBColor(0xB0, 0x40, 0x00)

    if ap.riassunto:
        doc.add_heading("In breve", level=1)
        doc.add_paragraph(ap.riassunto)
    if ap.sezioni:
        doc.add_heading("Pagina per pagina", level=1)
        for s in ap.sezioni:
            doc.add_heading(s["titolo"] + (f"  (pag. {s['pagine']})" if s["pagine"] else ""), level=2)
            doc.add_paragraph(s["riassunto"])
            for c in s["concetti"]:
                doc.add_paragraph(c, style="List Bullet")
    if ap.spiegazione:
        doc.add_heading("Spiegato bene" if not ap.domanda else f"La tua domanda: {ap.domanda}", level=1)
        _paragrafi(doc, ap.spiegazione)
    if ap.approfondimenti:
        doc.add_heading("Approfondimenti", level=1)
        for a in ap.approfondimenti:
            doc.add_heading(a["argomento"], level=2)
            _paragrafi(doc, a["spiegazione"])
    if ap.parole:
        doc.add_heading("Parole da sapere", level=1)
        for w in ap.parole:
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(w["parola"] + ": ").bold = True
            p.add_run(w["significato"])
    if ap.domande:
        doc.add_heading("Domande per ripassare", level=1)
        for d in ap.domande:
            doc.add_paragraph(d["domanda"], style="List Number")
            risposta = doc.add_paragraph().add_run(d["risposta"])
            risposta.italic = True
            risposta.font.size = Pt(9)
            risposta.font.color.rgb = RGBColor(0x55, 0x55, 0x55)
    percorso = nome_file(ap, giorno, cartella)
    doc.save(str(percorso))
    return percorso


# ══════════════════════════════════════════════════════════════════════
#  Il lavoro intero, e lo strumento (main.py lo chiama in due tempi)
# ══════════════════════════════════════════════════════════════════════

Fotografo = Callable[[int], "bytes | None"]


def studia(pagine: list[int], materia: str, motore: str, fotografa_pagina: Fotografo, consegna: str = "",
           domanda: str = "", giorno: date | None = None, cartella: Path | None = None,
           avanzamento: Callable[[str], None] | None = None) -> tuple[Path, Appunti]:
    if not pagine:
        raise StudioError("non ci sono pagine da studiare")
    immagini: dict[int, bytes] = {}
    mancanti: list[int] = []
    for n in pagine:
        if avanzamento is not None and n not in immagini:
            avanzamento(f"sfoglio il libro a pagina {n}")
        png = fotografa_pagina(n)
        if png is None:
            mancanti.append(n)
        else:
            immagini[n] = png
    if not immagini:
        raise StudioError(f"non riesco a vedere le pagine {_intervalli(pagine)} nel libro")
    if avanzamento is not None:
        avanzamento(f"scrivo gli appunti di {len(immagini)} pagine")
    ap = scrivi_appunti(immagini, materia, motore, consegna, domanda)
    ap.mancanti = mancanti
    ap.pagine = sorted(pagine)
    return scrivi_documento(ap, giorno, cartella), ap


@dataclass
class Preparato:
    materia: str
    pagine: list[int]
    consegna: str
    domanda: str
    giorno: date | None
    motore: str
    # Il libro di config/libri.json, se la materia ne ha uno. None = come
    # prima, "il libro di quella materia" scelto dal modello.
    libro: Any = None


def domanda_modello() -> str:
    from actions.compiti_libro import domanda_modello as per_i_compiti

    return per_i_compiti().replace("fare i compiti", "studiare le pagine").replace("compiti_libro", "studio_libro")


def prepara(parameters: dict | None) -> Preparato | str:
    """La parte veloce: quali pagine e con quale modello. Oppure perche' no."""
    import actions.classeviva_control as CV

    args = parameters or {}
    materia = str(args.get("materia", "") or "").strip() or "italiano"
    giorno = CV.data_richiesta(args.get("giorno"))
    detto = str(args.get("pagine", "") or "").strip()
    domanda = str(args.get("domanda", "") or "").strip()
    if _in_corso.locked():
        return "Sto già usando il libro per un altro lavoro: aspetta che finisca."
    motore = motore_detto(args.get("modello"))
    if motore is None:
        return domanda_modello()
    if motore in _CLAUDE:
        from actions import claude_code
        if not claude_code.installato():
            return "Non posso usare Claude: Claude Code non è installato su questo computer. Posso usare Gemini."
    else:
        from actions.riassunto import quota_finita_per_oggi
        if (finita := quota_finita_per_oggi()) is not None:
            return f"Non posso usare Gemini adesso: {finita}. Posso usare Claude."

    consegna = ""
    if detto:
        pagine = pagine_da_studiare(detto if re.search(r"[a-z]", detto, re.IGNORECASE) else f"pag {detto}")
    else:
        try:
            testi = [t for t in consegne_dal_registro(materia, giorno) if della_materia(t, materia)]
        except DomandaConsegna as d:
            return domanda_incerti(d.incerti, materia, "studio_libro", "pagine")
        except CompitiError as e:
            return f"Non posso partire: {e}. Dimmi quali pagine."
        quando = f"per {CV.giorno_detto(giorno)}" if giorno else "nei prossimi sette giorni"
        con_pagine = [t for t in testi if pagine_da_studiare(t)]
        if not con_pagine:
            if testi:
                return (f"I compiti di {materia} {quando} non indicano pagine (dicono: «{' / '.join(testi)[:200]}»). "
                        "Dimmi quali pagine.")
            return f"Nel registro non ci sono pagine di {materia} da studiare {quando}. Dimmi quali pagine."
        consegna = " ; ".join(con_pagine)
        pagine = sorted({p for t in con_pagine for p in pagine_da_studiare(t)})
    if not pagine:
        return f"In «{detto}» non trovo numeri di pagina."
    if len(pagine) > PAGINE_MASSIME:
        return f"Sono {len(pagine)} pagine: troppe per una volta sola. Dimmi quali."

    # IL LIBRO SI SCEGLIE QUI, come nei compiti, prima di toccare lo
    # schermo. Fino al 2026-09-21 non si sceglieva affatto: si chiedeva al
    # modello "il libro di questa materia", e il 2026-09-20 per le pagine
    # 1132-1133 di matematica ha aperto il Volume 1, che arriva a 740 e
    # quelle pagine non le ha. Con libri.json le pagine della consegna
    # separano i due volumi da sole.
    #
    # Ma un errore di scelta NON e' fatale come nei compiti, e la
    # differenza e' voluta: libri.json oggi ha solo i quattro libri di laZ,
    # e la materia piu' usata qui e' italiano, che sta su myBSmart e non
    # c'e'. Rendere obbligatoria la corrispondenza avrebbe spento
    # `studio_libro` per il suo uso principale. Quindi:
    # - un libro trovato si usa (ed e' il caso che chiude il bug);
    # - una DOMANDA si gira all'utente, perche' ambiguo vuol dire chiedere;
    # - "non ho un libro «italiano»" (nessun candidato) non ferma niente:
    #   si torna alla vecchia strada, dicendolo nel log;
    # - "la pagina X non e' in «...»" (un libro c'era, ed e' sbagliato)
    #   ferma tutto: quello e' esattamente il guasto da non ripetere.
    libro = None
    try:
        scelta = scegli_libro(str(args.get("libro", "") or ""), materia, pagine)
    except LibriError as e:
        return f"Non posso partire: {e}."
    if scelta.domanda:
        return scelta.domanda
    if scelta.errore and scelta.candidati:
        return f"Non posso partire: {scelta.errore}."
    if scelta.errore:
        print(f"[Studio] nessun libro di {materia} in config/libri.json ({scelta.errore}): "
              "lo cerco sullo schermo come prima.")
    libro = scelta.libro
    return Preparato(materia, pagine, consegna, domanda, giorno, motore, libro)


def esegui(prep: Preparato, avanzamento: Callable[[str], None] | None = None) -> str:
    """La parte lenta: sfoglia, scrive gli appunti e apre il file. Il testo per [STUDIO]."""
    from actions.lettore_libri import Lettore, LettoreError

    if not _in_corso.acquire(blocking=False):
        return "Sto già usando il libro per un altro lavoro: aspetta che finisca."
    # python-docx (~150 ms di import) si carica mentre il libro si apre, come nei compiti.
    _precarica(("docx",))
    try:
        # `libro` = quello di libri.json (vedi prepara). `avvisa` porta i
        # messaggi del lettore dove li vede l'utente: fra quelli c'e'
        # «libro aperto: <nome>», che e' come si scopre un volume sbagliato
        # mentre succede invece di leggerlo negli appunti finiti.
        lettore = Lettore(prep.materia, prep.motore, libro=prep.libro, avvisa=avanzamento)
        percorso, ap = studia(prep.pagine, prep.materia, prep.motore, lettore.pagina,
                              prep.consegna, prep.domanda, prep.giorno, avanzamento=avanzamento)
        aperto = apri_file(percorso)
    except (StudioError, LettoreError, RiassuntoError, CompitiError) as e:
        # RiassuntoError comprende i modelli pieni e la quota finita: il
        # messaggio dice gia' quale dei due, e quando riprovare.
        return f"Non sono riuscito a fare il riassunto di {prep.materia}: {str(e).rstrip('.')}."
    finally:
        _in_corso.release()
    return testo_per_la_voce(ap, percorso, aperto)


def testo_per_la_voce(ap: Appunti, percorso: Path, aperto: bool = True) -> str:
    """Quello che V.O.I.D. riceve: abbastanza per spiegare e rispondere dopo."""
    pezzi = [f"Appunti di {ap.materia}, pagine {_intervalli(ap.pagine)}: {ap.titolo}.",
             f"RIASSUNTO: {ap.riassunto}"]
    if ap.sezioni:
        pezzi.append("SEZIONI: " + " | ".join(
            f"{s['titolo']} ({s['pagine']}): " + "; ".join(s["concetti"][:4]) for s in ap.sezioni))
    if ap.spiegazione:
        pezzi.append(("RISPOSTA ALLA DOMANDA: " if ap.domanda else "SPIEGAZIONE: ") + ap.spiegazione)
    for a in ap.approfondimenti:
        pezzi.append(f"APPROFONDIMENTO — {a['argomento']}: {a['spiegazione']}")
    if ap.mancanti:
        pezzi.append(f"Pagine non lette: {_intervalli(ap.mancanti)}.")
    pezzi.append(f"File: {percorso.name}, nella cartella Documenti\\{CARTELLA}. "
                 + ("L'ho aperto." if aperto else "NON l'ho aperto: su questo computer non c'è un programma per i Word."))
    # Tutto, fino a un tetto largo: e' il materiale da cui V.O.I.D. spiega a
    # voce e risponde alle domande dopo, e spiegazioni tagliate a meta'
    # sarebbero il contrario di quello che si e' chiesto.
    return "\n".join(pezzi)[:14000]
