"""
test_codice.py
--------------
Lo strumento `code_helper` (actions/codice.py).

Qui si prova che:
- write salva il codice di Gemini (senza i ``` intorno) sul Desktop o dove
  detto, con l'estensione del linguaggio; edit, explain e optimize lavorano
  sul file o sul codice dato;
- run esegue davvero un programma Python (in una cartella usa e getta) e
  dice uscita, errori e codice d'uscita; riuscito vuol dire codice 0, non
  "nessuna parola error"; un tempo scaduto si ferma e si dice;
- build riprova facendo correggere a Gemini finche' funziona, e si ferma
  dopo TENTATIVI;
- screen_debug manda la fotografia e, con un file, salva la correzione;
- i file fuori dalle cartelle dell'utente non si leggono, non si scrivono
  e non si eseguono, neanche con ..;
- `auto` capisce l'azione dalle parole, e run e build (anche arrivati come
  auto) chiedono un si' a voce (core/azioni_irreversibili.py);
- main.py usa questo modulo, con lo stesso nome dello strumento.

Gemini e lo schermo sono finti; le cartelle sono usa e getta.

Uso:
    python test_codice.py
"""

from __future__ import annotations

import ast
import sys
import tempfile
from pathlib import Path
from typing import Any

import actions.apri_file as AF
import actions.codice as C
from core import azioni_irreversibili as AI
from core.console import assicura_utf8

assicura_utf8()

_casa = Path(tempfile.mkdtemp(prefix="void_test_codice_"))
DESKTOP, DOCUMENTI, FUORI = _casa / "Desktop", _casa / "Documenti", _casa / "fuori"
for c in (DESKTOP, DOCUMENTI, FUORI):
    c.mkdir()
AF.cartella_nota = lambda nome: DESKTOP if nome == "desktop" else DOCUMENTI  # type: ignore[assignment]
AF.cartelle_personali = lambda: [DESKTOP, DOCUMENTI]  # type: ignore[assignment]

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


richieste: list[Any] = []
risposte: list[str] = []


def chiedi_finto(contenuto: Any) -> str:
    richieste.append(contenuto)
    return risposte.pop(0) if risposte else "```python\nprint('ciao')\n```"


C.chiedi = chiedi_finto  # type: ignore[assignment]


def fai(**p: Any) -> str:
    return C.code_helper(p)


def rifai() -> None:
    richieste.clear()
    risposte.clear()


print("--- 1. write, edit, explain, optimize ---")
rifai()
risposte.append("Ecco:\n```python\ndef somma(a, b):\n    return a + b\n```\nFine.")
r = fai(action="write", description="una funzione che somma due numeri")
scritto = DESKTOP / "void_code.py"
check("write salva sul Desktop, col .py", scritto.read_text(encoding="utf-8") == "def somma(a, b):\n    return a + b\n")
check("  senza i ``` e le parole intorno", "Ecco" not in scritto.read_text(encoding="utf-8"))
check("  e la risposta dice dove, con un'anteprima", str(scritto) in r and "def somma" in r, r)
check("  la richiesta dice il linguaggio e cosa fare", "python" in richieste[0] and "somma due numeri" in richieste[0])
rifai()
fai(action="write", description="x", language="JavaScript", output_path="progetti/app")
check("output_path relativo va sul Desktop; l'estensione non si inventa", (DESKTOP / "progetti" / "app").exists())
rifai()
fai(action="write", description="x", language="powershell")
check("powershell -> .ps1", (DESKTOP / "void_code.ps1").exists())

rifai()
risposte.append("```python\ndef somma(a, b):\n    return a + b + 0\n```")
r = fai(action="edit", file_path=str(scritto), description="aggiungi uno zero")
check("edit riscrive il file", scritto.read_text(encoding="utf-8").endswith("+ 0\n") and "Ho modificato" in r, r)
check("  mandando a Gemini la modifica e il file", "aggiungi uno zero" in richieste[0] and "def somma" in richieste[0])
rifai()
risposte.append("")
before = scritto.read_text(encoding="utf-8")
r = fai(action="edit", file_path=str(scritto), description="rompi tutto")
check("una risposta vuota non svuota il file", scritto.read_text(encoding="utf-8") == before and "com'era" in r, r)

rifai()
risposte.append("Somma due numeri.")
check("explain su un file", fai(action="explain", file_path="void_code.py") == "Somma due numeri."
      and "def somma" in richieste[0])
