"""
core/collegamento.py
---------------------
Il collegamento sul desktop che avvia V.O.I.D. senza VS Code e senza
console: pythonw.exe del venv del progetto, main.py, e la radice del repo
come cartella di lavoro. Lo crea il tasto in basso a destra dell'HUD.

IL VENV, NON "IL PYTHON CHE C'E'"
Il collegamento fatto a mano su questo computer (col nome di prima)
puntava al Python di sistema: funziona finche' le librerie ci sono anche
li', e smette senza dire perche' il giorno che una sta solo nel venv. Qui
si sceglie il pythonw del venv del progetto (.venv o venv); solo se non
c'e', quello accanto all'interprete con cui gira V.O.I.D. adesso.

Sotto pythonw non c'e' console: le print vanno in logs/void.log
(core/console.py), ed e' li' che si guarda se V.O.I.D. non parte.

L'ICONA E L'ID APPLICAZIONE
L'icona e' la sfera di V.O.I.D. (config/void.ico, core/icona.py), dal
2026-09-25 al posto del vecchio jarvis.ico. Il collegamento porta anche
l'ID applicazione che V.O.I.D. da' a se' stesso (core/icona.ID_APP): cosi'
la barra delle applicazioni lo riconosce, e fissato alla barra riapre
V.O.I.D. e non un Python vuoto. Un collegamento senza l'una o l'altra cosa
non e' "a posto", e il tasto dell'HUD propone di rifarlo.

Si parla con Windows attraverso WScript.Shell (COM): va chiamato da un
thread qualunque, ma non dal ciclo di Qt, che per il primo Dispatch
resterebbe fermo un decimo di secondo — la massa si vedrebbe scattare.
"""

from __future__ import annotations

import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.icona import ICO, ID_APP

RADICE = Path(__file__).resolve().parent.parent
PROGRAMMA = RADICE / "main.py"
# Sul desktop si legge "V.O.I.D.": il secondo punto e' quello dell'estensione.
NOME = "V.O.I.D..lnk"
ICONA = ICO
DESCRIZIONE = "Avvia V.O.I.D."

_com = threading.local()


def disponibile() -> bool:
    return sys.platform == "win32"


def cartella_desktop() -> Path:
    """Il desktop dell'utente, anche se Windows l'ha spostato su OneDrive."""
    try:
        from win32com.shell import shell, shellcon  # pyright: ignore[reportMissingModuleSource]
        return Path(shell.SHGetFolderPath(0, shellcon.CSIDL_DESKTOPDIRECTORY, 0, 0))
    except Exception:
        return Path.home() / "Desktop"


def percorso(cartella: Path | None = None) -> Path:
    return (cartella if cartella is not None else cartella_desktop()) / NOME


def interprete() -> Path:
    """Il pythonw.exe che il collegamento deve lanciare."""
    for venv in (".venv", "venv"):
        candidato = RADICE / venv / "Scripts" / "pythonw.exe"
        if candidato.exists():
            return candidato
    attuale = Path(sys.executable)
    senza_console = attuale.with_name("pythonw.exe")
    return senza_console if senza_console.exists() else attuale


def _shell() -> Any:
    import pythoncom
    import win32com.client

    if not getattr(_com, "pronto", False):
        try:
            pythoncom.CoInitialize()
        except Exception:
            pass
        _com.pronto = True
    return win32com.client.Dispatch("WScript.Shell")


@dataclass
class Collegamento:
    bersaglio: str
    argomenti: str
    cartella: str
    icona: str = ""          # il file dell'icona, senza il ",0" dell'indice
    id_app: str = ""         # l'AppUserModelID; "" se non c'e'


def leggi(lnk: Path) -> Collegamento | None:
    """Dove porta un collegamento; None se non c'e' o non si legge."""
    if not lnk.exists():
        return None
    try:
        s = _shell().CreateShortCut(str(lnk))
        icona = str(s.IconLocation or "").rsplit(",", 1)[0].strip()
        return Collegamento(str(s.TargetPath or ""), str(s.Arguments or ""), str(s.WorkingDirectory or ""),
                            icona, _leggi_id(lnk))
    except Exception:
        return None


def _proprieta(lnk: Path, scrittura: bool) -> Any:
    from win32com.propsys import propsys  # pyright: ignore[reportMissingModuleSource]
    from win32com.shell import shellcon  # pyright: ignore[reportMissingModuleSource]

    modo = shellcon.GPS_READWRITE if scrittura else shellcon.GPS_DEFAULT
    return propsys.SHGetPropertyStoreFromParsingName(str(lnk), None, modo, propsys.IID_IPropertyStore)


def _leggi_id(lnk: Path) -> str:
    try:
        from win32com.propsys import pscon  # pyright: ignore[reportMissingModuleSource]
        return str(_proprieta(lnk, False).GetValue(pscon.PKEY_AppUserModel_ID).GetValue() or "")
    except Exception:
        return ""


def _scrivi_id(lnk: Path) -> None:
    import pythoncom
    from win32com.propsys import propsys, pscon  # pyright: ignore[reportMissingModuleSource]

    proprieta = _proprieta(lnk, True)
    proprieta.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(ID_APP, pythoncom.VT_LPWSTR))
    proprieta.Commit()


def _stesso(a: str | Path, b: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def a_posto(cartella: Path | None = None) -> bool:
    """Il collegamento c'e', avvia proprio questo V.O.I.D. col pythonw giusto, con l'icona e l'ID giusti."""
    c = leggi(percorso(cartella))
    return (c is not None and bool(c.bersaglio) and _stesso(c.bersaglio, interprete())
            and _stesso(c.argomenti.strip().strip('"'), PROGRAMMA) and _stesso(c.cartella, RADICE)
            and (not ICONA.exists() or (bool(c.icona) and _stesso(c.icona, ICONA)))
            and c.id_app == ID_APP)


def _avvisa_explorer(lnk: Path) -> None:
    """Dice a Explorer che il collegamento e' cambiato: senza, l'icona nuova
    compare solo al prossimo riavvio del desktop."""
    try:
        from win32com.shell import shell, shellcon  # pyright: ignore[reportMissingModuleSource]
        shell.SHChangeNotify(shellcon.SHCNE_UPDATEITEM, shellcon.SHCNF_PATHW, str(lnk), None)
    except Exception:
        pass


def crea(cartella: Path | None = None) -> Path:
    """Crea (o rifa') il collegamento. Solleva un errore leggibile se non riesce."""
    if not disponibile():
        raise RuntimeError("il collegamento sul desktop si crea solo su Windows")
    lnk = percorso(cartella)
    if not lnk.parent.is_dir():
        raise RuntimeError(f"non trovo la cartella del desktop ({lnk.parent})")
    s = _shell().CreateShortCut(str(lnk))
    s.TargetPath = str(interprete())
    s.Arguments = f'"{PROGRAMMA}"'
    s.WorkingDirectory = str(RADICE)
    s.Description = DESCRIZIONE
    if ICONA.exists():
        s.IconLocation = f"{ICONA},0"
    s.Save()
    if not lnk.exists():
        raise RuntimeError("Windows non ha salvato il collegamento")
    try:
        _scrivi_id(lnk)
    except Exception as e:
        raise RuntimeError(f"collegamento creato, ma senza l'ID per la barra delle applicazioni ({e})") from e
    _avvisa_explorer(lnk)
    return lnk
