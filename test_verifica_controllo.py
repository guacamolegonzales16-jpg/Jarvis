"""
test_verifica_controllo.py
--------------------------
Il controllo indipendente degli esercizi generati (verifica_simulata/controllo.py):

  - una soluzione volutamente sbagliata viene scartata;
  - un template che sbaglia viene rigenerato fino a tre volte, poi segnalato,
    e l'esercizio non finisce nella verifica;
  - se SymPy non riesce a risolvere, l'esercizio si scarta;
  - un passaggio sbagliato (verifica_passaggi) scarta l'esercizio;
  - il risolutore riceve solo il testo, mai la soluzione del template;
  - il processo a parte da' gli stessi esercizi, e oltre il tetto di tempo
    lo si uccide.

    python test_verifica_controllo.py      (oppure pytest)
"""

from __future__ import annotations

import inspect
import random
from dataclasses import fields

import actions.verifica_simulata.controllo as C
from actions.verifica_passaggi import NON_VERIFICATO, Verificatore
from actions.verifica_simulata.generatore import TENTATIVI, genera_verificato, prepara_verifica
from actions.verifica_simulata.lavoratore import prova_nel_lavoratore
from actions.verifica_simulata.modelli import CATALOGO, Bozza, Modello, Problema, costruisci
from core.console import assicura_utf8
from tests._prove import esegui

assicura_utf8()


def _sbagliata(b: Bozza) -> Bozza:
    """La stessa bozza, con un risultato che non è quello giusto."""
    b.risposte = {"": "x > 1000"}
    b.risultato = "x > 1000"
    return b


def test_soluzione_sbagliata_scartata() -> None:
    giusta = costruisci("fratta_trinomio", "medio", 5)
    assert C.controlla(giusta).ok
    esito = C.controlla(_sbagliata(costruisci("fratta_trinomio", "medio", 5)))
    assert not esito.ok and "non coincide" in esito.motivo, esito.motivo


def test_derivata_sbagliata_scartata() -> None:
    b = costruisci("derivata_prodotto", "medio", 2)
    b.risposte = {"": b.risposte[""] + " + 1"}
    esito = C.controlla(b)
    assert not esito.ok and "non coincide" in esito.motivo, esito.motivo


def _finto(nome: str, sbagliati: int) -> Modello:
    """Un template che sbaglia il risultato nei primi `sbagliati` esercizi che costruisce."""
    fatti = [0]

    def costruisci_finto(caso: random.Random, livello: str) -> Bozza:
        vero = CATALOGO["fratta_semplice"].costruisci(caso, livello)
        fatti[0] += 1
        return _sbagliata(vero) if fatti[0] <= sbagliati else vero

    m = Modello(nome, "finto", 1, ("studio_segno",), costruisci_finto)
    CATALOGO[nome] = m
    return m


def test_rigenerato_poi_segnalato() -> None:
    try:
        m = _finto("finto_due_volte", 2)
        bozza, motivi = genera_verificato(m, "medio", random.Random(1), C.prova_modello)
        assert bozza is not None and len(motivi) == 2, motivi
        assert all("non coincide" in mo for mo in motivi), motivi

        m = _finto("finto_sempre", 10 ** 6)
        bozza, motivi = genera_verificato(m, "medio", random.Random(1), C.prova_modello)
        assert bozza is None and len(motivi) == TENTATIVI == 3, motivi

        # In una verifica: i posti restano vuoti e sono segnalati, niente esercizi sbagliati.
        del CATALOGO["finto_due_volte"]
        v = prepara_verifica(["finto"], "medio", 6, seme=3, prova=C.prova_modello)
        assert not v.esercizi and len(v.scartati) == 6, (len(v.esercizi), v.scartati)
        assert all("non coincide" in s for s in v.scartati), v.scartati
    finally:
        CATALOGO.pop("finto_due_volte", None)
        CATALOGO.pop("finto_sempre", None)


def test_sympy_non_risolve() -> None:
    b = costruisci("fratta_semplice", "medio", 1)
    for testo in ("sin(x) > x/3", "e^x + x^3 = sin(x) + 5"):
        b.problema = Problema("relazione", {"espressione": testo})
        esito = C.controlla(b)
        assert not esito.ok and "SymPy non riesce" in esito.motivo, (testo, esito.motivo)
    b.problema = Problema("tipo_inventato", {})
    assert "SymPy non riesce" in C.controlla(b).motivo


def test_passaggio_sbagliato_scartato() -> None:
    b = costruisci("fratta_trinomio", "medio", 5)
    primo = b.passi[0]
    # Il segno sbagliato nella scomposizione: il risultato resta giusto, il passaggio no.
    primo.espressione = primo.espressione.replace("x - ", "x + ", 1) if "x - " in primo.espressione \
        else primo.espressione.replace("x + ", "x - ", 1)
    esito = C.controlla(b)
    assert not esito.ok and "passaggi che non tornano" in esito.motivo, esito.motivo
    assert primo.stato == NON_VERIFICATO, primo.stato


def test_risolutore_vede_solo_il_testo() -> None:
    parametri = list(inspect.signature(C.risolvi_problema).parameters)
    assert parametri == ["problema"], parametri
    assert {f.name for f in fields(Problema)} == {"tipo", "dati"}
    visti: list[object] = []
    vero = C.risolvi_problema

    def spia(problema: Problema) -> dict:
        visti.append(problema)
        return vero(problema)

    C.risolvi_problema = spia  # type: ignore[assignment]
    try:
        for id_ in CATALOGO:
            b = costruisci(id_, "medio", 0)
            C.controlla(b)
            assert isinstance(visti[-1], Problema) and not hasattr(visti[-1], "risposte"), id_
            # E nei dati del testo la soluzione non c'e'.
            assert b.risultato not in b.problema.dati.values(), (id_, b.risultato)
    finally:
        C.risolvi_problema = vero  # type: ignore[assignment]


def test_nel_processo_a_parte() -> None:
    r = prova_nel_lavoratore("fratta_semplice", "medio", 3)
    assert r["ok"], r
    qui = C.prova_modello("fratta_semplice", "medio", 3)
    assert (r["bozza"]["testo"], r["bozza"]["risultato"]) == (qui["bozza"]["testo"], qui["bozza"]["risultato"])


def test_tetto_di_tempo() -> None:
    stretto = Verificatore(tetto_s=0.05, modulo="actions.verifica_simulata.lavoratore")
    try:
        r, perche = stretto.richiedi({"modello": "edo_secondo_ordine", "livello": "difficile", "seme": 1})
        assert r is None and "più di 0.05 secondi" in perche, (r, perche)
        assert stretto.riavvii == 1
        r, _ = stretto.richiedi({"modello": "fratta_semplice", "livello": "medio", "seme": 1}, tetto_s=30)
        assert r is not None and r["ok"], r
    finally:
        stretto.chiudi()


if __name__ == "__main__":
    esegui(globals())
