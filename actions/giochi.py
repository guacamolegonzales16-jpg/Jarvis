"""I giochi di Steam e di Epic Games: lo strumento `game_updater`.

«Aggiorna i giochi», «installa Rocket League», «che giochi ho?», «sta
ancora scaricando?», «aggiornali ogni notte alle 3», «spegni il PC quando
ha finito di scaricare».

Da dove si sa cosa c'e':
- **Steam** tiene un file per gioco installato (`steamapps/appmanifest_<id>.acf`,
  nel formato KeyValues di Valve), in ogni libreria elencata in
  `steamapps/libraryfolders.vdf`. Lo stato e' un campo di bit (`StateFlags`):
  installato, da aggiornare, in pausa, in download. Si leggono i file e
  basta: Steam non si tocca per sapere cosa c'e'.
- **Epic** tiene un file `.item` (JSON) per titolo in
  `%PROGRAMDATA%\\Epic\\EpicGamesLauncher\\Data\\Manifests`.

Cosa si fa, e cosa no:
- Aggiornare: Steam aggiorna da se' i giochi quando e' acceso. Se e'
  spento lo si avvia (in silenzio, nell'area di notifica); un gioco con un
  aggiornamento in attesa o in pausa si trova nei Download di Steam, che si
  aprono con `steam://open/downloads`. Epic fa lo stesso col suo launcher.
  **Non si avvia nessun gioco** per farlo aggiornare.
- Installare: `steam://install/<id>` apre la finestra di Steam dove si
  sceglie il disco e si preme Installa. Quella pressione resta all'utente:
  cliccare a occhio dentro le finestre di Steam (dove ci sono anche i
  pulsanti per comprare) non e' una cosa da fare alla cieca.
- Spegnere il PC a download finito chiede un si' a voce
  (core/azioni_irreversibili.py), come lo spegnimento normale.
- L'aggiornamento di ogni notte e' un'attivita' dell'Utilita' di
  pianificazione che lancia questo file (`-m actions.giochi notte`): avvia
  Steam ed Epic, che aggiornano da se'.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

# I bit di StateFlags che servono qui (gli altri dicono cose come "file mancanti").
DA_AGGIORNARE = 2
INSTALLATO = 4
IN_PAUSA = 512
# In download, in aggiornamento, in preparazione, in copia sul disco.
IN_CORSO = 256 | 1024 | 524288 | 1048576 | 2097152 | 4194304
# Quello che Steam installa per conto suo e non e' un gioco.
NON_GIOCHI = {"228980"}  # Steamworks Common Redistributables

QUANTI_NOMI = 10
ATTIVITA = "V.O.I.D. aggiornamento giochi"
RADICE = Path(__file__).resolve().parent.parent
ATTESA_RETE_S = 8
ATTESA_SCHTASKS_S = 30
# La sorveglianza per lo spegnimento: quanto aspettare che un download parta,
# ogni quanto guardare, e il tetto (un download fermo non tiene acceso il PC per sempre).
ATTESA_INIZIO_S = 180
OGNI_S = 30
TETTO_S = 12 * 3600
PREAVVISO_SPEGNIMENTO_S = 60
_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"

# Come si dicono a voce i giochi col nome lungo.
SIGLE = {
    "gta 5": "grand theft auto v", "gta v": "grand theft auto v", "gta5": "grand theft auto v",
    "cs2": "counter strike 2", "csgo": "counter strike 2", "cs go": "counter strike 2",
    "tf2": "team fortress 2", "l4d2": "left 4 dead 2", "pubg": "pubg battlegrounds", "poe": "path of exile",
    "rdr2": "red dead redemption 2", "bg3": "baldurs gate 3",
}


class GiochiError(RuntimeError):
    """Il messaggio e' gia' quello da dire all'utente."""


@dataclass(frozen=True)
class Gioco:
    piattaforma: str
    id: str
    nome: str
    stato: int = INSTALLATO
    byte: int = 0
    da_scaricare: int = 0
    scaricati: int = 0

    @property
    def scarica(self) -> bool:
        return bool(self.stato & IN_CORSO)

    @property
    def in_pausa(self) -> bool:
        return bool(self.stato & IN_PAUSA) and not self.scarica

    @property
    def da_aggiornare(self) -> bool:
        return bool(self.stato & DA_AGGIORNARE) and not self.scarica and not self.in_pausa

    def avanzamento(self) -> str:
        if self.da_scaricare <= 0:
            return ""
        return f" ({min(100, int(100 * self.scaricati / self.da_scaricare))}%)"


