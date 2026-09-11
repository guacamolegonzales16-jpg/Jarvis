"""
actions/app_launcher.py
------------------------
Apre un programma installato **senza passare dalla ricerca di Windows**.

IL PROBLEMA
Il modo con cui V.O.I.D. apriva i programmi che non stanno nel PATH era:
premere il tasto Windows, scrivere il nome, premere Invio. Funziona finché
tutto va bene, e va male in tanti modi diversi:

  - ruba la tastiera. Se stai scrivendo mentre V.O.I.D. apre qualcosa, le
    tue lettere finiscono nel menu Start e le sue nel tuo documento;
  - è a tempo. Fra il tasto Windows e Invio ci sono 1,6 secondi di attese
    fisse: se il menu ci mette di più, l'Invio va a vuoto o — peggio —
    apre il primo risultato, che può essere una ricerca sul web;
  - non sa se ha funzionato. Preme Invio e riferisce "fatto", sempre.
    Nessun modo di distinguere "aperto" da "ho cercato su Bing";
  - non funziona da schermo bloccato, né mentre un gioco tiene il fuoco.

LA SOLUZIONE
Ci si costruisce l'elenco dei programmi installati e li si lancia per
percorso, direttamente. Nessuna finestra di mezzo, nessuna simulazione di
tastiera, un esito vero da riferire.

L'elenco si ricava incrociando tre fonti che Windows tiene già aggiornate:

  1. **le scorciatoie del menu Start** — quelle di tutti gli utenti in
     ProgramData e quelle del solo utente corrente in AppData. È l'elenco
     con i nomi *umani*: "Blender", "Visual Studio Code", non "blender.exe";
  2. **la chiave di registro App Paths** in HKEY_LOCAL_MACHINE. È quella
     che Windows consulta quando scrivi "chrome" in Esegui: contiene i
     percorsi dichiarati dai programmi al momento dell'installazione,
     anche quando la scorciatoia nel menu Start non c'è più.

  3. **le app del menu Start moderno**, che Windows elenca con
     Get-StartApps. È l'unico posto dove compaiono le app dello Store —
     TikTok, WhatsApp, Calcolatrice, Blocco note — che non hanno né una
     scorciatoia .lnk né una voce in App Paths: senza questa fonte, per
     V.O.I.D. non esistevano. Si aprono con explorer e il loro
     identificativo (shell:AppsFolder\\...), che è un lancio per nome
     esatto, non una ricerca.

Le fonti si coprono a vicenda: la prima ha i nomi buoni, la seconda i
percorsi affidabili, la terza le app che le altre due non vedono.

QUANDO SI COSTRUISCE
Una volta all'avvio e poi ogni mezz'ora, in un thread suo. Leggere due
alberi di cartelle, un ramo di registro e l'elenco delle app dello Store
costa circa un secondo: poco, ma abbastanza da far inciampare l'audio se
lo si facesse nel ciclo principale. Il thread è daemon — non tiene in vita il programma alla
chiusura — e l'indice si sostituisce tutto in una volta, così chi lo
legge nel frattempo trova sempre un elenco intero, mai mezzo riscritto.

I NOMI SCRITTI A MODO TUO
Nessuno dice "apri Visual Studio Code": dice "apri vs code", "apri
blender" con la b minuscola, "apri il codice". Il nome chiesto si
confronta con l'indice per gradi — prima l'uguaglianza, poi il prefisso,
poi il contenimento, e solo alla fine la somiglianza vera e propria di
difflib. Sotto una certa somiglianza non si tira a indovinare: aprire il
programma sbagliato è peggio che dire "non l'ho trovato".
"""

from __future__ import annotations

import difflib
import json
import os
import platform
import re
import struct
import subprocess
import threading
import time
from pathlib import Path

_WINDOWS = platform.system() == "Windows"

# Ogni mezz'ora: un programma installato adesso è raggiungibile entro
# trenta minuti senza riavviare V.O.I.D. Più spesso non servirebbe —
# installare un programma non è cosa da tutti i minuti.
INTERVALLO_RICOSTRUZIONE_S = 30 * 60

