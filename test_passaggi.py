"""
test_passaggi.py
----------------
Ogni passaggio dei compiti è controllato, e quelli non controllabili sono
dichiarati tali (actions/verifica_passaggi.py, usata da compiti_libro).

Catene costruite apposta:
  1. una corretta (con un conto a parte, gli zeri): tutto verificato;
  2. una con un segno sbagliato a metà — il caso "somma -1" visto in un Word
     di prova: quel passaggio non torna, e nemmeno quelli che lo seguono;
  3. un passaggio che salta troppi conti: se è giusto è verificato (il calcolo
     non guarda quanto è lungo il salto), e un confronto che supera il tetto
     di tempo è "non verificabile", non "sbagliato";
  4. una disequazione col verso non girato;
  5. un esercizio di teoria: tutto "non verificabile", niente richieste.
Poi il giro vero con un modello finto: una sola richiesta di rifare la
catena, il contrassegno nel Word e nel PDF, il riassunto detto a voce,
la catena che non arriva al risultato. E i tempi.

    python test_passaggi.py
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path
from typing import Any

import actions.compiti_libro as C
import actions.verifica_passaggi as V
from actions.verifica_passaggi import NON_VERIFICABILE, NON_VERIFICATO, VERIFICATO, Passo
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


VERIFICA = V.Verificatore()


def catena(*passi: tuple[str, str] | tuple[str, str, bool]) -> list[Passo]:
    return [Passo(p[0], p[1], a_parte=bool(p[2]) if len(p) > 2 else False) for p in passi]  # type: ignore[misc]


def stati(passi: list[Passo]) -> list[str]:
    return [p.stato for p in passi]


def verifica(passi: list[Passo], partenza: str, risultato: str) -> V.Controllo:
    return V.verifica_svolgimento(passi, {"": partenza} if partenza else {},
                                  {"": risultato} if risultato else {}, VERIFICA.confronta)


# ══════════════════════════════════════════════════════════════════════
print("\n1. Una catena corretta")
# ══════════════════════════════════════════════════════════════════════
giusta = catena(
    ("Scompongo come trinomio in x²", "(x^2-1)(x^2-4)>0"),
    ("Scompongo le differenze di quadrati", "(x-1)(x+1)(x-2)(x+2)>0"),
    ("Zeri dei fattori", "(x-1)(x+1)(x-2)(x+2)=0", True),
    ("Quindi", "x=1 ∨ x=-1 ∨ x=2 ∨ x=-2", True),
    ("Studio il segno: il prodotto è positivo fuori dalle radici esterne e fra le due interne", ""),
    ("Soluzione", "x<-2 ∨ -1<x<1 ∨ x>2"),
)
c = verifica(giusta, "x^4-5x^2+4>0", "x < -2  oppure  -1 < x < 1  oppure  x > 2")
check("i passaggi del problema sono verificati, anche il primo contro il testo",
      [giusta[i].stato for i in (0, 1, 5)] == [VERIFICATO] * 3, str(stati(giusta)))
check("il conto a parte: il primo non ha da dove partire, il secondo segue dal primo",
      giusta[2].stato == NON_VERIFICABILE and giusta[3].stato == VERIFICATO, str(stati(giusta)))
check("la spiegazione senza formula è dichiarata non verificabile",
      giusta[4].stato == NON_VERIFICABILE and "senza una formula" in giusta[4].perche)
check("niente da correggere, e l'ultimo passaggio arriva al risultato", not c.difetti and c.coerente is True)


# ══════════════════════════════════════════════════════════════════════
print("\n2. Un segno sbagliato a metà (il caso «somma -1»)")
# ══════════════════════════════════════════════════════════════════════
# x² + x - 2: servono due numeri di somma +1 e prodotto -2, cioè 2 e -1.
# Con "somma -1" viene (x-2)(x+1), e da lì in poi tutto è coerente con
# l'errore: proprio il caso che il risultato giusto del calcolatore nasconde.
somma = catena(
    ("Cerco due numeri di somma -1 e prodotto -2: -2 e 1", "(x-2)(x+1)<0"),
    ("Il trinomio è negativo fra le radici", "-1<x<2"),
)
c = verifica(somma, "x^2+x-2<0", "-2 < x < 1")
check("il passaggio col segno sbagliato non è verificato", somma[0].stato == NON_VERIFICATO, somma[0].perche)
check("e dice dove: un punto soluzione di uno solo dei due", "per esempio x =" in somma[0].perche)
check("chi continua dall'errore non torna nemmeno lui", somma[1].stato == NON_VERIFICATO, somma[1].perche)
check("la catena non arriva al risultato giusto, e si dice", c.coerente is False and "non arriva al risultato"
      in c.incoerenza, c.incoerenza[:80])
check("i difetti da dire al modello nominano il passaggio", any("passaggio 1" in d for d in c.difetti), str(c.difetti)[:120])

rialline = catena(("sbaglio", "(x-2)(x+1)<0"), ("ma poi scrivo giusto", "(x+2)(x-1)<0"), ("", "-2<x<1"))
verifica(rialline, "x^2+x-2<0", "-2 < x < 1")
check("un passaggio si confronta con l'ultimo BUONO: chi si riallinea torna verificato",
      stati(rialline) == [NON_VERIFICATO, VERIFICATO, VERIFICATO], str(stati(rialline)))


# ══════════════════════════════════════════════════════════════════════
print("\n3. Un passaggio che salta troppi conti")
# ══════════════════════════════════════════════════════════════════════
salto = catena(("Risolvo", "x<-2 ∨ -1<x<1 ∨ x>2"))
t0 = time.perf_counter()
verifica(salto, "x^4-5x^2+4>0", "")
durata = time.perf_counter() - t0
check("un salto lungo ma giusto è verificato: conta l'equivalenza, non la lunghezza",
      salto[0].stato == VERIFICATO, f"({durata * 1000:.0f} ms)")
check("il tetto di tempo per passaggio è di 2 secondi", V.TETTO_S == 2.0)
stretto = V.Verificatore(tetto_s=0.15)          # lo stesso meccanismo, col tetto abbassato
esito, perche = stretto.confronta("(x+1)^30 - (x-1)^30 = 0", "x = 0")
check("oltre il tetto il passaggio è «non verificabile», non «sbagliato»",
      esito == V.IGNOTO and "più di 0.15 secondi" in perche, f"{esito}: {perche}")
check("e il processo piantato è stato ucciso", stretto.riavvii == 1)
esito, _ = stretto.confronta("2x=4", "x=2")
check("il confronto dopo ne fa partire uno nuovo, e funziona", esito == V.UGUALI)
stretto.chiudi()


# ══════════════════════════════════════════════════════════════════════
print("\n4. Una disequazione")
# ══════════════════════════════════════════════════════════════════════
verso = catena(("Porto il 3 a destra", "-2x>4"), ("Divido per -2", "x>-2"))
c = verifica(verso, "-2x+3>7", "x < -2")
check("il primo passaggio torna", verso[0].stato == VERIFICATO)
check("dividere per un negativo senza girare il verso non torna", verso[1].stato == NON_VERIFICATO,
      verso[1].perche)
check("fratte e doppie si confrontano come insiemi",
      V.confronta("(x+1)/(x-2)>=0", "x<=-1 ∨ x>2")[0] == V.UGUALI
      and V.confronta("-1<2x+1<=5", "-1<x<=2")[0] == V.UGUALI)
check("anche la soluzione scritta dal calcolatore",
      V.confronta("x^2+1>0", "per ogni x reale")[0] == V.UGUALI
      and V.confronta("x^2+1<0", "nessun valore: la disequazione è impossibile")[0] == V.UGUALI)


# Visto su Gemini vero il 2026-09-23: lo studio del segno scritto DENTRO la
# catena, non a parte. Sono passaggi giusti: non devono risultare sbagliati.
fratta = catena(
    ("Scompongo il numeratore", "(x-3)(x+3)/(x-1)>=0"),
    ("Segno del numeratore", "x-3>=0; x+3>=0"),
    ("Segno del denominatore", "x-1>0"),
    ("Soluzione", "-3<=x<1 ∨ x>=3"),
)
c = verifica(fratta, "(x^2-9)/(x-1)>=0", "-3 ≤ x < 1  oppure  x ≥ 3")
check("lo studio del segno scritto nella catena non è «sbagliato»: è un conto a parte",
      stati(fratta) == [VERIFICATO, NON_VERIFICABILE, NON_VERIFICABILE, VERIFICATO]
      and "studio del segno" in fratta[1].perche, str(stati(fratta)))
check("e non fa richiedere niente", not c.difetti and c.coerente is True, str(c.difetti)[:100])
cubo = catena(("Differenza di cubi", "(x-2)(x^2+2x+4)<=0"), ("", "x-2>=0"), ("", "x^2+2x+4>0"), ("", "x<=2"))
verifica(cubo, "x^3-8<=0", "x ≤ 2")
check("anche con la differenza di cubi", stati(cubo) == [VERIFICATO, NON_VERIFICABILE, NON_VERIFICABILE, VERIFICATO],
      str(stati(cubo)))
falsa = catena(("", "(x-1)(x+1)(x-2)(x+2)>0"), ("", "x<-2 ∨ x>2"))
verifica(falsa, "x^4-5x^2+4>0", "")
check("ma una soluzione a cui manca un intervallo resta un errore, non uno studio del segno",
      falsa[1].stato == NON_VERIFICATO, falsa[1].perche)
due_conti = catena(("", "(x-3)(x+3)/(x-1)>=0"), ("", "(x-3)(x+3)>=0", True), ("", "x<=-3 ∨ x>=3", True),
                   ("", "x-1>0", True), ("", "x>1", True), ("", "-3<=x<1 ∨ x>=3"))
c = verifica(due_conti, "(x^2-9)/(x-1)>=0", "")
check("due conti a parte di fila: il secondo ne comincia un altro, non è un errore",
      stati(due_conti) == [VERIFICATO, NON_VERIFICABILE, VERIFICATO, NON_VERIFICABILE, VERIFICATO, VERIFICATO]
      and not c.difetti, str(stati(due_conti)))


# ══════════════════════════════════════════════════════════════════════
print("\n5. Un esercizio non verificabile (teoria)")
# ══════════════════════════════════════════════════════════════════════
teoria = catena(("Per ipotesi f è continua in [a, b]", ""), ("Per il teorema di Weierstrass ha massimo", ""))
c = verifica(teoria, "", "")
check("tutti i passaggi sono dichiarati non verificabili", stati(teoria) == [NON_VERIFICABILE] * 2)
check("e non c'è niente da far rifare al modello", not c.difetti and c.coerente is None)
check("un parametro non è un errore: non verificabile",
      V.confronta("a x + b = 0", "x = -b/a")[0] == V.IGNOTO)


# ══════════════════════════════════════════════════════════════════════
print("\n6. Il giro vero: una sola richiesta di rifare la catena")
# ══════════════════════════════════════════════════════════════════════
SBAGLIATA = [{"spiegazione": "Somma -1 e prodotto -2", "espressione": "(x-2)(x+1)<0", "a_parte": False},
             {"spiegazione": "Fra le radici", "espressione": "-1<x<2", "a_parte": False}]
GIUSTA = [{"spiegazione": "Tutto a primo membro", "espressione": "x^2+x-2<0", "a_parte": False},
          {"spiegazione": "Somma 1 e prodotto -2", "espressione": "(x+2)(x-1)<0", "a_parte": False},
          {"spiegazione": "Fra le radici", "espressione": "-2<x<1", "a_parte": False}]
richieste: list[dict[str, Any]] = []


def modello(*risposte: list[dict[str, Any]]):  # type: ignore[no-untyped-def]
    coda = list(risposte)

    def finto(motore: str, parti: list, schema: Any, forma: str, temperatura: float, veloce: bool,
              **_k: Any) -> dict[str, Any]:
        richieste.append({"prompt": parti[-1], "veloce": veloce})
        return {"esercizi": [{"numero": "1", "svolgimento": coda.pop(0), "risultato": "?"}]}
    return finto


def esercizio() -> C.Esercizio:
    es = C.Esercizio("1118", "1", "x^2+x-2<0", trovato=True,
                     conti=[{"punto": "", "azione": "disequazione", "espressione": "x^2+x-2<0"}])
    return C.calcola_esercizio(es)


vero_chiedi = C.chiedi_json
try:
    # a) sbagliata, poi giusta
    richieste.clear()
    C.chiedi_json = modello(SBAGLIATA, GIUSTA)  # type: ignore[assignment]
    es = esercizio()
    C.scrivi_e_verifica([es], "matematica")
    check("la catena sbagliata si richiede una volta, e la seconda è giusta",
          len(richieste) == 2 and all(p.stato == VERIFICATO for p in es.svolgimento) and es.coerenza is True,
          str(stati(es.svolgimento)))
    check("alla seconda richiesta il modello sa quale passaggio non tornava",
          "LA STESURA PRECEDENTE" in richieste[1]["prompt"] and "(x-2)(x+1)<0" in richieste[1]["prompt"])
    check("e ragiona a lungo, non di corsa", richieste[0]["veloce"] is True and richieste[1]["veloce"] is False)

    # b) sbagliata due volte: si scrive com'è, segnata, e lo si dice
    richieste.clear()
    C.chiedi_json = modello(SBAGLIATA, SBAGLIATA)  # type: ignore[assignment]
    sbagliato = esercizio()
    C.scrivi_e_verifica([sbagliato], "matematica")
    check("UNA sola richiesta in più, non di più", len(richieste) == 2, f"({len(richieste)} richieste)")
    check("la catena non si cancella", len(sbagliato.svolgimento) == 2
          and sbagliato.svolgimento[0].stato == NON_VERIFICATO)
    check("il risultato resta quello del calcolatore", sbagliato.risultato == "-2 < x < 1", sbagliato.risultato)

    # c) il risultato è giusto ma la catena non ci arriva
    richieste.clear()
    storta = [{"spiegazione": "Tutto a primo membro", "espressione": "x^2+x-2<0"},
              {"spiegazione": "Quindi", "espressione": "-2<x<=1"}]      # l'estremo sbagliato
    C.chiedi_json = modello(storta, storta)  # type: ignore[assignment]
    incoerente = esercizio()
    C.scrivi_e_verifica([incoerente], "matematica")
    check("se la catena non arriva al risultato, è non verificato anche se il risultato è giusto",
          incoerente.coerenza is False and incoerente.svolgimento[1].stato == NON_VERIFICATO,
          incoerente.incoerenza[:80])

    # d) la proposta della lettura: risultato giusto, passaggi no
    proposta = esercizio()
    proposta.proposta, proposta.risultato_proposto = C.passi_da(SBAGLIATA[:1] + GIUSTA[2:]), "-2<x<1"
    check("la proposta col risultato giusto viene accettata dal confronto del risultato",
          C.accetta_proposta(proposta))
    proposta.tentativi = 1
    controllo = C.verifica_passaggi(proposta)
    check("ma i suoi passaggi non tornano, e si sa quale", bool(controllo.difetti)
          and proposta.svolgimento[0].stato == NON_VERIFICATO)

    # d2) la seconda stesura con i modelli pieni: non si aspetta
    richieste.clear()
    prima_risposta = modello(SBAGLIATA)

    def pieno_alla_seconda(*a: Any, **k: Any) -> dict[str, Any]:
        if richieste:
            richieste.append({"prompt": "pieno", "veloce": k.get("veloce"), "paziente": k.get("paziente")})
            raise C.ModelliOccupati("tutti pieni")
        return prima_risposta(*a, **k)
    C.chiedi_json = pieno_alla_seconda  # type: ignore[assignment]
    pieno = esercizio()
    t0 = time.perf_counter()
    C.scrivi_e_verifica([pieno], "matematica")
    check("se alla seconda stesura i modelli sono pieni, non si aspetta: resta la prima, segnata",
          time.perf_counter() - t0 < 5 and richieste[-1].get("paziente") is False
          and pieno.svolgimento[0].stato == NON_VERIFICATO and not pieno.problema,
          f"({time.perf_counter() - t0:.1f} s)")

    # e) teoria: nessuna richiesta in più
    richieste.clear()
    C.chiedi_json = modello([{"spiegazione": "Per ipotesi f è continua", "espressione": ""}])  # type: ignore[assignment]
    teorico = C.Esercizio("1118", "1", "Dimostra che f ha massimo", trovato=True, conti=[])
    C.calcola_esercizio(teorico)
    C.scrivi_e_verifica([teorico], "matematica")
    check("un esercizio di teoria non si richiede", len(richieste) == 1
          and teorico.svolgimento[0].stato == NON_VERIFICABILE)
finally:
    C.chiedi_json = vero_chiedi  # type: ignore[assignment]


# ══════════════════════════════════════════════════════════════════════
print("\n7. Nel Word, nel PDF e a voce")
# ══════════════════════════════════════════════════════════════════════
cartella = Path(tempfile.mkdtemp(prefix="void_test_passaggi_"))
percorso, pdf = C.scrivi_documento([es, sbagliato, teorico], "matematica", "pag 1118 n 1", None, cartella)
from docx import Document  # noqa: E402

testo = "\n".join(p.text for p in Document(str(percorso)).paragraphs)
check("i tre casi si distinguono nel Word",
      "✓" in testo and "⚠ passaggio non verificato" in testo and "(non verificabile)" in testo)
check("il passaggio sbagliato ha il suo contrassegno e il perché",
      "⚠ Passaggio 1 non verificato:" in testo and "Ricontrollalo" in testo)
check("la nota dice che è rimasto sbagliato anche dopo la seconda stesura",
      "anche dopo una seconda stesura" in testo)
check("c'è la legenda", "Passaggi: ✓ verificato con il calcolo simbolico" in testo)
check("le formule si leggono come sul quaderno", "(x+2)(x-1) < 0" in testo or "(x+2)(x-1)<0" in testo,
      [r for r in testo.splitlines() if "Somma 1" in r][:1].__str__())
check("i numeri dei passaggi ricominciano a ogni esercizio", testo.count("1. ") >= 3)
check("e c'è anche il PDF", pdf is not None and pdf.exists() and pdf.stat().st_size > 1000)
righe = C.righe_documento([incoerente], "matematica", "", None)
check("la catena che non arriva al risultato è scritta nel file",
      any(t == "nota_errore" and "non arriva al risultato" in x for t, x in righe))

detto = C._passaggi_detti([es, sbagliato, incoerente, teorico])
check("a voce: quanti verificati e quanti non verificabili",
      "4 verificati" in detto and "1 non verificabile" in detto, detto[:90])
check("a voce: quali non tornano", "passaggi non verificati in 1 (passaggio 1, 2)" in detto, detto)
check("a voce: chi non arriva al risultato", "i passaggi non arrivano al risultato" in detto)


# ══════════════════════════════════════════════════════════════════════
print("\n7b. La spiegazione nel file: una formula sola, il metodo, niente passaggi di servizio")
# ══════════════════════════════════════════════════════════════════════
# L'esercizio 340 di pag 1182, con i passaggi come li aveva scritti il
# modello per i compiti del 2026-09-25: ogni formula compariva due volte
# ("…: |x²−4x|=5.:  |x²-4x|=5") e il primo passaggio era "Scrivo
# l'equazione nella notazione lineare".
vero = C.Esercizio("1182", "340", "|x^2-4x|-5=0", trovato=True, verificato=True,
                   risultato="x = -1  oppure  x = 5",
                   metodo="È un'equazione con un valore assoluto uguale a un numero positivo: |A| = k "
                          "equivale ad A = k oppure A = −k. Errore tipico: dimenticare il caso negativo.")
vero.svolgimento = [
    Passo("Scrivo l'equazione nella notazione lineare: |x²−4x|−5=0.", "|x^2-4x|-5=0"),
    Passo("Isolo il valore assoluto portando 5 al secondo membro: |x²−4x|=5.", "|x^2-4x|=5"),
    Passo("Un valore assoluto vale 5 quando l'argomento vale 5 oppure −5", "x^2-4x=5 ∨ x^2-4x=-5"),
    Passo("Le soluzioni sono quelle del primo caso", "x=-1 ∨ x=5"),
]
for passo in vero.svolgimento:
    passo.stato = VERIFICATO
righe = C.righe_documento([vero], "matematica", "pag 1182 n 340", None)
testi = [x for _, x in righe]
check("il passaggio di servizio sul testo non si stampa", not any("notazione lineare" in x for x in testi))
check("e i passaggi ripartono da 1", any(x.startswith("1. Isolo il valore assoluto") for x in testi))
check("una formula già scritta in fondo alla spiegazione non si ripete",
      sum("|x²-4x|=5" in x or "|x²−4x|=5" in x for x in testi) == 1, str([x for x in testi if "=5" in x]))
check("altrimenti la formula sta sotto, da sola, col segno della verifica",
      ("passo", "2. Un valore assoluto vale 5 quando l'argomento vale 5 oppure −5") in righe
      and ("formula_ok", "x²-4x=5 ∨ x²-4x=-5") in righe, str(righe[-8:]))
tipi = [tipo for tipo, _ in righe]
check("c'è il come si ragiona, prima dello svolgimento", tipi.index("metodo") < tipi.index("sottosezione"))
check("un sistema si scrive con la graffa",
      C.formula_leggibile("(x<-1/3 ; 3-x=-2x-1) ∨ (x>=1 ; x+1=4x+1)")
      == "{ x<-1/3 ; 3-x=-2x-1 } ∨ { x≥1 ; x+1=4x+1 }"
      and C.formula_leggibile("x<=2 ; x^2=4") == "{ x≤2 ; x²=4 }",
      C.formula_leggibile("(x<-1/3 ; 3-x=-2x-1) ∨ (x>=1 ; x+1=4x+1)"))
letto_male = C.Esercizio("1182", "340", "|x^2-4x|-5=0", trovato=True)
letto_male.svolgimento = [Passo("Scrivo l'equazione", "|x^2-4x|-6=0"), Passo("Quindi", "x=-1 ∨ x=5")]
letto_male.svolgimento[0].stato = NON_VERIFICATO
check("ma un primo passaggio non verificato si stampa sempre", len(C.passi_mostrati(letto_male)) == 2)

# Nella prova vera del 2026-09-24 il modello scriveva piu' conti in una
# formula ("2x+x = 6-1 => 3x = 5 => x = 5/3"): si legge, ma non si controlla,
# e nel 410 erano non verificabili 7 passaggi su 8. Adesso gli si chiede una
# formula per passaggio, e i conti di un caso come conti a parte, che il
# verificatore segue uno dopo l'altro.
check("«=>» si stampa come sul quaderno",
      C.formula_leggibile("2x+x=6-1 => 3x=5 => x=5/3") == "2x+x=6-1 ⇒ 3x=5 ⇒ x=5/3"
      and C.leggibile("x>=2 => x>1") == "x≥2 ⇒ x>1", C.leggibile("x>=2 => x>1"))
check("al modello si chiede una formula per passaggio, e i casi a parte",
      "UNA formula sola" in C._REGOLE_PASSAGGI and "dentro un CASO sono a parte" in C._REGOLE_PASSAGGI)
casi = catena(
    ("", "|2x+1|=|6-x|"),
    ("|A| = |B| equivale ad A = B oppure A = -B", "2x+1=6-x ∨ 2x+1=-(6-x)"),
    ("Primo caso", "2x+1=6-x", True),
    ("Porto le x a sinistra", "3x=5", True),
    ("Divido per 3", "x=5/3", True),
    ("Secondo caso: tolgo la parentesi", "2x+1=-6+x", True),
    ("Porto le x a sinistra", "x=-7", True),
    ("Unisco le soluzioni dei due casi", "x=5/3 ∨ x=-7"),
)
c = verifica(casi, "|2x+1|=|6-x|", "x = -7  oppure  x = 5/3")
check("i conti dentro un caso si verificano uno dopo l'altro",
      [casi[i].stato for i in (3, 4, 6)] == [VERIFICATO] * 3, str(stati(casi)))
# La retta divisa in intervalli, scritta nella catena e non a parte: cosi'
# l'ha scritta Gemini vero per il 410, e risultava "⚠ non verificato".
intervalli = catena(
    ("Gli argomenti si annullano in x=1 e x=-1/3: divido la retta in tre intervalli", "x<-1/3 ∨ -1/3<=x<1 ∨ x>=1"),
    ("Primo intervallo: cambio segno a tutti e due", "2-(x-1)=x-(3x+1)", True),
    ("Risolvo", "x=-4", True),
    ("Unisco le soluzioni accettabili", "x=-4 ∨ x=2/5"),
)
ci = verifica(intervalli, "2+|x-1|=x+|3x+1|", "x = -4  oppure  x = 2/5")
check("la divisione della retta in intervalli non è un errore",
      intervalli[0].stato == NON_VERIFICABILE and "intervalli" in intervalli[0].perche and not ci.difetti
      and intervalli[3].stato == VERIFICATO and ci.coerente is True, str(stati(intervalli)))
check("ma una soluzione sbagliata scritta a intervalli resta un errore",
      V.confronta("2+|x-1|=x+|3x+1|", "x<-4 ∨ x>2/5")[0] == V.DIVERSI)
check("e l'unione dei casi torna al problema, fino al risultato",
      casi[1].stato == VERIFICATO and casi[7].stato == VERIFICATO and c.coerente is True and not c.difetti,
      str(stati(casi)))

cartella_2 = Path(tempfile.mkdtemp(prefix="void_test_spiegazione_"))
percorso_2, pdf_2 = C.scrivi_documento([vero], "matematica", "pag 1182 n 340", None, cartella_2)
testo_2 = "\n".join(p.text for p in Document(str(percorso_2)).paragraphs)
check("nel Word: il come si ragiona, e la formula sotto la spiegazione",
      "Come si ragiona: È un'equazione" in testo_2 and "\nx²-4x=5 ∨ x²-4x=-5  ✓" in testo_2, testo_2[-400:])
check("e il PDF si scrive con le righe nuove", pdf_2 is not None and pdf_2.stat().st_size > 1000)

detto = C._spiegazioni_dette([vero])
check("a voce, per spiegarlo se lo chiede: metodo e risultato",
      "Per spiegarli" in detto and "Esercizio 340 (pagina 1182): È un'equazione" in detto
      and "Risultato: x = -1  oppure  x = 5." in detto, detto)
check("e il prompt dice di non leggerlo subito", "Per spiegarli" in Path("core/prompt.txt").read_text(encoding="utf-8"))
check("il metodo si chiede al modello, ed è obbligatorio nello svolgimento",
      "'metodo'" in C._ISTRUZIONI_SOLUZIONE.format(quali="", materia="", indicazioni="", esercizi="",
                                                    regole_passaggi=C._REGOLE_PASSAGGI,
                                                    regola_metodo=C._REGOLA_METODO)
      and '"metodo"' in C._FORMA_SOLUZIONI)


# ══════════════════════════════════════════════════════════════════════
print("\n8. I tempi")
# ══════════════════════════════════════════════════════════════════════
# Esercizi del tipo di pag 1118-1119 (disequazioni intere e fratte), con
# catene come quelle che scrive il modello: quanto costa verificarle.
esempi = [
    ("x^4-5x^2+4>0", ["(x^2-1)(x^2-4)>0", "(x-1)(x+1)(x-2)(x+2)>0", "x<-2 ∨ -1<x<1 ∨ x>2"]),
    ("(x^2-9)/(x-1)>=0", ["(x-3)(x+3)/(x-1)>=0", "-3<=x<1 ∨ x>=3"]),
    ("x^3-8<=0", ["(x-2)(x^2+2x+4)<=0", "x-2<=0", "x<=2"]),
    ("2x^2-3x-2>0", ["(2x+1)(x-2)>0", "x<-1/2 ∨ x>2"]),
    ("(x+1)/(x^2-4)<0", ["(x+1)/((x-2)(x+2))<0", "x<-2 ∨ -1<x<2"]),
    ("x^2-6x+9<=0", ["(x-3)^2<=0", "x=3"]),
]
durate = []
non_tornano = []
for testo_es, passi in esempi:
    t0 = time.perf_counter()
    lista = [Passo("", p) for p in passi]
    ctrl = V.verifica_svolgimento(lista, {"": testo_es}, {"": passi[-1]}, VERIFICA.confronta)
    durate.append(time.perf_counter() - t0)
    if any(p.stato != VERIFICATO for p in lista) or ctrl.coerente is not True:
        non_tornano.append(f"{testo_es}: {stati(lista)}")
media = sum(durate) / len(durate)
check("le catene giuste sono tutte verificate", not non_tornano, str(non_tornano))
check("verificare un esercizio costa meno di mezzo secondo in media", media < 0.5,
      f"(media {media * 1000:.0f} ms, massimo {max(durate) * 1000:.0f} ms)")
nuovo = V.Verificatore()
t0 = time.perf_counter()
nuovo.avvia()
check("far partire il processo non ferma chi lo chiede", time.perf_counter() - t0 < 0.2,
      f"({(time.perf_counter() - t0) * 1000:.0f} ms)")
nuovo.chiudi()
VERIFICA.chiudi()

print(f"\n{ok} superati, {fail} falliti")
raise SystemExit(1 if fail else 0)
