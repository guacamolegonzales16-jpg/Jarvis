"""
actions/verifica_simulata/modelli.py
------------------------------------
I template degli esercizi: uno per tipo, con i coefficienti scelti a caso.

COME SI OTTIENE UN RISULTATO "PULITO"
Si parte dal risultato e si costruisce il testo all'indietro: prima gli zeri
interi di una disequazione, poi il testo (x−a)(x−b)/(x−c) ≥ 0 sviluppato;
prima la primitiva, poi la funzione da integrare. Cosi' il risultato e'
intero o una frazione piccola per costruzione, senza provare a caso finche'
non viene bello.

PERCHE' I RISULTATI NON LI CALCOLA SYMPY
Il risultato di ogni template nasce dalla costruzione (gli zeri scelti,
la regola di derivazione applicata a mano, la tabella dei segni fatta con
le frazioni), mai da sp.solve o sp.diff. E' la condizione perche' la
verifica di controllo.py sia indipendente: la' SymPy risolve l'esercizio
partendo dal solo testo, e se i due risultati coincidono e' perche' sono
giusti tutti e due, non perche' uno e' la copia dell'altro. SymPy qui si usa
solo per scrivere il testo (sviluppare un prodotto, stampare una formula).

I PASSAGGI
Ogni passaggio e' un Passo di verifica_passaggi: una spiegazione e
un'espressione. Nel campo `punto` c'e' la catena a cui appartiene, e dice a
controllo.py con cosa confrontarla:
  ""/"problema"   il problema riscritto (parte dal testo, arriva al risultato)
  "dato:<k>"      riscritture del dato k del problema (la funzione di un limite)
  "valore:<k>"    conti che devono valere il risultato k calcolato da SymPy
  "primitiva"     primitive: si controllano derivandole
  "esplicita:<k>" equazioni in x e y: si esplicita la y e si confronta
  "libera..."     conti che partono da se' stessi (il primo non e' verificabile)
Dentro una catena `a_parte` segna i conti a parte (studio del segno, casi),
come nei compiti.

Una catena parte dal risultato indipendente (SymPy) o dal testo, mai dal
template: un passaggio verificato e' equivalente alla verita', non a quello
che il template voleva dire.
"""

from __future__ import annotations

import math
import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from fractions import Fraction as Q
from typing import Any

from actions.verifica_passaggi import Passo

LIVELLI = ("facile", "medio", "difficile")
# Quanto possono essere grandi i numeri, per livello.
_AMPIEZZA = {"facile": 4, "medio": 6, "difficile": 9}
# Quanto il livello alza la difficolta' di un esercizio a parita' di template.
_SPINTA = {"facile": 0.0, "medio": 0.25, "difficile": 0.5}
REL = (">", ">=", "<", "<=")
_GIRA = {">": "<", ">=": "<=", "<": ">", "<=": ">="}


# ══════════════════════════════════════════════════════════════════════
#  Le strutture
# ══════════════════════════════════════════════════════════════════════

@dataclass
class Problema:
    """L'esercizio come lo riceve il risolutore indipendente: tipo e dati, niente soluzione."""

    tipo: str
    dati: dict[str, str]


@dataclass
class Bozza:
    """Un esercizio generato, prima (e dopo) il controllo."""

    modello: str
    argomento: str
    consegna: str                # "Risolvi la disequazione"
    testo: str                   # la formula dell'esercizio, in notazione lineare
    problema: Problema
    risposte: dict[str, str]     # chiave → risultato del template, da confrontare con SymPy
    risultato: str               # come va scritto nelle soluzioni (parti separate da " ;; ")
    passi: list[Passo]
    metodo: str
    tipi_errore: tuple[str, ...] = ()
    complessita: float = 0.0     # 0..1, dai parametri scelti
    difficolta: float = 0.0      # base del template + complessita' + livello
    coerenza: bool | None = None
    incoerenza: str = ""


@dataclass(frozen=True)
class Modello:
    id: str
    argomento: str
    base: float                  # 1 (primo esercizio di una verifica) .. 5 (ultimo)
    tipi_errore: tuple[str, ...]
    costruisci: Callable[[random.Random, str], Bozza] = field(compare=False, repr=False)


CATALOGO: dict[str, Modello] = {}


def bozza_da(dati: dict[str, Any]) -> Bozza:
    """La Bozza da un dizionario (quello che attraversa il processo a parte)."""
    d = dict(dati)
    d["problema"] = Problema(**d["problema"])
    d["passi"] = [Passo(**p) for p in d["passi"]]
    d["tipi_errore"] = tuple(d.get("tipi_errore") or ())
    return Bozza(**d)


def modello(id_: str, argomento: str, base: float, *tipi: str) -> Callable[[Callable[..., Bozza]], Callable[..., Bozza]]:
    def registra(f: Callable[..., Bozza]) -> Callable[..., Bozza]:
        CATALOGO[id_] = Modello(id_, argomento, base, tuple(tipi), f)
        return f
    return registra


def costruisci(id_: str, livello: str, seme: int) -> Bozza:
    """Il template `id_` con i numeri del seme: stesso seme, stesso esercizio."""
    m = CATALOGO[id_]
    livello = livello if livello in LIVELLI else "medio"
    bozza = m.costruisci(random.Random(seme), livello)
    bozza.modello, bozza.argomento, bozza.tipi_errore = m.id, m.argomento, m.tipi_errore
    bozza.complessita = max(0.0, min(1.0, bozza.complessita))
    bozza.difficolta = round(m.base + 0.4 * bozza.complessita + _SPINTA[livello], 3)
    return bozza


# ══════════════════════════════════════════════════════════════════════
#  Scrivere i numeri e le formule
# ══════════════════════════════════════════════════════════════════════

def _sp() -> Any:
    import sympy
    return sympy


def _simboli() -> tuple[Any, Any]:
    sp = _sp()
    return sp.Symbol("x"), sp.Symbol("y")


def q(v: Any) -> str:
    """Un numero razionale in notazione lineare: 3, -3, 3/2."""
    v = Q(v)
    return str(v.numerator) if v.denominator == 1 else f"{v.numerator}/{v.denominator}"


def qp(v: Any) -> str:
    """Come q, fra parentesi se negativo o frazione: per metterlo dentro un prodotto."""
    s = q(v)
    return f"({s})" if Q(v) < 0 or "/" in s else s


def meno(a: Any, v: str = "x") -> str:
    """"x - 3", "x + 3", "x": il binomio v − a."""
    a = Q(a)
    if a == 0:
        return v
    return f"{v} - {q(a)}" if a > 0 else f"{v} + {q(-a)}"


def _par(s: str) -> str:
    return s if re.fullmatch(r"[\w.]+", s) else f"({s})"


def fr(num: str, den: str) -> str:
    return f"{_par(num)}/{_par(den)}"


def lin(e: Any) -> str:
    """Un'espressione SymPy in notazione lineare, leggibile da leggi() e dal quaderno."""
    from actions.matematica import scrivi

    t = scrivi(e)
    t = re.sub(r"\bexp\(", "e^(", t)
    t = re.sub(r"\blog\(", "ln(", t)
    return re.sub(r"(?<![A-Za-z_])E(?![A-Za-z_0-9])", "e", t)


def poli(e: Any) -> str:
    return lin(_sp().expand(e))


def P(spiegazione: str, espressione: str = "", catena: str = "", a_parte: bool = False) -> Passo:
    return Passo(spiegazione, espressione, catena, a_parte)


def _intero(caso: random.Random, amp: int, zero: bool = False, escludi: tuple[Any, ...] = ()) -> int:
    while True:
        n = caso.randint(-amp, amp)
        if (zero or n != 0) and n not in escludi:
            return n


def _distinti(caso: random.Random, k: int, amp: int, zero: bool = True) -> list[int]:
    scelti: list[int] = []
    while len(scelti) < k:
        scelti.append(_intero(caso, amp, zero, tuple(scelti)))
    return scelti


def _combina(termini: list[tuple[Any, str]]) -> str:
    """[(1, "y''"), (-3, "y'"), (2, "y")] → "y'' - 3*y' + 2*y": niente 1*, niente termini nulli."""
    parti = []
    for c, nome in termini:
        c = Q(c)
        if c == 0:
            continue
        corpo = q(abs(c)) if not nome else nome if abs(c) == 1 else f"{q(abs(c))}*{nome}"
        if not parti:
            parti.append(f"-{corpo}" if c < 0 else corpo)
        else:
            parti.append(f" {'-' if c < 0 else '+'} {corpo}")
    return "".join(parti) or "0"


def _con_segno(n: Any, dopo: str) -> str:
    """" + 3/(x - 1)" o " - 3/(x - 1)": un termine con il suo segno, senza "+ -3"."""
    return f" {'+' if Q(n) >= 0 else '-'} {q(abs(Q(n)))}{dopo}"


# ── Polinomi in una variabile, a mano ────────────────────────────────
# Per i prodotti notevoli il risultato E' lo sviluppo: calcolarlo con
# sp.expand vorrebbe dire fare lo stesso conto del risolvitore, e la verifica
# confronterebbe SymPy con SymPy. Qui si moltiplica con le frazioni, come sul
# quaderno. Un polinomio e' {grado: coefficiente}.
Poli = dict[int, Q]


def pmul(a: Poli, b: Poli) -> Poli:
    fuori: Poli = {}
    for i, u in a.items():
        for j, v in b.items():
            fuori[i + j] = fuori.get(i + j, Q(0)) + u * v
    return {k: v for k, v in fuori.items() if v != 0}


def padd(a: Poli, b: Poli, segno_b: int = 1) -> Poli:
    fuori = dict(a)
    for k, v in b.items():
        fuori[k] = fuori.get(k, Q(0)) + segno_b * v
    return {k: v for k, v in fuori.items() if v != 0}


def ppow(a: Poli, n: int) -> Poli:
    fuori: Poli = {0: Q(1)}
    for _ in range(n):
        fuori = pmul(fuori, a)
    return fuori


def pscrivi(p: Poli, v: str = "x") -> str:
    """{2: 4, 1: -12, 0: 9} → "4*x^2 - 12*x + 9"."""
    if not p:
        return "0"
    parti = []
    for grado in sorted(p, reverse=True):
        c = p[grado]
        potenza = "" if grado == 0 else v if grado == 1 else f"{v}^{grado}"
        if grado == 0:
            corpo = q(abs(c))
        elif abs(c) == 1:
            corpo = potenza
        else:
            corpo = f"{q(abs(c))}*{potenza}"
        segno_ = "-" if c < 0 else "+"
        parti.append(f"-{corpo}" if not parti and c < 0 else corpo if not parti else f" {segno_} {corpo}")
    return "".join(parti)


# ══════════════════════════════════════════════════════════════════════
#  Gli insiemi, fatti a mano (con le frazioni, senza SymPy)
# ══════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class Tratto:
    """Un intervallo: None = infinito."""

    da: Q | None = None
    a: Q | None = None
    chiuso_da: bool = False
    chiuso_a: bool = False


def segno(zeri_num: list[Any], zeri_den: list[Any], a_destra: int, rel: str) -> list[Tratto]:
    """La tabella dei segni di una frazione con zeri semplici e distinti.

    A destra dell'ultimo punto critico il segno e' `a_destra`; a ogni punto
    cambia. Gli zeri del numeratore sono compresi se la disuguaglianza e'
    larga, quelli del denominatore mai.
    """
    num, den = [Q(z) for z in zeri_num], [Q(z) for z in zeri_den]
    critici = sorted(set(num) | set(den))
    if len(critici) != len(num) + len(den):
        raise ValueError("zeri non distinti")
    voluto = 1 if rel in (">", ">=") else -1
    largo = rel in (">=", "<=")
    bordi: list[Q | None] = [None, *critici, None]
    fuori = []
    for i in range(len(critici) + 1):
        if a_destra * (-1) ** (len(critici) - i) == voluto:
            da, a = bordi[i], bordi[i + 1]
            fuori.append(Tratto(da, a, largo and da in num, largo and a in num))
    return fuori


def _basso(t: Tratto, u: Tratto) -> tuple[Q | None, bool]:
    if t.da is None:
        return u.da, u.chiuso_da
    if u.da is None or t.da > u.da:
        return t.da, t.chiuso_da
    if u.da > t.da:
        return u.da, u.chiuso_da
    return t.da, t.chiuso_da and u.chiuso_da


def _alto(t: Tratto, u: Tratto) -> tuple[Q | None, bool]:
    if t.a is None:
        return u.a, u.chiuso_a
    if u.a is None or t.a < u.a:
        return t.a, t.chiuso_a
    if u.a < t.a:
        return u.a, u.chiuso_a
    return t.a, t.chiuso_a and u.chiuso_a


def interseca(A: list[Tratto], B: list[Tratto]) -> list[Tratto]:
    fuori = []
    for t in A:
        for u in B:
            (da, cd), (a, ca) = _basso(t, u), _alto(t, u)
            if da is not None and a is not None and (da > a or (da == a and not (cd and ca))):
                continue
            fuori.append(Tratto(da, a, cd, ca))
    return sorted(fuori, key=lambda t: (t.da is not None, t.da or 0))


def intervallo(da: Any = None, a: Any = None, chiuso_da: bool = False, chiuso_a: bool = False) -> list[Tratto]:
    return [Tratto(None if da is None else Q(da), None if a is None else Q(a), chiuso_da, chiuso_a)]


def da_relazione(rel: str, valore: Any) -> list[Tratto]:
    """x rel valore, come insieme."""
    v = Q(valore)
    return {">": intervallo(v), ">=": intervallo(v, chiuso_da=True),
            "<": intervallo(a=v), "<=": intervallo(a=v, chiuso_a=True)}[rel]


def scrivi_insieme(tratti: list[Tratto], v: str = "x") -> str:
    """"x < -2 ∨ 1 <= x < 3", "impossibile", "per ogni x reale"."""
    if not tratti:
        return "impossibile"
    parti = []
    for t in tratti:
        if t.da is None and t.a is None:
            return f"per ogni {v} reale"
        if t.da is None:
            parti.append(f"{v} {'<=' if t.chiuso_a else '<'} {q(t.a)}")
        elif t.a is None:
            parti.append(f"{v} {'>=' if t.chiuso_da else '>'} {q(t.da)}")
        elif t.da == t.a:
            parti.append(f"{v} = {q(t.da)}")
        else:
            parti.append(f"{q(t.da)} {'<=' if t.chiuso_da else '<'} {v} {'<=' if t.chiuso_a else '<'} {q(t.a)}")
    return " ∨ ".join(parti)


def scrivi_valori(valori: list[Any], v: str = "x") -> str:
    """Le soluzioni di un'equazione: "x = -1 ∨ x = 3", o "impossibile"."""
    if not valori:
        return "impossibile"
    return " ∨ ".join(f"{v} = {q(s)}" for s in sorted({Q(s) for s in valori}))


_PAROLE_REL = {">": "positiva", ">=": "positiva o nulla", "<": "negativa", "<=": "negativa o nulla"}


def _regola_dei_segni(rel: str, esclusi: list[Any], compresi: list[Any]) -> str:
    frase = (f"Regola dei segni: la frazione è {_PAROLE_REL[rel]} dove numeratore e denominatore hanno "
             f"segno {'concorde' if rel in ('>', '>=') else 'discorde'}")
    if esclusi:
        frase += f"; {', '.join('x = ' + q(e) for e in esclusi)} si esclude perché annulla il denominatore"
    if compresi and rel in (">=", "<="):
        frase += f"; {', '.join('x = ' + q(c) for c in compresi)} si comprende perché lì la frazione vale 0"
    return frase + ". La soluzione è"


def _segno_fattore(fattore: str, zero: Any, pendenza: int, denominatore: bool = False) -> list[Passo]:
    """Lo studio del segno di un fattore di primo grado, come conto a parte (due passaggi)."""
    chi = "Il denominatore" if denominatore else "Il numeratore"
    dove = f"x {'>' if pendenza > 0 else '<'} {q(zero)}"
    passi = [P(f"{chi}: studio quando {fattore} è positivo", f"{fattore} > 0", a_parte=True),
             P(f"{chi} è positivo per {dove} e si annulla in x = {q(zero)}", dove, a_parte=True)]
    return passi


# ══════════════════════════════════════════════════════════════════════
#  Disequazioni fratte
# ══════════════════════════════════════════════════════════════════════

