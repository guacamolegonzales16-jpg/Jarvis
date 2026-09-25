"""
actions/verifica_simulata/controllo.py
--------------------------------------
Il controllo indipendente di ogni esercizio generato.

COME
1. SymPy risolve l'esercizio partendo SOLO dal Problema (tipo e dati del
   testo): `risolvi_problema` non riceve la Bozza, quindi non puo' guardare
   la soluzione del template nemmeno per sbaglio.
2. Ogni risposta del template si confronta con quella di SymPy. Se non
   coincidono, o se il confronto non si sa fare, l'esercizio si scarta.
3. I passaggi si controllano con verifica_passaggi.verifica_svolgimento,
   catena per catena (vedi modelli.py): un passaggio NON_VERIFICATO scarta
   l'esercizio, perche' e' un template che scrive un conto sbagliato.
   "Non verificabile" non scarta: e' un passaggio che il calcolo non sa
   controllare (due incognite, una costante arbitraria), e nel PDF si dice.
Se SymPy non riesce a risolvere, l'esercizio si scarta: un risultato che
nessuno ha controllato non va in una verifica.

DOVE GIRA
Nel processo a parte (lavoratore.py), non in quello della voce: un dsolve o
un integrate che si piantano terrebbero il GIL, e V.O.I.D. smetterebbe di
parlare. Il processo a parte ha un tetto di tempo per esercizio.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from actions.verifica_passaggi import NON_VERIFICATO, VERIFICATO, Passo, verifica_svolgimento
from actions.verifica_simulata.modelli import Bozza, Problema, costruisci

class NonRisolto(Exception):
    """SymPy non sa risolvere l'esercizio dal testo: il motivo e' il messaggio."""


@dataclass
class Valore:
    """Un risultato di SymPy e il modo di confrontarlo."""

    tipo: str            # insieme, numero, espressione, fattorizzata, sviluppata, primitiva, punto,
                         # curva, matrice, edo, parola
    valore: Any
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Esito:
    ok: bool
    motivo: str = ""


def _sp() -> Any:
    import sympy
    return sympy


def _leggi(testo: str) -> Any:
    from actions.matematica import leggi
    return leggi(testo)


def _lin(e: Any) -> str:
    from actions.verifica_simulata.modelli import lin
    return lin(e)


# ══════════════════════════════════════════════════════════════════════
#  1. Il risolutore: dal solo testo
# ══════════════════════════════════════════════════════════════════════

def _punto(testo: str) -> tuple[Any, Any]:
    """"(2, -3)" → (2, -3). La virgola separa, non e' un decimale."""
    pezzi = [p.strip() for p in str(testo).strip().strip("()").split(",")]
    if len(pezzi) != 2:
        raise NonRisolto(f"«{testo}» non è un punto")
    return _leggi(pezzi[0]), _leggi(pezzi[1])


def _membri(testo: str) -> Any:
    """"L = R" → L − R."""
    from core.notazione import spezza_equazione

    m = spezza_equazione(testo)
    if not m:
        raise NonRisolto(f"«{testo}» non è un'equazione")
    return _sp().expand(_leggi(m[0]) - _leggi(m[1]))


def _relazione(problema: Problema) -> dict[str, Valore]:
    sp = _sp()
    from actions.verifica_passaggi import Ignoto, insieme

    x = sp.Symbol("x", real=True)
    try:
        soluzioni = insieme(problema.dati["espressione"], x)
    except Ignoto as e:
        raise NonRisolto(str(e)) from e
    if soluzioni.has(sp.ConditionSet):
        raise NonRisolto("SymPy non sa risolverla")
    return {"": Valore("insieme", soluzioni, {"x": x})}


def _sistema_lineare(problema: Problema) -> dict[str, Valore]:
    sp = _sp()
    equazioni = [sp.Eq(_membri(p), 0) for p in problema.dati["equazioni"].split(";") if p.strip()]
    incognite = sorted({s for e in equazioni for s in e.free_symbols}, key=lambda s: s.name)
    soluzioni = sp.solve(equazioni, incognite, dict=True)
    fuori: dict[str, Valore] = {}
    if len(equazioni) == len(incognite):
        A, _ = sp.linear_eq_to_matrix([e.lhs for e in equazioni], incognite)
        fuori["D"] = Valore("numero", A.det())
    if not soluzioni:
        fuori[""] = Valore("parola", "impossibile")
    elif len(soluzioni) == 1 and set(soluzioni[0]) == set(incognite) and \
            not any(v.free_symbols for v in soluzioni[0].values()):
        fuori.update({s.name: Valore("numero", v) for s, v in soluzioni[0].items()})
    else:
        fuori[""] = Valore("parola", "indeterminato")
    return fuori


