"""
actions/compiti_libro.py
-------------------------
"Fammi i compiti di matematica per venerdì": dal registro alla consegna,
dal libro agli esercizi, e le soluzioni complete in un file Word.
I compiti di latino passano di qui per consegna, libro e modello, e poi
fanno il loro lavoro in actions/compiti_latino.py (niente conti da verificare).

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

from actions.formule import EQUAZIONE_FINO_A, RigaPdf, Tratto, ha_frazioni, in_pezzi, paragrafo_word
from actions.lettore_libri import Tempi, misura
from actions.libri import Libro, LibriError, pagina_vicina, parti_pagina
from actions.libri import scegli as scegli_libro
from actions.riassunto import ModelliOccupati, QuotaFinita, RiassuntoError, genera
from actions.verifica_passaggi import (
    NON_VERIFICABILE,
    NON_VERIFICATO,
    VERIFICATO,
    Controllo,
    Passo,
    passi_da,
    punto_di,
    verifica_svolgimento,
    verificatore,
)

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
                temperatura: float, veloce: bool, alta_risoluzione: bool = False,
                paziente: bool = True, lungo: bool = False) -> dict[str, Any]:
    """Testo e immagini al modello scelto; la risposta come dizionario.

    Gemini riceve lo schema JSON e lo rispetta per costruzione; Claude Code
    non ha lo schema, e riceve la forma della risposta scritta in fondo.
    `paziente=False`: con i modelli occupati non si aspetta (ModelliOccupati
    subito). Serve alle richieste facoltative, come la seconda stesura di
    una catena, che non valgono due minuti di attesa. `lungo`: niente tetto
    corto sui primi modelli della catena (vedi riassunto.genera), per le
    richieste lente per natura.
    """
    aspetta: Callable[[Callable[[], str]], str] = _paziente if paziente else (lambda chiedi: chiedi())
    if motore in _CLAUDE:
        from actions import claude_code

        ultima = f"{parti[-1]}{_FORMA_JSON.format(forma=forma)}"
        # Senza schema, un JSON lungo puo' uscire rotto (una parentesi
        # sbagliata in dodicimila caratteri): si richiede una volta sola.
        for tentativo in (1, 2):
            testo = aspetta(lambda: claude_code.chiedi([*parti[:-1], ultima], _CLAUDE[motore]))
            try:
                return claude_code.json_da(testo)
            except RiassuntoError:
                if tentativo == 2:
                    raise
        raise RiassuntoError("Claude non ha risposto con i dati richiesti")  # pragma: no cover
    from google.genai import types as gt

    contenuto = [gt.Part.from_bytes(data=p, mime_type="image/png") if isinstance(p, bytes) else p for p in parti]
    altro = {"media_resolution": gt.MediaResolution.MEDIA_RESOLUTION_HIGH} if alta_risoluzione else {}
    configurazione = _configurazione(gt, schema(gt), temperatura, veloce, **altro)
    parte = contenuto if len(contenuto) > 1 else contenuto[0]
    if lungo:
        return _json(aspetta(lambda: genera(parte, configurazione, lungo=True)))
    return _json(aspetta(lambda: genera(parte, configurazione)))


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


# Fra un elenco di esercizi e la sua pagina: poche parole, senza la fine di
# una frase e senza altri numeri ("pag 1118 n 286", "pag 40, es. 3",
# "esercizi 1 e 2 dall'italiano a pag 340").
_VICINI = re.compile(r"[^.;\d]{0,30}")
# L'elenco comincia con "esercizio/esercizi" (anche "esercizi numero 1 e 2"):
# e' il modo di scrivere che mette la pagina DOPO i numeri.
_ESERCIZI_PRIMA = re.compile(r"\b(?:es(?:ercizi[oi]?)?|ex)\.?\s*(?:nn?\.?|num(?:eri|ero)?)?\s*$", re.IGNORECASE)


def _elenchi(testo: str) -> list[tuple[int, int, bool, list[str]]]:
    """Gli elenchi di esercizi nel testo: (inizio, fine, comincia con "esercizi", numeri)."""
    fuori = []
    for segnale in _SEGNALE_NUMERI.finditer(testo):
        if fuori and segnale.start() < fuori[-1][1]:
            continue
        posizione, fine, numeri = segnale.end(), segnale.end(), []
        while (elenco := _ELENCO.match(testo, posizione)) is not None:
            numeri.extend(_espandi(elenco.group(0)))
            fine = elenco.end()
            # L'elenco continua anche dopo una nota fra parentesi:
            # "n 302 (metodo grafico), 323" sono due esercizi.
            seguito = _SEGUITO.match(testo, elenco.end())
            if seguito is None:
                break
            posizione = seguito.end()
        if numeri:
            esercizi = _ESERCIZI_PRIMA.search(testo, max(0, segnale.start() - 12), segnale.end()) is not None
            fuori.append((segnale.start(), fine, esercizi, numeri))
    return fuori


def riferimenti(consegna: str) -> list[Riferimento]:
    """Pagine ed esercizi scritti in una consegna.

    Di solito gli esercizi appartengono all'ultima pagina nominata prima di
    loro: "pag 1118 n 286, 287; pag 1120 n 12" sono due pagine. Ma si
    scrive anche al contrario, con la pagina dopo: "esercizio 1 pag 337",
    "esercizi numero 1 e 2 dall'italiano a pag 340" (la consegna di latino
    del 2026-09-28). Prima quell'esercizio 1 finiva perso, o attaccato
    alla pagina nominata prima, nella frase precedente. Quindi un elenco va
    con la pagina subito prima se gli sta vicina; altrimenti con quella
    subito dopo, se e' vicina lei; altrimenti, come sempre, con quella prima.
    Fra due pagine vicine tutte e due decide il modo di scrivere: "pag 40
    n 3 pag 41 n 5" e' la prima; "pag 335, esercizio 1 pag 337" (la 337
    non ha numeri suoi) e' la seconda.

    Una pagina senza numeri ("studiare da pag 3 a pag 5") e' da studiare,
    non da svolgere: resta nell'elenco con i numeri vuoti.
    """
    testo = consegna or ""
    pagine = list(_PAGINA.finditer(testo))
    elenchi = _elenchi(testo)
    per_pagina: dict[int, list[str]] = {}
    for inizio, fine, esercizi, numeri in elenchi:
        prima = next((i for i in range(len(pagine) - 1, -1, -1) if pagine[i].end() <= inizio), None)
        dopo = next((i for i, m in enumerate(pagine) if m.start() >= fine), None)
        vicina_prima = prima is not None and _VICINI.fullmatch(testo[pagine[prima].end():inizio]) is not None
        vicina_dopo = dopo is not None and _VICINI.fullmatch(testo[fine:pagine[dopo].start()]) is not None
        if vicina_prima and vicina_dopo:
            # La pagina dopo ha un elenco suo? Allora questo e' della prima.
            ha_numeri = dopo is not None and any(
                _VICINI.fullmatch(testo[pagine[dopo].end():s]) for s, _, _, _ in elenchi if s >= pagine[dopo].end())
            scelta = dopo if esercizi and not ha_numeri else prima
        elif vicina_dopo and not vicina_prima:
            scelta = dopo
        else:
            # Vicina la prima, o nessuna delle due: la pagina prima, come
            # sempre. Nessuna pagina prima: l'elenco non ha pagina e si lascia.
            scelta = prima
        if scelta is not None:
            per_pagina.setdefault(scelta, []).extend(numeri)
    fuori: list[Riferimento] = []
    for i, m in enumerate(pagine):
        numeri = per_pagina.get(i, [])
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
- 'svolgimento' e 'risultato': risolvilo anche, gia' che lo stai leggendo,
  col metodo che si usa a scuola (per le disequazioni: tutto a primo membro,
  scomposizione, zeri, studio del segno, soluzione). {regole_passaggi}
  {regola_metodo}
  In 'risultato' la sola soluzione finale. Se non sai risolverlo o il testo
  e' incompleto, lascia vuoti tutti e due invece di inventare: verranno
  richiesti a parte.
'pagina_visibile' e' il numero di pagina stampato sulla prima immagine, se si
legge; 'pagina_visibile_2' quello della seconda, se c'e'."""


