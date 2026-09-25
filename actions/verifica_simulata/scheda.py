"""
actions/verifica_simulata/scheda.py
-----------------------------------
La scheda di uno studente: un file JSON per nome, in memory/studenti/.

COSA C'E', E SOLO QUELLO
Il nome di battesimo, gli argomenti svolti, i tipi di errore con quante
volte e quando, e le date delle verifiche. Per ogni verifica si tengono i
tipi di errore di ogni esercizio, nell'ordine: senza, "Luca ha sbagliato il
3 e il 5" non si potrebbe tradurre in errori. Niente testi, niente
risultati, niente voti, niente cognomi: sono dati di un'altra persona
(spesso un minorenne), e si tiene il minimo che serve alla verifica dopo.
La cartella e' fuori da git, e la scheda si cancella con una parola
(cancella_scheda, dopo un sì a voce: core/azioni_irreversibili.py).

A COSA SERVE
Alla verifica successiva meta' degli esercizi allena gli errori piu'
frequenti (generatore.py).
"""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

from actions.verifica_simulata.argomenti import ARGOMENTI, TIPI_ERRORE

_RADICE = Path(__file__).resolve().parent.parent.parent
# I test la spostano in una cartella usa e getta, in testa al file.
CARTELLA_SCHEDE = _RADICE / "memory" / "studenti"
VERSIONE = 1
# Oltre queste verifiche le piu' vecchie si dimenticano: gli errori contati restano.
VERIFICHE_TENUTE = 20

_LUCCHETTO = threading.Lock()


class SchedaError(ValueError):
    """Qualcosa che non va nella richiesta: il messaggio e' per l'utente."""


def nome_valido(detto: str) -> str:
    """Solo il nome di battesimo, con l'iniziale maiuscola. Un cognome non entra."""
    t = str(detto or "").strip()
    if not t:
        raise SchedaError("Mi serve il nome dello studente.")
    if len(t.split()) > 1:
        raise SchedaError("Nella scheda tengo solo il nome di battesimo: dimmi solo quello, per esempio «Luca».")
    if not re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'-]{0,29}", t):
        raise SchedaError(f"«{t[:30]}» non sembra un nome.")
    return t[0].upper() + t[1:].lower()


def percorso(nome: str) -> Path:
    chiave = unicodedata.normalize("NFKD", nome_valido(nome)).encode("ascii", "ignore").decode().lower()
    chiave = re.sub(r"[^a-z]", "", chiave)
    if not chiave:
        raise SchedaError(f"«{nome}» non sembra un nome.")
    return CARTELLA_SCHEDE / f"{chiave}.json"


