"""
actions/itch_control.py
------------------------
Le vendite dei progetti dell'utente su itch.io (per ora Sfera): quante copie,
quanto incassato, quanti download e quante visite.

UNA RICHIESTA SOLA
GET https://api.itch.io/profile/games, con la chiave API nell'intestazione
(Authorization: Bearer): per ogni progetto dell'utente da' i contatori,
views_count, downloads_count (la demo gratuita compresa), purchases_count,
e earnings, un elenco [{currency, amount in centesimi, amount_formatted}]
che manca finche' non si e' incassato niente.

NIENTE DATI DI CHI COMPRA
Gli acquisti uno per uno (/games/ID/purchases) l'API li da' solo cercando un
compratore per email, e con l'email dentro. Per sapere quante copie e quanto,
i contatori bastano: nessun dato di chi compra passa da V.O.I.D., ne' a
Gemini ne' nel log.

LA CHIAVE
Vale come una password: con quella si legge il profilo e si cambiano le
raccolte. Sta in .env (ITCH_API_KEY, config.SEGRETI) e la mette
setup_itch.py, chiedendola al buio; non si scrive mai in un messaggio.

I guadagni sono quelli che dice itch.io, per valuta: non e' detto che siano
gia' al netto della sua quota, e V.O.I.D. non deve dirlo come se lo fossero.

LO STATO DELLA PAGINA SI DICE SEMPRE, pubblica o no, e la risposta dice che
e' stata letta adesso. Il 2026-09-30 alle 12:57 V.O.I.D. ha detto «la pagina
non e' ancora pubblica» (vero: e' stata pubblicata alle 12:59); alle 15:09,
con la pagina pubblica da due ore, l'ha ripetuto. Il risultato di allora
parlava della pubblicazione solo quando la pagina non lo era, e taceva
quando lo era: con la sessione ripresa, che ricorda tutta la giornata, il
modello si e' tenuto la frase vecchia.
I voti nuovi hanno un gemello qui: actions/vendite_nuove.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

from config import get_config

URL = "https://api.itch.io/profile/games"
TIMEOUT = httpx.Timeout(15.0, connect=10.0)

# I test ci infilano un server finto (httpx.MockTransport): le chiamate
# passano comunque da tutto il percorso vero, intestazione compresa.
_trasporto: httpx.BaseTransport | None = None

# Le valute a voce. Quelle che non sono qui si dicono col codice.
VALUTE = {"USD": "dollari", "EUR": "euro", "GBP": "sterline"}

NON_COLLEGATO = ("itch.io non è collegato: serve la chiave API. Si collega una volta sola, "
                 "lanciando: python setup_itch.py")


class ItchError(Exception):
    """itch.io non ha dato i numeri. Il testo e' per l'utente, senza la chiave."""


class ChiaveRifiutata(ItchError):
    """La chiave non vale (sbagliata, o cancellata dalle impostazioni di itch.io)."""


@dataclass
class Progetto:
    id: str
    titolo: str
    url: str = ""
    pubblicato: bool = True
    pubblicato_il: str = ""        # published_at, in UTC ("2026-09-30T10:59:17Z")
    visite: int = 0
    download: int = 0
    acquisti: int = 0
    guadagni: dict[str, int] = field(default_factory=dict)     # valuta -> centesimi


# ══════════════════════════════════════════════════════════════════════
#  La richiesta
# ══════════════════════════════════════════════════════════════════════

def chiave() -> str:
    return str(get_config().get("itch_api_key") or "").strip()


def collegato() -> bool:
    return bool(chiave())



def _numero(valore: Any) -> int:
    try:
        return max(0, int(valore))
    except (TypeError, ValueError):
        return 0


def _progetto(g: dict[str, Any]) -> Progetto | None:
    if not isinstance(g, dict) or g.get("id") is None:
        return None
    guadagni: dict[str, int] = {}
    for e in g.get("earnings") or []:
        if isinstance(e, dict) and e.get("currency"):
            valuta = str(e["currency"]).upper()
            guadagni[valuta] = _numero(e.get("amount"))
    return Progetto(
        id=str(g["id"]),
        titolo=str(g.get("title") or "senza titolo"),
        url=str(g.get("url") or ""),
        pubblicato=bool(g.get("published", True)),
        pubblicato_il=str(g.get("published_at") or ""),
        visite=_numero(g.get("views_count")),
        download=_numero(g.get("downloads_count")),
        acquisti=_numero(g.get("purchases_count")),
        guadagni=guadagni,
    )


def progetti(chiave_api: str | None = None) -> list[Progetto]:
    """I progetti dell'utente con i loro contatori. Gira in un thread: e' rete.

    Solleva ChiaveRifiutata se itch.io non riconosce la chiave, ItchError se
    risponde male, e lascia passare gli errori di rete di httpx (timeout,
    connessione): quelli li riconosce core/errori_tool, e da li' si riprova.
    """
    valore = chiave_api if chiave_api is not None else chiave()
    if not valore:
        raise ItchError(NON_COLLEGATO)
    with httpx.Client(timeout=TIMEOUT, transport=_trasporto) as client:
        r = client.get(URL, headers={"Authorization": f"Bearer {valore}", "Accept": "application/json"})
    try:
        dati = r.json()
    except ValueError:
        dati = None
    errori = dati.get("errors") if isinstance(dati, dict) else None
    if r.status_code in (401, 403) or (errori and any("key" in str(e).lower() for e in errori)):
        raise ChiaveRifiutata(
            "itch.io non accetta la chiave API: forse è stata cancellata o rigenerata. "
            "Rifalla nelle impostazioni di itch.io (API keys) e rimettila con: python setup_itch.py")
    if r.status_code >= 500:
        raise ItchError(f"itch.io ha un problema suo (errore {r.status_code}): riprova più tardi.")
    if r.status_code >= 400 or errori or not isinstance(dati, (dict, list)):
        raise ItchError(f"itch.io ha risposto in un modo che non conosco (errore {r.status_code}).")
    giochi = dati.get("games", []) if isinstance(dati, dict) else dati
    return [p for p in (_progetto(g) for g in giochi or []) if p is not None]


# ══════════════════════════════════════════════════════════════════════
#  Da dire
# ══════════════════════════════════════════════════════════════════════

def soldi(centesimi: int, valuta: str) -> str:
    """4,99 dollari: con la virgola, come si dice in italiano."""
    importo = f"{centesimi / 100:.2f}".replace(".", ",")
    return f"{importo} {VALUTE.get(valuta, valuta)}"


def guadagni_detti(guadagni: dict[str, int]) -> str:
    voci = [soldi(c, v) for v, c in sorted(guadagni.items()) if c > 0]
    return " e ".join(voci) if voci else "niente"


def copie(n: int) -> str:
    return "1 copia" if n == 1 else f"{n} copie"


MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre",
        "ottobre", "novembre", "dicembre")


def quando_pubblicata(utc: str) -> str:
    """"dal 30 settembre alle 12:59", nell'ora di questo computer; "" se la data non si legge."""
    try:
        d = datetime.fromisoformat(utc.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return ""
    return f" dal {d.day} {MESI[d.month - 1]} alle {d:%H:%M}"


def stato_pagina(p: Progetto) -> str:
    if p.pubblicato:
        return f"La pagina è pubblica{quando_pubblicata(p.pubblicato_il)}."
    return "La pagina NON è ancora pubblica (è in bozza, o visibile solo con il link)."


def riepilogo(elenco: list[Progetto]) -> str:
    """Il risultato dello strumento: un progetto per riga, poi le avvertenze."""
    if not elenco:
        return "Su itch.io non c'è ancora nessun progetto in questo account."
    righe = ["Letto adesso da itch.io: se prima avevi detto qualcosa di diverso, vale questo."]
    for p in elenco:
        vendute = "venduta" if p.acquisti == 1 else "vendute"
        righe.append(f"{p.titolo}: {copie(p.acquisti)} {vendute}, incassati {guadagni_detti(p.guadagni)}; "
                     f"{p.download} download (demo gratuita compresa) e {p.visite} visite alla pagina. "
                     + stato_pagina(p))
    righe.append("Gli incassi sono quelli che dà itch.io: non è detto che siano già al netto della sua "
                 "quota. Dillo così, senza calcolare il netto.")
    return "\n".join(righe)


def itch_control(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    """Lo strumento `itch`: le vendite, di tutti i progetti o di quello nominato."""
    parameters = parameters or {}
    if not collegato():
        return NON_COLLEGATO
    try:
        elenco = progetti()
    except ItchError as e:
        return str(e)
    nome = str(parameters.get("progetto") or "").strip().lower()
    if nome:
        scelti = [p for p in elenco if nome in p.titolo.lower()]
        if not scelti:
            titoli = ", ".join(p.titolo for p in elenco) or "nessuno"
            return f"Su itch.io non c'è un progetto che si chiama «{nome}». I progetti sono: {titoli}."
        elenco = scelti
    return riepilogo(elenco)
