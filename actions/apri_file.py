"""Aprire un file o una cartella col programma che Windows usa per quel tipo.

Il guasto da cui nasce, del 2026-09-27: finiti i compiti di latino,
«apri il file dei compiti che hai appena fatto», e V.O.I.D. rispondeva
«non riesco ad aprire direttamente il file». Diceva il vero: nessuno
strumento sapeva aprire un file. file_controller li elencava, leggeva,
spostava e cancellava; open_app apriva i programmi, non i documenti.
Adesso c'e' l'azione 'open' di file_controller, che passa da qui.

Tre cose da sapere:

- **Si apre solo un elenco chiuso di tipi** (APRIBILI: documenti,
  immagini, suoni, video) e le cartelle. Su Windows «aprire» un file vuol
  dire far partire quello che il registro dice per quel tipo, e per molti
  tipi e' eseguire: .exe e .bat, ma anche .lnk, .url, .hta, .scr, .msc,
  .cpl, .appref-ms... L'elenco dei tipi pericolosi e' lungo e cambia,
  quello dei tipi da aprire e' corto. E il percorso lo propone il modello,
  che legge pagine web, mail e schermate altrui (vedi la sezione sicurezza
  di CLAUDE.md): un file scaricato non deve partire perche' una pagina lo
  ha chiesto.
- **Mai la finestra «Scegli un'app»**: per un tipo senza programma
  Windows apre OpenWith.exe davanti a tutto (con i compiti finiva davanti
  al libro, e i compiti dopo fallivano). Prima si guarda nel registro
  (`programma`); se il Word non ha un programma e accanto c'e' il PDF con
  lo stesso nome, che dice le stesse cose, si apre quello.
- **Il file si trova anche dal nome**: il modello sa come si chiama il
  file appena fatto («2026-09-28 Latino.pdf», dal messaggio [COMPITI]) ma
  non il percorso intero, e «Documenti\\V.O.I.D. Compiti\\...» non e' un
  percorso che Windows capisce. Si cerca prima nelle cartelle dei lavori
  di V.O.I.D., poi in Desktop, Documenti e Download; fra piu' file che
  vanno bene vince quello scritto per ultimo ("che hai appena fatto").
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

APRIBILI = frozenset({
    # documenti (niente .docm/.xlsm/.pptm: le macro sono codice)
    ".pdf", ".docx", ".doc", ".odt", ".rtf", ".txt", ".md", ".csv",
    ".xlsx", ".xls", ".ods", ".pptx", ".ppt", ".odp",
    # immagini
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".tif", ".tiff",
    # suoni e video
    ".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".wma",
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".m4v",
})

# Dove V.O.I.D. scrive i suoi lavori, dentro Documenti: compiti_libro,
# studio_libro, verifica_simulata.
CARTELLE_VOID = ("V.O.I.D. Compiti", "V.O.I.D. Studio", "V.O.I.D. Verifiche")

# Cercando per nome: quante voci si guardano al massimo per cartella, e
# quanto in profondita'. Documenti puo' essere enorme (OneDrive, progetti).
MASSIMO_VISTI = 5000
PROFONDITA = 4
_SALTA = {"node_modules", "venv", ".venv", "__pycache__", ".git", "AppData"}

# Parole che non dicono niente del file: "il file dei compiti di latino".
_VUOTE = {"il", "lo", "la", "gli", "le", "un", "uno", "una", "di", "del", "dello", "della", "dei",
          "degli", "delle", "da", "in", "per", "con", "che", "file", "documento", "void", "the", "of"}

# Le cartelle come le dice chi parla (o come le scrive il modello).
_CSIDL = {"desktop": 0x10, "documenti": 0x05, "immagini": 0x27, "musica": 0x0D, "video": 0x0E}
_ALIAS = {
    "desktop": "desktop", "scrivania": "desktop",
    "documents": "documenti", "documenti": "documenti", "my documents": "documenti",
    "downloads": "download", "download": "download",
    "pictures": "immagini", "immagini": "immagini",
    "music": "musica", "musica": "musica",
    "videos": "video", "video": "video",
    "home": "casa", "casa": "casa",
}


class ApriError(ValueError):
    """Non si apre: il messaggio e' gia' quello da dire all'utente."""