def _retta(problema: Problema) -> dict[str, Valore]:
    sp = _sp()
    x, y = sp.Symbol("x"), sp.Symbol("y")
    d = problema.dati

    def retta_data(testo: str) -> Any:
        F = _membri(testo)
        a, b = F.coeff(x), F.coeff(y)
        c = F.subs({x: 0, y: 0})
        return sp.Line(sp.Point(0, -c / b), slope=-a / b) if b != 0 else sp.Line(sp.Point(-c / a, 0), slope=sp.oo)

    tipo = d["tipo"]
    if tipo == "due_punti":
        linea = sp.Line(sp.Point(*_punto(d["A"])), sp.Point(*_punto(d["B"])))
    elif tipo == "parallela":
        linea = retta_data(d["retta"]).parallel_line(sp.Point(*_punto(d["punto"])))
    elif tipo == "perpendicolare":
        linea = retta_data(d["retta"]).perpendicular_line(sp.Point(*_punto(d["punto"])))
    elif tipo == "asse":
        linea = sp.Segment(sp.Point(*_punto(d["A"])), sp.Point(*_punto(d["B"]))).perpendicular_bisector()
    elif tipo == "distanza":
        return {"d": Valore("numero", retta_data(d["retta"]).distance(sp.Point(*_punto(d["punto"]))))}
    else:
        raise NonRisolto(f"retta di tipo «{tipo}»")
    esplicita = sp.solve(linea.equation(x=x, y=y), y)
    if len(esplicita) != 1:
        raise NonRisolto("la retta è verticale")
    return {"y": Valore("espressione", esplicita[0]), "m": Valore("numero", linea.slope)}


def _parabola(problema: Problema) -> dict[str, Valore]:
    sp = _sp()
    x = sp.Symbol("x")
    d = problema.dati
    if "punti" in d:
        a, b, c = sp.symbols("a b c")
        punti = [_punto(p) for p in d["punti"].split(";")]
        coeff = sp.solve([a * px ** 2 + b * px + c - py for px, py in punti], [a, b, c], dict=True)
        if len(coeff) != 1:
            raise NonRisolto("i tre punti non individuano una parabola")
        k = coeff[0]
        return {"y": Valore("espressione", k[a] * x ** 2 + k[b] * x + k[c]),
                **{s.name: Valore("numero", k[s]) for s in (a, b, c)}}
    f = sp.solve(_membri(d["equazione"]), sp.Symbol("y"))[0]
    critici = sp.solve(sp.diff(f, x), x)
    if len(critici) != 1:
        raise NonRisolto("non è una parabola")
    xv = critici[0]
    xr = sp.Symbol("x", real=True)
    fuori = {"V": Valore("punto", (xv, f.subs(x, xv))), "xv": Valore("numero", xv),
             "yv": Valore("numero", f.subs(x, xv)),
             "zeri": Valore("insieme", sp.solveset(f.subs(x, xr), xr, sp.S.Reals), {"x": xr})}
    if "x0" in d:
        x0 = _leggi(d["x0"])
        m, y0 = sp.diff(f, x).subs(x, x0), f.subs(x, x0)
        fuori.update({"m": Valore("numero", m), "y0": Valore("numero", y0),
                      "y": Valore("espressione", sp.expand(m * (x - x0) + y0))})
    return fuori


