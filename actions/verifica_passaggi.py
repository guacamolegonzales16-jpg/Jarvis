"""
actions/verifica_passaggi.py
----------------------------
Ogni passaggio di uno svolgimento, controllato con SymPy.

PERCHE'
Fino al 2026-09-23 nei compiti era verificato solo il risultato finale: i
passaggi li scriveva il modello attorno al risultato esatto del
calcolatore, e nessuno li rileggeva. In un Word di prova c'era "somma −1"
dove era +1, sotto la spunta verde del risultato giusto. Chi ricopia un
compito ricopia anche quello.

COSA SI CONTROLLA
Il modello scrive ogni passaggio in due parti: la spiegazione, libera, e
l'espressione — il problema intero riscritto dopo quel passaggio, in una
notazione che il calcolatore legge. Qui si controlla che ogni espressione
dica la stessa cosa della precedente:
- equazioni, disequazioni (anche doppie), sistemi (condizioni con ';' o
  ∧, alternative con ∨ o "oppure"), soluzioni ("x < -2 ∨ x > 2",
  "impossibile"): lo stesso insieme di soluzioni reali;
- espressioni senza relazione: la differenza si semplifica a zero.
Il primo passaggio si confronta con il conto dell'esercizio (quello che il
calcolatore ha gia' risolto), l'ultimo con il risultato.

TRE ESITI, E NON DUE
- verificato: il calcolo dice che e' equivalente;
- non verificato: il calcolo dice che NON lo e' (un punto dove i due
  differiscono c'e', e si scrive quale);
- non verificabile: il calcolo non sa dirlo — una spiegazione senza
  formula, un parametro, una goniometrica con infinite soluzioni, o piu'
  di TETTO_S secondi. Non e' un errore, e non si spaccia per un sì.

PERCHE' IN UN PROCESSO A PARTE
Un conto di SymPy non si interrompe da dentro un thread: se una
semplificazione si pianta, tiene il GIL e con lui la voce di V.O.I.D. Qui
il confronto gira in un processo suo, con SymPy gia' caricato; a TETTO_S
secondi lo si uccide, il passaggio risulta non verificabile, e il processo
si riavvia al confronto dopo. Parte all'inizio dei compiti (`avvia()`),
cosi' il suo avvio si sovrappone alla lettura delle pagine.
"""

from __future__ import annotations

import atexit
import json
import os
import queue
import random
import re
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

VERIFICATO = "verificato"
NON_VERIFICATO = "non_verificato"
NON_VERIFICABILE = "non_verificabile"

UGUALI, DIVERSI, IGNOTO = "uguali", "diversi", "ignoto"
# Il passaggio dopo non e' il problema riscritto ma lo studio del segno di un
# suo fattore ("x-3 >= 0", "x-1 > 0"): un conto a parte.
PARZIALE = "parziale"

# Quanto puo' durare il confronto di un passaggio. Oltre, non si sa.
TETTO_S = 2.0
# Quanto si aspetta che il processo sia pronto (Python + SymPy).
AVVIO_S = 30.0

_RADICE = Path(__file__).resolve().parent.parent


class Ignoto(Exception):
    """Il confronto non si puo' fare: il motivo e' il messaggio."""


# ══════════════════════════════════════════════════════════════════════
#  Il confronto (gira nel processo a parte)
# ══════════════════════════════════════════════════════════════════════

_RELAZIONE = re.compile(r"[<>=≤≥≠∨∧;]|\boppure\b|impossibil|per ogni|nessun|∅|ℝ", re.IGNORECASE)


def e_relazione(testo: str) -> bool:
    """Un'equazione, una disequazione, un sistema o una soluzione (non un'espressione)."""
    return bool(_RELAZIONE.search(testo or ""))


def _pulito(testo: str) -> str:
    t = str(testo or "").strip().strip(".")
    t = t.replace("−", "-").replace("–", "-").replace("≠", "!=").replace("⋅", "*")
    # "S = ..." / "Soluzione: ..." davanti alla soluzione.
    t = re.sub(r"^\s*(?:S|soluzion[ei])\s*[:=]\s*", "", t, flags=re.IGNORECASE)
    return t


