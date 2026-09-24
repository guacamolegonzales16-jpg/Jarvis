"""
test_proposta_compiti.py
------------------------
Un esercizio costa una richiesta a Gemini invece di due — ma solo quando
il calcolo è d'accordo.

Prima ogni esercizio ne costava due: una per leggerlo dalla fotografia,
una per scriverne lo svolgimento. Il modello che sta già guardando la
pagina però può risolverlo mentre lo trascrive: se la sua risposta
coincide con quella del calcolatore simbolico, la seconda richiesta non
serve.

La verifica non si perde, anzi conta di più di prima: prima il modello
scriveva i passaggi **attorno** al risultato esatto che gli veniva dato,
quindi coincidere era scontato; adesso risolve senza sapere cosa dirà
SymPy, e il confronto è fra due risposte indipendenti.

Si prova che:
- proposta giusta + calcolo verificato → si tiene, niente seconda
  richiesta;
- proposta SBAGLIATA → si butta, anche se il modello l'ha scritta bene;
- senza calcolo verificato non si tiene niente (non c'è con cosa
  confrontare): si passa dalla richiesta dedicata, che pensa a fondo;
- il risultato nel file resta sempre quello del calcolatore, mai la
  ricopiatura del modello;
- due modi diversi di scrivere la stessa soluzione contano come uguali;
- chi tiene la proposta non finisce nei gruppi da riscrivere.

Nessuna richiesta a Gemini: le risposte del modello sono scritte qui.

Uso:
    python test_proposta_compiti.py
"""

from __future__ import annotations

import sys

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


def esercizio(espressione: str, risultato_proposto: str, passi: list[str] | None = None,
              azione: str = "disequazione") -> C.Esercizio:
    es = C.Esercizio("1131", "491", testo=f"Risolvi {espressione}", trovato=True,
                     conti=[{"azione": azione, "espressione": espressione}],
                     proposta=C.passi_da(passi if passi is not None
                                         else ["tutto a primo membro", "studio del segno"]),
                     risultato_proposto=risultato_proposto)
    C.calcola_esercizio(es)
    return es


# ══════════════════════════════════════════════════════════════════════
print("--- 1. il calcolo conferma: si tiene la proposta ---")
es = esercizio("x^2-5x+6>0", "x < 2 ∨ x > 3")
check("il calcolo è riuscito", es.verificato, es.calcolo[:60])
check("la proposta è accettata", C.accetta_proposta(es))
# I passaggi sono oggetti (spiegazione + espressione, vedi
# actions/verifica_passaggi.py); una frase sola diventa la spiegazione.
check("lo svolgimento è quello proposto",
      [p.spiegazione for p in es.svolgimento] == ["tutto a primo membro", "studio del segno"])
check("il risultato è quello del calcolatore, non la copia del modello",
      es.risultato == ";  ".join(es.esatte) and bool(es.esatte), f"({es.risultato})")

print("--- 2. la stessa soluzione scritta in un altro modo va bene lo stesso ---")
for scritta in ("x < 2 oppure x > 3", "x<2 ∨ x>3", "x<2∨x>3"):
    es = esercizio("x^2-5x+6>0", scritta)
    check(f"«{scritta}» accettata", C.accetta_proposta(es))
# Il confronto lo fa SymPy (matematica.confronta_soluzione), e la «o»
# scritta da sola non la riconosce come disgiunzione: la proposta viene
# rifiutata e si paga una richiesta in piu'. E' il verso giusto in cui
# sbagliare — nel dubbio si riscrive — ma va saputo, perche' e' tempo che
# si potrebbe risparmiare insegnando la «o» a confronta_soluzione.
es = esercizio("x^2-5x+6>0", "x<2 o x>3")
check("«o» da sola non è riconosciuta: si riscrive (prudenza, non errore)",
      not C.accetta_proposta(es))

print("--- 3. la proposta sbagliata si butta ---")
for sbagliata in ("x < 3 ∨ x > 2", "2 < x < 3", "x > 3", "nessuna soluzione", "x ∈ R"):
    es = esercizio("x^2-5x+6>0", sbagliata)
    rifiutata = not C.accetta_proposta(es)
    check(f"«{sbagliata}» rifiutata", rifiutata)
    if rifiutata:
        check("  e non lascia svolgimento dietro di sé", es.svolgimento == [], str(es.svolgimento))

print("--- 4. senza calcolo verificato non si tiene niente ---")
# Un esercizio che il calcolatore non sa fare (teoria, problema a parole).
es = C.Esercizio("1131", "492", testo="Dimostra il teorema di Rolle", trovato=True, conti=[],
                 proposta=C.passi_da(["per ipotesi f è continua", "quindi esiste c"]), risultato_proposto="c.v.d.")
C.calcola_esercizio(es)
check("il calcolo non ha verificato niente", not es.verificato)
check("la proposta NON si tiene: va alla richiesta dedicata", not C.accetta_proposta(es))
check("e lo svolgimento resta vuoto", es.svolgimento == [])

es = esercizio("x^2-5x+6>0", "x < 2 ∨ x > 3")
es.verificato = False
check("verificato=False basta a rifiutare", not C.accetta_proposta(es))