def _circonferenza(problema: Problema) -> dict[str, Valore]:
    sp = _sp()
    x, y = sp.Symbol("x"), sp.Symbol("y")
    d = problema.dati
    tipo = d["tipo"]
    if tipo == "equazione":
        F = _membri(d["equazione"])
        F = sp.expand(F / F.coeff(x, 2))
        centro = sp.solve([sp.diff(F, x), sp.diff(F, y)], [x, y], dict=True)
        if len(centro) != 1:
            raise NonRisolto("non è una circonferenza")
        xc, yc = centro[0][x], centro[0][y]
        r2 = -F.subs({x: xc, y: yc})
        if not r2.is_positive:
            raise NonRisolto("il raggio non è reale")
        return {"xc": Valore("numero", xc), "yc": Valore("numero", yc), "r": Valore("numero", sp.sqrt(r2)),
                "r2": Valore("numero", r2)}
    if tipo == "centro_raggio":
        cerchio = sp.Circle(sp.Point(*_punto(d["C"])), _leggi(d["r"]))
    elif tipo == "centro_punto":
        C, P_ = sp.Point(*_punto(d["C"])), sp.Point(*_punto(d["P"]))
        cerchio = sp.Circle(C, C.distance(P_))
    elif tipo == "tre_punti":
        cerchio = sp.Circle(*(sp.Point(*_punto(p)) for p in d["punti"].split(";")))
    else:
        raise NonRisolto(f"circonferenza di tipo «{tipo}»")
    if not isinstance(cerchio, sp.Circle):
        raise NonRisolto("i punti non individuano una circonferenza")
    eq = sp.expand(cerchio.equation(x=x, y=y))
    return {"eq": Valore("curva", eq), "r2": Valore("numero", cerchio.radius ** 2),
            "a": Valore("numero", eq.coeff(x, 1)), "b": Valore("numero", eq.coeff(y, 1)),
            "c": Valore("numero", eq.subs({x: 0, y: 0}))}


def _analisi(problema: Problema) -> dict[str, Valore]:
    sp = _sp()
    x = sp.Symbol("x")
    d, tipo = problema.dati, problema.tipo
    if tipo == "derivata":
        return {"": Valore("espressione", sp.diff(_leggi(d["funzione"]), x))}
    if tipo == "integrale":
        f = _leggi(d["funzione"])
        primitiva = sp.integrate(f, x)
        if primitiva.has(sp.Integral):
            raise NonRisolto("SymPy non trova una primitiva")
        return {"": Valore("primitiva", f, {"sympy": primitiva})}
    if tipo == "integrale_definito":
        valore = sp.integrate(_leggi(d["funzione"]), (x, _leggi(d["da"]), _leggi(d["a"])))
        return {"": Valore("numero", valore)}
    if tipo == "limite":
        verso = sp.oo if d["verso"] in ("oo", "+oo") else _leggi(d["verso"])
        valore = sp.limit(_leggi(d["funzione"]), x, verso)
        if valore.has(sp.Limit) or valore is sp.nan:
            raise NonRisolto("SymPy non sa calcolare il limite")
        return {"": Valore("numero", valore)}
    if tipo == "serie":
        n = sp.Symbol("n", integer=True, positive=True)
        termine = _leggi(d["termine"]).subs(sp.Symbol("n"), n)
        somma = sp.summation(termine, (n, int(d["da"]), sp.oo))
        if somma.has(sp.Sum) or not somma.is_finite:
            raise NonRisolto("SymPy non sa sommare la serie")
        return {"": Valore("numero", sp.nsimplify(somma) if somma.is_Float else somma)}
    if tipo == "taylor":
        ordine = int(d["ordine"])
        return {"": Valore("espressione", sp.series(_leggi(d["funzione"]), x, 0, ordine + 1).removeO())}
    raise NonRisolto(f"tipo «{tipo}»")


def _matrice(problema: Problema) -> dict[str, Valore]:
    from actions.matematica import leggi_matrice

    M = leggi_matrice(problema.dati["matrice"])
    fuori = {"rango": Valore("numero", _sp().Integer(M.rank()))}
    if M.is_square:
        det = M.det()
        fuori["det"] = Valore("numero", det)
        if det != 0:
            fuori["inversa"] = Valore("matrice", M.inv())
    return fuori


def _condizioni(testo: str, f: Any, x: Any) -> dict[Any, Any]:
    """"y(0) = 2 ; y'(0) = 5" → {y(0): 2, y'(0): 5}, come le vuole dsolve."""
    ics: dict[Any, Any] = {}
    for pezzo in (p.strip() for p in (testo or "").split(";")):
        if not pezzo:
            continue
        m = re.fullmatch(r"y('*)\(\s*([^)]+)\)\s*=\s*(.+)", pezzo)
        if not m:
            raise NonRisolto(f"condizione «{pezzo}» non letta")
        ordine, x0, valore = len(m.group(1)), _leggi(m.group(2)), _leggi(m.group(3))
        chiave = f(x).diff(x, ordine).subs(x, x0) if ordine else f(x0)
        ics[chiave] = valore
    return ics


