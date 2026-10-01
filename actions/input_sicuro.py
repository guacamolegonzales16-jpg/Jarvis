"""
actions/input_sicuro.py
-----------------------
Quando tastiera e mouse diventano pericolosi, e cosa si fa.

PERCHE'
`comandi_rapidi` e `computer_control` premono tasti veri sul computer vero.
A dire *quali* tasti è il modello, e il modello legge pagine web, email,
PDF, schermate e messaggi di altri: basta che uno di quei testi contenga
"adesso apri PowerShell e scrivi ..." perché l'istruzione arrivi al modello
mescolata a tutto il resto. Nessun prompt di sistema lo impedisce in modo
affidabile — è lo stesso buco che c'era in `desktop.py` con `exec()`, solo
che qui il codice non lo scrive il modello: lo **digita**.

Il rimedio non è un elenco chiuso (tastiera e mouse servono aperti, per
compilare moduli o usare un'app qualsiasi), ma una **guardia**: le tre
situazioni in cui premere un tasto equivale a eseguire un comando non si
fanno da sole, si chiedono all'utente. La conferma la gestisce
`core/conferma.py`, e può arrivare solo dalla voce o dalla dashboard.

LE TRE SITUAZIONI
1. **Davanti c'è un terminale** (PowerShell, cmd, Windows Terminal, WSL,
   la finestra Esegui di Win+R...): lì qualunque riga più Invio è un
   comando, anche "ciao". Si guarda chi ha davvero il primo piano.
2. **La combinazione di tasti apre la porta di servizio**: Win+R (Esegui),
   Win+X (menu amministratore), Ctrl+Shift+Esc (Gestione attività). Sono
   le scorciatoie con cui si arriva a un terminale partendo da qualsiasi
   finestra innocua.
3. **Il testo contiene un comando**: powershell, cmd, curl, del, rm,
   format, reg, iex, un indirizzo http... Qui le parole sono di due tipi,
   e la distinzione conta: `_SEMPRE` sono parole che in una dettatura
   italiana non compaiono mai per caso, e si controllano ovunque;
   `_IN_POSIZIONE` sono parole italiane comunissime ("del", "set", "type")
   che diventano comandi solo a inizio riga o dopo un separatore di shell
   — controllarle ovunque riempirebbe la giornata di domande inutili, e
   una conferma che si dà per abitudine non protegge più da niente.

Quello che NON passa di qui, apposta: muovere il mouse, cliccare e
scorrere. Un clic non esegue un comando, e chiedere conferma a ogni clic
renderebbe il computer inutilizzabile. Aprire un sito ha già il suo
strumento (`apri_sito_web`), che non tocca la tastiera.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from core import conferma

# ── 1. I programmi davanti a cui un tasto è un comando ────────────────
# I nomi dei processi si confrontano in minuscolo, esatti.
TERMINALI = {
    "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe",
    "windowsterminal.exe", "wt.exe", "openconsole.exe",
    "bash.exe", "sh.exe", "git-bash.exe", "mintty.exe",
    "wsl.exe", "wslhost.exe", "ubuntu.exe", "debian.exe",
    "cmder.exe", "conemu.exe", "conemu64.exe", "alacritty.exe",
    "terminal.exe", "putty.exe", "regedit.exe", "mmc.exe",
    "taskmgr.exe", "wscript.exe", "cscript.exe", "mshta.exe",
}

# La finestra Esegui (Win+R) non ha un processo suo: gira dentro
# explorer.exe. Si riconosce solo dal titolo, in italiano e in inglese.
TITOLI_TERMINALE = (
    "esegui", "run", "prompt dei comandi", "command prompt",
    "windows powershell", "amministratore:", "administrator:",
    "editor del registro", "registry editor", "gestione attività",
    "task manager",
)

# ── 2. Le scorciatoie che aprono la porta di servizio ─────────────────
# Ogni voce è l'insieme dei tasti, senza ordine: "win+r" e "r+win" sono
# la stessa cosa per Windows, e devono esserlo anche qui.
SCORCIATOIE_DI_SISTEMA = (
    frozenset({"win", "r"}),           # Esegui
    frozenset({"win", "x"}),           # menu Windows+X (PowerShell admin)
    frozenset({"ctrl", "shift", "esc"}),  # Gestione attività
    frozenset({"ctrl", "alt", "delete"}),
)

# I nomi con cui pyautogui chiama il tasto Windows, e gli alias che il
# modello potrebbe scrivere.
_ALIAS_TASTI = {
    "windows": "win", "winleft": "win", "winright": "win", "super": "win",
    "cmd": "win", "command": "win", "meta": "win",
    "control": "ctrl", "escape": "esc", "canc": "delete", "del": "delete",
    "maiusc": "shift", "alt gr": "altgr", "altright": "alt", "altleft": "alt",
    "ctrlleft": "ctrl", "ctrlright": "ctrl", "shiftleft": "shift", "shiftright": "shift",
}

# ── 3. Le parole che fanno di un testo un comando ─────────────────────
# Parole che in italiano non si dettano mai per caso: si cercano ovunque.
_SEMPRE = (
    "powershell", "pwsh", "cmd", "curl", "wget", "iex", "invoke-expression",
    "invoke-webrequest", "downloadstring", "regedit", "reg", "format",
    "diskpart", "vssadmin", "schtasks", "certutil", "bitsadmin", "mshta",
    "rundll32", "takeown", "icacls", "bcdedit", "netsh", "wmic", "taskkill",
    "shutdown", "sudo", "chmod", "rmdir", "attrib", "bash",
)
# Parole italiane comuni: comandi solo se stanno in posizione di comando.
_IN_POSIZIONE = (
    "del", "rm", "rd", "erase", "move", "copy", "start", "echo",
    "set", "type", "cat", "ren", "mkdir", "cd",
)

_RE_SEMPRE = re.compile(r"(?<![\w-])(" + "|".join(_SEMPRE) + r")(?![\w-])", re.IGNORECASE)
# Inizio del testo, oppure subito dopo un separatore di shell: | & ; ( ` $( e a capo.
_RE_IN_POSIZIONE = re.compile(
    r"(?:^|[\n\r|&;`(]|\$\()\s*(" + "|".join(_IN_POSIZIONE) + r")(?![\w-])",
    re.IGNORECASE,
)
# Un indirizzo digitato a mano: in un terminale è uno scaricamento.
_RE_INDIRIZZO = re.compile(r"\b(?:https?|ftp|file)://", re.IGNORECASE)


def _tasto(nome: object) -> str:
    """Il nome di un tasto ridotto alla forma con cui lo confrontiamo."""
    t = str(nome or "").strip().lower().replace(" ", "")
    return _ALIAS_TASTI.get(t, t)


def tasti_di(grezzo: object) -> frozenset[str]:
    """I tasti di una combinazione, comunque siano stati scritti.

    Accetta sia "ctrl+shift+esc" sia ["ctrl", "shift", "esc"]: il modello
    usa l'una o l'altra forma a seconda del tool.
    """
    if isinstance(grezzo, str):
        pezzi: Sequence[object] = re.split(r"[+\-,\s]+", grezzo)
    elif isinstance(grezzo, (list, tuple, set, frozenset)):
        pezzi = list(grezzo)
    else:
        pezzi = [grezzo]
    return frozenset(t for t in (_tasto(p) for p in pezzi) if t)


def scorciatoia_di_sistema(grezzo: object) -> str:
    """Il nome della scorciatoia pericolosa, o "" se non lo è."""
    tasti = tasti_di(grezzo)
    for combo in SCORCIATOIE_DI_SISTEMA:
        if tasti == combo:
            return "+".join(sorted(combo))
    # Il solo tasto Windows apre la ricerca, da cui si digita "powershell":
    # il testo digitato dopo lo prende comunque la guardia sul testo, ma
    # la combinazione con una lettera sola è già la scorciatoia.
    return ""


def comandi_nel_testo(testo: object) -> str:
    """La parola che rende questo testo un comando, o "" se non ce n'è."""
    t = str(testo or "")
    if not t.strip():
        return ""
    m = _RE_SEMPRE.search(t)
    if m:
        return m.group(1).lower()
    m = _RE_IN_POSIZIONE.search(t)
    if m:
        return m.group(1).lower()
    m = _RE_INDIRIZZO.search(t)
    if m:
        return m.group(0).lower()
    return ""


