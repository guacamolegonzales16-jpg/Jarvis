"""
actions/matematica.py
----------------------
La matematica di V.O.I.D.: esatta, e verificata.

PERCHE' UNO STRUMENTO E NON IL MODELLO DA SOLO
Un modello linguistico la matematica la scrive, non la fa. Il piu' delle
volte azzecca, e quando sbaglia sbaglia con la stessa sicurezza di quando
ha ragione — che per chi studia e' la cosa peggiore possibile: non hai
modo di distinguere. Qui il conto lo fa SymPy, che e' un calcolatore
simbolico: il risultato o e' giusto o da' errore, non "sembra giusto".

E DOVE SI PUO', SI CONTROLLA
Un integrale si verifica derivandolo: se la derivata del risultato non
torna alla funzione di partenza, il risultato e' sbagliato e va detto.
Le soluzioni di un'equazione si verificano sostituendole. Il controllo
costa poco e trasforma "ecco la risposta" in "ecco la risposta, ed ecco
perche' e' quella".

E IL PERCHE'
Per lo studente il risultato e' la meta' meno interessante. Quindi ogni
risposta porta con se' quale REGOLA si applica e come si decompone il
problema — la derivata di un prodotto dice che e' un prodotto, chi sono i
due fattori, e le loro derivate. Non e' la spiegazione: e' il materiale
verificato su cui V.O.I.D. la costruisce, invece di ricordarsela.
"""

from __future__ import annotations

import re
from typing import Any, cast

try:
    import sympy as sp
    from sympy.parsing.sympy_parser import (
        implicit_multiplication_application,
        parse_expr,
        standard_transformations,
    )
    _SYMPY = True
except ImportError:                                    # pragma: no cover
    # cast(Any, None) e non None: con None il controllo dei tipi segnala
    # novantacinque "attributo di None" su ogni sp.qualcosa, e le
    # segnalazioni vere finiscono sepolte sotto quelle finte.
    sp = cast(Any, None)
    parse_expr = cast(Any, None)
    standard_transformations = ()
    implicit_multiplication_application = None
    _SYMPY = False

from core.notazione import pulisci, spezza_disequazione, spezza_equazione

# Quanti caratteri di espressione si accettano. Oltre, non e' un esercizio.
MAX_LUNGHEZZA = 600

# Sequenze che in un'espressione matematica non hanno motivo di esistere e
# in un'espressione arrivata da una scansione dello schermo sono un
# tentativo. Il vocabolario chiuso del lettore basterebbe, ma un secondo
# filo di rete costa una riga.
_VIETATI = ("__", "import", "lambda", "exec", "eval", "open", "os.",
            "sys.", "subprocess", "globals", "locals", "getattr", "setattr")


class ErroreMatematica(ValueError):
    """L'espressione non si legge, o l'operazione non si puo' fare."""


# ══════════════════════════════════════════════════════════════════════
#  Lettura sicura
# ══════════════════════════════════════════════════════════════════════

def _vocabolario() -> dict[str, Any]:
    """I nomi che possono comparire in un'espressione. Solo questi."""
    nomi: dict[str, Any] = {}
    for nome in (
        "sin cos tan cot sec csc asin acos atan acot atan2 "
        "sinh cosh tanh asinh acosh atanh "
        "exp log ln sqrt cbrt Abs sign floor ceiling "
        "factorial binomial gamma erf "
        "pi E I oo nan zoo "
        "Sum Product Integral Derivative Limit Matrix "
        "simplify factor expand together apart cancel "
        "Rational Integer Float Symbol Eq re im conjugate arg "
        "Min Max root real_root "
        "gcd lcm mod divisors isprime prime primerange totient"
    ).split():
        if hasattr(sp, nome):
            nomi[nome] = getattr(sp, nome)
    # "ln" e' come lo scrivono tutti; SymPy lo chiama log.
    nomi["ln"] = sp.log
    return nomi


# Nomi di piu' di tre lettere che in un'espressione ci stanno: funzioni,
# lettere greche, costanti. Tutto il resto, se lungo, e' una parola.
_PAROLE_LECITE = frozenset("""
sin cos tan cot sec csc asin acos atan acot sinh cosh tanh asinh acosh
atanh exp log sqrt cbrt abs sign floor ceiling factorial binomial gamma
erf conjugate root real_root divisors isprime prime totient
alpha beta gamma delta epsilon zeta eta theta iota kappa lambda_ mu nu
xi omicron rho sigma tau upsilon phi chi psi omega
inf oo nan zoo pi
""".split())

_LETTERE_DI_SEGUITO = re.compile(r"[A-Za-zÀ-ÿ]{4,}")


def _rifiuta_se_e_prosa(testo: str) -> None:
    """Una frase non e' un'espressione, e non va letta come tale.

    Con il prodotto implicito, "derivata sbagliata" diventa un prodotto di
    dodici lettere e il programma risponde con una formula assurda invece
    che con "questo non e' un'espressione". Un risultato incomprensibile
    e' peggio di un rifiuto: sembra che il conto sia stato fatto.
    """
    sospette = [w for w in _LETTERE_DI_SEGUITO.findall(testo)
                if w.lower() not in _PAROLE_LECITE]
    if sospette:
        raise ErroreMatematica(
            f"«{' '.join(sospette[:3])}» non sono simboli matematici: "
            "questa sembra una frase, non un'espressione. Passami solo la "
            "formula, per esempio «x^2 + 3x - 1».")


def leggi(testo: str, sistemare: bool = True) -> Any:
    """Da testo a espressione SymPy. Solleva se non si puo' leggere."""
    if not _SYMPY:
        raise ErroreMatematica(
            "Manca la libreria di calcolo. Installa con: pip install sympy")

    grezzo = (testo or "").strip()
    if not grezzo:
        raise ErroreMatematica("Non mi hai dato nessuna espressione.")
    if len(grezzo) > MAX_LUNGHEZZA:
        raise ErroreMatematica(
            f"L'espressione è lunga {len(grezzo)} caratteri: "
            "o è un esercizio intero, o c'è dentro dell'altro. Passamene "
            "una alla volta.")

    basso = grezzo.lower()
    for vietato in _VIETATI:
        if vietato in basso:
            raise ErroreMatematica(
                f"L'espressione contiene «{vietato}», che in matematica non "
                "vuol dire niente. Non la leggo.")

    pronto = pulisci(grezzo) if sistemare else grezzo

    # Il controllo va fatto DOPO la traduzione, non prima: "arctg" e
    # "radice" sono matematica scritta in italiano, e su testo grezzo
    # venivano scambiate per parole di una frase. Tradotte in "atan" e
    # "sqrt" sono nomi che il vocabolario conosce.
    _rifiuta_se_e_prosa(pronto)
    trasformazioni: Any = (standard_transformations
                           + (implicit_multiplication_application,))
    try:
        espressione = parse_expr(
            pronto,
            local_dict=_vocabolario(),
            global_dict={},          # niente builtin: nessun codice, solo conti
            transformations=trasformazioni,
            evaluate=True,
        )
    except Exception as e:
        raise ErroreMatematica(
            f"Non riesco a leggere «{grezzo}»: {type(e).__name__}. "
            "Prova a scriverla con le parentesi al posto giusto — per "
            "esempio «(x+1)/(x-1)» invece di «x+1/x-1», che vuol dire "
            "un'altra cosa.") from e
    return espressione


