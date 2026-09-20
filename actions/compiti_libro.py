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
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable

from actions.lettore_libri import Tempi, misura
from actions.libri import Libro, LibriError, pagina_vicina, parti_pagina
from actions.libri import scegli as scegli_libro
from actions.riassunto import ModelliOccupati, QuotaFinita, RiassuntoError, genera

# Oltre questi esercizi in una volta sola, e' un capitolo e non un compito:
# si chiede prima di passarci dieci minuti.
ESERCIZI_MASSIMI = 30

CARTELLA = "V.O.I.D. Compiti"


class CompitiError(RuntimeError):
    """Errore con un messaggio già comprensibile all'utente."""


# Quando tutti i modelli di Gemini sono pieni, un riassunto si arrende
# subito e lo dice: l'utente e' li' che aspetta. I compiti invece girano in
# sottofondo, e arrendersi a meta' per un minuto di traffico vorrebbe dire
# buttare le pagine gia' lette: si aspetta e si riprova. Visto il
# 2026-09-15: tutti e cinque pieni nello stesso momento. La quota del
# giorno finita invece non torna fra un minuto: li' ci si ferma subito.
ATTESE_MODELLI_OCCUPATI_S = (8.0, 15.0, 30.0, 60.0)
# Prima di riprovare gli esercizi rimasti indietro per lo stesso motivo.
PAUSA_PRIMA_DEI_RIMANDATI_S = 45.0

# LA VELOCITA' E LA QUOTA SONO LA STESSA COSA
# La prima versione faceva due richieste a Gemini per esercizio (il piano
# dei conti, poi lo svolgimento), una dopo l'altra: sei esercizi erano
# quindici richieste in fila, dieci minuti, e sul piano gratuito la quota
# e' di 20 richieste al giorno per modello — un compito solo la finiva.
# Ora il piano si chiede insieme alla lettura della pagina, le due pagine
# affiancate si leggono in una richiesta, gli svolgimenti si scrivono a
# gruppi e i gruppi partono insieme: sei esercizi sono tre o quattro
# richieste, quasi tutte in parallelo.
# MISURATO sul compito vero (pag 1118-1119, sei disequazioni) il
# 2026-09-15 con Claude Sonnet: 62 secondi dall'inizio al file aperto —
# 33 per aprire laZ Ebook, sfogliare e leggere le due pagine, 27 per i due
# gruppi di svolgimenti in parallelo. Sei esercizi su sei, tutti col
# risultato verificato e coincidente con quello stampato sul libro. Prima:
# dieci minuti e nessun file.
ESERCIZI_PER_RICHIESTA = 3
# Quattro alla volta (erano tre): le richieste di scrittura aspettano
# Gemini, non la CPU, e con due pagine lette insieme la quarta corsia
# evita che l'ultimo gruppo aspetti in coda. Piu' di quattro la quota
# gratuita non le regge: arrivano i 429 dei troppi al minuto.
LAVORI_IN_PARALLELO = 4


def _paziente(chiedi: Callable[[], str]) -> str:
    for attesa in (*ATTESE_MODELLI_OCCUPATI_S, None):
        try:
            return chiedi()
        except QuotaFinita:
            raise
        except ModelliOccupati:
            if attesa is None:
                raise
            time.sleep(attesa)
    raise ModelliOccupati("modelli occupati")  # pragma: no cover


def genera_paziente(contenuto: Any, config: Any = None) -> str:
    return _paziente(lambda: genera(contenuto, config))


def _configurazione(gt: Any, schema: Any, temperatura: float, veloce: bool, **altro: Any) -> Any:
    """JSON con schema; `veloce` = ragionamento corto.

    Trascrivere una pagina o riscrivere passaggi attorno a un risultato gia'
    calcolato non chiede di pensare a lungo, e il pensiero dei modelli
    Gemini 3 e' la parte piu' lenta della risposta. Chi deve risolvere un
    esercizio da solo, senza il calcolo, invece pensa quanto vuole.
    """
    config = gt.GenerateContentConfig(response_mime_type="application/json", response_schema=schema,
                                      temperature=temperatura, **altro)
    if veloce:
        config.thinking_config = gt.ThinkingConfig(thinking_level=gt.ThinkingLevel.LOW)
    return config


# ── Il modello lo sceglie l'utente, prima di cominciare ──────────────
# Gemini e' gratis ma ha la quota del giorno; Claude passa da Claude Code e
# consuma i limiti dell'abbonamento Pro (actions/claude_code.py). Il
# calcolo e la verifica restano a matematica con tutti e due: cambia chi
# legge la pagina e chi scrive i passaggi, non chi garantisce il risultato.
MOTORI = {"gemini": "Gemini", "claude_sonnet": "Claude Sonnet", "claude_opus": "Claude Opus"}
_CLAUDE = {"claude_sonnet": "sonnet", "claude_opus": "opus"}


def motore_detto(detto: Any) -> str | None:
    """"claude", "Sonnet", "opus", "gemini" → la chiave di MOTORI; None se non si capisce."""
    t = re.sub(r"[^a-z]", "", str(detto or "").lower())
    if not t:
        return None
    if "opus" in t:
        return "claude_opus"
    if "sonnet" in t or "claude" in t:
        return "claude_sonnet"
    if "gemini" in t or "google" in t:
        return "gemini"
    return None


_FORMA_JSON = "\n\nRispondi SOLO con un oggetto JSON di questa forma, senza altro testo:\n{forma}"


def chiedi_json(motore: str, parti: list[str | bytes], schema: Callable[[Any], Any], forma: str,
                temperatura: float, veloce: bool, alta_risoluzione: bool = False) -> dict[str, Any]:
    """Testo e immagini al modello scelto; la risposta come dizionario.

    Gemini riceve lo schema JSON e lo rispetta per costruzione; Claude Code
    non ha lo schema, e riceve la forma della risposta scritta in fondo.
    """
    if motore in _CLAUDE:
        from actions import claude_code

        ultima = f"{parti[-1]}{_FORMA_JSON.format(forma=forma)}"
        # Senza schema, un JSON lungo puo' uscire rotto (una parentesi
        # sbagliata in dodicimila caratteri): si richiede una volta sola.
        for tentativo in (1, 2):
            testo = _paziente(lambda: claude_code.chiedi([*parti[:-1], ultima], _CLAUDE[motore]))
            try:
                return claude_code.json_da(testo)
            except RiassuntoError:
                if tentativo == 2:
                    raise
        raise RiassuntoError("Claude non ha risposto con i dati richiesti")  # pragma: no cover
    from google.genai import types as gt

    contenuto = [gt.Part.from_bytes(data=p, mime_type="image/png") if isinstance(p, bytes) else p for p in parti]
    altro = {"media_resolution": gt.MediaResolution.MEDIA_RESOLUTION_HIGH} if alta_risoluzione else {}
    return _json(genera_paziente(contenuto if len(contenuto) > 1 else contenuto[0],
                                 _configurazione(gt, schema(gt), temperatura, veloce, **altro)))


