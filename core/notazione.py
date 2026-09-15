"""
core/notazione.py
------------------
Traduce la matematica come la si scrive a mano in quella che SymPy legge.

PERCHE' SERVE
Nessuno scrive `x**2 + sqrt(3)*sin(x)`. Sul quaderno c'e' `x² + √3·sen x`,
in un libro `x^2`, e da una scansione dello schermo puo' arrivare
qualunque cosa in mezzo. Se il traduttore non c'e', il programma risponde
"non capisco" a espressioni scritte benissimo, e la colpa sembra
dell'utente.

PERCHE' NON BASTA sympify()
sympify valuta la stringa come codice Python. Su un'espressione che arriva
da una scansione dello schermo — cioe' da un testo che nessuno ha
controllato — questo vuol dire eseguire quello che c'e' scritto. Qui la
lettura passa da parse_expr con un vocabolario chiuso: dentro ci sono i
simboli e le funzioni matematiche, e nient'altro. Quello che non e' in
elenco non esiste, e un'espressione che prova a nominarlo viene rifiutata
invece che eseguita.
"""

from __future__ import annotations

import re

# ── Quello che si scrive, e quello che SymPy capisce ──────────────────
# In ordine: prima i nomi lunghi, altrimenti "arcsen" verrebbe spezzato
# dalla regola di "sen".
_PAROLE: tuple[tuple[str, str], ...] = (
    # Funzioni con il nome italiano
    ("arcsen", "asin"), ("arccos", "acos"), ("arctg", "atan"),
    ("arctan", "atan"), ("arcsin", "asin"),
    ("settsenh", "asinh"), ("settcosh", "acosh"),
    ("senh", "sinh"), ("cosh", "cosh"), ("tgh", "tanh"),
    ("sen", "sin"), ("tg", "tan"), ("cotg", "cot"), ("ctg", "cot"),
    ("radq", "sqrt"), ("radice", "sqrt"), ("rad", "sqrt"),
    ("logaritmo", "log"), ("modulo", "Abs"), ("valoreassoluto", "Abs"),
    ("fattoriale", "factorial"),
    # Costanti
    ("pigreco", "pi"), ("infinito", "oo"), ("inf", "oo"),
)

# Simboli che si trovano nei testi e nelle scansioni.
_SIMBOLI: tuple[tuple[str, str], ...] = (
    ("²", "**2"), ("³", "**3"), ("⁴", "**4"), ("⁵", "**5"),
    ("½", "(1/2)"), ("¼", "(1/4)"), ("¾", "(3/4)"),
    ("√", "sqrt"), ("π", "pi"), ("∞", "oo"),
    ("·", "*"), ("×", "*"), ("÷", "/"), ("−", "-"), ("–", "-"),
    ("≤", "<="), ("≥", ">="), ("^", "**"),
    ("{", "("), ("}", ")"), ("[", "("), ("]", ")"),
    (",", "."),          # il separatore decimale italiano
)


def _virgole_solo_decimali(testo: str) -> str:
    """La virgola fra due cifre e' un decimale; altrove separa argomenti.

    "f(1,2)" puo' voler dire due cose. Fra cifre si assume il decimale,
    che in Italia e' quello che si scrive; la virgola che separa gli
    argomenti di una funzione resta com'e'.
    """
    return re.sub(r"(?<=\d),(?=\d)", ".", testo)


# 1e3, 2.5E-4: qui la "e" fa parte del numero, non e' una moltiplicazione.
_SCIENTIFICA = re.compile(r"\d+\.?\d*[eE][+-]?\d+")


def _prodotti_impliciti(testo: str) -> str:
    """`2x`, `3sen(x)`, `x y`, `2(x+1)` — il per che nessuno scrive."""
    # I numeri in notazione scientifica si mettono da parte: inserire un
    # per fra il 1 e la e di "1e3" lo trasformerebbe in 1·e3, cioe' in una
    # moltiplicazione per una variabile che non esiste.
    protetti: list[str] = []

    def metti_via(m: re.Match) -> str:
        protetti.append(m.group(0))
        return f"§{len(protetti) - 1}§"

    testo = _SCIENTIFICA.sub(metti_via, testo)

    # cifra seguita da lettera o parentesi:  2x -> 2*x,  2(x+1) -> 2*(x+1)
    testo = re.sub(r"(\d)\s*([A-Za-z(])", r"\1*\2", testo)
    # parentesi chiusa seguita da qualcosa:  (x+1)(x-1) -> (x+1)*(x-1)
    testo = re.sub(r"\)\s*([A-Za-z0-9(])", r")*\1", testo)
    # simbolo seguito da parentesi:  x(x+1) -> x*(x+1). Le funzioni note
    # restano tali: sin(x) non deve diventare s*i*n*(x).
    # Il commento qui sopra c'era, la riga no: "x(x+1)" dava NameError, e
    # "-2x(8x^2 - x^4 + 9) <= 0" — un esercizio vero del libro — non si
    # leggeva. Solo una lettera ISOLATA: quelle attaccate ad altre lettere
    # sono il nome di una funzione (sin, sqrt, log).
    testo = re.sub(r"(?<![A-Za-z_])([A-Za-z])\s*\(", r"\1*(", testo)

    for i, numero in enumerate(protetti):
        testo = testo.replace(f"§{i}§", numero)
    return testo