# Quanto aspetta una richiesta arrivata prima che il primo indice sia
# pronto. La costruzione ne impiega meno di uno: dieci sono il limite
# oltre il quale qualcosa è andato storto e conviene dirlo.
ATTESA_PRIMO_INDICE_S = 10.0

# Sotto questa somiglianza non si apre niente: meglio ammettere di non
# aver trovato il programma che aprirne un altro.
SOGLIA_SOMIGLIANZA = 0.72

# Voci del menu Start che sono documentazione, non programmi. Senza
# questo filtro "apri chrome" può finire su "Disinstalla Chrome".
_PAROLE_DA_SCARTARE = (
    "uninstall", "disinstalla", "readme", "leggimi", "licen", "eula",
    "help", "guida", "documentation", "documentazione", "manual",
    "changelog", "release notes", "website", "web site", "sito web",
    "visit ", "support", "assistenza", "report a bug", "segnala",
)

_indice: dict[str, str] = {}
_lucchetto = threading.Lock()
_primo_indice_pronto = threading.Event()
_thread: threading.Thread | None = None
_costruito_alle: float = 0.0


# ══════════════════════════════════════════════════════════════════════
#  Fonte 1 — le scorciatoie del menu Start
# ══════════════════════════════════════════════════════════════════════

def _cartelle_menu_start() -> list[Path]:
    """Le due radici del menu Start: quella di sistema e quella utente."""
    cartelle: list[Path] = []
    for variabile in ("ProgramData", "APPDATA"):
        radice = os.environ.get(variabile)
        if not radice:
            continue
        percorso = Path(radice) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        if percorso.is_dir():
            cartelle.append(percorso)
    return cartelle


def _leggi_stringa(dati: bytes, inizio: int, unicode: bool) -> str:
    """Legge una stringa terminata da zero dentro il blocco LinkInfo."""
    if inizio <= 0 or inizio >= len(dati):
        return ""
    if unicode:
        fine = inizio
        while fine + 1 < len(dati) and dati[fine:fine + 2] != b"\x00\x00":
            fine += 2
        return dati[inizio:fine].decode("utf-16-le", errors="replace")
    fine = dati.find(b"\x00", inizio)
    if fine < 0:
        fine = len(dati)
    return dati[inizio:fine].decode("mbcs" if _WINDOWS else "latin-1",
                                    errors="replace")


def _risolvi_lnk(lnk: Path) -> str:
    """
    Il percorso a cui punta una scorciatoia, letto dal file stesso.

    Il formato .lnk è documentato (MS-SHLLINK) e la parte che serve è la
    prima: un'intestazione di 76 byte, l'elenco di identificatori della
    shell da saltare, e poi il blocco LinkInfo che contiene il percorso
    in chiaro. Si legge senza COM, quindi funziona in qualunque thread e
    costa una lettura di file invece di una chiamata di sistema.
    """
    try:
        dati = lnk.read_bytes()
    except OSError:
        return ""

    if len(dati) < 76 or dati[:4] != b"\x4c\x00\x00\x00":
        return ""                      # non è una scorciatoia valida

    bandiere = struct.unpack_from("<I", dati, 20)[0]
    posizione = 76

    if bandiere & 0x01:                # HasLinkTargetIDList
        if posizione + 2 > len(dati):
            return ""
        posizione += 2 + struct.unpack_from("<H", dati, posizione)[0]

    if not (bandiere & 0x02):          # HasLinkInfo: senza, niente percorso
        return ""
    if posizione + 24 > len(dati):
        return ""

    info = dati[posizione:]
    dimensione = struct.unpack_from("<I", info, 0)[0]
    if dimensione > len(info) or dimensione < 24:
        return ""
    info = info[:dimensione]

    intestazione = struct.unpack_from("<I", info, 4)[0]
    proprieta = struct.unpack_from("<I", info, 8)[0]
    if not (proprieta & 0x01):         # il percorso locale non c'è
        return ""

    # Da 0x24 in poi l'intestazione contiene anche le versioni Unicode
    # degli stessi campi, ed è quella da preferire: la variante a byte
    # singolo perde gli accenti nei nomi delle cartelle.
    esteso = intestazione >= 0x24 and dimensione >= 36
    base_off = struct.unpack_from("<I", info, 28 if esteso else 16)[0]
    coda_off = struct.unpack_from("<I", info, 32 if esteso else 24)[0]

    base = _leggi_stringa(info, base_off, esteso)
    coda = _leggi_stringa(info, coda_off, esteso)
    percorso = (base + coda).strip()
    return os.path.expandvars(percorso) if percorso else ""


