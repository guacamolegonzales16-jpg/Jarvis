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
import threading
import time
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


# Quando tutti i modelli di Gemini sono pieni, un riassunto si arrende
# subito e lo dice: l'utente e' li' che aspetta. I compiti invece girano in
# sottofondo per minuti, e arrendersi a meta' per un minuto di traffico
# vorrebbe dire buttare le pagine gia' lette: si aspetta e si riprova.
# Visto il 2026-09-15: tutti e cinque pieni nello stesso momento.
ATTESE_MODELLI_OCCUPATI_S = (20.0, 30.0, 45.0, 60.0)
# Prima di riprovare gli esercizi rimasti indietro per lo stesso motivo.
PAUSA_PRIMA_DEI_RIMANDATI_S = 90.0


def genera_paziente(contenuto: Any, config: Any = None) -> str:
    for attesa in (*ATTESE_MODELLI_OCCUPATI_S, None):
        try:
            return genera(contenuto, config)
        except ModelliOccupati:
            if attesa is None:
                raise
            time.sleep(attesa)
    raise ModelliOccupati("modelli occupati")  # pragma: no cover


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
- 'risultato_libro' e' la soluzione stampata accanto all'esercizio, di solito
  fra parentesi quadre (per esempio [x ≤ -3 ∨ 0 ≤ x ≤ 3], [impossibile]):
  copiala senza parentesi, in notazione lineare ma lasciando ∨ ∧ ≠; vuota
  se non c'e'.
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
                            "risultato_libro": testo, "completo": gt.Schema(type=gt.Type.BOOLEAN)},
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
    # La soluzione stampata dal libro accanto all'esercizio, e se coincide
    # con il calcolo (None: non c'e', o non si e' potuta confrontare).
    risultato_libro: str = ""
    libro: bool | None = None