# I passaggi hanno due parti. La spiegazione e' libera; l'espressione no:
# la controlla actions/verifica_passaggi.py con SymPy, passaggio per
# passaggio. Prima i passaggi erano testo leggibile ("x², ≤") che nessun
# programma poteva rileggere, e in un Word di prova c'era "somma -1" dove
# era +1, sotto un risultato giusto con la spunta verde.
_REGOLE_PASSAGGI = """Lo svolgimento e' un elenco di passaggi, e ogni
  passaggio ha:
  * 'spiegazione': cosa fai e PERCHE', come lo spiegheresti a un compagno
    che non ha capito. Nomina la regola o la proprieta' che usi (legge di
    annullamento del prodotto; |A| = k con k > 0 equivale ad A = k oppure
    A = -k; regola dei segni; condizione di esistenza...) e, quando scarti
    o accetti una soluzione, di' perche'. Frasi brevi, la matematica
    leggibile (x², √x, ≤, ≥, frazioni come (x+1)/(x−2)), niente markdown.
    NON ripetere in fondo la formula a cui arrivi: e' quella di
    'espressione', e nel file viene stampata sotto la spiegazione;
  * 'espressione': il problema INTERO come e' dopo quel passaggio, in
    notazione lineare per un calcolatore: x^2, sqrt(x), (x+1)/(x-2), |x|,
    <=, >=, != ; piu' condizioni vere insieme separate da ';', alternative
    con ∨ (mai ∧). UNA formula sola: mai piu' conti di fila con '=>' o
    '⇒' ("3x=5 => x=5/3" sono due passaggi, non uno), perche' una catena
    in una riga non si puo' controllare. Ogni espressione deve essere
    EQUIVALENTE alla precedente: il
    primo passaggio e' il testo dell'esercizio in questa notazione, con la
    spiegazione VUOTA (nel file il testo c'e' gia', e il ragionamento
    generale va in 'metodo'); l'ultimo e' la soluzione (per esempio
    x < -2 ∨ x > 2, x = 3 ∨ x = -1, impossibile, per ogni x reale). Verra'
    controllata col calcolo simbolico, passaggio per passaggio;
  * 'a_parte': true per un conto fatto a parte, che non e' il problema
    intero: gli zeri di un fattore e TUTTO lo studio del segno (N >= 0,
    D > 0, x-3 >= 0, x^2+2x+4 > 0 sono condizioni su un fattore, non il
    problema riscritto). Per esempio, per (x^2-9)/(x-1) >= 0:
      (x-3)(x+3)/(x-1)>=0          a_parte false
      (x-3)(x+3)>=0                a_parte true  (segno del numeratore)
      x<=-3 ∨ x>=3                 a_parte true
      x-1>0                        a_parte true  (segno del denominatore)
      x>1                          a_parte true
      -3<=x<1 ∨ x>=3               a_parte false (la soluzione)
    Anche i conti dentro un CASO sono a parte, dal primo all'ultimo: per
    |2x+1| = |6-x| il passaggio "2x+1=6-x ∨ 2x+1=-(6-x)" e' il problema
    (a_parte false); poi "2x+1=6-x", "3x=5", "x=5/3" (primo caso) e
    "2x+1=-6+x", "x=-7" (secondo caso) sono a_parte true; l'unione
    "x=5/3 ∨ x=-7" torna a_parte false. Con piu' valori assoluti sono a
    parte anche la divisione della retta in intervalli e, in ogni
    intervallo, la sua condizione e i suoi conti.
  * 'punto': la lettera del punto (a, b...) se l'esercizio ne ha piu' d'uno.
  Se un passaggio e' solo un ragionamento senza formula (teoria, una
  dimostrazione, un problema da impostare a parole), lascia vuota
  l'espressione: non inventarne una."""

# Il "come si ragiona" di ogni esercizio. I passaggi dicono cosa si fa
# riga per riga; senza l'idea d'insieme chi li legge sa ricopiarli, ma non
# sa rifare un esercizio uguale con altri numeri — ed e' per quello che i
# compiti si fanno. Prima quest'idea finiva, quando c'era, nel primo
# passaggio: "1. Scrivo l'equazione nella notazione lineare".
_REGOLA_METODO = """'metodo': prima dei passaggi, in due o tre frasi, che tipo
  di esercizio e', quale strategia si usa e perche' funziona, e l'errore
  tipico da non fare (per esempio dimenticare di controllare le soluzioni
  di ogni caso, o non cambiare verso moltiplicando per un numero
  negativo). E' quello che serve per saperne rifare uno uguale."""


def _schema_passo(gt: Any) -> Any:
    return gt.Schema(type=gt.Type.OBJECT, properties={
        "spiegazione": gt.Schema(type=gt.Type.STRING),
        "espressione": gt.Schema(type=gt.Type.STRING),
        "a_parte": gt.Schema(type=gt.Type.BOOLEAN),
        "punto": gt.Schema(type=gt.Type.STRING)},
        required=["spiegazione", "espressione"])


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
                            "metodo": testo,
                            "svolgimento": gt.Schema(type=gt.Type.ARRAY, items=_schema_passo(gt)),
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
    svolgimento: list[Passo] = field(default_factory=list)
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
    proposta: list[Passo] = field(default_factory=list)
    risultato_proposto: str = ""
    # Come si ragiona: tipo di esercizio, strategia, errore da evitare. Lo
    # scrive il modello leggendo la pagina, e di nuovo quando scrive lo
    # svolgimento (vince il secondo: e' quello dei passaggi nel file).
    metodo: str = ""
    # La verifica dei passaggi (actions/verifica_passaggi.py): quante
    # stesure ha avuto la catena, cosa non tornava nell'ultima (da dire al
    # modello se si richiede), e se l'ultimo passaggio arriva al risultato.
    tentativi: int = 0
    difetti: list[str] = field(default_factory=list)
    coerenza: bool | None = None
    incoerenza: str = ""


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
        regole_conti=_REGOLE_CONTI.format(azioni=", ".join(_AZIONI_CALCOLO)),
        regole_passaggi=_REGOLE_PASSAGGI, regola_metodo=_REGOLA_METODO))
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
                proposta=passi_da(e.get("svolgimento")),
                risultato_proposto=str(e.get("risultato") or "").strip(),
                metodo=str(e.get("metodo") or "").strip())
    return trovati


