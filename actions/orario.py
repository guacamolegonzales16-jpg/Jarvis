"""
actions/orario.py
-----------------
L'orario delle lezioni: lo strumento `orario` ("che materie ho domani?",
"quando ho matematica?", "domani c'e' latino?").

DA DOVE VIENE
Da config/orario.json: un elenco di materie per giorno, trascritto dalla
foto dell'orario settimanale il 2026-10-07. L'orario cambia una o due
volte l'anno, non ogni giorno: un file scritto a mano basta, e per
rispondere non serve il registro (ne' le sue credenziali, ne' la rete).
Il file si rilegge a ogni domanda: e' piccolo, e un orario corretto vale
subito, senza riavviare.

IL GIORNO LO CONTA IL CODICE
Il modello passa il giorno come l'ha detto l'utente ("domani", "venerdi'",
"lunedi' prossimo", o una data), e il giorno della settimana lo calcola
`giorno_da`. E' proprio il conto che un modello sbaglia, e un giovedi'
scambiato per venerdi' e' un orario sbagliato detto con sicurezza.

LE MATERIE COME LE DICE CHI PARLA
"mate", "ginnastica", "educazione fisica", "storia dell'arte", "chimica":
`materia_da` le riporta alla materia scritta nell'orario. Prima il nome
intero, poi i sinonimi, poi una parola contenuta, poi l'inizio della
parola: cosi' "educazione fisica" e' motoria e non fisica, e "storia
dell'arte" e' arte e non storia.

COSA NON SA
Le vacanze, gli scioperi, le uscite anticipate, e a che ora suonano le
campanelle. Lo dice la dichiarazione in main.py, perche' il modello non
indovini "adesso hai latino".

Legge e basta: sta in `_SOLO_LETTURA` (core/errori_tool.py), e in `PURI`
(core/lezioni.py) perche' il risultato e' scritto qui, con le materie
dell'utente, senza testo di altri dentro.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from typing import Any

PERCORSO = Path(__file__).resolve().parent.parent / "config" / "orario.json"

# Il nome del giorno, nell'ordine di date.weekday(): 0 e' lunedi'.
GIORNI = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
        "settembre", "ottobre", "novembre", "dicembre")

# I giorni detti rispetto a oggi.
_RELATIVI = {"oggi": 0, "domani": 1, "dopodomani": 2, "ieri": -1}

# Altri nomi della stessa materia. Valgono solo se la materia a destra e'
# nell'orario: un orario che ha "chimica" per conto suo la trova per nome.
_SINONIMI = {
    "ginnastica": "motoria", "educazione fisica": "motoria", "ed fisica": "motoria",
    "scienze motorie": "motoria", "scienze motorie e sportive": "motoria", "educazione motoria": "motoria",
    "disegno": "arte", "storia dell arte": "arte", "disegno e storia dell arte": "arte",
    "biologia": "scienze", "chimica": "scienze", "scienze naturali": "scienze", "scienze della terra": "scienze",
    "religione cattolica": "religione", "irc": "religione",
    "lingua inglese": "inglese", "english": "inglese", "lingua straniera": "inglese",
    "lingua e cultura straniera": "inglese",
    "lingua e cultura latina": "latino",
    "lingua e letteratura italiana": "italiano",
}

# Sotto queste lettere l'inizio di una parola non dice quale materia:
# "fi" e' fisica o filosofia, "st" e' storia e basta ma per caso.
_INIZIO_MINIMO = 3


class OrarioError(Exception):
    """L'orario non c'e' o non si legge. Il messaggio e' per il modello."""


def _normale(testo: Any) -> str:
    """Minuscole, senza accenti ne' punteggiatura: "Storia dell'Arte" → "storia dell arte"."""
    senza_accenti = unicodedata.normalize("NFKD", str(testo or "")).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", senza_accenti.lower()).split())


# Il giorno per intero (come si scrive in orario.json) e, quando lo si
# dice, anche abbreviato ("ven").
_GIORNO_INTERO = {_normale(g): i for i, g in enumerate(GIORNI)}
_GIORNO_DETTO = _GIORNO_INTERO | {nome[:3]: i for nome, i in _GIORNO_INTERO.items()}