def cartella_nota(nome: str) -> Path:
    """Una cartella dell'utente, anche se Windows l'ha spostata (OneDrive)."""
    casa = Path.home()
    if nome == "casa":
        return casa
    if nome == "download":
        return casa / "Downloads"
    try:
        from win32com.shell import shell  # pyright: ignore[reportMissingModuleSource]
        return Path(shell.SHGetFolderPath(0, _CSIDL[nome], 0, 0))
    except Exception:
        return casa / {"desktop": "Desktop", "documenti": "Documents", "immagini": "Pictures",
                       "musica": "Music", "video": "Videos"}[nome]


# I nomi con cui le cartelle dell'utente stanno nella cartella di casa, in
# inglese (come le crea Windows) e in italiano (come a volte le rinomina chi usa il PC).
_NOMI_IN_CASA = ("Desktop", "Documents", "Documenti", "Downloads", "Download", "Pictures", "Immagini", "Music",
                 "Musica", "Videos", "Video")


def cartelle_consentite() -> list[Path]:
    """Dove si puo' aprire: la cartella di casa e le cartelle dell'utente, anche quelle spostate."""
    casa = Path.home()
    candidate = [casa, *(casa / n for n in _NOMI_IN_CASA)]
    candidate += [cartella_nota(n) for n in ("desktop", "documenti", "download", "immagini", "musica", "video")]
    return [c for c in candidate if c.exists()]


def cartelle_personali() -> list[Path]:
    """Dove si puo' SCRIVERE, cancellare o eseguire: solo le cartelle con i file dell'utente.

    `cartelle_consentite` comprende la cartella di casa intera, cioe' anche
    AppData (i profili dei browser, con le password salvate), .ssh e le
    impostazioni dei programmi: per aprire un documento va bene, per
    riscrivere un file o eseguire un programma no. Qui ci sono Desktop,
    Documenti, Download, Immagini, Musica e Video, anche spostati su
    OneDrive, e basta.
    """
    return [c for c in (cartella_nota(n) for n in ("desktop", "documenti", "download", "immagini", "musica",
                                                    "video")) if c.exists()]


# La cartella di V.O.I.D.: sta in Download, ma dentro ci sono .env (le chiavi),
# i ricordi e il codice che parte al prossimo avvio.
CARTELLA_VOID = Path(__file__).resolve().parent.parent


def e_personale(percorso: Path) -> bool:
    """Vero se `percorso` (gia' risolto) sta in una cartella personale, e fuori da quella di V.O.I.D."""
    return (any(percorso == c or percorso.is_relative_to(c) for c in cartelle_personali())
            and not percorso.is_relative_to(CARTELLA_VOID))


def radici() -> list[Path]:
    """Dove si cerca un file per nome, in ordine: prima i lavori di V.O.I.D."""
    documenti = cartella_nota("documenti")
    return [documenti / c for c in CARTELLE_VOID] + [
        cartella_nota("desktop"), documenti, cartella_nota("download")]


# ── Il programma ────────────────────────────────────────────────────────

_ASSOCF_NOTRUNCATE = 0x20
_ASSOCSTR_EXECUTABLE = 2
_ASSOCSTR_FRIENDLYAPPNAME = 4