# ══════════════════════════════════════════════════════════════════════
#  3. Risolvere: il conto lo fa matematica, i passaggi li scrive il modello
# ══════════════════════════════════════════════════════════════════════

_ISTRUZIONI_PIANO = """Esercizio di {materia}.
{consegna}Testo: {testo}

Decidi quali conti servono per risolverlo: {regole_conti}"""

_ISTRUZIONI_SOLUZIONE = """Scrivi lo svolgimento completo di {quali} di {materia}, come
lo scriverebbe sul quaderno un bravo studente di liceo italiano, e
spiegato in modo che chi lo legge capisca il perche' di ogni passaggio.
{indicazioni}
{esercizi}

Regole:
- per ogni esercizio, in 'numero' il suo numero come e' scritto qui sopra;
- il metodo e' quello che si usa a scuola (per le disequazioni: tutto a
  primo membro, scomposizione, zeri, studio del segno, soluzione);
- {regole_passaggi}
- {regola_metodo}
- dove ci sono risultati ESATTI del calcolatore, il risultato finale DEVE
  essere esattamente quello, riscritto in notazione leggibile: non
  cambiarlo e non ricalcolarlo;
- dove non ci sono, risolvilo tu con cura; se non sei sicuro di un
  passaggio o il testo e' incompleto, dillo nello svolgimento invece di
  inventare."""


_FORMA_PIANO = '{"conti": [{"punto": "", "azione": "disequazione", "espressione": "..."}]}'
_FORMA_SOLUZIONI = ('{"esercizi": [{"numero": "286", "metodo": "...", "svolgimento": [{"spiegazione": "", '
                    '"espressione": "x^2-4>0", "a_parte": false, "punto": ""}, {"spiegazione": "...", '
                    '"espressione": "x<-2 ∨ x>2", "a_parte": false, "punto": ""}], "risultato": "..."}]}')


def _schema_piano(gt: Any) -> Any:
    return gt.Schema(type=gt.Type.OBJECT, properties={"conti": _schema_conti(gt)}, required=["conti"])


def _schema_soluzioni(gt: Any) -> Any:
    return gt.Schema(type=gt.Type.OBJECT, properties={
        "esercizi": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.OBJECT, properties={
            "numero": gt.Schema(type=gt.Type.STRING),
            "metodo": gt.Schema(type=gt.Type.STRING),
            "svolgimento": gt.Schema(type=gt.Type.ARRAY, items=_schema_passo(gt)),
            "risultato": gt.Schema(type=gt.Type.STRING)},
            required=["numero", "metodo", "svolgimento", "risultato"]))},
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
    correggi = ""
    if es.difetti:
        # La seconda stesura: si dice quale passaggio non tornava e perche'.
        correggi = ("\nLA STESURA PRECEDENTE AVEVA PASSAGGI CHE NON TORNANO (controllati con il calcolo "
                    "simbolico):\n" + "\n".join(f"- {d}" for d in es.difetti)
                    + "\nRifai la catena dei passaggi dall'inizio, correggendo questi punti.\n")
    return f"=== Esercizio {es.numero} ===\n{_consegna(es)}Testo: {es.testo}\n{calcoli}\n{correggi}"


def scrivi_soluzioni(esercizi: list[Esercizio], materia: str, indicazioni: str = "",
                     motore: str = "gemini", ripensa: bool = False, paziente: bool = True) -> list[Esercizio]:
    """Scrive svolgimento e risultato di un gruppo, in una richiesta sola.

    Restituisce quelli che nella risposta mancano, da richiedere.
    `ripensa`: c'e' una catena da correggere, e il modello ragiona a lungo
    anche se il risultato esatto ce l'ha. `paziente=False`: se i modelli
    sono pieni non si aspetta (vedi chiedi_json).
    """
    if not esercizi:
        return []
    quali = "questo esercizio" if len(esercizi) == 1 else "questi esercizi"
    risposta = chiedi_json(motore, [_ISTRUZIONI_SOLUZIONE.format(
        quali=quali, materia=materia or "matematica", indicazioni=_indicazioni(indicazioni),
        esercizi="\n".join(_blocco(es) for es in esercizi), regole_passaggi=_REGOLE_PASSAGGI,
        regola_metodo=_REGOLA_METODO)],
        # Chi ha gia' il risultato esatto deve solo spiegarlo: pensa poco.
        _schema_soluzioni, _FORMA_SOLUZIONI, 0.2,
        veloce=not ripensa and all(es.verificato for es in esercizi), paziente=paziente)
    scritti = {str(s.get("numero", "")).strip().lower().rstrip("."): s
               for s in risposta.get("esercizi") or [] if isinstance(s, dict)}
    if len(esercizi) == 1 and len(scritti) == 1:
        # Uno chiesto, uno scritto: il numero ricopiato male non conta.
        scritti = {esercizi[0].numero: next(iter(scritti.values()))}
    mancanti = []
    for es in esercizi:
        s = scritti.get(es.numero)
        passi = passi_da((s or {}).get("svolgimento"))
        if s is None or not passi:
            mancanti.append(es)
            continue
        es.svolgimento = passi
        es.difetti = []            # detti al modello: sono serviti
        if metodo := str(s.get("metodo") or "").strip():
            es.metodo = metodo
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

    es.svolgimento = [p if isinstance(p, Passo) else Passo(str(p)) for p in es.proposta]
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


# ── I passaggi, controllati uno per uno ──────────────────────────────
# Il risultato lo garantisce il calcolatore; i passaggi li scrive il
# modello, e fino al 2026-09-23 nessuno li rileggeva. Adesso ogni catena
# passa da actions/verifica_passaggi.py. Se un passaggio non torna (o la
# catena non arriva al risultato) si chiede al modello di rifarla UNA volta,
# dicendogli quale passaggio e perche'. Alla seconda non si insiste: la
# catena va nel file cosi' com'e', con il passaggio segnato, e V.O.I.D. lo
# dice a voce. Non si cancella e non si finge che vada bene.
STESURE_MASSIME = 2
# I conti il cui testo e' "lo stesso problema" del primo passaggio. Derivate,
# integrali e limiti no: il primo passaggio e' gia' un'altra cosa.
_CONFRONTABILI = ("disequazione", "risolvi", "sistema", "calcola", "semplifica", "fattorizza", "espandi")
_PUNTO_RISULTATO = re.compile(r"^\s*Punto\s+([^:]{1,8}):\s*(.*)$", re.IGNORECASE | re.DOTALL)