def _variabile(testi: list[str], chiesta: str) -> Any:
    """Il simbolo reale dell'incognita: quella detta, o l'unica lettera che c'e'."""
    import sympy as sp

    from actions.matematica import leggi

    if chiesta:
        return sp.Symbol(chiesta, real=True)
    nomi: set[str] = set()
    for t in testi:
        for pezzo in re.split(r"<=|>=|!=|[<>=;∨∧]|\boppure\b", _pulito(t)):
            if pezzo.strip() and not re.search(r"impossibil|per ogni|nessun|∅|ℝ", pezzo, re.IGNORECASE):
                try:
                    nomi |= {s.name for s in leggi(pezzo.replace("±", "+")).free_symbols}
                except Exception:
                    pass
    if len(nomi) > 1:
        preferita = next((n for n in ("x", "t", "y") if n in nomi), None)
        if preferita is None:
            raise Ignoto(f"ci sono più lettere ({', '.join(sorted(nomi))}): con i parametri non so confrontare")
        nomi = {preferita}
    return sp.Symbol(next(iter(nomi)) if nomi else "x", real=True)


def _espressione(testo: str, x: Any) -> Any:
    import sympy as sp

    from actions.matematica import leggi

    e = leggi(testo)
    altre = {s for s in e.free_symbols if s.name != x.name}
    if altre:
        raise Ignoto(f"compare {', '.join(sorted(s.name for s in altre))} oltre a {x.name}: è un parametro")
    return e.subs(sp.Symbol(x.name), x)


def _atomo(testo: str, x: Any) -> Any:
    """Una condizione sola: disequazione (anche doppia), equazione, x ≠ a."""
    import sympy as sp

    from actions.matematica import _RELAZIONI
    from core.notazione import spezza_disequazione, spezza_equazione

    t = testo.strip()
    if "!=" in t:
        sinistra, destra = t.split("!=", 1)
        zeri = sp.solveset(_espressione(sinistra, x) - _espressione(destra, x), x, sp.S.Reals)
        return sp.S.Reals - zeri
    parti = spezza_disequazione(t)
    if parti:
        insieme: Any = sp.S.Reals
        for sinistra, segno, destra in parti:
            f = sp.together(_espressione(sinistra, x) - _espressione(destra, x))
            relazione = getattr(sp, _RELAZIONI[segno])(f, 0)
            if relazione == sp.true:
                continue
            if relazione == sp.false:
                return sp.S.EmptySet
            insieme = insieme.intersect(sp.solve_univariate_inequality(
                relazione, x, relational=False, domain=sp.S.Reals))
        return insieme
    membri = spezza_equazione(t)
    if membri:
        return sp.solveset(_espressione(membri[0], x) - _espressione(membri[1], x), x, sp.S.Reals)
    raise Ignoto(f"«{t}» non è né un'equazione né una disequazione")


def insieme(testo: str, x: Any) -> Any:
    """Le soluzioni reali di una relazione scritta come nei passaggi e nei risultati."""
    import sympy as sp

    t = _pulito(testo)
    basso = t.lower()
    if not t:
        raise Ignoto("vuota")
    if "impossibil" in basso or "nessun" in basso or t in ("∅", "{}"):
        return sp.S.EmptySet
    if "per ogni" in basso or "∀" in t or t in ("ℝ", "R"):
        return sp.S.Reals
    # "x = ±2" sono due soluzioni.
    t = re.sub(r"([A-Za-z]\w*)\s*=\s*±\s*([^∨;∧]+)", r"\1 = \2 ∨ \1 = -(\2)", t)
    totale: Any = sp.S.EmptySet
    for alternativa in re.split(r"∨|\boppure\b|\bor\b|∪", t, flags=re.IGNORECASE):
        if not alternativa.strip():
            continue
        pezzo: Any = sp.S.Reals
        for condizione in re.split(r"∧|;|\band\b", alternativa):
            if condizione.strip():
                pezzo = pezzo.intersect(_atomo(condizione, x))
        totale = totale.union(pezzo)
    return totale