print("--- 5. una proposta a metà non vale ---")
es = esercizio("x^2-5x+6>0", "")
check("senza risultato: no", not C.accetta_proposta(es))
es = esercizio("x^2-5x+6>0", "x < 2 ∨ x > 3", passi=[])
check("senza passaggi: no", not C.accetta_proposta(es))

print("--- 6. anche le equazioni lasciano una riga «Soluzione» ---")
# Fino al 2026-09-24 matematica scriveva "Soluzione: ..." solo per le
# disequazioni; per «risolvi» c'era "Soluzioni di ... in x:" con i valori
# nelle righe sotto, es.esatte restava vuoto e la proposta di un'equazione
# si buttava sempre, anche giusta: una richiesta in piu' a Gemini, e nel
# file il risultato ricopiato dal modello invece di quello del calcolo.
es = C.Esercizio("1131", "493", testo="a) e b)", trovato=True,
                 conti=[{"punto": "a", "azione": "risolvi", "espressione": "x^2-4=0"},
                        {"punto": "b", "azione": "risolvi", "espressione": "x^2-9=0"}],
                 proposta=C.passi_da(["a) x=±2", "b) x=±3"]),
                 risultato_proposto="Punto a: x=±2;  Punto b: x=±3")
C.calcola_esercizio(es)
check("il calcolo è riuscito", es.verificato)
check("e lascia la sua riga «Soluzione», punto per punto",
      es.esatte == ["Punto a: x = -2  oppure  x = 2", "Punto b: x = -3  oppure  x = 3"], str(es.esatte))
check("con piu' conti il confronto e' sul testo: «±» non passa, la proposta si scarta",
      not C.accetta_proposta(es) and es.svolgimento == [])

# Un conto solo: il confronto lo fa SymPy, e una proposta giusta si tiene.
# E' la prima equazione dei compiti veri del 2026-09-25.
es = C.Esercizio("1182", "340", testo="|x^2-4x|-5=0", trovato=True,
                 conti=[{"punto": "", "azione": "risolvi", "espressione": "|x^2-4x|-5=0"}],
                 proposta=C.passi_da([{"spiegazione": "", "espressione": "|x^2-4x|-5=0"},
                                      {"spiegazione": "Due casi", "espressione": "x^2-4x=5 ∨ x^2-4x=-5"},
                                      {"spiegazione": "Unisco", "espressione": "x=-1 ∨ x=5"}]),
                 risultato_proposto="x=-1 ∨ x=5")
C.calcola_esercizio(es)
check("un'equazione col valore assoluto: calcolo verificato", es.verificato, es.calcolo[:120])
check("la sua proposta giusta si tiene, senza richiederla", C.accetta_proposta(es) and len(es.svolgimento) == 3)
check("e nel file il risultato e' quello del calcolo", es.risultato == "x = -1  oppure  x = 5", es.risultato)

print("--- 7. il confronto non si fa sugli spazi e sui simboli ---")
n = C._normalizza_risultato
check("≤ e <= sono la stessa cosa", n("x ≤ 3") == n("x<=3"))
check("∨ e «o» pure", n("x<2 ∨ x>3") == n("x<2 o x>3"))
check("il meno tipografico è un meno", n("x = −2") == n("x = -2"))
check("ma due risultati diversi restano diversi", n("x<2") != n("x<3"))

print("--- 8. chi tiene la proposta non viene richiesto a Gemini ---")
sorgente = (__import__("pathlib").Path(C.__file__)).read_text(encoding="utf-8")
corpo = sorgente.split("def svolgi(", 1)[1]
check("i gruppi si fanno solo su chi non ha svolgimento",
      "da_scrivere = [e for e in nuovi if not e.svolgimento]" in corpo)
check("e _gruppi riceve quelli", "_gruppi(da_scrivere)" in corpo)
lettura = sorgente.split("def _leggi_e_calcola", 1)[1].split("\ndef ", 1)[0]
check("la proposta si valuta dopo il calcolo",
      lettura.index("calcola_esercizio") < lettura.index("accetta_proposta"))

print("--- 9. la lettura chiede davvero anche lo svolgimento ---")
check("le istruzioni lo chiedono", "'svolgimento' e 'risultato': risolvilo anche" in sorgente)
check("lo schema lo prevede, a passaggi strutturati",
      '"svolgimento": gt.Schema(type=gt.Type.ARRAY, items=_schema_passo(gt))' in sorgente)
check("ma non è obbligatorio (se non sa, lascia vuoto)",
      'required=["numero", "testo", "completo", "conti"]' in sorgente)
check("e leggi_esercizi lo raccoglie", 'proposta=passi_da(e.get("svolgimento"))' in sorgente)

print("--- 10. la vecchia strada esiste ancora, per chi ne ha bisogno ---")
check("scrivi_soluzioni c'è ancora", callable(C.scrivi_soluzioni))
check("e risolvi_esercizio pure", callable(C.risolvi_esercizio))
check("il risultato esatto continua a vincere sulla copia del modello",
      "es.risultato = \";  \".join(es.esatte)" in sorgente)

# ══════════════════════════════════════════════════════════════════════
print()
print(f"Totale: {ok} OK, {fail} FAIL")
if fail:
    sys.exit(1)