def _partenze(es: Esercizio) -> dict[str, str]:
    """Il testo dell'esercizio in forma di calcolo, per punto: con lui si confronta il primo passaggio."""
    return {punto_di(c.get("punto")): c["espressione"]
            for c in es.conti or [] if c.get("azione") in _CONFRONTABILI and c.get("espressione")}


def _risultati(es: Esercizio) -> dict[str, str]:
    """Il risultato per punto: quello del calcolatore se c'e', se no quello scritto."""
    pezzi = list(es.esatte) or [p for p in re.split(r";\s*(?=Punto\s)", es.risultato or "") if p.strip()]
    fuori: dict[str, str] = {}
    for pezzo in pezzi:
        m = _PUNTO_RISULTATO.match(pezzo)
        if m:
            fuori[punto_di(m.group(1))] = m.group(2).strip()
        else:
            fuori[""] = pezzo.strip()
    return fuori


def verifica_passaggi(es: Esercizio, tempi: Tempi | None = None) -> Controllo:
    """Segna ogni passaggio dell'esercizio: verificato, non verificato, non verificabile."""
    with misura(tempi, f"verifica passaggi es. {es.numero}"):
        controllo = verifica_svolgimento(es.svolgimento, _partenze(es), _risultati(es), verificatore().confronta)
    es.coerenza, es.incoerenza = controllo.coerente, controllo.incoerenza
    return controllo


def _errori(es: Esercizio) -> int:
    return sum(p.stato == NON_VERIFICATO for p in es.svolgimento) + (es.coerenza is False)


def _rifai_catene(esercizi: list[Esercizio], materia: str, indicazioni: str, motore: str,
                  tempi: Tempi | None) -> None:
    """La seconda e ultima stesura delle catene che non tornavano."""
    prima = {id(es): (es.svolgimento, es.risultato, es.coerenza, es.incoerenza, _errori(es)) for es in esercizi}
    for es in esercizi:
        print(f"[Compiti] es. {es.numero}: passaggi che non tornano, chiedo di rifare la catena — "
              + "; ".join(es.difetti)[:300])
    try:
        # Senza pazienza: la prima stesura c'e' gia', segnata. Se i modelli
        # sono pieni, aspettarli fino a due minuti per migliorarla non vale.
        with misura(tempi, f"catena rifatta es. {', '.join(e.numero for e in esercizi)}"):
            mancanti = {id(e) for e in scrivi_soluzioni(esercizi, materia, indicazioni, motore,
                                                        ripensa=True, paziente=False)}
    except (QuotaFinita, ModelliOccupati, RiassuntoError, CompitiError) as errore:
        # La prima stesura c'e' ed e' gia' segnata: resta quella.
        print(f"[Compiti] seconda stesura non riuscita ({type(errore).__name__}): resta la prima, segnata")
        mancanti = {id(e) for e in esercizi}
    for es in esercizi:
        es.difetti = []
        if id(es) in mancanti:
            continue
        es.tentativi += 1
        verifica_passaggi(es, tempi)
        svolgimento, risultato, coerenza, incoerenza, errori_prima = prima[id(es)]
        if _errori(es) > errori_prima:
            # Peggio della prima: si tiene la prima, con i suoi segni.
            es.svolgimento, es.risultato, es.coerenza, es.incoerenza = svolgimento, risultato, coerenza, incoerenza


def scrivi_e_verifica(gruppo: list[Esercizio], materia: str, indicazioni: str = "", motore: str = "gemini",
                      tempi: Tempi | None = None) -> list[Esercizio]:
    """Scrive gli svolgimenti, li verifica, e rifa' una volta le catene che non tornano.

    Restituisce, come scrivi_soluzioni, quelli che nella risposta mancano.
    """
    # Chi ha gia' dei difetti da correggere (una proposta scartata) ragiona a lungo.
    mancanti = scrivi_soluzioni(gruppo, materia, indicazioni, motore, ripensa=any(e.difetti for e in gruppo))
    assenti = {id(e) for e in mancanti}
    da_rifare = []
    for es in gruppo:
        if id(es) in assenti:
            continue
        es.tentativi += 1
        controllo = verifica_passaggi(es, tempi)
        if controllo.difetti and es.tentativi < STESURE_MASSIME:
            es.difetti = controllo.difetti
            da_rifare.append(es)
    if da_rifare:
        _rifai_catene(da_rifare, materia, indicazioni, motore, tempi)
    return mancanti


def risolvi_esercizio(es: Esercizio, materia: str,
                      calcola: Callable[[str, str], str] | None = None,
                      indicazioni: str = "", motore: str = "gemini") -> Esercizio:
    """Un esercizio da solo, dall'inizio: conti, calcolo, svolgimento, verifica dei passaggi."""
    if es.conti is None:
        es.conti = pianifica(es, materia, indicazioni, motore)
    calcola_esercizio(es, calcola)
    if scrivi_e_verifica([es], materia, indicazioni, motore):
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
    # Solo un esponente numerico intero: "x^2", "x^(-1)". Con la parentesi
    # facoltativa da tutte e due le parti, "e^(2x)" diventava "e²x)".
    t = re.sub(r"\^(?:\((-?\d+)\)|(-?\d+))", lambda m: (m.group(1) or m.group(2)).translate(_APICI), testo)
    t = t.replace("<=", "≤").replace(">=", "≥").replace("!=", "≠")
    # Il modello a volte incatena i conti con "=>": sul quaderno e' ⇒. Dopo
    # ≤ e ≥, cosi' un ">=" e' gia' diventato ≥ e non si scambia per "=>".
    t = t.replace("=>", "⇒")
    t = re.sub(r"\bsqrt\(", "√(", t)
    return t


def formula_leggibile(testo: str) -> str:
    """L'espressione di un passaggio, come si scrive sul quaderno.

    Il modello la scrive per il calcolatore (x^2, 2*x, (x-1)*(x+2)); nel
    documento il per diventa invisibile dove a scuola non si scrive (2x,
    (x-1)(x+2)) e un puntino altrove.
    """
    t = leggibile(testo)
    t = re.sub(r"\s*\*\s*", "·", t)
    t = re.sub(r"(?<=[\d)²³⁴⁵⁶⁷⁸⁹¹⁰])·(?=[A-Za-z(√|])", "", t)
    return re.sub(r"\s*;\s*", " ; ", _graffe(t))


