#desktop.py
import os
import re
import sys
import shutil
import subprocess
import tempfile
import platform
from pathlib import Path
from datetime import datetime
from typing import Any

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"


def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

def _get_api_key() -> str:
    # Da config: la chiave sta in .env (config.SEGRETI) e il JSON da solo
    # non la contiene piu'.
    from config import get_config
    return get_config()["gemini_api_key"]
    
def _get_desktop() -> Path:
    if _OS == "Linux":
        xdg = os.environ.get("XDG_DESKTOP_DIR", "")
        if xdg and Path(xdg).exists():
            return Path(xdg)
    return Path.home() / "Desktop"

# ══════════════════════════════════════════════════════════════════════
#  Cosa si può fare, e con quali dati
# ══════════════════════════════════════════════════════════════════════
#
# PERCHE' NON SI ESEGUE PIU' CODICE SCRITTO DAL MODELLO
# Fino al 2026-09-20 l'azione "task" chiedeva a Gemini di scrivere codice
# Python e lo eseguiva con exec() dentro una "sandbox". Quella sandbox non
# isolava niente: fra i nomi a disposizione c'erano getattr (da cui si
# risale a qualunque classe, quindi a qualunque builtin) e ctypes (da cui
# si chiama qualunque funzione di Windows). In pratica era "esegui sul mio
# computer, con i miei permessi, quello che ha deciso un modello" — e il
# modello legge anche pagine web, schermate e messaggi altrui: basta che
# uno di quelli contenga un'istruzione.
#
# Adesso il modello NON scrive codice: sceglie UNA voce di questo elenco e
# ne riempie i dati, che vengono controllati qui. Quello che l'elenco non
# prevede, V.O.I.D. dice che non lo sa fare.
#
# Quello che l'exec permetteva, e che oggi e' coperto da un'azione:
#   guardare file e cartelle (Path.iterdir, glob)  → "elenca", "cerca"
#   copiare file e cartelle (shutil.copy2/copytree) → "copia"
#   spazio del disco (shutil.disk_usage)            → "spazio"
#   leggere lo sfondo (winreg)                      → "sfondo_attuale"
#   cambiare lo sfondo (ctypes)                     → "sfondo", "sfondo_url"
#   ordinare e archiviare i file                    → "organizza", "pulisci"
#   creare una cartella                             → "crea_cartella"
# Quello che permetteva e che NON e' coperto apposta: mouse e tastiera
# (pyautogui) — ci sono tool loro, con le loro regole —, le chiamate a
# ctypes e la lettura del registro fuori dallo sfondo.

_RADICI_SICURE = ("Desktop", "Documents", "Documenti", "Downloads", "Download",
                  "Pictures", "Immagini", "Music", "Musica", "Videos", "Video")

# Un nome di cartella: lettere, numeri, spazio e pochi segni. Niente
# separatori di percorso, niente "..", niente nomi vuoti.
_NOME_CARTELLA = re.compile(r"^[\w \-().]{1,64}$", re.UNICODE)
# Le immagini che si possono mettere come sfondo.
_IMMAGINI = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


class DesktopError(ValueError):
    """Dato non valido: il messaggio è già quello da dire all'utente."""


def cartelle_utente() -> list[Path]:
    """Le cartelle dove V.O.I.D. può guardare e scrivere: solo roba tua."""
    casa = Path.home()
    fuori = [_get_desktop(), casa]
    fuori += [casa / nome for nome in _RADICI_SICURE]
    return [c for c in fuori if c.exists()]


def percorso_utente(grezzo: Any, deve_esistere: bool = True) -> Path:
    """Il percorso, solo se sta in una cartella dell'utente.

    Il modello puo' scrivere qualunque cosa in un parametro: qui si
    guarda dove porta DAVVERO (resolve scioglie ".." e i collegamenti), e
    se non e' sotto una delle cartelle dell'utente non si tocca.
    """
    testo = str(grezzo or "").strip().strip('"').strip("'")
    if not testo:
        raise DesktopError("non mi hai detto quale file")
    if "\x00" in testo or len(testo) > 400:
        raise DesktopError("quel percorso non è valido")
    try:
        percorso = Path(testo).expanduser().resolve()
    except (OSError, RuntimeError):
        raise DesktopError(f"non riesco a capire il percorso «{testo[:60]}»") from None
    if not any(percorso == c or percorso.is_relative_to(c) for c in cartelle_utente()):
        raise DesktopError(f"«{percorso.name}» è fuori dalle tue cartelle (Desktop, Documenti, Download, "
                           "Immagini, Musica, Video): non ci tocco niente")
    if deve_esistere and not percorso.exists():
        raise DesktopError(f"non trovo {percorso.name}")
    return percorso