def simbolo(nome: str = "x") -> Any:
    nome = (nome or "x").strip() or "x"
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,15}", nome):
        raise ErroreMatematica(f"«{nome}» non è un nome di variabile.")
    return sp.Symbol(nome)


def _variabili(espressione: Any) -> list[Any]:
    return sorted(espressione.free_symbols, key=lambda s: s.name)


def _variabile_scelta(espressione: Any, richiesta: str) -> Any:
    """La variabile su cui lavorare: quella detta, o l'unica che c'e'."""
    if richiesta:
        return simbolo(richiesta)
    libere = _variabili(espressione)
    if len(libere) == 1:
        return libere[0]
    if not libere:
        return sp.Symbol("x")
    for preferita in ("x", "t", "y", "n"):
        for s in libere:
            if s.name == preferita:
                return s
    return libere[0]


# ══════════════════════════════════════════════════════════════════════
#  Come si scrive il risultato
# ══════════════════════════════════════════════════════════════════════

def scrivi(espressione: Any) -> str:
    """L'espressione come la leggerebbe una persona."""
    try:
        testo = sp.sstr(espressione)
    except Exception:
        testo = str(espressione)
    # Si torna alla notazione di chi scrive, non a quella di Python.
    return _barre(testo.replace("**", "^").replace("*", "·"))


def _barre(testo: str) -> str:
    """Abs(x - 1) → |x - 1|: a scuola il valore assoluto si scrive con le
    barre, e "Abs" in un compito non lo scrive nessuno."""
    while (inizio := testo.find("Abs(")) >= 0:
        livello, fine = 0, -1
        for i in range(inizio + 3, len(testo)):
            livello += {"(": 1, ")": -1}.get(testo[i], 0)
            if livello == 0:
                fine = i
                break
        if fine < 0:
            return testo              # parentesi spaiate: meglio com'e'
        testo = testo[:inizio] + "|" + testo[inizio + 4:fine] + "|" + testo[fine + 1:]
    return testo


def _numero(espressione: Any, cifre: int = 6) -> str | None:
    """Il valore decimale, se ha senso darlo."""
    try:
        if not espressione.free_symbols and espressione.is_number:
            valore = sp.N(espressione, cifre)
            if valore == espressione:
                return None          # e' gia' un numero esatto e breve
            return str(valore)
    except Exception:
        pass
    return None


# ══════════════════════════════════════════════════════════════════════
#  Quale regola si applica — il materiale per la spiegazione
# ══════════════════════════════════════════════════════════════════════

def regola_derivata(f: Any, x: Any) -> list[str]:
    """Riconosce la struttura e dice quale regola serve, e su cosa.

    Non e' una spiegazione: sono i fatti verificati con cui V.O.I.D. la
    scrive. La differenza e' che questi non se li puo' ricordare male.
    """
    passi: list[str] = []

    if f.is_Add:
        addendi = f.args
        passi.append(
            f"È una somma di {len(addendi)} termini: la derivata di una "
            "somma è la somma delle derivate, quindi si deriva un pezzo "
            "per volta.")
        for a in addendi[:4]:
            passi.append(f"   d/d{x} [{scrivi(a)}] = {scrivi(sp.diff(a, x))}")
        return passi

    if f.is_Mul:
        # Le costanti escono dalla derivata: non fanno regola del prodotto.
        costanti = [a for a in f.args if not a.has(x)]
        variabili = [a for a in f.args if a.has(x)]
        if costanti and len(variabili) == 1:
            k = sp.Mul(*costanti)
            passi.append(
                f"C'è il fattore costante {scrivi(k)}: esce dalla derivata "
                "e resta lì davanti.")
            passi += regola_derivata(variabili[0], x)
            return passi
        if len(variabili) >= 2:
            u = variabili[0]
            v = sp.Mul(*variabili[1:]) * sp.Mul(*costanti)
            passi.append("È un prodotto: serve la regola del prodotto, "
                         "(u·v)' = u'·v + u·v'.")
            passi.append(f"   u = {scrivi(u)}   →   u' = {scrivi(sp.diff(u, x))}")
            passi.append(f"   v = {scrivi(v)}   →   v' = {scrivi(sp.diff(v, x))}")
            return passi

    if f.is_Pow:
        base, esponente = f.args
        if esponente.has(x) and base.has(x):
            passi.append(
                "Base ed esponente contengono entrambi la variabile: si "
                "riscrive come e^(esponente·ln(base)) e si deriva quella.")
            return passi
        if esponente.has(x):
            passi.append(
                f"È un esponenziale di base {scrivi(base)}: "
                f"d/d{x} [a^u] = a^u · ln(a) · u'.")
            return passi
        if base != x:
            passi.append(
                f"È una potenza di una funzione: regola della catena. "
                f"d/d{x} [u^{scrivi(esponente)}] = "
                f"{scrivi(esponente)}·u^{scrivi(esponente - 1)}·u'.")
            passi.append(f"   u = {scrivi(base)}   →   u' = {scrivi(sp.diff(base, x))}")
            return passi
        passi.append(
            f"È una potenza: d/d{x} [{x}^n] = n·{x}^(n-1), "
            f"con n = {scrivi(esponente)}.")
        return passi

    # Funzione composta: sin(qualcosa), log(qualcosa), ...
    if f.args and any(a.has(x) for a in f.args):
        interna = f.args[0]
        if interna != x:
            passi.append(
                f"È una funzione composta: {type(f).__name__}(u) con "
                f"u = {scrivi(interna)}. Serve la regola della catena: si "
                "deriva la funzione esterna e si moltiplica per u'.")
            passi.append(f"   u' = {scrivi(sp.diff(interna, x))}")
            return passi

    return passi