def _edo(problema: Problema) -> dict[str, Valore]:
    sp = _sp()
    from actions.matematica import leggi_edo

    eq, f, x = leggi_edo(problema.dati["equazione"])
    ics = _condizioni(problema.dati.get("condizioni", ""), f, x)
    soluzione = sp.dsolve(eq, f(x), ics=ics or None)
    if isinstance(soluzione, list):
        raise NonRisolto("più di una soluzione")
    fuori = {"": Valore("edo", soluzione.rhs, {"eq": eq, "f": f, "x": x, "cauchy": bool(ics)})}
    # L'equazione caratteristica, se e' lineare a coefficienti costanti: si
    # sostituisce y = e^(rx) e si divide per e^(rx).
    r = sp.Symbol("r")
    try:
        car = sp.simplify(((eq.lhs - eq.rhs).subs(f(x), sp.exp(r * x)).doit()) / sp.exp(r * x))
        if car.free_symbols == {r} and car.is_polynomial(r):
            fuori["caratteristica"] = Valore("relazione_testo", f"{_lin(sp.expand(car))} = 0")
    except Exception:
        pass
    return fuori


_RISOLUTORI: dict[str, Callable[[Problema], dict[str, Valore]]] = {
    "relazione": _relazione, "sistema_lineare": _sistema_lineare, "retta": _retta, "parabola": _parabola,
    "circonferenza": _circonferenza, "derivata": _analisi, "integrale": _analisi, "integrale_definito": _analisi,
    "limite": _analisi, "serie": _analisi, "taylor": _analisi, "matrice": _matrice, "edo": _edo,
}


def risolvi_problema(problema: Problema) -> dict[str, Valore]:
    """Le soluzioni di SymPy, per chiave, dal solo testo dell'esercizio."""
    sp = _sp()
    if problema.tipo == "fattorizza":
        e = _leggi(problema.dati["espressione"])
        return {"": Valore("fattorizzata", sp.factor(e))}
    if problema.tipo == "sviluppa":
        return {"": Valore("sviluppata", sp.expand(_leggi(problema.dati["espressione"])))}
    risolutore = _RISOLUTORI.get(problema.tipo)
    if risolutore is None:
        raise NonRisolto(f"tipo di problema «{problema.tipo}» sconosciuto")
    return risolutore(problema)


# ══════════════════════════════════════════════════════════════════════
#  2. Il confronto fra la risposta del template e quella di SymPy
# ══════════════════════════════════════════════════════════════════════

def _uguali(a: Any, b: Any) -> bool | None:
    """Due espressioni sono la stessa? None se il calcolo non sa dirlo."""
    sp = _sp()
    if a in (sp.oo, -sp.oo, sp.zoo) or b in (sp.oo, -sp.oo, sp.zoo):
        return bool(a == b)
    d = a - b
    for prova in (sp.expand, lambda e: sp.cancel(sp.together(e)), sp.simplify):
        try:
            if prova(d) == 0:
                return True
        except Exception:
            continue
    if not d.free_symbols:
        try:
            return bool(abs(complex(sp.N(d, 30))) < 1e-20)
        except (TypeError, ValueError):
            return None
    # Con la variabile: il confronto dei passaggi cerca un punto dove i due
    # valgono cose diverse, ed e' quello che dice "diversi" con certezza.
    from actions.verifica_passaggi import DIVERSI, UGUALI, confronta

    esito, _ = confronta(_lin(a), _lin(b))
    return True if esito == UGUALI else False if esito == DIVERSI else None


def _irriducibili(e: Any) -> int | None:
    """Quanti fattori irriducibili (con molteplicità) ha un prodotto scritto; None se un fattore si scompone."""
    sp = _sp()
    totale = 0
    for fattore in sp.Mul.make_args(e):
        base, esponente = fattore.as_base_exp()
        if not base.free_symbols:
            continue
        _, lista = sp.factor_list(base)
        if len(lista) != 1 or lista[0][1] != 1:
            return None
        totale += int(esponente)
    return totale


