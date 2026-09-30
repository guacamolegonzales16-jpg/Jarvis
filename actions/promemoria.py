"""I promemoria: lo strumento `reminder`.

«Ricordami domani alle 9 di chiamare il dentista» diventa un'attivita'
dell'Utilita' di pianificazione di Windows, cosi' suona anche a V.O.I.D.
spento, e anche dopo, se a quell'ora il PC era spento (StartWhenAvailable).

Quando e' l'ora Windows lancia questo stesso file, senza console
(`pythonw.exe promemoria.py suona <file>`): il file dei dati dice il
messaggio, compare una finestra sopra tutte le altre con tre note, e
chiusa la finestra l'attivita' e il file si cancellano da soli.

Due scelte, e perche':
- **Niente codice generato.** Il messaggio viene da quello che ha detto
  l'utente, passando dal modello: sta in un file JSON di dati, letto da un
  programma fisso. Non finisce mai dentro un sorgente da eseguire.
- **La finestra la mostra Windows** (MessageBoxW), non una libreria di
  notifiche: su questo PC non ce n'era nessuna, e il ripiego era il
  comando `msg`, che su Windows Home non esiste.

Quello che gira a quell'ora usa solo la libreria standard, e il file si
lancia da solo, senza passare da main.py.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

WINDOWS = sys.platform == "win32"
CARTELLA = Path.home() / ".void" / "promemoria"
QUESTO_FILE = Path(__file__).resolve()
TITOLO = "Promemoria di V.O.I.D."
MESSAGGIO_MAX = 300
ATTESA_SCHTASKS_S = 30
# La finestra resta finche' l'utente non la chiude: meglio non uccidere
# l'attivita' dopo pochi minuti, se l'utente e' lontano dal PC.
DURATA_MASSIMA = "PT12H"
_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"


class PromemoriaError(RuntimeError):
    pass


def quando(data: str, ora: str) -> datetime:
    """"2026-10-01" e "09:30" -> datetime. Solleva ValueError se non si leggono."""
    return datetime.strptime(f"{data.strip()} {ora.strip()}", "%Y-%m-%d %H:%M")


def ripulito(messaggio: str) -> str:
    return " ".join(str(messaggio or "").split())[:MESSAGGIO_MAX] or "Promemoria"


def interprete_senza_console() -> Path:
    """pythonw.exe accanto all'interprete di adesso (quello del venv), se c'e'."""
    corrente = Path(sys.executable)
    senza_console = corrente.with_name("pythonw.exe")
    return senza_console if senza_console.exists() else corrente


def xml_attivita(alle: datetime, nome: str, dati: Path) -> str:
    """L'attivita' per schtasks /XML: un avvio all'ora data, questo file con `suona`."""
    ET.register_namespace("", _NS)

    def sotto(padre: ET.Element, tag: str, testo: str | None = None) -> ET.Element:
        e = ET.SubElement(padre, f"{{{_NS}}}{tag}")
        if testo is not None:
            e.text = testo
        return e

    radice = ET.Element(f"{{{_NS}}}Task", version="1.2")
    info = sotto(radice, "RegistrationInfo")
    sotto(info, "Description", f"{TITOLO}: {nome}")
    avvio = sotto(sotto(radice, "Triggers"), "TimeTrigger")
    sotto(avvio, "StartBoundary", alle.strftime("%Y-%m-%dT%H:%M:%S"))
    sotto(avvio, "Enabled", "true")
    esegui = sotto(sotto(radice, "Actions"), "Exec")
    sotto(esegui, "Command", str(interprete_senza_console()))
    sotto(esegui, "Arguments", f'"{QUESTO_FILE}" suona "{dati}"')
    sotto(esegui, "WorkingDirectory", str(QUESTO_FILE.parent))
    regole = sotto(radice, "Settings")
    for tag, valore in (("MultipleInstancesPolicy", "IgnoreNew"), ("DisallowStartIfOnBatteries", "false"),
                        ("StopIfGoingOnBatteries", "false"), ("StartWhenAvailable", "true"),
                        ("ExecutionTimeLimit", DURATA_MASSIMA), ("Enabled", "true")):
        sotto(regole, tag, valore)
    chi = sotto(sotto(radice, "Principals"), "Principal")
    sotto(chi, "LogonType", "InteractiveToken")
    sotto(chi, "RunLevel", "LeastPrivilege")
    return ET.tostring(radice, encoding="unicode")


def _schtasks(*argomenti: str) -> subprocess.CompletedProcess[str]:
    """schtasks.exe. Le prove lo sostituiscono."""
    return subprocess.run(["schtasks", *argomenti], capture_output=True, text=True, timeout=ATTESA_SCHTASKS_S)


