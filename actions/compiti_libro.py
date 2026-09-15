"""
actions/compiti_libro.py
-------------------------
"Fammi i compiti di matematica per venerdì": dal registro alla consegna,
dal libro agli esercizi, e le soluzioni complete in un file Word.

COME FUNZIONA
1. La consegna. Arriva dal registro (actions/classeviva_control.py, che
   ora legge anche i compiti scritti in Didattica) o detta a voce:
   "pag 1118 n 286, 287". Da li' si ricavano pagine ed esercizi.
2. Il libro. La pagina si legge dallo schermo, dal lettore Zanichelli
   aperto, come la leggerebbe chi studia: una fotografia della finestra,
   trascritta da Gemini. Il libro non si scarica e non si estrae — e'
   protetto, e aggirare la protezione e' vietato dalla legge sul diritto
   d'autore; qui si guarda soltanto la pagina che l'utente ha aperto col
   suo account.
3. La soluzione. Il RISULTATO non lo scrive il modello: lo calcola
   actions/matematica.py, che e' esatto e si verifica da solo. Gemini
   sceglie quale conto fare, e poi scrive i passaggi attorno a quel
   risultato. Chi ricopia un compito non ha modo di accorgersi di un
   segno sbagliato, quindi dove il calcolo non arriva (un problema a
   parole, un esercizio di teoria) nel file c'e' scritto chiaramente
   "non verificato".
4. Il file. Un documento Word nella cartella Documenti, "V.O.I.D.
   Compiti", con testo, svolgimento e risultato di ogni esercizio.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable

from actions.riassunto import ModelliOccupati, RiassuntoError, genera

# Oltre questi esercizi in una volta sola, e' un capitolo e non un compito:
# si chiede prima di passarci dieci minuti.
ESERCIZI_MASSIMI = 30

CARTELLA = "V.O.I.D. Compiti"


class CompitiError(RuntimeError):
    """Errore con un messaggio già comprensibile all'utente."""


# ══════════════════════════════════════════════════════════════════════
#  1. La consegna: quali pagine, quali esercizi
# ══════════════════════════════════════════════════════════════════════

@dataclass
class Riferimento:
    pagina: int
    numeri: list[str] = field(default_factory=list)


# "pag 1118", "pag. 40", "pagina 12", "pagg. 40-41", "p. 88", "pag3"
_PAGINA = re.compile(r"\b(?:pag(?:ina|g)?|p)\.?\s*(\d{1,4})(?:\s*[-–]\s*(\d{1,4}))?", re.IGNORECASE)
# "n 286", "n. 1-9", "nn. 3, 5", "es. 12", "esercizi 4-12", "numeri 3 e 5"
_SEGNALE_NUMERI = re.compile(
    r"\b(?:nn?|num(?:eri|ero)?|es(?:s|ercizi|ercizio)?|ex)\.?\s*(?=(?:da\s+)?\d)", re.IGNORECASE)
_ELENCO = re.compile(r"(?:da\s+)?\d{1,4}[a-z]?(?:\s*(?:[,;/e&]|[-–]|da|a)\s*\d{1,4}[a-z]?)*",
                     re.IGNORECASE)
_SEGUITO = re.compile(r"\s*\([^)]*\)\s*(?:[,;]|\be\b)\s*(?=(?:da\s+)?\d)", re.IGNORECASE)


def _espandi(elenco: str) -> list[str]:
    """"286, 287 e 290" → [286, 287, 290]; "1-9" e "da 1 a 9" → 1..9."""
    testo = re.sub(r"\bda\s+(\d+)\s+a\s+(\d+)", r"\1-\2", elenco, flags=re.IGNORECASE)
    numeri: list[str] = []
    for pezzo in re.split(r"\s*(?:[,;/&]|\be\b)\s*", testo):
        pezzo = pezzo.strip()
        if not pezzo:
            continue
        intervallo = re.fullmatch(r"(\d+)\s*[-–]\s*(\d+)", pezzo)
        if intervallo:
            a, b = int(intervallo.group(1)), int(intervallo.group(2))
            if a <= b and b - a < 60:
                numeri.extend(str(n) for n in range(a, b + 1))
                continue
        if re.fullmatch(r"\d{1,4}[a-z]?", pezzo, re.IGNORECASE):
            numeri.append(pezzo.lower())
    visti: set[str] = set()
    return [n for n in numeri if not (n in visti or visti.add(n))]