# ══════════════════════════════════════════════════════════════════════
#  1. La consegna: quali pagine, quali esercizi
# ══════════════════════════════════════════════════════════════════════

@dataclass
class Riferimento:
    # L'etichetta della pagina come si scrive nel lettore: "1118", "B24".
    pagina: str
    numeri: list[str] = field(default_factory=list)


# "pag 1118", "pag. 40", "pagina 12", "pagg. 40-41", "p. 88", "pag3",
# e anche "pag B24" — Biologia.azzurro numera le pagine per sezione.
_PAGINA = re.compile(r"\b(?:pag(?:ina|g)?|p)\.?\s*([A-Za-z]?\d{1,4})(?:\s*[-–]\s*([A-Za-z]?\d{1,4}))?",
                     re.IGNORECASE)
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
        prima = parti_pagina(m.group(1))
        if prima is None:
            continue
        ultima = parti_pagina(m.group(2)) if m.group(2) else None
        if ultima is not None and not numeri and ultima[0] in ("", prima[0]) and 0 <= ultima[1] - prima[1] < 10:
            # "pagg. 40-41" senza esercizi: due pagine da studiare.
            fuori.extend(Riferimento(f"{prima[0]}{n}") for n in range(prima[1], ultima[1] + 1))
            continue
        fuori.append(Riferimento(f"{prima[0]}{prima[1]}", list(dict.fromkeys(numeri))))
    # La stessa pagina nominata due volte si unisce. Visto su una consegna
    # vera: "pag 1118 n 286, n 292 (sostituzione t=x^2 vedi fondamentali
    # pag 1118 b), n 302, 303" — il rimando fra parentesi spezzava la
    # pagina in due, e la si sarebbe fotografata due volte.
    unite: dict[str, Riferimento] = {}
    for r in fuori:
        if r.pagina in unite:
            unite[r.pagina].numeri.extend(n for n in r.numeri if n not in unite[r.pagina].numeri)
        else:
            unite[r.pagina] = r
    return list(unite.values())


# ══════════════════════════════════════════════════════════════════════
#  2. Leggere gli esercizi dalla pagina
# ══════════════════════════════════════════════════════════════════════

_AZIONI_CALCOLO = ("disequazione", "risolvi", "sistema", "deriva", "integra", "limite",
                   "calcola", "semplifica", "fattorizza", "espandi")

_REGOLE_CONTI = """per ogni conto (uno per ogni punto a), b)... o uno solo) scegli l'azione
fra: {azioni}, e scrivi l'espressione in notazione lineare, pronta per un
calcolatore simbolico: x^2, sqrt(x), (x+1)/(x-2), |x|, <=, >=; i sistemi
con ';'. Esempi: disequazione "x^4-5x^2+4>0"; risolvi "x^2-5x+6=0";
sistema "x^2-4>0; x<5"; deriva "x^2 sin(x)"; integra "x e^x". Se
l'esercizio non si riduce a conti di questo tipo (problema a parole da
impostare, geometria, teoria, dimostrazione, un'altra materia), lista vuota."""

_ISTRUZIONI_LETTURA = """{immagini} di un libro di scuola, aperto nel lettore digitale. Cerca gli
esercizi con questi numeri: {numeri}.

Per ognuno trascrivi il testo ESATTAMENTE com'e' scritto:
- la matematica in notazione lineare: x^2, sqrt(x), (x+1)/(x-2), |x|, <=, >=;
- se l'esercizio ha punti a), b), c), trascrivili tutti;
- 'consegna_gruppo' e' l'istruzione comune scritta sopra un gruppo di
  esercizi e che vale anche per questo (per esempio "Risolvi le seguenti
  disequazioni."): se c'e', copiala; se il testo dell'esercizio basta da
  solo, lasciala vuota;
- completo=false se il testo e' tagliato dal bordo o continua oltre le
  pagine che vedi;
- se un numero non c'e', non inventarlo: mettilo in 'non_trovati'.
- 'risultato_libro' e' la soluzione stampata accanto all'esercizio, di solito
  fra parentesi quadre (per esempio [x ≤ -3 ∨ 0 ≤ x ≤ 3], [impossibile]):
  copiala senza parentesi, in notazione lineare ma lasciando ∨ ∧ ≠; vuota
  se non c'e'.
- 'immagine' e' il numero dell'immagine in cui l'esercizio comincia.
- 'conti' sono i conti per risolverlo: {regole_conti}
- 'svolgimento' e 'risultato': risolvilo anche, gia' che lo stai leggendo.
  Lo svolgimento e' un elenco di passaggi, ognuno una riga o due, col metodo
  che si usa a scuola (per le disequazioni: tutto a primo membro,
  scomposizione, zeri, studio del segno, soluzione); matematica leggibile e
  non codice: x², √x, ≤, ≥, ∪, frazioni come (x+1)/(x−2); niente markdown.
  In 'risultato' la sola soluzione finale. Se non sai risolverlo o il testo
  e' incompleto, lascia vuoti tutti e due invece di inventare: verranno
  richiesti a parte.
'pagina_visibile' e' il numero di pagina stampato sulla prima immagine, se si
legge; 'pagina_visibile_2' quello della seconda, se c'e'."""


def _schema_conti(gt: Any) -> Any:
    return gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(
        type=gt.Type.OBJECT,
        properties={"punto": gt.Schema(type=gt.Type.STRING),
                    "azione": gt.Schema(type=gt.Type.STRING, enum=list(_AZIONI_CALCOLO)),
                    "espressione": gt.Schema(type=gt.Type.STRING)},
        required=["azione", "espressione"]))


def _schema_lettura(gt: Any) -> Any:
    testo = gt.Schema(type=gt.Type.STRING)
    return gt.Schema(
        type=gt.Type.OBJECT,
        properties={
            "pagina_visibile": gt.Schema(type=gt.Type.STRING, nullable=True),
            "pagina_visibile_2": gt.Schema(type=gt.Type.STRING, nullable=True),
            "esercizi": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(
                type=gt.Type.OBJECT,
                properties={"numero": testo, "testo": testo, "consegna_gruppo": testo,
                            "risultato_libro": testo, "completo": gt.Schema(type=gt.Type.BOOLEAN),
                            "immagine": gt.Schema(type=gt.Type.INTEGER), "conti": _schema_conti(gt),
                            "svolgimento": gt.Schema(type=gt.Type.ARRAY, items=testo),
                            "risultato": testo},
                required=["numero", "testo", "completo", "conti"])),
            "non_trovati": gt.Schema(type=gt.Type.ARRAY, items=testo),
        },
        required=["esercizi", "non_trovati"],
    )


@dataclass
class Esercizio:
    pagina: str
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
    # I conti decisi leggendo la pagina (None: non ancora decisi) e le
    # righe "Soluzione" esatte che il calcolo ne ha ricavato.
    conti: list[dict[str, str]] | None = None
    esatte: list[str] = field(default_factory=list)
    # Lo svolgimento che il modello ha proposto GIA' nella lettura, prima
    # che il calcolatore dicesse la sua. Si tiene da parte finche' non e'
    # stato confrontato col calcolo: vedi accetta_proposta().
    proposta: list[str] = field(default_factory=list)
    risultato_proposto: str = ""