_com_del_thread = threading.local()


def _risolvi_lnk_com(lnk: Path) -> str:
    """
    Ripiego per le scorciatoie senza LinkInfo: lo chiede a Windows.

    Alcune scorciatoie descrivono il bersaglio solo come identificatore
    della shell, senza percorso in chiaro. Lì serve per forza COM, che
    va inizializzato una volta per thread — e **non** chiuso: chiudere
    COM mentre l'oggetto shell è ancora vivo fa stampare a pywin32 un
    "Win32 exception occurred releasing IUnknown" a ogni scorciatoia.
    Il thread dell'indice vive quanto il programma: si inizializza al
    primo uso e si lascia aperto.
    """
    try:
        import pythoncom
        import win32com.client
    except ImportError:
        return ""

    if not getattr(_com_del_thread, "pronto", False):
        try:
            pythoncom.CoInitialize()
        except Exception:
            pass
        _com_del_thread.pronto = True

    try:
        shell = win32com.client.Dispatch("WScript.Shell")
        bersaglio = shell.CreateShortCut(str(lnk)).TargetPath
        return os.path.expandvars(bersaglio.strip()) if bersaglio else ""
    except Exception:
        return ""


def _nome_da_scartare(nome: str) -> bool:
    minuscolo = nome.lower()
    return any(parola in minuscolo for parola in _PAROLE_DA_SCARTARE)


def _dal_menu_start() -> dict[str, str]:
    trovati: dict[str, str] = {}

    for radice in _cartelle_menu_start():
        for lnk in radice.rglob("*.lnk"):
            nome = lnk.stem.strip()
            if not nome or _nome_da_scartare(nome):
                continue

            bersaglio = _risolvi_lnk(lnk) or _risolvi_lnk_com(lnk)

            if bersaglio.lower().endswith(".exe") and Path(bersaglio).is_file():
                percorso = bersaglio
            else:
                # Applicazioni dello Store, scorciatoie a documenti, voci
                # che puntano a un identificatore della shell: non c'è un
                # .exe da lanciare, ma la scorciatoia in sé resta apribile.
                percorso = str(lnk)

            chiave = nome.lower()
            # Chi arriva primo vince, tranne se puntava a un file sparito.
            precedente = trovati.get(chiave)
            if precedente is None or not Path(precedente).exists():
                trovati[chiave] = percorso

    return trovati


# ══════════════════════════════════════════════════════════════════════
#  Fonte 2 — la chiave di registro App Paths
# ══════════════════════════════════════════════════════════════════════

_RAMO_APP_PATHS = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"


def _dal_registro() -> dict[str, str]:
    if not _WINDOWS:
        return {}

    import winreg

    trovati: dict[str, str] = {}

    # I programmi a 32 bit scrivono in una vista separata del registro:
    # senza leggerle entrambe, metà dell'elenco resta invisibile.
    for vista in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            ramo = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, _RAMO_APP_PATHS, 0,
                winreg.KEY_READ | vista,
            )
        except OSError:
            continue

        with ramo:
            indice = 0
            while True:
                try:
                    voce = winreg.EnumKey(ramo, indice)
                except OSError:
                    break                      # finite le sottochiavi
                indice += 1

                try:
                    with winreg.OpenKey(ramo, voce, 0,
                                        winreg.KEY_READ | vista) as chiave:
                        percorso, _ = winreg.QueryValueEx(chiave, "")
                except OSError:
                    continue

                if not isinstance(percorso, str):
                    continue
                percorso = os.path.expandvars(percorso.strip().strip('"'))
                if not percorso or not Path(percorso).is_file():
                    continue

                nome = voce.lower()
                trovati.setdefault(nome, percorso)
                # "chrome.exe" si chiede sempre come "chrome".
                if nome.endswith(".exe"):
                    trovati.setdefault(nome[:-4], percorso)

    return trovati