def carica(nome: str) -> dict[str, Any] | None:
    try:
        dati = json.loads(percorso(nome).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise SchedaError(f"La scheda di {nome_valido(nome)} non si legge ({type(e).__name__}).") from e
    return dati if isinstance(dati, dict) else None


def _salva(scheda: dict[str, Any]) -> None:
    from config import scrivi_json_atomico

    scrivi_json_atomico(percorso(scheda["nome"]), scheda)


def _nuova(nome: str, oggi: str) -> dict[str, Any]:
    return {"versione": VERSIONE, "nome": nome_valido(nome), "creata": oggi, "aggiornata": oggi,
            "argomenti": {}, "errori": {}, "verifiche": []}


def registra_verifica(nome: str, argomenti: list[str], livello: str, tipi_per_esercizio: list[list[str]],
                      giorno: date | None = None) -> dict[str, Any]:
    """Aggiunge una verifica alla scheda (e crea la scheda se non c'e')."""
    oggi = (giorno or date.today()).isoformat()
    with _LUCCHETTO:
        scheda = carica(nome) or _nuova(nome, oggi)
        for a in argomenti:
            if a in ARGOMENTI:
                date_arg = scheda["argomenti"].setdefault(a, [])
                if oggi not in date_arg:
                    date_arg.append(oggi)
        scheda["verifiche"].append({"data": oggi, "argomenti": [a for a in argomenti if a in ARGOMENTI],
                                    "livello": livello,
                                    "esercizi": [[t for t in tipi if t in TIPI_ERRORE] for tipi in tipi_per_esercizio],
                                    "sbagliati": []})
        scheda["verifiche"] = scheda["verifiche"][-VERIFICHE_TENUTE:]
        scheda["aggiornata"] = oggi
        _salva(scheda)
        return scheda


_ORDINALI = {"primo": 1, "secondo": 2, "terzo": 3, "quarto": 4, "quinto": 5, "sesto": 6, "settimo": 7,
             "ottavo": 8, "uno": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7, "otto": 8}


def numeri_da(detto: Any) -> list[int]:
    """"3 e 5", "3, 5", [3, 5], "il terzo e il quinto" → [3, 5]."""
    if isinstance(detto, (list, tuple)):
        testo = " ".join(str(v) for v in detto)
    else:
        testo = str(detto or "")
    fuori = [int(n) for n in re.findall(r"\d+", testo)]
    fuori += [v for parola, v in _ORDINALI.items() if re.search(rf"\b{parola}\b", testo.lower())]
    return sorted(set(fuori))


def registra_errori(nome: str, numeri: list[int], tipo: str = "",
                    giorno: date | None = None) -> tuple[dict[str, Any], list[str]]:
    """Dopo la correzione: gli esercizi sbagliati dell'ultima verifica diventano errori contati.

    Con `tipo` si conta solo quel tipo di errore; senza, tutti quelli che
    quegli esercizi allenano. Un esercizio gia' segnato non si conta due
    volte. Restituisce la scheda e i tipi contati.
    """
    oggi = (giorno or date.today()).isoformat()
    if tipo and tipo not in TIPI_ERRORE:
        raise SchedaError(f"«{tipo}» non è un tipo di errore che conosco.")
    with _LUCCHETTO:
        scheda = carica(nome)
        if scheda is None or not scheda.get("verifiche"):
            raise SchedaError(f"Non ho verifiche registrate per {nome_valido(nome)}: prima ne preparo una.")
        ultima = scheda["verifiche"][-1]
        quanti = len(ultima["esercizi"])
        fuori = [n for n in numeri if not 1 <= n <= quanti]
        if not numeri or fuori:
            raise SchedaError(f"L'ultima verifica di {scheda['nome']} ({ultima['data']}) ha gli esercizi da 1 a "
                              f"{quanti}" + (f": il {', '.join(map(str, fuori))} non c'è." if fuori else "."))
        contati: list[str] = []
        for n in numeri:
            if n in ultima["sbagliati"]:
                continue
            ultima["sbagliati"].append(n)
            for t in ([tipo] if tipo else ultima["esercizi"][n - 1]):
                voce = scheda["errori"].setdefault(t, {"volte": 0, "date": []})
                voce["volte"] += 1
                if oggi not in voce["date"]:
                    voce["date"].append(oggi)
                contati.append(t)
        ultima["sbagliati"].sort()
        scheda["aggiornata"] = oggi
        _salva(scheda)
        return scheda, contati


def errori_frequenti(scheda: dict[str, Any] | None, quanti: int = 4) -> list[str]:
    """I tipi di errore piu' frequenti, a parita' i piu' recenti."""
    if not scheda:
        return []
    voci = [(t, v) for t, v in (scheda.get("errori") or {}).items() if t in TIPI_ERRORE and v.get("volte", 0) > 0]
    voci.sort(key=lambda tv: (tv[1]["volte"], max(tv[1].get("date") or [""])), reverse=True)
    return [t for t, _ in voci[:quanti]]


def cancella(nome: str) -> bool:
    """Cancella la scheda. False se non c'era."""
    with _LUCCHETTO:
        try:
            percorso(nome).unlink()
            return True
        except FileNotFoundError:
            return False


def riassunto(scheda: dict[str, Any]) -> str:
    """La scheda detta in poche righe."""
    argomenti = ", ".join(ARGOMENTI[a].lower() for a in scheda.get("argomenti", {}) if a in ARGOMENTI) or "nessuno"
    errori = errori_frequenti(scheda, 5)
    parti = [f"Scheda di {scheda['nome']}: {len(scheda.get('verifiche', []))} verifiche dal {scheda.get('creata')}, "
             f"ultima modifica {scheda.get('aggiornata')}.", f"Argomenti svolti: {argomenti}."]
    if errori:
        parti.append("Errori più frequenti: " + "; ".join(
            f"{TIPI_ERRORE[t]} ({scheda['errori'][t]['volte']} volte)" for t in errori) + ".")
    else:
        parti.append("Nessun errore registrato.")
    return " ".join(parti)