# ══════════════════════════════════════════════════════════════════════
#  Il file
# ══════════════════════════════════════════════════════════════════════

def carica(percorso: Path | None = None) -> dict[int, list[str]]:
    """{0: [le materie del lunedi', ora per ora], ...}: solo i giorni con scuola.

    Un'ora vuota ("") resta al suo posto, cosi' le ore dopo tengono il loro
    numero; quelle vuote in fondo si tolgono, perche' sono ore che non ci sono.
    """
    file = percorso or PERCORSO
    try:
        dati = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise OrarioError("il file config/orario.json non c'è") from None
    except (OSError, ValueError) as e:
        raise OrarioError(f"il file config/orario.json non si legge ({type(e).__name__})") from None
    giorni = dati.get("giorni") if isinstance(dati, dict) else None
    if not isinstance(giorni, dict):
        raise OrarioError("in config/orario.json manca la sezione 'giorni'")
    tabella: dict[int, list[str]] = {}
    for nome, materie in giorni.items():
        indice = _GIORNO_INTERO.get(_normale(nome))
        if indice is None:
            raise OrarioError(f"in config/orario.json c'è un giorno che non conosco, «{nome}»")
        if not isinstance(materie, list) or not all(m is None or isinstance(m, str) for m in materie):
            raise OrarioError(f"in config/orario.json le ore di {GIORNI[indice]} non sono un elenco di materie")
        ore = [" ".join((m or "").split()) for m in materie]
        while ore and not ore[-1]:
            ore.pop()
        if ore:
            tabella[indice] = ore
    if not tabella:
        raise OrarioError("in config/orario.json non c'è nemmeno un giorno di scuola")
    return tabella


# ══════════════════════════════════════════════════════════════════════
#  Il giorno e la materia, come li dice chi parla
# ══════════════════════════════════════════════════════════════════════

def giorno_da(detto: str, oggi: date) -> date | None:
    """Il giorno detto, come data; None se non si capisce.

    "lunedì" e' il primo lunedi' da oggi, oggi compreso (detto di lunedi',
    e' oggi); "lunedì prossimo" e' il primo dopo oggi; "venerdì della
    settimana prossima" e' quello della settimana che viene, anche se
    questo venerdi' deve ancora arrivare.
    """
    data = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", detto)
    if data:
        try:
            return date(int(data.group(1)), int(data.group(2)), int(data.group(3)))
        except ValueError:
            return None
    parole = _normale(detto).split()
    for parola in parole:
        if parola in _RELATIVI:
            return oggi + timedelta(days=_RELATIVI[parola])
    prossimo = any(p in ("prossimo", "prossima") for p in parole)
    for parola in parole:
        indice = _GIORNO_DETTO.get(parola)
        if indice is None:
            continue
        if prossimo and "settimana" in parole:
            return oggi - timedelta(days=oggi.weekday()) + timedelta(days=7 + indice)
        avanti = (indice - oggi.weekday()) % 7
        if avanti == 0 and prossimo:
            avanti = 7
        return oggi + timedelta(days=avanti)
    return None


def _vuole_la_settimana(detto: str) -> bool:
    """"settimana", "tutta la settimana", "tutto l'orario": l'orario intero."""
    return any(p in ("settimana", "tutto", "tutta", "intero", "completo", "orario") for p in _normale(detto).split())


def materia_da(detta: str, tabella: dict[int, list[str]]) -> str | None:
    """La materia dell'orario che l'utente intende; None se non c'e' o se potrebbero essere due."""
    materie = {_normale(m): m for ore in tabella.values() for m in ore if m}
    testo = re.sub(r"^(di|la|il|l)\s+", "", _normale(detta))
    if not testo:
        return None
    if testo in materie:
        return materie[testo]
    sinonimo = _SINONIMI.get(testo)
    if sinonimo in materie:
        return materie[sinonimo]
    # "lezione di ginnastica", "l'ora di storia dell'arte": i sinonimi
    # prima, i piu' lunghi prima, e solo dopo i nomi delle materie, cosi'
    # "educazione fisica" non diventa fisica.
    for nome in sorted(_SINONIMI, key=len, reverse=True):
        if _SINONIMI[nome] in materie and re.search(rf"\b{re.escape(nome)}\b", testo):
            return materie[_SINONIMI[nome]]
    contenute = [n for n in materie if re.search(rf"\b{re.escape(n)}\b", testo)]
    if len(contenute) == 1:
        return materie[contenute[0]]
    if contenute:
        return None
    if len(testo) >= _INIZIO_MINIMO:
        inizi = [n for n in materie if n.startswith(testo)]
        if len(inizi) == 1:
            return materie[inizi[0]]
    return None