def _quoziente(f: Any, x: Any) -> list[str]:
    """Un rapporto si riconosce dalla potenza negativa, non da un '/'."""
    if not f.is_Mul:
        return []
    denominatori = [a for a in f.args
                    if a.is_Pow and a.args[1].is_negative and a.has(x)]
    if not denominatori:
        return []
    den = sp.Mul(*[1 / d for d in denominatori])
    num = sp.simplify(f * den)
    if not num.has(x) and not den.has(x):
        return []
    return [
        "È un rapporto: regola del quoziente, "
        "(u/v)' = (u'·v − u·v') / v².",
        f"   u = {scrivi(num)}   →   u' = {scrivi(sp.diff(num, x))}",
        f"   v = {scrivi(den)}   →   v' = {scrivi(sp.diff(den, x))}",
    ]


# ══════════════════════════════════════════════════════════════════════
#  Le operazioni
# ══════════════════════════════════════════════════════════════════════

def deriva(testo: str, variabile: str = "", ordine: int = 1) -> list[str]:
    f = leggi(testo)
    x = _variabile_scelta(f, variabile)
    ordine = max(1, min(10, int(ordine or 1)))

    risultato = sp.diff(f, x, ordine)
    semplice = sp.simplify(risultato)

    righe = [f"Derivata di {scrivi(f)} rispetto a {x}"
             + (f", ordine {ordine}" if ordine > 1 else "") + ":",
             f"   {scrivi(semplice)}"]
    if semplice != risultato:
        righe.append(f"   (in forma non semplificata: {scrivi(risultato)})")

    if ordine == 1:
        passi = _quoziente(f, x) or regola_derivata(f, x)
        if passi:
            righe.append("")
            righe.append("Perché:")
            righe += [f"  {p}" for p in passi]
    return righe


def integra(testo: str, variabile: str = "",
            da: str = "", a: str = "") -> list[str]:
    f = leggi(testo)
    x = _variabile_scelta(f, variabile)

    if da and a:
        estremo_a, estremo_b = leggi(da), leggi(a)
        valore = sp.integrate(f, (x, estremo_a, estremo_b))
        righe = [f"Integrale di {scrivi(f)} da {scrivi(estremo_a)} "
                 f"a {scrivi(estremo_b)}:",
                 f"   {scrivi(valore)}"]
        decimale = _numero(valore)
        if decimale:
            righe.append(f"   ≈ {decimale}")
        return righe

    primitiva = sp.integrate(f, x)
    if primitiva.has(sp.Integral):
        return [f"L'integrale di {scrivi(f)} non ha una primitiva "
                "esprimibile con le funzioni elementari.",
                "Non è un limite mio: è un risultato noto. Con degli "
                "estremi si può comunque calcolare il valore numerico."]

    righe = [f"Integrale indefinito di {scrivi(f)} in d{x}:",
             f"   {scrivi(primitiva)} + c"]

    # La verifica: si deriva il risultato e si controlla che torni.
    controllo = sp.simplify(sp.diff(primitiva, x) - f)
    if controllo == 0:
        righe.append("")
        righe.append(f"Verificato: derivando {scrivi(primitiva)} si "
                     f"riottiene {scrivi(f)}. È questo il modo di "
                     "controllare un integrale, e vale anche per te.")
    else:
        righe.append("")
        righe.append("⚠ La verifica NON torna: derivando il risultato non "
                     f"si riottiene la funzione di partenza (resta "
                     f"{scrivi(controllo)}). Non fidarti di questo "
                     "risultato.")
    return righe


def limite(testo: str, variabile: str = "", verso: str = "0",
           direzione: str = "") -> list[str]:
    f = leggi(testo)
    x = _variabile_scelta(f, variabile)
    meta = leggi(verso) if verso else sp.Integer(0)

    lato = {"+": "+", "destra": "+", "-": "-", "sinistra": "-"}.get(
        (direzione or "").strip().lower(), "+-")

    valore = sp.limit(f, x, meta, lato)
    dove = scrivi(meta) + {"+": " da destra", "-": " da sinistra",
                           "+-": ""}[lato]
    righe = [f"Limite di {scrivi(f)} per {x} → {dove}:",
             f"   {scrivi(valore)}"]

    # Se sostituendo si ottiene una forma indeterminata, vale la pena dirlo:
    # e' il motivo per cui il limite non e' una sostituzione.
    try:
        sostituito = f.subs(x, meta)
        if sostituito.has(sp.nan, sp.zoo) or sostituito in (sp.nan, sp.zoo):
            righe.append("")
            righe.append("Sostituendo direttamente si ottiene una forma "
                         "indeterminata: per questo il limite va calcolato "
                         "e non si legge dal grafico né dalla sostituzione.")
    except Exception:
        pass

    if lato == "+-":
        destra = sp.limit(f, x, meta, "+")
        sinistra = sp.limit(f, x, meta, "-")
        if destra != sinistra:
            righe.append("")
            righe.append(f"Attenzione: da destra fa {scrivi(destra)}, da "
                         f"sinistra {scrivi(sinistra)}. Essendo diversi, "
                         "il limite non esiste.")
    return righe