def _conti_validi(grezzi: Any) -> list[dict[str, str]]:
    fuori = []
    for c in grezzi if isinstance(grezzi, list) else []:
        if not isinstance(c, dict):
            continue
        azione, espressione = str(c.get("azione", "")), str(c.get("espressione", "")).strip()
        if azione in _AZIONI_CALCOLO and espressione:
            fuori.append({"punto": str(c.get("punto") or "").strip(), "azione": azione,
                          "espressione": espressione})
    return fuori


def _numero_stampato(dati: dict[str, Any], chiave: str, atteso: str) -> None:
    # L'ultima difesa contro la pagina sbagliata: se il numero stampato si
    # legge ed e' un altro, ci si ferma. Un esercizio 286 letto dalla pagina
    # sbagliata e' un compito diverso, risolto benissimo e consegnato male.
    # La lettera della sezione ("B24") conta solo se il modello l'ha letta:
    # spesso trascrive il numero e basta.
    visibile = parti_pagina(str(dati.get(chiave) or "").strip())
    voluta = parti_pagina(atteso)
    if visibile is None or voluta is None:
        return
    if visibile[1] != voluta[1] or (visibile[0] and visibile[0] != voluta[0]):
        detta = f"{visibile[0]}{visibile[1]}"
        raise CompitiError(f"la fotografia mostra pagina {detta}, non {atteso}: il lettore non è andato alla "
                           "pagina giusta")


_FORMA_LETTURA = ('{"pagina_visibile": "1118 oppure null", "pagina_visibile_2": "1119 oppure null", '
                  '"esercizi": [{"numero": "286", "testo": "...", "consegna_gruppo": "", "risultato_libro": "", '
                  '"completo": true, "immagine": 1, "conti": [{"punto": "", "azione": "disequazione", '
                  '"espressione": "..."}]}], "non_trovati": []}')


def leggi_esercizi(png: bytes, pagina: str, numeri: list[str],
                   accanto: tuple[str, bytes] | None = None, motore: str = "gemini") -> dict[str, Esercizio]:
    """Gli esercizi trovati nella fotografia, per numero, con i loro conti.

    `accanto` e' la pagina affiancata (quella di destra, gia' sullo
    schermo): si legge nella stessa richiesta, perche' un esercizio che
    comincia in fondo a sinistra finisce spesso in cima a destra, e i
    numeri alti di una consegna stanno spesso gia' li'.
    """
    parti: list[str | bytes] = [png]
    if accanto is not None:
        parti += [f"Immagine 1: pagina {pagina}.", accanto[1], f"Immagine 2: pagina {accanto[0]}."]
    immagini = ("Queste sono le fotografie di due pagine affiancate" if accanto is not None
                else "Questa e' la fotografia di una pagina")
    parti.append(_ISTRUZIONI_LETTURA.format(
        immagini=immagini, numeri=", ".join(numeri),
        regole_conti=_REGOLE_CONTI.format(azioni=", ".join(_AZIONI_CALCOLO))))
    dati = chiedi_json(motore, parti, _schema_lettura, _FORMA_LETTURA, 0.0, veloce=True, alta_risoluzione=True)
    _numero_stampato(dati, "pagina_visibile", pagina)
    if accanto is not None:
        _numero_stampato(dati, "pagina_visibile_2", accanto[0])
    trovati: dict[str, Esercizio] = {}
    for e in dati.get("esercizi") or []:
        if not isinstance(e, dict):
            continue
        numero = str(e.get("numero", "")).strip().lower().rstrip(".")
        if numero in numeri and str(e.get("testo", "")).strip():
            dove = accanto[0] if accanto is not None and e.get("immagine") == 2 else pagina
            trovati[numero] = Esercizio(
                dove, numero, str(e["testo"]).strip(),
                str(e.get("consegna_gruppo") or "").strip(),
                bool(e.get("completo", True)), True,
                risultato_libro=str(e.get("risultato_libro") or "").strip(),
                conti=_conti_validi(e["conti"]) if "conti" in e else None,
                proposta=[str(r).strip() for r in e.get("svolgimento") or [] if str(r).strip()],
                risultato_proposto=str(e.get("risultato") or "").strip())
    return trovati


# ══════════════════════════════════════════════════════════════════════
#  3. Risolvere: il conto lo fa matematica, i passaggi li scrive il modello
# ══════════════════════════════════════════════════════════════════════

_ISTRUZIONI_PIANO = """Esercizio di {materia}.
{consegna}Testo: {testo}

Decidi quali conti servono per risolverlo: {regole_conti}"""

_ISTRUZIONI_SOLUZIONE = """Scrivi lo svolgimento completo di {quali} di {materia}, come
lo scriverebbe sul quaderno un bravo studente di liceo italiano.
{indicazioni}
{esercizi}

Regole:
- per ogni esercizio, in 'numero' il suo numero come e' scritto qui sopra;
- lo svolgimento e' un elenco di passaggi, ognuno una riga o due, con il
  metodo che si usa a scuola (per le disequazioni: tutto a primo membro,
  scomposizione, zeri, studio del segno, soluzione);
- matematica leggibile, non codice: x², √x, ≤, ≥, ∪, frazioni come (x+1)/(x−2);
- niente markdown, niente asterischi;
- dove ci sono risultati ESATTI del calcolatore, il risultato finale DEVE
  essere esattamente quello, riscritto in notazione leggibile: non
  cambiarlo e non ricalcolarlo;
- dove non ci sono, risolvilo tu con cura; se non sei sicuro di un
  passaggio o il testo e' incompleto, dillo nello svolgimento invece di
  inventare."""


_FORMA_PIANO = '{"conti": [{"punto": "", "azione": "disequazione", "espressione": "..."}]}'
_FORMA_SOLUZIONI = ('{"esercizi": [{"numero": "286", "svolgimento": ["primo passaggio", "secondo passaggio"], '
                    '"risultato": "..."}]}')


def _schema_piano(gt: Any) -> Any:
    return gt.Schema(type=gt.Type.OBJECT, properties={"conti": _schema_conti(gt)}, required=["conti"])


def _schema_soluzioni(gt: Any) -> Any:
    return gt.Schema(type=gt.Type.OBJECT, properties={
        "esercizi": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.OBJECT, properties={
            "numero": gt.Schema(type=gt.Type.STRING),
            "svolgimento": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.STRING)),
            "risultato": gt.Schema(type=gt.Type.STRING)},
            required=["numero", "svolgimento", "risultato"]))},
        required=["esercizi"])


def _json(testo: str) -> dict[str, Any]:
    try:
        dati = json.loads(testo)
    except ValueError:
        raise CompitiError("il modello ha risposto con qualcosa che non si legge") from None
    return dati if isinstance(dati, dict) else {}


def _calcolo_riuscito(uscita: str) -> bool:
    """matematica restituisce le spiegazioni degli errori come testo."""
    return bool(uscita) and ("Soluzione" in uscita or "Risultato" in uscita or "=" in uscita) \
        and not uscita.startswith(("Non riesco", "Il conto non", "Non conosco", "Non trovo", "Per verificare"))