def nome_cartella(grezzo: Any) -> str:
    """Un nome di cartella semplice, senza percorsi dentro."""
    nome = str(grezzo or "").strip()
    if not _NOME_CARTELLA.match(nome) or nome in (".", ".."):
        raise DesktopError("quel nome di cartella non va bene: usa lettere, numeri, spazi, - o _")
    return nome


def _indirizzo_immagine(grezzo: Any) -> str:
    url = str(grezzo or "").strip()
    if not url.lower().startswith(("http://", "https://")) or len(url) > 2000:
        raise DesktopError("posso scaricare lo sfondo solo da un indirizzo http o https")
    return url


def cerca_file(nome: str, dove: Any = "", quanti: int = 20) -> str:
    """I file il cui nome contiene `nome`, nelle cartelle dell'utente."""
    pezzo = str(nome or "").strip().lower()
    if len(pezzo) < 2:
        raise DesktopError("dimmi almeno due lettere del nome da cercare")
    radici = [percorso_utente(dove)] if dove else [_get_desktop()]
    trovati: list[str] = []
    for radice in radici:
        if not radice.is_dir():
            continue
        for item in sorted(radice.rglob("*")):
            if len(trovati) >= max(1, min(int(quanti or 20), 100)):
                break
            if item.name.startswith(".") or not item.is_file():
                continue
            if pezzo in item.name.lower():
                trovati.append(f"📄 {item.relative_to(radice)}")
    if not trovati:
        return f"Non ho trovato niente che si chiami «{pezzo}» in {radici[0].name}."
    return f"Trovati {len(trovati)} file in {radici[0].name}:\n" + "\n".join(trovati)


def copia_file(sorgente: Any, destinazione: Any) -> str:
    """Copia un file o una cartella dentro un'altra cartella dell'utente."""
    da = percorso_utente(sorgente)
    a = percorso_utente(destinazione, deve_esistere=False)
    if a.exists() and a.is_dir():
        a = a / da.name
    if not any(a.parent == c or a.parent.is_relative_to(c) for c in cartelle_utente()):
        raise DesktopError("posso copiare solo dentro le tue cartelle")
    if not a.parent.exists():
        raise DesktopError(f"la cartella {a.parent.name} non esiste")
    if a.exists():
        raise DesktopError(f"{a.name} c'è già: non lo sovrascrivo")
    if da.is_dir():
        shutil.copytree(da, a)
    else:
        shutil.copy2(da, a)
    return f"Copiato {da.name} in {a.parent.name}."


def crea_cartella(nome: Any, dove: Any = "") -> str:
    """Una cartella nuova sul desktop (o in un'altra cartella dell'utente)."""
    pulito = nome_cartella(nome)
    radice = percorso_utente(dove) if dove else _get_desktop()
    nuova = radice / pulito
    if nuova.exists():
        return f"La cartella {pulito} c'è già."
    nuova.mkdir(parents=False)
    return f"Creata la cartella {pulito} in {radice.name}."


def spazio_disco() -> str:
    """Quanto spazio resta sul disco dove sta il desktop."""
    uso = shutil.disk_usage(str(_get_desktop()))
    giga = 1024 ** 3
    return (f"Disco: {uso.free / giga:.1f} GB liberi su {uso.total / giga:.1f} "
            f"({uso.used / giga:.1f} GB usati).")


# Le azioni, per nome: quello che V.O.I.D. sa fare sul desktop, e basta.
# Ogni voce prende i parametri gia' controllati qui sotto, in _esegui.
AZIONI = ("sfondo", "sfondo_url", "sfondo_attuale", "organizza", "pulisci",
          "elenca", "statistiche", "cerca", "copia", "crea_cartella", "spazio")

# I vecchi nomi inglesi restano validi: li usa ancora il prompt, e una
# sessione gia' aperta puo' averli imparati.
_ALTRI_NOMI = {"wallpaper": "sfondo", "wallpaper_url": "sfondo_url",
               "current_wallpaper": "sfondo_attuale", "organize": "organizza",
               "clean": "pulisci", "list": "elenca", "stats": "statistiche",
               "search": "cerca", "copy": "copia", "new_folder": "crea_cartella",
               "disk": "spazio", "space": "spazio"}