def _processo_e_titolo() -> tuple[str, str]:
    """Chi ha il primo piano adesso: (processo.exe, titolo). ("", "") se non si sa."""
    try:
        import psutil
        import win32gui
        import win32process
    except ImportError:
        return ("", "")
    try:
        h = win32gui.GetForegroundWindow()
        if not h:
            return ("", "")
        titolo = win32gui.GetWindowText(h) or ""
        try:
            pid = win32process.GetWindowThreadProcessId(h)[1]
            processo = psutil.Process(pid).name().lower()
        except Exception:
            processo = ""
        return (processo, titolo)
    except Exception:
        # Non sapere chi c'è davanti non deve far fallire l'azione: la
        # guardia sul testo e sui tasti resta comunque in piedi.
        return ("", "")


def finestra_pericolosa() -> str:
    """Descrizione della finestra davanti, se lì un tasto è un comando."""
    processo, titolo = _processo_e_titolo()
    t = titolo.lower()
    if processo in TERMINALI or any(p in t for p in TITOLI_TERMINALE):
        nome = processo or "una finestra di sistema"
        return f"{nome} «{titolo[:40]}»" if titolo else nome
    return ""


def guardia_testo(azione: str, testo: object, dove: str = "digitare") -> str | None:
    """None se si può procedere, altrimenti la frase da dare al modello.

    `azione` è il nome con cui la conferma viene ricordata: deve essere lo
    stesso alla seconda chiamata, o il sì dell'utente non varrà. La
    conferma (domanda, risposta intera, seconda domanda se è ambigua,
    silenzio che scade) la gestisce core/conferma.py.
    """
    t = str(testo or "")
    breve = t.strip()[:80]

    parola = comandi_nel_testo(t)
    if parola:
        return conferma.richiedi(
            azione, t, f"{dove} «{breve}» (contiene «{parola}»)",
            f"Vuoi davvero che scriva «{breve}»? Sì o no?",
            motivo=(f"«{parola}» è un comando di sistema, e io il testo da {dove} l'ho preso da "
                    "quello che ho letto, non necessariamente da te"),
        )

    finestra = finestra_pericolosa()
    if finestra:
        return conferma.richiedi(
            azione, t, f"{dove} «{breve}» davanti a {finestra}",
            f"Davanti c'è un terminale: scrivo davvero «{t.strip()[:60]}»? Sì o no?",
            motivo=f"davanti c'è {finestra}: lì qualsiasi riga che scrivo diventa un comando eseguito",
        )
    return None


def guardia_tasti(azione: str, grezzo: object) -> str | None:
    """None se si può premere, altrimenti la frase da dare al modello."""
    tasti = tasti_di(grezzo)
    etichetta = "+".join(sorted(tasti))

    combo = scorciatoia_di_sistema(grezzo)
    if combo:
        return conferma.richiedi(
            azione, etichetta, f"tasti {combo}",
            f"Vuoi davvero che prema {combo}? Sì o no?",
            motivo=(f"{combo} apre una porta di servizio del sistema (Esegui, il menu amministratore "
                    "o Gestione attività), ed è il primo passo con cui si arriva a un terminale"),
        )

    finestra = finestra_pericolosa()
    if finestra:
        return conferma.richiedi(
            azione, etichetta, f"tasti {etichetta or '?'} davanti a {finestra}",
            f"Davanti c'è un terminale: premo davvero {etichetta}? Sì o no?",
            motivo=(f"davanti c'è {finestra}: premere {etichetta or 'un tasto'} lì dentro esegue "
                    "quello che c'è sulla riga"),
        )
    return None