# ══════════════════════════════════════════════════════════════════════
#  Fonte 3 — le app del menu Start moderno, Store compreso
# ══════════════════════════════════════════════════════════════════════

_PREFISSO_APPSFOLDER = "shell:AppsFolder\\"


def _dalle_app_start() -> dict[str, str]:
    """
    Tutte le app che il menu Start elenca, comprese quelle dello Store.

    Get-StartApps e' l'unico modo diretto per saperlo: le app dello Store
    vivono in cartelle protette, senza scorciatoie, e il loro "percorso"
    e' un identificativo (BytedancePte.Ltd.TikTok_...!App). Costa circa
    settecento millisecondi, che nel thread dell'indice non pesano a
    nessuno.
    """
    if not _WINDOWS:
        return {}

    comando = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
               "Get-StartApps | Select-Object Name, AppID | "
               "ConvertTo-Json -Compress")
    try:
        esito = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", comando],
            capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        # utf-8-sig: con l'uscita in UTF-8 PowerShell 5 ci mette davanti
        # il BOM, e json.loads lo rifiuterebbe.
        dati = json.loads(esito.stdout.decode("utf-8-sig", "replace") or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}

    if isinstance(dati, dict):           # una voce sola: niente lista
        dati = [dati]

    trovati: dict[str, str] = {}
    for voce in dati if isinstance(dati, list) else []:
        nome = str(voce.get("Name") or "").strip()
        app_id = str(voce.get("AppID") or "").strip()
        if not nome or not app_id or _nome_da_scartare(nome):
            continue
        # Un'app classica a volte ha come identificativo il suo stesso
        # .exe: meglio lanciare quello, come per le altre fonti.
        if app_id.lower().endswith(".exe") and Path(app_id).is_file():
            trovati.setdefault(nome.lower(), app_id)
        else:
            trovati.setdefault(nome.lower(), _PREFISSO_APPSFOLDER + app_id)
    return trovati


# ══════════════════════════════════════════════════════════════════════
#  L'indice
# ══════════════════════════════════════════════════════════════════════

def costruisci_indice() -> dict[str, str]:
    """
    Ricostruisce l'elenco e lo sostituisce in blocco.

    Restituisce l'indice nuovo. Le fonti si uniscono con il menu Start
    davanti: i suoi nomi sono quelli che una persona pronuncia; le app
    dello Store riempiono solo i buchi.
    """
    global _indice, _costruito_alle

    partenza = time.perf_counter()
    nuovo: dict[str, str] = {}
    try:
        nuovo.update(_dal_registro())
        nuovo.update(_dal_menu_start())      # i nomi umani hanno la meglio
        # Le app dello Store riempiono solo i buchi: dove un .exe vero
        # c'e' gia', resta quello.
        for nome, percorso in _dalle_app_start().items():
            nuovo.setdefault(nome, percorso)
    except Exception as e:
        print(f"[app_launcher] indicizzazione fallita: {type(e).__name__}: {e}")
        if _indice:
            return _indice                   # meglio l'indice vecchio di niente

    with _lucchetto:
        _indice = nuovo
        _costruito_alle = time.time()

    _primo_indice_pronto.set()
    durata = time.perf_counter() - partenza
    print(f"[app_launcher] indice pronto: {len(nuovo)} applicazioni "
          f"in {durata:.2f}s")
    return nuovo


def _ciclo_ricostruzione() -> None:
    costruisci_indice()
    while True:
        time.sleep(INTERVALLO_RICOSTRUZIONE_S)
        try:
            costruisci_indice()
        except Exception as e:
            print(f"[app_launcher] ricostruzione saltata: "
                  f"{type(e).__name__}: {e}")