def risolvi(testo: str, variabile: str = "") -> list[str]:
    # Chi chiede di "risolvere" una disequazione non deve sapere che per
    # il programma e' un'altra operazione.
    if spezza_disequazione(testo):
        return disequazione(testo, variabile)
    membri = spezza_equazione(testo)
    equazione: Any
    if membri:
        sinistra, destra = leggi(membri[0]), leggi(membri[1])
        # Senza valutarla: |x-1| = -2 diventerebbe subito False, e si
        # perderebbero i due membri da scrivere nella risposta.
        equazione = sp.Eq(sinistra, destra, evaluate=False)
        f = sinistra - destra
    else:
        f = leggi(testo)
        equazione = sp.Eq(f, 0, evaluate=False)

    x = _variabile_scelta(f, variabile)
    testa = f"{scrivi(equazione.lhs)} = {scrivi(equazione.rhs)}"
    if f.has(sp.Abs):
        # Con un valore assoluto sp.solve, su una x che per lui e'
        # complessa, si arrende (NotImplementedError): fino al 2026-09-24
        # nessuna equazione come |x^2-4x|-5=0 aveva il risultato verificato,
        # e nei compiti ognuna finiva con "da ricontrollare". A scuola si
        # risolvono nei reali, e li' solveset i casi li sa spezzare.
        reale = sp.Symbol(x.name, real=True)
        insieme = sp.solveset(f.subs(x, reale), reale, sp.S.Reals)
        punti = _reali(insieme)
        if punti is None:
            # Non un elenco di valori: un intervallo (|x| = x vale per x ≥ 0).
            parole, intervalli = insieme_leggibile(insieme, reale)
            return [f"Equazione: {testa}", f"Soluzione: {parole}", f"   A intervalli: {intervalli}"]
        f, x, soluzioni = f.subs(x, reale), reale, punti
    else:
        soluzioni = sp.solve(equazione, x, dict=False)
    if not isinstance(soluzioni, list):
        soluzioni = [soluzioni]

    if not soluzioni:
        return [f"L'equazione {testa} non ha soluzioni in {x}."]

    righe = [f"Soluzioni di {testa} in {x}:"]
    for s in soluzioni:
        riga = f"   {x} = {scrivi(s)}"
        decimale = _numero(s)
        if decimale:
            riga += f"   ≈ {decimale}"
        righe.append(riga)
    if all(s.is_real for s in soluzioni):
        # In una riga, come per le disequazioni: i compiti prendono da qui
        # il risultato esatto (compiti_libro cerca la riga "Soluzione: ").
        # Senza, per le equazioni il risultato del file era la ricopiatura
        # del modello, e lo svolgimento scritto leggendo il libro non si
        # poteva confrontare, quindi si buttava e si richiedeva.
        righe.append(f"Soluzione: {insieme_leggibile(sp.FiniteSet(*soluzioni), x)[0]}")

    # Verifica: si sostituisce ogni soluzione e si controlla che annulli.
    verificate = []
    for s in soluzioni:
        try:
            if sp.simplify(f.subs(x, s)) == 0:
                verificate.append(s)
        except Exception:
            pass
    righe.append("")
    if len(verificate) == len(soluzioni):
        righe.append("Verificate: sostituendole nell'equazione, tornano "
                     "tutte. È il controllo che conviene fare sempre.")
    else:
        mancanti = [scrivi(s) for s in soluzioni if s not in verificate]
        righe.append(f"⚠ Non tutte passano la verifica per sostituzione: "
                     f"{', '.join(mancanti)}. Potrebbero essere soluzioni "
                     "estranee introdotte dai passaggi.")

    # Il dominio conta: una soluzione che annulla un denominatore non vale.
    denominatori = [d for d in sp.denom(sp.together(f)).free_symbols]
    if denominatori:
        den = sp.denom(sp.together(f))
        escluse = sp.solve(sp.Eq(den, 0), x)
        if escluse:
            righe.append(f"Attenzione al dominio: {x} non può valere "
                         f"{', '.join(scrivi(e) for e in escluse)}, "
                         "perché annulla il denominatore.")
    return righe


def sistema(testo: str) -> list[str]:
    """Piu' equazioni separate da ';' o da una riga a capo."""
    pezzi = [p.strip() for p in re.split(r"[;\n]+", testo) if p.strip()]
    if len(pezzi) < 2:
        return risolvi(testo)
    if any(spezza_disequazione(p) for p in pezzi):
        return sistema_disequazioni(pezzi)

    equazioni: list[Any] = []
    for pezzo in pezzi:
        membri = spezza_equazione(pezzo)
        if membri:
            equazioni.append(sp.Eq(leggi(membri[0]), leggi(membri[1])))
        else:
            equazioni.append(sp.Eq(leggi(pezzo), 0))

    incognite = sorted({s for e in equazioni for s in e.free_symbols},
                       key=lambda s: s.name)
    soluzioni = sp.solve(equazioni, incognite, dict=True)

    righe = [f"Sistema di {len(equazioni)} equazioni in "
             f"{len(incognite)} incognite "
             f"({', '.join(s.name for s in incognite)}):"]
    for e in equazioni:
        righe.append(f"   {scrivi(e.lhs)} = {scrivi(e.rhs)}")
    righe.append("")

    if not soluzioni:
        righe.append("Il sistema non ha soluzioni: le equazioni si "
                     "contraddicono.")
        return righe
    if len(soluzioni) == 1 and not soluzioni[0]:
        righe.append("Il sistema è indeterminato: ha infinite soluzioni.")
        return righe

    for i, sol in enumerate(soluzioni, 1):
        capo = f"Soluzione {i}: " if len(soluzioni) > 1 else "Soluzione: "
        righe.append(capo + ",  ".join(
            f"{k} = {scrivi(v)}" for k, v in sol.items()))
    return righe


# ══════════════════════════════════════════════════════════════════════
#  Disequazioni
# ══════════════════════════════════════════════════════════════════════
# Mancavano del tutto, e sono meta' del programma di terza: "x^3-8<=0"
# veniva spezzata sull'uguale di "<=" e non si leggeva, "x^4-5x^2+4>0"
# faceva cadere il conto. Si risolvono come a scuola — tutto a primo
# membro, scomposizione, zeri, studio del segno — perche' e' quello il
# materiale che serve per spiegare, e il risultato si controlla provando
# un punto in ogni intervallo: se un punto dice il contrario
# dell'insieme trovato, lo si dice.

_RELAZIONI = {"<": "Lt", "<=": "Le", ">": "Gt", ">=": "Ge"}
_SEGNO_LEGGIBILE = {"<": "<", "<=": "≤", ">": ">", ">=": "≥"}


def _estremo(v: Any) -> str:
    if v == sp.oo:
        return "+∞"
    if v == -sp.oo:
        return "-∞"
    return scrivi(v)


