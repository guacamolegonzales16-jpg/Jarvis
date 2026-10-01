"""
test_matematica.py
-------------------
Verifica il calcolo simbolico di V.O.I.D.

Non basta che i conti tornino: quello lo garantisce SymPy. Qui si
controllano le tre cose che dipendono da noi.

1. Che l'espressione SCRITTA A MANO venga letta. Nessuno scrive
   `x**2 + sqrt(3)*sin(x)`: sul quaderno c'è `x² + √3·sen x`, e da una
   scansione dello schermo arriva qualunque cosa in mezzo.
2. Che il RISULTATO SIA VERIFICATO dove si può — un integrale si controlla
   derivandolo — e che quando la verifica non torna venga detto.
3. Che venga fuori QUALE REGOLA si applica, perché è quella la parte che
   serve a chi studia. Il risultato da solo non insegna niente.

Uso:
    python test_matematica.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import actions.matematica as MT
from core.console import assicura_utf8
from core.notazione import pulisci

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


def m(**args) -> str:
    return MT.matematica(args)


# ── 1. come si scrive davvero ────────────────────────────────────────────

print("--- 1. la matematica come la scrive uno studente ---")
LETTURE = [
    ("x^2",            "x^2"),
    ("x²",             "x^2"),
    ("2x",             "2·x"),
    ("2(x+1)",         "2·x + 2"),
    ("(x+1)(x-1)",     "(x - 1)·(x + 1)"),
    ("sen(x)",         "sin(x)"),
    ("3sen(x)",        "3·sin(x)"),
    ("tg(x)",          "tan(x)"),
    ("arctg(x)",       "atan(x)"),
    ("√(x+1)",         "sqrt(x + 1)"),
    ("radice(4)",      "2"),
    ("|x-3|",          "|x - 3|"),        # con le barre, come a scuola
    ("ln(x)",          "log(x)"),
    ("π",              "pi"),
    ("5!",             "120"),
    ("1,5",            "1.50000000000000"),
    ("1e3",            "1000.00000000000"),
]
for scritto, atteso in LETTURE:
    try:
        letto = MT.scrivi(MT.leggi(scritto))
    except Exception as e:
        letto = f"ERRORE {type(e).__name__}"
    check(f"«{scritto}»", letto == atteso, f"→ {letto}")

# La e di Nepero: se letta come lettera non da' errore, da' un risultato
# sbagliato senza dirlo.
check("«e^x» è il numero di Nepero, non una lettera",
      MT.scrivi(MT.leggi("e^x")) == "exp(x)", MT.scrivi(MT.leggi("e^x")))
check("ma «e» dentro una parola resta tale", "sen" not in pulisci("sen(x)"))
check("e la notazione scientifica non si spezza",
      abs(float(MT.leggi("2e3")) - 2000.0) < 1e-9, str(MT.leggi("2e3")))

print("--- 2. una frase non è un'espressione ---")
r = m(action="deriva", expression="la derivata di questa funzione")
check("una frase viene rifiutata", "sembra una frase" in r, r[:60])
check("e non produce una formula assurda", "·" not in r.split("«")[0])
check("i nomi greci restano leciti", "alpha" in MT.scrivi(MT.leggi("alpha*2")))
check("e i nomi di funzione anche",
      MT.scrivi(MT.leggi("factorial(4)")) == "24")


# ── 3. derivate, e la regola che si applica ──────────────────────────────

print("--- 3. derivate: il risultato e il perché ---")
r = m(action="deriva", expression="x^2 sen(x)")
check("derivata di un prodotto", "x·cos(x) + 2·sin(x)" in r, r.splitlines()[1])
check("riconosce che è un prodotto", "regola del prodotto" in r)
check("e dice chi sono u e v", "u = x^2" in r and "v = sin(x)" in r)

r = m(action="deriva", expression="(x^2+1)/(x-3)")
check("riconosce un rapporto", "regola del quoziente" in r, r[:50])
check("e dà u, v e le loro derivate", "u' = 2·x" in r and "v' = 1" in r)

r = m(action="deriva", expression="sen(3x^2)")
check("riconosce una funzione composta", "catena" in r, r[:60])
check("e dà la derivata interna", "6·x" in r)

r = m(action="deriva", expression="x^3 + 2x")
check("una somma si deriva pezzo per pezzo", "somma" in r)
check("col risultato giusto", "3·x^2 + 2" in r)

r = m(action="deriva", expression="x^3", order="2")
check("derivata seconda", "6·x" in r, r.splitlines()[1])


# ── 4. integrali, e la verifica ──────────────────────────────────────────

print("--- 4. integrali: verificati derivandoli ---")
r = m(action="integra", expression="1/(x^2+1)")
check("integrale notevole", "atan(x)" in r, r.splitlines()[1])
check("dichiara di aver verificato", "Verificato" in r)
check("e spiega come si verifica", "derivando" in r)

r = m(action="integra", expression="x e^x")
check("per parti", "(x - 1)·exp(x)" in r, r.splitlines()[1])
check("verificato anche questo", "Verificato" in r)

r = m(action="integra", expression="x^2", **{"from": "0", "to": "3"})
check("integrale definito", "9" in r, r.splitlines()[1])

# e^(x²) sembra il caso classico, ma SymPy lo risolve con la funzione
# degli errori. Serve un integrale che davvero non si chiude.
r = m(action="integra", expression="e^x/ln(x)")
check("se non esiste primitiva elementare, lo dice",
      "non ha una primitiva" in r, r[:60])
check("e chiarisce che non è un suo limite", "limite mio" in r)


# ── 5. equazioni: soluzioni verificate e dominio ─────────────────────────

print("--- 5. equazioni ---")
r = m(action="risolvi", expression="x^2 - 5x + 6 = 0")
check("equazione di secondo grado", "x = 2" in r and "x = 3" in r)
check("soluzioni verificate per sostituzione", "Verificate" in r)

# Un'equazione che ha soluzioni ma con un valore escluso dal dominio:
# x=2 annullerebbe il denominatore, quindi non vale.
r = m(action="risolvi", expression="(x^2-4)/(x-2) = 0")
check("segnala il dominio", "denominatore" in r.lower(), r[-90:])

r = m(action="risolvi", expression="x^2 + 1 = 0")
check("le soluzioni complesse ci sono", "I" in r, r.splitlines()[1])

# Con il valore assoluto sp.solve si arrendeva (NotImplementedError): fino
# al 2026-09-24 nessuna di queste aveva il risultato verificato, e nei
# compiti ogni esercizio finiva "da ricontrollare". Le quattro dei compiti
# veri di quel giorno, con le soluzioni del libro.
for testo, attese in (("|x^2-4x|-5=0", ("x = -1", "x = 5")),
                      ("|4-x^2|=4-2x", ("x = -4", "x = 0", "x = 2")),
                      ("|2x+1|=|6-x|", ("x = -7", "x = 5/3")),
                      ("2+|x-1|=x+|3x+1|", ("x = -4", "x = 2/5"))):
    r = m(action="risolvi", expression=testo)
    trovate = [riga.split("≈")[0].strip() for riga in r.splitlines() if riga.startswith("   x = ")]
    check(f"valore assoluto: «{testo}»", sorted(trovate) == sorted(attese) and "Verificate" in r, str(trovate))
r = m(action="risolvi", expression="|x-1|=-2")
check("valore assoluto uguale a un negativo: nessuna soluzione", "non ha soluzioni" in r, r)
r = m(action="risolvi", expression="|x|=x")
check("valore assoluto vero su un intervallo: lo dice", "x ≥ 0" in r, r)

r = m(action="sistema", expression="2x + y = 5; x - y = 1")
check("sistema lineare", "x = 2" in r and "y = 1" in r, r.splitlines()[-1])

r = m(action="sistema", expression="x + y = 1; x + y = 2")
check("un sistema impossibile viene detto tale",
      "non ha soluzioni" in r, r.splitlines()[-1])


# ── 5b. disequazioni ─────────────────────────────────────────────────────
# Mancavano: "x^3-8<=0" veniva spezzata sull'uguale di "<=", e il compito
# vero dell'utente era "disequazioni di grado superiore al secondo".

print("--- 5b. disequazioni ---")


def soluzione(r: str) -> str:
    righe = [x for x in r.splitlines() if x.startswith("Soluzione")]
    return righe[-1] if righe else r[:80]


r = m(action="risolvi", expression="x^4-5x^2+4>0")
check("grado superiore al secondo, anche chiesta con 'risolvi'",
      soluzione(r) == "Soluzione: x < -2  oppure  -1 < x < 1  oppure  x > 2", soluzione(r))
check("scompone come a scuola", "(x - 2)·(x - 1)·(x + 1)·(x + 2)" in r)
check("studia il segno per intervalli", "fra -2 e -1: −" in r and "fra 2 e +∞: +" in r)
check("e si verifica con i punti di prova", "Verificata" in r and "⚠" not in r)

r = m(action="disequazione", expression="x^3-8<=0")
check("con il minore-uguale (prima non si leggeva)", soluzione(r) == "Soluzione: x ≤ 2", soluzione(r))
r = m(action="disequazione", expression="x^3 − 8 ≤ 0")
check("scritta col simbolo ≤ e il meno tipografico", soluzione(r) == "Soluzione: x ≤ 2", soluzione(r))

r = m(action="disequazione", expression="(x^2-4)/(x-1) >= 0")
check("fratta: lo zero del denominatore resta escluso",
      soluzione(r) == "Soluzione: -2 ≤ x < 1  oppure  x ≥ 2" and "valori esclusi" in r, soluzione(r))
check("anche a intervalli", "[-2, 1) ∪ [2, +∞)" in r)

for espressione, attesa in (("x^2+1>0", "Soluzione: per ogni x reale"),
                            ("x^2+1<0", "Soluzione: nessun valore: la disequazione è impossibile"),
                            ("x^2-2x+1 <= 0", "Soluzione: x = 1"),
                            ("|x-1|<3", "Soluzione: -2 < x < 4"),
                            ("sqrt(x)<2", "Soluzione: 0 ≤ x < 4"),
                            ("1/x > 1", "Soluzione: 0 < x < 1")):
    r = m(action="disequazione", expression=espressione)
    check(f"{espressione} → {attesa[11:]}", soluzione(r) == attesa and "⚠" not in r, soluzione(r))

r = m(action="disequazione", expression="-1 < 2x+1 <= 5")
check("doppia disuguaglianza", soluzione(r) == "Soluzione del sistema (intersezione): -1 < x ≤ 2", soluzione(r))
r = m(action="sistema", expression="x^2-4>0; x<5")
check("sistema di disequazioni: intersezione",
      soluzione(r) == "Soluzione del sistema (intersezione): x < -2  oppure  2 < x < 5", soluzione(r))
r = m(action="disequazione", expression="x^2 = 4")
check("un'equazione non passa per disequazione", "Non trovo un segno" in r)
r = m(action="disequazione", expression="x + a > 0")
check("con due lettere chiede qual è l'incognita", "incognita" in r)
r = m(action="risolvi", expression="x^2 - 5x + 6 = 0")
check("e le equazioni restano equazioni", "x = 2" in r and "Disequazione" not in r)

# Una lettera seguita da parentesi e' una moltiplicazione: "x(x+1)" dava
# NameError, e con lui un esercizio vero del libro (il 323 di pag 1119).
r = m(action="semplifica", expression="x(x+1)")
check("x(x+1) si legge come prodotto", "Non riesco" not in r, r.splitlines()[0][:60])
r = m(action="disequazione", expression="-2x(8x^2 - x^4 + 9) <= 0")
check("il 323 del libro si risolve", "Soluzione: x ≤ -3  oppure  0 ≤ x ≤ 3" in r, soluzione(r))
r = m(action="calcola", expression="sin(pi/2)(3)")
check("sin(...) resta una funzione", "3" in r and "Non riesco" not in r, r.splitlines()[-1][:40])

print("--- 5c. la soluzione stampata sul libro ---")
from actions.matematica import confronta_soluzione  # noqa: E402

for esercizio, libro, atteso in (
        # Esercizi e soluzioni veri di pag. 1119, letti dalla pagina.
        ("-2x(8x^2 - x^4 + 9) <= 0", "x ≤ -3 ∨ 0 ≤ x ≤ 3", True),
        ("4 + 25x^4 - 20x^2 < 0", "impossibile", True),
        ("x^5 - 25x^3 >= 0", "-5 ≤ x ≤ 0 ∨ x ≥ 5", True),
        ("4x^3 + 10x^2 - 6x < 0", "x < -3 ∨ 0 < x < 1/2", True),
        ("-2x^3 + 3x^2 + 8x - 12 <= 0", "-2 ≤ x ≤ 3/2 ∨ x ≥ 2", True),
        ("8y^3 - 27 >= 0", "y ≥ 3/2", True),
        ("x(4x-1)^4(x^2-3x) < 0", "x < 3 ∧ x ≠ 0 ∧ x ≠ 1/4", True),
        ("(x^2-5x)^3(x-5) <= 0", "x ≤ 0 ∨ x = 5", True),
        ("x^2 - 5x + 6 = 0", "x = 2 ∨ x = 3", True),
        ("x^2+1>0", "∀x ∈ ℝ", True),
        # Un estremo sbagliato si vede: e' quello che succede quando il
        # testo e' stato letto male.
        ("-2x(8x^2 - x^4 + 9) <= 0", "x ≤ -3 ∨ 0 < x ≤ 3", False),
        ("x^5 - 25x^3 >= 0", "x ≥ 5", False),
        # Quello che non si capisce non si giudica.
        ("boh", "x > 1", None),
        ("x^2 > 4", "vedi grafico", None)):
    esito = confronta_soluzione(esercizio, libro)
    check(f"{esercizio}  [{libro}] → {atteso}", esito is atteso, f"({esito})")


# ── 6. limiti ────────────────────────────────────────────────────────────

print("--- 6. limiti ---")
r = m(action="limite", expression="sen(x)/x", **{"from": "0"})
check("limite notevole", r.splitlines()[1].strip() == "1", r.splitlines()[1])
check("dice che era una forma indeterminata", "indeterminata" in r)

r = m(action="limite", expression="1/x", **{"from": "0", "to": "destra"})
check("limite da destra", "oo" in r, r.splitlines()[1])

r = m(action="limite", expression="(1+1/x)^x", **{"from": "oo"})
check("il limite di Nepero", "E" in r or "exp" in r, r.splitlines()[1])


# ── 7. il resto del programma ────────────────────────────────────────────

print("--- 7. serie, matrici, differenziali ---")
r = m(action="serie", expression="e^x", order="4")
check("sviluppo in serie", "x^3/6" in r and "x^2/2" in r, r.splitlines()[1])

r = m(action="determinante", expression="[[1,2],[3,4]]")
check("determinante", "-2" in r, r.splitlines()[-1])

r = m(action="inversa", expression="[[1,2],[3,4]]")
check("inversa verificata", "identità" in r, r.splitlines()[-1])

r = m(action="determinante", expression="[[1,2],[2,4]]")
check("una matrice singolare viene spiegata", "singolare" in r)

r = m(action="autovalori", expression="[[2,0],[0,3]]")
check("autovalori", "2" in r and "3" in r)

r = m(action="differenziale", expression="y'' + y = 0")
check("equazione differenziale", "sin(x)" in r and "cos(x)" in r,
      r.splitlines()[1])
check("e ricorda le condizioni iniziali", "condizioni iniziali" in r)

r = m(action="fattorizza", expression="x^2 - 1")
check("fattorizzazione", "(x - 1)·(x + 1)" in r, r.splitlines()[1])
check("con la prova che è la stessa espressione", "differenza è zero" in r)


# ── 8. «il mio risultato è giusto?» ──────────────────────────────────────

print("--- 8. verifica del risultato dello studente ---")
r = m(action="verifica", expression="(x+1)^2", expected="x^2+2x+1")
check("un risultato giusto viene confermato", r.startswith("Sì"), r[:30])

r = m(action="verifica", expression="(x+1)^2", expected="x^2+1")
check("uno sbagliato viene smentito", r.startswith("No"), r[:30])
check("e dice di quanto sbaglia", "2·x" in r, r.splitlines()[1])
check("con un esempio numerico", "Per esempio" in r)

r = m(action="verifica", expression="x^2")
check("senza il risultato da controllare lo chiede", "expected" in r)


# ── 9. quando non si può fare ────────────────────────────────────────────

print("--- 9. gli errori sono spiegazioni, non codici ---")
check("un'azione sconosciuta elenca quelle che ci sono",
      "So fare" in m(action="vattelapesca", expression="x"))
check("un'espressione vuota lo dice",
      "nessuna espressione" in m(action="deriva", expression=""))
r = m(action="deriva", expression="x^^^2")
check("una scrittura sbagliata suggerisce le parentesi",
      "parentesi" in r, r[:60])

print("--- 10. non si esegue quello che non è matematica ---")
# L'espressione può arrivare da una scansione dello schermo, cioè da un
# testo che nessuno ha controllato: leggerla come codice sarebbe un modo
# di far eseguire al programma quello che c'è scritto sul monitor.
for veleno in ("__import__('os').system('calc')",
               "open('x').read()",
               "eval('2+2')",
               "x.__class__"):
    r = m(action="calcola", expression=veleno)
    check(f"rifiuta «{veleno[:26]}»",
          "non la leggo" in r.lower() or "non riesco a leggere" in r.lower()
          or "sembra una frase" in r, r[:50])

lunga = "x+" * 400 + "x"
check("un'espressione lunghissima viene fermata",
      "caratteri" in m(action="calcola", expression=lunga))


# ── 11. l'aggancio ───────────────────────────────────────────────────────

print("--- 11. agganciato a V.O.I.D. ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
unito = " ".join(sorgente.split())
check("dichiarato", '"name": "matematica"' in sorgente)
check("smistato", '"matematica": lambda a: _matematica(a, ui)' in sorgente)
check("importato", "from actions.matematica import matematica" in unito)

prompt = Path("core/prompt.txt").read_text(encoding="utf-8")
check("il prompt impone lo strumento", "MATHEMATICS" in prompt)
check("e dice perché", "no way to tell the difference" in prompt)
check("c'è la procedura per gli esercizi a schermo",
      "EXERCISES ON SCREEN" in prompt)
check("che pretende il perché", "Never skip step 3" in prompt)
check("e come si riconosce la regola", "how you RECOGNISE" in prompt)
# Nel file la frase va a capo: si confronta sul testo ricompattato.
prompt_unito = " ".join(prompt.split())
check("se la verifica non torna, non si spaccia per giusto",
      "do not present the result as correct" in prompt_unito)
# I conti banali si dicono subito, senza strumento: gemini-3.8-live chiamava
# matematica anche per 12×7, 7 volte su 8 nel banco del 2026-09-24, e ogni
# giro costa circa un secondo di silenzio. La regola sta nei due posti che
# il modello legge, sempre con la sua via d'uscita: nel dubbio, lo strumento.
check("il prompt dice quali conti sono banali",
      "TRIVIAL: answer at once, WITHOUT the tool" in prompt_unito)
check("e che tutto il resto passa dallo strumento",
      "EVERYTHING ELSE goes through `matematica`" in prompt_unito)
check("nel dubbio, lo strumento",
      "If you are not sure a calculation is trivial, it is not" in prompt_unito)
check("la descrizione dello strumento dice lo stesso",
      "NON usarlo per i conti banali" in unito and "non e' banale: usalo" in unito)
check("sympy è nei requisiti",
      "sympy" in Path("requirements.txt").read_text(encoding="utf-8"))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