def avvia_indicizzazione() -> None:
    """
    Costruisce l'indice adesso e lo tiene aggiornato, in sottofondo.

    Torna subito: il lavoro va in un thread daemon, così l'avvio di
    V.O.I.D. non aspetta la lettura del disco e la chiusura non aspetta
    il prossimo giro di mezz'ora.
    """
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _thread = threading.Thread(target=_ciclo_ricostruzione,
                               name="indice-applicazioni", daemon=True)
    _thread.start()


def indice_attuale() -> dict[str, str]:
    with _lucchetto:
        return dict(_indice)


def quante_app() -> int:
    with _lucchetto:
        return len(_indice)


def indice_pronto() -> bool:
    return _primo_indice_pronto.is_set()


# ══════════════════════════════════════════════════════════════════════
#  Trovare e lanciare
# ══════════════════════════════════════════════════════════════════════

def _ripulisci(testo: str) -> str:
    """Toglie il contorno al nome: "apri Blender", "il programma X"."""
    testo = (testo or "").lower().strip().strip("\"'.!?,")
    for prefisso in ("apri ", "aprire ", "lancia ", "avvia ", "esegui ",
                     "open ", "launch ", "start ", "run "):
        if testo.startswith(prefisso):
            testo = testo[len(prefisso):].strip()
    for articolo in ("il ", "lo ", "la ", "l'", "the "):
        if testo.startswith(articolo):
            testo = testo[len(articolo):].strip()
    return testo


def _come_parola(ago: str, frase: str) -> bool:
    """Vero se `ago` compare in `frase` come parola intera, non a pezzi."""
    return re.search(rf"(?<!\w){re.escape(ago)}(?!\w)", frase) is not None


def _trova(nome: str) -> tuple[str, str, str] | None:
    """
    Cerca il nome nell'indice. Torna (chiave, percorso, come) oppure None.

    I gradi sono in ordine di certezza: si scende alla somiglianza solo
    quando i confronti esatti non hanno detto niente.
    """
    voci = indice_attuale()
    if not voci:
        return None

    richiesta = _ripulisci(nome)
    if not richiesta:
        return None

    if richiesta in voci:
        return richiesta, voci[richiesta], "corrispondenza esatta"

    chiavi = list(voci)

    # Prefisso: "visual studio" → "visual studio code". Fra più candidati
    # vince il nome più corto, cioè quello che aggiunge meno roba.
    prefissi = [c for c in chiavi if c.startswith(richiesta)]
    if prefissi:
        scelta = min(prefissi, key=len)
        return scelta, voci[scelta], "inizia per il nome chiesto"

    # Contenimento nei due sensi: "code" dentro "visual studio code", e
    # "blender 4.2" che contiene la voce "blender".
    #
    # Il secondo senso è quello pericoloso: l'indice contiene voci corte
    # come "run" o "word", e cercarle dentro una frase più lunga le fa
    # comparire dove non c'entrano ("run" dentro "gruntfile"). Quindi in
    # quella direzione la voce deve essere una parola intera e lunga
    # almeno quattro lettere.
    dentro = [c for c in chiavi
              if (len(richiesta) >= 3 and richiesta in c)
              or (len(c) >= 4 and _come_parola(c, richiesta))]
    if dentro:
        scelta = min(dentro, key=len)
        return scelta, voci[scelta], "nome contenuto"

    simili = difflib.get_close_matches(richiesta, chiavi, n=1,
                                       cutoff=SOGLIA_SOMIGLIANZA)
    if simili:
        scelta = simili[0]
        quanto = difflib.SequenceMatcher(None, richiesta, scelta).ratio()
        return scelta, voci[scelta], f"somiglianza {quanto:.2f}"

    return None