def riferimenti(consegna: str) -> list[Riferimento]:
    """Pagine ed esercizi scritti in una consegna.

    Gli esercizi appartengono all'ultima pagina nominata prima di loro:
    "pag 1118 n 286, 287; pag 1120 n 12" sono due pagine. Una pagina
    senza numeri ("studiare da pag 3 a pag 5") e' da studiare, non da
    svolgere: resta nell'elenco con i numeri vuoti.
    """
    testo = consegna or ""
    pagine = list(_PAGINA.finditer(testo))
    fuori: list[Riferimento] = []
    for i, m in enumerate(pagine):
        fine = pagine[i + 1].start() if i + 1 < len(pagine) else len(testo)
        tratto = testo[m.end():fine]
        numeri: list[str] = []
        for segnale in _SEGNALE_NUMERI.finditer(tratto):
            posizione = segnale.end()
            while (elenco := _ELENCO.match(tratto, posizione)) is not None:
                numeri.extend(_espandi(elenco.group(0)))
                # L'elenco continua anche dopo una nota fra parentesi:
                # "n 302 (metodo grafico), 323" sono due esercizi.
                seguito = _SEGUITO.match(tratto, elenco.end())
                if seguito is None:
                    break
                posizione = seguito.end()
        prima = int(m.group(1))
        if m.group(2) and not numeri:
            # "pagg. 40-41" senza esercizi: due pagine da studiare.
            fuori.extend(Riferimento(p) for p in range(prima, int(m.group(2)) + 1) if int(m.group(2)) - prima < 10)
            continue
        fuori.append(Riferimento(prima, list(dict.fromkeys(numeri))))
    # La stessa pagina nominata due volte si unisce. Visto su una consegna
    # vera: "pag 1118 n 286, n 292 (sostituzione t=x^2 vedi fondamentali
    # pag 1118 b), n 302, 303" — il rimando fra parentesi spezzava la
    # pagina in due, e la si sarebbe fotografata due volte.
    unite: dict[int, Riferimento] = {}
    for r in fuori:
        if r.pagina in unite:
            unite[r.pagina].numeri.extend(n for n in r.numeri if n not in unite[r.pagina].numeri)
        else:
            unite[r.pagina] = r
    return list(unite.values())


# ══════════════════════════════════════════════════════════════════════
#  2. Leggere gli esercizi dalla pagina
# ══════════════════════════════════════════════════════════════════════

_ISTRUZIONI_LETTURA = """Questa e' la fotografia di una pagina di un libro di scuola, aperta nel
lettore digitale. Cerca gli esercizi con questi numeri: {numeri}.

Per ognuno trascrivi il testo ESATTAMENTE com'e' scritto, senza risolverlo:
- la matematica in notazione lineare: x^2, sqrt(x), (x+1)/(x-2), |x|, <=, >=;
- se l'esercizio ha punti a), b), c), trascrivili tutti;
- 'consegna_gruppo' e' l'istruzione comune scritta sopra un gruppo di
  esercizi e che vale anche per questo (per esempio "Risolvi le seguenti
  disequazioni."): se c'e', copiala; se il testo dell'esercizio basta da
  solo, lasciala vuota;
- completo=false se il testo e' tagliato dal bordo o continua nella
  pagina dopo;
- se un numero non c'e' in questa pagina, non inventarlo: mettilo in
  'non_trovati'.
'pagina_visibile' e' il numero di pagina stampato, se si legge."""


def _schema_lettura(gt: Any) -> Any:
    testo = gt.Schema(type=gt.Type.STRING)
    return gt.Schema(
        type=gt.Type.OBJECT,
        properties={
            "pagina_visibile": gt.Schema(type=gt.Type.STRING, nullable=True),
            "esercizi": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(
                type=gt.Type.OBJECT,
                properties={"numero": testo, "testo": testo, "consegna_gruppo": testo,
                            "completo": gt.Schema(type=gt.Type.BOOLEAN)},
                required=["numero", "testo", "completo"])),
            "non_trovati": gt.Schema(type=gt.Type.ARRAY, items=testo),
        },
        required=["esercizi", "non_trovati"],
    )