def _un_punto(differenza: Any) -> str:
    """Un punto dove due insiemi differiscono, per dirlo."""
    import sympy as sp

    try:
        for pezzo in (differenza.args if isinstance(differenza, sp.Union) else [differenza]):
            if isinstance(pezzo, sp.FiniteSet):
                return str(sorted(pezzo, key=lambda v: float(sp.N(v)))[0])
            if isinstance(pezzo, sp.Interval):
                a, b = cast(Any, pezzo.start), cast(Any, pezzo.end)
                if a == -sp.oo:
                    return str(sp.floor(b) - 1)
                if b == sp.oo:
                    return str(sp.ceiling(a) + 1)
                return str((a + b) / 2)
    except Exception:
        pass
    return ""


def _studio_del_segno(prima: str, dopo: str, x: Any) -> bool:
    """`dopo` e' lo studio del segno di fattori propri di `prima`?

    Nelle disequazioni il modello scrive spesso lo studio del segno come
    passaggio della catena ("x-3 >= 0 ; x+3 >= 0", poi "x-1 > 0") invece di
    segnarlo a parte, come gli si chiede: misurato il 2026-09-23 su Gemini
    vero, in due esercizi su tre. Quei passaggi sono giusti, ma non sono il
    problema riscritto, e confrontati come tali risultavano "non
    verificati" — su un compito corretto. Si riconoscono cosi': ogni
    condizione e' "fattore ≷ 0" (a destra proprio 0), e il fattore divide il
    numeratore o il denominatore di `prima` senza esserne tutto. Una
    soluzione come "x < -2" non passa (a destra c'e' -2), e nemmeno il verso
    girato male di "-2x > 4 → x > -2" (x+2 e' tutto -2x-4, non un fattore
    proprio): quelli restano errori.
    """
    import sympy as sp

    from core.notazione import spezza_disequazione, spezza_equazione

    base = spezza_disequazione(_pulito(prima))
    if not base or len(base) != 1 or re.search(r"[;∨∧]|\boppure\b", prima):
        return False
    f = sp.factor(sp.together(_espressione(base[0][0], x) - _espressione(base[0][2], x)))
    numeratore, denominatore = sp.fraction(f)
    tutto = sp.Poly(numeratore * denominatore, x)
    condizioni = [c for c in re.split(r"∨|∧|;|\boppure\b", _pulito(dopo)) if c.strip()]
    if not condizioni:
        return False
    for c in condizioni:
        parti = spezza_disequazione(c) or ([(m[0], "=", m[1])] if (m := spezza_equazione(c)) else None)
        if not parti or len(parti) != 1 or _espressione(parti[0][2], x) != 0:
            return False
        g = sp.Poly(_espressione(parti[0][0], x), x)
        if g.degree() < 1 or g.degree() >= tutto.degree():
            return False
        if not any(sp.Poly(p, x).rem(g).is_zero for p in (numeratore, denominatore) if sp.Poly(p, x).degree() >= 1):
            return False
    return True


def _confronta_insiemi(prima: str, dopo: str, variabile: str) -> tuple[str, str]:
    import sympy as sp

    x = _variabile([prima, dopo], variabile)
    a, b = insieme(prima, x), insieme(dopo, x)
    for s in (a, b):
        if isinstance(s, sp.ConditionSet):
            raise Ignoto("il calcolo non sa risolverla")
    differenza = sp.Union(sp.Complement(a, b), sp.Complement(b, a))
    vuota = differenza.is_empty
    if differenza == sp.S.EmptySet or vuota is True:
        return UGUALI, ""
    if vuota is False:
        # La retta divisa in intervalli ("x<-1/3 ∨ -1/3≤x<1 ∨ x≥1"): con piu'
        # valori assoluti il modello la scrive come passaggio della catena, e
        # confrontata col problema risultava "non verificata" su un compito
        # giusto (esercizio 410, Gemini vero, 2026-09-24). E' vera per ogni
        # x: un conto a parte, e il problema resta quello di prima.
        if b == sp.S.Reals and re.search(r"∨|\boppure\b", dopo) and re.search(r"[<>≤≥]", dopo):
            return PARZIALE, "è la divisione della retta in intervalli: un conto a parte, non il problema riscritto"
        try:
            if _studio_del_segno(prima, dopo, x):
                return PARZIALE, "è lo studio del segno di un fattore: un conto a parte, non il problema riscritto"
        except Exception:
            pass
        punto = _un_punto(differenza)
        dove = f" (per esempio {x.name} = {punto} è soluzione di uno solo dei due)" if punto else ""
        return DIVERSI, f"le soluzioni non sono le stesse{dove}"
    raise Ignoto("il calcolo non riesce a decidere se le soluzioni coincidono")