rifai()
risposte.append("Stampa ciao.")
check("explain sul codice dato", fai(action="explain", code="print('ciao')") == "Stampa ciao."
      and "print('ciao')" in richieste[0])

rifai()
risposte.append("```python\nsomma = lambda a, b: a + b\n```")
r = fai(action="optimize", file_path=str(scritto))
check("optimize riscrive il file e conta le righe", scritto.read_text(encoding="utf-8") == "somma = lambda a, b: a + b\n"
      and "2 righe prima, 1 adesso" in r, r)

print("--- 2. run, davvero ---")
prova = DOCUMENTI / "prova.py"
prova.write_text("import sys\nprint('argomenti:', sys.argv[1:])\nprint('0 error', file=sys.stderr)\n",
                 encoding="utf-8")
r = fai(action="run", file_path=str(prova), args='uno "due tre"')
check("esegue e riporta l'uscita, con gli argomenti fra virgolette tenuti insieme", "argomenti: ['uno', 'due tre']" in r, r)
check("le barre dei percorsi restano", C.argomenti_da(r'C:\cartella\file.txt "D:\a b"') == [r"C:\cartella\file.txt", r"D:\a b"],
      str(C.argomenti_da(r'C:\cartella\file.txt "D:\a b"')))
check("«0 error» sugli errori non vuol dire fallito: conta il codice d'uscita", r.startswith("Eseguito."), r)
rotto = DOCUMENTI / "rotto.py"
rotto.write_text("raise SystemExit(3)\n", encoding="utf-8")
r = fai(action="run", file_path=str(rotto))
check("un codice d'uscita diverso da 0 e' un fallimento", r.startswith("Non è andato") and "Codice d'uscita 3" in r, r)
lento = DOCUMENTI / "lento.py"
lento.write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
r = fai(action="run", file_path=str(lento), timeout=1)
check("un tempo scaduto si ferma e si dice", "non ha finito in 1 secondi" in r, r)
(DOCUMENTI / "dati.xyz").write_text("x", encoding="utf-8")
check("un file che non si sa eseguire", "Non so eseguire un file .xyz" in fai(action="run", file_path=str(DOCUMENTI / "dati.xyz")))

print("--- 3. build ---")
C.TENTATIVI = 3
rifai()
risposte.extend(["```python\nraise SystemExit(1)\n```", "```python\nraise SystemExit(2)\n```",
                 "```python\nprint('finalmente')\n```"])
r = fai(action="build", description="stampa finalmente", output_path=str(DOCUMENTI / "costruito.py"))
check("build riprova finche' funziona", r.startswith("Funziona, al tentativo 3") and "finalmente" in r, r)
check("  mandando a Gemini l'errore di prima", "Codice d'uscita 2" in richieste[2], str(richieste[2])[:120])
rifai()
risposte.extend(["```python\nraise SystemExit(1)\n```"] * 3)
esecuzioni: list[list[str]] = []
_lancia_vero = C.lancia
C.lancia = lambda comando, cartella, tetto: (esecuzioni.append(comando), _lancia_vero(comando, cartella, tetto))[1]  # type: ignore[assignment]
r = fai(action="build", description="non ce la farà", output_path=str(DOCUMENTI / "mai.py"))
C.lancia = _lancia_vero  # type: ignore[assignment]
check("e dopo TENTATIVI si ferma dicendo dov'e' l'ultima versione",
      r.startswith("Dopo 3 tentativi non funziona") and "mai.py" in r and len(richieste) == 3, r[:80])
check("  dopo esattamente TENTATIVI esecuzioni", len(esecuzioni) == 3, str(len(esecuzioni)))

print("--- 4. screen_debug ---")
import actions.cattura as CA  # noqa: E402

CA.schermo = lambda: (b"\xff\xd8finto", "image/jpeg")  # type: ignore[assignment]
rifai()
risposte.append("Vedo NameError: x non definita.\n```python\nx = 1\nprint(x)\n```")
debug = DOCUMENTI / "debug.py"
debug.write_text("print(x)\n", encoding="utf-8")
r = fai(action="screen_debug", description="che errore c'è?", file_path=str(debug))
parti = richieste[0]
check("manda la fotografia", isinstance(parti, list) and getattr(parti[0], "inline_data", None) is not None)
check("  con la domanda e il file", "che errore c'è?" in parti[1] and "print(x)" in parti[1])
check("  e salva la correzione nel file", debug.read_text(encoding="utf-8") == "x = 1\nprint(x)\n" and "Ho salvato" in r, r)