# Quando arriva una frase invece di un'azione: le parole che la indicano
# senza ambiguita'. Quello che non e' qui dentro, V.O.I.D. non lo fa.
_PAROLE = (
    ("sfondo_attuale", ("che sfondo", "quale sfondo", "sfondo attuale", "current wallpaper")),
    ("sfondo", ("metti come sfondo", "cambia sfondo", "imposta sfondo", "set wallpaper")),
    ("organizza", ("organizza", "ordina", "sistema il desktop", "organize")),
    ("pulisci", ("pulisci", "libera il desktop", "archivia", "clean")),
    ("statistiche", ("quanti file", "statistiche", "stats")),
    ("spazio", ("spazio libero", "quanto spazio", "spazio sul disco", "disk space")),
    ("elenca", ("cosa c'è sul desktop", "elenca", "che file ci sono", "list")),
)


def _azione_dalla_frase(frase: str) -> str:
    testo = str(frase or "").lower()
    for azione, parole in _PAROLE:
        if any(p in testo for p in parole):
            return azione
    return ""


def _non_so_farlo(cosa: str) -> str:
    elenco = ("cambiare lo sfondo (anche da un indirizzo web), dire qual è quello attuale, organizzare il "
              "desktop per tipo o per data, archiviare i file, elencare cosa c'è, dare le statistiche, "
              "cercare un file, copiarne uno, creare una cartella e dire quanto spazio è rimasto")
    chiesto = f" «{cosa.strip()[:80]}»" if cosa and cosa.strip() else ""
    return (f"Non so fare{chiesto} sul desktop: non è una delle cose che posso fare. "
            f"Di' all'utente, in una frase, che sul desktop sai solo: {elenco}. "
            "Non proporre di scrivere o eseguire codice.")


def set_wallpaper(image_path: str) -> str:
    # Il percorso arriva dal modello: si controlla che sia un'immagine e
    # che stia in una cartella dell'utente, prima di darlo a Windows.
    try:
        path = percorso_utente(image_path)
    except DesktopError as e:
        return f"Non posso: {e}."
    if path.suffix.lower() not in _IMMAGINI:
        return f"«{path.suffix}» non è un formato che posso usare come sfondo: servono jpg, png, bmp o webp."

    try:
        if _OS == "Windows":
            import ctypes
            if path.suffix.lower() in {".webp", ".png"}:
                try:
                    from PIL import Image
                    bmp_path = Path(tempfile.mktemp(suffix=".bmp"))
                    Image.open(path).convert("RGB").save(bmp_path, "BMP")
                    path = bmp_path
                except ImportError:
                    pass 
            ctypes.windll.user32.SystemParametersInfoW(20, 0, str(path), 3)
            return f"Wallpaper set: {path.name}"

        elif _OS == "Darwin":
            script = (
                f'tell application "System Events" to tell every desktop to '
                f'set picture to POSIX file "{path}"'
            )
            subprocess.run(["osascript", "-e", script], capture_output=True)
            return f"Wallpaper set: {path.name}"

        else:
            desktop_env = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
            uri = f"file://{path}"

            if "gnome" in desktop_env or "unity" in desktop_env:
                subprocess.run([
                    "gsettings", "set", "org.gnome.desktop.background",
                    "picture-uri", uri
                ], capture_output=True)
                subprocess.run([
                    "gsettings", "set", "org.gnome.desktop.background",
                    "picture-uri-dark", uri
                ], capture_output=True)

            elif "kde" in desktop_env:
                # KDE Plasma
                script = f"""
var allDesktops = desktops();
for (var i = 0; i < allDesktops.length; i++) {{
    d = allDesktops[i];
    d.wallpaperPlugin = "org.kde.image";
    d.currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
    d.writeConfig("Image", "file://{path}");
}}
"""
                subprocess.run(
                    ["qdbus", "org.kde.plasmashell", "/PlasmaShell",
                     "org.kde.PlasmaShell.evaluateScript", script],
                    capture_output=True
                )

            elif "xfce" in desktop_env:
                subprocess.run([
                    "xfconf-query", "-c", "xfce4-desktop",
                    "-p", "/backdrop/screen0/monitor0/workspace0/last-image",
                    "-s", str(path)
                ], capture_output=True)

            else:
                result = subprocess.run(
                    ["feh", "--bg-scale", str(path)],
                    capture_output=True
                )
                if result.returncode != 0:
                    return (
                        f"Su {desktop_env} non riesco a cambiare lo sfondo da solo. "
                        f"Try manually or install 'feh'."
                    )

            return f"Wallpaper set: {path.name}"

    except Exception as e:
        return f"Non riesco a cambiare lo sfondo: {e}"