@dataclass
class Esercizio:
    pagina: int
    numero: str
    testo: str = ""
    consegna_gruppo: str = ""
    completo: bool = True
    trovato: bool = False
    svolgimento: list[str] = field(default_factory=list)
    risultato: str = ""
    verificato: bool = False
    calcolo: str = ""
    problema: str = ""


def leggi_esercizi(png: bytes, pagina: int, numeri: list[str]) -> dict[str, Esercizio]:
    """Gli esercizi trovati nella fotografia, per numero."""
    from google.genai import types as gt

    risposta = genera(
        [gt.Part.from_bytes(data=png, mime_type="image/png"),
         _ISTRUZIONI_LETTURA.format(numeri=", ".join(numeri))],
        gt.GenerateContentConfig(
            response_mime_type="application/json", response_schema=_schema_lettura(gt),
            temperature=0.0, media_resolution=gt.MediaResolution.MEDIA_RESOLUTION_HIGH))
    try:
        dati = json.loads(risposta)
    except ValueError:
        raise CompitiError("la lettura della pagina non ha dato una risposta leggibile") from None
    trovati: dict[str, Esercizio] = {}
    for e in dati.get("esercizi") or []:
        numero = str(e.get("numero", "")).strip().lower().rstrip(".")
        if numero in numeri and str(e.get("testo", "")).strip():
            trovati[numero] = Esercizio(pagina, numero, str(e["testo"]).strip(),
                                        str(e.get("consegna_gruppo") or "").strip(),
                                        bool(e.get("completo", True)), True)
    return trovati


# ══════════════════════════════════════════════════════════════════════
#  3. Risolvere: il conto lo fa matematica, i passaggi li scrive Gemini
# ══════════════════════════════════════════════════════════════════════

_AZIONI_CALCOLO = ("disequazione", "risolvi", "sistema", "deriva", "integra", "limite",
                   "calcola", "semplifica", "fattorizza", "espandi")

_ISTRUZIONI_PIANO = """Esercizio di {materia}.
{consegna}Testo: {testo}

Decidi quali conti servono per risolverlo. Per ogni conto (uno per ogni
punto a), b)... o uno solo) scegli l'azione fra: {azioni}, e scrivi
l'espressione in notazione lineare, pronta per un calcolatore simbolico:
x^2, sqrt(x), (x+1)/(x-2), |x|, <=, >=; i sistemi con ';'.
Esempi: disequazione "x^4-5x^2+4>0"; risolvi "x^2-5x+6=0"; sistema
"x^2-4>0; x<5"; deriva "x^2 sin(x)"; integra "x e^x".
Se l'esercizio non si riduce a conti di questo tipo (problema a parole da
impostare, geometria, teoria, dimostrazione, un'altra materia), lascia la
lista vuota."""

_ISTRUZIONI_SOLUZIONE = """Scrivi lo svolgimento completo di questo esercizio di {materia}, come
lo scriverebbe sul quaderno un bravo studente di liceo italiano.
{consegna}Testo: {testo}

{calcoli}

Regole:
- lo svolgimento e' un elenco di passaggi, ognuno una riga o due, con il
  metodo che si usa a scuola (per le disequazioni: tutto a primo membro,
  scomposizione, zeri, studio del segno, soluzione);
- matematica leggibile, non codice: x², √x, ≤, ≥, ∪, frazioni come (x+1)/(x−2);
- niente markdown, niente asterischi;
{regola_risultato}"""


def _schema_piano(gt: Any) -> Any:
    return gt.Schema(type=gt.Type.OBJECT, properties={
        "conti": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(
            type=gt.Type.OBJECT,
            properties={"punto": gt.Schema(type=gt.Type.STRING),
                        "azione": gt.Schema(type=gt.Type.STRING, enum=list(_AZIONI_CALCOLO)),
                        "espressione": gt.Schema(type=gt.Type.STRING)},
            required=["azione", "espressione"]))},
        required=["conti"])


def _schema_soluzione(gt: Any) -> Any:
    return gt.Schema(type=gt.Type.OBJECT, properties={
        "svolgimento": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.STRING)),
        "risultato": gt.Schema(type=gt.Type.STRING)},
        required=["svolgimento", "risultato"])