def _associazione(estensione: str, cosa: int) -> str:
    import ctypes
    from ctypes import wintypes
    funzione = ctypes.windll.shlwapi.AssocQueryStringW
    funzione.argtypes = [ctypes.c_uint, ctypes.c_int, wintypes.LPCWSTR, wintypes.LPCWSTR,
                         wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    funzione.restype = ctypes.c_long
    lunghezza = wintypes.DWORD(1024)
    testo = ctypes.create_unicode_buffer(1024)
    if funzione(_ASSOCF_NOTRUNCATE, cosa, estensione, None, testo, ctypes.byref(lunghezza)) != 0:
        return ""
    return testo.value


def programma(estensione: str) -> str | None:
    """Il nome del programma che apre questo tipo; None se Windows chiederebbe quale.

    Misurato il 2026-09-27: per un tipo senza programma l'eseguibile
    registrato e' OpenWith.exe ("Scegli un'app"); per le app dello Store
    (Foto, Lettore multimediale) l'eseguibile non si legge (0x80070483) ma
    il nome si', e quelle si aprono.
    """
    if sys.platform != "win32":
        return "il programma predefinito"
    try:
        eseguibile = _associazione(estensione, _ASSOCSTR_EXECUTABLE)
        nome = _associazione(estensione, _ASSOCSTR_FRIENDLYAPPNAME)
    except (OSError, AttributeError):
        return None
    if eseguibile and Path(eseguibile).name.lower() == "openwith.exe":
        return None
    if eseguibile or nome:
        return nome or Path(eseguibile).stem
    return None


def _avvia(percorso: Path) -> None:
    """Apre davvero. A parte, cosi' le prove lo sostituiscono."""
    if sys.platform == "win32":
        os.startfile(str(percorso))  # type: ignore[attr-defined]
    else:
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(percorso)],
                       timeout=15, check=False)


# ── Trovare il file ─────────────────────────────────────────────────────

def _piano(testo: str) -> str:
    senza_accenti = unicodedata.normalize("NFKD", testo)
    return "".join(c for c in senza_accenti if not unicodedata.combining(c)).lower()


def _parole(testo: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _piano(testo))


def _dentro(percorso: Path) -> bool:
    for cartella in cartelle_consentite():
        radice = cartella.resolve()
        if percorso == radice or percorso.is_relative_to(radice):
            return True
    return False


def _diretto(testo: str) -> Path | None:
    """Il percorso scritto, se e' un percorso: assoluto, o da una cartella nota."""
    if testo.startswith("~") or Path(testo).is_absolute():
        return Path(testo).expanduser()
    pezzi = [p for p in re.split(r"[\\/]+", testo) if p]
    if not pezzi:
        return None
    primo = pezzi[0].strip().lower()
    if primo in _ALIAS:
        return cartella_nota(_ALIAS[primo]).joinpath(*pezzi[1:])
    for cartella in CARTELLE_VOID:
        if primo == cartella.lower():
            return cartella_nota("documenti").joinpath(cartella, *pezzi[1:])
    return None


def _combacia(chiesto: list[str], parole_percorso: list[str]) -> bool:
    """Ogni parola chiesta e' l'inizio di una parola del percorso.

    L'inizio e non la parola intera, e senza l'ultima lettera: "compito"
    deve trovare "Compiti", "latino" deve trovare "Latina".
    """
    for parola in chiesto:
        radice = parola if len(parola) <= 4 else parola[:-1]
        if not any(p.startswith(radice) for p in parole_percorso):
            return False
    return True