def semplice(testo: str) -> str:
    """Minuscole, senza accenti, segni e marchi: «PUBG: BATTLEGROUNDS™» -> «pubg battlegrounds»."""
    senza = unicodedata.normalize("NFKD", re.sub("[™®©]", "", str(testo)))
    senza = senza.encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", senza.replace("'", "")).split())


def corrisponde(cercato: str, nome: str) -> bool:
    c = semplice(cercato)
    c = SIGLE.get(c, c)
    n = semplice(nome)
    return bool(c) and (c in n or set(c.split()) <= set(n.split()))


# ══════════════════════════════════════════════════════════════════════
#  Steam: i file
# ══════════════════════════════════════════════════════════════════════

_GETTONE = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])')


def leggi_vdf(testo: str) -> dict[str, Any]:
    """Il formato KeyValues di Valve: «"chiave" "valore"» oppure «"chiave" { ... }»."""
    radice: dict[str, Any] = {}
    pila = [radice]
    chiave: str | None = None
    for m in _GETTONE.finditer(testo):
        graffa = m.group(2)
        if graffa == "{":
            figlio: dict[str, Any] = {}
            pila[-1][chiave or ""] = figlio
            pila.append(figlio)
            chiave = None
        elif graffa == "}":
            if len(pila) > 1:
                pila.pop()
            chiave = None
        else:
            stringa = re.sub(r"\\(.)", lambda e: {"n": "\n", "t": "\t"}.get(e.group(1), e.group(1)), m.group(1))
            if chiave is None:
                chiave = stringa
            else:
                pila[-1][chiave] = stringa
                chiave = None
    return radice


def campo(dati: Any, nome: str) -> Any:
    """Una chiave senza badare alle maiuscole (Valve non e' coerente: «StateFlags», «stateflags»)."""
    if not isinstance(dati, dict):
        return None
    nome = nome.lower()
    return next((v for k, v in dati.items() if k.lower() == nome), None)


def _intero(v: Any) -> int:
    try:
        return int(str(v))
    except (TypeError, ValueError):
        return 0