def insieme_leggibile(insieme: Any, x: Any) -> tuple[str, str]:
    """(come si scrive con le disuguaglianze, come si scrive a intervalli)."""
    nome = x.name
    if insieme == sp.S.Reals:
        return f"per ogni {nome} reale", "ℝ"
    if insieme == sp.S.EmptySet:
        return "nessun valore: la disequazione è impossibile", "∅"
    pezzi = list(insieme.args) if isinstance(insieme, sp.Union) else [insieme]
    parole: list[str] = []
    intervalli: list[str] = []
    for p in pezzi:
        if isinstance(p, sp.Interval):
            a, b = p.start, p.end
            aperto_a, aperto_b = p.left_open or a == -sp.oo, p.right_open or b == sp.oo
            if a == -sp.oo and b == sp.oo:
                parole.append(f"per ogni {nome} reale")
            elif a == -sp.oo:
                parole.append(f"{nome} {'<' if aperto_b else '≤'} {scrivi(b)}")
            elif b == sp.oo:
                parole.append(f"{nome} {'>' if aperto_a else '≥'} {scrivi(a)}")
            elif a == b:
                parole.append(f"{nome} = {scrivi(a)}")
            else:
                parole.append(f"{scrivi(a)} {'<' if aperto_a else '≤'} {nome} "
                              f"{'<' if aperto_b else '≤'} {scrivi(b)}")
            intervalli.append(f"{'(' if aperto_a else '['}{_estremo(a)}, {_estremo(b)}{')' if aperto_b else ']'}")
        elif isinstance(p, sp.FiniteSet):
            for v in sorted(p, key=lambda t: float(sp.N(t))):
                parole.append(f"{nome} = {scrivi(v)}")
                intervalli.append(f"{{{scrivi(v)}}}")
        else:
            parole.append(scrivi(p))
            intervalli.append(scrivi(p))
    return "  oppure  ".join(parole), " ∪ ".join(intervalli)


def _reali(insieme: Any) -> list[Any] | None:
    """I punti reali di un insieme finito, in ordine; None se non e' finito."""
    if isinstance(insieme, sp.FiniteSet):
        try:
            return sorted((v for v in insieme if v.is_real), key=lambda t: float(sp.N(t)))
        except TypeError:
            return None
    if insieme == sp.S.EmptySet:
        return []
    return None


def _punti_di_prova(critici: list[Any]) -> list[Any]:
    """Un punto dentro ogni intervallo fra i punti critici, e oltre gli estremi."""
    if not critici:
        return [sp.Integer(0)]
    punti = [sp.floor(critici[0]) - 1]
    for a, b in zip(critici, critici[1:], strict=False):
        punti.append((a + b) / 2)
    punti.append(sp.ceiling(critici[-1]) + 1)
    return punti


def _vera_in(segno: str, f: Any, x: Any, punto: Any) -> bool | None:
    """La disequazione in quel punto: vera, falsa, o None se li' non esiste.

    Il confronto si ricostruisce dal segno e non dalla relazione: SymPy
    valuta subito "x^2+1 > 0" a Vero, e da un Vero non si risale piu' a
    un confronto da applicare ai numeri (la verifica falliva su una
    disequazione giusta).
    """
    try:
        valore = sp.simplify(f.subs(x, punto))
        if valore.has(sp.zoo, sp.nan, sp.oo, -sp.oo) or not valore.is_real:
            return None
        esito = getattr(sp, _RELAZIONI[segno])(valore, 0)
        return bool(esito) if esito in (sp.true, sp.false) else None
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _risolvi_una(sinistra: str, segno: str, destra: str, variabile: str) -> tuple[Any, Any, list[str]]:
    """(insieme delle soluzioni, variabile, righe della spiegazione)."""
    a, b = leggi(sinistra), leggi(destra)
    f = sp.together(sp.expand(a - b))
    libere = _variabili(f)
    if len(libere) > 1 and not variabile:
        raise ErroreMatematica(
            f"Nella disequazione ci sono più lettere ({', '.join(s.name for s in libere)}): "
            "dimmi qual è l'incognita, le altre le tratto come parametri solo se me lo dici.")
    x_libera = _variabile_scelta(f, variabile)
    # Le disequazioni vivono nei reali: con una variabile generica SymPy
    # la considera complessa e rifiuta di ordinare i valori.
    x = sp.Symbol(x_libera.name, real=True)
    f = f.subs(x_libera, x)
    relazione = getattr(sp, _RELAZIONI[segno])(f, 0)
    if relazione == sp.true:
        insieme = sp.S.Reals
    elif relazione == sp.false:
        insieme = sp.S.EmptySet
    else:
        insieme = sp.solve_univariate_inequality(relazione, x, relational=False, domain=sp.S.Reals)

    righe = [f"Disequazione: {scrivi(a)} {_SEGNO_LEGGIBILE[segno]} {scrivi(b)}"]
    if not (b == 0 and sp.simplify(a - f.subs(x, x_libera)) == 0):
        righe.append(f"   Porto tutto a primo membro: {scrivi(f)} {_SEGNO_LEGGIBILE[segno]} 0")
    numeratore, denominatore = sp.fraction(sp.factor(f))
    if sp.factor(f) != f:
        righe.append(f"   Scompongo: {scrivi(sp.factor(f))} {_SEGNO_LEGGIBILE[segno]} 0")

    zeri = _reali(sp.solveset(numeratore, x, sp.S.Reals))
    esclusi = _reali(sp.solveset(denominatore, x, sp.S.Reals)) if denominatore != 1 else []
    if zeri is not None and esclusi is not None:
        if zeri:
            righe.append(f"   Il numeratore si annulla in: {', '.join(scrivi(z) for z in zeri)}")
        if esclusi:
            righe.append(f"   Il denominatore si annulla in: {', '.join(scrivi(z) for z in esclusi)} "
                         "(valori esclusi: lì la frazione non esiste)")
        critici = sorted(set(zeri) | set(esclusi), key=lambda t: float(sp.N(t)))
        prove = _punti_di_prova(critici)
        righe.append("   Studio del segno di " + scrivi(f) + ":")
        confini = [-sp.oo, *critici, sp.oo]
        for i, punto in enumerate(prove):
            valore = f.subs(x, punto)
            segno_qui = "+" if sp.N(valore) > 0 else "−"
            righe.append(f"      fra {_estremo(confini[i])} e {_estremo(confini[i + 1])}: {segno_qui}")
    else:
        critici, prove = [], []

    parole, intervalli = insieme_leggibile(insieme, x)
    righe.append("")
    righe.append(f"Soluzione: {parole}")
    righe.append(f"   A intervalli: {intervalli}")

    # La verifica: in ogni intervallo, e su ogni punto critico, la
    # disequazione deve essere vera esattamente dove l'insieme dice.
    if prove or critici:
        discordi = []
        for punto in [*prove, *critici]:
            vera = _vera_in(segno, f, x, punto)
            dentro = bool(insieme.contains(punto) == sp.true)
            if (vera is None and dentro) or (vera is not None and vera != dentro):
                discordi.append(scrivi(punto))
        if discordi:
            righe.append(f"⚠ La verifica non torna nei punti {', '.join(discordi)}: "
                         "non fidarti di questo risultato.")
        else:
            provati = len(prove) + len(critici)
            righe.append(f"Verificata: ho provato {provati} valor{'e' if provati == 1 else 'i'}, uno dentro "
                         "ogni intervallo e ogni punto critico, e la disequazione è vera "
                         "esattamente dove dice la soluzione.")
    return insieme, x, righe