def _graffe(t: str) -> str:
    """Le condizioni vere insieme, come un sistema: fra graffe.

    Per il calcolatore sono separate da ';' ("x<-1/3 ; 3-x=-2x-1"), e
    un gruppo fra parentesi e' un caso ("(x<-1/3 ; ...) ∨ (x>=1 ; ...)").
    Stampato cosi' nel file era una riga da programmatore; sul quaderno e'
    un sistema, e la graffa lo dice a colpo d'occhio.
    """
    if ";" not in t:
        return t
    pezzi = list(t)
    aperte: list[list[Any]] = []          # [posizione della "(", c'e' un ';' dentro]
    fuori = False                         # un ';' fuori da ogni parentesi
    for i, c in enumerate(pezzi):
        if c == "(":
            aperte.append([i, False])
        elif c == ")" and aperte:
            inizio, sistema = aperte.pop()
            if sistema:
                pezzi[inizio], pezzi[i] = "{ ", " }"
        elif c == ";":
            if aperte:
                aperte[-1][1] = True
            else:
                fuori = True
    t = "".join(pezzi)
    return f"{{ {t} }}" if fuori else t


def _confrontabile(testo: str) -> str:
    """Una formula ridotta all'osso, per dire se due scritture sono la
    stessa: x^2 e x², − e -, ≤ e <=, "oppure" e ∨, spazi e punto finale."""
    import unicodedata

    t = unicodedata.normalize("NFKD", leggibile(testo).replace("oppure", "∨")).lower()
    for da, a in (("−", "-"), ("–", "-"), ("≤", "<="), ("≥", ">="), ("≠", "!="),
                  ("·", ""), ("*", ""), ("^", "")):
        t = t.replace(da, a)
    return "".join(c for c in t if not c.isspace()).rstrip(".;:")


# Spiegazioni che non spiegano: il primo passaggio e' il testo riscritto
# per il calcolatore, e il modello lo accompagnava con frasi come queste.
_DI_SERVIZIO = re.compile(r"notazione|riscriv|trascriv|\bscrivo\b|testo dell", re.IGNORECASE)


def passi_mostrati(es: Esercizio) -> list[tuple[int, Passo]]:
    """I passaggi da stampare, con il numero che hanno nel file.

    Il primo passaggio e' il testo dell'esercizio in forma di calcolo: alla
    verifica serve (la catena parte da li'), a chi legge no, perche' il
    testo e' stampato appena sopra. Nei compiti del 2026-09-25 compariva
    in tutti e quattro gli esercizi come "1. Scrivo l'equazione nella
    notazione lineare". Si toglie quando e' solo il testo — formula
    uguale e nessuna spiegazione vera — e mai se non e' verificato: un
    testo letto male e' proprio quello che si deve vedere.
    """
    passi = [p for p in es.svolgimento if isinstance(p, Passo)]
    if (passi and passi[0].stato != NON_VERIFICATO and passi[0].espressione
            and _confrontabile(passi[0].espressione) == _confrontabile(es.testo)
            and (not passi[0].spiegazione.strip() or _DI_SERVIZIO.search(passi[0].spiegazione))):
        passi = passi[1:]
    return list(enumerate(passi, 1))


def righe_passo(n: int, passo: Passo, testo_esercizio: str = "") -> list[Riga]:
    """Un passaggio nel file: la spiegazione, e sotto la formula col segno
    della verifica.

    Prima erano una riga sola, "spiegazione:  formula", e siccome il
    modello scriveva gia' la formula in fondo alla spiegazione, ogni
    formula compariva due volte ("…al secondo membro: |x²−4x|=5.:
    |x²-4x|=5"). Adesso la formula sta sotto, da sola; se la spiegazione
    finisce gia' con lei (o e' il testo dell'esercizio) non si ripete, e il
    segno va in fondo alla spiegazione.
    """
    tipo = _TIPO_PASSO.get(passo.stato, "passo")
    spiegazione = leggibile(passo.spiegazione).strip().rstrip(":").strip()
    formula = formula_leggibile(passo.espressione) if passo.espressione else ""
    if formula and spiegazione:
        f = _confrontabile(passo.espressione)
        if _confrontabile(spiegazione).endswith(f) or f == _confrontabile(testo_esercizio):
            formula = ""
    if spiegazione and formula:
        return [("passo", f"{n}. {spiegazione}"), (tipo.replace("passo", "formula"), formula)]
    return [(tipo, f"{n}. {spiegazione or formula}")]


def testo_passo(passo: Passo | str) -> str:
    """Spiegazione e formula di un passaggio, in una riga."""
    if isinstance(passo, str):
        return leggibile(passo)
    spiegazione = leggibile(passo.spiegazione).rstrip().rstrip(":")
    formula = formula_leggibile(passo.espressione) if passo.espressione else ""
    if spiegazione and formula:
        return f"{spiegazione}:  {formula}"
    return spiegazione or formula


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
_GRIGIO = (0x6A, 0x6A, 0x6A)
_COLORI = {"nota_ok": _VERDE, "nota_attenzione": _ARANCIO, "nota_errore": _ROSSO, "legenda": _GRIGIO}

# I passaggi: il testo resta nero, il segno accanto dice com'e' andata la
# verifica. Tre casi, e si distinguono anche in bianco e nero.
_SEGNO_PASSO = {
    "passo_ok": ("  ✓", _VERDE),
    "passo_errore": ("  ⚠ passaggio non verificato", _ROSSO),
    "passo_nv": ("  (non verificabile)", _GRIGIO),
}
_TIPO_PASSO = {VERIFICATO: "passo_ok", NON_VERIFICATO: "passo_errore", NON_VERIFICABILE: "passo_nv"}
LEGENDA = ("Passaggi: ✓ verificato con il calcolo simbolico  ·  ⚠ passaggio non verificato: il calcolo dice "
           "che non segue dal passaggio prima, ricontrollalo  ·  (non verificabile): spiegazione o conto che il "
           "calcolo non sa controllare")


def _plurale(n: int, uno: str, tanti: str) -> str:
    return f"{n} {uno if n == 1 else tanti}"


