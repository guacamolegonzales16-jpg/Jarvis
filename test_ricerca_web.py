"""
test_ricerca_web.py
-------------------
Gli strumenti web_search e deep_investigation (actions/web_search.py)
senza rete: Gemini, la sintesi e DuckDuckGo sono finti. Le regole sul
testo (niente link, niente fonti) le prova test_no_sources.py; i tempi
test_ottimizzazioni.py.

Qui si prova che:
- i gradini: Gemini con la ricerca; se cade, gli estratti di DuckDuckGo
  riscritti; se cade anche la sintesi, gli estratti; senza niente, un
  errore (che errori_tool trasforma per Gemini);
- DuckDuckGo parte insieme a Gemini, non dopo;
- i modi: research piu' a fondo, price col prezzo, compare con le cose
  da confrontare, e compare senza cose diventa una domanda normale;
- l'indagine: quattro ricerche, un angolo che cade passa a DuckDuckGo, la
  sintesi alla fine, e senza sintesi le ricerche cosi' come sono.

Uso:
    python test_ricerca_web.py
"""

from __future__ import annotations

import sys
import threading
import time
import types
from typing import Any

import actions.web_search as W
from core.console import assicura_utf8

assicura_utf8()

ok = fail = 0


def check(label: str, cond: object, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


chieste: list[tuple[str, str]] = []        # (domanda, giudizio) a Gemini con ricerca
sintesi: list[tuple[str, str, str]] = []    # (domanda, materiale, giudizio)
ddg: list[tuple[str, int, float]] = []      # (parole, quanti, quando)
esiti = {"gemini": "risposta di Gemini", "sintesi": "spiegazione dagli estratti",
         "ddg": [{"title": "Titolo", "snippet": "estratto", "url": "https://x.it"}]}


def gemini_finto(domanda: str, giudizio: str | None = None, scadenza: float | None = None) -> str:
    chieste.append((domanda, str(giudizio)))
    e = esiti["gemini"]
    if isinstance(e, Exception):
        raise e
    return str(e)


def sintesi_finta(domanda: str, materiale: str, giudizio: str = "medio", scadenza: float | None = None) -> str:
    sintesi.append((domanda, materiale, giudizio))
    e = esiti["sintesi"]
    if isinstance(e, Exception):
        raise e
    return str(e)


def ddg_finto(parole: str, quanti: int = 6) -> list[dict]:
    ddg.append((parole, quanti, time.monotonic()))
    e = esiti["ddg"]
    if isinstance(e, Exception):
        raise e
    return list(e)  # type: ignore[arg-type]


W._gemini_search = gemini_finto  # type: ignore[assignment]
W._synthesize = sintesi_finta  # type: ignore[assignment]
W.cerca_su_ddg = ddg_finto  # type: ignore[assignment]


def azzera(**come: Any) -> None:
    chieste.clear()
    sintesi.clear()
    ddg.clear()
    esiti.update({"gemini": "risposta di Gemini", "sintesi": "spiegazione dagli estratti",
                  "ddg": [{"title": "Titolo", "snippet": "estratto", "url": "https://x.it"}]})
    esiti.update(come)


print("--- 1. gli estratti ---")
t = W.testo_dei_risultati([{"title": "Litio", "snippet": "un metallo", "url": "https://a.it"},
                           {"title": "", "snippet": "solo estratto", "url": "https://b.it"},
                           {"title": "solo titolo", "snippet": " ", "url": ""}, {"title": "", "snippet": ""}])
check("titolo ed estratto, senza indirizzi", t == "Litio. un metallo\n\nsolo estratto\n\nsolo titolo", repr(t))
check("niente risultati: vuoto", W.testo_dei_risultati([]) == "")
usati: list[tuple[str, int]] = []


class DDGFinto:
    def __enter__(self) -> DDGFinto:
        return self

    def __exit__(self, *_: Any) -> None:
        return None

    def text(self, parole: str, max_results: int) -> list[dict]:
        usati.append((parole, max_results))
        return [{"title": "T", "body": "B", "href": "https://h.it"}]


vero_ddg = sys.modules.get("ddgs")
sys.modules["ddgs"] = types.SimpleNamespace(DDGS=DDGFinto)  # type: ignore[assignment]
try:
    import importlib

    pulito = importlib.reload(W)
    check("DuckDuckGo: titolo, estratto e indirizzo", pulito.cerca_su_ddg("litio batteria", 4)
          == [{"title": "T", "snippet": "B", "url": "https://h.it"}] and usati == [("litio batteria", 4)], str(usati))
finally:
    if vero_ddg is None:
        sys.modules.pop("ddgs", None)
    else:
        sys.modules["ddgs"] = vero_ddg
W = pulito
W._gemini_search = gemini_finto  # type: ignore[assignment]
W._synthesize = sintesi_finta  # type: ignore[assignment]
W.cerca_su_ddg = ddg_finto  # type: ignore[assignment]

print("--- 2. i gradini ---")
azzera()
check("Gemini risponde: la sua risposta", W._domanda("come funziona una batteria al litio") == "risposta di Gemini")
check("con il ragionamento medio", chieste == [("come funziona una batteria al litio", "medio")], str(chieste))
check("e la sintesi non serve", sintesi == [])
time.sleep(0.05)
check("DuckDuckGo e' partito lo stesso, con le parole chiave", len(ddg) == 1 and ddg[0][0] == "batteria litio" and ddg[0][1] == 8,
      str(ddg))
azzera(gemini=RuntimeError("429 RESOURCE_EXHAUSTED"))
r = W._domanda("come funziona il litio")
check("Gemini cade: gli estratti riscritti", r == "spiegazione dagli estratti", r)
check("dagli estratti di DuckDuckGo", len(sintesi) == 1 and sintesi[0][1] == "Titolo. estratto"
      and sintesi[0][2] == "medio", str(sintesi))
azzera(gemini=RuntimeError("503"), sintesi=RuntimeError("503"))
check("cade anche la sintesi: gli estratti", W._domanda("litio") == "Titolo. estratto")
azzera(gemini=RuntimeError("503"), ddg=[])
try:
    W._domanda("litio")
    check("niente di niente: un errore", False)
except RuntimeError as e:
    check("niente di niente: un errore", "non ha trovato niente" in str(e), str(e))
azzera(gemini=RuntimeError("503"), ddg=ConnectionError("rete giu'"))
try:
    W._domanda("litio")
    check("DuckDuckGo irraggiungibile: il suo errore", False)
except ConnectionError:
    check("DuckDuckGo irraggiungibile: il suo errore", True)

partenze: list[float] = []


def gemini_lento(domanda: str, giudizio: str | None = None, scadenza: float | None = None) -> str:
    partenze.append(time.monotonic())
    time.sleep(0.3)
    raise RuntimeError("429")


azzera()
W._gemini_search = gemini_lento  # type: ignore[assignment]
W._domanda("batteria allo stato solido")
W._gemini_search = gemini_finto  # type: ignore[assignment]
check("DuckDuckGo parte insieme a Gemini, non dopo", ddg and partenze and ddg[0][2] - partenze[0] < 0.2,
      f"{(ddg[0][2] - partenze[0]) if ddg and partenze else '?'}")

print("--- 3. i modi ---")
azzera()
W.web_search({"query": "il litio", "mode": "research"})
check("research: a fondo, ragionamento alto, piu' estratti", chieste[0][1] == "alto" and "a fondo" in chieste[0][0]
      and "il litio" in chieste[0][0], str(chieste))
time.sleep(0.05)
check("e dodici estratti di riserva", ddg and ddg[0][1] == 12, str(ddg))
azzera(gemini=RuntimeError("429"))
W.web_search({"query": "il litio", "mode": "research"})
check("e se Gemini cade, la sintesi ragiona a fondo anche lei", sintesi and sintesi[0][2] == "alto", str(sintesi))
azzera()
W.web_search({"query": "iPhone 17", "mode": "PRICE"})
time.sleep(0.05)
check("price: quanto costa, in euro", "Quanto costa oggi iPhone 17" in chieste[0][0] and "euro" in chieste[0][0])
check("e DuckDuckGo cerca il prezzo", ddg and "prezzo" in ddg[0][0], str(ddg))
azzera()
W.web_search({"query": "", "items": ["iPhone 17", "Pixel 10", "Galaxy S26"], "aspect": "fotocamera"})
check("items senza modo: confronto", chieste and chieste[0][0].startswith(
    "Confronta iPhone 17, Pixel 10 e Galaxy S26 per quanto riguarda fotocamera"), str(chieste))
azzera()
W.web_search({"items": ["Roma", "Milano"], "mode": "compare"})
check("senza aspetto: confronto generale", chieste and chieste[0][0].startswith("Confronta Roma e Milano:"), str(chieste))
azzera()
W.web_search({"query": "meteo", "mode": "compare"})
check("compare senza cose: una domanda normale", chieste == [("meteo", "medio")], str(chieste))
azzera()
W.web_search({"query": "meteo", "mode": "boh"})
check("un modo sconosciuto: una domanda normale", chieste == [("meteo", "medio")], str(chieste))
check("niente da cercare", W.web_search({"query": "  ", "items": [" "]}) == "Non mi hai detto cosa cercare.")
check("nemmeno parametri", W.web_search({}) == "Non mi hai detto cosa cercare.")
azzera(gemini="Il litio [1] si estrae.\nFonti:\n- https://x.it")
check("la risposta passa dal ripulitore", W.web_search({"query": "litio"}) == "Il litio si estrae.")
registro: list[str] = []
azzera()
W.web_search({"query": "litio", "mode": "price"}, player=types.SimpleNamespace(write_log=registro.append))
check("nel registro dell'HUD", registro == ["[Ricerca:price] litio"], str(registro))

print("--- 4. l'indagine ---")
azzera()
lucchetto = threading.Lock()
r = W.deep_investigation({"topic": "batterie al sodio"})
check("quattro ricerche, ognuna da un angolo", len(chieste) == 4 and all(d.startswith("batterie al sodio: ")
                                                                         for d, _ in chieste), str(chieste))
check("tutte col ragionamento alto", {g for _, g in chieste} == {"alto"})
check("una sintesi alla fine, su tutte e quattro", r == "spiegazione dagli estratti" and len(sintesi) == 1
      and sintesi[0][1].count("risposta di Gemini") == 4 and "batterie al sodio" in sintesi[0][0], str(sintesi)[:120])
contatore = [0]


def gemini_a_meta(domanda: str, giudizio: str | None = None, scadenza: float | None = None) -> str:
    with lucchetto:
        contatore[0] += 1
        n = contatore[0]
    if "novita'" in domanda:
        raise RuntimeError("429")
    return f"trovato {n}"


azzera()
W._gemini_search = gemini_a_meta  # type: ignore[assignment]
W.deep_investigation({"topic": "sodio"})
check("un angolo che cade: i suoi estratti di DuckDuckGo", len(ddg) == 1 and "novita" in ddg[0][0]
      and "Titolo. estratto" in sintesi[0][1], str(ddg))
azzera(gemini=RuntimeError("503"), ddg=ConnectionError("giu'"))
W._gemini_search = gemini_finto  # type: ignore[assignment]
try:
    W.deep_investigation({"topic": "sodio"})
    check("niente da nessuna parte: un errore", False)
except RuntimeError as e:
    check("niente da nessuna parte: un errore", "nessuna delle quattro" in str(e), str(e))
azzera(sintesi=RuntimeError("429"))
r = W.deep_investigation({"topic": "sodio"})
check("sintesi caduta: le ricerche cosi' come sono", r.count("risposta di Gemini") == 4 and "[che cos'e'" in r, r[:80])
check("senza argomento", W.deep_investigation({"topic": " "}) == "Dimmi su cosa indagare." and W.deep_investigation({})
      == "Dimmi su cosa indagare.")
inizio = time.monotonic()


def gemini_dorme(domanda: str, giudizio: str | None = None, scadenza: float | None = None) -> str:
    time.sleep(0.2)
    return "ok"


W._gemini_search = gemini_dorme  # type: ignore[assignment]
azzera()
W.deep_investigation({"topic": "sodio"})
check("le quattro ricerche insieme, non in fila", time.monotonic() - inizio < 0.6, f"{time.monotonic() - inizio:.2f}s")

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