print("--- 5. fuori dalle cartelle ---")
fuori = FUORI / "segreto.py"
fuori.write_text("print('segreto')\n", encoding="utf-8")
for azione in ("run", "edit", "explain", "optimize"):
    rifai()
    r = fai(action=azione, file_path=str(fuori), description="x")
    check(f"{azione} fuori: no, e Gemini non lo vede", r.startswith("Non l'ho fatto") and not richieste, r)
r = fai(action="run", file_path=str(DOCUMENTI / ".." / "fuori" / "segreto.py"))
check("neanche con ..", r.startswith("Non l'ho fatto"), r)
r = fai(action="write", description="x", output_path=str(FUORI / "nuovo.py"))
check("write fuori: no", r.startswith("Non l'ho fatto") and not (FUORI / "nuovo.py").exists(), r)
check("fuori resta com'era", fuori.read_text(encoding="utf-8") == "print('segreto')\n")
# e_personale vero, con Download fra le cartelle personali: la cartella di
# V.O.I.D. ci sta dentro, ma resta fuori (li' ci sono .env e il codice che
# parte al prossimo avvio), e AppData non e' mai personale.
_vere = AF.cartelle_personali
AF.cartelle_personali = lambda: [AF.CARTELLA_VOID.parent, DESKTOP]  # type: ignore[assignment]
check("la cartella di V.O.I.D. non e' personale, anche se sta in Download",
      not AF.e_personale(AF.CARTELLA_VOID / ".env") and not AF.e_personale(AF.CARTELLA_VOID / "main.py"))
check("  ma il resto di Download si'", AF.e_personale(AF.CARTELLA_VOID.parent / "compiti.pdf"))
check("AppData no", not AF.e_personale(Path.home() / "AppData" / "Roaming" / "x.py"))
r = fai(action="explain", file_path=str(AF.CARTELLA_VOID / "main.py"))
check("  e code_helper non legge main.py di V.O.I.D.", r.startswith("Non l'ho fatto"), r)
AF.cartelle_personali = _vere  # type: ignore[assignment]
check("un file che non c'e'", "non trovo il file" in fai(action="run", file_path=str(DOCUMENTI / "manca.py")))

print("--- 6. auto, e la conferma ---")
for parole, file, attesa in (("esegui il programma", "a.py", "run"), ("modifica la funzione", "a.py", "edit"),
                             ("spiega cosa fa", "a.py", "explain"), ("ottimizza", "a.py", "optimize"),
                             ("che errore vedi sullo schermo?", "", "screen_debug"),
                             ("scrivi un programma e fallo funzionare", "", "build"),
                             ("un programma che conta le parole", "", "write"), ("", "a.py", "explain"),
                             ("dimmi qualcosa", "a.py", "explain")):
    check(f"auto: {parole!r} -> {attesa}", C.azione_da({"action": "auto", "description": parole, "file_path": file})
          == attesa, C.azione_da({"action": "auto", "description": parole, "file_path": file}))
domanda = AI.trova("code_helper", {"action": "run", "file_path": str(prova)})
check("run chiede un sì", domanda is not None and domanda.domanda == "Vuoi che esegua il programma prova.py? Sì o no?",
      str(domanda))
domanda = AI.trova("code_helper", {"action": "build", "description": "un gioco"})
check("build chiede un sì", domanda is not None and "un gioco" in domanda.domanda)
args = {"action": "auto", "description": "esegui questo", "file_path": "a.py"}
prepara = AI.da_preparare("code_helper", args)
check("auto si prepara prima del controllo", prepara is not None)
if prepara is not None:
    check("  e un run detto a parole chiede un sì", AI.trova("code_helper", prepara(args)) is not None)
for azione in ("write", "edit", "explain", "optimize", "screen_debug"):
    check(f"{azione}: nessuna domanda", AI.trova("code_helper", {"action": azione, "description": "x",
                                                                 "file_path": "a.py"}) is None)
from core import errori_tool as E  # noqa: E402

check("code_helper non si riprova da solo", "code_helper" not in E._SOLO_LETTURA)

print("--- 7. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.codice", "from actions.codice" in sorgente and "actions.code_helper" not in sorgente)
check("senza speak: il risultato lo dice Gemini", '"code_helper": lambda a: code_helper(a, player=ui)' in sorgente)
dichiarazione = None
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value == "code_helper":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione code_helper c'e'", dichiarazione is not None)
if dichiarazione:
    check("con le stesse azioni del modulo", set(dichiarazione["parameters"]["properties"]["action"]["enum"]) == set(C.AZIONI))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