def _consegna(es: Esercizio) -> str:
    return f"Consegna del gruppo: {es.consegna_gruppo}\n" if es.consegna_gruppo else ""


def _indicazioni(indicazioni: str) -> str:
    """La consegna del docente cosi' com'e': dentro ci sono spesso i metodi
    da usare ("n 292, sostituzione t=x^2"), e uno svolgimento con un metodo
    diverso da quello chiesto e' un compito fatto a meta'."""
    if not indicazioni:
        return ""
    return ("Indicazioni del docente per i compiti (valgono per gli esercizi che nominano, per esempio "
            f"il metodo da usare): {indicazioni}\n")


def pianifica(es: Esercizio, materia: str, indicazioni: str = "", motore: str = "gemini") -> list[dict[str, str]]:
    """I conti, chiesti a parte: solo per chi non li ha avuti dalla lettura."""
    piano = chiedi_json(motore, [_ISTRUZIONI_PIANO.format(
        materia=materia or "matematica", consegna=_consegna(es) + _indicazioni(indicazioni), testo=es.testo,
        regole_conti=_REGOLE_CONTI.format(azioni=", ".join(_AZIONI_CALCOLO)))],
        _schema_piano, _FORMA_PIANO, 0.0, veloce=True)
    return _conti_validi(piano.get("conti"))


def calcola_esercizio(es: Esercizio, calcola: Callable[[str, str], str] | None = None) -> Esercizio:
    """Fa i conti decisi per l'esercizio: calcolo, verificato, esatte, libro."""
    if calcola is None:
        from actions.matematica import matematica

        def calcolo_vero(azione: str, espressione: str) -> str:
            return matematica({"action": azione, "expression": espressione})

        calcola = calcolo_vero

    conti = (es.conti or [])[:6]
    uscite: list[str] = []
    soluzioni_esatte: list[str] = []
    riusciti = 0
    for conto in conti:
        uscita = calcola(conto["azione"], conto["espressione"])
        punto = f"Punto {conto['punto']}: " if conto.get("punto") else ""
        uscite.append(f"{punto}{conto['azione']} «{conto['espressione']}»\n{uscita}")
        riusciti += _calcolo_riuscito(uscita) and "⚠" not in uscita
        finali = [r.split(": ", 1)[1] for r in uscita.splitlines()
                  if r.startswith("Soluzione") and ": " in r]
        if finali:
            soluzioni_esatte.append(f"{punto}{finali[-1]}")
    es.calcolo = "\n\n".join(uscite)
    es.verificato = bool(conti) and riusciti == len(uscite) and riusciti > 0
    es.esatte = soluzioni_esatte if es.verificato and len(soluzioni_esatte) == len(uscite) else []

    # Il secondo controllo, gratis: il libro stampa la soluzione accanto a
    # molti esercizi. Il calcolo e' esatto per il testo che ha ricevuto; se
    # il libro dice un'altra cosa, quasi sempre e' il testo a essere stato
    # letto male dalla fotografia (un esponente, un segno), e va detto.
    validi = [c for c in conti if c["azione"] in ("disequazione", "risolvi")]
    if es.risultato_libro and es.verificato and len(validi) == len(conti) == 1:
        from actions.matematica import confronta_soluzione
        es.libro = confronta_soluzione(validi[0]["espressione"], es.risultato_libro)
    return es


def _blocco(es: Esercizio) -> str:
    if es.verificato:
        calcoli = ("Risultati ESATTI, calcolati e verificati da un calcolatore simbolico "
                   "(scomposizione, studio del segno e verifica compresi):\n" + es.calcolo)
    else:
        calcoli = ("Nessun risultato verificato dal calcolatore per questo esercizio: risolvilo tu."
                   + (f"\nTentativi del calcolatore, non riusciti:\n{es.calcolo}" if es.calcolo else ""))
    return f"=== Esercizio {es.numero} ===\n{_consegna(es)}Testo: {es.testo}\n{calcoli}\n"


def scrivi_soluzioni(esercizi: list[Esercizio], materia: str, indicazioni: str = "",
                     motore: str = "gemini") -> list[Esercizio]:
    """Scrive svolgimento e risultato di un gruppo, in una richiesta sola.

    Restituisce quelli che nella risposta mancano, da richiedere.
    """
    if not esercizi:
        return []
    quali = "questo esercizio" if len(esercizi) == 1 else "questi esercizi"
    risposta = chiedi_json(motore, [_ISTRUZIONI_SOLUZIONE.format(
        quali=quali, materia=materia or "matematica", indicazioni=_indicazioni(indicazioni),
        esercizi="\n".join(_blocco(es) for es in esercizi))],
        # Chi ha gia' il risultato esatto deve solo spiegarlo: pensa poco.
        _schema_soluzioni, _FORMA_SOLUZIONI, 0.2, veloce=all(es.verificato for es in esercizi))
    scritti = {str(s.get("numero", "")).strip().lower().rstrip("."): s
               for s in risposta.get("esercizi") or [] if isinstance(s, dict)}
    if len(esercizi) == 1 and len(scritti) == 1:
        # Uno chiesto, uno scritto: il numero ricopiato male non conta.
        scritti = {esercizi[0].numero: next(iter(scritti.values()))}
    mancanti = []
    for es in esercizi:
        s = scritti.get(es.numero)
        passi = [str(p).strip() for p in (s or {}).get("svolgimento") or [] if str(p).strip()]
        if s is None or not passi:
            mancanti.append(es)
            continue
        es.svolgimento = passi
        es.risultato = str(s.get("risultato") or "").strip()
        # Dove il calcolo ha scritto la sua riga "Soluzione", il risultato
        # del file e' quella, non la ricopiatura del modello: le istruzioni
        # gli dicono di non cambiarla, ma un'istruzione non e' una garanzia,
        # e un segno sbagliato nel risultato di un compito verificato
        # sarebbe il danno peggiore — porta la spunta verde.
        if es.esatte:
            es.risultato = ";  ".join(es.esatte)
    return mancanti