def _note_passaggi(es: Esercizio) -> list[Riga]:
    """Com'e' andata la verifica dei passaggi di un esercizio, in una o due righe."""
    # Contati e numerati come sono stampati (passi_mostrati), non come li
    # ha scritti il modello: "passaggio 3" deve essere il terzo del file.
    mostrati = passi_mostrati(es)
    if not mostrati:
        return []
    passi = [p for _, p in mostrati]
    ok = sum(p.stato == VERIFICATO for p in passi)
    sbagliati = [str(n) for n, p in mostrati if p.stato == NON_VERIFICATO]
    ignoti = sum(p.stato == NON_VERIFICABILE for p in passi)
    fuori: list[Riga] = []
    if sbagliati:
        dopo = " anche dopo una seconda stesura" if es.tentativi >= STESURE_MASSIME else ""
        fuori.append(("nota_errore", f"⚠ {_plurale(len(sbagliati), 'passaggio non verificato', 'passaggi non verificati')}"
                                     f" ({', '.join(sbagliati)}):{dopo} il calcolo dice che non seguono dal "
                                     "passaggio prima."))
    if es.coerenza is False:
        # Il risultato puo' essere giusto (lo da' il calcolatore) e la catena
        # non arrivarci: e' un caso non verificato, e si dice.
        fuori.append(("nota_errore", f"⚠ La catena dei passaggi non arriva al risultato: {es.incoerenza}."))
    if ok and not sbagliati:
        coda = f"; {_plurale(ignoti, 'non verificabile', 'non verificabili')}" if ignoti else ""
        arriva = " e l'ultimo arriva al risultato" if es.coerenza is True else ""
        fuori.append(("nota_ok", f"✓ {_plurale(ok, 'passaggio verificato', 'passaggi verificati')} con il calcolo "
                                 f"simbolico{arriva}{coda}."))
    elif not ok and not sbagliati:
        fuori.append(("nota_attenzione", "Passaggi non verificabili: sono spiegazioni o conti che il calcolo "
                                         "simbolico non sa controllare. Rileggili con attenzione."))
    return fuori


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
    if any(es.svolgimento for es in esercizi):
        righe.append(("legenda", LEGENDA))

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
        if es.metodo:
            righe.append(("metodo", f"Come si ragiona: {leggibile(es.metodo)}"))
        righe.append(("sottosezione", "Svolgimento"))
        for n, passo in passi_mostrati(es):
            righe.extend(righe_passo(n, passo, es.testo))
            if passo.stato == NON_VERIFICATO:
                # Non si cancella e non si nasconde: si dice cosa non torna.
                righe.append(("nota_errore", f"⚠ Passaggio {n} non verificato: {passo.perche}. "
                                             "Ricontrollalo prima di ricopiarlo."))
        righe.append(("risultato", f"Risultato: {risultato_leggibile(es.risultato)}"))
        righe.extend(_note_passaggi(es))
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


# Le righe dove una barra puo' essere una frazione da scrivere impilata
# (actions/formule.py). Fuori restano titolo, consegna e legenda (ci sono le
# date: «per 29/09/2026») e le righe del latino.
_CON_FRAZIONI = ("testo", "metodo", "risultato", "passo", "formula", "nota")


def tratti_con_frazioni(tipo: str, testo: str) -> list[Tratto] | None:
    """La riga a pezzi, con le frazioni e l'aspetto di ogni pezzo; None se di
    frazioni non ne ha, e allora si scrive come sempre.

    Lo stesso elenco serve al Word e al PDF: le dimensioni sono quelle di
    _STILE_PDF, che sono anche quelle del Word (11 punti, le note 9).
    """
    if not tipo.startswith(_CON_FRAZIONI):
        return None
    dimensione, stile, _ = _STILE_PDF.get(tipo, (11, "", 0.0))
    colore = _COLORI.get(tipo, (0, 0, 0))
    if tipo in ("risultato", "metodo"):
        etichetta, _, resto = testo.partition(": ")
        pezzi = in_pezzi(resto, solo_matematica=tipo == "risultato")
        tratti = [Tratto([f"{etichetta}: "], "B", dimensione),
                  Tratto(pezzi, "B" if tipo == "risultato" else "", dimensione)]
    else:
        pezzi = in_pezzi(testo, solo_matematica=tipo.startswith("formula"))
        tratti = [Tratto(pezzi, stile, dimensione, colore)]
    if not ha_frazioni(pezzi):
        return None
    segnato = tipo.replace("formula", "passo")
    if segnato in _SEGNO_PASSO:
        segno, colore_segno = _SEGNO_PASSO[segnato]
        tratti.append(Tratto([segno], "B" if segnato == "passo_errore" else "I", 9, colore_segno))
    return tratti


def _scrivi_docx(righe: list[Riga], percorso: Path) -> Path:
    from docx import Document
    from docx.shared import Pt, RGBColor

    doc = Document()
    for tipo, testo in righe:
        tratti = tratti_con_frazioni(tipo, testo)
        if tratti is not None:
            # Con le frazioni impilate (le equazioni di Word). Una riga che ci
            # sta diventa un'equazione intera, con le frazioni a grandezza piena.
            p = doc.add_paragraph()
            if tipo.startswith(("passo", "formula")):
                p.paragraph_format.left_indent = Pt(40 if tipo.startswith("formula") else 18)
            paragrafo_word(p, tratti, a_parte=tipo.startswith("formula") or len(testo) <= EQUAZIONE_FINO_A)
            continue
        if tipo == "titolo":
            doc.add_heading(testo, level=0)
        elif tipo == "sezione":
            doc.add_heading(testo, level=1)
        elif tipo == "sottosezione":
            doc.add_heading(testo, level=2)
        elif tipo in ("campo", "risultato", "metodo"):
            # "Consegna: ..." — l'etichetta in neretto, il resto no (il
            # risultato invece e' tutto in neretto: e' quello che conta).
            etichetta, _, resto = testo.partition(": ")
            p = doc.add_paragraph()
            p.add_run(f"{etichetta}: ").bold = True
            p.add_run(resto).bold = tipo == "risultato"
        elif tipo == "testo":
            doc.add_paragraph().add_run(testo).italic = True
        elif tipo in _RIENTRO_VOCE:
            # Il latino (actions/compiti_latino.py): la frase del libro, la
            # risposta sotto e la spiegazione, con le parole evidenziate in
            # neretto come sul libro.
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Pt(_RIENTRO_VOCE[tipo] * 2.83)
            for pezzo, neretto in con_neretto(testo):
                run = p.add_run(pezzo)
                run.bold = neretto
                if tipo == "spiegazione":
                    run.font.size = Pt(10)
                    run.font.color.rgb = RGBColor(*_GRIGIO_SCURO)
        elif tipo.startswith(("passo", "formula")):
            # Il numero e' scritto nel testo, non dato dallo stile "List
            # Number": quello continuava la numerazione da un esercizio
            # all'altro, e "passaggio 3" nelle note non era il terzo.
            # La formula sta sotto la sua spiegazione, piu' rientrata.
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Pt(40 if tipo.startswith("formula") else 18)
            if tipo.startswith("formula"):
                p.paragraph_format.space_before = Pt(0)
            p.add_run(testo)
            tipo = tipo.replace("formula", "passo")
            if tipo in _SEGNO_PASSO:
                segno, colore = _SEGNO_PASSO[tipo]
                run = p.add_run(segno)
                run.font.size = Pt(9)
                run.bold = tipo == "passo_errore"
                run.italic = tipo == "passo_nv"
                run.font.color.rgb = RGBColor(*colore)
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
    "nota_errore": (9, "I", 0.0), "legenda": (9, "I", 0.0),
    "passo_ok": (11, "", 6.0), "passo_errore": (11, "", 6.0), "passo_nv": (11, "", 6.0),
    "formula": (11, "", 14.0), "formula_ok": (11, "", 14.0), "formula_errore": (11, "", 14.0),
    "formula_nv": (11, "", 14.0), "metodo": (11, "", 0.0),
    "voce": (11, "", 0.0), "risposta_voce": (11, "", 6.0), "spiegazione": (10, "", 6.0),
}
# Le righe del latino e il loro rientro in mm, uguale nei due formati.
_RIENTRO_VOCE = {"voce": 0.0, "risposta_voce": 6.0, "spiegazione": 6.0}
_GRIGIO_SCURO = (0x44, 0x44, 0x44)


