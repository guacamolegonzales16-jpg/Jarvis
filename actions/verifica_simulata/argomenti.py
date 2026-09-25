"""
actions/verifica_simulata/argomenti.py
--------------------------------------
Cosa sa preparare una verifica simulata: un elenco chiuso di argomenti e un
vocabolario chiuso di tipi di errore.

PERCHE' CHIUSO
Una verifica su un argomento che i template non coprono si potrebbe solo
inventare, e un esercizio inventato non si verifica: il risultato stampato
nelle soluzioni sarebbe una scommessa. Quindi "trigonometria", "equazioni
esponenziali" o "probabilita'" non si approssimano con l'argomento piu'
vicino: si risponde che non sono supportati. Lo stesso vale per le parole
in piu': "disequazioni goniometriche" non e' "disequazioni" con un
aggettivo di troppo, e' un altro argomento.

I tipi di errore sono chiusi per lo stesso motivo: la scheda dello studente
li conta, e un tipo scritto ogni volta con parole diverse non si conterebbe
mai due volte.
"""

from __future__ import annotations

import re
import unicodedata

# Chiave → come si dice. L'ordine e' quello del programma.
ARGOMENTI: dict[str, str] = {
    "equazioni_fratte": "Equazioni fratte",
    "disequazioni_fratte": "Disequazioni fratte",
    "equazioni_valore_assoluto": "Equazioni con valore assoluto",
    "disequazioni_valore_assoluto": "Disequazioni con valore assoluto",
    "sistemi_lineari": "Sistemi lineari",
    "sistemi_disequazioni": "Sistemi di disequazioni",
    "scomposizioni": "Scomposizioni",
    "prodotti_notevoli": "Prodotti notevoli",
    "rette": "Rette",
    "parabole": "Parabole",
    "circonferenze": "Circonferenze",
    "derivate": "Derivate",
    "integrali": "Integrali",
    "limiti": "Limiti",
    "serie": "Serie",
    "matrici": "Matrici",
    "equazioni_differenziali": "Equazioni differenziali",
}

TIPI_ERRORE: dict[str, str] = {
    "condizione_esistenza": "dimentica le condizioni di esistenza (i valori che annullano un denominatore)",
    "studio_segno": "sbaglia lo studio del segno o la regola dei segni",
    "verso_disequazione": "sbaglia il verso della disequazione (moltiplica per un negativo o per l'incognita)",
    "casi_valore_assoluto": "sbaglia i casi del valore assoluto o non controlla le soluzioni di ogni caso",
    "intersezione_sistema": "sbaglia l'intersezione delle soluzioni di un sistema",
    "calcolo_algebrico": "errori di calcolo: segni, prodotti, frazioni",
    "scomposizione": "non riconosce la scomposizione giusta (raccoglimento, trinomio, Ruffini)",
    "prodotti_notevoli": "sbaglia i prodotti notevoli (doppio prodotto, cubo di binomio)",
    "retta": "sbaglia coefficiente angolare, parallele e perpendicolari o l'equazione della retta",
    "parabola": "sbaglia vertice, asse, intersezioni o tangente della parabola",
    "circonferenza": "sbaglia centro, raggio o equazione della circonferenza",
    "regole_derivazione": "sbaglia le regole di derivazione (potenza, prodotto, quoziente)",
    "regola_catena": "dimentica la derivata della funzione interna (funzione composta)",
    "integrazione": "sbaglia le primitive, la sostituzione o l'integrazione per parti",
    "integrale_definito": "sbaglia il calcolo dell'integrale definito, F(b) − F(a)",
    "forma_indeterminata": "non risolve le forme indeterminate (scomposizione, limiti notevoli, razionalizzazione)",
    "serie": "sbaglia la somma di una serie o lo sviluppo in serie",
    "determinante": "sbaglia il determinante (termini e segni)",
    "matrice_inversa": "sbaglia la matrice inversa o il rango",
    "equazione_caratteristica": "sbaglia l'equazione caratteristica o la forma della soluzione",
    "condizioni_iniziali": "sbaglia il calcolo delle costanti con le condizioni iniziali",
}


class ArgomentoNonSupportato(ValueError):
    """L'argomento chiesto non e' fra quelli che i template coprono: il messaggio lo dice."""