def accetta_proposta(es: Esercizio) -> bool:
    """Lo svolgimento proposto nella lettura regge al calcolo? Se sì lo tiene.

    PERCHE' ESISTE
    Prima ogni esercizio costava due richieste a Gemini: una per leggerlo
    dalla fotografia, una per scriverne lo svolgimento. Ma il modello che
    sta gia' guardando la pagina puo' risolverlo mentre lo trascrive, e
    quasi sempre la sua risposta e' la stessa a cui arriva il calcolatore.
    Quando coincidono, la seconda richiesta non serve: e' la meta' delle
    chiamate di rete in meno sul percorso piu' battuto.

    QUELLO CHE NON SI PERDE
    La verifica resta intera, e anzi conta di piu' di prima: prima il
    modello scriveva i passaggi ATTORNO al risultato esatto che gli veniva
    dato, quindi coincidere era scontato. Adesso risolve per conto suo,
    senza sapere cosa dira' SymPy, e il confronto e' fra due risposte
    indipendenti. Se non combaciano non si sceglie a caso: si butta la
    proposta e si passa dalla strada di prima, dove il risultato esatto
    viene dato al modello e lui ci scrive attorno lo svolgimento.

    Senza un calcolo riuscito non c'e' niente con cui confrontare: la
    proposta si scarta e l'esercizio va alla richiesta dedicata, che ha il
    ragionamento lungo acceso apposta per chi deve risolvere da solo.
    """
    if not es.proposta or not es.risultato_proposto:
        return False
    if not es.verificato or not es.esatte:
        # Niente calcolo verificato = niente confronto possibile.
        return False

    from actions.matematica import confronta_soluzione

    conti = es.conti or []
    confrontabili = [c for c in conti if c["azione"] in ("disequazione", "risolvi")]
    if len(conti) == 1 and len(confrontabili) == 1:
        # Il confronto vero: la risposta del modello e' equivalente alla
        # soluzione esatta dell'espressione? Lo decide SymPy, non il testo.
        if confronta_soluzione(confrontabili[0]["espressione"], es.risultato_proposto) is not True:
            return False
    elif _normalizza_risultato(";  ".join(es.esatte)) != _normalizza_risultato(es.risultato_proposto):
        # Piu' conti (o conti non confrontabili): resta il confronto sul
        # testo, che e' piu' severo — al minimo dubbio si riscrive.
        return False

    es.svolgimento = list(es.proposta)
    # Il risultato del file resta quello del calcolatore, come sempre: le
    # istruzioni al modello non sono una garanzia, e un segno sbagliato in
    # un risultato che porta la spunta verde e' il danno peggiore.
    es.risultato = ";  ".join(es.esatte)
    return True


def _normalizza_risultato(testo: str) -> str:
    """Un risultato ridotto all'osso, per confrontarne due scritti diversi."""
    import unicodedata

    t = unicodedata.normalize("NFKD", str(testo or "")).lower()
    sinonimi = {"≤": "<=", "≥": ">=", "∨": "o", "∧": "e", "∪": "o", "−": "-", "–": "-",
                "⁄": "/", "·": "*", "×": "*", "≠": "!="}
    for da, a in sinonimi.items():
        t = t.replace(da, a)
    return "".join(c for c in t if not c.isspace() and (c.isalnum() or c in "<>=!+-*/^().,;o"))


def risolvi_esercizio(es: Esercizio, materia: str,
                      calcola: Callable[[str, str], str] | None = None,
                      indicazioni: str = "", motore: str = "gemini") -> Esercizio:
    """Un esercizio da solo, dall'inizio: conti, calcolo, svolgimento."""
    if es.conti is None:
        es.conti = pianifica(es, materia, indicazioni, motore)
    calcola_esercizio(es, calcola)
    if scrivi_soluzioni([es], materia, indicazioni, motore):
        raise CompitiError("il modello non ha scritto lo svolgimento")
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
                     giorno: date | None, cartella: Path | None = None, libro: str = "") -> tuple[Path, Path | None]:
    """Scrive il Word e, accanto, il PDF. (percorso del .docx, percorso del .pdf).

    Il PDF non e' un vezzo: su questo computer Word non c'e', e il .docx
    lo si puo' solo mandare a qualcuno o aprirlo altrove. Il PDF invece si
    apre col visualizzatore di Windows. Se la libreria del PDF manca, il
    Word si scrive lo stesso e il PDF e' None.
    """
    cartella = cartella or cartella_documenti() / CARTELLA
    cartella.mkdir(parents=True, exist_ok=True)
    righe = righe_documento(esercizi, materia, consegna, giorno, libro)
    percorso = nome_file(materia, giorno, cartella)
    _scrivi_docx(righe, percorso)
    return percorso, scrivi_pdf(righe, percorso.with_suffix(".pdf"))


# Le righe di un documento: (tipo, testo). Lo stesso elenco diventa il
# Word e il PDF, cosi' i due non possono raccontare cose diverse.
Riga = tuple[str, str]

# Il colore di ogni tipo di nota, uguale nei due formati.
_VERDE = (0x2E, 0x7D, 0x32)
_ARANCIO = (0xB0, 0x40, 0x00)
_ROSSO = (0xC0, 0x20, 0x20)
_COLORI = {"nota_ok": _VERDE, "nota_attenzione": _ARANCIO, "nota_errore": _ROSSO}


def righe_documento(esercizi: list[Esercizio], materia: str, consegna: str,
                    giorno: date | None, libro: str = "") -> list[Riga]:
    """Il documento come elenco di righe, prima di diventare un file."""
    per = f" — per {giorno.strftime('%d/%m/%Y')}" if giorno else ""
    righe: list[Riga] = [("titolo", f"Compiti di {materia.strip().capitalize() or 'scuola'}{per}")]
    if consegna:
        righe.append(("campo", f"Consegna: {consegna}"))
    if libro:
        # Da quale libro: chi ricopia deve poter vedere a colpo d'occhio
        # che e' il volume giusto.
        righe.append(("campo", f"Libro: {libro}"))

    for es in esercizi:
        righe.append(("sezione", f"Pag. {es.pagina} — Esercizio {es.numero}"))
        if not es.trovato:
            righe.append(("nota_attenzione", es.problema or f"Non l'ho trovato a pagina {es.pagina}."))
            continue
        consegna_gruppo = f"{es.consegna_gruppo} " if es.consegna_gruppo else ""
        righe.append(("testo", consegna_gruppo + leggibile(es.testo)))
        if not es.completo:
            righe.append(("nota_attenzione",
                          "Il testo sembrava tagliato dal bordo della pagina: controllalo sul libro."))
        if es.problema:
            righe.append(("nota_attenzione", es.problema))
            continue
        righe.append(("sottosezione", "Svolgimento"))
        righe.extend(("passo", leggibile(passo)) for passo in es.svolgimento)
        righe.append(("risultato", f"Risultato: {risultato_leggibile(es.risultato)}"))
        if es.verificato:
            righe.append(("nota_ok", "✓ Risultato calcolato e verificato con il calcolo simbolico."))
            if es.libro is True:
                righe.append(("nota_ok", "✓ Coincide anche con la soluzione stampata sul libro: "
                                         f"{leggibile(es.risultato_libro)}"))
            elif es.libro is False:
                righe.append(("nota_errore",
                              f"⚠ ATTENZIONE: il libro riporta {leggibile(es.risultato_libro)}, che non "
                              "coincide. Probabilmente il testo dell'esercizio è stato letto male: "
                              "confrontalo con il libro prima di ricopiarlo."))
        else:
            righe.append(("nota_attenzione",
                          "⚠ Non verificato con il calcolo simbolico: ricontrolla i passaggi prima di "
                          "consegnarlo."))
    return righe