def con_neretto(testo: str) -> list[tuple[str, bool]]:
    """"Bona **det**!" → [("Bona ", False), ("det", True), ("!", False)].

    Gli asterischi spaiati non segnano niente: si tolgono, invece di
    mettere in neretto mezza riga.
    """
    if testo.count("**") % 2:
        testo = testo.replace("**", "")
    return [(pezzo, i % 2 == 1) for i, pezzo in enumerate(testo.split("**")) if pezzo]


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
    for tipo, testo in righe:
        dimensione, stile, rientro = _STILE_PDF.get(tipo, (11, "", 0.0))
        if tipo in ("titolo", "sezione", "sottosezione"):
            pdf.ln(3)
        pdf.set_font(nome, stile, dimensione)
        # Si ridichiara il carattere a ogni riga. Dopo un segno preso dalla
        # riserva (il ✓ in testa a una nota) nel PDF l'ultimo carattere
        # dichiarato e' quello dei simboli, ma fpdf crede ancora di avere
        # quello di prima: se la riga dopo ha lo stesso stile, set_font non
        # fa niente e il testo esce disegnato coi glifi sbagliati, illeggibile.
        # Visto il 2026-09-25 nelle soluzioni delle verifiche simulate
        # ("Allena: ..." dopo "✓ Risultato verificato").
        pdf.current_font_is_set_on_page = False
        pdf.set_text_color(*_COLORI.get(tipo, (0, 0, 0)))
        segnato = tipo.replace("formula", "passo")
        tratti = tratti_con_frazioni(tipo, testo)
        if tratti is not None:
            # Le frazioni impilate, disegnate a mano (fpdf non fa matematica).
            RigaPdf(pdf, nome).scrivi(tratti, pdf.l_margin + rientro, largo - rientro)
        elif tipo == "metodo":
            # Come nel Word: l'etichetta in neretto, poi il testo.
            etichetta, _, resto = testo.partition(": ")
            pdf.set_font(nome, "B", dimensione)
            pdf.write(dimensione * 0.55, f"{etichetta}: ")
            pdf.set_font(nome, "", dimensione)
            pdf.write(dimensione * 0.55, resto)
            pdf.ln(dimensione * 0.55)
        elif tipo in _RIENTRO_VOCE:
            # A pezzi, come il metodo: il neretto delle parole evidenziate.
            margine = pdf.l_margin
            pdf.set_left_margin(margine + rientro)
            pdf.set_x(margine + rientro)
            if tipo == "spiegazione":
                pdf.set_text_color(*_GRIGIO_SCURO)
            for pezzo, neretto in con_neretto(testo):
                pdf.set_font(nome, "B" if neretto else "", dimensione)
                pdf.current_font_is_set_on_page = False
                pdf.write(dimensione * 0.55, pezzo)
            pdf.ln(dimensione * 0.55)
            pdf.set_left_margin(margine)
        elif segnato in _SEGNO_PASSO:
            # Il passaggio (o la sua formula) in nero e, sulla stessa riga,
            # il segno colorato della verifica. write() va a capo da solo:
            # il rientro si ottiene spostando il margine per il tempo della riga.
            margine = pdf.l_margin
            pdf.set_left_margin(margine + rientro)
            pdf.set_x(margine + rientro)
            pdf.write(dimensione * 0.55, testo)
            segno, colore = _SEGNO_PASSO[segnato]
            pdf.set_font(nome, "B" if segnato == "passo_errore" else "I", 9)
            pdf.set_text_color(*colore)
            pdf.write(dimensione * 0.55, segno)
            pdf.ln(dimensione * 0.55)
            pdf.set_left_margin(margine)
        else:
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
            return scrivi_e_verifica(gruppo, materia, indicazioni, motore, tempi), False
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
            accettata = accetta_proposta(es)
        if accettata:
            # Il risultato torna; adesso i passaggi, uno per uno. Se uno non
            # torna, la proposta va riscritta — e alla riscrittura si dice
            # quale passaggio era sbagliato: e' la sua seconda stesura.
            es.tentativi = 1
            controllo = verifica_passaggi(es, tempi)
            if controllo.difetti:
                es.difetti = controllo.difetti
                es.svolgimento = []
                print(f"[Compiti] es. {es.numero}: il risultato della lettura torna, ma "
                      f"{len(controllo.difetti)} passaggi no: la catena si riscrive")
            else:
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
    # Il processo che verifica i passaggi carica SymPy: parte adesso, e il
    # suo avvio si sovrappone allo sfogliare del libro invece di aspettare.
    verificatore().avvia()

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
    riassunto += _passaggi_detti(fatti)
    problemi =[f"{e.numero}: {e.problema.rstrip('.')}" for e in esercizi if e.problema]
    if problemi:
        riassunto += ". Problemi: " + "; ".join(problemi)
    file = f"{pdf.name} e {percorso.name}" if pdf is not None else percorso.name
    return percorso, (f"{riassunto}. Ho salvato {file} nella cartella Documenti\\{CARTELLA}."
                      + _spiegazioni_dette(fatti))


# Quanto di ogni "come si ragiona" va nel messaggio a voce: e' la traccia
# per spiegarlo se l'utente lo chiede, non il testo da leggere.
METODO_A_VOCE = 400


def _spiegazioni_dette(fatti: list[Esercizio]) -> str:
    """Metodo e risultato di ogni esercizio, in coda al messaggio [COMPITI].

    Prima al modello della voce arrivavano solo i conti ("4 esercizi, 0
    verificati"): se l'utente chiedeva "spiegami il 340", V.O.I.D. non
    aveva niente da spiegare, e poteva solo inventare o rimandare al file.
    Con l'idea di ogni esercizio e il suo risultato lo spiega a voce,
    e i passaggi riga per riga restano nel file. Il prompt gli dice di non
    leggere questa parte finche' non gliela si chiede.
    """
    righe = []
    for e in fatti:
        if not (e.metodo or e.risultato):
            continue
        metodo = " ".join(leggibile(e.metodo).split())
        if len(metodo) > METODO_A_VOCE:
            metodo = metodo[:METODO_A_VOCE].rsplit(" ", 1)[0] + "…"
        risultato = f"Risultato: {risultato_leggibile(e.risultato)}." if e.risultato else ""
        righe.append(f"Esercizio {e.numero} (pagina {e.pagina}): " + " ".join(p for p in (metodo, risultato) if p))
    if not righe:
        return ""
    return "\nPer spiegarli, se l'utente lo chiede:\n" + "\n".join(righe)


