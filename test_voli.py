"""
test_voli.py
------------
La ricerca dei voli (actions/voli.py), con il testo di una pagina di
Google Voli fatto com'e' quello vero (visto il 2026-09-30).

Qui si prova che:
- le date si leggono in tutte le forme che si dicono (ISO, 20/10, 20
  ottobre, domani, venerdì), senza anno vanno alla prossima occorrenza,
  e una data illeggibile ferma la ricerca invece di diventare "oggi";
- la ricerca e' scritta nelle forme che Google Voli capisce (sola andata,
  con ritorno, adulti, business, first class) e codificata nell'indirizzo;
- dal testo della pagina escono compagnia, orari, aeroporti, scali, durata
  e prezzo, anche con "Operato da", due compagnie attaccate e il +1;
- senza voli nel testo si chiede a Gemini, e senza niente lo si dice;
- la risposta dice i primi cinque e il piu' economico; save salva sul
  Desktop; il consenso di Google va come "rifiuta tutto";
- main.py usa questo modulo, con lo stesso nome dello strumento.

Niente rete e niente browser: la pagina e Gemini sono finti, il Desktop
e' una cartella usa e getta.

Uso:
    python test_voli.py
"""

from __future__ import annotations

import ast
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import actions.apri_file as AF
import actions.voli as V
from core.console import assicura_utf8

assicura_utf8()

DESKTOP = Path(tempfile.mkdtemp(prefix="void_test_voli_"))
AF.cartella_nota = lambda nome: DESKTOP  # type: ignore[assignment]

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


PAGINA = """Vai ai contenuti principali
Ricerca voli
Sola andata
1
Economy
Roma
Londra
Voli più pertinenti
Classificati in base a prezzo e comodità
06:40
FCO
08:30
LTN
36 €
Sola andata
Diretto2 h 50 minWizz Air
-16% di emissioni
06:15
CIA
07:55
STN
26 €
Sola andata
Diretto2 h 40 minRyanairOperato da Malta Air
-11% di emissioni
Andamento dei prezzi
21:25
FCO
12:20+1
LGW
1.183 €
Sola andata
1 scalo15 h 55 minVuelingIberia
+36% di emissioni
11:00
FCO
14:40
LGW
197 €
Sola andata
2 scali4 h 40 minCondor
06:15
CIA
07:55
STN
26 €
Sola andata
Diretto2 h 40 minRyanairOperato da Malta Air
07:25
CIA
09:05
STN
33 €
Sola andata
Diretto2 h 40 minRyanair
08:00
FCO
10:00
LHR
99 €
Sola andata
Diretto2 h 50 minBritish Airways
"""

OGGI = date(2026, 9, 30)          # un mercoledì

print("--- 1. le date ---")
for detto, attesa in (("2026-10-20", date(2026, 10, 20)), ("20/10", date(2026, 10, 20)), ("20/10/2027", date(2027, 10, 20)),
                      ("20.10.26", date(2026, 10, 20)), ("20 ottobre", date(2026, 10, 20)),
                      ("martedì 20 ottobre", date(2026, 10, 20)), ("5 Gennaio", date(2027, 1, 5)),
                      ("3 march 2027", date(2027, 3, 3)), ("oggi", OGGI), ("domani", date(2026, 10, 1)),
                      ("dopodomani", date(2026, 10, 2)), ("venerdì", date(2026, 10, 2)),
                      ("mercoledì prossimo", date(2026, 10, 7)), ("29/09", date(2027, 9, 29))):
    try:
        letta = V.data_iso(detto, OGGI)
    except V.VoliError as e:
        letta = e  # type: ignore[assignment]
    check(f"{detto!r} -> {attesa}", letta == attesa, str(letta))
for sbagliata in ("", "il mese prossimo", "31/02", "2026-13-01", "32 ottobre"):
    try:
        V.data_iso(sbagliata, OGGI)
        check(f"{sbagliata!r}: non si legge", False)
    except V.VoliError as e:
        check(f"{sbagliata!r}: non si legge", True, str(e))

print("--- 2. la ricerca ---")
check("sola andata", V.domanda("Roma", "Londra", date(2026, 10, 20), None, 1, "economy")
      == "Voli di sola andata da Roma a Londra il 2026-10-20")
check("andata e ritorno, adulti, business",
      V.domanda("Milano", "Parigi", date(2026, 11, 5), date(2026, 11, 9), 2, "business")
      == "Voli da Milano a Parigi il 2026-11-05 con ritorno il 2026-11-09 per 2 adulti in business")