def _confronta_espressioni(prima: str, dopo: str, variabile: str) -> tuple[str, str]:
    import sympy as sp

    x = _variabile([prima, dopo], variabile)
    a, b = _espressione(prima, x), _espressione(dopo, x)
    d = a - b
    for prova in (lambda e: e, sp.expand, lambda e: sp.cancel(sp.together(e)), sp.simplify, sp.trigsimp):
        try:
            if prova(d) == 0:
                return UGUALI, ""
        except Exception:
            continue
    # Se la differenza non si annulla, si cerca un punto dove i due valgono
    # davvero cose diverse: solo allora e' un errore.
    caso = random.Random(7)
    # Prima numeri semplici, che si leggono nel documento ("per x = 2 il
    # primo vale 9"); poi qualcuno a caso, per non cadere proprio sui poli.
    semplici = [sp.Integer(2), sp.Integer(-1), sp.Integer(3), sp.Rational(1, 2)]
    for punto in semplici + [sp.Rational(caso.randint(-37, 43), 10) + sp.Rational(1, 7) for _ in range(4)]:
        try:
            va, vb = complex(sp.N(a.subs(x, punto))), complex(sp.N(b.subs(x, punto)))
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if any(v != v or abs(v) == float("inf") for v in (va, vb)):
            continue
        if abs(va - vb) > 1e-6 * max(1.0, abs(va), abs(vb)):
            return DIVERSI, f"per {x.name} = {sp.N(punto, 4)} il primo vale {sp.N(a.subs(x, punto), 4)}, " \
                            f"il secondo {sp.N(b.subs(x, punto), 4)}"
    raise Ignoto("coincidono nei punti provati, ma il calcolo non riesce a dimostrarlo")


def confronta(prima: str, dopo: str, variabile: str = "") -> tuple[str, str]:
    """(UGUALI | DIVERSI | IGNOTO, perché) fra due passaggi, o fra un passaggio e il risultato."""
    from actions.matematica import ErroreMatematica

    if not str(prima or "").strip() or not str(dopo or "").strip():
        return IGNOTO, "manca un'espressione"
    relazioni = e_relazione(prima), e_relazione(dopo)
    try:
        if relazioni[0] != relazioni[1]:
            raise Ignoto("un'espressione e un'equazione non si confrontano")
        if relazioni[0]:
            return _confronta_insiemi(prima, dopo, variabile)
        return _confronta_espressioni(prima, dopo, variabile)
    except Ignoto as e:
        return IGNOTO, str(e)
    except ErroreMatematica as e:
        return IGNOTO, f"non si legge: {str(e)[:120]}"
    except Exception as e:
        return IGNOTO, f"il calcolo si è fermato ({type(e).__name__})"


