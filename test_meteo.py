"""
test_meteo.py
-------------
Lo strumento `weather_report` (actions/meteo.py): apre nel browser la
ricerca del meteo, e dice che l'ha aperta.

Qui si prova che:
- senza citta' non si apre niente, e la risposta lo dice;
- l'indirizzo porta la citta' e il "quando" codificati (spazi, accenti,
  una & che non deve diventare un secondo parametro);
- il browser che non si apre, o che solleva, diventa una frase, non
  un'eccezione;
- nel registro dell'HUD resta una riga;
- main.py chiama proprio questo modulo, e la dichiarazione ha lo stesso
  nome e lo stesso parametro di prima.

Niente si apre davvero: `webbrowser.open` e' sostituita.

Uso:
    python test_meteo.py
"""

from __future__ import annotations

import ast
import sys
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import actions.meteo as M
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


aperti: list[str] = []
esito: list[bool | Exception] = [True]


def apri_finto(url: str, *a: object, **k: object) -> bool:
    aperti.append(url)
    risposta = esito[0]
    if isinstance(risposta, Exception):
        raise risposta
    return risposta


class Registro:
    def __init__(self) -> None:
        self.righe: list[str] = []

    def write_log(self, riga: str) -> None:
        self.righe.append(riga)


M.webbrowser.open = apri_finto  # type: ignore[assignment]


def domanda(url: str) -> str:
    return parse_qs(urlparse(url).query)["q"][0]


print("--- 1. la citta' manca ---")
for parametri in ({}, {"city": ""}, {"city": "   "}, None):
    r = M.meteo(parametri)
    check(f"{parametri!r}: niente browser, e lo dice", not aperti and "manca la città" in r, r)

print("--- 2. l'indirizzo ---")
reg = Registro()
r = M.meteo({"city": "Forlì"}, player=reg)
check("si apre una pagina sola", len(aperti) == 1)
check("e' la ricerca di Google", aperti[0].startswith("https://www.google.com/search?q="), aperti[0])
check("con 'meteo' e la citta', accenti compresi", domanda(aperti[0]) == "meteo Forlì", domanda(aperti[0]))
check("la risposta dice che e' sullo schermo", "Forlì" in r and "aperto" in r, r)
check("e il registro dell'HUD ha una riga", len(reg.righe) == 1 and "Forlì" in reg.righe[0], str(reg.righe))

aperti.clear()
r = M.meteo({"city": " San Donà di Piave ", "time": "domani"})
check("il quando va in coda", domanda(aperti[0]) == "meteo San Donà di Piave domani", domanda(aperti[0]))
check("e nella risposta", "San Donà di Piave, domani" in r, r)

aperti.clear()
M.meteo({"city": "Roma&x=1"})
q = parse_qs(urlparse(aperti[0]).query)
check("una & resta dentro la ricerca", q == {"q": ["meteo Roma&x=1"]}, str(q))

print("--- 3. il browser non collabora ---")
esito[0] = False
r = M.meteo({"city": "Roma"})
check("open() che dice no: la risposta lo dice", r.startswith("Non sono riuscito") and "Roma" in r, r)
esito[0] = webbrowser.Error("nessun browser")
try:
    r = M.meteo({"city": "Roma"})
    check("open() che solleva: una frase, non un'eccezione", r.startswith("Non sono riuscito"), r)
except Exception as e:
    check("open() che solleva: una frase, non un'eccezione", False, repr(e))
esito[0] = True

print("--- 4. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py importa il meteo da actions.meteo", "from actions.meteo" in sorgente)
albero = ast.parse(sorgente)
dichiarazione = None
for nodo in ast.walk(albero):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            nome = nodo.values[chiavi.index("name")]
            if isinstance(nome, ast.Constant) and nome.value == "weather_report":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione c'e', con lo stesso nome", dichiarazione is not None)
if dichiarazione is not None:
    parametri = dichiarazione["parameters"]
    check("con 'city' obbligatoria", parametri.get("required") == ["city"] and "city" in parametri["properties"])

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