def set_wallpaper_from_url(url: str) -> str:
    try:
        url = _indirizzo_immagine(url)
    except DesktopError as e:
        return f"Non posso: {e}."
    try:
        import urllib.request
        suffix = Path(url.split("?", maxsplit=1)[0]).suffix or ".jpg"
        tmp    = Path(tempfile.mktemp(suffix=suffix))
        urllib.request.urlretrieve(url, str(tmp))
        result = set_wallpaper(str(tmp))
        try:
            tmp.unlink()
        except Exception:
            pass
        return result
    except Exception as e:
        return f"Non riesco a scaricare lo sfondo: {e}"


def get_current_wallpaper() -> str:
    try:
        if _OS == "Windows":
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop"
            )
            val, _ = winreg.QueryValueEx(key, "Wallpaper")
            winreg.CloseKey(key)
            return f"Current wallpaper: {val}"

        elif _OS == "Darwin":
            script = (
                'tell application "System Events" to get picture of desktop 1'
            )
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, text=True
            )
            return f"Current wallpaper: {result.stdout.strip()}"

        else:
            desktop_env = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
            if "gnome" in desktop_env or "unity" in desktop_env:
                result = subprocess.run(
                    ["gsettings", "get", "org.gnome.desktop.background", "picture-uri"],
                    capture_output=True, text=True
                )
                return f"Current wallpaper: {result.stdout.strip()}"
            return "Su questo ambiente desktop non so leggere quale sia lo sfondo."

    except Exception as e:
        return f"Non riesco a sapere qual è lo sfondo: {e}"