def _passaggi_detti(fatti: list[Esercizio]) -> str:
    """La verifica dei passaggi, per il riassunto detto a voce."""
    passi = [p for e in fatti for _, p in passi_mostrati(e)]
    if not passi:
        return ""
    ok = sum(p.stato == VERIFICATO for p in passi)
    ignoti = sum(p.stato == NON_VERIFICABILE for p in passi)
    detto = (f"; passaggi: {_plurale(ok, 'verificato', 'verificati')}"
             + (f", {_plurale(ignoti, 'non verificabile', 'non verificabili')}" if ignoti else ""))
    # Con i numeri del file: e' li' che l'utente li andra' a cercare.
    sbagliati = [f"{e.numero} (passaggio {', '.join(str(n) for n, p in passi_mostrati(e) if p.stato == NON_VERIFICATO)})"
                 for e in fatti if any(p.stato == NON_VERIFICATO for _, p in passi_mostrati(e))]
    if sbagliati:
        detto += (f"; ATTENZIONE, passaggi non verificati in {', '.join(sbagliati)}: il calcolo dice che non "
                  "tornano, sono segnati nel file e vanno ricontrollati")
    incoerenti = [e.numero for e in fatti if e.coerenza is False]
    if incoerenti:
        detto += f"; per {', '.join(incoerenti)} i passaggi non arrivano al risultato"
    return detto


def apri_file(percorso: Path) -> bool:
    """Apre il file se c'e' un programma per lui; True se si e' aperto.

    Passa da actions/apri_file: con os.startfile diretto, un .docx su un
    computer senza Word faceva comparire "Scegli un'app" davanti a tutto.
    """
    from actions.apri_file import ApriError, apri_percorso
    try:
        apri_percorso(percorso)
    except (ApriError, OSError):
        return False
    return True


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

# Quello che servira' DOPO lo sfogliare, e costa caricarlo la prima volta:
# SymPy per il calcolo (il primo "calcolo simbolico" costava 600-750 ms
# contro i 60-90 dei successivi, bench/compiti_tempi.py del 2026-09-21),
# python-docx e fpdf2 per i file (la prima "risposta finale" 360-919 ms,
# di cui ~150 e ~480 di import). Mentre il lettore apre il libro si
# aspetta lo schermo per secondi: e' tempo libero, e ogni attesa lascia il
# GIL al thread che carica.
PRECARICA = ("actions.matematica", "docx", "fpdf")


def _precarica(moduli: tuple[str, ...] = PRECARICA) -> threading.Thread:
    """Importa `moduli` in un thread, e torna subito (anche studio_libro, per il Word)."""
    import importlib

    def _importa() -> None:
        for modulo in moduli:
            try:
                importlib.import_module(modulo)
            except Exception:  # noqa: BLE001 — chi lo usa dopo lo reimporta e vede l'errore vero
                pass

    filo = threading.Thread(target=_importa, name="compiti-precarica", daemon=True)
    filo.start()
    return filo


class DomandaConsegna(CompitiError):
    """Nel registro c'e' un compito che forse e' della materia chiesta: si chiede prima."""

    def __init__(self, incerti: list[str]) -> None:
        super().__init__("non so se è della materia chiesta: " + " / ".join(incerti))
        self.incerti = incerti


def consegne_dal_registro(materia: str, giorno: date | None) -> list[str]:
    """Il testo dei compiti di quella materia, dal registro.

    Con il giorno: quelli da consegnare quel giorno. Senza: quelli dei
    prossimi sette giorni.

    Il latino non ha una materia sua: sta sotto "Lingua e letteratura
    italiana", spesso senza dirlo (vedi actions/materia_compito.py). Per
    latino e italiano quindi si guarda anche il testo: chiesto latino, si
    prendono i pezzi di latino; chiesto italiano, si lasciano. Un compito
    che dal testo non si capisce, chiesto latino, fa DomandaConsegna, ma
    solo se non c'e' niente di sicuro.
    """
    import actions.classeviva_control as CV
    from actions import materia_compito as MC

    if not CV.is_linked():
        raise CompitiError("il registro ClasseViva non è collegato, quindi non so quali sono i compiti: dimmi "
                           "pagina e numeri degli esercizi")
    try:
        inizio, fine = CV._intervallo(giorno.isoformat() if giorno else "",
                                      giorno.isoformat() if giorno else "", "")
        eventi, avviso = CV.agenda_e_compiti(inizio, fine)
    except CV.ClasseVivaError as e:
        raise CompitiError(str(e)) from None
    testi: list[str] = []
    incerti: list[str] = []
    guarda_il_testo = MC.chiede_latino(materia) or MC.chiede_italiano(materia)
    for e in eventi:
        g = CV._data(e.get("evtDatetimeBegin"))
        if e.get("evtCode") != CV.CODICE_COMPITI or g is None or not inizio <= g <= fine:
            continue
        if guarda_il_testo and MC.materia_condivisa(e.get("subjectDesc")):
            sicuri, dubbi = MC.della_richiesta(materia, e.get("subjectDesc"), CV._testo_evento(e))
            testi += sicuri
            incerti += dubbi
        elif CV.materia_corrisponde(materia, e.get("subjectDesc")):
            testi.append(CV._testo_evento(e))
    # Senza la sezione Compiti un elenco vuoto non vuol dire "non ce ne
    # sono": si chiede la consegna invece di dirlo.
    if avviso and not testi:
        raise CompitiError(f"{avviso}, quindi non so quali sono i compiti: dimmi pagina e numeri degli esercizi")
    if incerti and not testi:
        raise DomandaConsegna(incerti)
    if incerti:
        print(f"[Compiti] sotto Italiano c'è anche «{' / '.join(incerti)[:120]}»: dal testo non so se è {materia}, "
              "lo lascio")
    return testi


def domanda_incerti(incerti: list[str], materia: str, strumento: str, campo: str) -> str:
    """Cosa chiedere all'utente per un compito che forse e' di `materia`."""
    testo = " / ".join(incerti)[:300]
    return (f"NON HO ANCORA COMINCIATO: nel registro il latino è scritto sotto Italiano, e c'è «{testo}»: dal "
            f"testo non capisco se è di {materia} o di italiano. Chiedi all'utente, in una frase, se è di "
            f"{materia}. Se sì, richiama {strumento} con gli stessi dati e '{campo}' = quel testo; se no, digli "
            f"che di {materia} nel registro non c'è niente.")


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
        except DomandaConsegna as d:
            return domanda_incerti(d.incerti, materia, "compiti_libro", "consegna")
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
    from actions import compiti_latino

    # Il latino ha un lavoro suo in mezzo (niente conti da verificare), e
    # tutto il resto uguale: consegna, libro, modello, file.
    latino = compiti_latino.e_latino(prep.materia, prep.libro)
    tempi = ultimi_tempi = Tempi()
    if latino:
        _precarica(("docx", "fpdf"))
    else:
        _precarica()
    try:
        lettore = Lettore(prep.materia, prep.motore, tempi=tempi, libro=prep.libro, avvisa=a_voce,
                          fermati=fermati)
        fai = compiti_latino.svolgi if latino else svolgi
        percorso, riassunto = fai(prep.consegna, prep.materia, prep.giorno, lettore.pagina,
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