def _valore_assoluto(testo: str) -> str:
    """|x| e' come si scrive il modulo dappertutto tranne che in Python."""
    precedente = None
    while precedente != testo:
        precedente = testo
        testo = re.sub(r"\|([^|]+)\|", r"Abs(\1)", testo, count=1)
    return testo


def _numero_di_nepero(testo: str) -> str:
    """La `e` isolata e' il numero di Nepero, non una lettera.

    Nessuno scrive `exp(x)` sul quaderno: si scrive `e^x`. Letta come
    lettera, l'espressione resta formalmente valida — e' una potenza di
    una variabile chiamata e — quindi non da' errore: da' un risultato
    sbagliato senza dirlo, che e' il modo peggiore di sbagliare.

    Restano fuori: la `e` dentro una parola (`sen`, `exp`), e quella
    della notazione scientifica (`1e5`), dove non e' un numero a se'.
    """
    return re.sub(r"(?<![A-Za-z0-9_])e(?![A-Za-z0-9_])", "E", testo)


def pulisci(testo: str) -> str:
    """Da come si scrive a come SymPy legge. Solo trasformazioni di testo."""
    t = (testo or "").strip()
    if not t:
        return ""

    # Un'equazione "a = b" si porta nella forma "a - (b)", che e' quella
    # con cui si risolve. Chi vuole l'uguaglianza la ricostruisce.
    t = t.replace("==", "=")

    for a, b in _SIMBOLI:
        if a == ",":
            t = _virgole_solo_decimali(t)
            continue
        t = t.replace(a, b)

    # Le parole si sostituiscono solo se sono parole intere — ma il
    # confine giusto e' fra LETTERE, non fra caratteri di parola: in
    # "3sen(x)" fra il 3 e la s non c'e' \b, e "sen" restava intatto per
    # poi essere spezzato in s·e·n dal prodotto implicito.
    for a, b in _PAROLE:
        t = re.sub(rf"(?<![A-Za-z]){a}(?![A-Za-z])", b, t,
                   flags=re.IGNORECASE)

    t = _valore_assoluto(t)
    t = _numero_di_nepero(t)
    t = _prodotti_impliciti(t)
    return t.strip()


_SEGNI_DISUGUAGLIANZA = re.compile(r"<=|>=|<|>")


def spezza_disequazione(testo: str) -> list[tuple[str, str, str]] | None:
    """Le disuguaglianze scritte in `testo`, come (sinistra, segno, destra).

    Una sola ("x^2 > 4") da' un elemento; una doppia ("-1 < x <= 3") ne
    da' due, che vanno vere insieme. Nessun segno: None. Va guardata PRIMA
    di spezza_equazione: in "x^3-8<=0" c'e' un "=", e spezzata li'
    diventava l'equazione "x^3-8<" = "0", che non si legge.
    """
    t = (testo or "").replace("≤", "<=").replace("≥", ">=")
    t = t.replace("=<", "<=").replace("=>", ">=")
    segni = _SEGNI_DISUGUAGLIANZA.findall(t)
    if not segni or len(segni) > 2:
        return None
    membri = [m.strip() for m in _SEGNI_DISUGUAGLIANZA.split(t)]
    if any(not m for m in membri):
        return None
    if len(segni) == 2:
        # "a < x > b" non e' una doppia disuguaglianza, e' un errore.
        if (segni[0][0] == "<") != (segni[1][0] == "<"):
            return None
        return [(membri[0], segni[0], membri[1]), (membri[1], segni[1], membri[2])]
    return [(membri[0], segni[0], membri[1])]


def spezza_equazione(testo: str) -> tuple[str, str] | None:
    """Se c'e' un solo '=', restituisce i due membri."""
    if _SEGNI_DISUGUAGLIANZA.search(testo or ""):
        return None
    pezzi = testo.split("=")
    if len(pezzi) == 2 and pezzi[0].strip() and pezzi[1].strip():
        return pezzi[0].strip(), pezzi[1].strip()
    return None