# ══════════════════════════════════════════════════════════════════════
#  Le frasi
# ══════════════════════════════════════════════════════════════════════

def _maiuscola(testo: str) -> str:
    return testo[:1].upper() + testo[1:]


def _etichetta(giorno: date, oggi: date) -> str:
    """"domani, giovedì 8 ottobre": il nome relativo, se c'e', e sempre la data."""
    nome = f"{GIORNI[giorno.weekday()]} {giorno.day} {MESI[giorno.month - 1]}"
    relativo = {0: "oggi", 1: "domani", 2: "dopodomani", -1: "ieri"}.get((giorno - oggi).days)
    return f"{relativo}, {nome}" if relativo else nome


def _ore(numeri: list[int]) -> str:
    """[1, 2] → "1ª e 2ª ora"; [3] → "3ª ora"."""
    scritte = [f"{n}ª" for n in numeri]
    elenco = scritte[0] if len(scritte) == 1 else ", ".join(scritte[:-1]) + " e " + scritte[-1]
    return f"{elenco} ora"


def _quante(ore: list[str]) -> str:
    n = sum(1 for m in ore if m)
    return "1 ora" if n == 1 else f"{n} ore"


def _lezioni(ore: list[str]) -> str:
    """"filosofia (1ª e 2ª ora), latino (3ª ora), ...": le ore di fila della stessa materia vanno insieme."""
    pezzi: list[str] = []
    inizio = 0
    while inizio < len(ore):
        fine = inizio
        while fine + 1 < len(ore) and ore[fine + 1] == ore[inizio]:
            fine += 1
        pezzi.append(f"{ore[inizio] or 'ora libera'} ({_ore(list(range(inizio + 1, fine + 2)))})")
        inizio = fine + 1
    return ", ".join(pezzi)


def _numeri(tabella: dict[int, list[str]], giorno: date, materia: str) -> list[int]:
    """A che ore c'e' `materia` quel giorno: [1, 2], o [] se non c'e'."""
    return [n for n, m in enumerate(tabella.get(giorno.weekday(), []), 1) if m == materia]


def _prossimo_giorno_di_scuola(tabella: dict[int, list[str]], dopo: date) -> date:
    giorno = dopo + timedelta(days=1)
    while giorno.weekday() not in tabella:
        giorno += timedelta(days=1)
    return giorno


def _prossima_volta(tabella: dict[int, list[str]], materia: str, dopo: date, oggi: date) -> str:
    """"venerdì 9 ottobre, alla 1ª ora": la prima volta dopo `dopo`, con il nome relativo a `oggi`.

    `materia` viene dall'orario, quindi in sette giorni c'e' sempre.
    """
    for passo in range(1, 8):
        giorno = dopo + timedelta(days=passo)
        numeri = _numeri(tabella, giorno, materia)
        if numeri:
            return f"{_etichetta(giorno, oggi)}, alla {_ore(numeri)}"
    return "mai"


def _giorno(tabella: dict[int, list[str]], giorno: date, oggi: date) -> str:
    etichetta = _maiuscola(_etichetta(giorno, oggi))
    ore = tabella.get(giorno.weekday())
    if ore:
        return f"{etichetta}, {_quante(ore)}: {_lezioni(ore)}."
    prossimo = _prossimo_giorno_di_scuola(tabella, giorno)
    ore = tabella[prossimo.weekday()]
    return (f"{etichetta} non c'è scuola. Il prossimo giorno di scuola è {_etichetta(prossimo, oggi)}, "
            f"{_quante(ore)}: {_lezioni(ore)}.")