def confronta_valore(valore: Valore, generato: str) -> bool | None:
    """La risposta del template coincide con quella di SymPy? None = non si sa confrontare."""
    sp = _sp()
    tipo, v = valore.tipo, valore.valore
    try:
        if tipo == "insieme":
            from actions.verifica_passaggi import insieme

            g = insieme(generato, valore.extra["x"])
            differenza = sp.Union(sp.Complement(v, g), sp.Complement(g, v))
            vuota = differenza.is_empty
            return None if vuota is None else bool(vuota)
        if tipo == "parola":
            return generato.strip().lower() == str(v)
        if tipo in ("numero", "espressione"):
            return _uguali(_leggi(generato), v)
        if tipo == "fattorizzata":
            g = _leggi(generato)
            if _uguali(sp.expand(g), sp.expand(v)) is not True:
                return False
            fattori = _irriducibili(g)
            return fattori is not None and fattori == sum(m for _, m in sp.factor_list(v)[1])
        if tipo == "sviluppata":
            g = _leggi(generato)
            return _uguali(g, v) is True and sp.expand(g) == g
        if tipo == "primitiva":
            x = sp.Symbol("x")
            g = _leggi(re.sub(r"\+\s*c\s*$", "", generato.strip())).replace(sp.Abs, lambda a: a)
            return _uguali(sp.diff(g, x), v)
        if tipo == "punto":
            gx, gy = _punto(generato)
            return _uguali(gx, v[0]) is True and _uguali(gy, v[1]) is True
        if tipo == "curva":
            g = _membri(generato)
            rapporto = sp.cancel(sp.together(g / v))
            return not rapporto.free_symbols and rapporto != 0
        if tipo == "matrice":
            from actions.matematica import leggi_matrice

            g = leggi_matrice(generato)
            return g.shape == v.shape and all(_uguali(a, b) is True for a, b in zip(g, v, strict=True))
        if tipo == "edo":
            g = _leggi(generato)
            if valore.extra["cauchy"]:
                return _uguali(g, v)
            eq, f, x = valore.extra["eq"], valore.extra["f"], valore.extra["x"]
            giusta, _ = sp.checkodesol(eq, sp.Eq(f(x), g), f(x))
            costanti = {s for s in g.free_symbols if s != x}
            ordine = sp.ode_order(eq, f(x))
            return bool(giusta) and len(costanti) == ordine
    except NonRisolto:
        return None
    except Exception:
        return None
    return None


# ══════════════════════════════════════════════════════════════════════
#  3. I passaggi, catena per catena
# ══════════════════════════════════════════════════════════════════════

def _testo_valore(valore: Valore, come_relazione: str = "") -> str:
    """Un risultato di SymPy scritto in notazione lineare, per far partire una catena."""
    from actions.matematica import insieme_leggibile

    if valore.tipo == "relazione_testo":
        return str(valore.valore)
    if valore.tipo == "insieme":
        return insieme_leggibile(valore.valore, valore.extra["x"])[0]
    if valore.tipo in ("numero", "espressione"):
        testo = _lin(valore.valore)
        return f"{come_relazione} = {testo}" if come_relazione else testo
    return ""


def _trasforma(catena: str, espressione: str) -> str:
    """Per le catene che non si confrontano cosi' come sono: primitive e rette."""
    sp = _sp()
    if not espressione:
        return ""
    try:
        if catena == "primitiva":
            x = sp.Symbol("x")
            e = _leggi(re.sub(r"\+\s*c\s*$", "", espressione.strip())).replace(sp.Abs, lambda a: a)
            return _lin(sp.diff(e, x))
        if catena.startswith("esplicita:"):
            soluzioni = sp.solve(_membri(espressione), sp.Symbol("y"))
            return _lin(soluzioni[0]) if len(soluzioni) == 1 else ""
    except Exception:
        return ""
    return espressione


def _confronta_passi(prima: str, dopo: str, variabile: str = "") -> tuple[str, str]:
    from actions.verifica_passaggi import confronta
    return confronta(prima, dopo, variabile)


