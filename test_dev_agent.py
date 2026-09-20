"""
test_dev_agent.py
------------------
Il nome del progetto non diventa un comando.

dev_agent apriva VS Code con `subprocess.Popen([cmd, cartella],
shell=True)`. Su Windows shell=True rimette insieme gli argomenti in una
riga per cmd.exe: un nome di progetto con & o | — e il nome lo propone il
modello — sarebbe diventato un secondo comando. Adesso il nome passa da
una regex (lettere, numeri, - e _), la cartella resta dentro
V.O.I.D.Projects, e VS Code si lancia con gli argomenti come lista.

Uso:
    python test_dev_agent.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import actions.dev_agent as A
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


print("--- 1. il nome del progetto ---")
buoni = [("snake_gioco", "snake_gioco"), ("Sito-Web2", "Sito-Web2"), ("  calcolatrice  ", "calcolatrice"),
         ("gioco di carte", "gioco_di_carte")]
for detto, atteso in buoni:
    check(f"«{detto}» → {atteso}", A.nome_progetto(detto) == atteso, f"({A.nome_progetto(detto)})")

cattivi = [
    "app & calc",                       # un secondo comando
    "app && shutdown /s",
    "app | more",
    "app; rm -rf /",
    "../../Windows/System32",
    "..",
    ".",
    "",
    "   ",
    "$(calc)",
    "`calc`",
    "app\nshutdown",
    "app\"; calc; \"",
    "%USERPROFILE%",
]
for cattivo in cattivi:
    pulito = A.nome_progetto(cattivo)
    check(f"«{cattivo[:26]!r}»: ripulito", A._NOME_PROGETTO.match(pulito) is not None
          and not (set(pulito) & set(" &|;$`\"'\n\\/%()")), f"({pulito})")
check("un nome lunghissimo si accorcia", len(A.nome_progetto("x" * 300)) <= 60)
check("un nome tutto simboli diventa quello predefinito",
      A.nome_progetto("&&&") == A.NOME_PREDEFINITO and A.nome_progetto("") == A.NOME_PREDEFINITO)

print("--- 2. la cartella resta dentro V.O.I.D.Projects ---")
radice = A.PROJECTS_DIR.resolve()
for detto in ("snake", "../fuori", "..\\..\\Windows", "..", "", "C:\\Windows\\System32"):
    cartella = A.cartella_progetto(detto)
    check(f"«{detto[:24]}» → dentro la cartella dei progetti",
          cartella.is_relative_to(radice) and cartella != radice, f"({cartella})")

print("--- 3. VS Code si apre senza shell ---")
# Il controllo si fa sull'albero del codice, non sul testo: "shell=True"
# scritto in un commento o in una docstring non è una chiamata.
import ast  # noqa: E402

albero = ast.parse(Path(A.__file__).read_text(encoding="utf-8"))
con_shell = [n.lineno for n in ast.walk(albero) if isinstance(n, ast.Call)
             for k in n.keywords if k.arg == "shell" and getattr(k.value, "value", False) is True]
check("nessuna chiamata con shell=True nel modulo", not con_shell, f"(righe {con_shell})")

chiamate: list[dict] = []
vero_popen = subprocess.Popen
vero_sleep = A.time.sleep


class PopenFinto:
    def __init__(self, args, **kw):
        chiamate.append({"args": args, "kw": kw})


subprocess.Popen = PopenFinto  # type: ignore[assignment,misc]
A.time.sleep = lambda s: None  # type: ignore[assignment]
try:
    cartella = A.cartella_progetto("app & calc")
    aperto = A._open_vscode(cartella)
    if chiamate:
        args, kw = chiamate[0]["args"], chiamate[0]["kw"]
        check("gli argomenti sono una lista", isinstance(args, list) and len(args) >= 2, f"({args})")
        check("shell=False", kw.get("shell") is False, f"({kw.get('shell')})")
        check("l'ultimo argomento è la cartella, e non contiene simboli di shell",
              str(args[-1]) == str(cartella) and not (set(Path(args[-1]).name) & set("&|;$`\"'")),
              f"({args[-1]})")
        check("un .cmd passa da cmd.exe con /c, non da una riga composta",
              not str(args[0]).lower().endswith((".cmd", ".bat")) or "/c" in args, f"({args[:3]})")
    else:
        check("VS Code non installato: non si lancia niente e lo dice", aperto is False)
finally:
    subprocess.Popen = vero_popen  # type: ignore[assignment,misc]
    A.time.sleep = vero_sleep  # type: ignore[assignment]

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