def _insieme_esercizio(testo: str) -> tuple[Any, Any]:
    """(insieme delle soluzioni reali, variabile) di un'equazione o disequazione."""
    parti = spezza_disequazione(testo)
    if parti:
        insiemi = [_risolvi_una(*p, "")[:2] for p in parti]
        x = insiemi[0][1]
        totale: Any = sp.S.Reals
        for insieme, _ in insiemi:
            totale = totale.intersect(insieme)
        return totale, x
    membri = spezza_equazione(testo)
    if not membri:
        raise ErroreMatematica("né equazione né disequazione")
    f = leggi(membri[0]) - leggi(membri[1])
    libera = _variabile_scelta(f, "")
    x = sp.Symbol(libera.name, real=True)
    return sp.solveset(f.subs(libera, x), x, sp.S.Reals), x


def _insieme_risposta(risposta: str, x: Any) -> Any:
    """La soluzione scritta come la scrive un libro, in insieme.

    "x ≤ -3 ∨ 0 ≤ x ≤ 3", "x < 3 ∧ x ≠ 0", "impossibile", "∀x ∈ ℝ",
    "x = 2 ∨ x = 3". Solleva ErroreMatematica se non si capisce.
    """
    t = (risposta or "").strip().strip("[]").strip()
    basso = t.lower()
    if not t:
        raise ErroreMatematica("risposta vuota")
    if "impossibil" in basso or basso in ("∅", "nessuna soluzione"):
        return sp.S.EmptySet
    if "∀" in t or "per ogni" in basso or basso in ("ℝ", "r", "sempre verificata"):
        return sp.S.Reals
    totale: Any = sp.S.EmptySet
    for alternativa in re.split(r"∨|\bor\b|\boppure\b|;", t):
        pezzo_insieme: Any = sp.S.Reals
        for condizione in re.split(r"∧|\band\b|\be\b|,", alternativa):
            c = condizione.strip()
            if not c:
                continue
            if "≠" in c or "!=" in c:
                sinistra, destra = re.split(r"≠|!=", c, maxsplit=1)
                valore = leggi(destra) if sinistra.strip() == x.name else leggi(sinistra)
                pezzo_insieme = pezzo_insieme - sp.FiniteSet(valore)
                continue
            parti = spezza_disequazione(c)
            if parti:
                for sinistra, segno, destra in parti:
                    relazione = getattr(sp, _RELAZIONI[segno])(leggi(sinistra).subs(sp.Symbol(x.name), x),
                                                               leggi(destra).subs(sp.Symbol(x.name), x))
                    pezzo_insieme = pezzo_insieme.intersect(
                        sp.solve_univariate_inequality(relazione, x, relational=False, domain=sp.S.Reals)
                        if relazione not in (sp.true, sp.false)
                        else (sp.S.Reals if relazione == sp.true else sp.S.EmptySet))
                continue
            membri = spezza_equazione(c)
            if membri and membri[0].strip() == x.name:
                pezzo_insieme = pezzo_insieme.intersect(sp.FiniteSet(leggi(membri[1])))
                continue
            raise ErroreMatematica(f"non capisco «{c}»")
        totale = totale.union(pezzo_insieme)
    return totale


def confronta_soluzione(esercizio: str, risposta: str) -> bool | None:
    """La risposta (per esempio quella stampata sul libro) e' la soluzione?

    Vero o falso se si riesce a confrontare, None se l'esercizio o la
    risposta non si capiscono: in quel caso non si dice niente, invece di
    dire una cosa sbagliata.
    """
    if not _SYMPY:
        return None
    try:
        giusto, x = _insieme_esercizio(esercizio)
        detto = _insieme_risposta(risposta, x)
        differenza = sp.Union(sp.Complement(giusto, detto), sp.Complement(detto, giusto))
        return bool(sp.simplify(differenza) == sp.S.EmptySet)
    except (ErroreMatematica, TypeError, ValueError, NotImplementedError, AttributeError):
        return None


def disequazione(testo: str, variabile: str = "") -> list[str]:
    """Una disequazione, o una doppia ("-1 < 2x+1 <= 5")."""
    parti = spezza_disequazione(testo)
    if not parti:
        raise ErroreMatematica(
            "Non trovo un segno di disuguaglianza (<, >, ≤, ≥) in "
            f"«{testo}». Per le equazioni usa 'risolvi'.")
    if len(parti) == 1:
        _, _, righe = _risolvi_una(*parti[0], variabile)
        return righe
    return sistema_disequazioni([f"{s} {g} {d}" for s, g, d in parti], variabile)


def sistema_disequazioni(pezzi: list[str], variabile: str = "") -> list[str]:
    """Piu' disequazioni vere insieme: l'intersezione delle soluzioni."""
    righe = [f"Sistema di {len(pezzi)} disequazioni: le soluzioni sono i valori "
             "che le rendono vere tutte insieme."]
    totale: Any = sp.S.Reals
    x: Any = None
    for i, pezzo in enumerate(pezzi, 1):
        parti = spezza_disequazione(pezzo)
        if not parti or len(parti) != 1:
            raise ErroreMatematica(f"«{pezzo}» non è una disequazione semplice.")
        insieme, x_qui, sotto = _risolvi_una(*parti[0], variabile)
        if x is not None and x_qui.name != x.name:
            raise ErroreMatematica("Le disequazioni del sistema hanno incognite diverse.")
        x = x_qui
        totale = totale.intersect(insieme)
        righe.append("")
        righe.append(f"[{i}] " + sotto[0])
        righe.extend(sotto[1:])
    parole, intervalli = insieme_leggibile(totale, x)
    righe.append("")
    righe.append(f"Soluzione del sistema (intersezione): {parole}")
    righe.append(f"   A intervalli: {intervalli}")
    return righe