_METODO_FRATTE = ("È una disequazione fratta: non si moltiplica per il denominatore, perché non se ne conosce il "
                  "segno. Si porta tutto nella forma N/D ≷ 0, si studia il segno di numeratore e denominatore e si "
                  "applica la regola dei segni. Errore tipico: comprendere nella soluzione uno zero del "
                  "denominatore, dove la frazione non esiste.")


@modello("fratta_semplice", "disequazioni_fratte", 1, "studio_segno", "condizione_esistenza")
def _fratta_semplice(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    a, b = _distinti(caso, 2, amp)
    rel = caso.choice(REL)
    N, D = meno(a), meno(b)
    testo = f"{fr(N, D)} {rel} 0"
    sol = scrivi_insieme(segno([a], [b], 1, rel))
    passi = [*_segno_fattore(N, a, 1), *_segno_fattore(D, b, 1, True),
             P(_regola_dei_segni(rel, [b], [a]), sol)]
    return Bozza("", "", "Risolvi la disequazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_FRATTE, complessita=(abs(a) + abs(b)) / (2 * amp))


@modello("fratta_trinomio", "disequazioni_fratte", 2.5, "studio_segno", "condizione_esistenza", "scomposizione")
def _fratta_trinomio(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    amp = _AMPIEZZA[livello]
    a, b = sorted(_distinti(caso, 2, amp))
    c = _intero(caso, amp, True, (a, b))
    rovescio = livello != "facile" and caso.random() < 0.5        # denominatore c − x: il segno si gira
    rel = caso.choice(REL)
    N = poli((x - a) * (x - b))
    D = (f"{q(c)} - x" if c else "-x") if rovescio else meno(c)
    testo = f"{fr(N, D)} {rel} 0"
    sol = scrivi_insieme(segno([a, b], [c], -1 if rovescio else 1, rel))
    fattori = f"({meno(a)})*({meno(b)})"
    passi = [P(f"Scompongo il numeratore: cerco due numeri con somma {q(-(a + b))} e prodotto {q(a * b)}: "
               f"sono {q(-a)} e {q(-b)}", f"{fattori}/{_par(D)} {rel} 0"),
             P("Il numeratore: studio quando il trinomio è positivo", f"{fattori} > 0", a_parte=True),
             P(f"Un trinomio con a > 0 è positivo fuori dalle radici {q(a)} e {q(b)}",
               f"x < {q(a)} ∨ x > {q(b)}", a_parte=True),
             P("Il denominatore: studio quando è positivo", f"{D} > 0", a_parte=True),
             P(f"Il denominatore è positivo per x {'<' if rovescio else '>'} {q(c)}"
               + (": attenzione, il coefficiente di x è negativo" if rovescio else ""),
               f"x {'<' if rovescio else '>'} {q(c)}", a_parte=True),
             P(_regola_dei_segni(rel, [c], [a, b]), sol)]
    return Bozza("", "", "Risolvi la disequazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_FRATTE,
                 complessita=0.5 * rovescio + (abs(a) + abs(b) + abs(c)) / (6 * amp))


@modello("fratta_da_portare", "disequazioni_fratte", 3.5, "verso_disequazione", "condizione_esistenza",
         "studio_segno")
def _fratta_da_portare(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    amp = _AMPIEZZA[livello]
    a, r = _distinti(caso, 2, amp)
    m = _intero(caso, 3)
    k = m * (r - a)
    rel = caso.choice(REL)
    D = meno(a)
    testo = f"{k}/{_par(D)} {rel} {m}"
    numeratore = poli(m * (r - x))
    sol = scrivi_insieme(segno([r], [a], -1 if m > 0 else 1, rel))
    passi = [P("Non moltiplico per il denominatore: non so se è positivo o negativo, e il verso potrebbe "
               "cambiare. Porto tutto a primo membro", f"{k}/{_par(D)} - {qp(m)} {rel} 0"),
             P("Faccio il denominatore comune", f"({k} - {qp(m)}*({D}))/{_par(D)} {rel} 0"),
             P("Svolgo i conti al numeratore", f"{fr(numeratore, D)} {rel} 0"),
             P("Il numeratore: studio quando è positivo", f"{numeratore} > 0", a_parte=True),
             P(f"È positivo per x {'<' if m > 0 else '>'} {q(r)}" + (" (il coefficiente di x è negativo: "
               "dividendo il verso si gira)" if m > 0 else ""), f"x {'<' if m > 0 else '>'} {q(r)}", a_parte=True),
             *_segno_fattore(D, a, 1, True),
             P(_regola_dei_segni(rel, [a], [r]), sol)]
    return Bozza("", "", "Risolvi la disequazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_FRATTE + " Qui prima va portato tutto a primo membro.",
                 complessita=(abs(k) + abs(m)) / (4 * amp))


@modello("fratta_due_trinomi", "disequazioni_fratte", 4.5, "studio_segno", "condizione_esistenza", "scomposizione")
def _fratta_due_trinomi(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    amp = _AMPIEZZA[livello]
    a, b, c, d = _distinti(caso, 4, amp)
    a, b = sorted((a, b))
    c, d = sorted((c, d))
    rel = caso.choice(REL)
    N, D = poli((x - a) * (x - b)), poli((x - c) * (x - d))
    testo = f"{fr(N, D)} {rel} 0"
    sol = scrivi_insieme(segno([a, b], [c, d], 1, rel))
    fn, fd = f"({meno(a)})*({meno(b)})", f"({meno(c)})*({meno(d)})"
    passi = [P("Scompongo numeratore e denominatore: sono due trinomi di secondo grado", f"{fn}/({fd}) {rel} 0"),
             P("Il numeratore: studio quando è positivo", f"{fn} > 0", a_parte=True),
             P(f"È positivo fuori dalle radici {q(a)} e {q(b)}", f"x < {q(a)} ∨ x > {q(b)}", a_parte=True),
             P("Il denominatore: studio quando è positivo", f"{fd} > 0", a_parte=True),
             P(f"È positivo fuori dalle radici {q(c)} e {q(d)}; in quei due punti la frazione non esiste",
               f"x < {q(c)} ∨ x > {q(d)}", a_parte=True),
             P(_regola_dei_segni(rel, [c, d], [a, b]), sol)]
    return Bozza("", "", "Risolvi la disequazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_FRATTE + " Con quattro punti critici la tabella dei segni ha "
                 "cinque intervalli: conviene scriverla tutta.", complessita=sum(map(abs, (a, b, c, d))) / (4 * amp))


# ══════════════════════════════════════════════════════════════════════
#  Valore assoluto
# ══════════════════════════════════════════════════════════════════════

_METODO_ASSOLUTO = ("|A| < k (con k > 0) vuol dire −k < A < k; |A| > k vuol dire A < −k oppure A > k. Si toglie "
                    "il valore assoluto così e si risolve quello che resta. Errore tipico: scrivere per |A| > k "
                    "un sistema invece dell'unione delle due soluzioni.")


def _togli_assoluto(dentro: str, rel: str, k: Any) -> str:
    if rel in ("<", "<="):
        return f"-{q(k)} {rel} {dentro} {rel} {q(k)}"
    return f"{dentro} {_GIRA[rel]} -{q(k)} ∨ {dentro} {rel} {q(k)}"


@modello("assoluto_semplice", "disequazioni_valore_assoluto", 1, "casi_valore_assoluto")
def _assoluto_semplice(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    a, k = _intero(caso, amp, True), caso.randint(1, amp)
    rel = caso.choice(REL)
    dentro = meno(a)
    testo = f"|{dentro}| {rel} {k}"
    if rel in ("<", "<="):
        tratti = intervallo(a - k, a + k, rel == "<=", rel == "<=")
        medio = f"{q(a - k)} {rel} x {rel} {q(a + k)}"
    else:
        tratti = [*da_relazione(_GIRA[rel], a - k), *da_relazione(rel, a + k)]
        medio = f"x {_GIRA[rel]} {q(a - k)} ∨ x {rel} {q(a + k)}"
    sol = scrivi_insieme(tratti)
    come = (f"la distanza di x da {q(a)} è minore di {k}" if rel[0] == "<"
            else f"la distanza di x da {q(a)} è maggiore di {k}")
    passi = [P(f"Tolgo il valore assoluto: {come}", _togli_assoluto(dentro, rel, k)),
             P(f"Aggiungo {q(a)} a tutti i membri", medio),
             P("La soluzione è", sol)]
    return Bozza("", "", "Risolvi la disequazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_ASSOLUTO, complessita=(abs(a) + k) / (2 * amp))


@modello("assoluto_lineare", "disequazioni_valore_assoluto", 2.5, "casi_valore_assoluto", "verso_disequazione")
def _assoluto_lineare(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    amp = _AMPIEZZA[livello]
    m = caso.choice((2, 3) if livello == "facile" else (2, 3, -2, -3))
    c, w = _intero(caso, amp // 2 + 1, True), caso.randint(1, amp // 2 + 1)
    termine = -m * c
    k = abs(m) * w
    rel = caso.choice(REL)
    dentro = poli(m * x + termine)
    testo = f"|{dentro}| {rel} {k}"
    basso, alto = Q(-k - termine), Q(k - termine)
    if rel in ("<", "<="):
        tratti = intervallo(c - w, c + w, rel == "<=", rel == "<=")
        medio = f"{q(basso)} {rel} {m}*x {rel} {q(alto)}"
    else:
        tratti = [*da_relazione(_GIRA[rel], c - w), *da_relazione(rel, c + w)]
        medio = f"{m}*x {_GIRA[rel]} {q(basso)} ∨ {m}*x {rel} {q(alto)}"
    sol = scrivi_insieme(tratti)
    dividi = (f"Divido per {m}: è negativo, quindi il verso di ogni disuguaglianza si gira" if m < 0
              else f"Divido per {m}, che è positivo: il verso resta")
    passi = [P("Tolgo il valore assoluto", _togli_assoluto(dentro, rel, k)),
             P(f"Sottraggo {q(termine)} a tutti i membri", medio),
             P(dividi, sol)]
    return Bozza("", "", "Risolvi la disequazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_ASSOLUTO + " Attenzione quando si divide per un numero negativo: "
                 "il verso cambia.", complessita=0.4 * (m < 0) + (abs(c) + w) / (2 * amp))


@modello("assoluto_quadrato", "disequazioni_valore_assoluto", 3.5, "casi_valore_assoluto", "intersezione_sistema")
def _assoluto_quadrato(caso: random.Random, livello: str) -> Bozza:
    p = caso.randint(1, 2 if livello == "facile" else 3)
    qq = p + 2 * caso.randint(1, 2)
    s, k = (p * p + qq * qq) // 2, (qq * qq - p * p) // 2
    rel = caso.choice(REL)
    largo = rel in ("<=", ">=")
    testo = f"|x^2 - {s}| {rel} {k}"
    if rel in ("<", "<="):
        tratti = [*intervallo(-qq, -p, largo, largo), *intervallo(p, qq, largo, largo)]
        passi = [P("Tolgo il valore assoluto", f"-{k} {rel} x^2 - {s} {rel} {k}"),
                 P(f"Aggiungo {s}", f"{p * p} {rel} x^2 {rel} {qq * qq}"),
                 P("È un sistema di due disequazioni", f"x^2 {_GIRA[rel]} {p * p} ; x^2 {rel} {qq * qq}"),
                 P("Prima disequazione: studio x² rispetto al quadrato", f"x^2 {_GIRA[rel]} {p * p}", a_parte=True),
                 P(f"x² {_GIRA[rel]} {p * p} fuori dalle radici ±{p}",
                   f"x {rel} -{p} ∨ x {_GIRA[rel]} {p}", a_parte=True),
                 P("Seconda disequazione", f"x^2 {rel} {qq * qq}", a_parte=True),
                 P(f"x² {rel} {qq * qq} fra le radici ±{qq}", f"-{qq} {rel} x {rel} {qq}", a_parte=True)]
    else:
        tratti = [*intervallo(a=-qq, chiuso_a=largo), *intervallo(-p, p, largo, largo),
                  *intervallo(qq, chiuso_da=largo)]
        passi = [P("Tolgo il valore assoluto", _togli_assoluto(f"x^2 - {s}", rel, k)),
                 P(f"Aggiungo {s}", f"x^2 {_GIRA[rel]} {p * p} ∨ x^2 {rel} {qq * qq}"),
                 P(f"x² {_GIRA[rel]} {p * p} fra le radici ±{p}", f"-{p} {_GIRA[rel]} x {_GIRA[rel]} {p}",
                   a_parte=True),
                 P(f"x² {rel} {qq * qq} fuori dalle radici ±{qq}", f"x {_GIRA[rel]} -{qq} ∨ x {rel} {qq}",
                   a_parte=True)]
    sol = scrivi_insieme(tratti)
    passi.append(P("Metto insieme le soluzioni: " + ("sono vere tutte e due insieme, quindi l'intersezione"
                                                     if rel[0] == "<" else "basta una delle due, quindi l'unione"),
                   sol))
    return Bozza("", "", "Risolvi la disequazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_ASSOLUTO + " Dopo aver tolto il valore assoluto restano "
                 "disequazioni di secondo grado: una doppia disuguaglianza è un sistema.", complessita=qq / 7)


@modello("assoluto_due", "disequazioni_valore_assoluto", 4.5, "casi_valore_assoluto", "intersezione_sistema")
def _assoluto_due(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    a, b = sorted(_distinti(caso, 2, amp))
    k = (b - a) + 2 * caso.randint(1, 3)
    rel = caso.choice(REL)
    largo = rel in ("<=", ">=")
    h1, h2 = Q(a + b - k, 2), Q(a + b + k, 2)
    testo = f"|{meno(a)}| + |{meno(b)}| {rel} {k}"
    if rel[0] == "<":
        tratti = intervallo(h1, h2, largo, largo)
    else:
        tratti = [*intervallo(a=h1, chiuso_a=largo), *intervallo(h2, chiuso_da=largo)]
    sol = scrivi_insieme(tratti)
    primo = interseca(intervallo(a=a), da_relazione(_GIRA[rel], h1))
    terzo = interseca(intervallo(b, chiuso_da=True), da_relazione(rel, h2))
    in_mezzo = (b - a < k) if rel == "<" else (b - a <= k) if rel == "<=" else (b - a > k) if rel == ">" else b - a >= k
    passi = [P(f"I valori assoluti cambiano forma in x = {a} e in x = {b}: divido la retta in tre intervalli",
               f"x < {a} ∨ {a} <= x < {b} ∨ x >= {b}"),
             P(f"Per x < {a} tutti e due gli argomenti sono negativi", f"x < {a} ; {a + b} - 2*x {rel} {k}",
               a_parte=True),
             P("Risolvo: dividendo per −2 il verso si gira", f"x < {a} ; x {_GIRA[rel]} {q(h1)}", a_parte=True),
             P("Soluzioni del primo intervallo", scrivi_insieme(primo), a_parte=True),
             P(f"Per {a} ≤ x < {b} il primo è positivo e il secondo negativo: la x si semplifica",
               f"{a} <= x < {b} ; {b - a} {rel} {k}", a_parte=True),
             P("Soluzioni dell'intervallo centrale: " + ("tutto l'intervallo" if in_mezzo else "nessuna"),
               scrivi_insieme(intervallo(a, b, True, False) if in_mezzo else []), a_parte=True),
             P(f"Per x ≥ {b} tutti e due sono positivi", f"x >= {b} ; 2*x - {a + b} {rel} {k}" if a + b >= 0
               else f"x >= {b} ; 2*x + {-(a + b)} {rel} {k}", a_parte=True),
             P("Risolvo", f"x >= {b} ; x {rel} {q(h2)}", a_parte=True),
             P("Soluzioni del terzo intervallo", scrivi_insieme(terzo), a_parte=True),
             P("Unisco le soluzioni dei tre intervalli", sol)]
    return Bozza("", "", "Risolvi la disequazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, "Con due valori assoluti si divide la retta nei punti dove gli argomenti "
                 "si annullano; in ogni intervallo si toglie il valore assoluto con il segno giusto, si risolve e "
                 "si tengono solo le soluzioni che stanno nell'intervallo. Errore tipico: dimenticare di "
                 "intersecare con l'intervallo del caso.", complessita=(b - a) / (2 * amp))


# ══════════════════════════════════════════════════════════════════════
#  Equazioni fratte
# ══════════════════════════════════════════════════════════════════════

_METODO_EQ_FRATTE = ("Prima le condizioni di esistenza: i valori che annullano un denominatore non possono essere "
                     "soluzioni. Poi si moltiplica per il denominatore comune e si risolve. Errore tipico: "
                     "accettare una soluzione che annulla un denominatore.")


@modello("eq_fratta_semplice", "equazioni_fratte", 1, "condizione_esistenza", "calcolo_algebrico")
def _eq_fratta_semplice(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    a, s = _distinti(caso, 2, amp, zero=True)
    k = caso.choice([n for n in range(-3, 4) if n not in (0, 1)])
    p = k * (s - a) - s
    testo = f"{fr(meno(-p), meno(a))} = {k}"
    ce = f"x != {q(a)}"
    passi = [P(f"Condizione di esistenza: x ≠ {q(a)}. Con questa condizione moltiplico i due membri per "
               f"{meno(a)}", f"{meno(-p)} = {k}*({meno(a)}) ; {ce}"),
             P("Porto le x a sinistra e i numeri a destra", f"{1 - k}*x = {q(-k * a - p)} ; {ce}"),
             P(f"Divido per {1 - k}", f"x = {q(s)} ; {ce}"),
             P(f"x = {q(s)} è diverso da {q(a)}, quindi è accettabile", f"x = {q(s)}")]
    sol = f"x = {q(s)}"
    return Bozza("", "", "Risolvi l'equazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_EQ_FRATTE, complessita=(abs(a) + abs(s)) / (2 * amp))


@modello("eq_fratta_proporzione", "equazioni_fratte", 2.5, "condizione_esistenza", "calcolo_algebrico")
def _eq_fratta_proporzione(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    for _ in range(500):
        p, r = _distinti(caso, 2, amp)
        A, B = _distinti(caso, 2, 5)
        s = Q(A * r - B * p, A - B)
        if s.denominator == 1 and s not in (p, r) and abs(s) <= 2 * amp:
            break
    else:                                                    # pragma: no cover
        raise ValueError("parametri non trovati")
    testo = f"{A}/{_par(meno(p))} = {B}/{_par(meno(r))}"
    ce = f"x != {q(p)} ; x != {q(r)}"
    passi = [P(f"Condizioni di esistenza: x ≠ {q(p)} e x ≠ {q(r)}. Moltiplico in croce",
               f"{A}*({meno(r)}) = {B}*({meno(p)}) ; {ce}"),
             P("Svolgo i prodotti e porto le x a sinistra", f"{A - B}*x = {q(A * r - B * p)} ; {ce}"),
             P(f"Divido per {A - B}", f"x = {q(s)} ; {ce}"),
             P("La soluzione rispetta le condizioni di esistenza", f"x = {q(s)}")]
    sol = f"x = {q(s)}"
    return Bozza("", "", "Risolvi l'equazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_EQ_FRATTE, complessita=(abs(A) + abs(B)) / 10)


@modello("eq_fratta_estranea", "equazioni_fratte", 3.5, "condizione_esistenza", "scomposizione")
def _eq_fratta_estranea(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    amp = _AMPIEZZA[livello]
    a, d, r = _distinti(caso, 3, amp)
    m = _intero(caso, 3)
    R = poli((a + r + m - d) * x - a * (m + r))
    den = poli((x - a) * (x - d))
    sinistra = f"x/{_par(meno(a))}{_con_segno(m, '/' + _par(meno(d)))}"
    testo = f"{sinistra} = {fr(R, den)}"
    ce = f"x != {q(a)} ; x != {q(d)}"
    quadr = poli((x - a) * (x - r))
    passi = [P(f"Scompongo il denominatore a destra: {den} = ({meno(a)})({meno(d)}), che è anche il "
               "denominatore comune", f"{sinistra} = {_par(R)}/(({meno(a)})*({meno(d)}))"),
             P(f"Condizioni di esistenza: x ≠ {q(a)} e x ≠ {q(d)}. Moltiplico tutto per il denominatore comune",
               f"x*({meno(d)}) + {qp(m)}*({meno(a)}) = {R} ; {ce}"),
             P("Porto tutto a primo membro e riduco i termini simili", f"{quadr} = 0 ; {ce}"),
             P("Risolvo l'equazione di secondo grado", f"{quadr} = 0", a_parte=True),
             P("Scompongo", f"({meno(a)})*({meno(r)}) = 0", a_parte=True),
             P("Legge di annullamento del prodotto", scrivi_valori([a, r]), a_parte=True),
             P(f"x = {q(a)} non è accettabile: annulla un denominatore. Resta", f"x = {q(r)}")]
    sol = f"x = {q(r)}"
    return Bozza("", "", "Risolvi l'equazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_EQ_FRATTE + " Qui una delle due soluzioni trovate va scartata.",
                 complessita=(abs(a) + abs(d) + abs(r)) / (3 * amp))


@modello("eq_fratta_impossibile", "equazioni_fratte", 4.5, "condizione_esistenza", "calcolo_algebrico")
def _eq_fratta_impossibile(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    a = caso.randint(1, amp)
    b = caso.randint(1, 3)
    s = caso.choice((a, -a)) if caso.random() < (0.6 if livello == "difficile" else 0.35) else \
        _intero(caso, amp, True, (a, -a))
    k = 2 * b * s
    testo = f"{b}/{_par(meno(a))} + {b}/{_par(meno(-a))} = {k}/(x^2 - {a * a})"
    ce = f"x != {a} ; x != -{a}"
    accettabile = s not in (a, -a)
    sol = f"x = {q(s)}" if accettabile else "impossibile"
    passi = [P(f"x² − {a * a} = (x − {a})(x + {a}) è il denominatore comune. Condizioni di esistenza: "
               f"x ≠ ±{a}. Moltiplico tutto per il denominatore comune", f"{b}*(x + {a}) + {b}*(x - {a}) = {k} ; {ce}"),
             P("Svolgo i conti", f"{2 * b}*x = {k} ; {ce}"),
             P(f"Divido per {2 * b}", f"x = {q(s)} ; {ce}"),
             P("La soluzione rispetta le condizioni di esistenza" if accettabile else
               f"x = {q(s)} annulla un denominatore: non è accettabile, e l'equazione è impossibile", sol)]
    return Bozza("", "", "Risolvi l'equazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_EQ_FRATTE + " Può anche succedere che l'unica soluzione sia "
                 "esclusa: allora l'equazione è impossibile.", complessita=0.6 * (not accettabile) + a / (2 * amp))


# ══════════════════════════════════════════════════════════════════════
#  Equazioni con valore assoluto
# ══════════════════════════════════════════════════════════════════════

_METODO_EQ_ASSOLUTO = ("|A| = k con k > 0 vuol dire A = k oppure A = −k. Quando dall'altra parte c'è l'incognita "
                       "si studiano i due casi (A ≥ 0 e A < 0) e si tengono solo le soluzioni che rispettano il "
                       "caso. Errore tipico: non controllare le soluzioni di ogni caso.")


@modello("eq_assoluto_semplice", "equazioni_valore_assoluto", 1, "casi_valore_assoluto")
def _eq_assoluto_semplice(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    a, k = _intero(caso, amp, True), caso.randint(1, amp)
    testo = f"|{meno(a)}| = {k}"
    sol = scrivi_valori([a - k, a + k])
    passi = [P(f"|A| = {k} vuol dire A = {k} oppure A = −{k}", f"{meno(a)} = -{k} ∨ {meno(a)} = {k}"),
             P(f"Aggiungo {q(a)}", sol)]
    return Bozza("", "", "Risolvi l'equazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_EQ_ASSOLUTO, complessita=(abs(a) + k) / (2 * amp))


@modello("eq_assoluto_lineare", "equazioni_valore_assoluto", 2.5, "casi_valore_assoluto", "calcolo_algebrico")
def _eq_assoluto_lineare(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    amp = _AMPIEZZA[livello]
    m = caso.choice((2, 3, -2, -3))
    c, w = _intero(caso, amp // 2 + 1, True), caso.randint(1, amp // 2 + 1)
    termine, k = -m * c, abs(m) * w
    dentro = poli(m * x + termine)
    testo = f"|{dentro}| = {k}"
    sol = scrivi_valori([c - w, c + w])
    passi = [P(f"|A| = {k} vuol dire A = −{k} oppure A = {k}", f"{dentro} = -{k} ∨ {dentro} = {k}"),
             P(f"Sottraggo {q(termine)}", f"{m}*x = {q(-k - termine)} ∨ {m}*x = {q(k - termine)}"),
             P(f"Divido per {m}", sol)]
    return Bozza("", "", "Risolvi l'equazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_EQ_ASSOLUTO, complessita=(abs(c) + w) / (2 * amp) + 0.2 * (m < 0))


@modello("eq_assoluto_casi", "equazioni_valore_assoluto", 3.5, "casi_valore_assoluto", "condizione_esistenza")
def _eq_assoluto_casi(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    amp = _AMPIEZZA[livello]
    for _ in range(2000):
        a, c = _intero(caso, amp, True), _intero(caso, 2 * amp, True)
        m = caso.choice((2, 3, -2, -3))
        x1, x2 = Q(a + c, 1 - m), Q(a - c, 1 + m)
        if x1.denominator != 1 or x2.denominator != 1:
            continue
        v1, v2 = x1 >= a, x2 < a
        if v1 != v2 or (livello == "difficile" and v1 and v2):
            break
    else:                                                    # pragma: no cover
        raise ValueError("parametri non trovati")
    destra = poli(m * x + c)
    testo = f"|{meno(a)}| = {destra}"
    valide = [s for s, v in ((x1, v1), (x2, v2)) if v]
    sol = scrivi_valori(valide)
    passi = [P(f"Primo caso: x ≥ {q(a)}, l'argomento è positivo o nullo e il valore assoluto si toglie così com'è",
               f"x >= {q(a)} ; {meno(a)} = {destra}", a_parte=True),
             P("Risolvo l'equazione di primo grado", f"x >= {q(a)} ; x = {q(x1)}", a_parte=True),
             P(f"x = {q(x1)} {'rispetta' if v1 else 'NON rispetta'} la condizione x ≥ {q(a)}",
               f"x = {q(x1)}" if v1 else "impossibile", a_parte=True),
             P(f"Secondo caso: x < {q(a)}, l'argomento è negativo e il valore assoluto lo cambia di segno",
               f"x < {q(a)} ; {q(a)} - x = {destra}", a_parte=True),
             P("Risolvo", f"x < {q(a)} ; x = {q(x2)}", a_parte=True),
             P(f"x = {q(x2)} {'rispetta' if v2 else 'NON rispetta'} la condizione x < {q(a)}",
               f"x = {q(x2)}" if v2 else "impossibile", a_parte=True),
             P("Unisco le soluzioni accettabili dei due casi", sol)]
    return Bozza("", "", "Risolvi l'equazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_EQ_ASSOLUTO, complessita=(abs(a) + abs(c)) / (3 * amp))


@modello("eq_assoluto_quadrato", "equazioni_valore_assoluto", 4.5, "casi_valore_assoluto")
def _eq_assoluto_quadrato(caso: random.Random, livello: str) -> Bozza:
    p = caso.randint(1, 3)
    qq = p + 2 * caso.randint(1, 2)
    s, k = (p * p + qq * qq) // 2, (qq * qq - p * p) // 2
    testo = f"|x^2 - {s}| = {k}"
    sol = scrivi_valori([-qq, -p, p, qq])
    passi = [P(f"|A| = {k} vuol dire A = −{k} oppure A = {k}", f"x^2 - {s} = -{k} ∨ x^2 - {s} = {k}"),
             P(f"Aggiungo {s}", f"x^2 = {p * p} ∨ x^2 = {qq * qq}"),
             P("Ogni equazione x² = c con c > 0 ha due soluzioni opposte", sol)]
    return Bozza("", "", "Risolvi l'equazione", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_EQ_ASSOLUTO + " Qui dopo aver tolto il valore assoluto restano "
                 "due equazioni pure di secondo grado.", complessita=qq / 7)


# ══════════════════════════════════════════════════════════════════════
#  Sistemi di disequazioni
# ══════════════════════════════════════════════════════════════════════

_METODO_SISTEMI_DIS = ("In un sistema le disequazioni devono essere vere tutte insieme: si risolve ciascuna per conto "
                       "suo e poi si fa l'intersezione delle soluzioni, aiutandosi con un grafico. Errore tipico: "
                       "fare l'unione invece dell'intersezione.")


def _lineare_da_risolvere(caso: random.Random, amp: int) -> tuple[str, list[Tratto], list[Passo], str]:
    """Una disequazione mx + q rel 0 con la sua soluzione e i due passaggi a parte."""
    m, r = _intero(caso, 3), _intero(caso, amp, True)
    rel = caso.choice(REL)
    x, _ = _simboli()
    testo = f"{poli(m * x - m * r)} {rel} 0"
    verso = rel if m > 0 else _GIRA[rel]
    passi = [P(f"Risolvo {testo}", testo, a_parte=True),
             P(f"Divido per {m}" + (": è negativo, il verso si gira" if m < 0 else ""), f"x {verso} {q(r)}",
               a_parte=True)]
    return testo, da_relazione(verso, r), passi, f"x {verso} {q(r)}"


@modello("sistema_dis_lineare", "sistemi_disequazioni", 1, "intersezione_sistema", "verso_disequazione")
def _sistema_dis_lineare(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    t1, s1, p1, r1 = _lineare_da_risolvere(caso, amp)
    t2, s2, p2, r2 = _lineare_da_risolvere(caso, amp)
    testo = f"{t1} ; {t2}"
    sol = scrivi_insieme(interseca(s1, s2))
    passi = [*p1, *p2, P("Il sistema equivale a", f"{r1} ; {r2}"),
             P("Faccio l'intersezione delle due soluzioni", sol)]
    return Bozza("", "", "Risolvi il sistema di disequazioni", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_SISTEMI_DIS, complessita=0.3)


def _trinomio_da_risolvere(caso: random.Random, amp: int) -> tuple[str, list[Tratto], list[Passo]]:
    x, _ = _simboli()
    a, b = sorted(_distinti(caso, 2, amp))
    rel = caso.choice(REL)
    testo = f"{poli((x - a) * (x - b))} {rel} 0"
    tratti = segno([a, b], [], 1, rel)
    passi = [P(f"Risolvo {testo}: scompongo il trinomio", f"({meno(a)})*({meno(b)}) {rel} 0", a_parte=True),
             P(f"Il trinomio è {'positivo fuori' if rel[0] == '>' else 'negativo fra'} le radici {q(a)} e {q(b)}",
               scrivi_insieme(tratti), a_parte=True)]
    return testo, tratti, passi


@modello("sistema_dis_trinomio", "sistemi_disequazioni", 2.5, "intersezione_sistema", "studio_segno")
def _sistema_dis_trinomio(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    t1, s1, p1 = _trinomio_da_risolvere(caso, amp)
    t2, s2, p2, r2 = _lineare_da_risolvere(caso, amp)
    testo = f"{t1} ; {t2}"
    sol = scrivi_insieme(interseca(s1, s2))
    passi = [*p1, *p2, P(f"Faccio l'intersezione delle due soluzioni ({scrivi_insieme(s1)} e {r2})", sol)]
    return Bozza("", "", "Risolvi il sistema di disequazioni", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_SISTEMI_DIS, complessita=0.5)


@modello("sistema_dis_fratta", "sistemi_disequazioni", 3.5, "intersezione_sistema", "studio_segno",
         "condizione_esistenza")
def _sistema_dis_fratta(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    a, b = _distinti(caso, 2, amp)
    rel1 = caso.choice(REL)
    k = caso.randint(1, amp)
    rel2 = caso.choice(("<", "<="))
    t1, t2 = f"{fr(meno(a), meno(b))} {rel1} 0", f"x^2 - {k * k} {rel2} 0"
    s1, s2 = segno([a], [b], 1, rel1), segno([-k, k], [], 1, rel2)
    testo = f"{t1} ; {t2}"
    sol = scrivi_insieme(interseca(s1, s2))
    passi = [P(f"Prima disequazione, fratta: {t1}", t1, a_parte=True),
             P(f"Studio del segno: zero del numeratore {q(a)}, del denominatore {q(b)} (escluso)",
               scrivi_insieme(s1), a_parte=True),
             P(f"Seconda disequazione: {t2}", t2, a_parte=True),
             P(f"x² − {k * k} {'<' if rel2 == '<' else '≤'} 0 fra le radici ±{k}", scrivi_insieme(s2), a_parte=True),
             P("Faccio l'intersezione delle due soluzioni", sol)]
    return Bozza("", "", "Risolvi il sistema di disequazioni", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_SISTEMI_DIS, complessita=(abs(a) + abs(b) + k) / (3 * amp))


@modello("sistema_dis_tre", "sistemi_disequazioni", 4.5, "intersezione_sistema", "studio_segno")
def _sistema_dis_tre(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    t1, s1, p1 = _trinomio_da_risolvere(caso, amp)
    t2, s2, p2, _r2 = _lineare_da_risolvere(caso, amp)
    a, b = _distinti(caso, 2, amp)
    rel3 = caso.choice(REL)
    t3, s3 = f"{fr(meno(a), meno(b))} {rel3} 0", segno([a], [b], 1, rel3)
    testo = f"{t1} ; {t2} ; {t3}"
    sol = scrivi_insieme(interseca(interseca(s1, s2), s3))
    passi = [*p1, *p2,
             P(f"Terza disequazione, fratta: {t3}", t3, a_parte=True),
             P("Studio del segno di numeratore e denominatore", scrivi_insieme(s3), a_parte=True),
             P("Faccio l'intersezione delle tre soluzioni", sol)]
    return Bozza("", "", "Risolvi il sistema di disequazioni", testo, Problema("relazione", {"espressione": testo}),
                 {"": sol}, sol, passi, _METODO_SISTEMI_DIS + " Con tre disequazioni il grafico delle soluzioni "
                 "ha tre righe.", complessita=0.6)


# ══════════════════════════════════════════════════════════════════════
#  Sistemi lineari
# ══════════════════════════════════════════════════════════════════════

_METODO_SISTEMI = ("Si elimina un'incognita (per riduzione: si moltiplicano le equazioni per numeri scelti in modo "
                   "che sommandole o sottraendole un'incognita sparisca), si trova l'altra e la si sostituisce. "
                   "Errore tipico: sbagliare un segno nel moltiplicare un'equazione.")


def _riduzione(a1: int, b1: int, c1: Any, a2: int, b2: int, c2: Any, x0: Any, y0: Any) -> list[Passo]:
    det = a1 * b2 - a2 * b1
    return [P(f"Moltiplico la prima equazione per {qp(b2)} e la seconda per {qp(b1)}, poi sottraggo: la y si "
              "elimina", f"{det}*x = {q(Q(c1) * b2 - Q(c2) * b1)}", "valore:x"),
            P(f"Divido per {det}", f"x = {q(x0)}", "valore:x"),
            P(f"Sostituisco x = {q(x0)} nella prima equazione", f"{a1}*{qp(x0)} + {qp(b1)}*y = {q(c1)}", "valore:y"),
            P("Risolvo nella y", f"y = {q(y0)}", "valore:y")]


@modello("sistema_somma_differenza", "sistemi_lineari", 1, "calcolo_algebrico")
def _sistema_somma_differenza(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    x0, y0 = _intero(caso, amp, True), _intero(caso, amp, True)
    s, d = x0 + y0, x0 - y0
    testo = f"x + y = {s} ; x - y = {d}"
    passi = [P("Sommo membro a membro le due equazioni: la y si elimina", f"2*x = {s + d}", "valore:x"),
             P("Divido per 2", f"x = {x0}", "valore:x"),
             P(f"Sostituisco x = {x0} nella prima", f"{qp(x0)} + y = {s}", "valore:y"),
             P("Ricavo la y", f"y = {y0}", "valore:y")]
    sol = f"x = {x0} ; y = {y0}"
    return Bozza("", "", "Risolvi il sistema", testo, Problema("sistema_lineare", {"equazioni": testo}),
                 {"x": str(x0), "y": str(y0)}, sol, passi, _METODO_SISTEMI,
                 complessita=(abs(x0) + abs(y0)) / (2 * amp))


@modello("sistema_riduzione", "sistemi_lineari", 2.5, "calcolo_algebrico")
def _sistema_riduzione(caso: random.Random, livello: str) -> Bozza:
    x, y = _simboli()
    amp = _AMPIEZZA[livello]
    while True:
        a1, b1, a2, b2 = (_intero(caso, 5) for _ in range(4))
        if a1 * b2 - a2 * b1 != 0:
            break
    x0, y0 = _intero(caso, amp, True), _intero(caso, amp, True)
    c1, c2 = a1 * x0 + b1 * y0, a2 * x0 + b2 * y0
    testo = f"{lin(a1 * x + b1 * y)} = {c1} ; {lin(a2 * x + b2 * y)} = {c2}"
    sol = f"x = {x0} ; y = {y0}"
    return Bozza("", "", "Risolvi il sistema", testo, Problema("sistema_lineare", {"equazioni": testo}),
                 {"x": str(x0), "y": str(y0)}, sol, _riduzione(a1, b1, c1, a2, b2, c2, x0, y0), _METODO_SISTEMI,
                 complessita=sum(map(abs, (a1, b1, a2, b2))) / 20)


@modello("sistema_da_discutere", "sistemi_lineari", 3.5, "calcolo_algebrico", "determinante")
def _sistema_da_discutere(caso: random.Random, livello: str) -> Bozza:
    x, y = _simboli()
    a, b = _intero(caso, 4), _intero(caso, 4)
    c = _intero(caso, 6, True)
    k = caso.choice((2, 3, -2))
    impossibile = caso.random() < 0.5
    c2 = k * c + (_intero(caso, 3) if impossibile else 0)
    testo = f"{lin(a * x + b * y)} = {c} ; {lin(k * a * x + k * b * y)} = {c2}"
    esito = "impossibile" if impossibile else "indeterminato"
    passi = [P("Calcolo il determinante dei coefficienti", f"{a}*{qp(k * b)} - {qp(b)}*{qp(k * a)}", "valore:D"),
             P("Il determinante è zero: le due rette hanno lo stesso coefficiente angolare", "0", "valore:D"),
             P(f"Moltiplico la prima equazione per {k} e la sottraggo dalla seconda: le incognite spariscono "
               f"e resta 0 = {c2 - k * c}", f"0 = {c2 - k * c}", "libera"),
             P("È una contraddizione: nessuna coppia la soddisfa" if impossibile else
               "È un'identità: la seconda equazione è la prima moltiplicata per " + str(k), "", "libera")]
    return Bozza("", "", "Risolvi il sistema e dì se è determinato, impossibile o indeterminato", testo,
                 Problema("sistema_lineare", {"equazioni": testo}), {"": esito}, esito, passi,
                 "Prima di risolvere si guarda il determinante dei coefficienti: se è diverso da zero il sistema ha "
                 "una sola soluzione; se è zero le equazioni sono proporzionali nei coefficienti, e il sistema è "
                 "impossibile (termini noti non proporzionali, rette parallele) o indeterminato (rette "
                 "coincidenti). Errore tipico: dividere per zero senza accorgersene.", complessita=0.5)


@modello("sistema_frazionario", "sistemi_lineari", 4.5, "calcolo_algebrico")
def _sistema_frazionario(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    p1, p2, p3, p4 = (caso.choice((2, 3, 4, 6)) for _ in range(4))
    x0, y0 = _intero(caso, amp, True), _intero(caso, amp, True)
    s1, s2 = Q(x0, p1) + Q(y0, p2), Q(x0, p3) - Q(y0, p4)
    testo = f"x/{p1} + y/{p2} = {q(s1)} ; x/{p3} - y/{p4} = {q(s2)}"
    l1, l2 = math.lcm(p1, p2, s1.denominator), math.lcm(p3, p4, s2.denominator)
    a1, b1, c1 = l1 // p1, l1 // p2, s1 * l1
    a2, b2, c2 = l2 // p3, -(l2 // p4), s2 * l2
    passi = [P(f"Tolgo i denominatori: moltiplico la prima equazione per {l1} e la seconda per {l2}. Diventano "
               f"{a1}x + {b1}y = {q(c1)} e {a2}x − {-b2}y = {q(c2)}", "", "libera"),
             *_riduzione(a1, b1, c1, a2, b2, c2, x0, y0)]
    sol = f"x = {x0} ; y = {y0}"
    return Bozza("", "", "Risolvi il sistema", testo, Problema("sistema_lineare", {"equazioni": testo}),
                 {"x": str(x0), "y": str(y0)}, sol, passi, _METODO_SISTEMI + " Con i coefficienti frazionari "
                 "conviene prima moltiplicare ogni equazione per il minimo comune multiplo dei denominatori.",
                 complessita=(l1 + l2) / 24)


# ══════════════════════════════════════════════════════════════════════
#  Scomposizioni e prodotti notevoli
# ══════════════════════════════════════════════════════════════════════

_METODO_SCOMPOSIZIONI = ("Nell'ordine: raccoglimento totale, prodotti notevoli (differenza di quadrati, quadrato di "
                         "binomio, somma o differenza di cubi), trinomio caratteristico, raccoglimento parziale, "
                         "regola di Ruffini. Si continua finché ogni fattore è irriducibile. Errore tipico: fermarsi "
                         "a una scomposizione parziale.")


def _fattorizza(testo: str, risultato: str, passi: list[Passo], complessita: float, metodo: str = "") -> Bozza:
    return Bozza("", "", "Scomponi in fattori", testo, Problema("fattorizza", {"espressione": testo}),
                 {"": risultato}, risultato, passi, metodo or _METODO_SCOMPOSIZIONI, complessita=complessita)


@modello("trinomio_caratteristico", "scomposizioni", 1, "scomposizione")
def _trinomio_caratteristico(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    amp = _AMPIEZZA[livello]
    a, b = _distinti(caso, 2, amp)
    testo = poli((x - a) * (x - b))
    ris = f"({meno(a)})*({meno(b)})"
    passi = [P(f"È un trinomio caratteristico: cerco due numeri con somma {q(-(a + b))} e prodotto {q(a * b)}: "
               f"sono {q(-a)} e {q(-b)}", ris)]
    return _fattorizza(testo, ris, passi, (abs(a) + abs(b)) / (2 * amp))


@modello("differenza_quadrati", "scomposizioni", 2, "scomposizione", "prodotti_notevoli")
def _differenza_quadrati(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    m, n = caso.randint(1, 4), caso.randint(1, 7)
    while math.gcd(m, n) != 1 or (m == 1 and n == 1):
        m, n = caso.randint(1, 4), caso.randint(1, 7)
    k = 1 if livello == "facile" else caso.choice((1, 2, 3))
    testo = poli(k * (m * m * x * x - n * n))
    mx = "x" if m == 1 else f"{m}*x"
    passi = []
    if k != 1:
        passi.append(P(f"Raccolgo il fattore comune {k}", f"{k}*({poli(m * m * x * x - n * n)})"))
    ris = f"{k}*({mx} - {n})*({mx} + {n})" if k != 1 else f"({mx} - {n})*({mx} + {n})"
    passi.append(P(f"È una differenza di quadrati: A² − B² = (A − B)(A + B) con A = {mx.replace('*', '')} e B = {n}",
                   ris))
    return _fattorizza(testo, ris, passi, 0.4 * (k != 1) + (m + n) / 16)


@modello("raccoglimento_parziale", "scomposizioni", 3, "scomposizione")
def _raccoglimento_parziale(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    amp = _AMPIEZZA[livello]
    c = caso.randint(1, 4)
    a = _intero(caso, amp, escludi=(c, -c))
    testo = poli((x - a) * (x * x - c * c))
    ris = f"({meno(a)})*(x - {c})*(x + {c})"
    passi = [P(f"Raccolgo x² fra i primi due termini e {-c * c} fra gli ultimi due",
               f"x^2*({meno(a)}) - {c * c}*({meno(a)})"),
             P(f"Raccolgo il fattore comune {meno(a)}", f"({meno(a)})*(x^2 - {c * c})"),
             P("La seconda parentesi è una differenza di quadrati", ris)]
    return _fattorizza(testo, ris, passi, (abs(a) + c) / (amp + 4))


@modello("ruffini", "scomposizioni", 4, "scomposizione")
def _ruffini(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    r1, r2, r3 = _distinti(caso, 3, 3 if livello == "facile" else 4)
    testo = poli((x - r1) * (x - r2) * (x - r3))
    quoziente = poli((x - r2) * (x - r3))
    ris = f"({meno(r1)})*({meno(r2)})*({meno(r3)})"
    passi = [P(f"Cerco uno zero fra i divisori del termine noto: P({q(r1)}) = 0, quindi {meno(r1)} è un fattore. "
               "Divido con la regola di Ruffini", f"({meno(r1)})*({quoziente})"),
             P("Scompongo il trinomio che resta", ris)]
    return _fattorizza(testo, ris, passi, sum(map(abs, (r1, r2, r3))) / 12,
                       _METODO_SCOMPOSIZIONI + " Per Ruffini gli zeri razionali si cercano fra i divisori del termine "
                       "noto (divisi per quelli del coefficiente direttivo).")


@modello("biquadratica_o_cubi", "scomposizioni", 4.5, "scomposizione", "prodotti_notevoli")
def _biquadratica_o_cubi(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    if caso.random() < 0.5:
        p = caso.randint(1, 2)
        qq = p + caso.randint(1, 2)
        testo = poli((x * x - p * p) * (x * x - qq * qq))
        ris = f"(x - {p})*(x + {p})*(x - {qq})*(x + {qq})"
        passi = [P(f"È un trinomio in x²: due numeri con somma {-(p * p + qq * qq)} e prodotto {p * p * qq * qq}",
                   f"(x^2 - {p * p})*(x^2 - {qq * qq})"),
                 P("Ogni parentesi è una differenza di quadrati", ris)]
        return _fattorizza(testo, ris, passi, qq / 5)
    n = caso.randint(1, 4)
    segno_ = caso.choice((1, -1))
    testo = poli(x ** 3 + segno_ * n ** 3)
    if segno_ > 0:
        ris = f"(x + {n})*(x^2 - {n}*x + {n * n})"
        frase = "È una somma di cubi: A³ + B³ = (A + B)(A² − AB + B²)"
    else:
        ris = f"(x - {n})*(x^2 + {n}*x + {n * n})"
        frase = "È una differenza di cubi: A³ − B³ = (A − B)(A² + AB + B²)"
    passi = [P(f"{frase}, con A = x e B = {n}. Il trinomio che resta (falso quadrato) non si scompone", ris)]
    return _fattorizza(testo, ris, passi, n / 4)


_METODO_PRODOTTI = ("Si riconosce il prodotto notevole e si applica la sua regola invece di moltiplicare termine "
                    "per termine: (A + B)² = A² + 2AB + B², (A + B)(A − B) = A² − B², (A + B)³ = A³ + 3A²B + 3AB² + "
                    "B³. Errore tipico: dimenticare il doppio prodotto.")


def _sviluppa(testo: str, sviluppo: Poli, passi: list[Passo], complessita: float,
              consegna: str = "Sviluppa") -> Bozza:
    ris = pscrivi(sviluppo)
    passi.append(P("Sommo i termini simili", ris))
    return Bozza("", "", consegna, testo, Problema("sviluppa", {"espressione": testo}), {"": ris}, ris, passi,
                 _METODO_PRODOTTI, complessita=complessita)


def _binomio(m: int, n: int) -> tuple[str, str, Poli]:
    """(mx ± |n| scritto, mx scritto, il polinomio)."""
    mx = "x" if m == 1 else f"{m}*x"
    return f"{mx} {'+' if n > 0 else '-'} {abs(n)}", mx, {1: Q(m), 0: Q(n)}


@modello("quadrato_binomio", "prodotti_notevoli", 1, "prodotti_notevoli")
def _quadrato_binomio(caso: random.Random, livello: str) -> Bozza:
    m, n = caso.randint(1, 3 if livello == "facile" else 5), _intero(caso, 6)
    binomio, mx, B = _binomio(m, n)
    passi = [P("Quadrato di binomio: A² + 2AB + B²", f"({mx})^2 + 2*({mx})*({n}) + ({n})^2")]
    return _sviluppa(f"({binomio})^2", ppow(B, 2), passi, (m + abs(n)) / 11)


@modello("somma_differenza_o_cubo", "prodotti_notevoli", 2, "prodotti_notevoli")
def _somma_differenza_o_cubo(caso: random.Random, livello: str) -> Bozza:
    if livello == "facile" or caso.random() < 0.5:
        m, n = caso.randint(1, 5), caso.randint(1, 7)
        piu, mx, A = _binomio(m, n)
        meno_, _, B = _binomio(m, -n)
        passi = [P("Somma per differenza: A² − B²", f"({mx})^2 - {n}^2")]
        return _sviluppa(f"({piu})*({meno_})", pmul(A, B), passi, (m + n) / 12)
    n = _intero(caso, 4)
    binomio, _, B = _binomio(1, n)
    passi = [P("Cubo di binomio: A³ + 3A²B + 3AB² + B³", f"x^3 + 3*x^2*({n}) + 3*x*({n})^2 + ({n})^3")]
    return _sviluppa(f"({binomio})^3", ppow(B, 3), passi, 0.6 + abs(n) / 10)


@modello("quadrato_trinomio", "prodotti_notevoli", 3, "prodotti_notevoli")
def _quadrato_trinomio(caso: random.Random, livello: str) -> Bozza:
    a, b = _intero(caso, 4), _intero(caso, 5)
    T = {2: Q(1), 1: Q(a), 0: Q(b)}
    passi = [P("Quadrato di trinomio: la somma dei quadrati più i doppi prodotti di ogni coppia",
               f"(x^2)^2 + ({a}*x)^2 + ({b})^2 + 2*(x^2)*({a}*x) + 2*(x^2)*({b}) + 2*({a}*x)*({b})")]
    return _sviluppa(f"({pscrivi(T)})^2", ppow(T, 2), passi, (abs(a) + abs(b)) / 9)


@modello("espressione_notevoli", "prodotti_notevoli", 4, "prodotti_notevoli", "calcolo_algebrico")
def _espressione_notevoli(caso: random.Random, livello: str) -> Bozza:
    m, n = caso.randint(2, 4), _intero(caso, 5)
    p = caso.randint(1, 6)
    binomio, mx, B = _binomio(m, n)
    testo = f"({binomio})^2 - (x + {p})*(x - {p})"
    risultato = padd(ppow(B, 2), pmul({1: Q(1), 0: Q(p)}, {1: Q(1), 0: Q(-p)}), -1)
    passi = [P("Sviluppo il quadrato di binomio e la somma per differenza, poi tolgo la parentesi cambiando i segni",
               f"({mx})^2 + 2*({mx})*({n}) + ({n})^2 - (x^2 - {p * p})")]
    return _sviluppa(testo, risultato, passi, (m + abs(n) + p) / 15, "Semplifica l'espressione")


@modello("cubo_binomio", "prodotti_notevoli", 4.5, "prodotti_notevoli")
def _cubo_binomio(caso: random.Random, livello: str) -> Bozza:
    m, n = caso.randint(2, 3), _intero(caso, 3)
    binomio, mx, B = _binomio(m, n)
    passi = [P(f"Cubo di binomio con A = {m}x e B = {n}: A³ + 3A²B + 3AB² + B³",
               f"({mx})^3 + 3*({mx})^2*({n}) + 3*({mx})*({n})^2 + ({n})^3")]
    return _sviluppa(f"({binomio})^3", ppow(B, 3), passi, (m + abs(n)) / 6)


# ══════════════════════════════════════════════════════════════════════
#  Geometria analitica
# ══════════════════════════════════════════════════════════════════════

def _punto(px: Any, py: Any) -> str:
    return f"({q(px)}, {q(py)})"


def _retta(m: Any, qq: Any) -> str:
    x, _ = _simboli()
    sp = _sp()
    return lin(sp.Rational(Q(m).numerator, Q(m).denominator) * x + sp.Rational(Q(qq).numerator, Q(qq).denominator))


_METODO_RETTE = ("La retta per un punto (x₀, y₀) con coefficiente angolare m è y − y₀ = m(x − x₀); m per due "
                 "punti è (y₂ − y₁)/(x₂ − x₁). Rette parallele hanno lo stesso m, rette perpendicolari hanno "
                 "m·m' = −1. Errore tipico: invertire l'ordine dei punti fra numeratore e denominatore.")


def _passi_retta(px: Any, py: Any, m: Any, qq: Any) -> list[Passo]:
    return [P(f"Scrivo la retta per ({q(px)}, {q(py)}) con coefficiente angolare {q(m)}",
              f"y {'-' if Q(py) >= 0 else '+'} {q(abs(Q(py)))} = {qp(m)}*({meno(px)})", "esplicita:y"),
            P("Esplicito la y", f"y = {_retta(m, qq)}", "esplicita:y")]


@modello("retta_due_punti", "rette", 1, "retta")
def _retta_due_punti(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    m, qq = _intero(caso, 3), _intero(caso, amp, True)
    x1, x2 = sorted(_distinti(caso, 2, 4))
    y1, y2 = m * x1 + qq, m * x2 + qq
    A, B = _punto(x1, y1), _punto(x2, y2)
    passi = [P("Calcolo il coefficiente angolare: (y₂ − y₁)/(x₂ − x₁)", f"({y2} - {qp(y1)})/({x2} - {qp(x1)})",
               "valore:m"),
             P("Semplifico", q(m), "valore:m"), *_passi_retta(x1, y1, m, qq)]
    ris = f"y = {_retta(m, qq)}"
    return Bozza("", "", f"Scrivi l'equazione della retta passante per A{A} e B{B}", "", Problema(
        "retta", {"tipo": "due_punti", "A": A, "B": B}), {"y": _retta(m, qq), "m": q(m)}, ris, passi,
        _METODO_RETTE, complessita=(abs(m) + abs(qq)) / (3 + amp))


@modello("retta_parallela_perpendicolare", "rette", 2.5, "retta")
def _retta_parallela_perpendicolare(caso: random.Random, livello: str) -> Bozza:
    m0 = caso.choice((Q(1), Q(2), Q(-2), Q(3), Q(-1), Q(1, 2), Q(-1, 3)))
    q0 = _intero(caso, 5, True)
    px, py = _intero(caso, 4, True), _intero(caso, 5, True)
    perpendicolare = livello != "facile" and caso.random() < 0.6
    m = -1 / m0 if perpendicolare else m0
    qq = py - m * px
    data = f"y = {_retta(m0, q0)}"
    passi = [P("Rette perpendicolari hanno m·m' = −1: il coefficiente angolare è l'antireciproco" if perpendicolare
               else "Rette parallele hanno lo stesso coefficiente angolare", f"-1/{qp(m0)}" if perpendicolare
               else q(m0), "valore:m"),
             *([P("Semplifico", q(m), "valore:m")] if perpendicolare else []),
             *_passi_retta(px, py, m, qq)]
    tipo = "perpendicolare" if perpendicolare else "parallela"
    return Bozza("", "", f"Scrivi l'equazione della retta {tipo} a r: {data} passante per P{_punto(px, py)}", "",
                 Problema("retta", {"tipo": tipo, "retta": data, "punto": _punto(px, py)}),
                 {"y": _retta(m, qq), "m": q(m)}, f"y = {_retta(m, qq)}", passi, _METODO_RETTE,
                 complessita=0.6 * perpendicolare + (m0.denominator - 1) / 4)


@modello("distanza_punto_retta", "rette", 3.5, "retta", "calcolo_algebrico")
def _distanza_punto_retta(caso: random.Random, livello: str) -> Bozza:
    x, y = _simboli()
    a, b = caso.choice(((3, 4), (4, 3), (6, 8), (5, 12), (12, 5)))
    a, b = a * caso.choice((1, -1)), b * caso.choice((1, -1))
    norma = math.isqrt(a * a + b * b)
    px, py = _intero(caso, 4, True), _intero(caso, 4, True)
    d = caso.randint(1, 4)
    c = d * norma * caso.choice((1, -1)) - a * px - b * py
    retta = f"{lin(a * x + b * y + c)} = 0"
    passi = [P("Formula della distanza: |a·x₀ + b·y₀ + c| / √(a² + b²)",
               f"|{a}*{qp(px)} + {qp(b)}*{qp(py)} + {qp(c)}|/sqrt({qp(a)}^2 + {qp(b)}^2)", "valore:d"),
             P("Calcolo numeratore e denominatore", f"{d * norma}/{norma}", "valore:d"),
             P("Semplifico", str(d), "valore:d")]
    return Bozza("", "", f"Calcola la distanza del punto P{_punto(px, py)} dalla retta {retta}", "",
                 Problema("retta", {"tipo": "distanza", "retta": retta, "punto": _punto(px, py)}), {"d": str(d)},
                 f"d = {d}", passi, "La distanza di un punto da una retta scritta in forma implicita ax + by + c = 0 "
                 "è |ax₀ + by₀ + c|/√(a² + b²). Errore tipico: usare la forma esplicita, o dimenticare il valore "
                 "assoluto.", complessita=(abs(c) + norma) / 30)


@modello("asse_segmento", "rette", 4.5, "retta")
def _asse_segmento(caso: random.Random, livello: str) -> Bozza:
    while True:
        x1, y1, x2, y2 = (_intero(caso, 5, True) for _ in range(4))
        if x1 != x2 and y1 != y2 and (x1 + x2) % 2 == 0 and (y1 + y2) % 2 == 0:
            break
    mx, my = Q(x1 + x2, 2), Q(y1 + y2, 2)
    mab = Q(y2 - y1, x2 - x1)
    m = -1 / mab
    qq = my - m * mx
    A, B = _punto(x1, y1), _punto(x2, y2)
    passi = [P("Il punto medio M del segmento: ascissa", f"({x1} + {qp(x2)})/2", "libera:mx"),
             P("", q(mx), "libera:mx"),
             P("Ordinata del punto medio", f"({y1} + {qp(y2)})/2", "libera:my"),
             P("", q(my), "libera:my"),
             P("L'asse è perpendicolare ad AB: il coefficiente angolare è l'antireciproco di quello di AB",
               f"-1/(({y2} - {qp(y1)})/({x2} - {qp(x1)}))", "valore:m"),
             P("Semplifico", q(m), "valore:m"),
             *_passi_retta(mx, my, m, qq)]
    return Bozza("", "", f"Scrivi l'equazione dell'asse del segmento di estremi A{A} e B{B}", "",
                 Problema("retta", {"tipo": "asse", "A": A, "B": B}), {"y": _retta(m, qq), "m": q(m)},
                 f"y = {_retta(m, qq)}", passi, "L'asse di un segmento è la retta perpendicolare al segmento nel "
                 "suo punto medio: servono il punto medio e l'antireciproco del coefficiente angolare di AB. "
                 "Errore tipico: usare il coefficiente di AB invece del suo antireciproco.", complessita=0.5)


_METODO_PARABOLE = ("Per y = ax² + bx + c il vertice ha ascissa −b/(2a), e l'ordinata si trova sostituendo; l'asse "
                    "è la retta x = −b/(2a). Le intersezioni con l'asse x sono le soluzioni di ax² + bx + c = 0. "
                    "Errore tipico: dimenticare il segno meno in −b/(2a).")


def _passi_vertice(a: int, b: int, c: int, xv: Q) -> list[Passo]:
    return [P("Ascissa del vertice: −b/(2a)", f"-({b})/(2*{qp(a)})", "valore:xv"),
            P("", q(xv), "valore:xv"),
            P("Ordinata del vertice: sostituisco l'ascissa nell'equazione",
              f"{qp(a)}*{qp(xv)}^2 + {qp(b)}*{qp(xv)} + {qp(c)}", "valore:yv"),
            P("", q(a * xv * xv + b * xv + c), "valore:yv")]


@modello("parabola_vertice", "parabole", 1, "parabola")
def _parabola_vertice(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    amp = _AMPIEZZA[livello]
    b, c = 2 * _intero(caso, amp // 2 + 1, True), _intero(caso, amp, True)
    xv = Q(-b, 2)
    yv = xv * xv + b * xv + c
    eq = f"y = {poli(x * x + b * x + c)}"
    V = _punto(xv, yv)
    return Bozza("", "", f"Trova il vertice e l'asse della parabola {eq}", "",
                 Problema("parabola", {"equazione": eq}), {"V": V}, f"V{V} ;; asse x = {q(xv)}",
                 _passi_vertice(1, b, c, xv), _METODO_PARABOLE, complessita=(abs(b) + abs(c)) / (2 * amp))


@modello("parabola_zeri", "parabole", 2.5, "parabola", "scomposizione")
def _parabola_zeri(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    amp = _AMPIEZZA[livello]
    a = caso.choice((1, -1) if livello == "facile" else (1, -1, 2, -2))
    while True:
        r1, r2 = sorted(_distinti(caso, 2, amp))
        if (r1 + r2) % 2 == 0:
            break
    f = a * (x - r1) * (x - r2)
    espansa = _sp().expand(f)
    b, c = int(espansa.coeff(x, 1)), int(espansa.coeff(x, 0))
    xv = Q(r1 + r2, 2)
    yv = a * (xv - r1) * (xv - r2)
    eq = f"y = {poli(f)}"
    V = _punto(xv, yv)
    zeri = scrivi_valori([r1, r2])
    passi = [*_passi_vertice(a, b, c, xv),
             P("Intersezioni con l'asse x: pongo y = 0", f"{poli(f)} = 0", "valore:zeri"),
             P("Scompongo", f"{a}*({meno(r1)})*({meno(r2)}) = 0", "valore:zeri"),
             P("Legge di annullamento del prodotto", zeri, "valore:zeri")]
    return Bozza("", "", f"Della parabola {eq} trova il vertice e le intersezioni con l'asse x", "",
                 Problema("parabola", {"equazione": eq}), {"V": V, "zeri": zeri},
                 f"V{V} ;; intersezioni: {_punto(r1, 0)} e {_punto(r2, 0)}", passi, _METODO_PARABOLE,
                 complessita=0.3 * (abs(a) == 2) + (abs(r1) + abs(r2)) / (2 * amp))


@modello("parabola_tangente", "parabole", 3.5, "parabola", "regole_derivazione")
def _parabola_tangente(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    a, b, c = caso.choice((1, -1, 2)), _intero(caso, 4, True), _intero(caso, 5, True)
    x0 = _intero(caso, 3, True)
    y0 = a * x0 * x0 + b * x0 + c
    m = 2 * a * x0 + b
    qq = y0 - m * x0
    eq = f"y = {poli(a * x * x + b * x + c)}"
    passi = [P(f"Il punto di tangenza: sostituisco x = {x0}", f"{qp(a)}*{qp(x0)}^2 + {qp(b)}*{qp(x0)} + {qp(c)}",
               "valore:y0"),
             P("", str(y0), "valore:y0"),
             P("Il coefficiente angolare della tangente è la derivata in x₀: y' = 2ax + b", f"2*{qp(a)}*{qp(x0)} + {qp(b)}",
               "valore:m"),
             P("", str(m), "valore:m"),
             *_passi_retta(x0, y0, m, qq)]
    return Bozza("", "", f"Scrivi l'equazione della retta tangente alla parabola {eq} nel suo punto di ascissa "
                 f"{x0}", "", Problema("parabola", {"equazione": eq, "x0": str(x0)}),
                 {"y": _retta(m, qq), "m": str(m)}, f"y = {_retta(m, qq)}", passi,
                 _METODO_PARABOLE + " La tangente nel punto di ascissa x₀ ha coefficiente angolare 2ax₀ + b (la "
                 "derivata); in alternativa si impone Δ = 0 al sistema retta-parabola.", complessita=abs(m) / 12)


@modello("parabola_tre_punti", "parabole", 4.5, "parabola", "calcolo_algebrico")
def _parabola_tre_punti(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    a, b, c = _intero(caso, 3), _intero(caso, 4, True), _intero(caso, 5, True)
    k = caso.choice((1, 2))
    pts = [(0, c), (k, a * k * k + b * k + c), (-k, a * k * k - b * k + c)]
    u, w = pts[1][1] - c, pts[2][1] - c
    punti = " ; ".join(_punto(*p) for p in pts)
    passi = [P(f"Sostituisco (0, {c}) in y = ax² + bx + c: trovo subito c", f"c = {c}", "valore:c"),
             P(f"Sostituisco gli altri due punti: {k * k}a + {k}b = {u} e {k * k}a − {k}b = {w}. Sommando le due "
               "equazioni la b si elimina", f"{2 * k * k}*a = {u + w}", "valore:a"),
             P("Ricavo a", f"a = {a}", "valore:a"),
             P("Sottraendo le due equazioni si elimina la a", f"{2 * k}*b = {u - w}", "valore:b"),
             P("Ricavo b", f"b = {b}", "valore:b")]
    ris = poli(a * x * x + b * x + c)
    return Bozza("", "", f"Scrivi l'equazione della parabola con asse parallelo all'asse y passante per i punti "
                 f"{', '.join(_punto(*p) for p in pts)}", "", Problema("parabola", {"punti": punti}),
                 {"y": ris}, f"y = {ris}", passi, "Una parabola y = ax² + bx + c ha tre coefficienti: tre punti "
                 "danno un sistema di tre equazioni nelle incognite a, b, c. Conviene partire dal punto con ascissa "
                 "0, che dà subito c. Errore tipico: sbagliare i quadrati delle ascisse negative.",
                 complessita=(abs(a) + abs(b)) / 7)


_METODO_CIRCONFERENZE = ("La circonferenza di centro (a, b) e raggio r è (x − a)² + (y − b)² = r², cioè "
                         "x² + y² + αx + βy + γ = 0 con α = −2a, β = −2b, γ = a² + b² − r². Dall'equazione: centro "
                         "(−α/2, −β/2) e r = √(a² + b² − γ). Errore tipico: sbagliare il segno delle coordinate del "
                         "centro.")


def _eq_circonferenza(a: int, b: int, r2: int) -> str:
    x, y = _simboli()
    return f"{lin(_sp().expand((x - a) ** 2 + (y - b) ** 2 - r2))} = 0"


@modello("circonferenza_da_centro", "circonferenze", 1, "circonferenza")
def _circonferenza_da_centro(caso: random.Random, livello: str) -> Bozza:
    a, b, r = _intero(caso, 5, True), _intero(caso, 5, True), caso.randint(1, 6)
    eq = _eq_circonferenza(a, b, r * r)
    passi = [P("Il quadrato del raggio", f"{r}^2", "valore:r2"), P("", str(r * r), "valore:r2"),
             P(f"Uso (x − a)² + (y − b)² = r² con a = {a}, b = {b}",
               f"({meno(a)})^2 + ({meno(b, 'y')})^2 = {r * r}", "libera"),
             P("Sviluppo i quadrati e porto tutto a primo membro", eq, "libera")]
    return Bozza("", "", f"Scrivi l'equazione della circonferenza di centro C{_punto(a, b)} e raggio {r}", "",
                 Problema("circonferenza", {"tipo": "centro_raggio", "C": _punto(a, b), "r": str(r)}),
                 {"eq": eq}, eq, passi, _METODO_CIRCONFERENZE, complessita=(abs(a) + abs(b) + r) / 16)


@modello("circonferenza_centro_raggio", "circonferenze", 2, "circonferenza")
def _circonferenza_centro_raggio(caso: random.Random, livello: str) -> Bozza:
    a, b, r = _intero(caso, 6, True), _intero(caso, 6, True), caso.randint(1, 7)
    eq = _eq_circonferenza(a, b, r * r)
    al, be, ga = -2 * a, -2 * b, a * a + b * b - r * r
    passi = [P("Ascissa del centro: −α/2", f"-({al})/2", "valore:xc"), P("", str(a), "valore:xc"),
             P("Ordinata del centro: −β/2", f"-({be})/2", "valore:yc"), P("", str(b), "valore:yc"),
             P("Raggio: √(a² + b² − γ)", f"sqrt({qp(a)}^2 + {qp(b)}^2 - {qp(ga)})", "valore:r"),
             P("", f"sqrt({r * r})", "valore:r"), P("", str(r), "valore:r")]
    return Bozza("", "", f"Trova centro e raggio della circonferenza {eq}", "",
                 Problema("circonferenza", {"tipo": "equazione", "equazione": eq}),
                 {"xc": str(a), "yc": str(b), "r": str(r)}, f"C{_punto(a, b)} ;; r = {r}", passi,
                 _METODO_CIRCONFERENZE, complessita=(abs(a) + abs(b) + r) / 19)


@modello("circonferenza_centro_punto", "circonferenze", 3.5, "circonferenza")
def _circonferenza_centro_punto(caso: random.Random, livello: str) -> Bozza:
    a, b = _intero(caso, 5, True), _intero(caso, 5, True)
    px, py = _intero(caso, 5, True), _intero(caso, 5, True)
    while (px, py) == (a, b):
        px = _intero(caso, 5, True)
    r2 = (px - a) ** 2 + (py - b) ** 2
    eq = _eq_circonferenza(a, b, r2)
    passi = [P("Il raggio è la distanza CP: r² = (x_P − a)² + (y_P − b)²", f"({px} - {qp(a)})^2 + ({py} - {qp(b)})^2",
               "valore:r2"),
             P("", str(r2), "valore:r2"),
             P("Scrivo (x − a)² + (y − b)² = r²", f"({meno(a)})^2 + ({meno(b, 'y')})^2 = {r2}", "libera"),
             P("Sviluppo e porto tutto a primo membro", eq, "libera")]
    return Bozza("", "", f"Scrivi l'equazione della circonferenza di centro C{_punto(a, b)} passante per "
                 f"P{_punto(px, py)}", "", Problema("circonferenza", {"tipo": "centro_punto", "C": _punto(a, b),
                                                                      "P": _punto(px, py)}),
                 {"eq": eq}, eq, passi, _METODO_CIRCONFERENZE + " Il raggio, quando non è dato, è la distanza "
                 "del centro da un punto della circonferenza.", complessita=r2 / 100)


@modello("circonferenza_tre_punti", "circonferenze", 4.5, "circonferenza", "calcolo_algebrico")
def _circonferenza_tre_punti(caso: random.Random, livello: str) -> Bozza:
    a, b = _intero(caso, 3, True), _intero(caso, 3, True)
    scarti = [(3, 4), (4, 3), (-3, 4), (-4, 3), (3, -4), (4, -3), (-3, -4), (-4, -3), (5, 0), (0, 5), (-5, 0), (0, -5)]
    while True:
        tre = caso.sample(scarti, 3)
        (u1, v1), (u2, v2), (u3, v3) = tre
        if (u2 - u1) * (v3 - v1) - (u3 - u1) * (v2 - v1) != 0:
            break
    pts = [(a + u, b + v) for u, v in tre]
    al, be, ga = -2 * a, -2 * b, a * a + b * b - 25
    eq = _eq_circonferenza(a, b, 25)
    passi = [P("Sostituisco i tre punti in x² + y² + ax + by + c = 0: è un sistema lineare nelle incognite a, b, c. "
               "Sottraendo le equazioni a due a due la c si elimina e restano due equazioni in a e b", "", "libera"),
             P("Risolvendo il sistema trovo", f"a = {al}", "valore:a"),
             P("", f"b = {be}", "valore:b"),
             P("e sostituendo in una delle equazioni", f"c = {ga}", "valore:c")]
    punti = " ; ".join(_punto(*p) for p in pts)
    return Bozza("", "", f"Scrivi l'equazione della circonferenza passante per i punti "
                 f"{', '.join(_punto(*p) for p in pts)}", "",
                 Problema("circonferenza", {"tipo": "tre_punti", "punti": punti}), {"eq": eq}, eq, passi,
                 _METODO_CIRCONFERENZE + " Per tre punti si scrive x² + y² + ax + by + c = 0 e si impone il "
                 "passaggio per ognuno: tre equazioni lineari in a, b, c.", complessita=0.6)


# ══════════════════════════════════════════════════════════════════════
#  Analisi
# ══════════════════════════════════════════════════════════════════════

def _deriva(testo_f: str, passi: list[Passo], ris: str, metodo: str, complessita: float) -> Bozza:
    return Bozza("", "", "Calcola la derivata di", f"f(x) = {testo_f}", Problema("derivata", {"funzione": testo_f}),
                 {"": ris}, f"f'(x) = {ris}", passi, metodo, complessita=complessita)


@modello("derivata_polinomio", "derivate", 1, "regole_derivazione")
def _derivata_polinomio(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    n = caso.randint(3, 5)
    a, b, c, d = _intero(caso, 5), _intero(caso, 5), _intero(caso, 6), _intero(caso, 9, True)
    f = a * x ** n + b * x ** 2 + c * x + d
    df = n * a * x ** (n - 1) + 2 * b * x + c
    passi = [P("Derivo termine a termine: (xⁿ)' = n·xⁿ⁻¹, e la derivata di una costante è 0",
               f"{n}*{qp(a)}*x^{n - 1} + 2*{qp(b)}*x + {qp(c)}", "valore:"),
             P("Semplifico", lin(df), "valore:")]
    return _deriva(lin(f), passi, lin(df), "La derivata di una somma è la somma delle derivate; ogni potenza si "
                   "deriva con (xⁿ)' = n·xⁿ⁻¹ e le costanti moltiplicative restano. Errore tipico: dimenticare "
                   "che la derivata di una costante è zero.", (abs(a) + abs(b) + n) / 15)


@modello("derivata_prodotto", "derivate", 2, "regole_derivazione")
def _derivata_prodotto(caso: random.Random, livello: str) -> Bozza:
    sp = _sp()
    x, _ = _simboli()
    forma = caso.randrange(3)
    if forma == 0:
        a, b, k = _intero(caso, 4), _intero(caso, 5, True), _intero(caso, 3)
        u, du, v, dv = a * x + b, sp.Integer(a), sp.exp(k * x), k * sp.exp(k * x)
    elif forma == 1:
        n = caso.randint(2, 4)
        u, du, v, dv = x ** n, n * x ** (n - 1), sp.sin(x), sp.cos(x)
    else:
        n = caso.randint(2, 4)
        u, du, v, dv = x ** n, n * x ** (n - 1), sp.log(x), 1 / x
    f = u * v
    passi = [P(f"È un prodotto: (u·v)' = u'·v + u·v' con u = {lin(u)} e v = {lin(v)}",
               f"{_par(lin(du))}*{_par(lin(v))} + {_par(lin(u))}*{_par(lin(dv))}", "valore:"),
             P("Semplifico", lin(sp.expand(du * v + u * dv)), "valore:")]
    return _deriva(lin(f), passi, lin(sp.expand(du * v + u * dv)), "È il prodotto di due funzioni: si usa la regola "
                   "del prodotto, (u·v)' = u'·v + u·v'. Errore tipico: derivare i due fattori e moltiplicare le "
                   "derivate.", forma / 3)


@modello("derivata_quoziente", "derivate", 3, "regole_derivazione", "calcolo_algebrico")
def _derivata_quoziente(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    while True:
        a, b, c, d = _intero(caso, 4), _intero(caso, 5, True), _intero(caso, 3), _intero(caso, 5, True)
        if a * d - b * c != 0:
            break
    num, den = poli(a * x + b), poli(c * x + d)
    passi = [P(f"È un quoziente: (u/v)' = (u'·v − u·v')/v² con u = {num} e v = {den}",
               f"({a}*({den}) - ({num})*{qp(c)})/({den})^2", "valore:"),
             P("Semplifico il numeratore: le x si elidono", f"{a * d - b * c}/({den})^2", "valore:")]
    return _deriva(fr(num, den), passi, f"{a * d - b * c}/({den})^2", "Una frazione si deriva con la regola del "
                   "quoziente, (u/v)' = (u'·v − u·v')/v². Errore tipico: invertire l'ordine della sottrazione al "
                   "numeratore.", (abs(a * d - b * c)) / 25)


@modello("derivata_composta", "derivate", 4, "regola_catena")
def _derivata_composta(caso: random.Random, livello: str) -> Bozza:
    sp = _sp()
    x, _ = _simboli()
    forma = caso.randrange(4)
    a, b = _intero(caso, 3), caso.randint(1, 5)
    g, dg = a * x ** 2 + b, 2 * a * x
    if forma == 0:
        n = caso.randint(2, 4)
        f, esterna = g ** n, f"{n}*({lin(g)})^{n - 1}"
        df = n * g ** (n - 1) * dg
    elif forma == 1:
        f, esterna = sp.sin(g), f"cos({lin(g)})"
        df = sp.cos(g) * dg
    elif forma == 2:
        g, dg = x ** 2 + b, 2 * x
        f, esterna = sp.log(g), f"1/({lin(g)})"
        df = dg / g
    else:
        f, esterna = sp.exp(g), f"e^({lin(g)})"
        df = sp.exp(g) * dg
    passi = [P(f"È una funzione composta con funzione interna g(x) = {lin(g)}: si deriva la funzione esterna e si "
               f"moltiplica per g'(x) = {lin(dg)}", f"{esterna}*({lin(dg)})", "valore:"),
             P("Riordino", lin(df), "valore:")]
    return _deriva(lin(f), passi, lin(df), "È una funzione composta: regola della catena, [f(g(x))]' = "
                   "f'(g(x))·g'(x). Errore tipico: dimenticare di moltiplicare per la derivata della funzione "
                   "interna.", 0.3 + forma / 6)


@modello("derivata_prodotto_composta", "derivate", 4.5, "regola_catena", "regole_derivazione")
def _derivata_prodotto_composta(caso: random.Random, livello: str) -> Bozza:
    sp = _sp()
    x, _ = _simboli()
    n, a = caso.randint(1, 3), _intero(caso, 3)
    u, du = x ** n, n * x ** (n - 1)
    v = sp.exp(a * x ** 2)
    dv = 2 * a * x * v
    passi = [P(f"È un prodotto: u = {lin(u)}, v = {lin(v)}. La derivata di v è una funzione composta: "
               f"v' = {lin(dv)}", f"{_par(lin(du))}*{_par(lin(v))} + {_par(lin(u))}*{_par(lin(dv))}", "valore:"),
             P(f"Raccolgo {lin(v)}", f"{_par(lin(v))}*({lin(sp.expand(du + u * 2 * a * x))})", "valore:")]
    df = v * sp.expand(du + u * 2 * a * x)
    return _deriva(lin(u * v), passi, lin(df), "Qui servono due regole insieme: la regola del prodotto per u·v e, "
                   "dentro, la regola della catena per derivare l'esponenziale. Errore tipico: derivare e^(ax²) "
                   "come se fosse e^x.", (n + abs(a)) / 6)


_METODO_INTEGRALI = ("Integrare è l'operazione inversa della derivata: si cerca una funzione F con F' = f. Si usano "
                     "gli integrali immediati e la linearità (le costanti escono, l'integrale di una somma è la "
                     "somma degli integrali). Il risultato si controlla derivandolo. Errore tipico: dimenticare "
                     "la costante c.")


def _integra(f: Any, passi: list[Passo], F: Any, metodo: str, complessita: float) -> Bozza:
    return Bozza("", "", "Calcola l'integrale indefinito", f"∫ ({lin(f)}) dx", Problema("integrale",
                 {"funzione": lin(f)}), {"": f"{lin(F)} + c"}, f"{lin(F)} + c", passi, metodo,
                 complessita=complessita)


@modello("integrale_polinomio", "integrali", 1, "integrazione")
def _integrale_polinomio(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    p, qq, r = _intero(caso, 3), _intero(caso, 4), _intero(caso, 6)
    F = p * x ** 3 + qq * x ** 2 + r * x
    f = 3 * p * x ** 2 + 2 * qq * x + r
    passi = [P("Integro termine a termine con ∫xⁿ dx = xⁿ⁺¹/(n+1)",
               f"{3 * p}*x^3/3 + {2 * qq}*x^2/2 + {qp(r)}*x", "primitiva"),
             P("Semplifico i coefficienti", lin(F), "primitiva")]
    return _integra(f, passi, F, _METODO_INTEGRALI, (abs(p) + abs(qq)) / 7)


@modello("integrale_definito", "integrali", 2, "integrale_definito", "integrazione")
def _integrale_definito(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    p, qq = _intero(caso, 2), _intero(caso, 3, True)
    a = caso.randint(-2, 1)
    b = a + caso.randint(1, 3)
    F = p * x ** 3 + qq * x ** 2
    f = 3 * p * x ** 2 + 2 * qq * x

    def F_in(t: int) -> str:
        return f"{qp(p)}*{qp(t)}^3 + {qp(qq)}*{qp(t)}^2"

    valore = p * b ** 3 + qq * b ** 2 - (p * a ** 3 + qq * a ** 2)
    passi = [P("Trovo una primitiva", lin(F), "primitiva"),
             P(f"Teorema fondamentale: F({b}) − F({a})", f"({F_in(b)}) - ({F_in(a)})", "valore:"),
             P("", str(valore), "valore:")]
    return Bozza("", "", f"Calcola l'integrale definito da {a} a {b}", f"∫ ({lin(f)}) dx",
                 Problema("integrale_definito", {"funzione": lin(f), "da": str(a), "a": str(b)}), {"": str(valore)},
                 str(valore), passi, "Per il teorema fondamentale del calcolo l'integrale da a a b vale F(b) − F(a), "
                 "dove F è una qualunque primitiva (la costante si semplifica). Errore tipico: sbagliare i segni "
                 "sostituendo un estremo negativo.", complessita=(abs(p) + abs(qq) + b - a) / 8)


@modello("integrale_immediato", "integrali", 2.5, "integrazione")
def _integrale_immediato(caso: random.Random, livello: str) -> Bozza:
    sp = _sp()
    x, _ = _simboli()
    a, k = caso.choice((1, 2, 3, -1, -2)), _intero(caso, 3)
    b = _intero(caso, 4, True)
    forma = caso.randrange(2)
    if forma == 0:
        F = k * sp.exp(a * x) + b * sp.log(sp.Abs(x + 3))
        f = k * a * sp.exp(a * x) + b / (x + 3)
        frase = "∫e^(ax) dx = e^(ax)/a e ∫1/(x + k) dx = ln|x + k|"
    else:
        F = k * sp.sin(a * x) + b * sp.log(sp.Abs(x - 1))
        f = k * a * sp.cos(a * x) + b / (x - 1)
        frase = "∫cos(ax) dx = sin(ax)/a e ∫1/(x + k) dx = ln|x + k|"
    passi = [P(f"Integrali immediati: {frase}", lin(F), "primitiva")]
    return _integra(f, passi, F, _METODO_INTEGRALI, (abs(a) + abs(k)) / 6)


@modello("integrale_sostituzione", "integrali", 3.5, "integrazione")
def _integrale_sostituzione(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    a, b, n, m = _intero(caso, 3), caso.randint(1, 4), caso.randint(1, 3), caso.randint(1, 2)
    g = a * x ** 2 + b
    F = m * g ** (n + 1)
    f = m * (n + 1) * g ** n * 2 * a * x
    passi = [P(f"Pongo t = {lin(g)}: allora dt = {lin(2 * a * x)} dx, e nell'integrale c'è proprio {lin(2 * a * x)} "
               f"(a meno di una costante). Diventa ∫{m * (n + 1)}·t^{n} dt = {m}·t^{n + 1}. Torno alla x",
               lin(F), "primitiva")]
    return Bozza("", "", "Calcola l'integrale indefinito", f"∫ {_par(lin(m * (n + 1) * 2 * a * x))}*({lin(g)})^{n} dx",
                 Problema("integrale", {"funzione": lin(f)}), {"": f"{lin(F)} + c"}, f"{lin(F)} + c", passi,
                 "Quando nell'integrale c'è una funzione composta e anche la derivata della sua funzione interna, "
                 "si sostituisce t = funzione interna. Errore tipico: dimenticare di trasformare dx in dt.",
                 complessita=(n + abs(a)) / 6)


@modello("integrale_per_parti", "integrali", 4.5, "integrazione")
def _integrale_per_parti(caso: random.Random, livello: str) -> Bozza:
    sp = _sp()
    x, _ = _simboli()
    k = caso.choice((1, 2, -1, 3))
    if caso.random() < 0.5:
        f = x * sp.exp(k * x)
        F = sp.exp(k * x) * (x / k - sp.Rational(1, k * k))
        frase = f"u = x, dv = e^({k}x) dx: du = dx, v = e^({k}x)/{k}"
    else:
        f = x * sp.cos(k * x)
        F = x * sp.sin(k * x) / k + sp.cos(k * x) / (k * k)
        frase = f"u = x, dv = cos({k}x) dx: du = dx, v = sin({k}x)/{k}"
    passi = [P(f"Integro per parti, ∫u dv = u·v − ∫v du, con {frase}. L'integrale che resta è immediato",
               lin(sp.expand(F)), "primitiva"),
             P("Raccolgo", lin(sp.factor(F)), "primitiva")]
    return _integra(f, passi, sp.factor(F), "È il prodotto di un polinomio per un'esponenziale (o una funzione "
                    "goniometrica): si integra per parti, prendendo come u il polinomio, che derivando si "
                    "semplifica. Errore tipico: scegliere u e dv al contrario.", abs(k) / 3)


_METODO_LIMITI = ("Prima si prova a sostituire: se viene una forma indeterminata (0/0, ∞/∞, ∞ − ∞, 1^∞) bisogna "
                  "trasformare l'espressione — scomporre e semplificare, raccogliere la potenza più alta, "
                  "razionalizzare, ricondursi a un limite notevole. Errore tipico: scrivere 0/0 = 0 o ∞/∞ = 1.")


def _limite(f: str, verso: str, passi: list[Passo], valore: str, complessita: float, metodo: str = "") -> Bozza:
    dove = "+∞" if verso == "oo" else verso
    return Bozza("", "", f"Calcola il limite per x → {dove}", f"lim {f}", Problema(
        "limite", {"funzione": f, "verso": verso}), {"": valore}, valore, passi, metodo or _METODO_LIMITI,
        complessita=complessita)


@modello("limite_infinito_razionale", "limiti", 1, "forma_indeterminata")
def _limite_infinito_razionale(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    a, d = _intero(caso, 6), caso.randint(1, 4)
    b, c, e, g = (_intero(caso, 5, True) for _ in range(4))
    num, den = poli(a * x * x + b * x + c), poli(d * x * x + e * x + g)
    passi = [P("È una forma ∞/∞: raccolgo x² al numeratore e al denominatore e semplifico",
               f"({a} + {qp(b)}/x + {qp(c)}/x^2)/({d} + {qp(e)}/x + {qp(g)}/x^2)", "dato:funzione"),
             P("I termini con x al denominatore tendono a 0: resta il rapporto dei coefficienti", f"{a}/{d}",
               "valore:"),
             P("", q(Q(a, d)), "valore:")]
    return _limite(fr(num, den), "oo", passi, q(Q(a, d)), (abs(a) + d) / 10)


@modello("limite_zero_su_zero", "limiti", 2, "forma_indeterminata", "scomposizione")
def _limite_zero_su_zero(caso: random.Random, livello: str) -> Bozza:
    x, _ = _simboli()
    a, b, c = _distinti(caso, 3, _AMPIEZZA[livello])
    num, den = poli((x - a) * (x - b)), poli((x - a) * (x - c))
    valore = Q(a - b, a - c)
    passi = [P(f"Sostituendo x = {a} si ottiene 0/0: scompongo numeratore e denominatore",
               f"({meno(a)})*({meno(b)})/(({meno(a)})*({meno(c)}))", "dato:funzione"),
             P(f"Semplifico il fattore {meno(a)}, che è diverso da zero vicino a {a}",
               fr(meno(b), meno(c)), "dato:funzione"),
             P("Ora si può sostituire", f"({a} - {qp(b)})/({a} - {qp(c)})", "valore:"),
             P("", q(valore), "valore:")]
    return _limite(fr(num, den), str(a), passi, q(valore), (abs(a) + abs(b) + abs(c)) / 20)


@modello("limite_notevole", "limiti", 3, "forma_indeterminata")
def _limite_notevole(caso: random.Random, livello: str) -> Bozza:
    k, m = caso.randint(1, 5), caso.randint(1, 4)
    while k == m:
        m = caso.randint(1, 4)
    if caso.random() < 0.5:
        f, notevole = f"sin({k}*x)/({m}*x)", f"sin({k}*x)/({k}*x)"
        frase = "sin(t)/t → 1 per t → 0"
    else:
        f, notevole = f"(e^({k}*x) - 1)/({m}*x)", f"(e^({k}*x) - 1)/({k}*x)"
        frase = "(eᵗ − 1)/t → 1 per t → 0"
    passi = [P(f"È 0/0. Moltiplico e divido per {k} per avere il limite notevole {frase} con t = {k}x",
               f"{k}/{m}*{notevole}", "dato:funzione"),
             P("Il limite notevole vale 1", f"{k}/{m}*1", "valore:"),
             P("", q(Q(k, m)), "valore:")]
    return _limite(f, "0", passi, q(Q(k, m)), (k + m) / 9, _METODO_LIMITI + " Qui ci si riconduce a un limite "
                   "notevole, facendo comparire lo stesso argomento sopra e sotto.")


@modello("limite_razionalizza", "limiti", 4, "forma_indeterminata")
def _limite_razionalizza(caso: random.Random, livello: str) -> Bozza:
    if caso.random() < 0.5:
        a = 2 * caso.randint(1, 4)
        f = f"sqrt(x^2 + {a}*x) - x"
        passi = [P("È ∞ − ∞: moltiplico e divido per sqrt(x² + ax) + x (razionalizzazione)",
                   f"{a}*x/(sqrt(x^2 + {a}*x) + x)", "dato:funzione"),
                 P("Raccolgo x sotto e sopra: resta a/(√(1 + a/x) + 1), che tende a", f"{a}/(1 + 1)", "valore:"),
                 P("", str(a // 2), "valore:")]
        return _limite(f, "oo", passi, str(a // 2), a / 8)
    c = caso.randint(1, 4)
    x0 = caso.randint(-3, 5)
    b = c * c - x0
    f = f"(sqrt({meno(-b)}) - {c})/({meno(x0)})"
    valore = Q(1, 2 * c)
    passi = [P(f"È 0/0: moltiplico e divido per √(x + {b}) + {c}",
               f"1/(sqrt({meno(-b)}) + {c})", "dato:funzione"),
             P("Ora si può sostituire", f"1/(sqrt({c * c}) + {c})", "valore:"),
             P("", q(valore), "valore:")]
    return _limite(f, str(x0), passi, q(valore), c / 4)


@modello("limite_nepero", "limiti", 4.5, "forma_indeterminata")
def _limite_nepero(caso: random.Random, livello: str) -> Bozza:
    k, m = _intero(caso, 3), caso.randint(1, 3)
    f = f"(1 + {k}/x)^({m}*x)" if k > 0 else f"(1 - {-k}/x)^({m}*x)"
    passi = [P(f"È la forma 1^∞: la riconduco al limite notevole (1 + k/x)^x → e^k, con k = {k}, elevato alla {m}",
               f"e^({k}*{m})", "valore:"),
             P("", f"e^({k * m})", "valore:")]
    return _limite(f, "oo", passi, f"e^({k * m})", (abs(k) + m) / 6)


_METODO_SERIE = ("Una serie geometrica Σ rⁿ converge solo se |r| < 1, e allora Σ(n da 0) rⁿ = 1/(1 − r). Per una "
                 "serie telescopica si scrive il termine come differenza e si guarda cosa resta nelle somme "
                 "parziali. Errore tipico: sbagliare il primo termine quando la somma non parte da n = 0.")


def _somma(termine: str, da: int, passi: list[Passo], valore: str, complessita: float, metodo: str = "") -> Bozza:
    return Bozza("", "", f"Calcola la somma della serie, per n da {da} a +∞, di", f"{termine}",
                 Problema("serie", {"termine": termine, "da": str(da)}), {"": valore}, valore, passi,
                 metodo or _METODO_SERIE, complessita=complessita)


@modello("serie_geometrica", "serie", 1, "serie")
def _serie_geometrica(caso: random.Random, livello: str) -> Bozza:
    den = caso.randint(2, 5)
    num = caso.choice([n for n in range(-den + 1, den) if n != 0 and math.gcd(n, den) == 1])
    r = Q(num, den)
    passi = [P(f"È una serie geometrica di ragione r = {q(r)}: |r| < 1, quindi converge a 1/(1 − r)",
               f"1/(1 - {qp(r)})", "valore:"),
             P("", q(1 / (1 - r)), "valore:")]
    return _somma(f"({q(r)})^n", 0, passi, q(1 / (1 - r)), den / 5)


@modello("serie_geometrica_da_uno", "serie", 2.5, "serie")
def _serie_geometrica_da_uno(caso: random.Random, livello: str) -> Bozza:
    a, den = _intero(caso, 5), caso.randint(2, 4)
    r = Q(1, den) * caso.choice((1, -1))
    valore = a * r / (1 - r)
    passi = [P(f"È geometrica di ragione {q(r)}, ma parte da n = 1: il primo termine è {a}·{q(r)}, quindi la "
               "somma è (primo termine)/(1 − r)", f"{a}*{qp(r)}/(1 - {qp(r)})", "valore:"),
             P("", q(valore), "valore:")]
    return _somma(f"{a}*({q(r)})^n", 1, passi, q(valore), (abs(a) + den) / 9)


@modello("serie_telescopica", "serie", 3.5, "serie")
def _serie_telescopica(caso: random.Random, livello: str) -> Bozza:
    m = caso.randint(1, 3)
    armonica = sum(Q(1, i) for i in range(1, m + 1))
    k = m * caso.randint(1, 3) * armonica.denominator // math.gcd(m, armonica.denominator)
    valore = Q(k, m) * armonica
    termine = f"{k}/(n*(n + {m}))"
    passi = [P("Scompongo il termine in fratti semplici", f"{k}/{m}*(1/n - 1/(n + {m}))", "dato:termine"),
             P(f"Nelle somme parziali i termini si cancellano a {m} a {m} (serie telescopica): restano i primi "
               f"{m} termini 1/n", f"{k}/{m}*({' + '.join(f'1/{i}' for i in range(1, m + 1))})", "valore:"),
             P("", q(valore), "valore:")]
    return _somma(termine, 1, passi, q(valore), (m + k / 10) / 5)


@modello("serie_mclaurin", "serie", 4.5, "serie")
def _serie_mclaurin(caso: random.Random, livello: str) -> Bozza:
    sp = _sp()
    x, _ = _simboli()
    k = caso.choice((1, 2, -1, 3))
    ordine = 3 if livello != "difficile" else 4
    forma = caso.randrange(3)
    t = k * x
    if forma == 0:
        f, termini = sp.exp(t), [t ** i / math.factorial(i) for i in range(ordine + 1)]
        noto = "eᵗ = 1 + t + t²/2 + t³/6 + …"
    elif forma == 1:
        f, termini = sp.log(1 + t), [(-1) ** (i + 1) * t ** i / i for i in range(1, ordine + 1)]
        noto = "ln(1 + t) = t − t²/2 + t³/3 − …"
    else:
        f, termini = 1 / (1 - t), [t ** i for i in range(ordine + 1)]
        noto = "1/(1 − t) = 1 + t + t² + t³ + …"
    kx = f"({lin(t)})"
    if forma == 0:
        grezzo = " + ".join("1" if i == 0 else f"{kx}^{i}/{math.factorial(i)}" for i in range(ordine + 1))
    elif forma == 1:
        grezzo = "".join(f"{' - ' if i % 2 == 0 else (' + ' if i > 1 else '')}{kx}^{i}/{i}"
                         for i in range(1, ordine + 1))
    else:
        grezzo = " + ".join("1" if i == 0 else f"{kx}^{i}" for i in range(ordine + 1))
    sviluppo = lin(sp.expand(sum(termini)))
    passi = [P(f"Uso lo sviluppo noto {noto} con t = {lin(t)}", grezzo, "valore:"),
             P("Svolgo le potenze", sviluppo, "valore:")]
    return Bozza("", "", f"Scrivi lo sviluppo di McLaurin fino all'ordine {ordine} di", f"f(x) = {lin(f)}",
                 Problema("taylor", {"funzione": lin(f), "ordine": str(ordine)}), {"": sviluppo},
                 f"{sviluppo} + o(x^{ordine})", passi, "Gli sviluppi di McLaurin delle funzioni elementari si "
                 "conoscono: per una funzione di kx basta sostituire t = kx nello sviluppo noto, invece di "
                 "calcolare le derivate. Errore tipico: dimenticare di elevare anche k alle potenze.",
                 complessita=(abs(k) + forma) / 6)


# ══════════════════════════════════════════════════════════════════════
#  Matrici
# ══════════════════════════════════════════════════════════════════════

def _matrice(righe: list[list[Any]]) -> str:
    return "[" + ", ".join("[" + ", ".join(q(v) for v in r) + "]" for r in righe) + "]"


def _mostra(righe: list[list[Any]]) -> str:
    """Come si legge nel testo: la matrice con righe (2, 1), (3, 4)."""
    return "con righe " + ", ".join("(" + ", ".join(q(v) for v in r) + ")" for r in righe)


def _det3(M: list[list[int]]) -> tuple[int, str, int, int]:
    (a, b, c), (d, e, f), (g, h, i) = M
    positivi, negativi = a * e * i + b * f * g + c * d * h, c * e * g + a * f * h + b * d * i
    testo = (f"({a}*{qp(e)}*{qp(i)} + {qp(b)}*{qp(f)}*{qp(g)} + {qp(c)}*{qp(d)}*{qp(h)}) - "
             f"({c}*{qp(e)}*{qp(g)} + {qp(a)}*{qp(f)}*{qp(h)} + {qp(b)}*{qp(d)}*{qp(i)})")
    return positivi - negativi, testo, positivi, negativi


@modello("determinante_2x2", "matrici", 1, "determinante")
def _determinante_2x2(caso: random.Random, livello: str) -> Bozza:
    amp = _AMPIEZZA[livello]
    M = [[_intero(caso, amp, True) for _ in range(2)] for _ in range(2)]
    (a, b), (c, d) = M
    det = a * d - b * c
    passi = [P("Il determinante di una 2×2 è il prodotto della diagonale principale meno quello della secondaria",
               f"{qp(a)}*{qp(d)} - {qp(b)}*{qp(c)}", "valore:det"), P("", str(det), "valore:det")]
    return Bozza("", "", f"Calcola il determinante della matrice A {_mostra(M)}", "",
                 Problema("matrice", {"matrice": _matrice(M)}), {"det": str(det)}, f"det A = {det}", passi,
                 "Per una matrice 2×2 il determinante è ad − bc. Errore tipico: sommare i due prodotti invece di "
                 "sottrarli, o sbagliare il segno con le entrate negative.", complessita=sum(map(abs, (a, b, c, d))) / (4 * amp))


@modello("determinante_3x3", "matrici", 2.5, "determinante")
def _determinante_3x3(caso: random.Random, livello: str) -> Bozza:
    M = [[_intero(caso, 3 if livello == "facile" else 4, True) for _ in range(3)] for _ in range(3)]
    det, testo, pos, neg = _det3(M)
    passi = [P("Regola di Sarrus: somma dei prodotti delle tre diagonali principali meno quella delle tre "
               "secondarie", testo, "valore:det"),
             P("", f"{pos} - {qp(neg)}", "valore:det"), P("", str(det), "valore:det")]
    return Bozza("", "", f"Calcola il determinante della matrice A {_mostra(M)}", "",
                 Problema("matrice", {"matrice": _matrice(M)}), {"det": str(det)}, f"det A = {det}", passi,
                 "Per una 3×3 si usa la regola di Sarrus (o lo sviluppo di Laplace lungo una riga con molti zeri). "
                 "Errore tipico: sbagliare il segno di un prodotto con due entrate negative.",
                 complessita=sum(abs(v) for r in M for v in r) / 30)


@modello("matrice_inversa", "matrici", 3.5, "matrice_inversa", "determinante")
def _matrice_inversa(caso: random.Random, livello: str) -> Bozza:
    while True:
        a, b, c, d = (_intero(caso, 5, True) for _ in range(4))
        det = a * d - b * c
        if det in (1, -1, 2, -2):
            break
    inversa = [[Q(d, det), Q(-b, det)], [Q(-c, det), Q(a, det)]]
    M = [[a, b], [c, d]]
    passi = [P("Calcolo il determinante: la matrice è invertibile se non è zero", f"{qp(a)}*{qp(d)} - {qp(b)}*{qp(c)}",
               "valore:det"), P("", str(det), "valore:det"),
             P(f"L'inversa è (1/det)·(d −b; −c a): scambio gli elementi della diagonale principale, cambio segno agli "
               f"altri due e divido tutto per {det}", "", "libera")]
    return Bozza("", "", f"Calcola, se esiste, l'inversa della matrice A {_mostra(M)}", "",
                 Problema("matrice", {"matrice": _matrice(M)}), {"inversa": _matrice(inversa), "det": str(det)},
                 f"A⁻¹ {_mostra(inversa)}", passi, "Una matrice è invertibile se e solo se il determinante non è "
                 "zero; per una 2×2 l'inversa si scrive subito con la formula (1/det)·(d −b; −c a). Si controlla "
                 "moltiplicando: A·A⁻¹ deve dare l'identità. Errore tipico: cambiare segno agli elementi della "
                 "diagonale principale invece che agli altri.", complessita=abs(det) / 2)


@modello("rango", "matrici", 4, "matrice_inversa", "determinante")
def _rango(caso: random.Random, livello: str) -> Bozza:
    while True:
        r1 = [_intero(caso, 3, True) for _ in range(3)]
        r2 = [_intero(caso, 3, True) for _ in range(3)]
        if r1[0] * r2[1] - r1[1] * r2[0] != 0:
            break
    M = [r1, r2, [_intero(caso, 3, True) for _ in range(3)]]
    if caso.random() >= 0.35 or _det3(M)[0] == 0:
        # Di solito la terza riga e' combinazione delle prime due: rango 2.
        h, k = _intero(caso, 2), _intero(caso, 2)
        M = [r1, r2, [h * u + k * v for u, v in zip(r1, r2, strict=True)]]
    det, testo, pos, neg = _det3(M)
    rango = 3 if det != 0 else 2
    minore = f"{qp(r1[0])}*{qp(r2[1])} - {qp(r1[1])}*{qp(r2[0])}"
    passi = [P("Calcolo il determinante di tutta la matrice (Sarrus)", testo, "valore:det"),
             P("", str(det), "valore:det")]
    if rango == 2:
        passi += [P("È zero: il rango è minore di 3. Cerco un minore 2×2 diverso da zero, quello in alto a sinistra",
                    minore, "libera"),
                  P("", str(r1[0] * r2[1] - r1[1] * r2[0]), "libera")]
    return Bozza("", "", f"Determina il rango della matrice A {_mostra(M)}", "",
                 Problema("matrice", {"matrice": _matrice(M)}), {"rango": str(rango)}, f"rango A = {rango}", passi,
                 "Il rango è l'ordine massimo di un minore con determinante diverso da zero. Si parte dal "
                 "determinante più grande: se è zero, si cercano minori più piccoli. Errore tipico: fermarsi al "
                 "primo minore nullo.", complessita=0.5 * (rango == 2))


@modello("cramer", "matrici", 4.5, "determinante", "calcolo_algebrico")
def _cramer(caso: random.Random, livello: str) -> Bozza:
    x, y = _simboli()
    z = _sp().Symbol("z")
    while True:
        A = [[_intero(caso, 3, True) for _ in range(3)] for _ in range(3)]
        D = _det3(A)[0]
        if D != 0 and abs(D) <= 30:
            break
    sol = [_intero(caso, 3, True) for _ in range(3)]
    b = [sum(A[i][j] * sol[j] for j in range(3)) for i in range(3)]
    equazioni = " ; ".join(f"{lin(A[i][0] * x + A[i][1] * y + A[i][2] * z)} = {b[i]}" for i in range(3))
    passi = [P("Il determinante dei coefficienti (Sarrus)", _det3(A)[1], "valore:D"), P("", str(D), "valore:D")]
    for j, nome in enumerate("xyz"):
        Aj = [[b[i] if c == j else A[i][c] for c in range(3)] for i in range(3)]
        Dj = _det3(Aj)[0]
        passi += [P(f"D{nome}: sostituisco la colonna di {nome} con i termini noti", _det3(Aj)[1], f"libera:{nome}"),
                  P("", str(Dj), f"libera:{nome}"),
                  P(f"Regola di Cramer: {nome} = D{nome}/D", f"{nome} = {Dj}/{qp(D)}", f"valore:{nome}"),
                  P("", f"{nome} = {sol[j]}", f"valore:{nome}")]
    risultato = f"x = {sol[0]} ; y = {sol[1]} ; z = {sol[2]}"
    return Bozza("", "", "Risolvi il sistema con la regola di Cramer", equazioni,
                 Problema("sistema_lineare", {"equazioni": equazioni}),
                 {"x": str(sol[0]), "y": str(sol[1]), "z": str(sol[2])}, risultato, passi,
                 "Con la regola di Cramer ogni incognita è il rapporto fra due determinanti: quello della matrice "
                 "con la colonna dell'incognita sostituita dai termini noti, e quello dei coefficienti (che deve "
                 "essere diverso da zero). Errore tipico: sostituire una riga invece di una colonna.",
                 complessita=abs(D) / 30)


# ══════════════════════════════════════════════════════════════════════
#  Equazioni differenziali
# ══════════════════════════════════════════════════════════════════════

def _edo(equazione: str, condizioni: str, passi: list[Passo], ris: str, metodo: str, complessita: float,
         consegna: str = "") -> Bozza:
    consegna = consegna or ("Risolvi il problema di Cauchy" if condizioni else "Trova l'integrale generale di")
    testo = equazione + (f" ; {condizioni}" if condizioni else "")
    return Bozza("", "", consegna, testo, Problema("edo", {"equazione": equazione, "condizioni": condizioni}),
                 {"": ris}, f"y = {ris}", passi, metodo, complessita=complessita)


def _esp(k: Any, variabile: str = "x") -> str:
    return f"e^({q(k)}*{variabile})" if Q(k) != 1 else f"e^({variabile})"


@modello("edo_crescita", "equazioni_differenziali", 1.5, "condizioni_iniziali")
def _edo_crescita(caso: random.Random, livello: str) -> Bozza:
    k, c = _intero(caso, 3), _intero(caso, 5)
    passi = [P(f"È a variabili separabili: dy/y = {k} dx, e integrando ln|y| = {k}x + costante. L'integrale "
               f"generale è y = C·e^({k}x). Impongo y(0) = {c}", f"C*e^0 = {c}", "libera"),
             P("", f"C = {c}", "libera")]
    return _edo(f"y' = {_combina([(k, 'y')])}", f"y(0) = {c}", passi, f"{c}*{_esp(k)}", "y' = ky dice che la variazione è "
                "proporzionale alla funzione: la soluzione è un'esponenziale, y = C·e^(kx). La costante si ricava "
                "dalla condizione iniziale. Errore tipico: scrivere y = e^(kx) + C.", abs(k) / 6)


@modello("edo_lineare", "equazioni_differenziali", 2.5, "equazione_caratteristica")
def _edo_lineare(caso: random.Random, livello: str) -> Bozza:
    a, h = _intero(caso, 4), _intero(caso, 4)
    b = a * h
    passi = [P(f"L'omogenea associata y' + {a}y = 0 ha soluzione C·e^({-a}x). Cerco una soluzione particolare "
               f"costante y = k: sostituendo, y' = 0", f"{a}*k = {b}", "libera"),
             P("", f"k = {h}", "libera")]
    ris = f"C*{_esp(-a)} + {h}" if h > 0 else f"C*{_esp(-a)} - {-h}"
    return _edo(_combina([(1, "y'"), (a, "y")]) + f" = {b}", "", passi, ris,
                "Un'equazione lineare del primo ordine a coefficienti costanti: la soluzione è quella "
                "dell'omogenea associata più una soluzione particolare (qui costante). Errore tipico: dimenticare "
                "la soluzione dell'omogenea.", abs(a) / 5)


@modello("edo_separabile", "equazioni_differenziali", 3.5, "condizioni_iniziali")
def _edo_separabile(caso: random.Random, livello: str) -> Bozza:
    k, c = 2 * _intero(caso, 2), _intero(caso, 4)
    passi = [P(f"Separo le variabili: dy/y = {k}x dx. Integrando ln|y| = {k // 2}x² + costante, cioè "
               f"y = C·e^({k // 2}x²). Impongo y(0) = {c}", f"C*e^0 = {c}", "libera"),
             P("", f"C = {c}", "libera")]
    return _edo(f"y' = {k}*x*y", f"y(0) = {c}", passi, f"{c}*e^({k // 2}*x^2)", "È a variabili separabili: si "
                "porta tutto quello che dipende da y da una parte e quello che dipende da x dall'altra, e si "
                "integrano i due membri. Errore tipico: dimenticare la costante prima di imporre la condizione "
                "iniziale.", abs(k) / 4)


@modello("edo_secondo_ordine", "equazioni_differenziali", 4, "equazione_caratteristica", "condizioni_iniziali")
def _edo_secondo_ordine(caso: random.Random, livello: str) -> Bozza:
    r1, r2 = sorted(_distinti(caso, 2, 3, zero=False))
    s, p = r1 + r2, r1 * r2
    eq = _combina([(1, "y''"), (-s, "y'"), (p, "y")]) + " = 0"
    car = _combina([(1, "r^2"), (-s, "r"), (p, "")]) + " = 0"
    passi = [P("Scrivo l'equazione caratteristica", car, "valore:caratteristica"),
             P("Scompongo", f"({meno(r1, 'r')})*({meno(r2, 'r')}) = 0", "valore:caratteristica"),
             P("Due radici reali distinte", scrivi_valori([r1, r2], "r"), "valore:caratteristica")]
    # Le costanti si scrivono C_1 e C_2: "C1" il lettore lo spezza in C·1.
    generale = f"C_1*{_esp(r1)} + C_2*{_esp(r2)}"
    if livello == "difficile":
        c1, c2 = _intero(caso, 3), _intero(caso, 3)
        y0, y1 = c1 + c2, r1 * c1 + r2 * c2
        passi += [P(f"L'integrale generale è y = C₁·e^({r1}x) + C₂·e^({r2}x). Impongo y(0) = {y0} e y'(0) = {y1}: "
                    f"C₁ + C₂ = {y0} e {r1}C₁ + {r2}C₂ = {y1}. Ricavo C₁ = {y0} − C₂ e sostituisco",
                    f"{r1}*({y0} - C_2) + {qp(r2)}*C_2 = {y1}", "libera"),
                  P("", f"C_2 = {c2}", "libera")]
        ris = _combina([(c1, _esp(r1)), (c2, _esp(r2))])
        return _edo(eq, f"y(0) = {y0} ; y'(0) = {y1}", passi, ris, _METODO_SECONDO_ORDINE, 0.8)
    return _edo(eq, "", passi, generale, _METODO_SECONDO_ORDINE, (abs(r1) + abs(r2)) / 8)


_METODO_SECONDO_ORDINE = ("Per y'' + ay' + by = 0 si scrive l'equazione caratteristica r² + ar + b = 0. Radici reali "
                          "distinte: y = C₁·e^(r₁x) + C₂·e^(r₂x); radice doppia: y = (C₁ + C₂x)·e^(rx); radici "
                          "complesse α ± βi: y = e^(αx)(C₁ cos βx + C₂ sin βx). Errore tipico: usare la forma "
                          "sbagliata per il tipo di radici.")


@modello("edo_radici_speciali", "equazioni_differenziali", 4.5, "equazione_caratteristica")
def _edo_radici_speciali(caso: random.Random, livello: str) -> Bozza:
    if caso.random() < 0.5:
        r = _intero(caso, 3)
        eq = _combina([(1, "y''"), (-2 * r, "y'"), (r * r, "y")]) + " = 0"
        car = _combina([(1, "r^2"), (-2 * r, "r"), (r * r, "")]) + " = 0"
        passi = [P("Scrivo l'equazione caratteristica", car, "valore:caratteristica"),
                 P("È un quadrato di binomio", f"({meno(r, 'r')})^2 = 0", "valore:caratteristica"),
                 P("Una radice doppia", f"r = {r}", "valore:caratteristica")]
        return _edo(eq, "", passi, f"(C_1 + C_2*x)*{_esp(r)}", _METODO_SECONDO_ORDINE, 0.5)
    w = caso.randint(1, 4)
    a, bb = _intero(caso, 4), _intero(caso, 4)
    eq = f"y'' + {w * w}*y = 0"
    passi = [P("Scrivo l'equazione caratteristica", f"r^2 + {w * w} = 0", "valore:caratteristica"),
             P(f"Non ha radici reali: le radici sono ±{w}i, quindi la soluzione ha seno e coseno di {w}x", "",
               "valore:caratteristica"),
             P(f"L'integrale generale è y = C₁·cos({w}x) + C₂·sin({w}x). Impongo y(0) = {a}", f"C_1 = {a}",
               "libera"),
             P(f"Derivo e impongo y'(0) = {bb * w}", f"{w}*C_2 = {bb * w}", "libera:2"),
             P("", f"C_2 = {bb}", "libera:2")]
    ris = _combina([(a, f"cos({w}*x)"), (bb, f"sin({w}*x)")])
    return _edo(eq, f"y(0) = {a} ; y'(0) = {bb * w}", passi, ris, _METODO_SECONDO_ORDINE, 0.9)