def _avvia_processo(percorso: str) -> subprocess.Popen:
    """
    Lancia il programma. Niente shell, niente finestra, niente eredità.

    La scorciatoia che non si è potuta risolvere in un .exe (tipicamente
    un'applicazione dello Store) si apre passandola a explorer, che è
    comunque un lancio diretto per percorso: nessuna ricerca, nessuna
    tastiera simulata.
    """
    bandiere = 0
    if _WINDOWS:
        bandiere = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    comune = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "creationflags": bandiere,
    }

    if (percorso.lower().endswith(".lnk")
            or percorso.startswith(_PREFISSO_APPSFOLDER)):
        return subprocess.Popen(["explorer.exe", percorso], **comune)

    # cwd nella cartella del programma: parecchi cercano lì accanto i
    # propri file di supporto e si piantano se lanciati da altrove.
    return subprocess.Popen([percorso], cwd=str(Path(percorso).parent),
                            **comune)


def prova_lancio(nome: str) -> tuple[bool, str]:
    """
    Il tentativo vero: (riuscito, messaggio). Scrive a video ogni passo.

    Il registro a video è la parte che serve dopo, quando qualcosa non è
    partito: dice cosa è stato chiesto, cosa è stato scelto, con quale
    percorso e com'è finita.
    """
    richiesto = (nome or "").strip()
    print(f"[app_launcher] richiesta : {richiesto!r}")

    if not richiesto:
        print("[app_launcher] esito     : nessun nome ricevuto")
        return False, "Non ho capito quale programma aprire."

    if not _primo_indice_pronto.is_set():
        avvia_indicizzazione()
        if not _primo_indice_pronto.wait(ATTESA_PRIMO_INDICE_S):
            print("[app_launcher] esito     : indice non ancora pronto")
            return False, ("Sto ancora leggendo l'elenco dei programmi "
                           "installati. Riprova fra qualche secondo.")

    esito = _trova(richiesto)
    if esito is None:
        # L'età dell'indice va detta proprio qui: se un programma
        # installato poco fa non si trova, la risposta è "l'elenco è di
        # venti minuti fa", e si sa già dove guardare.
        eta = time.time() - _costruito_alle if _costruito_alle else 0.0
        print(f"[app_launcher] trovata   : nessuna "
              f"(su {quante_app()} applicazioni, elenco di {eta / 60:.0f} min fa)")
        print("[app_launcher] esito     : non trovata")
        return False, (f"Non ho trovato nessun programma che somigli a "
                       f"'{richiesto}' fra i {quante_app()} installati. "
                       f"Controlla il nome, oppure dimmi come si chiama "
                       f"nel menu Start.")

    chiave, percorso, come = esito
    print(f"[app_launcher] trovata   : {chiave!r}  ({come})")
    print(f"[app_launcher] percorso  : {percorso}")

    # Le app dello Store non sono file: non c'e' niente da controllare sul
    # disco, l'identificativo lo verifica explorer al lancio.
    if not percorso.startswith(_PREFISSO_APPSFOLDER) and not Path(percorso).exists():
        print("[app_launcher] esito     : percorso non più valido")
        return False, (f"L'ho trovato in elenco come '{chiave}', ma il file "
                       f"non c'è più: forse è stato disinstallato o spostato.")

    try:
        processo = _avvia_processo(percorso)
    except OSError as e:
        print(f"[app_launcher] esito     : errore — {type(e).__name__}: {e}")
        return False, f"Non sono riuscito ad aprire {chiave}: {e}"

    print(f"[app_launcher] esito     : avviato (pid {processo.pid})")
    return True, f"Ho aperto {chiave}."


def launch_app(nome: str, player=None) -> str:
    """Apre un programma per nome e riferisce com'è andata."""
    riuscito, messaggio = prova_lancio(nome)
    if player is not None:
        try:
            player.write_log(f"[app] {nome} → "
                             f"{'ok' if riuscito else 'non trovata'}")
        except Exception:
            pass
    return messaggio


def app_launcher(parameters=None, response=None, player=None,
                 session_memory=None) -> str:
    """Adattatore per il sistema di strumenti: prende {'app_name': ...}."""
    return launch_app((parameters or {}).get("app_name", ""), player=player)
