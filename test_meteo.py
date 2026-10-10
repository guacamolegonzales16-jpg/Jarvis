"""
test_meteo.py
-------------
Lo strumento `weather_report` (actions/meteo.py): legge le previsioni da
Open-Meteo e le passa al modello, che le dice a voce.

Qui si prova che:
- senza citta' non si chiede niente al servizio, e la risposta lo dice;
- fra i posti con quel nome vince il primo italiano; se non ce n'e', il
  risultato dice in che paese e' quello preso; un nome che non c'e' si
  riprova senza le ultime parole («Milano centro» e' Milano), ma mai fino
  a una parola di tre lettere; un nome che non si trova lo dice;
- i giorni detti a voce diventano date: oggi, stasera, domani, dopodomani,
  i giorni della settimana, il weekend (anche detto di domenica), fra tre
  giorni, il 12 ottobre, una data scritta; quello che non si capisce e'
  la settimana, detto; il passato e oltre i 7 giorni non si inventano;
- per oggi c'e' com'e' adesso e solo le parti del giorno che devono
  venire; per domani mattina, pomeriggio e sera; per la settimana una riga
  al giorno;
- il cielo viene dalle ore, non dal codice del giorno (il peggiore), e la
  pioggia si dice solo dove la probabilita' la rende vera; millimetri,
  percepiti e «all'80%» come si dicono;
- un dato che il servizio non ha (null) non rompe la frase;
- un servizio fuori uso, lento o irraggiungibile solleva, e core/errori_tool
  lo classifica e lo riprova (legge e basta);
- main.py chiama proprio questo modulo, e la dichiarazione ha lo stesso
  nome e lo stesso parametro obbligatorio di prima.

Niente rete: il servizio e' finto.

Uso:
    python test_meteo.py
"""

from __future__ import annotations

import ast
import sys
import types
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import requests

import actions.meteo as M
from core import errori_tool as E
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


# ══════════════════════════════════════════════════════════════════════
#  Il servizio finto
# ══════════════════════════════════════════════════════════════════════

SABATO = date(2026, 10, 10)

ROMA_IT = {"name": "Roma", "admin1": "Lazio", "country_code": "IT", "country": "Italia",
           "latitude": 41.89, "longitude": 12.51}
ROMA_RO = {"name": "Roma", "admin1": "distretto di Botoșani", "country_code": "RO", "country": "Romania",
           "latitude": 47.83, "longitude": 26.6}
NAVOLICI = {"name": "Navolići", "admin1": "Repubblica Serba", "country_code": "BA",
            "country": "Bosnia ed Erzegovina", "latitude": 44.0, "longitude": 18.0}
MILANO = {"name": "Milano", "admin1": "Lombardia", "country_code": "IT", "country": "Italia",
          "latitude": 45.46, "longitude": 9.19}

POSTI: dict[str, list[dict[str, Any]]] = {}


def settimana(oggi: date = SABATO, ora: str = "14:00") -> dict[str, Any]:
    """Una settimana di previsioni: quasi sereno, 15-22 gradi, niente pioggia. Le prove cambiano quello che serve."""
    giorni = [oggi + timedelta(days=i) for i in range(M.GIORNI)]
    ore = [f"{g.isoformat()}T{h:02d}:00" for g in giorni for h in range(24)]
    return {
        "current": {"time": f"{oggi.isoformat()}T{ora}", "temperature_2m": 19.4, "apparent_temperature": 18.6,
                    "weather_code": 2, "wind_speed_10m": 6.2},
        "daily": {"time": [g.isoformat() for g in giorni], "weather_code": [1] * M.GIORNI,
                  "temperature_2m_max": [22.4] * M.GIORNI, "temperature_2m_min": [15.2] * M.GIORNI,
                  "precipitation_probability_max": [0] * M.GIORNI, "precipitation_sum": [0.0] * M.GIORNI,
                  "wind_speed_10m_max": [9.6] * M.GIORNI},
        "hourly": {"time": ore, "weather_code": [1] * len(ore), "temperature_2m": [18.0] * len(ore),
                   "precipitation_probability": [0] * len(ore)},
    }


DATI: list[dict[str, Any]] = [settimana()]
chieste: list[tuple[str, dict[str, Any], Any]] = []
guasto: list[BaseException | None] = [None]


class Risposta:
    def __init__(self, corpo: dict[str, Any], stato: int = 200) -> None:
        self.corpo, self.status_code = corpo, stato

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)  # type: ignore[arg-type]

    def json(self) -> dict[str, Any]:
        return self.corpo