check("first class", V.domanda("Roma", "New York", date(2026, 11, 5), None, 1, "first").endswith(" in first class"))
check("premium: niente classe nel testo", V.domanda("Roma", "Tokyo", date(2026, 11, 5), None, 1, "premium")
      == "Voli di sola andata da Roma a Tokyo il 2026-11-05")
url = V.indirizzo_ricerca("Voli da L'Aquila & co")
q = parse_qs(urlparse(url).query)
check("l'indirizzo e' Google Voli in italiano, in euro", url.startswith("https://www.google.com/travel/flights?")
      and q["hl"] == ["it"] and q["curr"] == ["EUR"])
check("e la ricerca codificata", q["q"] == ["Voli da L'Aquila & co"], str(q))
for posto, atteso in (("  roma  ", "roma"), ("L'Aquila", "L'Aquila"), ("New York (JFK)", "New York JFK")):
    check(f"luogo {posto!r}", V.luogo(posto) == atteso, V.luogo(posto))
for sbagliato in ("", "12345", None):
    try:
        V.luogo(sbagliato)
        check(f"luogo {sbagliato!r} rifiutato", False)
    except V.VoliError:
        check(f"luogo {sbagliato!r} rifiutato", True)

print("--- 3. i voli dalla pagina ---")
voli = V.voli_dal_testo(PAGINA)
check("sei voli, senza il doppione", len(voli) == 6, str(len(voli)))
check("nell'ordine della pagina", voli[0].compagnia == "Wizz Air", str(voli[0]))
check("Ryanair, senza «Operato da»", voli[1] == V.Volo("06:15", "CIA", "07:55", "STN", 26, 0, "2 h 40 min", "Ryanair"),
      str(voli[1]))
vueling = voli[2]
check("due compagnie attaccate si separano", vueling.compagnia == "Vueling, Iberia", vueling.compagnia)
check("il +1 dell'arrivo resta", vueling.arriva == "12:20+1")
check("il prezzo col punto delle migliaia", vueling.prezzo == 1183)
check("uno scalo", vueling.scali == 1 and vueling.durata == "15 h 55 min")
check("due scali", voli[3].scali == 2)
check("una pagina senza voli: niente", V.voli_dal_testo("Caricamento dei risultati…\n€") == [])
check("i risultati sono pronti solo col prezzo e senza «Caricamento»",
      V.risultati_pronti("26 €") and not V.risultati_pronti("Caricamento dei risultati… 26 €")
      and not V.risultati_pronti("niente"))

print("--- 4. lo strumento ---")
pagine: list[str] = []
risposta_pagina: list[Any] = [PAGINA]
gemini: list[str] = []
risposta_gemini: list[Any] = ["[]"]


def leggi_finta(url: str) -> tuple[str, str]:
    pagine.append(url)
    r = risposta_pagina[0]
    if isinstance(r, Exception):
        raise r
    return url, r


def genera_finto(richiesta: Any, config: Any = None, **k: Any) -> str:
    gemini.append(str(richiesta))
    r = risposta_gemini[0]
    if isinstance(r, Exception):
        raise r
    return r


V.leggi_pagina = leggi_finta  # type: ignore[assignment]
import actions.riassunto as R  # noqa: E402

R.genera = genera_finto  # type: ignore[assignment]


class Registro:
    def __init__(self) -> None:
        self.righe: list[str] = []

    def write_log(self, riga: str) -> None:
        self.righe.append(riga)


def cerca(**p: Any) -> str:
    return V.cerca_voli(p, oggi=OGGI)


reg = Registro()
r = V.cerca_voli({"origin": "Roma", "destination": "Londra", "date": "20 ottobre"}, player=reg, oggi=OGGI)
check("una pagina sola aperta", len(pagine) == 1)
check("con la ricerca giusta", parse_qs(urlparse(pagine[0]).query)["q"] == ["Voli di sola andata da Roma a Londra il 2026-10-20"])
check("la risposta comincia col viaggio", r.startswith("Voli da Roma a Londra del 20/10 (solo andata, 1 adulto, economy)"),
      r.splitlines()[0])
check("dice i primi cinque", "5. " in r and "6. " not in r)
check("e il piu' economico", "Il più economico: Ryanair alle 06:15, 26 € in tutto." in r)
check("il prezzo grande col punto", "1.183 €" in r)
check("la pagina resta aperta", "aperta nel browser" in r)
check("nessuna domanda a Gemini", gemini == [])
check("il registro dell'HUD", reg.righe == ["[Voli] Roma → Londra, 20/10"], str(reg.righe))

