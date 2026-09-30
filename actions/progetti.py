"""Un progetto intero, da una frase: lo strumento `dev_agent`.

«Fammi un gioco del serpente in Python» diventa: un piano (i file, in
ordine di dipendenza, il file da lanciare, i pacchetti), i file scritti uno
per uno da Gemini sapendo cosa c'e' negli altri, i pacchetti installati,
VS Code aperto sulla cartella, e il progetto eseguito e corretto finche'
parte, al massimo `TENTATIVI` volte. I progetti stanno in
Desktop\\V.O.I.D.Projects, uno per cartella.

Quello che il modello decide, qui si controlla:
- **il nome** diventa una cartella dentro V.O.I.D.Projects (lettere, numeri,
  - e _): prima un nome con & arrivava a cmd.exe;
- **i file del piano** restano dentro la cartella del progetto: un percorso
  come "../../x.py" si scarta;
- **si lancia solo** `python <file del progetto>` o `node <file del
  progetto>`: il comando lo propone il modello, e "powershell -c …" non e'
  un modo di provare un gioco;
- **i pacchetti** vanno in un ambiente Python del progetto (`.venv` nella
  sua cartella), non in quello di V.O.I.D.: un pacchetto sbagliato rompe
  il progetto, non l'assistente; i nomi devono sembrare nomi di pacchetti;
- **tutto parte solo dopo un si' a voce** (core/azioni_irreversibili.py):
  si scrive ed esegue codice e si installano pacchetti.

Riuscito o no lo dice il codice d'uscita; un programma che dopo `tetto`
secondi e' ancora acceso (un server, una finestra) si considera partito.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROJECTS_DIR = Path.home() / "Desktop" / "V.O.I.D.Projects"
NOME_PREDEFINITO = "progetto_void"
_NOME_PROGETTO = re.compile(r"^[A-Za-z0-9_-]{1,60}$")
_PACCHETTO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}(\[[\w,.-]+\])?([<>=!~]=?[\w.*]+)?$")
TENTATIVI = 5
INSTALLAZIONI_AUTOMATICHE = 3
TETTO_S = 30
FILE_MAX = 25
CODICE_ALTRI = 1_500


class ProgettoError(RuntimeError):
    pass


def nome_progetto(grezzo: Any) -> str:
    """Il nome della cartella: lettere, numeri, - e _. Quello che non va diventa _ o il nome predefinito."""
    pulito = re.sub(r"[^A-Za-z0-9_-]", "_", str(grezzo or "").strip())
    pulito = re.sub(r"_{2,}", "_", pulito).strip("_-")[:60]
    return pulito if _NOME_PROGETTO.match(pulito) else NOME_PREDEFINITO


def cartella_progetto(nome: Any) -> Path:
    """La cartella del progetto, sempre dentro PROJECTS_DIR e mai PROJECTS_DIR stessa."""
    radice = PROJECTS_DIR.resolve()
    cartella = (radice / nome_progetto(nome)).resolve()
    return cartella if cartella.is_relative_to(radice) and cartella != radice else radice / NOME_PREDEFINITO


def dentro(cartella: Path, relativo: Any) -> Path | None:
    """Il file del piano dentro la cartella del progetto, o None se porta fuori."""
    testo = str(relativo or "").strip().replace("\\", "/")
    if not testo or testo.startswith("/") or re.match(r"^[A-Za-z]:", testo):
        return None
    percorso = (cartella / testo).resolve()
    return percorso if percorso.is_relative_to(cartella.resolve()) and percorso != cartella.resolve() else None


# ══════════════════════════════════════════════════════════════════════
#  Il piano
# ══════════════════════════════════════════════════════════════════════

@dataclass
class FileDelPiano:
    percorso: str
    scopo: str
    importa: list[str] = field(default_factory=list)


@dataclass
class Piano:
    nome: str
    avvio: str
    file: list[FileDelPiano]
    pacchetti: list[str]


def chiedi(richiesta: str, json_: bool = False) -> str:
    """Alla catena dei modelli (actions/riassunto.genera). Le prove la sostituiscono."""
    from actions.riassunto import genera

    if not json_:
        return genera(richiesta)
    from google.genai import types
    return genera(richiesta, types.GenerateContentConfig(response_mime_type="application/json"))


def solo_codice(testo: str) -> str:
    blocco = re.search(r"```[\w+#-]*[ \t]*\n(.*?)```", testo, re.DOTALL)
    return (blocco.group(1) if blocco else testo).strip() + "\n"


def pianifica(descrizione: str, lingua: str) -> Piano:
    grezzo = chiedi(
        f"Progetta un progetto {lingua} minimo e completo che fa questo: {descrizione}\n"
        "JSON con: nome (snake_case), avvio (il file da lanciare, relativo), file (lista di oggetti con percorso "
        "relativo, scopo, importa = i moduli del progetto che usa), pacchetti (solo quelli da installare, non la "
        "libreria standard). I file in ordine: prima quelli che non importano niente, l'avvio per ultimo. "
        f"Al massimo {FILE_MAX} file.", json_=True)
    try:
        dati = json.loads(grezzo)
        file = [FileDelPiano(str(f["percorso"]), str(f.get("scopo") or ""), [str(i) for i in f.get("importa") or []])
                for f in dati["file"]][:FILE_MAX]
        return Piano(str(dati.get("nome") or ""), str(dati["avvio"]), file, [str(x) for x in dati.get("pacchetti") or []])
    except (ValueError, KeyError, TypeError) as e:
        raise ProgettoError(f"il piano di Gemini non si legge ({type(e).__name__})") from None


def scrivi_file(f: FileDelPiano, piano: Piano, descrizione: str, lingua: str, scritti: dict[str, str]) -> str:
    elenco = "\n".join(f"- {x.percorso}: {x.scopo}" for x in piano.file)
    usati = "".join(f"\n\n{p} (gia' scritto):\n```\n{c[:CODICE_ALTRI]}\n```" for p, c in scritti.items()
                    if any(p.replace("/", ".").removesuffix(".py").removesuffix(".js") == i for i in f.importa))
    return solo_codice(chiedi(
        f"Progetto {lingua}: {descrizione}\nFile del progetto:\n{elenco}{usati}\n\n"
        f"Scrivi il file {f.percorso} ({f.scopo}), completo e funzionante, senza segnaposto; gli import devono "
        f"corrispondere ai percorsi dei file qui sopra, e il progetto parte con «{piano.avvio}» dalla sua "
        "cartella. Rispondi con il solo codice, in un blocco ```."))


# ══════════════════════════════════════════════════════════════════════
#  Pacchetti ed esecuzione
# ══════════════════════════════════════════════════════════════════════

@dataclass
class Esito:
    riuscito: bool
    testo: str


def lancia(comando: list[str], cartella: Path, tetto_s: int) -> subprocess.CompletedProcess[str]:
    """Senza shell. Le prove la sostituiscono."""
    return subprocess.run(comando, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=tetto_s, cwd=str(cartella))


def python_del_progetto(cartella: Path) -> Path:
    """L'interprete del .venv del progetto, creandolo se manca."""
    interprete = cartella / ".venv" / ("Scripts" if os.name == "nt" else "bin") / \
        ("python.exe" if os.name == "nt" else "python")
    if not interprete.exists():
        fatto = lancia([sys.executable, "-m", "venv", str(cartella / ".venv")], cartella, 180)
        if fatto.returncode != 0 or not interprete.exists():
            raise ProgettoError(f"non riesco a creare l'ambiente Python del progetto: {fatto.stderr.strip()[-200:]}")
    return interprete


