"""
test_promemoria.py
------------------
I promemoria (actions/promemoria.py): lo strumento `reminder` registra
un'attivita' di Windows, e all'ora giusta lo stesso file mostra la
finestra e si cancella.

Qui si prova che:
- data e ora mancanti, scritte male o nel passato non registrano niente;
- l'attivita' ha l'ora giusta, lancia questo file con `suona` e il file
  dei dati, senza console, parte anche se a quell'ora il PC era spento, e
  il suo XML resta valido con una & nel percorso;
- il messaggio sta in un file di dati, mai in un sorgente: virgolette e
  a capo arrivano alla finestra come testo;
- due promemoria nello stesso minuto hanno nomi diversi;
- schtasks che rifiuta o non risponde: una frase, e niente file lasciati;
- `suona` mostra il messaggio, cancella l'attivita' e il file, e un file
  gia' consumato non mostra niente;
- main.py usa questo modulo, con lo stesso nome dello strumento.

Niente tocca l'Utilita' di pianificazione vera: schtasks e la finestra
sono finti, la cartella dei dati e' usa e getta. (La prova vera, con
un'attivita' nel 2030 registrata e poi cancellata da `suona`, e' stata
fatta a mano il 2026-09-30.)

Uso:
    python test_promemoria.py
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

import actions.promemoria as P
from core.console import assicura_utf8

assicura_utf8()

# In testa: la cartella dei dati vera (~/.void/promemoria) non si tocca mai.
P.CARTELLA = Path(tempfile.mkdtemp(prefix="void_test_promemoria_"))
P.WINDOWS = True

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


chiamate: list[tuple[str, ...]] = []
xml_visti: list[str] = []
risposta_schtasks: list[Any] = [0]


def schtasks_finto(*argomenti: str) -> subprocess.CompletedProcess[str]:
    chiamate.append(argomenti)
    if argomenti[0] == "/Create":
        xml_visti.append(Path(argomenti[argomenti.index("/XML") + 1]).read_text(encoding="utf-16"))
    r = risposta_schtasks[0]
    if isinstance(r, BaseException):
        raise r
    return subprocess.CompletedProcess(["schtasks", *argomenti], r, "", "ERRORE: accesso negato" if r else "")


def rifai() -> None:
    chiamate.clear()
    xml_visti.clear()
    risposta_schtasks[0] = 0
    for f in P.CARTELLA.iterdir():
        f.unlink()


P._schtasks = schtasks_finto  # type: ignore[assignment]
ADESSO = datetime(2026, 9, 30, 12, 0)


def metti(data: Any = "2026-10-01", ora: Any = "09:30", messaggio: Any = "chiamare il dentista",
          player: Any = None) -> str:
    return P.promemoria({"date": data, "time": ora, "message": messaggio}, player=player, adesso=ADESSO)


class Registro:
    def __init__(self) -> None:
        self.righe: list[str] = []

    def write_log(self, riga: str) -> None:
        self.righe.append(riga)


print("--- 1. cosa non si registra ---")
for d, o, perche in (("", "09:30", "sia la data sia l'ora"), ("2026-10-01", "", "sia la data sia l'ora"),
                     ("1 ottobre", "09:30", "AAAA-MM-GG"), ("2026-10-01", "9 e mezza", "AAAA-MM-GG"),
                     ("2026-02-30", "09:30", "AAAA-MM-GG"), ("2026-09-30", "11:59", "già passato"),
                     ("2026-09-30", "12:00", "già passato")):
    rifai()
    r = metti(d, o)
    check(f"{d!r} {o!r}: niente attività", not chiamate and perche in r, r)
rifai()
P.WINDOWS = False
r = metti()
check("fuori da Windows lo dice", not chiamate and "Windows" in r, r)
P.WINDOWS = True

print("--- 2. l'attività ---")
rifai()
reg = Registro()
r = metti(player=reg)
check("una sola chiamata a schtasks, /Create", len(chiamate) == 1 and chiamate[0][0] == "/Create", str(chiamate))
check("la risposta dice giorno, ora e messaggio", "01/10 alle 09:30" in r and "chiamare il dentista" in r, r)
check("il registro dell'HUD ha una riga", len(reg.righe) == 1 and "01/10 09:30" in reg.righe[0], str(reg.righe))
nome = chiamate[0][chiamate[0].index("/TN") + 1]
check("il nome dice V.O.I.D. e l'ora", nome.startswith("V.O.I.D. promemoria 2026-10-01 09.30 "), nome)
check("senza /F: un nome gia' preso non si sovrascrive", "/F" not in chiamate[0])
ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
radice = ET.fromstring(xml_visti[0])
check("parte il 1 ottobre alle 9:30", radice.findtext(".//t:StartBoundary", namespaces=ns) == "2026-10-01T09:30:00")
check("anche se a quell'ora il PC era spento", radice.findtext(".//t:StartWhenAvailable", namespaces=ns) == "true")
comando = radice.findtext(".//t:Command", namespaces=ns) or ""
argomenti = radice.findtext(".//t:Arguments", namespaces=ns) or ""
check("senza console, se c'e' pythonw", comando.lower().endswith("pythonw.exe")
      or not Path(sys.executable).with_name("pythonw.exe").exists(), comando)
dati = P.CARTELLA / f"{nome}.json"
check("lancia questo file con suona e il file dei dati", argomenti == f'"{P.QUESTO_FILE}" suona "{dati}"', argomenti)
check("il file dei dati c'e', col messaggio", json.loads(dati.read_text(encoding="utf-8"))["messaggio"]
      == "chiamare il dentista")
check("l'XML di appoggio non resta", not list(P.CARTELLA.glob("*.xml")))
check("il limite di durata non uccide la finestra dopo pochi minuti",
      radice.findtext(".//t:ExecutionTimeLimit", namespaces=ns) == "PT12H")

rifai()
metti(messaggio='compra "pane" & <latte>\ne uova')
dati_file = next(P.CARTELLA.glob("*.json"))
check("virgolette, & e a capo: il messaggio resta testo", json.loads(dati_file.read_text(encoding="utf-8"))["messaggio"]
      == 'compra "pane" & <latte> e uova')
vecchia = P.CARTELLA
P.CARTELLA = Path(tempfile.mkdtemp(prefix="void & prova "))
rifai()
metti()
try:
    riletto = ET.fromstring(xml_visti[0]).findtext(".//t:Arguments", namespaces=ns) or ""
    check("un percorso con & non rompe l'XML", True)
    check("  e Windows rilegge il percorso com'è", "void & prova " in riletto and "&amp;" not in riletto, riletto)
except ET.ParseError as e:
    check("un percorso con & non rompe l'XML", False, str(e))
P.CARTELLA = vecchia

rifai()
metti(messaggio="x" * 1000)
check("un messaggio lunghissimo si taglia", len(json.loads(next(P.CARTELLA.glob("*.json")).read_text(
    encoding="utf-8"))["messaggio"]) == P.MESSAGGIO_MAX)
rifai()
metti(messaggio="")
check("senza messaggio: «Promemoria»", json.loads(next(P.CARTELLA.glob("*.json")).read_text(
    encoding="utf-8"))["messaggio"] == "Promemoria")

rifai()
metti()
metti()
nomi = [c[c.index("/TN") + 1] for c in chiamate]
check("due promemoria nello stesso minuto: nomi diversi", len(set(nomi)) == 2, str(nomi))

print("--- 3. schtasks dice di no ---")
rifai()
risposta_schtasks[0] = 1
r = metti()
check("rifiutato: una frase", r.startswith("Non sono riuscito"), r)
check("  e nessun file resta", not list(P.CARTELLA.iterdir()), str(list(P.CARTELLA.iterdir())))
rifai()
risposta_schtasks[0] = subprocess.TimeoutExpired("schtasks", 30)
r = metti()
check("non risponde: una frase, niente file", r.startswith("Non sono riuscito") and not list(P.CARTELLA.iterdir()), r)

print("--- 4. all'ora giusta ---")
rifai()
metti(messaggio="spegni il forno")
nome = chiamate[0][chiamate[0].index("/TN") + 1]
dati = P.CARTELLA / f"{nome}.json"
mostrate: list[str] = []
suoni: list[int] = []
P._finestra = mostrate.append  # type: ignore[assignment]
P._suono = lambda: suoni.append(1)  # type: ignore[assignment]
chiamate.clear()
esito = P.suona(dati)
check("mostra il messaggio", mostrate == ["spegni il forno"], str(mostrate))
check("e suona", suoni == [1])
check("cancella l'attività", chiamate == [("/Delete", "/TN", nome, "/F")], str(chiamate))
check("e il file dei dati", not dati.exists())
check("ed esce con 0", esito == 0)
mostrate.clear()
check("un file già consumato: niente finestra, codice 1", P.suona(dati) == 1 and mostrate == [])
altro = P.CARTELLA / "rovinato.json"
altro.write_text("{non json", encoding="utf-8")
check("un file rovinato: niente finestra", P.suona(altro) == 1 and mostrate == [])
estraneo = P.CARTELLA / "estraneo.json"
estraneo.write_text(json.dumps({"messaggio": "x", "attivita": "\\Microsoft\\Windows\\Defrag"}), encoding="utf-8")
chiamate.clear()
P.suona(estraneo)
check("un'attività che non è di V.O.I.D. non si cancella", chiamate == [], str(chiamate))
check("_principale: suona con un file", P._principale(["suona", str(P.CARTELLA / "manca.json")]) == 1)
check("_principale: altro no", P._principale(["cancella", "x"]) == 2)

print("--- 5. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.promemoria", "from actions.promemoria" in sorgente and "actions.reminder" not in sorgente)
dichiarazione = None
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value == "reminder":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione reminder c'e'", dichiarazione is not None)
if dichiarazione:
    check("con date, time e message obbligatori",
          sorted(dichiarazione["parameters"]["required"]) == ["date", "message", "time"])

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