def leggi_esercizi(png: bytes, pagina: int, numeri: list[str]) -> dict[str, Esercizio]:
    """Gli esercizi trovati nella fotografia, per numero."""
    from google.genai import types as gt

    risposta = genera_paziente(
        [gt.Part.from_bytes(data=png, mime_type="image/png"),
         _ISTRUZIONI_LETTURA.format(numeri=", ".join(numeri))],
        gt.GenerateContentConfig(
            response_mime_type="application/json", response_schema=_schema_lettura(gt),
            temperature=0.0, media_resolution=gt.MediaResolution.MEDIA_RESOLUTION_HIGH))
    try:
        dati = json.loads(risposta)
    except ValueError:
        raise CompitiError("la lettura della pagina non ha dato una risposta leggibile") from None
    # L'ultima difesa contro la pagina sbagliata: se il numero stampato si
    # legge ed e' un altro, ci si ferma. Un esercizio 286 letto dalla pagina
    # sbagliata e' un compito diverso, risolto benissimo e consegnato male.
    visibile = re.sub(r"\D", "", str(dati.get("pagina_visibile") or ""))
    if visibile and int(visibile) != pagina:
        raise CompitiError(f"la fotografia mostra pagina {visibile}, non {pagina}: il lettore non è andato alla pagina giusta")
    trovati: dict[str, Esercizio] = {}
    for e in dati.get("esercizi") or []:
        numero = str(e.get("numero", "")).strip().lower().rstrip(".")
        if numero in numeri and str(e.get("testo", "")).strip():
            trovati[numero] = Esercizio(pagina, numero, str(e["testo"]).strip(),
                                        str(e.get("consegna_gruppo") or "").strip(),
                                        bool(e.get("completo", True)), True,
                                        risultato_libro=str(e.get("risultato_libro") or "").strip())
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
    piano = _json(genera_paziente(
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

    # Il secondo controllo, gratis: il libro stampa la soluzione accanto a
    # molti esercizi. Il calcolo e' esatto per il testo che ha ricevuto; se
    # il libro dice un'altra cosa, quasi sempre e' il testo a essere stato
    # letto male dalla fotografia (un esponente, un segno), e va detto.
    validi = [c for c in conti[:6] if str(c.get("azione", "")) in ("disequazione", "risolvi")]
    if es.risultato_libro and es.verificato and len(validi) == len(conti) == 1:
        from actions.matematica import confronta_soluzione
        es.libro = confronta_soluzione(str(validi[0].get("espressione", "")), es.risultato_libro)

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
    soluzione = _json(genera_paziente(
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
            if es.libro is True:
                nota(f"✓ Coincide anche con la soluzione stampata sul libro: {leggibile(es.risultato_libro)}",
                     RGBColor(0x2E, 0x7D, 0x32))
            elif es.libro is False:
                nota(f"⚠ ATTENZIONE: il libro riporta {leggibile(es.risultato_libro)}, che non coincide. "
                     "Probabilmente il testo dell'esercizio è stato letto male: confrontalo con il libro "
                     "prima di ricopiarlo.", RGBColor(0xC0, 0x20, 0x20))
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

    # Un esercizio che non si risolve perche' Gemini e' pieno si mette da
    # parte, e si va avanti. Prima l'errore faceva saltare tutto: visto sul
    # compito vero, cinque esercizi risolti su sei e dieci minuti buttati,
    # nessun file. Quelli messi da parte si riprovano alla fine, dopo una
    # pausa; se ancora non va, il file si scrive lo stesso e lo dice.
    rimandati: list[Esercizio] = []
    for i, es in enumerate(esercizi, 1):
        if not es.trovato:
            continue
        if avanzamento is not None:
            avanzamento(f"esercizio {es.numero} ({i} di {len(esercizi)})")
        try:
            risolvi_esercizio(es, materia, indicazioni=consegna)
        except ModelliOccupati:
            rimandati.append(es)
        except (RiassuntoError, CompitiError) as e:
            es.problema = f"Non sono riuscito a risolverlo: {e}"
    if rimandati:
        if avanzamento is not None:
            avanzamento(f"Gemini è pieno: riprovo fra poco {len(rimandati)} esercizi")
        time.sleep(PAUSA_PRIMA_DEI_RIMANDATI_S)
        for es in rimandati:
            try:
                risolvi_esercizio(es, materia, indicazioni=consegna)
            except ModelliOccupati:
                es.problema = ("Gemini era troppo occupato per risolverlo: rilancia i compiti più tardi "
                               "per completarlo")
            except (RiassuntoError, CompitiError) as e:
                es.problema = f"Non sono riuscito a risolverlo: {e}"

    percorso = scrivi_documento(esercizi, materia, consegna, giorno, cartella)
    fatti = [e for e in esercizi if e.trovato and not e.problema]
    verificati = sum(e.verificato for e in fatti)
    riassunto = f"Ho svolto {len(fatti)} esercizi su {len(esercizi)}"
    if fatti:
        riassunto += (f", {verificati} con il risultato verificato dal calcolo"
                      + (f" e {len(fatti) - verificati} da ricontrollare" if verificati < len(fatti) else ""))
    col_libro = sum(e.libro is True for e in fatti)
    contro_libro = [e.numero for e in fatti if e.libro is False]
    if col_libro:
        riassunto += f"; {col_libro} coincidono anche con la soluzione del libro"
    if contro_libro:
        riassunto += (f"; ATTENZIONE, per {', '.join(contro_libro)} il libro riporta un'altra soluzione: "
                      "probabilmente il testo è stato letto male, va controllato")
    problemi = [f"{e.numero}: {e.problema.rstrip('.')}" for e in esercizi if e.problema]
    if problemi:
        riassunto += ". Problemi: " + "; ".join(problemi)
    return percorso, riassunto + f". File: {percorso.name}, nella cartella Documenti\\{CARTELLA}."


def apri_file(percorso: Path) -> None:
    try:
        os.startfile(str(percorso))  # type: ignore[attr-defined]
    except (OSError, AttributeError):
        pass


# ══════════════════════════════════════════════════════════════════════
#  Lo strumento (lo chiama main.py in due tempi)
# ══════════════════════════════════════════════════════════════════════

@dataclass
class Preparato:
    materia: str
    consegna: str
    giorno: date | None
    esercizi: int


_in_corso = threading.Lock()


def consegne_dal_registro(materia: str, giorno: date | None) -> list[str]:
    """Il testo dei compiti di quella materia, dal registro.

    Con il giorno: quelli da consegnare quel giorno. Senza: quelli dei
    prossimi sette giorni.
    """
    import actions.classeviva_control as CV

    if not CV.is_linked():
        raise CompitiError("il registro ClasseViva non è collegato, quindi non so quali sono i compiti: dimmi "
                           "pagina e numeri degli esercizi")
    try:
        inizio, fine = CV._intervallo(giorno.isoformat() if giorno else "",
                                      giorno.isoformat() if giorno else "", "")
        eventi = CV._con_consegne(CV._agenda(inizio, fine), inizio, fine)
    except CV.ClasseVivaError as e:
        raise CompitiError(str(e)) from None
    testi = []
    for e in eventi:
        g = CV._data(e.get("evtDatetimeBegin"))
        if (e.get("evtCode") == CV.CODICE_COMPITI and g is not None and inizio <= g <= fine
                and CV.materia_corrisponde(materia, e.get("subjectDesc"))):
            testi.append(CV._testo_evento(e))
    return testi


def prepara(parameters: dict | None) -> Preparato | str:
    """La parte veloce: cosa c'e' da fare. Oppure perche' non si puo'."""
    import actions.classeviva_control as CV

    args = parameters or {}
    materia = str(args.get("materia", "") or "").strip()
    if not materia:
        return "Di quale materia sono i compiti?"
    giorno = CV.data_richiesta(args.get("giorno"))
    consegna = str(args.get("consegna", "") or "").strip()
    if _in_corso.locked():
        return "Sto già facendo dei compiti: aspetta che finisca quelli."
    if not consegna:
        try:
            testi = consegne_dal_registro(materia, giorno)
        except CompitiError as e:
            return f"Non posso partire: {e}."
        quando = f"per {CV.giorno_detto(giorno)}" if giorno else "nei prossimi sette giorni"
        if not testi:
            return f"Nel registro non ci sono compiti di {materia} {quando}."
        con_esercizi = [t for t in testi if any(r.numeri for r in riferimenti(t))]
        if not con_esercizi:
            return (f"I compiti di {materia} {quando} non indicano esercizi con pagina e numero "
                    f"(dicono: «{' / '.join(testi)[:200]}»): non c'è niente da svolgere dal libro.")
        consegna = " ; ".join(con_esercizi)
    rif = [r for r in riferimenti(consegna) if r.numeri]
    totale = sum(len(r.numeri) for r in rif)
    if not totale:
        return f"In «{consegna}» non trovo pagina e numero degli esercizi."
    if totale > ESERCIZI_MASSIMI:
        return f"Sono {totale} esercizi: troppi per farli in una volta sola. Dimmi quali."
    return Preparato(materia, consegna, giorno, totale)


def esegui(prep: Preparato, avanzamento: Callable[[str], None] | None = None) -> str:
    """La parte lenta: sfoglia, risolve, scrive e apre il file. Il riassunto da dire."""
    from actions.lettore_zanichelli import Lettore, LettoreError

    if not _in_corso.acquire(blocking=False):
        return "Sto già facendo dei compiti: aspetta che finisca quelli."
    try:
        percorso, riassunto = svolgi(prep.consegna, prep.materia, prep.giorno,
                                     Lettore(prep.materia).pagina, avanzamento=avanzamento)
        apri_file(percorso)
        return riassunto + " L'ho aperto."
    except (CompitiError, LettoreError, RiassuntoError) as e:
        return f"Non sono riuscito a fare i compiti di {prep.materia}: {str(e).rstrip('.')}."
    finally:
        _in_corso.release()