# Come si dicono, senza accenti e in minuscolo. Prima i gruppi (piu' parole),
# poi i singoli: si cerca sempre la frase piu' lunga, cosi' "disequazioni
# fratte" non viene preso come "disequazioni" piu' una parola avanzata.
_TUTTE_LE_EQUAZIONI = ["equazioni_fratte", "equazioni_valore_assoluto", "sistemi_lineari"]
_TUTTE_LE_DISEQUAZIONI = ["disequazioni_fratte", "disequazioni_valore_assoluto", "sistemi_disequazioni"]
_MODI_DI_DIRE: dict[str, list[str]] = {
    "equazioni e disequazioni": _TUTTE_LE_EQUAZIONI + _TUTTE_LE_DISEQUAZIONI,
    "geometria analitica": ["rette", "parabole", "circonferenze"],
    "disequazioni fratte": ["disequazioni_fratte"],
    "disequazioni frazionarie": ["disequazioni_fratte"],
    "equazioni fratte": ["equazioni_fratte"],
    "equazioni frazionarie": ["equazioni_fratte"],
    "disequazioni con valore assoluto": ["disequazioni_valore_assoluto"],
    "disequazioni con il valore assoluto": ["disequazioni_valore_assoluto"],
    "disequazioni in valore assoluto": ["disequazioni_valore_assoluto"],
    "disequazioni con modulo": ["disequazioni_valore_assoluto"],
    "equazioni con valore assoluto": ["equazioni_valore_assoluto"],
    "equazioni con il valore assoluto": ["equazioni_valore_assoluto"],
    "equazioni in valore assoluto": ["equazioni_valore_assoluto"],
    "equazioni con modulo": ["equazioni_valore_assoluto"],
    "sistemi di disequazioni": ["sistemi_disequazioni"],
    "sistemi lineari": ["sistemi_lineari"],
    "sistemi di equazioni": ["sistemi_lineari"],
    "valore assoluto": ["equazioni_valore_assoluto", "disequazioni_valore_assoluto"],
    "prodotti notevoli": ["prodotti_notevoli"],
    "equazioni differenziali": ["equazioni_differenziali"],
    "scomposizioni": ["scomposizioni"],
    "scomposizione": ["scomposizioni"],
    "fattorizzazioni": ["scomposizioni"],
    "fattorizzazione": ["scomposizioni"],
    "rette": ["rette"], "retta": ["rette"],
    "parabole": ["parabole"], "parabola": ["parabole"],
    "circonferenze": ["circonferenze"], "circonferenza": ["circonferenze"],
    "derivate": ["derivate"], "derivata": ["derivate"],
    "integrali": ["integrali"], "integrale": ["integrali"],
    "limiti": ["limiti"], "limite": ["limiti"],
    "serie": ["serie"],
    "matrici": ["matrici"], "matrice": ["matrici"], "determinanti": ["matrici"],
    "sistemi": ["sistemi_lineari", "sistemi_disequazioni"],
    "disequazioni": _TUTTE_LE_DISEQUAZIONI,
    "equazioni": _TUTTE_LE_EQUAZIONI,
}
# Le parole che stanno attorno all'argomento e non ne fanno parte.
_DI_CONTORNO = frozenset("""
e ed o oppure con sulle sugli sui sul sulla su di del della delle dei degli la le il lo i gli un una
in per a tipo esercizi esercizio verifica verifiche simulata simulate argomento argomenti misti misto
tutti tutte anche piu' qualche
""".split())


def _normale(testo: str) -> str:
    t = unicodedata.normalize("NFKD", str(testo or "")).encode("ascii", "ignore").decode().lower()
    t = t.replace("_", " ")
    return re.sub(r"[^a-z' ]+", " ", t)


def riconosci_argomento(detto: str) -> list[str]:
    """Le chiavi di ARGOMENTI dette in `detto`, nell'ordine del programma.

    Solleva ArgomentoNonSupportato se non c'e' niente di riconoscibile o se
    resta una parola che non e' di contorno: "disequazioni goniometriche"
    non diventa "disequazioni".
    """
    testo = f" {_normale(detto)} "
    # Una chiave scritta cosi' com'e' ("disequazioni_fratte") vale.
    trovati: list[str] = []
    for frase in sorted(_MODI_DI_DIRE, key=len, reverse=True):
        schema = re.compile(rf"(?<![a-z]){re.escape(frase)}(?![a-z])")
        if schema.search(testo):
            trovati += _MODI_DI_DIRE[frase]
            testo = schema.sub(" ", testo)
    avanzate = [p for p in testo.split() if p not in _DI_CONTORNO]
    elenco = ", ".join(n.lower() for n in ARGOMENTI.values())
    if avanzate:
        raise ArgomentoNonSupportato(
            f"«{' '.join(avanzate)}» non è fra gli argomenti che so preparare, e non lo invento: "
            f"so fare solo {elenco}.")
    if not trovati:
        raise ArgomentoNonSupportato(f"Non mi hai detto l'argomento. So fare: {elenco}.")
    return [k for k in ARGOMENTI if k in trovati]


def nome_argomenti(chiavi: list[str]) -> str:
    """"Disequazioni fratte", "Rette e parabole", "Limiti, serie e matrici"."""
    nomi = [ARGOMENTI[k] for k in chiavi if k in ARGOMENTI]
    if not nomi:
        return "Matematica"
    nomi = [nomi[0]] + [n.lower() for n in nomi[1:]]
    if len(nomi) == 1:
        return nomi[0]
    return ", ".join(nomi[:-1]) + " e " + nomi[-1]