def semplifica(testo: str, come: str = "semplifica") -> list[str]:
    f = leggi(testo)
    come = (come or "semplifica").strip().lower()
    operazioni = {
        "semplifica": (sp.simplify, "semplificata"),
        "fattorizza": (sp.factor, "fattorizzata"),
        "espandi": (sp.expand, "sviluppata"),
        "raccogli": (sp.together, "raccolta a denominatore comune"),
        "separa": (sp.apart, "separata in fratti semplici"),
        "cancella": (sp.cancel, "ridotta ai minimi termini"),
        "trigonometria": (sp.trigsimp, "semplificata con le formule trigonometriche"),
    }
    funzione, etichetta = operazioni.get(come, (sp.simplify, "semplificata"))
    try:
        risultato = funzione(f)
    except Exception as e:
        raise ErroreMatematica(
            f"Non riesco a {come}re {scrivi(f)}: {type(e).__name__}.") from e

    righe = [f"{scrivi(f)}", f"   {etichetta}:  {scrivi(risultato)}"]
    if sp.simplify(risultato - f) == 0:
        righe.append("")
        righe.append("Le due scritture sono la stessa espressione: "
                     "verificato che la differenza è zero.")
    return righe


def serie(testo: str, variabile: str = "", intorno: str = "0",
          ordine: int = 5) -> list[str]:
    f = leggi(testo)
    x = _variabile_scelta(f, variabile)
    punto: Any = leggi(intorno) if intorno else sp.Integer(0)
    ordine = max(1, min(15, int(ordine or 5)))
    sviluppo = sp.series(f, x, punto, ordine).removeO()
    return [f"Sviluppo in serie di {scrivi(f)} intorno a {x} = "
            f"{scrivi(punto)}, fino all'ordine {ordine}:",
            f"   {scrivi(sviluppo)}",
            "",
            "I termini successivi sono trascurabili vicino al punto: è "
            "questo che rende utile lo sviluppo."]


def leggi_matrice(testo: str) -> Any:
    """[[1,2],[3,4]] → sp.Matrix, ogni elemento passato dal lettore."""
    grezzo = (testo or "").strip()
    if not re.fullmatch(r"[\s\[\]\d,.+\-*/()a-zA-Z^]*", grezzo):
        raise ErroreMatematica("La matrice si scrive così: [[1,2],[3,4]].")
    try:
        # Si legge come lista di liste, ogni elemento passato dal lettore.
        righe_testo = re.findall(r"\[([^\[\]]+)\]", grezzo)
        dati = [[leggi(c, sistemare=True) for c in re.split(r"[,;]", r)]
                for r in righe_testo]
        return sp.Matrix(dati)
    except ErroreMatematica:
        raise
    except Exception as e:
        raise ErroreMatematica(
            "Non riesco a leggere la matrice. Si scrive [[1,2],[3,4]].") from e


def matrice(testo: str, operazione: str = "determinante") -> list[str]:
    """Matrici scritte come [[1,2],[3,4]]."""
    M = leggi_matrice(testo)

    op = (operazione or "determinante").strip().lower()
    testa = [f"Matrice {M.rows}×{M.cols}:", f"   {M.tolist()}", ""]

    if op in ("determinante", "det"):
        d = M.det()
        out = [f"Determinante: {scrivi(d)}"]
        if d == 0:
            out.append("Vale zero: la matrice è singolare, quindi non è "
                       "invertibile e le sue righe sono dipendenti.")
        return testa + out
    if op in ("inversa", "inverti"):
        if M.det() == 0:
            return testa + ["Non è invertibile: il determinante è zero."]
        inv = M.inv()
        controllo = sp.simplify(M * inv - sp.eye(M.rows))
        out = [f"Inversa: {inv.tolist()}"]
        if controllo == sp.zeros(M.rows, M.cols):
            out.append("Verificato: moltiplicata per la matrice di partenza "
                       "dà l'identità.")
        return testa + out
    if op in ("autovalori", "eigen"):
        av: Any = M.eigenvals()
        return testa + ["Autovalori (con molteplicità):"] + [
            f"   {scrivi(k)}  ×{v}" for k, v in av.items()]
    if op in ("rango", "rank"):
        r = M.rank()
        return testa + [f"Rango: {r}",
                        f"Su {min(M.rows, M.cols)} possibili: "
                        + ("massimo." if r == min(M.rows, M.cols)
                           else "non massimo, quindi ci sono righe dipendenti.")]
    if op in ("trasposta",):
        return testa + [f"Trasposta: {M.T.tolist()}"]
    return testa + [f"Non conosco l'operazione «{operazione}» sulle matrici. "
                    "So fare: determinante, inversa, autovalori, rango, "
                    "trasposta."]


def leggi_edo(testo: str, funzione: str = "y", variabile: str = "x") -> tuple[Any, Any, Any]:
    """"y'' + 3*y' + 2*y = 0" → (sp.Eq, la funzione y, la variabile x)."""
    x = simbolo(variabile)
    f = sp.Function(funzione)
    testo_pronto = pulisci(testo)
    # y'' e y' si scrivono cosi' sul quaderno; SymPy vuole le Derivative.
    testo_pronto = re.sub(rf"\b{funzione}''", f"Derivative({funzione}(x), x, 2)",
                          testo_pronto)
    testo_pronto = re.sub(rf"\b{funzione}'", f"Derivative({funzione}(x), x)",
                          testo_pronto)
    testo_pronto = re.sub(rf"\b{funzione}\b(?!\()", f"{funzione}(x)",
                          testo_pronto)

    eq: Any
    vocab = _vocabolario()
    vocab[funzione] = f
    vocab["Derivative"] = sp.Derivative
    vocab[variabile] = x
    membri = spezza_equazione(testo_pronto)
    if membri:
        eq = sp.Eq(
            parse_expr(membri[0], local_dict=vocab, global_dict={}),
            parse_expr(membri[1], local_dict=vocab, global_dict={}))
    else:
        eq = sp.Eq(parse_expr(testo_pronto, local_dict=vocab,
                              global_dict={}), 0)
    return eq, f, x


def equazione_differenziale(testo: str, funzione: str = "y",
                            variabile: str = "x") -> list[str]:
    eq: Any
    soluzione: Any
    try:
        eq, f, x = leggi_edo(testo, funzione, variabile)
        soluzione = sp.dsolve(eq, f(x))
    except ErroreMatematica:
        raise
    except Exception as e:
        raise ErroreMatematica(
            f"Non riesco a risolvere questa equazione differenziale: "
            f"{type(e).__name__}. Scrivila come «y'' + 3*y' + 2*y = 0».") from e

    return [f"Equazione differenziale: {scrivi(eq.lhs)} = {scrivi(eq.rhs)}",
            f"   {scrivi(soluzione.lhs)} = {scrivi(soluzione.rhs)}",
            "",
            "Le costanti C1, C2… si determinano con le condizioni iniziali, "
            "se il problema ne dà."]