def installa(pacchetti: list[str], cartella: Path) -> str:
    buoni = [p for p in pacchetti if _PACCHETTO.match(p.strip())]
    scartati = [p for p in pacchetti if p not in buoni]
    if not buoni:
        return "Nessun pacchetto da installare." + (f" Scartati: {', '.join(scartati)}." if scartati else "")
    fatto = lancia([str(python_del_progetto(cartella)), "-m", "pip", "install", "--disable-pip-version-check",
                    *buoni], cartella, 240)
    esito = "Installati: " + ", ".join(buoni) if fatto.returncode == 0 else \
        f"Installazione non riuscita: {fatto.stderr.strip()[-200:]}"
    return esito + (f". Scartati, non sembrano nomi di pacchetti: {', '.join(scartati)}." if scartati else "")


def comando_di_avvio(avvio: str, cartella: Path, lingua: str) -> list[str]:
    """`python x.py` o `node x.js`, con x un file del progetto. Altro non si lancia."""
    parti = avvio.strip().split()
    if len(parti) == 2 and parti[0].lower() in ("python", "python3", "py", "node"):
        programma, file = parti
    elif len(parti) == 1:
        programma, file = ("node" if lingua.lower() in ("javascript", "js", "node") else "python"), parti[0]
    else:
        raise ProgettoError(f"«{avvio}» non è un modo di lanciare il progetto che uso: solo python o node su un file")
    percorso = dentro(cartella, file)
    if percorso is None or not percorso.is_file():
        raise ProgettoError(f"il file da lanciare, {file}, non è nel progetto")
    if programma.lower() == "node":
        if not shutil.which("node"):
            raise ProgettoError("su questo computer non c'è Node.js")
        return ["node", str(percorso)]
    return [str(python_del_progetto(cartella)), str(percorso)]