def _json(testo: str) -> dict[str, Any]:
    try:
        dati = json.loads(testo)
    except ValueError:
        raise CompitiError("Gemini ha risposto con qualcosa che non si legge") from None
    return dati if isinstance(dati, dict) else {}


def _calcolo_riuscito(uscita: str) -> bool:
    """matematica restituisce le spiegazioni degli errori come testo."""
    return bool(uscita) and ("Soluzione" in uscita or "Risultato" in uscita or "=" in uscita) \
        and not uscita.startswith(("Non riesco", "Il conto non", "Non conosco", "Non trovo", "Per verificare"))


def risolvi_esercizio(es: Esercizio, materia: str,
                      calcola: Callable[[str, str], str] | None = None,
                      indicazioni: str = "") -> Esercizio:
    """Riempie svolgimento e risultato dell'esercizio.

    `indicazioni` e' la consegna del docente cosi' com'e': dentro ci sono
    spesso i metodi da usare ("n 292, sostituzione t=x^2"), e uno
    svolgimento con un metodo diverso da quello chiesto e' un compito
    fatto a meta'.
    """
    from google.genai import types as gt

    if calcola is None:
        from actions.matematica import matematica

        def calcolo_vero(azione: str, espressione: str) -> str:
            return matematica({"action": azione, "expression": espressione})

        calcola = calcolo_vero

    consegna = f"Consegna del gruppo: {es.consegna_gruppo}\n" if es.consegna_gruppo else ""
    if indicazioni:
        consegna += (f"Indicazioni del docente per i compiti (valgono per l'esercizio {es.numero} "
                     f"se lo nominano, per esempio il metodo da usare): {indicazioni}\n")
    piano = _json(genera(
        _ISTRUZIONI_PIANO.format(materia=materia or "matematica", consegna=consegna,
                                 testo=es.testo, azioni=", ".join(_AZIONI_CALCOLO)),
        gt.GenerateContentConfig(response_mime_type="application/json",
                                 response_schema=_schema_piano(gt), temperature=0.0)))

    uscite: list[str] = []
    soluzioni_esatte: list[str] = []
    riusciti = 0
    conti = piano.get("conti") or []
    for conto in conti[:6]:
        azione = str(conto.get("azione", ""))
        espressione = str(conto.get("espressione", ""))
        if azione not in _AZIONI_CALCOLO or not espressione:
            continue
        uscita = calcola(azione, espressione)
        punto = f"Punto {conto['punto']}: " if conto.get("punto") else ""
        uscite.append(f"{punto}{azione} «{espressione}»\n{uscita}")
        riusciti += _calcolo_riuscito(uscita) and "⚠" not in uscita
        finali = [r.split(": ", 1)[1] for r in uscita.splitlines()
                  if r.startswith("Soluzione") and ": " in r]
        if finali:
            soluzioni_esatte.append(f"{punto}{finali[-1]}")
    es.calcolo = "\n\n".join(uscite)
    es.verificato = bool(conti) and riusciti == len(uscite) and riusciti > 0

    if es.verificato:
        calcoli = ("Risultati ESATTI, calcolati e verificati da un calcolatore simbolico "
                   "(scomposizione, studio del segno e verifica compresi):\n" + es.calcolo)
        regola = ("- il risultato finale DEVE essere esattamente quello del calcolatore, "
                  "riscritto in notazione leggibile: non cambiarlo e non ricalcolarlo.")
    else:
        calcoli = ("Nessun risultato verificato dal calcolatore per questo esercizio."
                   + (f"\nTentativi del calcolatore, non riusciti:\n{es.calcolo}" if es.calcolo else ""))
        regola = ("- risolvilo tu con cura; se non sei sicuro di un passaggio o il testo "
                  "e' incompleto, dillo nello svolgimento invece di inventare.")
    soluzione = _json(genera(
        _ISTRUZIONI_SOLUZIONE.format(materia=materia or "matematica", consegna=consegna,
                                     testo=es.testo, calcoli=calcoli, regola_risultato=regola),
        gt.GenerateContentConfig(response_mime_type="application/json",
                                 response_schema=_schema_soluzione(gt), temperature=0.2)))
    es.svolgimento = [str(p).strip() for p in soluzione.get("svolgimento") or [] if str(p).strip()]
    es.risultato = str(soluzione.get("risultato") or "").strip()
    # Dove il calcolo ha scritto la sua riga "Soluzione", il risultato del
    # file e' quella, non la ricopiatura del modello: le istruzioni gli
    # dicono di non cambiarla, ma un'istruzione non e' una garanzia, e un
    # segno sbagliato nel risultato di un compito verificato sarebbe il
    # danno peggiore — porta la spunta verde.
    if es.verificato and len(soluzioni_esatte) == len(uscite):
        es.risultato = ";  ".join(soluzioni_esatte)
    return es


