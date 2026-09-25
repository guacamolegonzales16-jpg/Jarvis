"""
actions/verifica_simulata/strumento.py
--------------------------------------
Lo strumento che Gemini chiama: prepara, registra_errori, cancella_scheda,
mostra_scheda. Le risposte sono frasi per il modello, che le dice a voce.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from actions.verifica_simulata.argomenti import TIPI_ERRORE, ArgomentoNonSupportato, nome_argomenti, riconosci_argomento
from actions.verifica_simulata.scheda import (
    SchedaError,
    carica,
    cancella,
    errori_frequenti,
    nome_valido,
    numeri_da,
    registra_errori,
    registra_verifica,
    riassunto,
)

_LIVELLI_DETTI = {"facile": "facile", "base": "facile", "semplice": "facile", "medio": "medio", "media": "medio",
                  "intermedio": "medio", "normale": "medio", "difficile": "difficile", "avanzato": "difficile",
                  "alto": "difficile"}


def _scrivi_log(player: Any, testo: str) -> None:
    if player is not None:
        try:
            player.write_log(testo[:90])
        except Exception:
            pass


def _studente(args: dict[str, Any], obbligatorio: bool) -> str:
    detto = str(args.get("studente") or "").strip()
    if not detto:
        if obbligatorio:
            raise SchedaError("Mi serve il nome dello studente: di chi è la scheda?")
        return ""
    return nome_valido(detto)


def _prepara(args: dict[str, Any], player: Any) -> str:
    from actions.verifica_simulata.documento import scrivi_pdf_verifica
    from actions.verifica_simulata.generatore import prepara_verifica

    argomenti = riconosci_argomento(str(args.get("argomento") or ""))
    livello = _LIVELLI_DETTI.get(str(args.get("livello") or "medio").strip().lower(), "medio")
    try:
        numero = int(args["numero"]) if str(args.get("numero") or "").strip() else None
    except (TypeError, ValueError):
        numero = None
    nome = _studente(args, obbligatorio=False)
    errori = errori_frequenti(carica(nome)) if nome else []
    _scrivi_log(player, f"[Verifica] {nome_argomenti(argomenti)}, {livello}" + (f", per {nome}" if nome else ""))

    verifica = prepara_verifica(argomenti, livello, numero, errori=errori)
    if not verifica.esercizi:
        return ("NON HO PREPARATO LA VERIFICA: nessun esercizio ha superato il controllo indipendente. Dillo "
                "all'utente e non inventare esercizi. Motivo: " + "; ".join(verifica.scartati)[:300])
    testo, soluzioni = scrivi_pdf_verifica(verifica, nome, date.today())
    if nome:
        registra_verifica(nome, verifica.argomenti, verifica.livello,
                          [list(b.tipi_errore) for b in verifica.esercizi])

    n = len(verifica.esercizi)
    frasi = [f"Verifica simulata pronta{' per ' + nome if nome else ''}: {n} esercizi di "
             f"{nome_argomenti(argomenti).lower()}, livello {livello}, in ordine di difficoltà. Ogni risultato è "
             "stato ricalcolato con il calcolo simbolico partendo dal solo testo, e coincide."]
    if verifica.ripasso:
        sul_ripasso = sum(1 for b in verifica.esercizi if set(b.tipi_errore) & set(verifica.ripasso))
        frasi.append(f"{sul_ripasso} esercizi su {n} allenano gli errori registrati nella scheda: "
                     + "; ".join(TIPI_ERRORE[t] for t in verifica.ripasso) + ".")
    if verifica.scartati:
        frasi.append(f"Attenzione: {len(verifica.scartati)} esercizi non hanno superato il controllo dopo tre "
                     "tentativi e non li ho messi.")
    frasi.append(f"Ho salvato due PDF in Documenti, cartella «{testo.parent.name}»: il testo «{testo.name}» e le "
                 f"soluzioni «{soluzioni.name}». Non li apro: di' all'utente dove sono.")
    if nome:
        frasi.append(f"Dopo la correzione l'utente può dirti quali esercizi ha sbagliato {nome} (per esempio "
                     f"«{nome} ha sbagliato il 3 e il 5»): li segno nella scheda.")
    return " ".join(frasi)


def _registra(args: dict[str, Any], _player: Any = None) -> str:
    nome = _studente(args, obbligatorio=True)
    numeri = numeri_da(args.get("esercizi"))
    tipo = str(args.get("tipo") or "").strip()
    scheda, contati = registra_errori(nome, numeri, tipo)
    ultima = scheda["verifiche"][-1]
    if not contati:
        return (f"Gli esercizi {', '.join(map(str, numeri))} della verifica del {ultima['data']} erano già segnati "
                f"nella scheda di {nome}: non li ho contati due volte.")
    tipi = sorted(set(contati), key=contati.index)
    return (f"Segnato nella scheda di {nome}: esercizi {', '.join(map(str, numeri))} della verifica del "
            f"{ultima['data']}. Errori contati: " + "; ".join(TIPI_ERRORE[t] for t in tipi) + ". Nella prossima "
            "verifica almeno metà degli esercizi allenerà gli errori più frequenti.")


def _cancella(args: dict[str, Any], _player: Any = None) -> str:
    nome = _studente(args, obbligatorio=True)
    if cancella(nome):
        return f"Ho cancellato la scheda di {nome}: argomenti, errori e date non ci sono più."
    return f"Non c'era nessuna scheda di {nome}."


def _mostra(args: dict[str, Any], _player: Any = None) -> str:
    nome = _studente(args, obbligatorio=True)
    scheda = carica(nome)
    return riassunto(scheda) if scheda else f"Non c'è nessuna scheda di {nome}."


_AZIONI = {"prepara": _prepara, "registra_errori": _registra, "cancella_scheda": _cancella,
           "mostra_scheda": _mostra}


def esegui(args: dict[str, Any], player: Any = None) -> str:
    azione = str(args.get("action") or "prepara").strip().lower()
    funzione = _AZIONI.get(azione)
    if funzione is None:
        return f"Non conosco l'azione «{azione}». So fare: {', '.join(_AZIONI)}."
    try:
        return funzione(args, player)
    except ArgomentoNonSupportato as e:
        return f"NON HO PREPARATO NIENTE: {e} Dillo all'utente, senza proporre esercizi inventati."
    except SchedaError as e:
        return str(e)
    except RuntimeError as e:
        if type(e).__name__ != "DocumentoError":       # documento.py si importa solo quando serve
            raise
        return f"NON HO SCRITTO I PDF: {e}."