def esegui(comando: list[str], cartella: Path, tetto_s: int) -> Esito:
    try:
        fatto = lancia(comando, cartella, tetto_s)
    except subprocess.TimeoutExpired:
        return Esito(True, f"È partito, e dopo {tetto_s} secondi era ancora acceso: è un programma che resta "
                           "aperto (una finestra, un server).")
    uscita = "\n".join(x for x in (fatto.stdout.strip()[-2_000:], fatto.stderr.strip()[-2_000:]) if x)
    return Esito(fatto.returncode == 0, (uscita or "Nessuna uscita.") +
                 ("" if fatto.returncode == 0 else f"\nCodice d'uscita {fatto.returncode}."))


def modulo_mancante(uscita: str) -> str | None:
    trovato = re.search(r"No module named ['\"]([A-Za-z0-9_.-]+)['\"]", uscita)
    return trovato.group(1).split(".")[0] if trovato else None


def file_colpevole(uscita: str, cartella: Path, piano: Piano) -> str:
    """Il file del progetto piu' in basso nel traceback, o quello di avvio."""
    del_progetto = {str(dentro(cartella, f.percorso)).lower(): f.percorso for f in piano.file}
    for citato in reversed(re.findall(r'File "([^"]+)"', uscita)):
        try:
            chiave = str(Path(citato).resolve()).lower()
        except OSError:
            continue
        if chiave in del_progetto:
            return del_progetto[chiave]
    return piano.avvio.split()[-1]