def programma(alle: datetime, messaggio: str) -> str:
    """Registra il promemoria in Windows. Il nome dell'attivita', o PromemoriaError."""
    CARTELLA.mkdir(parents=True, exist_ok=True)
    nome = f"V.O.I.D. promemoria {alle:%Y-%m-%d %H.%M} {secrets.token_hex(3)}"
    dati = CARTELLA / f"{nome}.json"
    dati.write_text(json.dumps({"messaggio": messaggio, "alle": alle.isoformat(), "attivita": nome},
                               ensure_ascii=False), encoding="utf-8")
    definizione = CARTELLA / f"{nome}.xml"
    definizione.write_text(xml_attivita(alle, nome, dati), encoding="utf-16")
    try:
        esito = _schtasks("/Create", "/TN", nome, "/XML", str(definizione))
    except (OSError, subprocess.TimeoutExpired) as e:
        dati.unlink(missing_ok=True)
        raise PromemoriaError(f"schtasks non risponde: {e}") from None
    finally:
        definizione.unlink(missing_ok=True)
    if esito.returncode != 0:
        dati.unlink(missing_ok=True)
        raise PromemoriaError((esito.stderr or esito.stdout or f"codice {esito.returncode}").strip())
    return nome


def promemoria(parameters: dict[str, Any] | None = None, player: Any = None,
               adesso: datetime | None = None) -> str:
    """Lo strumento: `date` (AAAA-MM-GG), `time` (HH:MM), `message`."""
    p = parameters or {}
    data, ora = str(p.get("date") or ""), str(p.get("time") or "")
    if not data.strip() or not ora.strip():
        return "Per il promemoria mi servono sia la data sia l'ora."
    try:
        alle = quando(data, ora)
    except ValueError:
        return "Non ho capito la data o l'ora: servono come AAAA-MM-GG e HH:MM."
    if alle <= (adesso or datetime.now()):
        return "Quel momento è già passato: un promemoria va messo nel futuro."
    if not WINDOWS:
        return "I promemoria usano l'Utilità di pianificazione di Windows: qui non c'è."
    messaggio = ripulito(p.get("message", ""))
    try:
        programma(alle, messaggio)
    except (OSError, PromemoriaError) as e:
        print(f"[Promemoria] non registrato: {e}")
        return "Non sono riuscito a registrare il promemoria in Windows."
    if player is not None:
        player.write_log(f"[Promemoria] {alle:%d/%m %H:%M} — {messaggio[:40]}")
    return f"Promemoria messo per il {alle:%d/%m} alle {alle:%H:%M}: «{messaggio}»."


# ══════════════════════════════════════════════════════════════════════
#  All'ora giusta: lo lancia Windows, non V.O.I.D.
# ══════════════════════════════════════════════════════════════════════

def _finestra(testo: str) -> None:
    """Sopra tutte le altre, con l'icona delle informazioni. Le prove la sostituiscono."""
    import ctypes
    MB_ICONINFORMATION, MB_SETFOREGROUND, MB_TOPMOST = 0x40, 0x10000, 0x40000
    ctypes.windll.user32.MessageBoxW(None, testo, TITOLO, MB_ICONINFORMATION | MB_SETFOREGROUND | MB_TOPMOST)


def _suono() -> None:
    import winsound
    for nota, durata in ((880, 140), (1175, 140), (1568, 220)):
        winsound.Beep(nota, durata)


def suona(dati: Path) -> int:
    """Mostra il promemoria del file `dati`, poi cancella l'attivita' e il file."""
    try:
        contenuto = json.loads(dati.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 1                      # gia' mostrato e cancellato, o file rovinato
    messaggio = ripulito(contenuto.get("messaggio", ""))
    try:
        _suono()
    except (ImportError, RuntimeError):
        pass                          # senza scheda audio la finestra basta
    _finestra(messaggio)
    nome = str(contenuto.get("attivita") or "")
    if nome.startswith("V.O.I.D. promemoria "):
        try:
            _schtasks("/Delete", "/TN", nome, "/F")
        except (OSError, subprocess.TimeoutExpired):
            pass
    dati.unlink(missing_ok=True)
    return 0


def _principale(argomenti: list[str]) -> int:
    if len(argomenti) == 2 and argomenti[0] == "suona":
        return suona(Path(argomenti[1]))
    print("uso: promemoria.py suona <file.json>")
    return 2


if __name__ == "__main__":
    sys.exit(_principale(sys.argv[1:]))