def _settimana(tabella: dict[int, list[str]]) -> str:
    return "\n".join(f"{_maiuscola(GIORNI[i])}, {_quante(ore)}: {_lezioni(ore)}." for i, ore in sorted(tabella.items()))


def _quando(tabella: dict[int, list[str]], materia: str, oggi: date) -> str:
    """Tutte le ore della settimana di `materia`, se oggi c'e', e la prossima volta dopo oggi."""
    righe: list[str] = []
    totale = 0
    for indice, ore in sorted(tabella.items()):
        numeri = [n for n, m in enumerate(ore, 1) if m == materia]
        if numeri:
            righe.append(f"{GIORNI[indice]} {_ore(numeri)}")
            totale += len(numeri)
    testo = f"{_maiuscola(materia)}: {'; '.join(righe)}. {'1 ora' if totale == 1 else f'{totale} ore'} a settimana."
    oggi_ci_sono = _numeri(tabella, oggi, materia)
    if oggi_ci_sono:
        testo += f" Oggi c'è, alla {_ore(oggi_ci_sono)}."
    return testo + f" La prossima volta dopo oggi: {_prossima_volta(tabella, materia, oggi, oggi)}."


def _materia_quel_giorno(tabella: dict[int, list[str]], materia: str, giorno: date, oggi: date) -> str:
    etichetta = _etichetta(giorno, oggi)
    numeri = _numeri(tabella, giorno, materia)
    if numeri:
        return f"Sì: {etichetta}, c'è {materia}, alla {_ore(numeri)}."
    if giorno.weekday() not in tabella:
        senza = f"{_maiuscola(etichetta)} non c'è scuola"
    else:
        senza = f"{_maiuscola(etichetta)}, {materia} non c'è"
    return f"No. {senza}. La prossima volta: {_prossima_volta(tabella, materia, giorno, oggi)}."


def _tutte(tabella: dict[int, list[str]]) -> list[str]:
    """Le materie dell'orario, una volta sola, nell'ordine in cui compaiono."""
    return list(dict.fromkeys(m for _, ore in sorted(tabella.items()) for m in ore if m))


# ══════════════════════════════════════════════════════════════════════
#  Lo strumento
# ══════════════════════════════════════════════════════════════════════

def orario(parameters: dict[str, Any] | None = None, player: Any = None, oggi: date | None = None) -> str:
    """Le lezioni di un giorno (`giorno`), o quando c'e' una materia (`materia`), o tutte e due.

    Senza giorno: oggi, se oggi c'e' scuola, altrimenti il prossimo giorno
    di scuola. `player` non serve: c'e' per avere la stessa firma degli
    altri strumenti.
    """
    richiesta = parameters or {}
    oggi = oggi or date.today()
    try:
        tabella = carica()
    except OrarioError as e:
        print(f"[Orario] {e}")
        return f"Non ho l'orario: {e}."
    detto = str(richiesta.get("giorno") or "").strip()
    materia_detta = str(richiesta.get("materia") or "").strip()

    materia = None
    if materia_detta:
        materia = materia_da(materia_detta, tabella)
        if materia is None:
            return f"Nell'orario non trovo «{materia_detta}». Le materie sono: {', '.join(_tutte(tabella))}."

    giorno = giorno_da(detto, oggi) if detto else None
    if detto and giorno is None:
        if not _vuole_la_settimana(detto):
            return (f"Non ho capito che giorno è «{detto}»: richiamami con 'oggi', 'domani', un giorno della "
                    f"settimana o una data AAAA-MM-GG.")
        return _quando(tabella, materia, oggi) if materia else _settimana(tabella)
    if materia and giorno is None:
        return _quando(tabella, materia, oggi)
    if giorno is None:
        giorno = oggi if oggi.weekday() in tabella else _prossimo_giorno_di_scuola(tabella, oggi)
    if materia:
        return _materia_quel_giorno(tabella, materia, giorno, oggi)
    return _giorno(tabella, giorno, oggi)