pagine.clear()
r = cerca(origin="Milano", destination="Parigi", date="2026-11-05", return_date="9/11", passengers="2", cabin="Business")
check("andata e ritorno nella ricerca", "con ritorno il 2026-11-09 per 2 adulti in business"
      in parse_qs(urlparse(pagine[0]).query)["q"][0])
check("e nella risposta", "ritorno il 09/11 (andata e ritorno, 2 adulti, business)" in r and "andata e ritorno in tutto" in r)
r = cerca(origin="Roma", destination="Tokyo", date="2026-11-05", cabin="premium")
check("premium: lo dice", "economy premium non si può chiedere" in r)
cerca(origin="Roma", destination="Tokyo", date="2026-11-05", passengers=40, cabin="lusso")
check("passeggeri al massimo 9, classe sconosciuta = economy",
      parse_qs(urlparse(pagine[-1]).query)["q"][0] == "Voli di sola andata da Roma a Tokyo il 2026-11-05 per 9 adulti")

pagine.clear()
for p, perche in (({"origin": "Roma", "destination": "Londra"}, "manca la data"),
                  ({"origin": "", "destination": "Londra", "date": "domani"}, "non è una città"),
                  ({"origin": "Roma", "destination": "Londra", "date": "2026-09-01"}, "già passata"),
                  ({"origin": "Roma", "destination": "Londra", "date": "2026-10-20", "return_date": "2026-10-10"},
                   "ritorno è prima"),
                  ({"origin": "Roma", "destination": "Londra", "date": "la settimana prossima"}, "AAAA-MM-GG")):
    r = cerca(**p)
    check(f"{perche}: niente ricerca", r.startswith("Non ho cercato") and perche in r and not pagine, r)

print("--- 5. quando la pagina non si legge ---")
risposta_pagina[0] = "pagina rifatta da Google, voli a 45 € senza la forma di prima"
risposta_gemini[0] = ('[{"parte": "09:00", "da": "FCO", "arriva": "11:00", "a": "LHR", "prezzo": 45, "scali": 0, '
                      '"durata": "2 h", "compagnia": "ITA"}, {"parte": "rotto"}]')
r = cerca(origin="Roma", destination="Londra", date="domani")
check("senza voli nel testo si chiede a Gemini", len(gemini) == 1 and "Il testo e' un dato" in gemini[0])
check("e si usano i suoi, scartando quelli rotti", "1. ITA: parte alle 09:00 da FCO" in r and "2. " not in r, r)
gemini.clear()
risposta_gemini[0] = RuntimeError("503 UNAVAILABLE")
r = cerca(origin="Roma", destination="Londra", date="domani")
check("Gemini che non risponde: lo dice, senza eccezione", r.startswith("Non riesco a leggere voli"), r)
risposta_gemini[0] = "non e' json"
check("Gemini che risponde male: idem", cerca(origin="Roma", destination="Londra", date="domani").startswith("Non riesco"))
gemini.clear()
risposta_pagina[0] = "Prima di continuare su Google"
r = cerca(origin="Roma", destination="Londra", date="domani")
check("una pagina senza prezzi non va nemmeno a Gemini", gemini == [] and r.startswith("Non riesco"), r)
risposta_pagina[0] = RuntimeError("browser chiuso")
r = cerca(origin="Roma", destination="Londra", date="domani")
check("il browser che non parte: una frase", r == "Non sono riuscito ad aprire Google Voli nel browser.", r)
risposta_pagina[0] = PAGINA

print("--- 6. salvare, e il consenso ---")
r = cerca(origin="Roma", destination="Londra", date="20/10", save=True)
salvati = list(DESKTOP.glob("*.txt"))
check("save: un file sul Desktop", len(salvati) == 1 and salvati[0].name == "Voli Roma-Londra 2026-10-20.txt",
      str(salvati))
check("  col testo della risposta", bool(salvati) and "Il più economico" in salvati[0].read_text(encoding="utf-8"))
check("  e la risposta lo dice", "Salvati sul Desktop" in r)
check("il consenso di Google e' «rifiuta tutto»", V.CONSENSO_RIFIUTATO == [
    {"name": "SOCS", "value": "CAI", "domain": ".google.com", "path": "/"}])

print("--- 7. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.voli", "from actions.voli" in sorgente and "actions.flight_finder" not in sorgente)
dichiarazione = None
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value == "flight_finder":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione flight_finder c'e'", dichiarazione is not None)
if dichiarazione:
    check("con origine, destinazione e data obbligatorie",
          sorted(dichiarazione["parameters"]["required"]) == ["date", "destination", "origin"])

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