def cartella_steam() -> Path | None:
    """Dove sta Steam: prima il registro (anche installato fuori da Programmi), poi i posti soliti."""
    candidate: list[Path] = []
    try:
        import winreg

        for radice, chiave, valore in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                                       (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                                       (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath")):
            try:
                with winreg.OpenKey(radice, chiave) as k:
                    candidate.append(Path(winreg.QueryValueEx(k, valore)[0]))
            except OSError:
                continue
    except ImportError:
        pass
    for variabile in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(variabile):
            candidate.append(Path(os.environ[variabile]) / "Steam")
    return next((c for c in candidate if (c / "steam.exe").is_file()), None)


def _uguali(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def librerie(steam: Path) -> list[Path]:
    """Le cartelle steamapps di tutte le librerie (Steam puo' averne una per disco)."""
    trovate = [steam / "steamapps"]
    try:
        dati = leggi_vdf((steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        dati = {}
    elenco = campo(dati, "libraryfolders")
    for voce in (elenco.values() if isinstance(elenco, dict) else ()):
        percorso = campo(voce, "path")
        if isinstance(percorso, str) and percorso:
            cartella = Path(percorso) / "steamapps"
            if cartella.is_dir() and not any(_uguali(cartella, t) for t in trovate):
                trovate.append(cartella)
    return trovate


def giochi_steam(steam: Path) -> list[Gioco]:
    visti: dict[str, Gioco] = {}
    for cartella in librerie(steam):
        for file in sorted(cartella.glob("appmanifest_*.acf")):
            try:
                stato = campo(leggi_vdf(file.read_text(encoding="utf-8", errors="replace")), "AppState")
            except OSError:
                continue
            id_, nome = str(campo(stato, "appid") or ""), str(campo(stato, "name") or "")
            if not id_ or not nome or id_ in NON_GIOCHI or id_ in visti:
                continue
            visti[id_] = Gioco("Steam", id_, nome, _intero(campo(stato, "StateFlags")),
                               _intero(campo(stato, "SizeOnDisk")), _intero(campo(stato, "BytesToDownload")),
                               _intero(campo(stato, "BytesDownloaded")))
    return sorted(visti.values(), key=lambda g: g.nome.lower())


# ══════════════════════════════════════════════════════════════════════
#  Epic: i file
# ══════════════════════════════════════════════════════════════════════

def cartella_manifesti_epic() -> Path:
    return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"


def giochi_epic() -> list[Gioco]:
    trovati: list[Gioco] = []
    for file in sorted(cartella_manifesti_epic().glob("*.item")):
        try:
            dati = json.loads(file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(dati, dict):
            continue
        nome = str(dati.get("DisplayName") or dati.get("AppName") or "")
        if nome:
            trovati.append(Gioco("Epic", str(dati.get("AppName") or ""), nome,
                                 INSTALLATO | (DA_AGGIORNARE if dati.get("bIsIncompleteInstall") else 0),
                                 _intero(dati.get("InstallSize"))))
    return sorted(trovati, key=lambda g: g.nome.lower())


def launcher_epic() -> Path | None:
    finale = Path("Launcher") / "Portal" / "Binaries" / "Win64" / "EpicGamesLauncher.exe"
    candidate = [Path(os.environ[v]) / "Epic Games" / finale for v in ("ProgramFiles(x86)", "ProgramFiles")
                 if os.environ.get(v)]
    return next((c for c in candidate if c.is_file()), None)


# ══════════════════════════════════════════════════════════════════════
#  Quello che tocca il sistema (le prove lo sostituiscono)
# ══════════════════════════════════════════════════════════════════════

def in_esecuzione(nome_exe: str) -> bool:
    import psutil

    nome_exe = nome_exe.lower()
    return any((p.info.get("name") or "").lower() == nome_exe for p in psutil.process_iter(["name"]))


def avvia(programma: Path, *argomenti: str) -> None:
    subprocess.Popen([str(programma), *argomenti], close_fds=True)


def apri_indirizzo(indirizzo: str) -> None:
    """steam://… e com.epicgames.launcher://…, col programma registrato per quel protocollo."""
    os.startfile(indirizzo)  # type: ignore[attr-defined]


def cerca_nel_negozio(nome: str) -> list[tuple[str, str]]:
    """[(id, nome)] dalla ricerca del negozio di Steam."""
    import httpx

    risposta = httpx.get("https://store.steampowered.com/api/storesearch/",
                         params={"term": nome, "l": "italian", "cc": "IT"}, timeout=ATTESA_RETE_S)
    risposta.raise_for_status()
    voci = risposta.json().get("items") or []
    return [(str(v["id"]), str(v["name"])) for v in voci if isinstance(v, dict) and v.get("id") and v.get("name")]


def spazio_libero(cartella: Path) -> int:
    import shutil

    return shutil.disk_usage(cartella).free


def schtasks(*argomenti: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["schtasks", *argomenti], capture_output=True, text=True, errors="replace",
                          timeout=ATTESA_SCHTASKS_S)


def spegni_fra(secondi: int) -> None:
    subprocess.run(["shutdown", "/s", "/t", str(secondi)], capture_output=True, timeout=ATTESA_SCHTASKS_S)


# ══════════════════════════════════════════════════════════════════════
#  Le azioni
# ══════════════════════════════════════════════════════════════════════

def _elenco(nomi: list[str]) -> str:
    if len(nomi) <= QUANTI_NOMI:
        return ", ".join(nomi)
    return ", ".join(nomi[:QUANTI_NOMI]) + f" e altri {len(nomi) - QUANTI_NOMI}"


def _gb(byte: int) -> str:
    return f"{byte / 1024 ** 3:.1f} GB".replace(".", ",")


def _assicura_steam(steam: Path) -> bool:
    """Vero se Steam era gia' acceso; altrimenti lo avvia (nell'area di notifica) e dice falso."""
    if in_esecuzione("steam.exe"):
        return True
    avvia(steam / "steam.exe", "-silent")
    return False


def _scegli(giochi: list[Gioco], nome: str | None) -> list[Gioco]:
    return [g for g in giochi if corrisponde(nome, g.nome)] if nome else giochi


def stato_di(g: Gioco) -> str:
    if g.scarica:
        return f"«{g.nome}» sta scaricando{g.avanzamento()}"
    if g.in_pausa:
        return f"«{g.nome}» ha un download in pausa{g.avanzamento()}"
    if g.da_aggiornare:
        return f"«{g.nome}» ha un aggiornamento da scaricare"
    return f"«{g.nome}» è aggiornato"


def aggiorna_steam(nome: str | None) -> str:
    steam = cartella_steam()
    if steam is None:
        return "Steam non è installato."
    tutti = giochi_steam(steam)
    if not tutti:
        return "Su Steam non c'è nessun gioco installato."
    scelti = _scegli(tutti, nome)
    if not scelti:
        return f"«{nome}» non è fra i giochi di Steam. Ci sono: {_elenco([g.nome for g in tutti])}."
    era_acceso = _assicura_steam(steam)
    pezzi = [] if era_acceso else ["Steam era chiuso: l'ho avviato, e controlla da sé gli aggiornamenti."]
    in_corso = [g for g in scelti if g.scarica]
    fermi = [g for g in scelti if g.da_aggiornare or g.in_pausa]
    if in_corso:
        pezzi.append("Sta già scaricando: " + _elenco([f"{g.nome}{g.avanzamento()}" for g in in_corso]) + ".")
    if fermi:
        apri_indirizzo("steam://open/downloads")
        pausa = [g.nome for g in fermi if g.in_pausa]
        pezzi.append("Hanno un aggiornamento in attesa: " + _elenco([g.nome for g in fermi])
                     + ". Ho aperto i Download di Steam, dove parte"
                     + (f"; per {_elenco(pausa)} premi Riprendi." if pausa else "."))
    aggiornati = [g for g in scelti if not (g.scarica or g.da_aggiornare or g.in_pausa)]
    if aggiornati and nome:
        pezzi.append(_elenco([f"«{g.nome}»" for g in aggiornati]) + (" è aggiornato." if len(aggiornati) == 1
                                                                      else " sono aggiornati."))
    elif aggiornati:
        pezzi.append(f"{len(aggiornati)} giochi su {len(scelti)} sono già aggiornati.")
    return " ".join(pezzi)


def aggiorna_epic(nome: str | None) -> str:
    giochi = giochi_epic()
    if nome and not _scegli(giochi, nome):
        return f"«{nome}» non è fra i titoli di Epic." + (f" Ci sono: {_elenco([g.nome for g in giochi])}."
                                                        if giochi else "")
    launcher = launcher_epic()
    if launcher is None:
        return "Epic Games non è installato."
    if not in_esecuzione("EpicGamesLauncher.exe"):
        avvia(launcher, "-silent")
        return "Ho avviato Epic Games: aggiorna da sé i titoli che hanno l'aggiornamento automatico acceso."
    avvia(launcher)   # gia' acceso: la sua finestra torna davanti, con la Libreria
    return "Epic Games è già acceso e aggiorna da sé; ti ho messo davanti la sua finestra, dove si vedono gli aggiornamenti."


def installa_epic(nome: str | None) -> str:
    gia = _scegli(giochi_epic(), nome) if nome else []
    if gia:
        return f"«{gia[0].nome}» è già installato su Epic."
    launcher = launcher_epic()
    if launcher is None:
        return "Epic Games non è installato."
    avvia(launcher)
    return "Su Epic si installa dalla Libreria o dal negozio del launcher: ti ho aperto Epic Games."


def _id_da_parametro(grezzo: Any) -> str | None:
    testo = str(grezzo or "").strip()
    if not testo:
        return None
    if not re.fullmatch(r"\d{1,10}", testo):
        raise GiochiError("l'AppID di Steam è un numero")
    return testo


def installa_steam(nome: str | None, app_id: str | None) -> str:
    steam = cartella_steam()
    if steam is None:
        return "Steam non è installato."
    if not nome and not app_id:
        return "Dimmi quale gioco installare."
    installati = giochi_steam(steam)
    gia = [g for g in installati if g.id == app_id] if app_id else _scegli(installati, nome)
    if gia:
        g = gia[0]
        if g.da_aggiornare or g.in_pausa:
            return f"{stato_di(g)}: è già installato. " + aggiorna_steam(g.nome)
        return f"{stato_di(g)}: è già installato."
    titolo = nome or app_id
    if app_id is None:
        assert nome is not None
        try:
            trovati = cerca_nel_negozio(SIGLE.get(semplice(nome), nome))
        except Exception as e:  # noqa: BLE001 — rete, risposta strana: si dice e basta
            return f"Non riesco a cercare «{nome}» nel negozio di Steam adesso ({type(e).__name__})."
        if not trovati:
            return f"Nel negozio di Steam non trovo «{nome}». Se lo sai, dimmi il suo AppID."
        app_id, titolo = next(((i, n) for i, n in trovati if corrisponde(nome, n)), trovati[0])
    _assicura_steam(steam)
    apri_indirizzo(f"steam://install/{app_id}")
    risposta = f"Steam ha aperto la finestra per installare «{titolo}»: scegli il disco e premi Installa."
    spazi = []
    for cartella in librerie(steam):
        try:
            spazi.append((spazio_libero(cartella), cartella.parent))
        except OSError:
            continue
    if len(spazi) > 1:
        libero, dove = max(spazi, key=lambda s: s[0])
        risposta += f" La libreria con più spazio è {dove} ({_gb(libero)} liberi)."
    return risposta


def elenca(piattaforme: tuple[str, ...]) -> str:
    pezzi = []
    if "steam" in piattaforme:
        steam = cartella_steam()
        if steam is None:
            pezzi.append("Steam non è installato.")
        else:
            giochi = giochi_steam(steam)
            pezzi.append(f"Su Steam {len(giochi)} giochi: {_elenco([g.nome for g in giochi])}, "
                         f"{_gb(sum(g.byte for g in giochi))} in tutto." if giochi else "Su Steam nessun gioco.")
    if "epic" in piattaforme:
        giochi = giochi_epic()
        pezzi.append(f"Su Epic {len(giochi)} titoli: {_elenco([g.nome for g in giochi])}." if giochi
                     else "Su Epic nessun titolo installato.")
    return " ".join(pezzi)


def stato_download(piattaforme: tuple[str, ...]) -> str:
    pezzi = []
    if "steam" in piattaforme:
        steam = cartella_steam()
        if steam is None:
            pezzi.append("Steam non è installato.")
        else:
            giochi = giochi_steam(steam)
            in_corso = [f"{g.nome}{g.avanzamento()}" for g in giochi if g.scarica]
            pausa = [g.nome for g in giochi if g.in_pausa]
            attesa = [g.nome for g in giochi if g.da_aggiornare]
            if in_corso:
                pezzi.append(f"Steam sta scaricando: {_elenco(in_corso)}.")
            if pausa:
                pezzi.append(f"In pausa: {_elenco(pausa)}.")
            if attesa:
                pezzi.append(f"Con un aggiornamento in attesa: {_elenco(attesa)}.")
            if not (in_corso or pausa or attesa):
                pezzi.append("Steam non sta scaricando niente, e non ci sono aggiornamenti in attesa.")
    if "epic" in piattaforme:
        pezzi.append("Di Epic non so dire i download in corso: non li scrive nei suoi file.")
    return " ".join(pezzi)


# ══════════════════════════════════════════════════════════════════════
#  Spegnere il PC a download finito
# ══════════════════════════════════════════════════════════════════════

_sorveglianza: threading.Thread | None = None


def sorveglia(avvisa: Callable[[str], None], dormi: Callable[[float], None] = time.sleep,
              orologio: Callable[[], float] = time.monotonic) -> None:
    """Aspetta che Steam cominci a scaricare, poi che finisca, poi spegne. Gira in un thread suo."""
    steam = cartella_steam()
    if steam is None:
        avvisa("Steam non è installato: non spengo il computer.")
        return
    inizio = orologio()
    while not any(g.scarica for g in giochi_steam(steam)):
        if orologio() - inizio >= ATTESA_INIZIO_S:
            avvisa("Steam non ha cominciato a scaricare niente: non spengo il computer.")
            return
        dormi(5)
    while any(g.scarica for g in giochi_steam(steam)):
        if orologio() - inizio >= TETTO_S:
            avvisa("Steam scarica da più di dodici ore: lascio perdere lo spegnimento automatico.")
            return
        dormi(OGNI_S)
    avvisa(f"Steam ha finito di scaricare: spengo il computer fra {PREAVVISO_SPEGNIMENTO_S} secondi.")
    spegni_fra(PREAVVISO_SPEGNIMENTO_S)


def spegni_a_fine_download(avvisa: Callable[[str], None]) -> str:
    global _sorveglianza
    if _sorveglianza is not None and _sorveglianza.is_alive():
        return "Lo spegnimento a download finito è già attivo."
    _sorveglianza = threading.Thread(target=sorveglia, args=(avvisa,), name="giochi-spegnimento", daemon=True)
    _sorveglianza.start()
    return "Quando Steam avrà finito di scaricare spengo il computer, con un minuto di preavviso."


# ══════════════════════════════════════════════════════════════════════
#  Ogni notte
# ══════════════════════════════════════════════════════════════════════

def interprete_senza_console() -> Path:
    corrente = Path(sys.executable)
    senza = corrente.with_name("pythonw.exe")
    return senza if senza.exists() else corrente


def xml_ogni_giorno(ora: int, minuto: int, oggi: datetime) -> str:
    """L'attivita' per schtasks /XML: ogni giorno a quell'ora, `pythonw -m actions.giochi notte`."""
    ET.register_namespace("", _NS)

    def figlio(padre: ET.Element, tag: str, testo: str | None = None) -> ET.Element:
        nodo = ET.SubElement(padre, f"{{{_NS}}}{tag}")
        if testo is not None:
            nodo.text = testo
        return nodo

    radice = ET.Element(f"{{{_NS}}}Task", version="1.2")
    figlio(figlio(radice, "RegistrationInfo"), "Description", "V.O.I.D.: avvia Steam ed Epic, che aggiornano i giochi")
    ogni = figlio(figlio(radice, "Triggers"), "CalendarTrigger")
    figlio(ogni, "StartBoundary", oggi.replace(hour=ora, minute=minuto, second=0, microsecond=0)
           .strftime("%Y-%m-%dT%H:%M:%S"))
    figlio(ogni, "Enabled", "true")
    figlio(figlio(ogni, "ScheduleByDay"), "DaysInterval", "1")
    esegui = figlio(figlio(radice, "Actions"), "Exec")
    figlio(esegui, "Command", str(interprete_senza_console()))
    figlio(esegui, "Arguments", "-m actions.giochi notte")
    figlio(esegui, "WorkingDirectory", str(RADICE))
    regole = figlio(radice, "Settings")
    for tag, valore in (("MultipleInstancesPolicy", "IgnoreNew"), ("DisallowStartIfOnBatteries", "false"),
                        ("StopIfGoingOnBatteries", "false"), ("StartWhenAvailable", "false"),
                        ("ExecutionTimeLimit", "PT10M"), ("Enabled", "true")):
        figlio(regole, tag, valore)
    chi = figlio(figlio(radice, "Principals"), "Principal")
    figlio(chi, "LogonType", "InteractiveToken")
    figlio(chi, "RunLevel", "LeastPrivilege")
    return ET.tostring(radice, encoding="unicode")


def _ora(parametri: dict[str, Any], chiave: str, predefinita: int, massimo: int) -> int:
    grezzo = parametri.get(chiave)
    try:
        valore = predefinita if grezzo is None or grezzo == "" else int(str(grezzo))
    except ValueError:
        raise GiochiError(f"«{chiave}» dev'essere un numero") from None
    if not 0 <= valore <= massimo:
        raise GiochiError(f"«{chiave}» va da 0 a {massimo}")
    return valore


def programma_ogni_notte(ora: int, minuto: int, oggi: datetime | None = None) -> str:
    import tempfile

    with tempfile.TemporaryDirectory(prefix="void_giochi_") as cartella:
        definizione = Path(cartella) / "attivita.xml"
        definizione.write_text(xml_ogni_giorno(ora, minuto, oggi or datetime.now()), encoding="utf-16")
        esito = schtasks("/Create", "/TN", ATTIVITA, "/XML", str(definizione), "/F")
    if esito.returncode != 0:
        raise GiochiError(f"Windows non ha preso l'attività: {(esito.stderr or esito.stdout).strip()[:160]}")
    return f"Ogni giorno alle {ora:02d}:{minuto:02d} avvio Steam ed Epic, che aggiornano i giochi."


def togli_programma() -> str:
    esito = schtasks("/Delete", "/TN", ATTIVITA, "/F")
    return "Ho tolto l'aggiornamento di ogni giorno." if esito.returncode == 0 else \
        "Non c'era nessun aggiornamento dei giochi programmato."


def stato_programma() -> str:
    esito = schtasks("/Query", "/TN", ATTIVITA, "/XML")
    if esito.returncode != 0:
        return "Non c'è nessun aggiornamento dei giochi programmato."
    alle = re.search(r"<StartBoundary>[^<]*T(\d\d):(\d\d)", esito.stdout)
    spento = re.search(r"<Settings>.*?<Enabled>false</Enabled>", esito.stdout, re.DOTALL)
    quando = f" alle {alle.group(1)}:{alle.group(2)}" if alle else ""
    return f"L'aggiornamento dei giochi è programmato ogni giorno{quando}" + (", ma è disattivato." if spento else ".")


def notte() -> int:
    """Quello che fa l'attivita' di ogni notte: accendere i due launcher, che aggiornano da se'."""
    steam = cartella_steam()
    if steam is not None:
        _assicura_steam(steam)
    launcher = launcher_epic()
    if launcher is not None and not in_esecuzione("EpicGamesLauncher.exe"):
        avvia(launcher, "-silent")
    return 0


# ══════════════════════════════════════════════════════════════════════
#  Lo strumento
# ══════════════════════════════════════════════════════════════════════

def _vero(v: Any) -> bool:
    return v is True or str(v).strip().lower() in ("true", "1", "yes", "si", "sì")


def game_updater(parameters: dict[str, Any] | None = None, player: Any = None,
                 avvisa: Callable[[str], None] | None = None) -> str:
    par = parameters or {}
    azione = str(par.get("action") or "update").strip().lower()
    quale = str(par.get("platform") or "both").strip().lower()
    piattaforme = {"steam": ("steam",), "epic": ("epic",)}.get(quale, ("steam", "epic"))
    nome = str(par.get("game_name") or "").strip() or None
    try:
        if azione == "schedule":
            risposta = programma_ogni_notte(_ora(par, "hour", 3, 23), _ora(par, "minute", 0, 59))
        elif azione == "cancel_schedule":
            risposta = togli_programma()
        elif azione == "schedule_status":
            risposta = stato_programma()
        elif azione == "list":
            risposta = elenca(piattaforme)
        elif azione == "download_status":
            risposta = stato_download(piattaforme)
        elif azione in ("update", "install"):
            app_id = _id_da_parametro(par.get("app_id"))
            pezzi = []
            if "steam" in piattaforme:
                pezzi.append(installa_steam(nome, app_id) if azione == "install" else aggiorna_steam(nome))
            if azione == "update" and "epic" in piattaforme:
                pezzi.append(aggiorna_epic(nome))
            elif azione == "install" and quale == "epic":
                pezzi.append(installa_epic(nome))
            if _vero(par.get("shutdown_when_done")) and "steam" in piattaforme:
                pezzi.append(spegni_a_fine_download(avvisa or (lambda _testo: None)))
            risposta = " ".join(pezzi)
        else:
            risposta = (f"Coi giochi non so fare «{azione}»: so update, install, list, download_status, "
                        "schedule, cancel_schedule, schedule_status.")
    except GiochiError as e:
        risposta = f"Non l'ho fatto: {e}."
    except (OSError, subprocess.SubprocessError) as e:
        risposta = f"Non l'ho fatto: {type(e).__name__}: {e}."
    if player is not None:
        player.write_log(f"[Giochi] {risposta[:120]}")
    return risposta


if __name__ == "__main__":
    sys.exit(notte() if sys.argv[1:] == ["notte"] else 2)
