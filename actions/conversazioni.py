"""
actions/conversazioni.py
-------------------------
Lo strumento con cui V.O.I.D. rilegge le vostre conversazioni passate.

Il diario (core/diario.py) registra tutto; questo e' il modo in cui il
modello ci arriva. Serve perche' un assistente che dice "non me lo
ricordo" quando il ricordo c'e', scritto, a due centimetri da lui, e'
peggio di uno che non ricorda niente: fa perdere fiducia in tutto il
resto di quello che dice.
"""

from __future__ import annotations

from core.diario import diario


def _quando(iso: str) -> str:
    """La data in una forma che si possa dire a voce."""
    return iso[:16].replace("T", " alle ")


def _riga(r: dict) -> str:
    chi = "tu" if r["chi"] == "utente" else "V.O.I.D."
    testo = r["testo"].replace("\n", " ")
    return f"  [{_quando(r['quando'])}] {chi}: {testo}"


def conversazioni(parameters: dict, response=None, player=None,
                  session_memory=None) -> str:
    """Cerca nelle conversazioni passate, o ne rilegge le ultime."""
    params = parameters or {}
    azione = (params.get("action") or "cerca").strip().lower()
    query = (params.get("query") or "").strip()

    try:
        limite = int(params.get("limit") or 8)
    except (TypeError, ValueError):
        limite = 8
    limite = max(1, min(30, limite))

    d = diario()
    if player:
        player.write_log(f"[diario] {azione} {query}".strip())

    if d.quante() == 0:
        return ("L'archivio delle conversazioni è vuoto: non avete ancora "
                "parlato, o è la prima volta da quando esiste il diario.")

    if azione in ("recenti", "ultime", "recent"):
        righe = d.recenti(limite)
        if not righe:
            return "Non c'è niente di recente."
        return ("Le ultime battute:\n" + "\n".join(_riga(r) for r in righe))

    if azione in ("quante", "statistiche", "stats"):
        giorni = d.giorni_attivi(60)
        testa = f"Nell'archivio ci sono {d.quante()} battute."
        if not giorni:
            return testa
        elenco = "\n".join(f"  {g}: {n} battute" for g, n in giorni[:14])
        return f"{testa} Per giorno:\n{elenco}"

    # cerca (predefinito)
    if not query:
        return ("Per cercare serve sapere cosa: passa una o più parole "
                "in 'query'.")
    righe = d.cerca(query, limite)
    if not righe:
        return (f"Cercando «{query}» non trovo niente nelle conversazioni "
                "passate. Non vuol dire che non ne abbiate parlato: forse "
                "sono state usate altre parole.")
    return (f"Cercando «{query}» ho trovato {len(righe)} battute:\n"
            + "\n".join(_riga(r) for r in righe))