def servi(gestisci: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
    """Il ciclo di un processo a parte: una richiesta JSON per riga, una risposta per riga.

    Chi chiama ha gia' importato quello che serve (SymPy): "pronto" si dice
    dopo, cosi' il tetto di tempo delle richieste non conta l'avvio. Lo usa
    anche actions/verifica_simulata/lavoratore.py, con un'altra `gestisci`.
    """
    sys.stdin.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    print(json.dumps({"pronto": True}), flush=True)
    for riga in sys.stdin:
        r: dict[str, Any] = {}
        try:
            r = json.loads(riga)
            risposta = gestisci(r)
        except Exception as e:  # noqa: BLE001 — il processo non deve morire per una richiesta
            risposta = {"errore": f"{type(e).__name__}"}
        print(json.dumps({**risposta, "id": r.get("id") if isinstance(r, dict) else None}, ensure_ascii=False),
              flush=True)


def _lavoratore() -> None:
    """Il processo a parte dei passaggi."""
    import sympy  # noqa: F401 — si paga qui, una volta, prima di dirsi pronti

    import actions.matematica  # noqa: F401

    def gestisci(r: dict[str, Any]) -> dict[str, Any]:
        esito, perche = confronta(r.get("prima", ""), r.get("dopo", ""), r.get("var", ""))
        return {"esito": esito, "perche": perche}

    servi(gestisci)


# ══════════════════════════════════════════════════════════════════════
#  Il processo, visto da V.O.I.D.
# ══════════════════════════════════════════════════════════════════════

class Verificatore:
    """Il processo a parte che confronta i passaggi, con il tetto di tempo.

    `modulo` e' il modulo che fa da lavoratore (`python -m modulo
    --lavoratore`): quello dei passaggi, o un altro che parla lo stesso
    protocollo (servi()). `richiedi` manda una richiesta qualunque.
    """

    def __init__(self, tetto_s: float = TETTO_S, modulo: str = "actions.verifica_passaggi") -> None:
        self.tetto_s = tetto_s
        self.modulo = modulo
        self._lucchetto = threading.Lock()
        self._processo: subprocess.Popen[str] | None = None
        self._risposte: queue.Queue[dict[str, Any]] = queue.Queue()
        self._pronto = threading.Event()
        self._conta = 0
        self.riavvii = 0

    def avvia(self) -> None:
        """Fa partire il processo, senza aspettarlo."""
        with self._lucchetto:
            self._avvia()

    def _avvia(self) -> None:
        if self._processo is not None and self._processo.poll() is None:
            return
        self._pronto.clear()
        self._risposte = queue.Queue()
        risposte = self._risposte
        self._processo = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", self.modulo, "--lavoratore"],
            cwd=str(_RADICE), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        uscita = self._processo.stdout
        pronto = self._pronto

        def leggi() -> None:
            for riga in uscita or ():
                try:
                    dati = json.loads(riga)
                except ValueError:
                    continue
                if dati.get("pronto"):
                    pronto.set()
                else:
                    risposte.put(dati)

        threading.Thread(target=leggi, name="verifica-passaggi", daemon=True).start()

    def _ferma(self) -> None:
        if self._processo is not None:
            try:
                self._processo.kill()
                self._processo.wait(timeout=2)
            except Exception:
                pass
        self._processo = None

    def richiedi(self, richiesta: dict[str, Any], tetto_s: float | None = None) -> tuple[dict[str, Any] | None, str]:
        """(risposta, "") o (None, perché no): una richiesta al processo a parte, con il tetto di tempo."""
        tetto = self.tetto_s if tetto_s is None else tetto_s
        with self._lucchetto:
            try:
                self._avvia()
            except OSError as e:
                return None, f"verifica non disponibile ({e})"
            if not self._pronto.wait(AVVIO_S):
                self._ferma()
                return None, "il calcolatore dei passaggi non è partito"
            self._conta += 1
            try:
                assert self._processo is not None and self._processo.stdin is not None
                self._processo.stdin.write(json.dumps({**richiesta, "id": self._conta}, ensure_ascii=False) + "\n")
                self._processo.stdin.flush()
            except (OSError, AssertionError):
                self._ferma()
                return None, "il calcolatore dei passaggi si è fermato"
            while True:
                try:
                    r = self._risposte.get(timeout=tetto)
                except queue.Empty:
                    # Un conto che non finisce: si uccide il processo, il
                    # passaggio resta non verificabile, e il prossimo
                    # confronto ne fa partire uno nuovo.
                    self._ferma()
                    self.riavvii += 1
                    return None, f"il calcolo ci mette più di {tetto:g} secondi"
                if r.get("id") == self._conta:
                    return r, ""

    def confronta(self, prima: str, dopo: str, variabile: str = "") -> tuple[str, str]:
        """Come confronta(), ma nel processo a parte e con il tetto di tempo."""
        r, perche = self.richiedi({"prima": prima, "dopo": dopo, "var": variabile})
        if r is None:
            return IGNOTO, perche
        return str(r.get("esito") or IGNOTO), str(r.get("perche") or "")

    def chiudi(self) -> None:
        with self._lucchetto:
            self._ferma()


# ══════════════════════════════════════════════════════════════════════
#  Uno svolgimento intero
# ══════════════════════════════════════════════════════════════════════

@dataclass
class Passo:
    """Un passaggio: la spiegazione (libera) e l'espressione (che si controlla)."""

    spiegazione: str = ""
    espressione: str = ""
    punto: str = ""              # "a", "b"... negli esercizi a piu' punti
    a_parte: bool = False        # un conto a parte (gli zeri di un fattore), non il problema intero
    stato: str = ""              # VERIFICATO, NON_VERIFICATO, NON_VERIFICABILE
    perche: str = ""


def punto_di(grezzo: Any) -> str:
    """"a)", "Punto A", "b." → "a", "b": per accoppiare passaggi, conti e risultati."""
    return re.sub(r"[^a-z0-9]", "", str(grezzo or "").lower().replace("punto", ""))


def passi_da(grezzi: Any) -> list[Passo]:
    """I passaggi come li manda il modello: oggetti, o semplici frasi.

    Una frase diventa un passaggio senza espressione, cioe' non verificabile:
    succede con le risposte di Claude, che non ha lo schema, e con gli
    esercizi di teoria.
    """
    fuori: list[Passo] = []
    for g in grezzi if isinstance(grezzi, list) else []:
        if isinstance(g, dict):
            spiegazione = str(g.get("spiegazione") or "").strip()
            espressione = str(g.get("espressione") or "").strip()
            if spiegazione or espressione:
                fuori.append(Passo(spiegazione, espressione, punto_di(g.get("punto")), bool(g.get("a_parte"))))
        elif str(g or "").strip():
            fuori.append(Passo(str(g).strip()))
    return fuori


@dataclass
class Controllo:
    """Com'e' andata la verifica di uno svolgimento."""

    difetti: list[str] = field(default_factory=list)    # da dire al modello, se si richiede
    coerente: bool | None = None                         # l'ultimo passaggio arriva al risultato?
    incoerenza: str = ""


Confronto = Callable[[str, str, str], tuple[str, str]]


def _per_punto(valori: dict[str, str], punto: str) -> str:
    if punto in valori:
        return valori[punto]
    if "" in valori:
        return valori[""]
    # Un punto solo da una parte e niente dall'altra: sono la stessa cosa.
    return next(iter(valori.values())) if len(valori) == 1 else ""


def verifica_svolgimento(passi: list[Passo], partenze: dict[str, str], risultati: dict[str, str],
                         confronta_con: Confronto) -> Controllo:
    """Segna ogni passaggio (stato, perche) e dice cosa non torna.

    Ogni espressione si confronta con l'ultima forma BUONA del problema: il
    testo dell'esercizio (`partenze`, per punto) o l'ultimo passaggio
    verificato. Cosi' un passaggio sbagliato non trascina con se' quelli
    dopo: chi continua dall'errore resta non verificato, chi si riallinea
    torna verificato. I conti a parte (`a_parte`) sono catenine loro: ognuno
    si confronta con il conto a parte prima. L'ultimo passaggio si
    confronta con il risultato (`risultati`, per punto).
    """
    controllo = Controllo()
    coerenze: list[bool | None] = []
    gruppi: dict[str, list[tuple[int, Passo]]] = {}
    for n, p in enumerate(passi, 1):
        p.stato, p.perche = "", ""
        gruppi.setdefault(p.punto, []).append((n, p))

    def nome_di(base: tuple[int, str]) -> str:
        return "al testo dell'esercizio" if base[0] == 0 else f"al passaggio {base[0]}"

    for punto, gruppo in gruppi.items():
        detto = f" (punto {punto})" if punto else ""
        partenza = _per_punto(partenze, punto)
        rif: tuple[int, str] | None = (0, partenza) if partenza else None
        rif_a_parte: tuple[int, str] | None = None
        ultimo = ""
        for n, p in gruppo:
            if not p.espressione:
                p.stato, p.perche = NON_VERIFICABILE, "è solo spiegazione, senza una formula da controllare"
                rif_a_parte = None
                continue
            base = rif_a_parte if p.a_parte else rif
            if not p.a_parte:
                rif_a_parte = None
            nuovo = base
            if base is None:
                p.stato = NON_VERIFICABILE
                p.perche = ("è un conto a parte, e non c'è un passaggio prima da cui parta" if p.a_parte else
                            "non c'è il testo dell'esercizio in forma di calcolo con cui confrontarlo")
                nuovo = (n, p.espressione)
            else:
                esito, perche = confronta_con(base[1], p.espressione, "")
                if esito == UGUALI:
                    p.stato, p.perche = VERIFICATO, f"equivalente {nome_di(base)}"
                    nuovo = (n, p.espressione)
                elif esito == PARZIALE:
                    # Studio del segno scritto nella catena: si tratta come un
                    # conto a parte, e il problema resta quello di prima.
                    p.stato, p.perche = NON_VERIFICABILE, perche
                    if not p.a_parte:
                        rif_a_parte = (n, p.espressione)
                        continue
                elif esito == DIVERSI and p.a_parte:
                    # Due conti a parte di fila (il segno del numeratore, poi
                    # quello del denominatore) non si seguono l'un l'altro:
                    # qui ne comincia un altro. Un errore in un conto a parte
                    # finisce comunque nel passaggio della catena che lo usa.
                    p.stato = NON_VERIFICABILE
                    p.perche = "è un conto a parte che non segue da quello prima: ne comincia un altro"
                    nuovo = (n, p.espressione)
                elif esito == DIVERSI:
                    p.stato, p.perche = NON_VERIFICATO, f"non è equivalente {nome_di(base)}: {perche}"
                    controllo.difetti.append(f"il passaggio {n}{detto} «{p.espressione}» non è equivalente "
                                             f"{nome_di(base)} «{base[1]}»: {perche}")
                else:
                    p.stato, p.perche = NON_VERIFICABILE, perche or "il calcolo non sa confrontarlo"
            if p.a_parte:
                rif_a_parte = nuovo
            else:
                rif = nuovo
                ultimo = p.espressione
        risultato = _per_punto(risultati, punto)
        if not ultimo or not risultato:
            coerenze.append(None)
            continue
        esito, perche = confronta_con(ultimo, risultato, "")
        if esito == UGUALI:
            coerenze.append(True)
        elif esito == DIVERSI:
            coerenze.append(False)
            frase = f"l'ultimo passaggio{detto} «{ultimo}» non arriva al risultato «{risultato}»: {perche}"
            controllo.difetti.append(frase)
            controllo.incoerenza = (controllo.incoerenza + "; " if controllo.incoerenza else "") + frase
        else:
            coerenze.append(None)
    if any(c is False for c in coerenze):
        controllo.coerente = False
    elif coerenze and all(c is True for c in coerenze):
        controllo.coerente = True
    return controllo


_verificatore: Verificatore | None = None
_uno = threading.Lock()


def verificatore() -> Verificatore:
    """L'unico processo di verifica di V.O.I.D."""
    global _verificatore
    with _uno:
        if _verificatore is None:
            _verificatore = Verificatore()
            atexit.register(_verificatore.chiudi)
        return _verificatore


if __name__ == "__main__" and "--lavoratore" in sys.argv:
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    _lavoratore()
