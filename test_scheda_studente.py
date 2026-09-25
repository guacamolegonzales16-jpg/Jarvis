"""
test_scheda_studente.py
-----------------------
La scheda dello studente delle verifiche simulate (verifica_simulata/scheda.py):

  - creazione, aggiornamento e cancellazione;
  - dentro c'e' solo quello che serve (nome di battesimo, argomenti, errori,
    date): un cognome non entra, un nome come «../x» nemmeno;
  - "Luca ha sbagliato gli esercizi 3 e 5" diventa errori contati, una volta sola;
  - nella verifica dopo almeno meta' degli esercizi allena quegli errori;
  - lo strumento intero, dal processo a parte ai PDF alla scheda, e il rifiuto
    di un argomento non supportato;
  - cancellare una scheda chiede un sì a voce.

La cartella delle schede e quella dei PDF sono usa e getta, spostate qui in
testa: una prova non scrive mai in memory/studenti.

    python test_scheda_studente.py      (oppure pytest)
"""

from __future__ import annotations

import json
import math
import tempfile
from datetime import date
from pathlib import Path

import actions.verifica_simulata.documento as D
import actions.verifica_simulata.scheda as S
from actions.verifica_simulata import verifica_simulata
from actions.verifica_simulata.argomenti import TIPI_ERRORE
from actions.verifica_simulata.controllo import prova_modello
from actions.verifica_simulata.generatore import prepara_verifica
from core.azioni_irreversibili import trova
from core.console import assicura_utf8
from tests._prove import esegui

assicura_utf8()

# In testa, prima di qualunque chiamata.
_TMP = Path(tempfile.mkdtemp(prefix="scheda_studente_"))
S.CARTELLA_SCHEDE = _TMP / "studenti"
D.cartella_documenti = lambda: _TMP / "Documenti"  # type: ignore[assignment]

_ESERCIZI = [["studio_segno"], ["condizione_esistenza", "studio_segno"], ["verso_disequazione"],
             ["scomposizione"], ["condizione_esistenza"]]


def test_crea_aggiorna_cancella() -> None:
    assert S.carica("Marta") is None
    S.registra_verifica("marta", ["disequazioni_fratte"], "medio", _ESERCIZI, date(2026, 9, 20))
    scheda = S.carica("Marta")
    assert scheda is not None and scheda["nome"] == "Marta" and S.percorso("Marta").exists()
    assert scheda["argomenti"] == {"disequazioni_fratte": ["2026-09-20"]} and scheda["errori"] == {}

    scheda, contati = S.registra_errori("Marta", [2, 5], giorno=date(2026, 9, 22))
    assert contati == ["condizione_esistenza", "studio_segno", "condizione_esistenza"], contati
    assert scheda["errori"]["condizione_esistenza"] == {"volte": 2, "date": ["2026-09-22"]}
    assert scheda["errori"]["studio_segno"]["volte"] == 1
    assert S.errori_frequenti(scheda) == ["condizione_esistenza", "studio_segno"]

    # Detto due volte, non si conta due volte; un tipo detto a voce conta solo lui.
    _, contati = S.registra_errori("Marta", [5])
    assert contati == []
    _, contati = S.registra_errori("Marta", [3], tipo="calcolo_algebrico")
    assert contati == ["calcolo_algebrico"]

    S.registra_verifica("Marta", ["limiti"], "facile", [["forma_indeterminata"]], date(2026, 9, 25))
    scheda = S.carica("Marta")
    assert scheda is not None and len(scheda["verifiche"]) == 2 and "limiti" in scheda["argomenti"]
    assert scheda["aggiornata"] == "2026-09-25" and scheda["creata"] == "2026-09-20"

    assert S.cancella("Marta") is True and not S.percorso("Marta").exists() and S.carica("Marta") is None
    assert S.cancella("Marta") is False


def test_solo_i_dati_che_servono() -> None:
    S.registra_verifica("Luca", ["derivate"], "medio", [["regola_catena"], ["tipo_inventato"]], date(2026, 9, 25))
    S.registra_errori("Luca", [1, 2])
    dati = json.loads(S.percorso("Luca").read_text(encoding="utf-8"))
    assert set(dati) == {"versione", "nome", "creata", "aggiornata", "argomenti", "errori", "verifiche"}, set(dati)
    assert set(dati["verifiche"][0]) == {"data", "argomenti", "livello", "esercizi", "sbagliati"}
    assert set(dati["errori"]) <= set(TIPI_ERRORE), dati["errori"]       # un tipo inventato non entra
    for detto in ("Luca Rossi", "../x", "Lu/ca", "", "x" * 40, "Luca2"):
        try:
            S.nome_valido(detto)
        except S.SchedaError:
            continue
        raise AssertionError(f"«{detto}» accettato come nome")
    assert S.percorso("lUcA").parent == S.CARTELLA_SCHEDE and S.percorso("Niccolò").name == "niccolo.json"
    S.cancella("Luca")