def _scrivi_docx(righe: list[Riga], percorso: Path) -> Path:
    from docx import Document
    from docx.shared import Pt, RGBColor

    doc = Document()
    for tipo, testo in righe:
        if tipo == "titolo":
            doc.add_heading(testo, level=0)
        elif tipo == "sezione":
            doc.add_heading(testo, level=1)
        elif tipo == "sottosezione":
            doc.add_heading(testo, level=2)
        elif tipo in ("campo", "risultato"):
            # "Consegna: ..." — l'etichetta in neretto, il resto no (il
            # risultato invece e' tutto in neretto: e' quello che conta).
            etichetta, _, resto = testo.partition(": ")
            p = doc.add_paragraph()
            p.add_run(f"{etichetta}: ").bold = True
            p.add_run(resto).bold = tipo == "risultato"
        elif tipo == "testo":
            doc.add_paragraph().add_run(testo).italic = True
        elif tipo == "passo":
            doc.add_paragraph(testo, style="List Number")
        else:
            run = doc.add_paragraph().add_run(testo)
            run.italic = True
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(*_COLORI.get(tipo, _ARANCIO))
    doc.save(str(percorso))
    return percorso


# Il carattere del PDF: uno che abbia ², √, ≤, ∪, ✓ e ⚠, altrimenti al
# posto della matematica compaiono dei quadratini. Su Windows c'e' Segoe
# UI; se non ci fosse, si prova con gli altri.
_CARATTERI = (("Segoe UI", "segoeui.ttf", "seguibl.ttf", "segoeuii.ttf"),
              ("DejaVu Sans", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans-Oblique.ttf"),
              ("Arial", "arial.ttf", "arialbd.ttf", "ariali.ttf"))
# (tipo di riga) → (dimensione, stile, rientro in mm)
_STILE_PDF = {
    "titolo": (18, "B", 0.0), "sezione": (13, "B", 0.0), "sottosezione": (11, "B", 0.0),
    "campo": (11, "", 0.0), "testo": (11, "I", 0.0), "passo": (11, "", 6.0),
    "risultato": (11, "B", 0.0), "nota_ok": (9, "I", 0.0), "nota_attenzione": (9, "I", 0.0),
    "nota_errore": (9, "I", 0.0),
}


def _caratteri_disponibili() -> tuple[str, Path, Path, Path] | None:
    cartella = Path(os.environ.get("WINDIR", "C:\\Windows")) / "Fonts"
    for nome, normale, grassetto, corsivo in _CARATTERI:
        file = [cartella / normale, cartella / grassetto, cartella / corsivo]
        if all(f.exists() for f in file):
            return nome, file[0], file[1], file[2]
    return None


def scrivi_pdf(righe: list[Riga], percorso: Path) -> Path | None:
    """Le stesse righe, in un PDF che si apre senza Word. None se non si può."""
    try:
        from fpdf import FPDF
    except ImportError:
        print("[COMPITI] PDF non scritto: manca fpdf2 (pip install fpdf2)")
        return None
    caratteri = _caratteri_disponibili()
    if caratteri is None:
        print("[COMPITI] PDF non scritto: non trovo un carattere con i simboli matematici")
        return None
    nome, normale, grassetto, corsivo = caratteri

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_font(nome, "", str(normale))
    pdf.add_font(nome, "B", str(grassetto))
    pdf.add_font(nome, "I", str(corsivo))
    # I caratteri di testo non hanno ✓, ⚠, ∪ e ∨ — che nei compiti ci sono
    # eccome (la spunta del risultato verificato, l'unione degli intervalli).
    # Segoe UI Symbol li ha tutti: fa da riserva per i soli segni mancanti.
    simboli = Path(os.environ.get("WINDIR", "C:\\Windows")) / "Fonts" / "seguisym.ttf"
    if simboli.exists():
        # Lo stesso file per tutti e tre gli stili: la riserva si cerca
        # nello stile della riga, e una nota in corsivo senza riserva
        # corsiva perderebbe la spunta.
        for stile in ("", "B", "I"):
            pdf.add_font("Simboli", stile, str(simboli))
        pdf.set_fallback_fonts(["Simboli"])
    pdf.add_page()
    largo = pdf.w - pdf.l_margin - pdf.r_margin
    numero_passo = 0
    for tipo, testo in righe:
        dimensione, stile, rientro = _STILE_PDF.get(tipo, (11, "", 0.0))
        if tipo in ("titolo", "sezione", "sottosezione"):
            pdf.ln(3)
        pdf.set_font(nome, stile, dimensione)
        pdf.set_text_color(*_COLORI.get(tipo, (0, 0, 0)))
        if tipo == "passo":
            numero_passo += 1
            testo = f"{numero_passo}. {testo}"
        elif tipo != "sottosezione":
            numero_passo = 0
        pdf.set_x(pdf.l_margin + rientro)
        pdf.multi_cell(largo - rientro, dimensione * 0.55, testo)
        pdf.ln(1)
    pdf.output(str(percorso))
    return percorso


# ══════════════════════════════════════════════════════════════════════
#  Il lavoro intero
# ══════════════════════════════════════════════════════════════════════

Fotografo = Callable[[str], "bytes | None"]
# Una lettura partita: (risposta in arrivo, ultima pagina mostrata, (pagina, numero) cercati).
_Lettura = tuple[Future[dict[str, Esercizio]], str, list[tuple[str, str]]]


def _gruppi(esercizi: list[Esercizio]) -> list[list[Esercizio]]:
    """Gli esercizi a gruppi da scrivere in una richiesta.

    Chi ha il risultato del calcolo sta con chi lo ha (si scrive pensando
    poco), chi va risolto da zero con chi va risolto da zero. Due esercizi
    con lo stesso numero (di pagine diverse) non stanno nello stesso
    gruppo: nella risposta non si distinguerebbero.
    """
    fuori: list[list[Esercizio]] = []
    for verificati in (True, False):
        gruppo: list[Esercizio] = []
        for es in (e for e in esercizi if e.verificato is verificati):
            if len(gruppo) >= ESERCIZI_PER_RICHIESTA or any(g.numero == es.numero for g in gruppo):
                fuori.append(gruppo)
                gruppo = []
            gruppo.append(es)
        if gruppo:
            fuori.append(gruppo)
    return fuori


_QUOTA_FINITA = ("Gemini ha finito la quota gratuita di oggi prima di arrivare qui: rilancia i compiti "
                 "domani per completarlo")


def _maiuscola(testo: str) -> str:
    return testo[:1].upper() + testo[1:]


def _scrivi_gruppo(gruppo: list[Esercizio], materia: str, indicazioni: str,
                   motore: str = "gemini", tempi: Tempi | None = None) -> tuple[list[Esercizio], bool]:
    """(quelli da riprovare, se il motivo e' il modello pieno)."""
    try:
        with misura(tempi, f"risoluzione es. {', '.join(e.numero for e in gruppo)}"):
            return scrivi_soluzioni(gruppo, materia, indicazioni, motore), False
    except QuotaFinita as e:
        for es in gruppo:
            es.problema = (_QUOTA_FINITA if motore == "gemini"
                           else f"{_maiuscola(str(e).rstrip('.'))}: rilancia i compiti più tardi o con Gemini")
    except ModelliOccupati:
        return gruppo, True
    except (RiassuntoError, CompitiError) as e:
        for es in gruppo:
            es.problema = f"Non sono riuscito a risolverlo: {e}"
    return [], False


def _leggi_e_calcola(png: bytes, pagina: str, numeri: list[str], accanto: tuple[str, bytes] | None,
                     materia: str, indicazioni: str, motore: str = "gemini",
                     tempi: Tempi | None = None) -> dict[str, Esercizio]:
    """Nel lavoro in parallelo: lettura, e subito i conti di chi e' stato letto."""
    with misura(tempi, f"lettura esercizi pag {pagina}"):
        trovati = leggi_esercizi(png, pagina, numeri, accanto, motore)
    for es in trovati.values():
        if es.conti is None:
            try:
                with misura(tempi, f"piano dei conti es. {es.numero}"):
                    es.conti = pianifica(es, materia, indicazioni, motore)
            except (RiassuntoError, CompitiError):
                es.conti = []
        with misura(tempi, "calcolo simbolico (matematica)"):
            calcola_esercizio(es)
        # Se lo svolgimento che il modello ha gia' proposto leggendo la
        # pagina regge al calcolo, l'esercizio e' finito qui: niente
        # seconda richiesta. Vedi accetta_proposta().
        with misura(tempi, f"confronto proposta es. {es.numero}"):
            if accetta_proposta(es):
                print(f"[Compiti] es. {es.numero}: svolgimento gia' buono dalla lettura, "
                      "non serve una seconda richiesta")
    return trovati


def svolgi(consegna: str, materia: str, giorno: date | None, fotografa_pagina: Fotografo,
           cartella: Path | None = None, avanzamento: Callable[[str], None] | None = None,
           motore: str = "gemini", tempi: Tempi | None = None,
           a_voce: Callable[[str], None] | None = None, fermati: threading.Event | None = None,
           libro: str = "", fine_schermo: Callable[[], object] | None = None) -> tuple[Path, str]:
    """Legge, risolve e scrive. (percorso del file, riassunto da dire).

    `a_voce` riceve i pochi aggiornamenti che V.O.I.D. dice ad alta voce
    ("esercizi letti", "svolti 3 di 5"); `avanzamento` quelli per il
    registro. `fermati`, alzato da chi ha smesso di aspettare, ferma il
    lavoro al passo dopo. `libro` e' il titolo del libro aperto, per il file.
    `fine_schermo` si chiama quando mouse, tastiera e schermo non servono
    piu' (le pagine sono fotografate): da li' in poi si aspetta solo il
    modello, e gli altri strumenti che guidano lo schermo possono partire.

    Lo schermo e' uno solo, quindi le pagine si fotografano una alla volta,
    qui; tutto quello che aspetta Gemini invece parte in parallelo appena
    puo': la lettura di una pagina mentre si sfoglia la successiva, gli
    svolgimenti appena una lettura torna.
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

    # Le pagine da fotografare. Una pagina dispari chiesta insieme alla pari
    # che le sta accanto si legge con lei: sono gia' sullo stesso schermo.
    cercati_per_pagina: dict[str, list[tuple[str, str]]] = {}
    for r in rif:
        sinistra = pagina_vicina(r.pagina, -1)
        dispari = (parti_pagina(r.pagina) or ("", 0))[1] % 2 == 1
        if (dispari and sinistra in cercati_per_pagina
                and not {n for _, n in cercati_per_pagina[sinistra]} & set(r.numeri)):
            cercati_per_pagina[sinistra].extend((r.pagina, n) for n in r.numeri)
        else:
            cercati_per_pagina.setdefault(r.pagina, []).extend((r.pagina, n) for n in r.numeri)

    letti: dict[tuple[str, str], Esercizio] = {}
    rimandati: list[Esercizio] = []
    gemini_pieno = False

    pool = ThreadPoolExecutor(max_workers=LAVORI_IN_PARALLELO)
    try:
        scritture: list[Future[tuple[list[Esercizio], bool]]] = []

        def fotografa_e_leggi(pagina: str, cercati: list[tuple[str, str]], prima_volta: bool) -> _Lettura | None:
            controlla()
            di(f"sfoglio il libro a pagina {pagina}")
            png = fotografa_pagina(pagina)
            if png is None:
                if prima_volta:
                    raise CompitiError(f"non riesco a vedere pagina {pagina} nel libro")
                return None
            accanto = None
            pari = (parti_pagina(pagina) or ("", 1))[1] % 2 == 0
            if prima_volta and pari:
                a_destra = pagina_vicina(pagina)
                destra = fotografa_pagina(a_destra)
                accanto = (a_destra, destra) if destra is not None else None
            numeri = list(dict.fromkeys(n for _, n in cercati))
            futuro = pool.submit(_leggi_e_calcola, png, pagina, numeri, accanto, materia, consegna, motore, tempi)
            return futuro, (accanto[0] if accanto else pagina), cercati

        def raccogli(letture: list[_Lettura | None]) -> dict[str, list[tuple[str, str]]]:
            """Chi e' stato trovato va a scrivere; chi manca, la pagina dopo."""
            dopo: dict[str, list[tuple[str, str]]] = {}
            vere = [lettura for lettura in letture if lettura is not None]
            per_futuro = {id(f): (ultima, cercati) for f, ultima, cercati in vere}
            for futuro in as_completed([f for f, _, _ in vere]):
                trovati = futuro.result()
                ultima, cercati = per_futuro[id(futuro)]
                nuovi: list[Esercizio] = []
                for rif_pagina, numero in cercati:
                    es = trovati.get(numero)
                    if es is None:
                        dopo.setdefault(pagina_vicina(ultima), []).append((rif_pagina, numero))
                    elif (rif_pagina, numero) not in letti:
                        letti[(rif_pagina, numero)] = es
                        nuovi.append(es)
                # Chi ha gia' lo svolgimento — proposto nella lettura e
                # confermato dal calcolo — non va richiesto un'altra volta.
                da_scrivere = [e for e in nuovi if not e.svolgimento]
                for gruppo in _gruppi(da_scrivere):
                    controlla()
                    di(f"scrivo lo svolgimento di {', '.join(e.numero for e in gruppo)}")
                    scritture.append(pool.submit(_scrivi_gruppo, gruppo, materia, consegna, motore, tempi))
            return dopo

        letture = [fotografa_e_leggi(p, c, prima_volta=True) for p, c in cercati_per_pagina.items()]
        mancanti = raccogli(letture)
        # Un esercizio che comincia in fondo alla pagina finisce spesso in
        # quella dopo: chi non c'era si cerca li', una volta sola.
        if mancanti:
            raccogli([fotografa_e_leggi(p, c, prima_volta=False) for p, c in mancanti.items()])
        if fine_schermo is not None:
            fine_schermo()
        dillo(f"ho letto {len(letti)} esercizi su {totale}, ora li risolvo")

        svolti = 0
        for futuro in as_completed(scritture):
            da_rifare, pieno = futuro.result()
            rimandati += da_rifare
            gemini_pieno |= pieno
            svolti = sum(bool(e.svolgimento) for e in letti.values())
            if svolti < len(letti):
                dillo(f"svolti {svolti} di {len(letti)}")

        # Un gruppo che non si scrive perche' Gemini e' pieno si mette da
        # parte, e si va avanti. Prima l'errore faceva saltare tutto: visto
        # sul compito vero, cinque esercizi risolti su sei e dieci minuti
        # buttati, nessun file. Quelli messi da parte si riprovano alla
        # fine, dopo una pausa; se ancora non va, il file si scrive lo
        # stesso e lo dice.
        if rimandati:
            nome = MOTORI.get(motore, "Gemini").split()[0]
            if gemini_pieno:
                di(f"{nome} è pieno: riprovo fra poco {len(rimandati)} esercizi")
                time.sleep(PAUSA_PRIMA_DEI_RIMANDATI_S)
            ancora = [pool.submit(_scrivi_gruppo, g, materia, consegna, motore, tempi) for g in _gruppi(rimandati)]
            for futuro in as_completed(ancora):
                da_rifare, pieno = futuro.result()
                for es in da_rifare:
                    es.problema = (f"{nome} era troppo occupato per risolverlo: rilancia i compiti più tardi "
                                   "per completarlo" if pieno else
                                   f"{nome} non ha scritto lo svolgimento: rilancia i compiti per completarlo")
    finally:
        # Se una lettura fallisce (la pagina sbagliata), gli svolgimenti
        # ancora in coda non partono: sarebbero quota spesa per un file che
        # non si scrive.
        pool.shutdown(wait=True, cancel_futures=True)

    esercizi = [letti.get((r.pagina, n)) or Esercizio(
        r.pagina, n, problema=f"Non l'ho trovato né a pagina {r.pagina} né alla successiva.")
        for r in rif for n in r.numeri]

    with misura(tempi, "risposta finale (Word e PDF)"):
        percorso, pdf = scrivi_documento(esercizi, materia, consegna, giorno, cartella, libro)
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
    file = f"{pdf.name} e {percorso.name}" if pdf is not None else percorso.name
    return percorso, f"{riassunto}. Ho salvato {file} nella cartella Documenti\\{CARTELLA}."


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
    motore: str = "gemini"
    # Il libro preciso, da config/libri.json (None: libri.json non c'e',
    # e si cerca "il libro della materia" come prima).
    libro: Libro | None = None


_in_corso = threading.Lock()
# I tempi dell'ultimo lavoro, per chi li vuole in tabella (bench/compiti_tempi.py).
ultimi_tempi: Tempi | None = None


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
    motore = motore_detto(args.get("modello"))
    if motore is None:
        return domanda_modello()
    if motore in _CLAUDE:
        from actions import claude_code
        if not claude_code.installato():
            return ("Non posso usare Claude: Claude Code non è installato su questo computer. Si installa da "
                    "PowerShell con «irm https://claude.ai/install.ps1 | iex», poi in un terminale nuovo si "
                    "scrive claude e si fa l'accesso con l'account Pro. Intanto posso farli con Gemini.")
    else:
        # Se si sa gia' che Gemini non rispondera' fino a domani, lo si
        # dice adesso: prima si sfogliava il libro e si aspettava per
        # scoprirlo.
        from actions.riassunto import quota_finita_per_oggi
        if (finita := quota_finita_per_oggi()) is not None:
            return f"Non posso fare i compiti con Gemini adesso: {finita}. Posso farli con Claude."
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
    # Il libro si sceglie qui, prima di toccare lo schermo: se e' ambiguo
    # si chiede adesso, non dopo aver aperto quello sbagliato.
    try:
        scelta = scegli_libro(str(args.get("libro", "") or ""), materia, [r.pagina for r in rif])
    except LibriError as e:
        return f"Non posso partire: {e}."
    if scelta.domanda:
        return scelta.domanda
    if scelta.errore:
        return (f"Non posso partire: {scelta.errore}. Se il libro c'è, va aggiunto a config/libri.json "
                "con il titolo esatto che si legge nella libreria.")
    return Preparato(materia, consegna, giorno, totale, motore, scelta.libro)


def domanda_modello() -> str:
    """Cosa deve chiedere V.O.I.D. prima di cominciare, con lo stato di ogni modello."""
    from actions import claude_code
    from actions.riassunto import quota_finita_per_oggi

    gemini = "gratis, ma con un limite di richieste al giorno"
    if (finita := quota_finita_per_oggi()) is not None:
        gemini += f"; adesso non disponibile: {finita}"
    claude = "usano l'abbonamento Claude Pro dell'utente"
    if not claude_code.installato():
        claude += ", ma Claude Code non è ancora installato su questo computer"
    return ("NON HO ANCORA COMINCIATO. Prima chiedi all'utente, in una frase, con quale modello vuole fare i "
            f"compiti: Gemini ({gemini}), Claude Sonnet (veloce e preciso) oppure Claude Opus (il più "
            f"potente, consuma di più i limiti); Claude Sonnet e Opus {claude}. Quando ha scelto, richiama "
            "compiti_libro con gli stessi dati e 'modello' = gemini, claude_sonnet o claude_opus.")


def esegui(prep: Preparato, avanzamento: Callable[[str], None] | None = None,
           a_voce: Callable[[str], None] | None = None, fermati: threading.Event | None = None,
           fine_schermo: Callable[[], object] | None = None) -> str:
    """La parte lenta: sfoglia, risolve, scrive e apre il file. Il riassunto da dire.

    `a_voce`: i pochi aggiornamenti da dire ad alta voce mentre lavora.
    `fermati`: alzato da chi ha smesso di aspettare, ferma il lavoro al
    passo dopo (un thread non si puo' interrompere da fuori).
    """
    from actions.lettore_libri import Lettore, LettoreError

    global ultimi_tempi
    if not _in_corso.acquire(blocking=False):
        return "Sto già facendo dei compiti: aspetta che finisca quelli."
    tempi = ultimi_tempi = Tempi()
    try:
        lettore = Lettore(prep.materia, prep.motore, tempi=tempi, libro=prep.libro, avvisa=a_voce,
                          fermati=fermati)
        percorso, riassunto = svolgi(prep.consegna, prep.materia, prep.giorno, lettore.pagina,
                                     avanzamento=avanzamento, motore=prep.motore, tempi=tempi,
                                     a_voce=a_voce, fermati=fermati, fine_schermo=fine_schermo,
                                     libro=prep.libro.nome if prep.libro is not None else "")
        # Il file non si apre da solo: su questo computer Word non c'e', e
        # la finestra "Apri con" di Windows finiva davanti al lettore —
        # una volta ha perfino fatto fallire i compiti dopo. V.O.I.D. dice
        # dove sono i file, e li apre l'utente quando vuole.
        return riassunto
    except (CompitiError, LettoreError, RiassuntoError) as e:
        return f"Non sono riuscito a fare i compiti di {prep.materia}: {str(e).rstrip('.')}."
    finally:
        print("[COMPITI] tempi per fase:\n" + tempi.tabella(), flush=True)
        _in_corso.release()
