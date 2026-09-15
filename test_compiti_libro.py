"""
test_compiti_libro.py
----------------------
Verifica i compiti dal libro senza libro e senza Gemini: le pagine sono
immagini finte, le risposte del modello sono scritte qui, il calcolo e' lo
strumento matematica vero e il file Word si scrive davvero, in una
cartella temporanea.

Le cose che si provano qui sono quelle che contano per chi ricopia: che
dalla consegna vera escano gli esercizi giusti, che il risultato venga
dal calcolo e non dal modello, che un esercizio non calcolabile finisca
nel file come "non verificato", e che un esercizio che non c'e' non
venga inventato.

Uso:
    python test_compiti_libro.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import actions.compiti_libro as C
from core.console import assicura_utf8

assicura_utf8()

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# ══════════════════════════════════════════════════════════════════════
print("--- 1. dalla consegna agli esercizi ---")


def rif(testo: str) -> list[tuple[int, list[str]]]:
    return [(r.pagina, r.numeri) for r in C.riferimenti(testo)]


casi = [
    # La consegna vera, dal registro: il rimando fra parentesi nomina di
    # nuovo la stessa pagina.
    ("Disequazioni di grado superiore al secondo: pag 1118 n 286, n 292( sostituzione t=x^2 "
     "vedi fondamentali pag 1118 b), n 302,303,304,323",
     [(1118, ["286", "292", "302", "303", "304", "323"])]),
    ("pag. 40 n. 1-4", [(40, ["1", "2", "3", "4"])]),
    ("pag 12 es. 3, 5; pag 14 esercizi da 20 a 22", [(12, ["3", "5"]), (14, ["20", "21", "22"])]),
    ("p. 88 nn. 4/7 e 9", [(88, ["4", "7", "9"])]),
    ("pag 1118 n 286-288 e pag 1119 n 301", [(1118, ["286", "287", "288"]), (1119, ["301"])]),
    ("pag 30 n 12a, 12b", [(30, ["12a", "12b"])]),
    ("Italiano: studiare da pag3 a pag5 ( vedi appunti)", [(3, []), (5, [])]),
    ("Ripetere moto uniforme e moto uniformemente accelerato", []),
]
for testo, atteso in casi:
    check(f"«{testo[:48]}»", rif(testo) == atteso, f"({rif(testo)})")
check("un intervallo assurdo non diventa mille esercizi", rif("pag 3 n 1-900") == [(3, [])])


# ══════════════════════════════════════════════════════════════════════
print("--- 2. la notazione del quaderno ---")
check("potenze e disuguaglianze", C.leggibile("x^4 - 5x^2 + 4 <= 0") == "x⁴ - 5x² + 4 ≤ 0")
check("esponenti negativi e fra parentesi", C.leggibile("x^(-2) + 2^(10)") == "x⁻² + 2¹⁰")
check("radici", C.leggibile("sqrt(x+1) >= 2") == "√(x+1) ≥ 2")
check("fra disuguaglianze 'oppure', non ∪",
      C.risultato_leggibile("x < -2 ∪ -1 < x < 1 ∪ x > 2") == "x < -2  oppure  -1 < x < 1  oppure  x > 2")
check("fra intervalli ∪ resta", C.risultato_leggibile("(-∞, -2) ∪ (2, +∞)") == "(-∞, -2) ∪ (2, +∞)")


# ══════════════════════════════════════════════════════════════════════
print("--- 3. il lavoro intero, con un Gemini finto ---")

# Cosa "c'e' scritto" sulle pagine finte: il modello finto lo trascrive.
PAGINE_TESTO = {
    b"pagina 1118": {"286": ("x^4-5x^2+4>0", "Risolvi le seguenti disequazioni."),
                     "302": ("Un rettangolo ha il perimetro di 20 cm: trova i lati se l'area e' 24", "")},
    b"pagina 1119": {"323": ("(x^2-9)/(x-1)>=0", "")},
}
chiamate: list[str] = []
# Il risultato che il modello "vorrebbe" scrivere: sbagliato apposta. Se
# nel file finisce questo, il calcolo non e' stato ascoltato.
RISULTATO_DEL_MODELLO = "x > 7"


def finto_genera(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    if isinstance(contenuto, list):
        chiamate.append("lettura")
        immagine, istruzioni = contenuto
        chiesti = istruzioni.split("con questi numeri: ")[1].split(".")[0].split(", ")
        pagina = PAGINE_TESTO.get(immagine.inline_data.data, {})
        esercizi = [{"numero": n, "testo": pagina[n][0], "consegna_gruppo": pagina[n][1], "completo": True}
                    for n in chiesti if n in pagina]
        return json.dumps({"pagina_visibile": None, "esercizi": esercizi,
                           "non_trovati": [n for n in chiesti if n not in pagina]})
    if "Decidi quali conti" in contenuto:
        chiamate.append("piano")
        # Solo la riga del testo: gli esempi delle istruzioni contengono
        # anche loro "x^4-5x^2+4>0".
        testo = [r for r in contenuto.splitlines() if r.startswith("Testo: ")][0]
        if "x^4-5x^2+4>0" in testo:
            return json.dumps({"conti": [{"azione": "disequazione", "espressione": "x^4-5x^2+4>0"}]})
        if "(x^2-9)/(x-1)>=0" in testo:
            return json.dumps({"conti": [{"azione": "disequazione", "espressione": "(x^2-9)/(x-1)>=0"}]})
        return json.dumps({"conti": []})
    chiamate.append("soluzione")
    ultimo_prompt.append(contenuto)
    if "Risultati ESATTI" in contenuto:
        # Il modello qui DISUBBIDISCE e scrive un risultato suo, sbagliato:
        # nel file deve finire comunque quello del calcolo.
        return json.dumps({"svolgimento": ["Porto tutto a primo membro", "Studio il segno"],
                           "risultato": "x > 1000"})
    return json.dumps({"svolgimento": ["Imposto il problema"], "risultato": RISULTATO_DEL_MODELLO})


ultimo_prompt: list[str] = []
C.genera = finto_genera  # type: ignore[assignment]

pagine = {1118: b"pagina 1118", 1119: b"pagina 1119"}
fotografate: list[int] = []


def fotografa(n: int) -> bytes | None:
    fotografate.append(n)
    return pagine.get(n)


cartella = Path(tempfile.mkdtemp(prefix="void_test_compiti_"))
consegna = "pag 1118 n 286, n 302 (metodo grafico), 323, 999"
percorso, riassunto = C.svolgi(consegna, "matematica", None, fotografa, cartella=cartella)

check("il file c'e', nella cartella scelta", percorso.exists() and percorso.parent == cartella, f"({percorso.name})")
check("la pagina dopo si guarda solo per chi manca", fotografate == [1118, 1119], f"({fotografate})")
check("riassunto: 3 su 4, 2 verificati e 1 da ricontrollare",
      "3 esercizi su 4" in riassunto and "2 con il risultato verificato" in riassunto
      and "1 da ricontrollare" in riassunto, f"({riassunto})")
check("l'esercizio che non c'e' lo dice, non lo inventa", "999: Non l'ho trovato" in riassunto)
check("le indicazioni del docente arrivano a chi scrive la soluzione",
      any("metodo grafico" in p for p in ultimo_prompt))

from docx import Document  # noqa: E402

testo_doc = "\n".join(p.text for p in Document(str(percorso)).paragraphs)
check("il testo dell'esercizio in notazione da quaderno", "x⁴-5x²+4>0" in testo_doc)
check("con la consegna del gruppo", "Risolvi le seguenti disequazioni." in testo_doc)
check("il risultato e' quello del calcolo, anche se il modello scrive altro",
      "Risultato: x < -2  oppure  -1 < x < 1  oppure  x > 2" in testo_doc and "x > 1000" not in testo_doc)
check("la fratta alla pagina dopo, con l'estremo escluso", "Risultato: -3 ≤ x < 1  oppure  x ≥ 3" in testo_doc)
check("verificati segnati come tali", testo_doc.count("✓ Risultato calcolato e verificato") == 2)
check("il problema a parole: non verificato, e detto", "⚠ Non verificato" in testo_doc
      and f"Risultato: {RISULTATO_DEL_MODELLO}" in testo_doc)
check("l'esercizio mancante nel file", "Esercizio 999" in testo_doc and "Non l'ho trovato" in testo_doc)

# Un secondo file lo stesso giorno non cancella il primo.
secondo, _ = C.svolgi("pag 1118 n 286", "matematica", None, fotografa, cartella=cartella)
check("un secondo file non sovrascrive il primo", secondo != percorso and percorso.exists(), f"({secondo.name})")


# ══════════════════════════════════════════════════════════════════════
print("--- 4. quando il risultato del calcolo non passa ---")
es = C.Esercizio(1, "1", "x^2+1<0", trovato=True)


def piano_rotto(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    if "Decidi quali conti" in contenuto:
        return json.dumps({"conti": [{"azione": "disequazione", "espressione": "x^^2 << 0"}]})
    ultimo_prompt.append(contenuto)
    return json.dumps({"svolgimento": ["..."], "risultato": "?"})


C.genera = piano_rotto  # type: ignore[assignment]
C.risolvi_esercizio(es, "matematica")
check("espressione illeggibile: non verificato", not es.verificato)
check("e il modello lo sa", "Nessun risultato verificato" in ultimo_prompt[-1])


def fotografa_niente(n: int) -> bytes | None:
    return None


try:
    C.svolgi("pag 5 n 1", "matematica", None, fotografa_niente, cartella=cartella)
    check("pagina che non si vede: errore chiaro", False)
except C.CompitiError as e:
    check("pagina che non si vede: errore chiaro", "pagina 5" in str(e), f"({e})")
try:
    C.svolgi("studiare pag 5", "italiano", None, fotografa, cartella=cartella)
    check("niente da svolgere: detto", False)
except C.CompitiError as e:
    check("niente da svolgere: detto", "non ci sono esercizi" in str(e))
try:
    C.svolgi("pag 5 n 1-40", "matematica", None, fotografa, cartella=cartella)
    check("troppi esercizi: chiede quali", False)
except C.CompitiError as e:
    check("troppi esercizi: chiede quali", "troppi" in str(e))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