def _apri_vscode(cartella: Path) -> bool:
    candidati = [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe",
                 Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft VS Code" / "Code.exe"]
    eseguibile = next((str(c) for c in candidati if c.exists()), None)
    comando: list[str] | None = [eseguibile] if eseguibile else None
    if comando is None:
        trovato = shutil.which("code")
        if trovato is None:
            return False
        # code.cmd e' un file batch: passa da cmd /c, ma con gli argomenti separati.
        comando = [os.environ.get("COMSPEC", "cmd.exe"), "/c", trovato] if trovato.lower().endswith((".cmd", ".bat")) \
            else [trovato]
    try:
        subprocess.Popen([*comando, str(cartella)], shell=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    return True


# ══════════════════════════════════════════════════════════════════════
#  Lo strumento
# ══════════════════════════════════════════════════════════════════════

def costruisci(descrizione: str, lingua: str, nome: str, tetto_s: int, registro: Any = None) -> str:
    def nota(testo: str) -> None:
        print(f"[Progetti] {testo}")
        if registro is not None:
            registro.write_log(f"[Progetti] {testo}")

    nota("preparo il piano")
    piano = pianifica(descrizione, lingua)
    cartella = cartella_progetto(nome or piano.nome)
    cartella.mkdir(parents=True, exist_ok=True)
    # Un file che porterebbe fuori non si scrive, e non si mostra a Gemini fra quelli del progetto.
    for f in [f for f in piano.file if dentro(cartella, f.percorso) is None]:
        nota(f"scartato {f.percorso!r}: porterebbe fuori dal progetto")
    piano.file = [f for f in piano.file if dentro(cartella, f.percorso) is not None]
    scritti: dict[str, str] = {}
    for f in piano.file:
        destinazione = dentro(cartella, f.percorso)
        assert destinazione is not None
        nota(f"scrivo {f.percorso}")
        codice = scrivi_file(f, piano, descrizione, lingua, scritti)
        destinazione.parent.mkdir(parents=True, exist_ok=True)
        destinazione.write_text(codice, encoding="utf-8")
        scritti[f.percorso] = codice
    if not scritti:
        raise ProgettoError("il piano non aveva nessun file da scrivere dentro la cartella del progetto")
    python = lingua.lower() in ("python", "py")
    if python and piano.pacchetti:
        nota(installa(piano.pacchetti, cartella))
    vscode = _apri_vscode(cartella)
    comando = comando_di_avvio(piano.avvio, cartella, lingua)
    esito, installati = Esito(False, ""), 0
    for tentativo in range(1, TENTATIVI + 1):
        nota(f"lo provo ({tentativo} di {TENTATIVI})")
        esito = esegui(comando, cartella, tetto_s)
        if esito.riuscito:
            return (f"Il progetto «{cartella.name}» funziona, al tentativo {tentativo}: è in {cartella}"
                    + (", aperto in VS Code" if vscode else "") + f".\n\n{esito.testo}")
        if tentativo == TENTATIVI:
            break
        manca = modulo_mancante(esito.testo) if python else None
        if manca and installati < INSTALLAZIONI_AUTOMATICHE:
            installati += 1
            nota(installa([manca.replace("_", "-")], cartella))
            continue
        colpevole = file_colpevole(esito.testo, cartella, piano)
        percorso = dentro(cartella, colpevole)
        if percorso is None or colpevole not in scritti:
            continue
        nota(f"correggo {colpevole}")
        scritti[colpevole] = solo_codice(chiedi(
            f"Progetto {lingua}: {descrizione}\nEseguito con «{piano.avvio}», e' finito cosi':\n{esito.testo[-2_500:]}"
            f"\n\nIl file {colpevole}:\n```\n{scritti[colpevole]}\n```\nCorreggilo. Rispondi con il file completo, "
            "in un blocco ```."))
        percorso.write_text(scritti[colpevole], encoding="utf-8")
    return (f"Dopo {TENTATIVI} tentativi «{cartella.name}» non funziona ancora. È in {cartella}"
            + (", aperto in VS Code" if vscode else "") + f".\n\nL'ultimo errore:\n{esito.testo[-600:]}")


def dev_agent(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    p = parameters or {}
    descrizione = str(p.get("description") or "").strip()
    if not descrizione:
        return "Dimmi che cosa deve fare il progetto."
    lingua = str(p.get("language") or "python").strip().lower() or "python"
    try:
        tetto = max(5, min(120, int(p.get("timeout") or TETTO_S)))
    except (TypeError, ValueError):
        tetto = TETTO_S
    from actions.riassunto import RiassuntoError

    try:
        return costruisci(descrizione, lingua, str(p.get("project_name") or ""), tetto, player)
    except ProgettoError as e:
        return f"Non sono riuscito a fare il progetto: {e}."
    except RiassuntoError as e:
        return f"Gemini non ha risposto ({e}): quello che avevo già scritto è in {PROJECTS_DIR}."