def get_finto(indirizzo: str, params: dict[str, Any] | None = None, timeout: Any = None, **_: Any) -> Risposta:
    p = dict(params or {})
    chieste.append((indirizzo, p, timeout))
    if guasto[0] is not None:
        raise guasto[0]
    if indirizzo == M.GEOCODING:
        posti = POSTI.get(p["name"], [])
        return Risposta({"results": posti} if posti else {"generationtime_ms": 0.1})
    return Risposta(DATI[0])


M.requests = types.SimpleNamespace(get=get_finto)  # type: ignore[assignment]


class Registro:
    def __init__(self) -> None:
        self.righe: list[str] = []

    def write_log(self, riga: str) -> None:
        self.righe.append(riga)


def da_capo() -> None:
    chieste.clear()
    guasto[0] = None
    DATI[0] = settimana()
    POSTI.clear()
    POSTI.update({"Roma": [ROMA_RO, ROMA_IT], "navoli": [NAVOLICI], "Milano": [MILANO]})


def ore_di(g: date, *ore: int) -> list[int]:
    """Gli indici, nelle previsioni orarie, di quelle ore di quel giorno."""
    inizio = (g - SABATO).days * 24
    return [inizio + h for h in ore]


# ══════════════════════════════════════════════════════════════════════
print("--- 1. la città manca ---")
# ══════════════════════════════════════════════════════════════════════
da_capo()
for parametri in ({}, {"city": ""}, {"city": "   "}, None):
    r = M.meteo(parametri)
    check(f"{parametri!r}: niente richieste, e lo dice", not chieste and "manca la città" in r, r)


# ══════════════════════════════════════════════════════════════════════
print("--- 2. quale posto ---")
# ══════════════════════════════════════════════════════════════════════
da_capo()
reg = Registro()
r = M.meteo({"city": "Roma"}, player=reg)
check("Roma è quella italiana, anche se il servizio la dà per seconda", r.startswith("Meteo di Roma (Lazio):"), r[:60])
check("  e niente avviso", "Attenzione" not in r)
check("il nome cercato va in italiano", chieste[0][0] == M.GEOCODING and chieste[0][1]["name"] == "Roma"
      and chieste[0][1]["language"] == "it")
check("le previsioni sono di quel posto, con le ore del posto",
      chieste[1][0] == M.PREVISIONI and chieste[1][1]["latitude"] == 41.89 and chieste[1][1]["timezone"] == "auto")
check("ogni richiesta ha un tetto di tempo", all(t == M.TIMEOUT_S for _, _, t in chieste) and bool(M.TIMEOUT_S))
check("nel registro dell'HUD una riga", reg.righe == ["SYS: meteo di Roma (Lazio)."], str(reg.righe))

da_capo()
r = M.meteo({"city": "navoli"})
check("un posto solo fuori dall'Italia: lo prende, e dice il paese",
      "Navolići (Repubblica Serba, Bosnia ed Erzegovina)" in r, r.splitlines()[1] if "\n" in r else r)
check("  e avvisa il modello di chiedere di nuovo la città", r.startswith("Attenzione") and "ripetere la città" in r)

da_capo()
r = M.meteo({"city": "Milano centro"})
check("«Milano centro» non c'è: riprova con «Milano»", [p["name"] for u, p, _ in chieste if u == M.GEOCODING]
      == ["Milano centro", "Milano"])
check("  e lo dice", r.startswith("«Milano centro» non lo trovo: ho preso Milano.") and "Meteo di Milano (Lombardia)" in r,
      r[:80])

da_capo()
r = M.meteo({"city": "San Qualcosa"})
check("accorciato non scende a «San»", [p["name"] for _, p, _ in chieste] == ["San Qualcosa"], str(chieste))
check("un posto che non c'è lo dice, e non chiede previsioni",
      r.startswith("Non trovo nessun posto che si chiami «San Qualcosa»") and all(u == M.GEOCODING for u, _, _ in chieste),
      r)


# ══════════════════════════════════════════════════════════════════════
print("--- 3. quando ---")
# ══════════════════════════════════════════════════════════════════════
def giorni(quando: str, oggi: date = SABATO) -> list[date]:
    return M.giorni_chiesti(quando, oggi)[0]