def calcola(testo: str) -> list[str]:
    f = leggi(testo)
    esatto = sp.simplify(f)
    righe = [f"{scrivi(f)} = {scrivi(esatto)}"]
    decimale = _numero(esatto, 10)
    if decimale:
        righe.append(f"   ≈ {decimale}")
    if esatto.free_symbols:
        righe.append("")
        righe.append("Restano delle lettere: è un'espressione, non un "
                     "numero. Se volevi un valore, dimmi quanto valgono.")
    return righe


def verifica(testo: str, atteso: str, variabile: str = "") -> list[str]:
    """«Il mio risultato è giusto?» — la domanda piu' utile che ci sia."""
    a = leggi(testo)
    b = leggi(atteso)
    differenza = sp.simplify(a - b)
    if differenza == 0:
        return [f"Sì: {scrivi(a)} e {scrivi(b)} sono la stessa cosa.",
                "La differenza fra le due è esattamente zero."]
    righe = [f"No: {scrivi(a)} e {scrivi(b)} non coincidono.",
             f"   La differenza vale {scrivi(differenza)}."]
    libere = _variabili(differenza)
    if libere:
        prova = {s: sp.Integer(2) for s in libere}
        try:
            righe.append(
                f"   Per esempio con {', '.join(f'{k}=2' for k in prova)}: "
                f"{scrivi(sp.N(a.subs(prova)))} contro "
                f"{scrivi(sp.N(b.subs(prova)))}.")
        except Exception:
            pass
    return righe


def is_primo(n: int) -> bool:
    """Restituisce True se il numero è primo, False altrimenti."""
    if n <= 1:
        return False
    if n <= 3:
        return True
    if n % 2 == 0 or n % 3 == 0:
        return False
    i = 5
    while i * i <= n:
        if n % i == 0 or n % (i + 2) == 0:
            return False
        i += 6
    return True


# ══════════════════════════════════════════════════════════════════════
#  Punto d'ingresso
# ══════════════════════════════════════════════════════════════════════

_AZIONI = {
    "calcola": "calcola", "valuta": "calcola", "risultato": "calcola",
    "deriva": "deriva", "derivata": "deriva",
    "integra": "integra", "integrale": "integra", "primitiva": "integra",
    "limite": "limite",
    "risolvi": "risolvi", "equazione": "risolvi", "soluzioni": "risolvi",
    "disequazione": "disequazione", "disequazioni": "disequazione",
    "sistema": "sistema",
    "semplifica": "semplifica", "fattorizza": "semplifica",
    "espandi": "semplifica", "raccogli": "semplifica",
    "separa": "semplifica", "cancella": "semplifica",
    "trigonometria": "semplifica",
    "serie": "serie", "taylor": "serie", "sviluppo": "serie",
    "matrice": "matrice", "determinante": "matrice", "inversa": "matrice",
    "autovalori": "matrice", "rango": "matrice", "trasposta": "matrice",
    "differenziale": "differenziale", "edo": "differenziale",
    "verifica": "verifica", "controlla": "verifica",
}


def matematica(parameters: dict | None = None, response=None,
               player=None, session_memory=None) -> str:
    """Calcolo simbolico esatto, con verifica dove si puo'."""
    args = parameters or {}
    azione_detta = str(args.get("action", "") or "").strip().lower()
    azione = _AZIONI.get(azione_detta, "")
    espressione = str(args.get("expression", "") or "").strip()
    variabile = str(args.get("variable", "") or "").strip()
    da = str(args.get("from", "") or "").strip()
    a = str(args.get("to", "") or "").strip()
    atteso = str(args.get("expected", "") or "").strip()

    try:
        ordine = int(str(args.get("order", "") or "0") or 0)
    except ValueError:
        ordine = 0

    if player is not None:
        try:
            player.write_log(f"[matematica] {azione_detta} {espressione}"[:70])
        except Exception:
            pass

    if not _SYMPY:
        return ("Mi manca la libreria di calcolo simbolico. Si installa "
                "con: pip install sympy")
    if not azione:
        return (f"Non conosco l'operazione «{azione_detta}». So fare: "
                "calcola, deriva, integra, limite, risolvi, disequazione, sistema, "
                "semplifica, fattorizza, espandi, serie, matrice, "
                "differenziale, verifica.")

    try:
        if azione == "calcola":
            righe = calcola(espressione)
        elif azione == "deriva":
            righe = deriva(espressione, variabile, ordine or 1)
        elif azione == "integra":
            righe = integra(espressione, variabile, da, a)
        elif azione == "limite":
            righe = limite(espressione, variabile, da or "0", a)
        elif azione == "risolvi":
            righe = risolvi(espressione, variabile)
        elif azione == "disequazione":
            righe = disequazione(espressione, variabile)
        elif azione == "sistema":
            righe = sistema(espressione)
        elif azione == "semplifica":
            righe = semplifica(espressione, azione_detta)
        elif azione == "serie":
            righe = serie(espressione, variabile, da or "0", ordine or 5)
        elif azione == "matrice":
            operazione = (azione_detta if azione_detta != "matrice"
                          else (variabile or "determinante"))
            righe = matrice(espressione, operazione)
        elif azione == "differenziale":
            righe = equazione_differenziale(espressione, variabile or "y")
        elif azione == "verifica":
            if not atteso:
                return ("Per verificare mi serve anche il risultato che "
                        "vuoi controllare: passalo in 'expected'.")
            righe = verifica(espressione, atteso, variabile)
        else:                                            # pragma: no cover
            return f"Operazione «{azione}» non gestita."
    except ErroreMatematica as e:
        return str(e)
    except (RecursionError, MemoryError):
        return ("Il conto è diventato troppo grosso per essere finito. "
                "Prova a spezzare l'esercizio in pezzi più piccoli.")
    except Exception as e:
        return (f"Il conto non è riuscito: {type(e).__name__}. "
                "Controlla come è scritta l'espressione — spesso è una "
                "parentesi che manca.")

    return "\n".join(righe)