def test_esercizi_fuori_dalla_verifica() -> None:
    S.registra_verifica("Anna", ["limiti"], "medio", _ESERCIZI)
    prima = S.percorso("Anna").read_text(encoding="utf-8")
    for numeri in ([7], [], [0, 2]):
        try:
            S.registra_errori("Anna", numeri)
        except S.SchedaError as e:
            assert "da 1 a 5" in str(e), str(e)
            continue
        raise AssertionError(f"{numeri} accettati")
    assert S.percorso("Anna").read_text(encoding="utf-8") == prima         # scheda invariata
    try:
        S.registra_errori("Nessuno", [1])
    except S.SchedaError:
        pass
    else:
        raise AssertionError("errori registrati senza scheda")
    assert S.numeri_da("3 e 5") == [3, 5] and S.numeri_da([5, "3"]) == [3, 5]
    assert S.numeri_da("il terzo e il quinto") == [3, 5]
    S.cancella("Anna")


def test_meta_sugli_errori() -> None:
    errori = ["condizione_esistenza", "regola_catena"]
    for livello, argomenti in (("medio", ["disequazioni_fratte"]), ("facile", ["derivate"]),
                               ("difficile", ["limiti"])):
        v = prepara_verifica(argomenti, livello, seme=9, errori=errori, prova=prova_modello)
        sul_ripasso = sum(1 for b in v.esercizi if set(b.tipi_errore) & set(errori))
        assert sul_ripasso >= math.ceil(len(v.esercizi) / 2), (argomenti, livello, sul_ripasso, len(v.esercizi))
        assert v.ripasso and set(v.ripasso) <= set(errori), v.ripasso
        d = [b.difficolta for b in v.esercizi]
        assert d == sorted(d), d
    # Senza errori registrati non c'e' quota.
    assert not prepara_verifica(["limiti"], "medio", seme=9, prova=prova_modello).ripasso


def test_strumento_intero() -> None:
    risposta = verifica_simulata({"action": "prepara", "argomento": "disequazioni fratte", "studente": "luca",
                                  "livello": "medio"})
    assert risposta.startswith("Verifica simulata pronta per Luca: 7 esercizi"), risposta
    pdf = sorted((_TMP / "Documenti").rglob("*.pdf"))
    assert len(pdf) == 2 and all("Luca" in p.name for p in pdf), pdf
    scheda = S.carica("Luca")
    assert scheda is not None and len(scheda["verifiche"][-1]["esercizi"]) == 7

    risposta = verifica_simulata({"action": "registra_errori", "studente": "Luca", "esercizi": "3 e 5"})
    assert risposta.startswith("Segnato nella scheda di Luca: esercizi 3, 5"), risposta
    frequenti = S.errori_frequenti(S.carica("Luca"))
    assert frequenti

    risposta = verifica_simulata({"action": "prepara", "argomento": "limiti", "studente": "Luca"})
    assert "allenano gli errori registrati" in risposta, risposta
    assert "Errori più frequenti" in verifica_simulata({"action": "mostra_scheda", "studente": "Luca"})

    # Un argomento non supportato: nessun esercizio inventato, nessun file, nessuna scheda.
    pdf_prima = set((_TMP / "Documenti").rglob("*.pdf"))
    risposta = verifica_simulata({"action": "prepara", "argomento": "trigonometria", "studente": "Giulia"})
    assert risposta.startswith("NON HO PREPARATO NIENTE") and "trigonometria" in risposta, risposta
    assert set((_TMP / "Documenti").rglob("*.pdf")) == pdf_prima and S.carica("Giulia") is None

    assert "solo il nome di battesimo" in verifica_simulata({"action": "prepara", "argomento": "limiti",
                                                             "studente": "Luca Rossi"})
    assert verifica_simulata({"action": "cancella_scheda", "studente": "Luca"}).startswith("Ho cancellato")
    assert S.carica("Luca") is None


def test_dichiarazione_in_main() -> None:
    """Lo strumento è dichiarato a Gemini con le stesse azioni e gli stessi tipi di errore del pacchetto."""
    import ast

    albero = ast.parse(Path("main.py").read_text(encoding="utf-8"))
    dichiarazioni: list[dict] = []
    for n in albero.body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "TOOL_DECLARATIONS":
            dichiarazioni = ast.literal_eval(n.value)      # come test_identity: deve restare un letterale
    d = next(d for d in dichiarazioni if d["name"] == "verifica_simulata")
    proprieta = d["parameters"]["properties"]
    assert proprieta["tipo"]["enum"] == list(TIPI_ERRORE), "i tipi di errore in main.py non sono quelli di argomenti.py"
    assert set(proprieta["action"]["enum"]) == {"prepara", "registra_errori", "mostra_scheda", "cancella_scheda"}


def test_cancellare_chiede_conferma() -> None:
    azione = trova("verifica_simulata", {"action": "cancella_scheda", "studente": "Luca"})
    assert azione is not None and "Luca" in azione.domanda and azione.domanda.endswith("Sì o no?"), azione
    assert trova("verifica_simulata", {"action": "prepara", "argomento": "limiti", "studente": "Luca"}) is None
    assert trova("verifica_simulata", {"action": "registra_errori", "studente": "Luca", "esercizi": "3"}) is None


if __name__ == "__main__":
    esegui(globals())
