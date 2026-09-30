"""
test_apri_programma.py
----------------------
Lo strumento `open_app` (actions/apri_programma.py): apre un programma
per nome, prima dall'indice dei programmi installati e poi, solo per nomi
semplici e indirizzi di un elenco chiuso, dalla shell di Windows.

Qui si prova che:
- senza nome non si apre niente;
- l'indice si prova col nome detto e poi coi sinonimi ("vscode" ->
  "Visual Studio Code"), e il suo messaggio passa com'e';
- un programma di sistema che l'indice non ha si apre dal PATH (cmd), per
  nome e mai per percorso: «C:\\...\\x.exe» o «..\\x» non partono;
- gli indirizzi si aprono solo dal loro elenco (ms-settings:, steam:), e
  mai dall'indice; «ms-msdt:», «file:///» no;
- un errore di Windows diventa una frase; senza niente di fatto resta il
  motivo dell'indice;
- main.py usa questo modulo, con lo stesso nome dello strumento e lo stesso
  parametro, e la dichiarazione rimanda i file a file_controller.

Niente si apre davvero: l'indice e la shell sono sostituiti.

Uso:
    python test_apri_programma.py
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Any

import actions.apri_programma as A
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


chiesti: list[str] = []
nell_indice: dict[str, str] = {}
aperti: list[str] = []
nel_path: dict[str, str] = {}
errore_shell: list[OSError] = []


def prova_lancio_finta(nome: str) -> tuple[bool, str]:
    chiesti.append(nome)
    if nome in nell_indice:
        return True, f"Ho aperto {nell_indice[nome]}."
    return False, f"Non ho trovato nessun programma che somigli a '{nome}' fra i 177 installati."


def shell_finta(cosa: str) -> None:
    if errore_shell:
        raise errore_shell[0]
    aperti.append(cosa)


def rifai() -> None:
    chiesti.clear()
    nell_indice.clear()
    aperti.clear()
    nel_path.clear()
    errore_shell.clear()


A.prova_lancio = prova_lancio_finta  # type: ignore[assignment]
A._apri_con_la_shell = shell_finta  # type: ignore[assignment]
A.shutil.which = lambda nome, *a, **k: nel_path.get(nome)  # type: ignore[assignment]
A.ATTESA_DOPO_LANCIO_S = 0.0
A.WINDOWS = True


class Registro:
    def __init__(self) -> None:
        self.righe: list[str] = []

    def write_log(self, riga: str) -> None:
        self.righe.append(riga)


def apri(nome: Any, player: Any = None) -> str:
    return A.apri_programma({"app_name": nome}, player=player)


print("--- 1. niente nome, niente Windows ---")
for vuoto in ("", "   ", None):
    rifai()
    r = apri(vuoto)
    check(f"{vuoto!r}: non apre niente e lo dice", not chiesti and not aperti and "quale programma" in r, r)
rifai()
A.WINDOWS = False
r = apri("Chrome")
check("fuori da Windows lo dice, senza provare", not chiesti and "Windows" in r, r)
A.WINDOWS = True

print("--- 2. l'indice ---")
rifai()
nell_indice["Spotify"] = "spotify"
reg = Registro()
r = apri("Spotify", player=reg)
check("trovato col nome detto: il messaggio dell'indice", r == "Ho aperto spotify.", r)
check("e basta un tentativo", chiesti == ["Spotify"], str(chiesti))
check("il registro dell'HUD ha la richiesta", reg.righe == ["[open_app] Spotify"], str(reg.righe))

rifai()
nell_indice["Visual Studio Code"] = "visual studio code"
r = apri("VSCode")
check("il sinonimo si prova dopo il nome detto", chiesti == ["VSCode", "Visual Studio Code"], str(chiesti))
check("e apre", r == "Ho aperto visual studio code.", r)

rifai()
nell_indice["Calcolatrice"] = "calcolatrice"
apri("  Calcolatrice ")
check("il nome si ripulisce, e senza doppioni fra nome e sinonimo", chiesti == ["Calcolatrice"], str(chiesti))
rifai()
nell_indice["taskmgr"] = "task manager"
r = apri("Gestione attività")
check("accenti e maiuscole non contano per i sinonimi", chiesti == ["Gestione attività", "taskmgr"], str(chiesti))

print("--- 3. il PATH ---")
rifai()
nel_path["cmd"] = r"C:\Windows\System32\cmd.exe"
r = apri("prompt dei comandi")
check("cmd, che l'indice non ha, si apre dal PATH", aperti == [r"C:\Windows\System32\cmd.exe"], str(aperti))
check("e la risposta lo dice col nome detto", r == "Ho aperto prompt dei comandi.", r)

for pericoloso in (r"C:\Users\Pc\Downloads\x.exe", r"..\x", "sub/x", "cmd & calc"):
    rifai()
    nel_path[pericoloso] = r"C:\qualunque.exe"
    r = apri(pericoloso)
    check(f"{pericoloso!r}: dal PATH no", aperti == [], r)

rifai()
r = apri("Programma Inesistente")
check("niente di niente: il motivo dell'indice", "fra i 177 installati" in r and not aperti, r)

print("--- 4. gli indirizzi ---")
rifai()
r = apri("impostazioni")
check("impostazioni -> ms-settings:", aperti == ["ms-settings:"], str(aperti))
check("e l'indirizzo non si cerca nell'indice", "ms-settings:" not in chiesti, str(chiesti))
rifai()
apri("ms-settings:display")
check("una pagina delle impostazioni", aperti == ["ms-settings:display"], str(aperti))
check("senza passare dall'indice", chiesti == [], str(chiesti))
rifai()
apri("steam://open/games")
check("steam: e' nell'elenco", aperti == ["steam://open/games"], str(aperti))
for vietato in ("ms-msdt:/id PCWDiagnostic", "ms-msdt:x", "file:///C:/x.exe", "search-ms:query=x",
                "ms-settings:display&calc", "javascript:alert(1)"):
    rifai()
    r = apri(vietato)
    check(f"{vietato!r}: non si apre", aperti == [] and chiesti == [], r)
    check("  e la risposta dice perche'", r.startswith("Non apro"), r)

print("--- 5. Windows dice di no ---")
rifai()
errore_shell.append(OSError(2, "Impossibile trovare il file specificato"))
r = apri("impostazioni")
check("un errore della shell diventa una frase", r.startswith("Non sono riuscito") and "Impossibile" in r, r)

print("--- 6. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.apri_programma", "from actions.apri_programma" in sorgente
      and "from actions.open_app" not in sorgente)
dichiarazione = None
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value == "open_app":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione open_app c'e'", dichiarazione is not None)
if dichiarazione:
    check("con app_name obbligatorio", dichiarazione["parameters"].get("required") == ["app_name"])
    check("e rimanda i file a file_controller", "file_controller" in dichiarazione["description"]
          and "action='open'" in dichiarazione["description"])

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
