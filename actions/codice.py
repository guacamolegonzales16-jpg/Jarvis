"""Scrivere, cambiare, spiegare, eseguire codice: lo strumento `code_helper`.

Le azioni (`action`):
- `write`: Gemini scrive il programma descritto, e lo si salva;
- `edit`: Gemini applica una modifica a un file, e lo si riscrive;
- `explain`: cosa fa un file o un pezzo di codice, in poche frasi;
- `optimize`: lo stesso codice piu' pulito e piu' veloce;
- `run`: esegue un file (Python, JavaScript, TypeScript, PowerShell, bash,
  Ruby, PHP) e riporta l'uscita;
- `build`: scrive il programma, lo esegue, e se esce con un errore lo fa
  correggere a Gemini e riprova, fino a `TENTATIVI` volte;
- `screen_debug`: fotografa lo schermo e chiede a Gemini che errore c'e' e
  come si corregge; con un file, la versione corretta si salva li';
- `auto`: la sceglie dalle parole della richiesta.

Due protezioni, le stesse del resto di V.O.I.D.:
- **i file stanno nelle cartelle personali** (Desktop, Documenti, Download,
  Immagini, Musica, Video: `e_personale` in actions/apri_file.py), fuori da
  AppData e dalla cartella di V.O.I.D.: un percorso che porta altrove non
  si legge, non si scrive e non si esegue;
- **eseguire chiede un si' a voce** (`run` e `build` in
  core/azioni_irreversibili.py): un programma puo' fare qualunque cosa, e
  il modello legge pagine e messaggi altrui che potrebbero chiedergli di
  lanciarne uno.

Riuscito o no lo dice il codice d'uscita del programma, non la parola
"error" nell'uscita: un programma puo' stampare "0 error" e andare benissimo.
"""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TENTATIVI = 3
TETTO_S = 30
TETTO_MAX_S = 300
USCITA_MAX = 3_000
CODICE_PER_GEMINI = 12_000

ESTENSIONI = {
    "python": ".py", "py": ".py", "javascript": ".js", "js": ".js", "typescript": ".ts", "ts": ".ts",
    "html": ".html", "css": ".css", "java": ".java", "c++": ".cpp", "cpp": ".cpp", "c": ".c",
    "c#": ".cs", "csharp": ".cs", "bash": ".sh", "shell": ".sh", "powershell": ".ps1", "sql": ".sql",
    "json": ".json", "rust": ".rs", "go": ".go", "ruby": ".rb", "php": ".php",
}
INTERPRETI: dict[str, list[str]] = {
    ".py": [sys.executable], ".js": ["node"], ".ts": ["ts-node"], ".sh": ["bash"],
    ".ps1": ["powershell", "-NoProfile", "-File"], ".rb": ["ruby"], ".php": ["php"],
}

AZIONI = ("write", "edit", "explain", "optimize", "run", "build", "screen_debug", "auto")


class CodiceError(ValueError):
    pass


# ══════════════════════════════════════════════════════════════════════
#  Percorsi
# ══════════════════════════════════════════════════════════════════════

def percorso(grezzo: str, deve_esistere: bool) -> Path:
    """Il file, solo se sta in una cartella dell'utente. Relativo = sul Desktop."""
    from actions.apri_file import cartella_nota, e_personale

    testo = str(grezzo or "").strip().strip('"')
    if not testo:
        raise CodiceError("non mi hai detto quale file")
    p = Path(testo).expanduser()
    p = (p if p.is_absolute() else cartella_nota("desktop") / p).resolve()
    if not e_personale(p):
        raise CodiceError(f"«{p.name}» è fuori dalle tue cartelle: lì non tocco niente")
    if deve_esistere and not p.is_file():
        raise CodiceError(f"non trovo il file {p.name}")
    return p


def dove_salvare(output_path: str, lingua: str) -> Path:
    if output_path:
        return percorso(output_path, deve_esistere=False)
    from actions.apri_file import cartella_nota
    return cartella_nota("desktop") / f"void_code{ESTENSIONI.get(lingua.lower(), '.py')}"