FILE_TYPE_MAP = {
    "Images":      {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico", ".heic"},
    "Documents":   {".pdf", ".doc", ".docx", ".txt", ".xls", ".xlsx",
                    ".ppt", ".pptx", ".csv", ".odt", ".ods", ".odp"},
    "Videos":      {".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm", ".m4v"},
    "Music":       {".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a"},
    "Archives":    {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"},
    "Code":        {".py", ".js", ".ts", ".html", ".css", ".json", ".xml",
                    ".cpp", ".java", ".cs", ".go", ".rs", ".sh", ".php"},
    "Executables": {".exe", ".msi", ".bat", ".cmd", ".sh", ".appimage", ".deb", ".rpm"},
}

_SKIP_EXTENSIONS = {
    "Windows": {".lnk", ".url"},
    "Darwin":  {".webloc"},
    "Linux":   {".desktop"},
}


def organize_desktop(mode: str = "by_type") -> str:
    desktop       = _get_desktop()
    skip_exts     = _SKIP_EXTENSIONS.get(_OS, set())
    moved, skipped = [], []

    for item in desktop.iterdir():
        if item.is_dir() or item.name.startswith("."):
            continue
        if item.suffix.lower() in skip_exts:
            continue

        if mode == "by_date":
            mtime       = datetime.fromtimestamp(item.stat().st_mtime)
            folder_name = mtime.strftime("%Y-%m")
        else:
            ext         = item.suffix.lower()
            folder_name = "Others"
            for folder, exts in FILE_TYPE_MAP.items():
                if ext in exts:
                    folder_name = folder
                    break

        target_dir = desktop / folder_name
        target_dir.mkdir(exist_ok=True)
        new_path = target_dir / item.name

        if new_path.exists():
            skipped.append(item.name)
            continue

        shutil.move(str(item), str(new_path))
        moved.append(f"{item.name} → {folder_name}/")

    result = f"Desktop organized ({mode}): {len(moved)} files moved."
    if moved:
        result += "\n" + "\n".join(moved[:8])
        if len(moved) > 8:
            result += f"\n... and {len(moved) - 8} more."
    if skipped:
        result += f"\n{len(skipped)} file(s) skipped (name conflict)."
    return result


def list_desktop() -> str:
    desktop = _get_desktop()
    items   = []
    for item in sorted(desktop.iterdir()):
        if item.name.startswith("."):
            continue
        if item.is_dir():
            try:
                count = len(list(item.iterdir()))
            except PermissionError:
                count = "?"
            items.append(f"📁 {item.name}/ ({count} items)")
        else:
            size     = item.stat().st_size
            size_str = (
                f"{size / 1024:.1f} KB" if size < 1024 * 1024
                else f"{size / 1024 / 1024:.1f} MB"
            )
            items.append(f"📄 {item.name} ({size_str})")

    if not items:
        return "Desktop is empty."
    return f"Desktop ({len(items)} items):\n" + "\n".join(items)


def clean_desktop() -> str:
    desktop     = _get_desktop()
    skip_exts   = _SKIP_EXTENSIONS.get(_OS, set())
    today       = datetime.now().strftime("%Y-%m-%d")
    archive_dir = desktop / f"Desktop Archive {today}"
    archive_dir.mkdir(exist_ok=True)

    moved = 0
    for item in desktop.iterdir():
        if item.is_dir() or item.name.startswith("."):
            continue
        if item.suffix.lower() in skip_exts:
            continue
        new_path = archive_dir / item.name
        if not new_path.exists():
            shutil.move(str(item), str(new_path))
            moved += 1

    return f"Desktop cleaned: {moved} files archived to '{archive_dir.name}'."


def get_desktop_stats() -> str:
    desktop    = _get_desktop()
    files      = [i for i in desktop.iterdir() if i.is_file()]
    folders    = [i for i in desktop.iterdir() if i.is_dir()]
    total_size = sum(f.stat().st_size for f in files if f.exists())
    size_str   = (
        f"{total_size / 1024:.1f} KB" if total_size < 1024 * 1024
        else f"{total_size / 1024 / 1024:.1f} MB"
    )
    return (
        f"Desktop stats ({_OS}):\n"
        f"  Files   : {len(files)}\n"
        f"  Folders : {len(folders)}\n"
        f"  Size    : {size_str}\n"
        f"  Path    : {desktop}"
    )

def desktop_control(
    parameters: dict | None = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Le azioni sul desktop, scelte da un elenco chiuso.

    parameters:
        action : sfondo | sfondo_url | sfondo_attuale | organizza | pulisci |
                 elenca | statistiche | cerca | copia | crea_cartella | spazio
        path   : il file (sfondo, copia) — solo dentro le cartelle dell'utente
        url    : l'indirizzo dell'immagine (sfondo_url), http o https
        mode   : 'by_type' o 'by_date' per organizza
        nome   : cosa cercare (cerca) o il nome della cartella (crea_cartella)
        dove   : la cartella in cui cercare, copiare o creare
        task   : la frase dell'utente, se non ha scelto un'azione

    Qui NON si esegue codice: il modello sceglie una voce e riempie i dati,
    che vengono controllati. Vedi il commento in cima al file.
    """
    params = parameters or {}
    azione = str(params.get("action", "") or "").lower().strip()
    azione = _ALTRI_NOMI.get(azione, azione)
    frase = str(params.get("task", "") or params.get("description", "") or "").strip()
    if azione not in AZIONI:
        azione = _azione_dalla_frase(azione or frase)

    if player:
        player.write_log(f"[desktop] {azione or frase[:40]}")

    if azione not in AZIONI:
        return _non_so_farlo(params.get("action") or frase)

    try:
        if azione == "sfondo":
            return set_wallpaper(str(params.get("path", "") or params.get("nome", "")))
        if azione == "sfondo_url":
            return set_wallpaper_from_url(str(params.get("url", "")))
        if azione == "sfondo_attuale":
            return get_current_wallpaper()
        if azione == "organizza":
            modo = str(params.get("mode", "by_type") or "by_type").lower().strip()
            if modo not in ("by_type", "by_date"):
                raise DesktopError("posso organizzare per tipo (by_type) o per data (by_date)")
            return organize_desktop(modo)
        if azione == "pulisci":
            return clean_desktop()
        if azione == "elenca":
            return list_desktop()
        if azione == "statistiche":
            return get_desktop_stats()
        if azione == "cerca":
            return cerca_file(str(params.get("nome", "") or params.get("name", "") or frase),
                              params.get("dove", ""), params.get("quanti", 20))
        if azione == "copia":
            return copia_file(params.get("path", "") or params.get("sorgente", ""),
                              params.get("dove", "") or params.get("destinazione", ""))
        if azione == "crea_cartella":
            return crea_cartella(params.get("nome", "") or params.get("name", ""), params.get("dove", ""))
        if azione == "spazio":
            return spazio_disco()
    except DesktopError as e:
        return f"Non posso: {e}."
    except (OSError, shutil.Error) as e:
        print(f"[Desktop] {type(e).__name__}: {e}")
        return f"Non è riuscito: {e}."
    return _non_so_farlo(azione)