def verifica_catene(bozza: Bozza, soluzione: dict[str, Valore],
                    confronta: Callable[[str, str, str], tuple[str, str]] = _confronta_passi) -> list[str]:
    """Segna ogni passaggio della bozza; restituisce i difetti (passaggi che non tornano)."""
    from actions.verifica_passaggi import e_relazione

    catene: dict[str, list[tuple[int, Passo]]] = {}
    for n, p in enumerate(bozza.passi, 1):
        catene.setdefault(p.punto or "problema", []).append((n, p))
    difetti: list[str] = []
    coerenze: list[bool | None] = []
    for nome, passi in catene.items():
        partenza = fine = ""
        primo = next((p.espressione for _, p in passi if p.espressione), "")
        if nome == "problema":
            partenza, fine = bozza.problema.dati.get("espressione", ""), bozza.risposte.get("", "")
        elif nome.startswith("dato:"):
            partenza = bozza.problema.dati.get(nome[5:], "")
        elif nome == "primitiva":
            partenza = fine = bozza.problema.dati.get("funzione", "")
        elif nome.startswith(("valore:", "esplicita:")):
            chiave = nome.split(":", 1)[1]
            if chiave in soluzione:
                relazione = chiave if e_relazione(primo) and soluzione[chiave].tipo in ("numero", "espressione") \
                    and not primo.lstrip().startswith(("y =", "y=")) else ""
                partenza = fine = _testo_valore(soluzione[chiave], relazione)
        copie = [Passo(p.spiegazione, _trasforma(nome, p.espressione), "", p.a_parte) for _, p in passi]
        controllo = verifica_svolgimento(copie, {"": partenza} if partenza else {}, {"": fine} if fine else {},
                                         confronta)
        for (n, originale), copia in zip(passi, copie, strict=True):
            originale.stato, originale.perche = copia.stato, copia.perche
            if not copia.espressione and originale.espressione:
                originale.perche = "il calcolo non riesce a trasformarlo per controllarlo"
            if copia.stato == NON_VERIFICATO:
                difetti.append(f"passaggio {n} «{originale.espressione}»: {copia.perche}")
        if controllo.coerente is False:
            difetti.append(controllo.incoerenza)
        coerenze.append(controllo.coerente)
    bozza.coerenza = False if False in coerenze else (True if coerenze and all(coerenze) else None)
    return difetti


# ══════════════════════════════════════════════════════════════════════
#  4. Tutto insieme
# ══════════════════════════════════════════════════════════════════════

def controlla(bozza: Bozza) -> Esito:
    """Risolve dal testo, confronta, controlla i passaggi. Segna i passaggi della bozza."""
    try:
        soluzione = risolvi_problema(bozza.problema)
    except NonRisolto as e:
        return Esito(False, f"SymPy non riesce a risolverlo ({e})")
    except Exception as e:
        return Esito(False, f"SymPy non riesce a risolverlo ({type(e).__name__})")
    for chiave, generato in bozza.risposte.items():
        if chiave not in soluzione:
            return Esito(False, f"SymPy non dà il risultato «{chiave or 'principale'}»")
        esito = confronta_valore(soluzione[chiave], generato)
        if esito is None:
            return Esito(False, f"il risultato «{generato}» non si riesce a confrontare con quello di SymPy")
        if esito is False:
            return Esito(False, f"il risultato «{generato}» non coincide con quello di SymPy "
                                f"({_testo_valore(soluzione[chiave]) or soluzione[chiave].valore})")
    difetti = verifica_catene(bozza, soluzione)
    if difetti:
        return Esito(False, "passaggi che non tornano: " + "; ".join(difetti)[:400])
    if not any(p.stato == VERIFICATO for p in bozza.passi):
        return Esito(False, "nessun passaggio verificato")
    return Esito(True)


def prova_modello(modello: str, livello: str, seme: int) -> dict[str, Any]:
    """Un tentativo: costruisce l'esercizio con quel seme e lo controlla."""
    try:
        bozza = costruisci(modello, livello, seme)
    except Exception as e:
        return {"ok": False, "motivo": f"il template non ha costruito l'esercizio ({type(e).__name__}: {e})"}
    esito = controlla(bozza)
    return {"ok": esito.ok, "motivo": esito.motivo, "bozza": asdict(bozza)}


__all__ = ["Esito", "NonRisolto", "Valore", "confronta_valore", "controlla", "prova_modello",
           "risolvi_problema", "verifica_catene"]