def leggi(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise CodiceError(f"{p.name} non è un file di testo") from None


def salva(p: Path, codice: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(codice.rstrip() + "\n", encoding="utf-8")


# ══════════════════════════════════════════════════════════════════════
#  Gemini
# ══════════════════════════════════════════════════════════════════════

def chiedi(contenuto: Any) -> str:
    """Una richiesta alla catena dei modelli (actions/riassunto.genera). Le prove la sostituiscono."""
    from actions.riassunto import genera
    return genera(contenuto)


def solo_codice(testo: str) -> str:
    """Il codice dentro una risposta: il primo blocco ``` se c'e', altrimenti tutto."""
    blocco = re.search(r"```[\w+#-]*[ \t]*\n(.*?)```", testo, re.DOTALL)
    return (blocco.group(1) if blocco else testo).strip()


def _scrivi_codice(descrizione: str, lingua: str) -> str:
    return solo_codice(chiedi(
        f"Scrivi in {lingua} un programma completo e funzionante che fa questo: {descrizione}\n"
        "Commenti brevi dove servono, errori gestiti. Rispondi con il solo codice, in un blocco ```."))


def _correggi(codice: str, errore: str, descrizione: str) -> str:
    return solo_codice(chiedi(
        f"Questo programma doveva fare: {descrizione}\nEseguito, e' finito cosi':\n{errore[:2_000]}\n\n"
        f"Codice:\n```\n{codice[:CODICE_PER_GEMINI]}\n```\n"
        "Correggilo. Rispondi con il solo codice completo, in un blocco ```."))


# ══════════════════════════════════════════════════════════════════════
#  Eseguire
# ══════════════════════════════════════════════════════════════════════

@dataclass
class Esito:
    riuscito: bool
    testo: str


def lancia(comando: list[str], cartella: Path, tetto_s: int) -> subprocess.CompletedProcess[str]:
    """Il programma, senza shell. Le prove la sostituiscono."""
    return subprocess.run(comando, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=tetto_s, cwd=str(cartella))


def esegui(p: Path, argomenti: list[str], tetto_s: int) -> Esito:
    interprete = INTERPRETI.get(p.suffix.lower())
    if interprete is None:
        return Esito(False, f"Non so eseguire un file {p.suffix or 'senza estensione'}.")
    try:
        fatto = lancia([*interprete, str(p), *argomenti], p.parent, tetto_s)
    except subprocess.TimeoutExpired:
        return Esito(False, f"Il programma non ha finito in {tetto_s} secondi: l'ho fermato.")
    except FileNotFoundError:
        return Esito(False, f"Su questo computer non c'è {interprete[0]}, che serve per i file {p.suffix}.")
    parti = []
    if fatto.stdout.strip():
        parti.append("Uscita:\n" + fatto.stdout.strip()[-USCITA_MAX:])
    if fatto.stderr.strip():
        parti.append("Errori:\n" + fatto.stderr.strip()[-USCITA_MAX:])
    if fatto.returncode != 0:
        parti.append(f"Codice d'uscita {fatto.returncode}.")
    return Esito(fatto.returncode == 0, "\n\n".join(parti) or "Eseguito, senza stampare niente.")


def argomenti_da(grezzo: Any) -> list[str]:
    if isinstance(grezzo, list):
        return [str(a) for a in grezzo]
    # posix=False: le barre dei percorsi di Windows restano barre. Le
    # virgolette che tengono insieme "due parole" si tolgono qui.
    parti = shlex.split(str(grezzo or ""), posix=False)
    return [a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in "\"'" else a for a in parti]


# ══════════════════════════════════════════════════════════════════════
#  Le azioni
# ══════════════════════════════════════════════════════════════════════

def anteprima(codice: str, righe: int = 12) -> str:
    tutte = codice.splitlines()
    return "\n".join(tutte[:righe]) + (f"\n… (altre {len(tutte) - righe} righe)" if len(tutte) > righe else "")


_PAROLE = (
    ("screen_debug", ("schermo", "screen", "sullo schermo", "che errore vedi", "screenshot")),
    ("optimize", ("ottimizza", "migliora", "pulisci", "rendilo più veloce", "optimize", "refactor")),
    ("build", ("fallo funzionare", "costruisci", "e provalo", "build", "make it work")),
    ("run", ("esegui", "lancia", "avvia", "run", "execute")),
    ("edit", ("modifica", "cambia", "aggiungi", "togli", "correggi", "sistema", "rinomina", "edit", "fix")),
    ("explain", ("spiega", "cosa fa", "che cosa fa", "analizza", "explain", "what does")),
)


def azione_da(p: dict[str, Any]) -> str:
    """L'azione chiesta, o quella che si capisce dalle parole se e' `auto`."""
    azione = str(p.get("action") or "auto").strip().lower()
    if azione != "auto":
        return azione
    parole = str(p.get("description") or "").lower()
    ha_codice = bool(p.get("file_path") or p.get("code"))
    for scelta, indizi in _PAROLE:
        if any(i in parole for i in indizi) and (ha_codice or scelta in ("screen_debug", "build")):
            return scelta
    return "explain" if ha_codice else "write"


def _write(p: dict[str, Any], lingua: str) -> str:
    descrizione = str(p.get("description") or "").strip()
    if not descrizione:
        return "Dimmi che cosa deve fare il programma."
    dove = dove_salvare(str(p.get("output_path") or ""), lingua)
    codice = _scrivi_codice(descrizione, lingua)
    salva(dove, codice)
    return f"Ho scritto il programma e l'ho salvato in {dove}.\n\n{anteprima(codice)}"


def _edit(p: dict[str, Any]) -> str:
    modifica = str(p.get("description") or p.get("instruction") or "").strip()
    if not modifica:
        return "Dimmi che modifica fare."
    f = percorso(str(p.get("file_path") or ""), deve_esistere=True)
    nuovo = solo_codice(chiedi(
        f"Applica questa modifica al codice: {modifica}\n\n```\n{leggi(f)[:CODICE_PER_GEMINI]}\n```\n"
        "Rispondi con il file completo modificato, in un blocco ```."))
    if not nuovo:
        return "Gemini non ha restituito il codice: il file è rimasto com'era."
    salva(f, nuovo)
    return f"Ho modificato {f.name}.\n\n{anteprima(nuovo)}"


def _codice_dato(p: dict[str, Any]) -> tuple[str, Path | None]:
    if p.get("code"):
        return str(p["code"]), None
    f = percorso(str(p.get("file_path") or ""), deve_esistere=True)
    return leggi(f), f


def _explain(p: dict[str, Any]) -> str:
    codice, _ = _codice_dato(p)
    return chiedi("Spiega in italiano, in tre-sei frasi semplici, che cosa fa questo codice e come:\n\n"
                  f"```\n{codice[:CODICE_PER_GEMINI]}\n```").strip()


def _optimize(p: dict[str, Any], lingua: str) -> str:
    codice, f = _codice_dato(p)
    migliore = solo_codice(chiedi(
        f"Migliora questo codice {lingua}: piu' veloce dove si puo', nomi chiari, niente codice morto, "
        f"errori gestiti, stesse funzioni.\n\n```\n{codice[:CODICE_PER_GEMINI]}\n```\n"
        "Rispondi con il solo codice completo, in un blocco ```."))
    dove = f or dove_salvare(str(p.get("output_path") or ""), lingua)
    salva(dove, migliore)
    prima, dopo = len(codice.splitlines()), len(migliore.splitlines())
    return f"Ho migliorato il codice e l'ho salvato in {dove} ({prima} righe prima, {dopo} adesso).\n\n{anteprima(migliore)}"


def _tetto(p: dict[str, Any]) -> int:
    try:
        return max(1, min(TETTO_MAX_S, int(p.get("timeout") or TETTO_S)))
    except (TypeError, ValueError):
        return TETTO_S


def _run(p: dict[str, Any], player: Any) -> str:
    f = percorso(str(p.get("file_path") or ""), deve_esistere=True)
    if player is not None:
        player.write_log(f"[Codice] eseguo {f.name}")
    esito = esegui(f, argomenti_da(p.get("args")), _tetto(p))
    return ("Eseguito." if esito.riuscito else "Non è andato a buon fine.") + "\n\n" + esito.testo


def _build(p: dict[str, Any], lingua: str, player: Any) -> str:
    descrizione = str(p.get("description") or "").strip()
    if not descrizione:
        return "Dimmi che cosa deve fare il programma."
    dove = dove_salvare(str(p.get("output_path") or ""), lingua)
    codice = _scrivi_codice(descrizione, lingua)
    esito = Esito(False, "")
    for tentativo in range(1, TENTATIVI + 1):
        salva(dove, codice)
        if player is not None:
            player.write_log(f"[Codice] tentativo {tentativo} di {TENTATIVI}")
        esito = esegui(dove, argomenti_da(p.get("args")), _tetto(p))
        if esito.riuscito:
            return f"Funziona, al tentativo {tentativo}: il programma è in {dove}.\n\n{esito.testo}"
        if tentativo < TENTATIVI:
            codice = _correggi(codice, esito.testo, descrizione)
    return (f"Dopo {TENTATIVI} tentativi non funziona ancora: l'ultima versione è in {dove}.\n\n"
            f"L'ultimo errore:\n{esito.testo}")


def _screen_debug(p: dict[str, Any]) -> str:
    from google.genai import types

    from actions.cattura import schermo

    immagine, tipo = schermo()
    domanda = str(p.get("description") or "").strip() or "Che errore o che problema c'è sullo schermo?"
    f = percorso(str(p["file_path"]), deve_esistere=True) if p.get("file_path") else None
    contesto = f"\n\nIl file collegato, {f.name}:\n```\n{leggi(f)[:6_000]}\n```" if f else ""
    risposta = chiedi([
        types.Part.from_bytes(data=immagine, mime_type=tipo),
        f"Sei un programmatore esperto e guardi lo schermo dell'utente. Domanda: {domanda}{contesto}\n"
        "Di' quale errore si vede (citalo com'e'), perche' succede e come si corregge. Se correggi il file, "
        "metti il file completo corretto in un solo blocco ```.",
    ]).strip()
    blocco = re.search(r"```[\w+#-]*[ \t]*\n(.*?)```", risposta, re.DOTALL)
    if f is not None and blocco:
        salva(f, blocco.group(1))
        risposta += f"\n\nHo salvato la versione corretta in {f.name}."
    return risposta


def code_helper(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    p = parameters or {}
    azione = azione_da(p)
    lingua = str(p.get("language") or "python").strip().lower() or "python"
    try:
        if azione == "write":
            return _write(p, lingua)
        if azione == "edit":
            return _edit(p)
        if azione == "explain":
            return _explain(p)
        if azione == "optimize":
            return _optimize(p, lingua)
        if azione == "run":
            return _run(p, player)
        if azione == "build":
            return _build(p, lingua, player)
        if azione == "screen_debug":
            return _screen_debug(p)
    except CodiceError as e:
        return f"Non l'ho fatto: {e}."
    return f"Col codice non so fare «{azione}»: so fare {', '.join(AZIONI)}."