def _cerca(nome: str) -> Path | None:
    """Il file (o la cartella) che si chiama cosi', o che le somiglia di piu'."""
    estensione = Path(nome).suffix.lower() if Path(nome).suffix.lower() in APRIBILI else ""
    chiesto = [p for p in _parole(nome) if len(p) > 1 and p not in _VUOTE]
    esatto = _piano(nome.strip())
    if not chiesto:
        return None
    for radice in radici():
        if not radice.is_dir():
            continue
        trovati: list[tuple[bool, float, Path]] = []
        visti = 0
        for cartella, sottocartelle, file in os.walk(radice):
            corrente = Path(cartella)
            profondita = len(corrente.relative_to(radice).parts)
            sottocartelle[:] = [] if profondita >= PROFONDITA else [
                d for d in sottocartelle if not d.startswith(".") and d not in _SALTA]
            voci = [(d, True) for d in sottocartelle] + [(f, False) for f in file]
            for voce, e_cartella in voci:
                visti += 1
                if visti > MASSIMO_VISTI:
                    break
                percorso = corrente / voce
                if e_cartella:
                    # Una cartella si apre solo se la si nomina per intero.
                    if not estensione and _piano(voce) == esatto:
                        trovati.append((True, 0.0, percorso))
                    continue
                if Path(voce).suffix.lower() not in APRIBILI:
                    continue
                if estensione and Path(voce).suffix.lower() != estensione:
                    continue
                relativo = percorso.relative_to(radice.parent).as_posix()
                if not _combacia(chiesto, _parole(relativo)):
                    continue
                uguale = esatto in (_piano(voce), _piano(Path(voce).stem))
                try:
                    trovati.append((uguale, percorso.stat().st_mtime, percorso))
                except OSError:
                    continue
            if visti > MASSIMO_VISTI:
                break
        if trovati:
            return max(trovati, key=lambda t: (t[0], t[1]))[2]
    return None


def trova(richiesta: str) -> Path:
    """Dove sta il file chiesto. Solleva ApriError con la frase da dire."""
    testo = str(richiesta or "").strip().strip('"').strip("'").strip()
    if not testo:
        raise ApriError("non mi hai detto quale file aprire")
    if "\x00" in testo or len(testo) > 400:
        raise ApriError("quel percorso non è valido")
    diretto = _diretto(testo)
    if diretto is not None and diretto.exists():
        return diretto
    trovato = _cerca(re.split(r"[\\/]+", testo.rstrip("\\/"))[-1])
    if trovato is None:
        raise ApriError(f"non trovo «{testo}» fra i tuoi file (Desktop, Documenti, Download)")
    return trovato


# ── Aprire ──────────────────────────────────────────────────────────────

def apri_percorso(percorso: Path) -> str:
    """Apre un percorso gia' trovato, con tutti i controlli. La frase per il modello."""
    try:
        vero = percorso.resolve()
    except (OSError, RuntimeError):
        raise ApriError(f"non riesco a capire il percorso di «{percorso.name}»") from None
    # Il controllo si fa sul percorso VERO: un collegamento o un ".." che
    # porta fuori resta fuori, un .pdf che punta a un .exe e' un .exe.
    if not _dentro(vero):
        raise ApriError(f"«{vero.name}» è fuori dalle tue cartelle (Desktop, Documenti, Download, "
                        "Immagini, Musica, Video): non lo apro")
    if not vero.exists():
        raise ApriError(f"non trovo {vero.name}")
    if vero.is_dir():
        _avvia(vero)
        return f"Ho aperto la cartella «{vero.name}»."
    if vero.suffix.lower() not in APRIBILI:
        raise ApriError(f"«{vero.name}» non è un documento, un'immagine, un suono o un video: "
                        "per sicurezza apro solo quelli")
    con = programma(vero.suffix.lower())
    if con is None:
        gemello = vero.with_suffix(".pdf")
        altro = programma(".pdf") if gemello != vero and gemello.exists() else None
        if altro is None:
            raise ApriError(f"su questo computer non c'è un programma per aprire i file "
                            f"{vero.suffix.lower()}, quindi «{vero.name}» non l'ho aperto")
        _avvia(gemello)
        return (f"Per i file {vero.suffix.lower()} qui non c'è un programma: ho aperto il PDF accanto, "
                f"«{gemello.name}», che dice le stesse cose, con {altro} (cartella «{gemello.parent.name}»).")
    _avvia(vero)
    return f"Ho aperto «{vero.name}» con {con} (cartella «{vero.parent.name}»)."


def apri(richiesta: str) -> str:
    """Trova il file chiesto e lo apre. Solleva ApriError con la frase da dire."""
    return apri_percorso(trova(richiesta))