D = [SABATO + timedelta(days=i) for i in range(8)]       # D[0] sabato 10 … D[6] venerdì 16, D[7] fuori
casi = {
    "": [D[0]], "oggi": [D[0]], "Stasera": [D[0]], "adesso": [D[0]],
    "domani": [D[1]], "domani sera": [D[1]], "dopodomani": [D[2]],
    "lunedì": [D[2]], "Venerdì": [D[6]], "sabato": [D[0]],
    "nel weekend": [D[0], D[1]], "questo fine settimana": [D[0], D[1]],
    "fra tre giorni": [D[3]], "tra 2 giorni": [D[2]],
    "12 ottobre": [D[2]], "2026-10-13": [D[3]],
    "oggi e domani": [D[0], D[1]], "sabato e domenica": [D[0], D[1]],
}
sbagliati = {q: giorni(q) for q, atteso in casi.items() if giorni(q) != atteso}
check(f"{len(casi)} modi di dire un giorno", not sbagliati, str(sbagliati))
check("il weekend detto di domenica è oggi", giorni("nel weekend", D[1]) == [D[1]])
check("il weekend detto di mercoledì è sabato e domenica",
      giorni("weekend", date(2026, 10, 14)) == [date(2026, 10, 17), date(2026, 10, 18)])
check("«questa settimana» sono i 7 giorni, senza nota", M.giorni_chiesti("questa settimana", SABATO) == (D[:7], ""))
g, nota = M.giorni_chiesti("boh", SABATO)
check("quello che non si capisce è la settimana, e la nota lo dice", g == D[:7] and "Non ho capito" in nota, nota)
g, nota = M.giorni_chiesti("ieri", SABATO)
check("il passato non c'è", g == [] and "passato" in nota, nota)
for quando in ("fra una settimana", "20 ottobre", "5 ottobre"):
    g, nota = M.giorni_chiesti(quando, SABATO)
    check(f"«{quando}» è oltre i 7 giorni: nessun giorno inventato, e lo dice",
          g == [] and "arrivano fino a venerdì 16 ottobre" in nota, nota)


# ══════════════════════════════════════════════════════════════════════
print("--- 4. cosa dice ---")
# ══════════════════════════════════════════════════════════════════════
da_capo()
r = M.meteo({"city": "Roma"})
righe = r.splitlines()
print("     " + r.replace("\n", "\n     "))
check("oggi: com'è adesso", righe[1] == "Adesso: poco nuvoloso, 19°, vento 6 km/h.", righe[1])
check("  la giornata", righe[2] == "Oggi, sabato 10 ottobre: quasi sereno, minima 15°, massima 22°, pioggia 0%, "
      "vento fino a 10 km/h.", righe[2])
check("  alle 14 la mattina è passata: solo pomeriggio e sera",
      [x.split(":")[0].strip() for x in righe[3:]] == ["pomeriggio", "sera"], str(righe[3:]))
check("  un pomeriggio senza pioggia non la nomina", righe[3] == "  pomeriggio: quasi sereno, 18°", righe[3])

da_capo()
DATI[0]["current"]["apparent_temperature"] = 16.0
r = M.meteo({"city": "Roma"})
check("i percepiti si dicono solo quando sono diversi di 2 gradi", "19° (percepiti 16°)" in r, r.splitlines()[1])

da_capo()
dati = DATI[0]
dati["daily"]["weather_code"][1] = 65                 # il codice del giorno è il peggiore della giornata…
dati["daily"]["precipitation_probability_max"][1] = 3
dati["daily"]["precipitation_sum"][1] = 0.1
for i in ore_di(D[1], 4):                             # …un'ora di pioggia forte al 3%, di notte
    dati["hourly"]["weather_code"][i], dati["hourly"]["precipitation_probability"][i] = 65, 3
for i in ore_di(D[1], 15, 16):                        # due ore di pioggia vera il pomeriggio
    dati["hourly"]["weather_code"][i], dati["hourly"]["precipitation_probability"][i] = 63, 80
for i in ore_di(D[1], *range(18, 24)):
    dati["hourly"]["weather_code"][i], dati["hourly"]["precipitation_probability"][i] = 3, 53
r = M.meteo({"city": "Roma", "time": "domani"})
righe = r.splitlines()
print("     " + r.replace("\n", "\n     "))
check("domani: niente «adesso»", "Adesso" not in r)
check("  il cielo dalle ore, con la pioggia vera a tratti, non quella al 3% della notte",
      righe[1].startswith("Domani, domenica 11 ottobre: quasi sereno, a tratti pioggia, "), righe[1])
check("  millimetri con la virgola", "pioggia 3% (0,1 mm)" in righe[1], righe[1])
check("  mattina, pomeriggio e sera", [x.split(":")[0].strip() for x in righe[2:]] == ["mattina", "pomeriggio", "sera"])
check("  il pomeriggio dice la pioggia, «all'80%»",
      righe[3] == "  pomeriggio: quasi sereno, a tratti pioggia, 18°, pioggia fino all'80%", righe[3])