# ══════════════════════════════════════════════════════════════════════
#  4. Il documento
# ══════════════════════════════════════════════════════════════════════

_APICI = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def leggibile(testo: str) -> str:
    """La notazione da calcolatore riportata a quella del quaderno.

    Il testo degli esercizi si trascrive in notazione lineare (x^2, <=)
    perche' e' quella che il calcolo legge; nel documento da ricopiare
    deve tornare x², ≤, √.
    """
    t = re.sub(r"\^\(?(-?\d+)\)?", lambda m: m.group(1).translate(_APICI), testo)
    t = t.replace("<=", "≤").replace(">=", "≥").replace("!=", "≠")
    t = re.sub(r"\bsqrt\(", "√(", t)
    return t


def risultato_leggibile(testo: str) -> str:
    """Come leggibile(), e fra disuguaglianze "oppure" invece di ∪.

    Visto nella prova: "x < -2 ∪ -1 < x < 1". ∪ unisce insiemi, cioe'
    intervalli; fra disuguaglianze si scrive "oppure" (o ∨), e un
    risultato scritto male a scuola e' un risultato sbagliato.
    """
    t = leggibile(testo)
    if "∪" in t and re.search(r"[<>≤≥]", t):
        t = re.sub(r"\s*∪\s*", "  oppure  ", t)
    return t


def cartella_documenti() -> Path:
    """Documenti dell'utente, anche se Windows l'ha spostata su OneDrive."""
    try:
        from win32com.shell import shell, shellcon  # pyright: ignore[reportMissingModuleSource]
        return Path(shell.SHGetFolderPath(0, shellcon.CSIDL_PERSONAL, 0, 0))
    except Exception:
        return Path.home() / "Documents"


def nome_file(materia: str, giorno: date | None, cartella: Path) -> Path:
    base = f"{(giorno or date.today()).isoformat()} {materia.strip().capitalize() or 'Compiti'}"
    base = re.sub(r'[<>:"/\\|?*]', "", base)
    percorso = cartella / f"{base}.docx"
    n = 2
    while percorso.exists():
        percorso = cartella / f"{base} ({n}).docx"
        n += 1
    return percorso


def scrivi_documento(esercizi: list[Esercizio], materia: str, consegna: str,
                     giorno: date | None, cartella: Path | None = None) -> Path:
    from docx import Document
    from docx.shared import Pt, RGBColor

    cartella = cartella or cartella_documenti() / CARTELLA
    cartella.mkdir(parents=True, exist_ok=True)
    doc = Document()
    per = f" — per {giorno.strftime('%d/%m/%Y')}" if giorno else ""
    doc.add_heading(f"Compiti di {materia.strip().capitalize() or 'scuola'}{per}", level=0)
    if consegna:
        p = doc.add_paragraph()
        p.add_run("Consegna: ").bold = True
        p.add_run(consegna)

    def nota(testo: str, colore: RGBColor) -> None:
        run = doc.add_paragraph().add_run(testo)
        run.italic = True
        run.font.size = Pt(9)
        run.font.color.rgb = colore

    for es in esercizi:
        doc.add_heading(f"Pag. {es.pagina} — Esercizio {es.numero}", level=1)
        if not es.trovato:
            nota(es.problema or f"Non l'ho trovato a pagina {es.pagina}.", RGBColor(0xB0, 0x40, 0x00))
            continue
        testo = doc.add_paragraph()
        if es.consegna_gruppo:
            testo.add_run(es.consegna_gruppo + " ").italic = True
        testo.add_run(leggibile(es.testo)).italic = True
        if not es.completo:
            nota("Il testo sembrava tagliato dal bordo della pagina: controllalo sul libro.",
                 RGBColor(0xB0, 0x40, 0x00))
        if es.problema:
            nota(es.problema, RGBColor(0xB0, 0x40, 0x00))
            continue
        doc.add_heading("Svolgimento", level=2)
        for passo in es.svolgimento:
            doc.add_paragraph(leggibile(passo), style="List Number")
        risultato = doc.add_paragraph()
        risultato.add_run("Risultato: ").bold = True
        risultato.add_run(risultato_leggibile(es.risultato)).bold = True
        if es.verificato:
            nota("✓ Risultato calcolato e verificato con il calcolo simbolico.", RGBColor(0x2E, 0x7D, 0x32))
        else:
            nota("⚠ Non verificato con il calcolo simbolico: ricontrolla i passaggi prima di consegnarlo.",
                 RGBColor(0xB0, 0x40, 0x00))

    percorso = nome_file(materia, giorno, cartella)
    doc.save(str(percorso))
    return percorso


