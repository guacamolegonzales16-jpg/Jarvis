"""I file e le cartelle dell'utente: lo strumento `file_controller`.

Le azioni (`action`): aprire (`open`, con actions/apri_file.py), elencare,
creare un file o una cartella, cancellare (nel Cestino), spostare,
copiare, rinominare, leggere, scrivere, cercare per nome o estensione, i
piu' grandi di una cartella, lo spazio sul disco, le informazioni di un
file, e ordinare il Desktop per tipo o per mese.

Dove si puo' lavorare:
- **scrivere, spostare, cancellare, leggere**: solo nelle cartelle
  personali (Desktop, Documenti, Download, Immagini, Musica, Video, anche
  su OneDrive) e mai nella cartella di V.O.I.D. (`e_personale` in
  actions/apri_file.py). Il modello legge pagine e messaggi altrui: un
  percorso che arriva da li' non deve raggiungere AppData, .ssh o il .env
  con le chiavi;
- **elencare, cercare, i piu' grandi**: anche partendo dalla cartella di
  casa, ma guardando solo dentro quelle personali.

Niente si cancella per sempre: si manda al Cestino (send2trash), e senza
send2trash non si cancella. Niente si sovrascrive per sbaglio: creare,
copiare, spostare e rinominare su un nome gia' preso si fermano e lo dicono;
solo `write` riscrive, perche' e' quello che chiede.

Le funzioni di questo modulo le usa anche lo strumento del Desktop.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from actions.apri_file import cartella_nota, cartelle_personali, e_personale

TESTO_MAX = 4_000
RISULTATI_MAX = 50
VISTI_MAX = 20_000
_NOME_SEMPLICE = re.compile(r"^[^\\/:*?\"<>|\x00-\x1f]+$")

ALIAS = {
    "desktop": "desktop", "scrivania": "desktop", "documents": "documenti", "documenti": "documenti",
    "downloads": "download", "download": "download", "pictures": "immagini", "immagini": "immagini",
    "foto": "immagini", "music": "musica", "musica": "musica", "videos": "video", "video": "video",
    "home": "casa", "casa": "casa",
}

# Il Desktop in ordine: la cartella di ogni tipo.
CATEGORIE: dict[str, frozenset[str]] = {
    "Immagini": frozenset({".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico", ".heic", ".tif", ".tiff"}),
    "Documenti": frozenset({".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".xls", ".xlsx", ".csv", ".ods",
                            ".ppt", ".pptx", ".odp", ".md"}),
    "Video": frozenset({".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".m4v", ".flv"}),
    "Musica": frozenset({".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma"}),
    "Archivi": frozenset({".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"}),
    "Codice": frozenset({".py", ".js", ".ts", ".html", ".css", ".json", ".xml", ".java", ".c", ".cpp", ".cs",
                         ".go", ".rs", ".sh", ".ps1", ".bat"}),
}
ALTRO = "Altro"
# I collegamenti restano dove sono: spostarli toglierebbe le icone dei programmi dal Desktop.
COLLEGAMENTI = frozenset({".lnk", ".url"})


class FileError(ValueError):
    """Non si fa: il messaggio e' gia' quello da dire."""


# ══════════════════════════════════════════════════════════════════════
#  Percorsi
# ══════════════════════════════════════════════════════════════════════

def risolvi(testo: Any) -> Path:
    """"downloads", "documenti/Scuola/x.pdf", "C:\\…", "x.txt" (sul Desktop) -> il percorso vero."""
    t = str(testo or "").strip().strip('"').strip("'")
    if not t:
        return cartella_nota("desktop")
    if "\x00" in t or len(t) > 400:
        raise FileError("quel percorso non è valido")
    primo, _, resto = t.replace("\\", "/").partition("/")
    base = ALIAS.get(primo.strip().lower())
    if base is not None:
        p = cartella_nota(base) / resto if resto else cartella_nota(base)
    else:
        p = Path(t).expanduser()
        p = p if p.is_absolute() else cartella_nota("desktop") / p
    try:
        return p.resolve()
    except (OSError, RuntimeError):
        raise FileError(f"non capisco il percorso «{t[:60]}»") from None


def personale(p: Path) -> Path:
    if not e_personale(p):
        raise FileError(f"«{p.name or p}» è fuori dalle tue cartelle (Desktop, Documenti, Download, Immagini, "
                        "Musica, Video), o nella cartella di V.O.I.D.: lì non tocco niente")
    return p


def radici_di(p: Path) -> list[Path]:
    """Dove guardare partendo da `p`: dalla cartella di casa, solo quelle personali."""
    if p == cartella_nota("casa").resolve():
        return cartelle_personali()
    return [personale(p)]


def esistente(p: Path) -> Path:
    if not p.exists():
        raise FileError(f"non trovo «{p.name}»")
    return p


def dentro(cartella: Path, nome: Any) -> Path:
    """`nome` (anche "Scuola/verifica.pdf") dentro `cartella`; dove porta davvero lo controlla chi lo usa."""
    relativo = Path(str(nome).strip().strip('"'))
    if relativo.is_absolute() or relativo.drive:
        raise FileError(f"«{nome}» va detto come nome, non come percorso intero")
    return (cartella / relativo).resolve()


def nome_semplice(nome: Any) -> str:
    n = str(nome or "").strip()
    if not n or n in (".", "..") or not _NOME_SEMPLICE.match(n):
        raise FileError(f"«{n}» non va bene come nome: niente barre, due punti o caratteri speciali")
    return n


def misura(byte: int) -> str:
    valore = float(byte)
    for unita in ("B", "KB", "MB", "GB"):
        if valore < 1024:
            return f"{valore:.0f} {unita}" if unita == "B" else f"{valore:.1f} {unita}".replace(".", ",")
        valore /= 1024
    return f"{valore:.1f} TB".replace(".", ",")


def file_sotto(radici: list[Path]) -> Iterator[Path]:
    """I file sotto le radici, senza cartelle nascoste, di sistema o di V.O.I.D., al massimo VISTI_MAX."""
    visti = 0
    pila = list(reversed(radici))
    while pila and visti < VISTI_MAX:
        cartella = pila.pop()
        try:
            voci = sorted(cartella.iterdir(), key=lambda v: v.name.lower())
        except OSError:
            continue
        for voce in voci:
            visti += 1
            if voce.name.startswith((".", "$")) or voce.name in ("AppData", "node_modules", "__pycache__"):
                continue
            if voce.is_dir():
                if e_personale(voce.resolve()):
                    pila.append(voce)
            elif voce.is_file():
                yield voce


# ══════════════════════════════════════════════════════════════════════
#  Le operazioni
# ══════════════════════════════════════════════════════════════════════

def elenca(p: Path) -> str:
    if p == cartella_nota("casa").resolve():
        # La cartella di casa: si mostrano solo le cartelle personali, non AppData e il resto.
        personali = [f"📁 {c.name}/" for c in cartelle_personali()]
        return f"Le tue cartelle ({len(personali)}):\n" + "\n".join(personali)
    if not personale(esistente(p)).is_dir():
        raise FileError(f"«{p.name}» non è una cartella")
    righe = []
    for voce in sorted(p.iterdir(), key=lambda v: (not v.is_dir(), v.name.lower())):
        if voce.name.startswith((".", "$")) or voce.name.lower() == "desktop.ini":
            continue
        righe.append(f"📁 {voce.name}/" if voce.is_dir() else f"📄 {voce.name} ({misura(voce.stat().st_size)})")
    nome = p.name or str(p)
    return f"In {nome} ci sono {len(righe)} elementi:\n" + "\n".join(righe) if righe else f"{nome} è vuota."


def crea_file(p: Path, contenuto: str) -> str:
    personale(p)
    if p.exists():
        raise FileError(f"«{p.name}» c'è già: per riscriverlo si usa write")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(contenuto, encoding="utf-8")
    return f"Ho creato {p.name} in {p.parent.name}."


def crea_cartella(p: Path) -> str:
    personale(p)
    if p.is_dir():
        return f"La cartella {p.name} c'è già."
    p.mkdir(parents=True)
    return f"Ho creato la cartella {p.name} in {p.parent.name}."


def cestina(p: Path) -> str:
    personale(esistente(p))
    if any(p == c for c in cartelle_personali()):
        raise FileError(f"{p.name} è una delle tue cartelle principali: non la cancello")
    try:
        import send2trash
    except ImportError:
        raise FileError("manca send2trash, e senza non cancello: per sempre non cancello niente") from None
    send2trash.send2trash(str(p))
    return f"Ho messo {p.name} nel Cestino: si può ancora recuperare."


def _destinazione(sorgente: Path, dove: Path) -> Path:
    arrivo = dove / sorgente.name if dove.is_dir() else dove
    personale(arrivo)
    if arrivo.exists():
        raise FileError(f"in {arrivo.parent.name} c'è già «{arrivo.name}»: non lo sovrascrivo")
    if sorgente.is_dir() and arrivo.is_relative_to(sorgente):
        raise FileError("non posso mettere una cartella dentro sé stessa")
    return arrivo


def sposta(sorgente: Path, dove: Path) -> str:
    personale(esistente(sorgente))
    arrivo = _destinazione(sorgente, dove)
    arrivo.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(sorgente), str(arrivo))
    return f"Ho spostato {sorgente.name} in {arrivo.parent.name}."


def copia(sorgente: Path, dove: Path) -> str:
    personale(esistente(sorgente))
    arrivo = _destinazione(sorgente, dove)
    arrivo.parent.mkdir(parents=True, exist_ok=True)
    if sorgente.is_dir():
        shutil.copytree(sorgente, arrivo)
    else:
        shutil.copy2(sorgente, arrivo)
    return f"Ho copiato {sorgente.name} in {arrivo.parent.name}."


def rinomina(p: Path, nuovo: Any) -> str:
    personale(esistente(p))
    arrivo = p.with_name(nome_semplice(nuovo))
    if arrivo.exists():
        raise FileError(f"c'è già un «{arrivo.name}» lì")
    p.rename(arrivo)
    return f"Ho rinominato {p.name} in {arrivo.name}."


def leggi(p: Path) -> str:
    personale(esistente(p))
    if not p.is_file():
        raise FileError(f"«{p.name}» non è un file")
    testo = p.read_text(encoding="utf-8", errors="replace")
    if len(testo) > TESTO_MAX:
        return testo[:TESTO_MAX] + f"\n\n[… il file continua: {len(testo)} caratteri in tutto]"
    return testo or f"{p.name} è vuoto."


def scrivi(p: Path, contenuto: str, in_coda: bool) -> str:
    personale(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a" if in_coda else "w", encoding="utf-8") as f:
        f.write(contenuto)
    return f"Ho {'aggiunto in fondo a' if in_coda else 'scritto'} {p.name}."


def cerca(nome: str, estensione: str, p: Path, quanti: int) -> str:
    parola = nome.strip().lower()
    coda = estensione.strip().lower()
    coda = coda if not coda or coda.startswith(".") else "." + coda
    if not parola and not coda:
        raise FileError("dimmi il nome o l'estensione da cercare")
    trovati = []
    for f in file_sotto(radici_di(p)):
        if (not parola or parola in f.name.lower()) and (not coda or f.suffix.lower() == coda):
            trovati.append(f"📄 {f.name} ({misura(f.stat().st_size)}) — {f.parent}")
            if len(trovati) >= quanti:
                break
    cosa = " ".join(x for x in (parola, coda) if x)
    return f"Ho trovato {len(trovati)} file per «{cosa}»:\n" + "\n".join(trovati) if trovati else \
        f"Non ho trovato file per «{cosa}»."


def piu_grandi(p: Path, quanti: int) -> str:
    file = sorted(((f.stat().st_size, f) for f in file_sotto(radici_di(p))), key=lambda c: c[0], reverse=True)
    if not file:
        return "Lì non ci sono file."
    righe = [f"I {min(quanti, len(file))} file più grandi:"]
    righe += [f"{misura(peso):>9}  {f.name}  ({f.parent})" for peso, f in file[:quanti]]
    return "\n".join(righe)


def spazio(p: Path) -> str:
    uso = shutil.disk_usage(p.anchor or p)
    return (f"Disco {p.anchor}: {misura(uso.total)} in tutto, {misura(uso.used)} occupati "
            f"({uso.used / uso.total:.0%}), {misura(uso.free)} liberi.")


def informazioni(p: Path) -> str:
    personale(esistente(p))
    s = p.stat()
    tipo = "cartella" if p.is_dir() else "file " + (p.suffix or "senza estensione")
    return "\n".join((f"Nome: {p.name}", f"Tipo: {tipo}", f"Peso: {misura(s.st_size)}", f"Dove: {p.parent}",
                      f"Creato: {_quando(s.st_ctime)}", f"Modificato: {_quando(s.st_mtime)}"))


def _quando(istante: float) -> str:
    return datetime.fromtimestamp(istante).strftime("%d/%m/%Y %H:%M")


def ordina_desktop(per: str = "tipo", desktop: Path | None = None) -> str:
    """I file del Desktop in cartelle per tipo, o per mese ("2026-09"). Cartelle e collegamenti restano."""
    desktop = desktop or cartella_nota("desktop")
    spostati, saltati = [], []
    for voce in sorted(desktop.iterdir(), key=lambda v: v.name.lower()):
        if not voce.is_file() or voce.name.startswith(".") or voce.suffix.lower() in COLLEGAMENTI \
                or voce.name.lower() == "desktop.ini":
            continue
        if per == "mese":
            cartella = datetime.fromtimestamp(voce.stat().st_mtime).strftime("%Y-%m")
        else:
            cartella = next((c for c, est in CATEGORIE.items() if voce.suffix.lower() in est), ALTRO)
        arrivo = desktop / cartella / voce.name
        if arrivo.exists():
            saltati.append(voce.name)
            continue
        arrivo.parent.mkdir(exist_ok=True)
        shutil.move(str(voce), str(arrivo))
        spostati.append(f"{voce.name} → {cartella}")
    if not spostati and not saltati:
        return "Il Desktop è già in ordine: non c'erano file sciolti."
    righe = [f"Ho messo in ordine il Desktop: {len(spostati)} file spostati."] + spostati[:8]
    if len(spostati) > 8:
        righe.append(f"… e altri {len(spostati) - 8}.")
    if saltati:
        righe.append(f"{len(saltati)} lasciati dov'erano: nella cartella c'era già un file con lo stesso nome.")
    return "\n".join(righe)


# ══════════════════════════════════════════════════════════════════════
#  Lo strumento
# ══════════════════════════════════════════════════════════════════════

AZIONI = ("open", "list", "create_file", "create_folder", "delete", "move", "copy", "rename", "read", "write",
          "find", "largest", "disk_usage", "organize_desktop", "info")


def _apri(p: dict[str, Any]) -> str:
    from actions.apri_file import ApriError, apri

    cartella, nome = str(p.get("path") or "").strip(), str(p.get("name") or "").strip()
    try:
        return apri(f"{cartella}/{nome}" if cartella and nome else (cartella or nome))
    except ApriError as e:
        return f"NON L'HO APERTO: {str(e).rstrip('.')}."


def _quanti(p: dict[str, Any], chiave: str, predefinito: int) -> int:
    try:
        return max(1, min(RISULTATI_MAX, int(p.get(chiave) or predefinito)))
    except (TypeError, ValueError):
        return predefinito


def file_controller(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    p = parameters or {}
    azione = str(p.get("action") or "").strip().lower()
    if player is not None:
        player.write_log(f"[file] {azione} {p.get('name') or p.get('path') or ''}".rstrip())
    if azione in ("open", "apri"):
        return _apri(p)
    try:
        dove = risolvi(p.get("path") or ("casa" if azione in ("find", "disk_usage") else
                                         "download" if azione == "largest" else "desktop"))
        # "name" e' il nome da aggiungere al percorso; per find e' quello da cercare.
        bersaglio = dentro(dove, p["name"]) if p.get("name") and azione != "find" else dove
        if azione == "list":
            return elenca(bersaglio)
        if azione == "create_file":
            return crea_file(bersaglio, str(p.get("content") or ""))
        if azione == "create_folder":
            return crea_cartella(bersaglio)
        if azione == "delete":
            return cestina(bersaglio)
        if azione in ("move", "copy"):
            if not p.get("destination"):
                raise FileError("non mi hai detto dove")
            fai = sposta if azione == "move" else copia
            return fai(bersaglio, risolvi(p["destination"]))
        if azione == "rename":
            return rinomina(bersaglio, p.get("new_name"))
        if azione == "read":
            return leggi(bersaglio)
        if azione == "write":
            return scrivi(bersaglio, str(p.get("content") or ""), bool(p.get("append")))
        if azione == "find":
            return cerca(str(p.get("name") or ""), str(p.get("extension") or ""), dove,
                         _quanti(p, "max_results", 20))
        if azione == "largest":
            return piu_grandi(dove, _quanti(p, "count", 10))
        if azione == "disk_usage":
            return spazio(dove)
        if azione == "organize_desktop":
            return ordina_desktop("mese" if str(p.get("mode") or "").lower() in ("by_date", "mese") else "tipo")
        if azione == "info":
            return informazioni(bersaglio)
    except FileError as e:
        return f"Non l'ho fatto: {e}."
    except OSError as e:
        return f"Non l'ho fatto: Windows ha risposto «{e.strerror or e}»."
    return f"Coi file non so fare «{azione}»."