check("  la sera «al 53%»", righe[4] == "  sera: nuvoloso, 18°, pioggia fino al 53%", righe[4])

da_capo()
for i, h in enumerate(ore_di(D[1], *range(6, 12))):
    DATI[0]["hourly"]["temperature_2m"][h] = 12.0 + i
r = M.meteo({"city": "Roma", "time": "domani"})
check("le temperature di una parte del giorno vanno da… a…", "  mattina: quasi sereno, da 12° a 17°" in r)

da_capo()
r = M.meteo({"city": "Roma", "time": "questa settimana"})
righe = r.splitlines()
check("la settimana: una riga al giorno, senza parti e senza «adesso»",
      len(righe) == 8 and not any(x.startswith("  ") for x in righe) and "Adesso" not in r, str(len(righe)))
check("  dal sabato al venerdì", righe[1].startswith("Oggi, sabato 10") and righe[2].startswith("Domani, domenica 11")
      and righe[7].startswith("Venerdì 16 ottobre"), righe[7])

da_capo()
r = M.meteo({"city": "Roma", "time": "fra una settimana"})
check("oltre i 7 giorni: solo la nota", r.splitlines()[1:] == [
    "Le previsioni arrivano fino a venerdì 16 ottobre: per sabato 17 ottobre non ce ne sono ancora."], r)

da_capo()
DATI[0]["daily"]["temperature_2m_min"][0] = None
DATI[0]["daily"]["precipitation_probability_max"][0] = None
DATI[0]["current"]["temperature_2m"] = None
DATI[0]["hourly"]["weather_code"] = [None] * len(DATI[0]["hourly"]["time"])
try:
    r = M.meteo({"city": "Roma"})
    check("un dato che manca non rompe la frase, e non si inventa",
          "minima" not in r and "pioggia" not in r and "Oggi, sabato 10 ottobre: quasi sereno, vento" in r, r)
except Exception as e:
    check("un dato che manca non rompe la frase, e non si inventa", False, repr(e))


# ══════════════════════════════════════════════════════════════════════
print("--- 5. il servizio non collabora ---")
# ══════════════════════════════════════════════════════════════════════
for eccezione, tipo in ((requests.ConnectionError("giù"), E.RETE), (requests.ReadTimeout("lento"), E.TIMEOUT)):
    da_capo()
    guasto[0] = eccezione
    try:
        M.meteo({"city": "Roma"})
        check(f"{type(eccezione).__name__}: solleva", False)
    except Exception as e:
        check(f"{type(eccezione).__name__}: solleva, ed è «{tipo}»", E.classifica(e) == tipo, E.classifica(e))
da_capo()
DATI[0] = {}


def get_rotto(indirizzo: str, params: dict[str, Any] | None = None, timeout: Any = None, **_: Any) -> Risposta:
    chieste.append((indirizzo, dict(params or {}), timeout))
    return Risposta({"results": [ROMA_IT]}) if indirizzo == M.GEOCODING else Risposta({}, 503)


M.requests = types.SimpleNamespace(get=get_rotto)  # type: ignore[assignment]
try:
    M.meteo({"city": "Roma"})
    check("un 503: solleva", False)
except Exception as e:
    check("un 503: solleva, ed è un servizio fuori uso", E.classifica(e) == E.SERVIZIO, E.classifica(e))
M.requests = types.SimpleNamespace(get=get_finto)  # type: ignore[assignment]
check("legge e basta: si riprova da solo", E.ripetibile("weather_report", {}))


# ══════════════════════════════════════════════════════════════════════
print("--- 6. main.py ---")
# ══════════════════════════════════════════════════════════════════════
check("non apre più il browser", "webbrowser" not in Path("actions/meteo.py").read_text(encoding="utf-8"))
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py importa il meteo da actions.meteo", "from actions.meteo" in sorgente)
check("e lo chiama", '"weather_report": lambda a: meteo(a, player=ui)' in sorgente)
dichiarazione = None
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            nome = nodo.values[chiavi.index("name")]
            if isinstance(nome, ast.Constant) and nome.value == "weather_report":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione c'è, con lo stesso nome", dichiarazione is not None)
if dichiarazione is not None:
    parametri = dichiarazione["parameters"]
    check("con 'city' obbligatoria e 'time'", parametri.get("required") == ["city"]
          and set(parametri["properties"]) == {"city", "time"})
    check("e non dice più che apre il browser", "browser" not in dichiarazione["description"])

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