# ══════════════════════════════════════════════════════════════════════
#  Il lavoro intero
# ══════════════════════════════════════════════════════════════════════

Fotografo = Callable[[int], "bytes | None"]


def svolgi(consegna: str, materia: str, giorno: date | None, fotografa_pagina: Fotografo,
           cartella: Path | None = None, avanzamento: Callable[[str], None] | None = None) -> tuple[Path, str]:
    """Legge, risolve e scrive. (percorso del file, riassunto da dire)."""
    rif = [r for r in riferimenti(consegna) if r.numeri]
    if not rif:
        raise CompitiError("nella consegna non ci sono esercizi con pagina e numero da svolgere")
    totale = sum(len(r.numeri) for r in rif)
    if totale > ESERCIZI_MASSIMI:
        raise CompitiError(f"sono {totale} esercizi: troppi per farli in una volta, dimmi quali")

    esercizi: list[Esercizio] = []
    for r in rif:
        png = fotografa_pagina(r.pagina)
        if png is None:
            raise CompitiError(f"non riesco a vedere pagina {r.pagina} nel libro")
        trovati = leggi_esercizi(png, r.pagina, r.numeri)
        mancanti = [n for n in r.numeri if n not in trovati]
        if mancanti:
            # Un esercizio che comincia in fondo alla pagina finisce
            # spesso in quella dopo, e i numeri alti di una consegna
            # stanno spesso gia' li'.
            dopo = fotografa_pagina(r.pagina + 1)
            if dopo is not None:
                for numero, es in leggi_esercizi(dopo, r.pagina + 1, mancanti).items():
                    trovati[numero] = es
        for numero in r.numeri:
            esercizi.append(trovati.get(numero) or Esercizio(
                r.pagina, numero, problema=f"Non l'ho trovato né a pagina {r.pagina} né alla successiva."))

    for i, es in enumerate(esercizi, 1):
        if not es.trovato:
            continue
        if avanzamento is not None:
            avanzamento(f"esercizio {es.numero} ({i} di {len(esercizi)})")
        try:
            risolvi_esercizio(es, materia, indicazioni=consegna)
        except ModelliOccupati:
            raise
        except (RiassuntoError, CompitiError) as e:
            es.problema = f"Non sono riuscito a risolverlo: {e}"

    percorso = scrivi_documento(esercizi, materia, consegna, giorno, cartella)
    fatti = [e for e in esercizi if e.trovato and not e.problema]
    verificati = sum(e.verificato for e in fatti)
    riassunto = f"Ho svolto {len(fatti)} esercizi su {len(esercizi)}"
    if fatti:
        riassunto += (f", {verificati} con il risultato verificato dal calcolo"
                      + (f" e {len(fatti) - verificati} da ricontrollare" if verificati < len(fatti) else ""))
    problemi = [f"{e.numero}: {e.problema.rstrip('.')}" for e in esercizi if e.problema]
    if problemi:
        riassunto += ". Problemi: " + "; ".join(problemi)
    return percorso, riassunto + f". File: {percorso.name}, nella cartella Documenti\\{CARTELLA}."


def apri_file(percorso: Path) -> None:
    try:
        os.startfile(str(percorso))  # type: ignore[attr-defined]
    except (OSError, AttributeError):
        pass
