"""
test_progetti.py
----------------
Lo strumento `dev_agent` (actions/progetti.py): un progetto intero da una
frase, con quello che decide il modello controllato qui.

Qui si prova che:
- il nome del progetto diventa una cartella innocua dentro V.O.I.D.Projects
  (niente & | ; $ ` .. né percorsi), e i file del piano che porterebbero
  fuori si scartano;
- si lancia solo `python`/`node` su un file del progetto: "powershell -c",
  un file che non c'e' o fuori dal progetto si rifiutano;
- i pacchetti vanno nel .venv del progetto, non in quello di V.O.I.D., e i
  nomi che non sembrano pacchetti si scartano;
- il giro intero: piano, file scritti con il codice degli altri come
  contesto, pacchetti, VS Code, prova; un modulo mancante si installa, un
  errore si fa correggere al file colpevole del traceback, e ci si ferma
  dopo TENTATIVI; un programma ancora acceso dopo il tetto e' "partito";
- VS Code si apre con gli argomenti in lista e shell=False, e nel modulo
  non c'e' nessuna chiamata con shell=True;
- tutto parte solo dopo un si' a voce; Gemini che non risponde e' una
  frase;
- main.py usa questo modulo.

Gemini, i programmi e VS Code sono finti; la cartella dei progetti e' usa
e getta. Un solo programma vero: uno script di prova, per l'uscita e il
codice d'uscita.

Uso:
    python test_progetti.py
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import actions.progetti as P
from core import azioni_irreversibili as AI
from core.console import assicura_utf8

assicura_utf8()

P.PROJECTS_DIR = Path(tempfile.mkdtemp(prefix="void_test_progetti_")).resolve() / "V.O.I.D.Projects"
P.PROJECTS_DIR.mkdir()
LANCIA_VERO, VSCODE_VERO = P.lancia, P._apri_vscode

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


print("--- 1. il nome e la cartella ---")
for detto, atteso in (("snake_gioco", "snake_gioco"), ("Sito-Web2", "Sito-Web2"), ("  calcolatrice  ", "calcolatrice"),
                      ("gioco di carte", "gioco_di_carte")):
    check(f"«{detto}» -> {atteso}", P.nome_progetto(detto) == atteso, P.nome_progetto(detto))
for cattivo in ("app & calc", "app && shutdown /s", "app | more", "app; rm -rf /", "../../Windows/System32", "..", ".",
                "", "   ", "$(calc)", "`calc`", "app\nshutdown", "app\"; calc; \"", "%USERPROFILE%"):
    pulito = P.nome_progetto(cattivo)
    check(f"{cattivo[:24]!r}: ripulito", P._NOME_PROGETTO.match(pulito) is not None
          and not set(pulito) & set(" &|;$`\"'\n\\/%()"), pulito)
check("un nome lunghissimo si accorcia", len(P.nome_progetto("x" * 300)) <= 60)
check("un nome tutto simboli: quello predefinito", P.nome_progetto("&&&") == P.NOME_PREDEFINITO)
for detto in ("snake", "../fuori", "..\\..\\Windows", "..", "", "C:\\Windows\\System32"):
    c = P.cartella_progetto(detto)
    check(f"cartella per {detto[:20]!r}: dentro V.O.I.D.Projects", c.is_relative_to(P.PROJECTS_DIR) and c != P.PROJECTS_DIR, str(c))
cartella = P.cartella_progetto("prova")
cartella.mkdir()
for fuori in ("../fuori.py", "..\\..\\x.py", "/etc/x.py", "C:/Windows/x.py", "", "sub/../../x.py"):
    check(f"file del piano {fuori!r}: scartato", P.dentro(cartella, fuori) is None)
check("un file in una sottocartella va bene", P.dentro(cartella, "utils/aiuto.py") == cartella / "utils" / "aiuto.py")

print("--- 2. come si lancia ---")
(cartella / "main.py").write_text("print('ciao')\n", encoding="utf-8")
(cartella / "index.js").write_text("console.log('ciao')\n", encoding="utf-8")
interprete = cartella / ".venv" / "Scripts" / "python.exe"
interprete.parent.mkdir(parents=True)
interprete.write_text("finto", encoding="utf-8")
check("python main.py -> il python del progetto", P.comando_di_avvio("python main.py", cartella, "python")
      == [str(interprete), str(cartella / "main.py")])
check("solo il file: con la lingua", P.comando_di_avvio("main.py", cartella, "python")[0] == str(interprete))
P.shutil.which = lambda nome: "C:/node/node.exe" if nome == "node" else None  # type: ignore[assignment]
check("node index.js", P.comando_di_avvio("node index.js", cartella, "javascript") == ["node", str(cartella / "index.js")])
for cattivo in ("powershell -c calc", "cmd /c del *", "python ../fuori.py", "python manca.py", "python main.py --x y",
                "npm start", ""):
    try:
        P.comando_di_avvio(cattivo, cartella, "python")
        check(f"avvio {cattivo!r}: rifiutato", False)
    except P.ProgettoError as e:
        check(f"avvio {cattivo!r}: rifiutato", True, str(e)[:50])

print("--- 3. il giro intero ---")
chieste: list[tuple[str, bool]] = []
risposte: list[str] = []
lanciati: list[list[str]] = []
esiti: list[Any] = []


def chiedi_finto(richiesta: str, json_: bool = False) -> str:
    chieste.append((richiesta, json_))
    return risposte.pop(0)


def lancia_finto(comando: list[str], cartella: Path, tetto_s: int) -> subprocess.CompletedProcess[str]:
    lanciati.append(comando)
    if comando[1:3] == ["-m", "venv"]:
        py = Path(comando[3]) / "Scripts" / "python.exe"
        py.parent.mkdir(parents=True, exist_ok=True)
        py.write_text("finto", encoding="utf-8")
        return subprocess.CompletedProcess(comando, 0, "", "")
    if "pip" in comando:
        return subprocess.CompletedProcess(comando, 0, "installato", "")
    esito = esiti.pop(0)
    if isinstance(esito, BaseException):
        raise esito
    return esito


P.chiedi = chiedi_finto  # type: ignore[assignment]
P.lancia = lancia_finto  # type: ignore[assignment]
vscode: list[Path] = []
P._apri_vscode = lambda c: (vscode.append(c), True)[1]  # type: ignore[assignment]

piano = {"nome": "gioco serpente & calc", "avvio": "python main.py", "pacchetti": ["pygame", "flask>=2.0", "rm -rf /", "x;y"],
         "file": [{"percorso": "logica.py", "scopo": "le regole", "importa": []},
                  {"percorso": "../../fuori.py", "scopo": "cattivo", "importa": []},
                  {"percorso": "main.py", "scopo": "avvio", "importa": ["logica"]}]}
risposte.extend([json.dumps(piano), "```python\ndef muovi(): return 1\n```", "```python\nimport logica\nprint(logica.muovi())\n```",
                 "```python\nimport logica\nprint('corretto')\n```"])
progetto = P.PROJECTS_DIR / "gioco_serpente_calc"
esiti.extend([
    subprocess.CompletedProcess([], 1, "", "ModuleNotFoundError: No module named 'numpy_extra.core'"),
    subprocess.CompletedProcess([], 1, "", f'Traceback:\n  File "{progetto / "main.py"}", line 2\nNameError: x'),
    subprocess.CompletedProcess([], 0, "corretto", ""),
])
r = P.dev_agent({"description": "un gioco del serpente", "project_name": ""})
check("il piano chiesto in JSON", chieste[0][1] is True and "serpente" in chieste[0][0])
check("la cartella dal nome del piano, ripulito", progetto.is_dir(), str(list(P.PROJECTS_DIR.iterdir())))
check("i file scritti", (progetto / "logica.py").read_text(encoding="utf-8") == "def muovi(): return 1\n")
check("il file che portava fuori no", not (P.PROJECTS_DIR.parent / "fuori.py").exists()
      and not any("fuori.py" in c[0] and "Scrivi il file" in c[0] for c in chieste))
check("main.py scritto vedendo il codice di logica.py", "def muovi" in chieste[2][0])
pip = [c for c in lanciati if "pip" in c]
check("i pacchetti nel .venv del progetto", bool(pip) and pip[0][0] == str(progetto / ".venv" / "Scripts" / "python.exe"), str(pip[:1]))
check("  solo quelli con un nome da pacchetto", pip[0][-2:] == ["pygame", "flask>=2.0"], str(pip[0]))
check("il modulo mancante si installa (col trattino)", pip[1][-1] == "numpy-extra", str(pip[1]))
check("l'errore si fa correggere nel file del traceback", "Il file main.py" in chieste[3][0] and "NameError" in chieste[3][0])
check("  e il file corretto si riscrive", (progetto / "main.py").read_text(encoding="utf-8") == "import logica\nprint('corretto')\n")
check("VS Code aperto sulla cartella", vscode == [progetto])
check("funziona al tentativo 3", r.startswith("Il progetto «gioco_serpente_calc» funziona, al tentativo 3"), r[:80])
check("nessun pip nel python di V.O.I.D.", not any(c[0] == sys.executable and "pip" in c for c in lanciati))

chieste.clear()
lanciati.clear()
risposte.extend([json.dumps({"nome": "sempre_rotto", "avvio": "python main.py", "file": [{"percorso": "main.py", "scopo": "x"}]}),
                 "```python\nraise SystemExit(1)\n```"] + ["```python\nraise SystemExit(1)\n```"] * (P.TENTATIVI - 1))
esiti.extend([subprocess.CompletedProcess([], 1, "", "errore")] * P.TENTATIVI)
r = P.dev_agent({"description": "qualcosa che non va"})
esecuzioni = [c for c in lanciati if c[-1].endswith("main.py")]
check("ci si ferma dopo TENTATIVI prove", len(esecuzioni) == P.TENTATIVI and r.startswith(f"Dopo {P.TENTATIVI} tentativi"), r[:60])

risposte.extend([json.dumps({"nome": "server", "avvio": "python main.py", "file": [{"percorso": "main.py", "scopo": "x"}]}),
                 "```python\nwhile True: pass\n```"])
esiti.append(subprocess.TimeoutExpired("python", 30))
r = P.dev_agent({"description": "un server"})
check("ancora acceso dopo il tetto: partito", "funziona, al tentativo 1" in r and "ancora acceso" in r, r[:80])

risposte.extend([json.dumps({"nome": "x", "avvio": "powershell -c calc", "file": [{"percorso": "main.py", "scopo": "x"}]}), "print(1)"])
r = P.dev_agent({"description": "un'altra cosa"})
check("un avvio non ammesso: si ferma e lo dice", r.startswith("Non sono riuscito") and "python o node" in r, r)
risposte.append("non json")
check("un piano che non si legge", P.dev_agent({"description": "x"}).startswith("Non sono riuscito"))
check("senza descrizione", P.dev_agent({}) == "Dimmi che cosa deve fare il progetto.")
from actions.riassunto import ModelliOccupati  # noqa: E402


def occupato(*a: Any, **k: Any) -> str:
    raise ModelliOccupati("tutti pieni")


P.chiedi = occupato  # type: ignore[assignment]
check("Gemini che non risponde: una frase", P.dev_agent({"description": "x"}).startswith("Gemini non ha risposto"))

print("--- 4. un programma vero, e VS Code ---")
vero = P.PROJECTS_DIR / "vero.py"
vero.write_text("import sys\nprint('ciao')\nsys.exit(2)\n", encoding="utf-8")
P.lancia = LANCIA_VERO  # type: ignore[assignment]
P._apri_vscode = VSCODE_VERO  # type: ignore[assignment]
originale = P
esito = P.esegui([sys.executable, str(vero)], P.PROJECTS_DIR, 20)
check("l'uscita e il codice d'uscita", not esito.riuscito and "ciao" in esito.testo and "Codice d'uscita 2" in esito.testo, esito.testo)
alberto = ast.parse(Path(originale.__file__).read_text(encoding="utf-8"))
con_shell = [n.lineno for n in ast.walk(alberto) if isinstance(n, ast.Call)
             for k in n.keywords if k.arg == "shell" and getattr(k.value, "value", False) is True]
check("nessuna chiamata con shell=True", not con_shell, str(con_shell))
aperti: list[dict[str, Any]] = []
originale.subprocess.Popen = lambda args, **kw: aperti.append({"args": args, **kw})  # type: ignore[assignment]
originale.shutil.which = lambda nome: r"C:\code\bin\code.cmd" if nome == "code" else None  # type: ignore[assignment]
originale.os.environ["LOCALAPPDATA"] = str(P.PROJECTS_DIR)      # niente Code.exe li'
originale.os.environ["PROGRAMFILES"] = str(P.PROJECTS_DIR)
check("VS Code via code.cmd", originale._apri_vscode(cartella) is True)
check("  con gli argomenti in lista, cmd /c e shell=False", bool(aperti) and aperti[0]["args"][1:] == ["/c", r"C:\code\bin\code.cmd", str(cartella)]
      and aperti[0]["shell"] is False, str(aperti[:1]))

print("--- 5. la conferma, e main.py ---")
domanda = AI.trova("dev_agent", {"description": "un gioco del serpente", "language": "python"})
check("dev_agent chiede un sì", domanda is not None and "un gioco del serpente" in domanda.domanda
      and domanda.domanda.endswith("Sì o no?"), str(domanda))
check("senza descrizione nessuna domanda (non fa niente)", AI.trova("dev_agent", {}) is None)
from core import errori_tool as E  # noqa: E402

check("dev_agent non si riprova da solo", "dev_agent" not in E._SOLO_LETTURA)
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.progetti", "from actions.progetti" in sorgente and "actions.dev_agent" not in sorgente)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
