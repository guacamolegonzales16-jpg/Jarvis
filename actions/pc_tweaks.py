"""
actions/pc_tweaks.py
---------------------
Le regolazioni con cui V.O.I.D. rende il computer più svelto.

L'IDEA
"Ottimizza il PC" su internet vuol dire quasi sempre due cose: spegnere
qualcosa che serviva, o far girare il processore al massimo tutto il
giorno. La prima rompe, la seconda si paga in bolletta e in gradi.

Qui si fa l'opposto: si tolgono solo lavori che il computer fa **senza
che nessuno li abbia chiesti** — pubblicità nel menu Start, registrazione
di gioco che gira anche mentre scrivi una mail, attese nell'interfaccia
messe lì per bellezza, file temporanei di sei mesi fa. Niente di questo
scalda, niente di questo consuma, niente di questo protegge.

COSA NON SI TOCCA, MAI
  - Difesa: antivirus, firewall, controllo account utente, SmartScreen.
    Sono le cose che ti salvano; nessuna "ottimizzazione" le vale.
  - Aggiornamenti di Windows: chi li spegne resta indietro sulle falle.
  - Consumo e temperatura: niente piani "prestazioni massime", niente
    overclock. Se qualcosa cambia i consumi, si propone e basta: decide
    l'utente.
  - Cestino e documenti: là dentro ci sono cose tue. Si guarda, non si
    tocca.
  - SysMain e Ricerca di Windows: spegnerli è il consiglio più ripetuto
    del web e uno dei più sbagliati — su un disco lento rendono il
    computer peggiore, non migliore.

SI TORNA SEMPRE INDIETRO
Ogni valore cambiato viene scritto com'era prima in config/tweaks_journal.json.
"annulla le modifiche" rimette tutto esattamente dov'era. Le uniche cose
non annullabili sono le cancellazioni di file temporanei, ed è per questo
che si limitano a file più vecchi di una settimana.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import time
import winreg
from datetime import datetime
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DIARIO = BASE_DIR / "config" / "tweaks_journal.json"

HKCU = winreg.HKEY_CURRENT_USER
HKLM = winreg.HKEY_LOCAL_MACHINE
_NOMI_HIVE = {HKCU: "HKCU", HKLM: "HKLM"}
_HIVE_DA_NOME = {"HKCU": HKCU, "HKLM": HKLM}

# File temporanei più recenti di così non si toccano: potrebbero essere
# di un programma aperto adesso, o di un'installazione a metà.
GIORNI_TEMP = 7


# ══════════════════════════════════════════════════════════════════════
#  Utilità
# ══════════════════════════════════════════════════════════════════════

def siamo_amministratori() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _leggi_valore(hive: int, path: str, nome: str) -> tuple[Any, int] | None:
    """Valore e tipo, oppure None se non esiste."""
    try:
        with winreg.OpenKey(hive, path) as chiave:
            return winreg.QueryValueEx(chiave, nome)
    except OSError:
        return None


def _scrivi_valore(hive: int, path: str, nome: str, valore: Any, tipo: int) -> None:
    with winreg.CreateKeyEx(hive, path, 0, winreg.KEY_SET_VALUE) as chiave:
        winreg.SetValueEx(chiave, nome, 0, tipo, valore)


def _cancella_valore(hive: int, path: str, nome: str) -> None:
    try:
        with winreg.OpenKey(hive, path, 0, winreg.KEY_SET_VALUE) as chiave:
            winreg.DeleteValue(chiave, nome)
    except OSError:
        pass


def _mb(byte: float) -> str:
    return f"{byte / 1e6:.0f} MB" if byte < 1e9 else f"{byte / 1e9:.1f} GB"


# ══════════════════════════════════════════════════════════════════════
#  Il diario: senza questo non si torna indietro
# ══════════════════════════════════════════════════════════════════════

def _leggi_diario() -> dict:
    try:
        return json.loads(DIARIO.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _scrivi_diario(dati: dict) -> None:
    DIARIO.parent.mkdir(parents=True, exist_ok=True)
    DIARIO.write_text(json.dumps(dati, indent=2, ensure_ascii=False),
                      encoding="utf-8")


# ══════════════════════════════════════════════════════════════════════
#  Le regolazioni
# ══════════════════════════════════════════════════════════════════════

class Tweak:
    """Una regolazione: sa dire com'è messa, farla, e disfarla."""

    id = ""
    nome = ""
    perche = ""
    gruppo = "sicuro"        # sicuro | opzionale
    admin = False
    reversibile = True

    def stato(self) -> tuple[str, str]:
        """('da_fare' | 'a_posto' | 'non_disponibile', spiegazione)."""
        raise NotImplementedError

    def applica(self) -> tuple[str, dict]:
        """Esegue. Ritorna (cosa ho fatto, dati per tornare indietro)."""
        raise NotImplementedError

    def ripristina(self, prima: dict) -> str:
        raise NotImplementedError


class TweakRegistro(Tweak):
    """Regolazione fatta di uno o più valori di registro.

    `voci` è una lista di (hive, percorso, nome, valore_voluto, tipo).
    Il vecchio valore viene sempre annotato, compreso il caso in cui non
    esisteva: ripristinare vuol dire anche saperlo togliere di nuovo.
    """

    voci: list[tuple[int, str, str, Any, int]] = []

    # Come si racconta all'utente. Chi legge non sa cosa sia una chiave di
    # registro, e non deve impararlo per capire cosa gli si sta facendo.
    frase_a_posto = "già a posto"
    frase_da_fare = "da sistemare"
    frase_fatto = "sistemato"

    def _mancanti(self) -> list[str]:
        fuori = []
        for hive, path, nome, voluto, _ in self.voci:
            attuale = _leggi_valore(hive, path, nome)
            if attuale is None or attuale[0] != voluto:
                fuori.append(nome)
        return fuori

    def stato(self) -> tuple[str, str]:
        mancanti = self._mancanti()
        if not mancanti:
            return "a_posto", self.frase_a_posto
        return "da_fare", self.frase_da_fare.format(
            n=len(mancanti), tot=len(self.voci))

    def applica(self) -> tuple[str, dict]:
        prima = []
        for hive, path, nome, voluto, tipo in self.voci:
            attuale = _leggi_valore(hive, path, nome)
            prima.append({
                "hive": _NOMI_HIVE[hive], "path": path, "nome": nome,
                "esisteva": attuale is not None,
                "valore": attuale[0] if attuale else None,
                "tipo": attuale[1] if attuale else tipo,
            })
            _scrivi_valore(hive, path, nome, voluto, tipo)
        return self.frase_fatto, {"voci": prima}

    def ripristina(self, prima: dict) -> str:
        n = 0
        for v in prima.get("voci", []):
            hive = _HIVE_DA_NOME[v["hive"]]
            if v["esisteva"]:
                _scrivi_valore(hive, v["path"], v["nome"], v["valore"], v["tipo"])
            else:
                _cancella_valore(hive, v["path"], v["nome"])
            n += 1
        return "rimesso com'era" if n == 1 else f"{n} valori rimessi com'erano"


# ── le singole regolazioni ────────────────────────────────────────────

class MenuRapidi(TweakRegistro):
    id = "menu_rapidi"
    nome = "Menu senza attesa"
    perche = ("Windows aspetta 400 millisecondi prima di aprire un "
              "sottomenu. Non serve a niente: è un'attesa messa lì e "
              "basta, e si sente su ogni clic destro.")
    voci = [(HKCU, r"Control Panel\Desktop", "MenuShowDelay", "50", winreg.REG_SZ)]
    frase_a_posto = "i menu si aprono subito"
    frase_fatto = "i menu si aprono subito"

    def stato(self) -> tuple[str, str]:
        esito, dettaglio = super().stato()
        if esito == "da_fare":
            attuale = _leggi_valore(HKCU, r"Control Panel\Desktop", "MenuShowDelay")
            quanto = attuale[0] if attuale else "400"
            return esito, f"aspetta {quanto} millisecondi, li porto a 50"
        return esito, dettaglio


class AnimazioniFinestre(TweakRegistro):
    id = "animazioni"
    nome = "Finestre che si aprono subito"
    perche = ("L'animazione di apertura e chiusura delle finestre dura "
              "un quarto di secondo. Toglierla non cambia cosa fa il "
              "computer, cambia quanto in fretta risponde.")
    voci = [
        (HKCU, r"Control Panel\Desktop\WindowMetrics", "MinAnimate", "0",
         winreg.REG_SZ),
        (HKCU, r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
         "TaskbarAnimations", 0, winreg.REG_DWORD),
    ]
    frase_a_posto = "già senza animazioni"
    frase_fatto = "animazioni delle finestre tolte"
    frase_da_fare = "{n} animazioni ancora attive"


class SuggerimentiWindows(TweakRegistro):
    id = "suggerimenti"
    nome = "Niente pubblicità e suggerimenti"
    perche = ("Windows mostra 'suggerimenti', app consigliate nel menu "
              "Start e ogni tanto ne installa una da solo. È pubblicità: "
              "occupa il menu, consuma rete e ogni tanto ti ritrovi un "
              "gioco che non hai scaricato.")
    _CDM = r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager"
    voci = [
        (HKCU, _CDM, "SubscribedContent-338389Enabled", 0, winreg.REG_DWORD),
        (HKCU, _CDM, "SubscribedContent-338393Enabled", 0, winreg.REG_DWORD),
        (HKCU, _CDM, "SubscribedContent-353694Enabled", 0, winreg.REG_DWORD),
        (HKCU, _CDM, "SubscribedContent-353696Enabled", 0, winreg.REG_DWORD),
        (HKCU, _CDM, "SystemPaneSuggestionsEnabled", 0, winreg.REG_DWORD),
        (HKCU, _CDM, "SoftLandingEnabled", 0, winreg.REG_DWORD),
        (HKCU, _CDM, "SilentInstalledAppsEnabled", 0, winreg.REG_DWORD),
        (HKCU, _CDM, "PreInstalledAppsEnabled", 0, winreg.REG_DWORD),
    ]
    frase_a_posto = "nessun suggerimento, già a posto"
    frase_fatto = "suggerimenti e app consigliate spenti"
    frase_da_fare = "{n} fonti di suggerimenti e app consigliate ancora accese"


class RegistrazioneGiochi(TweakRegistro):
    id = "registrazione_giochi"
    nome = "Registrazione di gioco in sottofondo"
    perche = ("La Game Bar tiene sempre pronto un registratore video, "
              "anche mentre scrivi una mail: è lavoro continuo per "
              "processore e scheda video. Chi registra le partite usa "
              "quasi sempre altro (Medal, ShadowPlay, OBS).")
    voci = [
        (HKCU, r"System\GameConfigStore", "GameDVR_Enabled", 0, winreg.REG_DWORD),
        (HKCU, r"Software\Microsoft\Windows\CurrentVersion\GameDVR",
         "AppCaptureEnabled", 0, winreg.REG_DWORD),
    ]
    frase_a_posto = "già spenta"
    frase_fatto = "registrazione in sottofondo spenta"
    frase_da_fare = "accesa, registra in sottofondo anche quando non giochi"


class Trasparenza(TweakRegistro):
    id = "trasparenza"
    nome = "Trasparenze di Windows"
    perche = ("La sfocatura dietro menu e barra delle applicazioni la "
              "ridisegna la scheda video di continuo. Si guadagna poco, "
              "e si perde l'effetto: per questo non è fra quelle che si "
              "fanno da sole.")
    gruppo = "opzionale"
    voci = [(HKCU, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
             "EnableTransparency", 0, winreg.REG_DWORD)]
    frase_a_posto = "già spente"
    frase_fatto = "trasparenze spente"
    frase_da_fare = "accese, la scheda video sfoca menu e barra di continuo"


class AppInSecondoPiano(TweakRegistro):
    id = "app_secondo_piano"
    nome = "App del Microsoft Store in sottofondo"
    perche = ("Le app dello Store possono restare attive anche da chiuse. "
              "Spegnerle libera memoria, ma zittisce anche le loro "
              "notifiche: per questo si fa solo se lo chiedi.")
    gruppo = "opzionale"
    voci = [(HKCU, r"Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications",
             "GlobalUserDisabled", 1, winreg.REG_DWORD)]
    frase_a_posto = "già ferme"
    frase_fatto = "app dello Store fermate"
    frase_da_fare = "possono restare attive anche da chiuse"


class AvvioAutomatico(Tweak):
    """Toglie dall'avvio i programmi che si riaprono da soli al bisogno.

    Solo quelli in elenco, e solo quelli: un aggiornatore o un negozio di
    giochi non ha motivo di partire con Windows — quando ti serve, lo
    apri. Tutto il resto viene elencato ma non toccato, perché non si
    disattiva l'avvio di un programma di qualcun altro a sua insaputa.
    """

    id = "avvio_automatico"
    nome = "Programmi all'accensione"
    perche = ("Ogni programma che parte con Windows si prende un pezzo "
              "dei primi minuti di accensione. Negozi di giochi e "
              "aggiornatori non servono finché non li apri.")

    # Chiavi del registro come le vede Gestione attività.
    _APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"

    # Nomi (in minuscolo, per pezzi) che si possono togliere senza che
    # l'utente se ne accorga: si riaprono quando servono.
    RIACCENDIBILI = (
        "epicgameslauncher", "steam", "eadm", "riotclient", "battle.net",
        "ubisoft", "gogGalaxy", "origin", "overwolf", "bluestacks",
        "microsoftedgeautolaunch", "edgeupdate", "acrobat", "adobe",
        "cortana", "skype", "spotify", "opera gx browser assistant",
        "onedrive standalone", "teams", "quicktime", "itunes", "ccleaner",
    )

    def _voci_run(self) -> list[tuple[str, str]]:
        fuori = []
        for hive in (HKCU, HKLM):
            try:
                with winreg.OpenKey(
                        hive, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                    i = 0
                    while True:
                        try:
                            nome, valore, _ = winreg.EnumValue(k, i)
                        except OSError:
                            break
                        fuori.append((nome, str(valore)))
                        i += 1
            except OSError:
                pass
        return fuori

    def _abilitato(self, nome: str) -> bool:
        """Come lo vede Gestione attività: 2 e 6 acceso, 3 spento."""
        v = _leggi_valore(HKCU, self._APPROVED, nome)
        if v is None:
            return True                       # mai toccato = attivo
        dati = v[0]
        return not (isinstance(dati, bytes) and len(dati) > 0 and dati[0] == 3)

    def _da_spegnere(self) -> list[str]:
        return [nome for nome, _ in self._voci_run()
                if self._abilitato(nome)
                and any(p in nome.lower() for p in self.RIACCENDIBILI)]

    def stato(self) -> tuple[str, str]:
        attivi = [n for n, _ in self._voci_run() if self._abilitato(n)]
        candidati = self._da_spegnere()
        if not candidati:
            return "a_posto", f"{len(attivi)} programmi all'avvio, nessuno superfluo"
        return "da_fare", (f"{len(candidati)} da togliere su {len(attivi)} attivi: "
                           + ", ".join(candidati))

    def applica(self) -> tuple[str, dict]:
        spenti = []
        prima = []
        for nome in self._da_spegnere():
            vecchio = _leggi_valore(HKCU, self._APPROVED, nome)
            prima.append({
                "nome": nome,
                "esisteva": vecchio is not None,
                "valore": list(vecchio[0]) if vecchio else None,
            })
            # 03 seguito da zeri: è esattamente ciò che scrive Windows
            # quando disattivi una voce da Gestione attività.
            _scrivi_valore(HKCU, self._APPROVED, nome,
                           bytes([3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]),
                           winreg.REG_BINARY)
            spenti.append(nome)
        if not spenti:
            return "niente da togliere", {}
        return ("tolti dall'avvio: " + ", ".join(spenti)), {"voci": prima}

    def ripristina(self, prima: dict) -> str:
        rimessi = []
        for v in prima.get("voci", []):
            if v["esisteva"]:
                _scrivi_valore(HKCU, self._APPROVED, v["nome"],
                               bytes(v["valore"]), winreg.REG_BINARY)
            else:
                _cancella_valore(HKCU, self._APPROVED, v["nome"])
            rimessi.append(v["nome"])
        if not rimessi:
            return "niente da rimettere"
        return "rimessi all'avvio: " + ", ".join(rimessi)


class PuliziaTemporanei(Tweak):
    """Svuota le cartelle dei file temporanei. Non tocca nient'altro."""

    id = "pulizia_temporanei"
    nome = "File temporanei"
    perche = (f"I programmi lasciano file temporanei e non li ripuliscono. "
              f"Si cancellano solo quelli fermi da più di {GIORNI_TEMP} "
              f"giorni: quelli di oggi possono servire a qualcosa di aperto.")
    reversibile = False

    def _cartelle(self) -> list[Path]:
        c = [Path(os.environ.get("TEMP", ""))]
        if siamo_amministratori():
            c.append(Path(r"C:\Windows\Temp"))
        return [p for p in c if p.is_dir()]

    def _da_buttare(self) -> tuple[int, int]:
        limite = time.time() - GIORNI_TEMP * 86400
        peso = quanti = 0
        for cartella in self._cartelle():
            for radice, _, file in os.walk(cartella):
                for f in file:
                    p = os.path.join(radice, f)
                    try:
                        st = os.stat(p)
                        if st.st_mtime < limite:
                            peso += st.st_size
                            quanti += 1
                    except OSError:
                        pass
        return peso, quanti

    def stato(self) -> tuple[str, str]:
        peso, quanti = self._da_buttare()
        if peso < 50e6:
            return "a_posto", f"solo {_mb(peso)} di scarti, non vale la pena"
        return "da_fare", f"{_mb(peso)} in {quanti} file più vecchi di {GIORNI_TEMP} giorni"

    def applica(self) -> tuple[str, dict]:
        limite = time.time() - GIORNI_TEMP * 86400
        liberati = quanti = saltati = 0
        for cartella in self._cartelle():
            for radice, _, file in os.walk(cartella):
                for f in file:
                    p = os.path.join(radice, f)
                    try:
                        st = os.stat(p)
                        if st.st_mtime >= limite:
                            continue
                        peso = st.st_size
                        os.remove(p)
                        liberati += peso
                        quanti += 1
                    except OSError:
                        saltati += 1        # in uso: si lascia stare
        # Le cartelle vuote rimaste non danno fastidio, ma sporcano.
        for cartella in self._cartelle():
            for radice, dirs, _ in os.walk(cartella, topdown=False):
                for d in dirs:
                    try:
                        os.rmdir(os.path.join(radice, d))
                    except OSError:
                        pass
        coda = f", {saltati} in uso lasciati stare" if saltati else ""
        return f"{_mb(liberati)} liberati ({quanti} file{coda})", {}

    def ripristina(self, prima: dict) -> str:
        return "i file cancellati non tornano indietro (e non servivano)"


class CacheDNS(Tweak):
    """Svuota la memoria dei nomi di dominio."""

    id = "cache_dns"
    nome = "Memoria degli indirizzi internet"
    perche = ("Windows ricorda a quale indirizzo corrisponde ogni sito. "
              "Quando un sito cambia server, quella memoria diventa "
              "sbagliata e il sito 'non funziona' solo per te.")
    reversibile = False

    def stato(self) -> tuple[str, str]:
        # Non si puo' sapere se e' "sporca": non c'e' niente da leggere.
        # Costa un istante e non rompe niente, quindi si fa e basta.
        return "da_fare", "la svuoto, costa un istante"

    def applica(self) -> tuple[str, dict]:
        esito = subprocess.run(["ipconfig", "/flushdns"],
                               capture_output=True, text=True, timeout=30)
        if esito.returncode != 0:
            raise RuntimeError("ipconfig /flushdns non è riuscito")
        return "memoria degli indirizzi svuotata", {}

    def ripristina(self, prima: dict) -> str:
        return "si riempie da sola navigando"


class CacheMiniature(Tweak):
    """Ricostruisce le anteprime delle immagini."""

    id = "cache_miniature"
    nome = "Anteprime di file e cartelle"
    perche = ("La memoria delle anteprime cresce all'infinito e ogni "
              "tanto si guasta: sono le cartelle in cui compaiono "
              "anteprime nere o sbagliate. Si ricostruisce da sola.")
    gruppo = "opzionale"
    reversibile = False

    def _cartella(self) -> Path:
        return Path(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Explorer"))

    def _peso(self) -> int:
        c = self._cartella()
        if not c.is_dir():
            return 0
        return sum(f.stat().st_size for f in c.glob("thumbcache_*.db")
                   if f.is_file())

    def stato(self) -> tuple[str, str]:
        peso = self._peso()
        if peso < 100e6:
            return "a_posto", f"{_mb(peso)}, dimensione normale"
        return "da_fare", f"{_mb(peso)} di anteprime accumulate"

    def applica(self) -> tuple[str, dict]:
        liberati = 0
        for f in self._cartella().glob("thumbcache_*.db"):
            try:
                peso = f.stat().st_size
                f.unlink()
                liberati += peso
            except OSError:
                pass            # in uso da Esplora file: si rifà da solo
        return f"{_mb(liberati)} di anteprime buttate", {}

    def ripristina(self, prima: dict) -> str:
        return "le anteprime si ricreano da sole"


class Telemetria(Tweak):
    """Mette a mano il servizio di telemetria, senza disattivarlo del tutto."""

    id = "telemetria"
    nome = "Invio dati di utilizzo a Microsoft"
    perche = ("Il servizio di telemetria gira sempre e scrive su disco di "
              "continuo. Metterlo 'manuale' lo lascia installato e "
              "riattivabile, ma smette di partire da solo. Non è una "
              "difesa: antivirus, firewall e aggiornamenti non lo usano.")
    gruppo = "opzionale"
    admin = True

    SERVIZIO = "DiagTrack"

    def _tipo_avvio(self) -> str | None:
        esito = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-Service -Name {self.SERVIZIO} -ErrorAction SilentlyContinue).StartType"],
            capture_output=True, text=True, timeout=30)
        valore = esito.stdout.strip()
        return valore or None

    def stato(self) -> tuple[str, str]:
        tipo = self._tipo_avvio()
        if tipo is None:
            return "non_disponibile", "il servizio non c'è su questo computer"
        if tipo != "Automatic":
            return "a_posto", f"già su '{tipo}', non parte da sola"
        if not siamo_amministratori():
            return "da_fare", ("parte a ogni accensione — per fermarla devo "
                               "essere avviato come amministratore")
        return "da_fare", "parte da sola a ogni accensione"

    def applica(self) -> tuple[str, dict]:
        prima = self._tipo_avvio()
        esito = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"Set-Service -Name {self.SERVIZIO} -StartupType Manual; "
             f"Stop-Service -Name {self.SERVIZIO} -Force -ErrorAction SilentlyContinue"],
            capture_output=True, text=True, timeout=60)
        if esito.returncode != 0:
            raise RuntimeError(esito.stderr.strip()[:200] or "Set-Service fallito")
        return "telemetria messa su manuale e fermata", {"prima": prima}

    def ripristina(self, prima: dict) -> str:
        tipo = prima.get("prima") or "Automatic"
        subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"Set-Service -Name {self.SERVIZIO} -StartupType {tipo}"],
            capture_output=True, text=True, timeout=60)
        return f"telemetria rimessa su '{tipo}'"


class PianoEnergetico(Tweak):
    """Guarda il piano energetico. Non lo cambia mai da solo.

    È l'unica voce che tocca davvero consumi e temperatura, ed è
    esattamente quello che non si fa senza che l'utente lo chieda: se il
    computer è impostato su "Risparmio di energia" lo dice, spiega cosa
    cambierebbe, e aspetta.
    """

    id = "piano_energia"
    nome = "Piano energetico"
    perche = ("Su 'Risparmio di energia' Windows tiene il processore "
              "sotto la sua velocità: il computer consuma meno ma va "
              "più piano. 'Bilanciato' è la via di mezzo. Questa è "
              "l'unica voce che cambia consumi e gradi, quindi si "
              "propone soltanto.")
    gruppo = "opzionale"

    BILANCIATO = "381b4222-f694-41f0-9685-ff5bb260df2e"
    _NOMI = {
        "381b4222-f694-41f0-9685-ff5bb260df2e": "Bilanciato",
        "a1841308-3541-4fab-bc81-f71556f20b4a": "Risparmio di energia",
        "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c": "Prestazioni elevate",
        "e9a42b02-d5df-448d-aa00-03f14749eb61": "Prestazioni massime",
    }

    def _attivo(self) -> str | None:
        try:
            esito = subprocess.run(["powercfg", "/getactivescheme"],
                                   capture_output=True, text=True, timeout=30)
        except Exception:
            return None
        for pezzo in esito.stdout.replace(":", " ").split():
            if len(pezzo) == 36 and pezzo.count("-") == 4:
                return pezzo.lower()
        return None

    def stato(self) -> tuple[str, str]:
        attivo = self._attivo()
        if attivo is None:
            return "non_disponibile", "non riesco a leggere il piano attivo"
        nome = self._NOMI.get(attivo, "personalizzato")
        if attivo == self.BILANCIATO:
            return "a_posto", "su 'Bilanciato', che è la scelta giusta"
        if attivo == "a1841308-3541-4fab-bc81-f71556f20b4a":
            return "da_fare", ("su 'Risparmio di energia': il computer va "
                               "più piano di quanto potrebbe. Passare a "
                               "'Bilanciato' lo sveglia, ma consuma un po' "
                               "di più — dillo tu se lo vuoi")
        return "da_fare", (f"su '{nome}': consuma e scalda più del "
                           "necessario, 'Bilanciato' andrebbe meglio")

    def applica(self) -> tuple[str, dict]:
        prima = self._attivo()
        esito = subprocess.run(["powercfg", "/setactive", self.BILANCIATO],
                               capture_output=True, text=True, timeout=30)
        if esito.returncode != 0:
            raise RuntimeError("powercfg non è riuscito a cambiare piano")
        return "piano energetico su 'Bilanciato'", {"prima": prima}

    def ripristina(self, prima: dict) -> str:
        vecchio = prima.get("prima")
        if not vecchio:
            return "non so quale fosse il piano di prima"
        subprocess.run(["powercfg", "/setactive", vecchio],
                       capture_output=True, text=True, timeout=30)
        return f"piano rimesso su '{self._NOMI.get(vecchio, vecchio)}'"


# L'ordine è quello in cui compaiono nel resoconto.
TWEAKS: list[Tweak] = [
    MenuRapidi(),
    AnimazioniFinestre(),
    SuggerimentiWindows(),
    RegistrazioneGiochi(),
    AvvioAutomatico(),
    PuliziaTemporanei(),
    CacheDNS(),
    Trasparenza(),
    AppInSecondoPiano(),
    CacheMiniature(),
    Telemetria(),
    PianoEnergetico(),
]

PER_ID = {t.id: t for t in TWEAKS}


# ══════════════════════════════════════════════════════════════════════
#  Le azioni
# ══════════════════════════════════════════════════════════════════════

def _scegli(solo: str) -> list[Tweak]:
    """Quali regolazioni considerare, secondo quello che ha chiesto l'utente."""
    solo = (solo or "").strip().lower()
    if not solo or solo in ("sicure", "consigliate", "tutto", "tutte"):
        # "tutte" non vuol dire "anche quelle che cambiano i consumi":
        # quelle restano su richiesta esplicita, sempre.
        return [t for t in TWEAKS if t.gruppo == "sicuro"]
    if solo in ("opzionali", "extra"):
        return [t for t in TWEAKS if t.gruppo == "opzionale"]
    voluti = [p.strip() for p in solo.replace(",", " ").split() if p.strip()]
    scelti = [t for t in TWEAKS if t.id in voluti]
    # Anche per nome, così "pulizia" o "avvio" bastano.
    if not scelti:
        scelti = [t for t in TWEAKS
                  if any(v in t.id or v in t.nome.lower() for v in voluti)]
    return scelti


def _analizza(scelti: list[Tweak]) -> str:
    righe = ["Ho guardato come sta messo il computer.", ""]
    da_fare = []
    for t in scelti:
        try:
            esito, dettaglio = t.stato()
        except Exception as e:
            esito, dettaglio = "non_disponibile", f"non riesco a leggerlo ({e})"
        segno = {"da_fare": "•", "a_posto": "✓", "non_disponibile": "–"}[esito]
        righe.append(f"  {segno} {t.nome}: {dettaglio}")
        if esito == "da_fare":
            da_fare.append(t)

    righe.append("")
    if da_fare:
        righe.append(f"Da sistemare: {len(da_fare)} cose. "
                     "Dimmi di procedere e le faccio.")
    else:
        righe.append("Non c'è niente da sistemare: è già a posto così.")

    # Quello che si potrebbe fare ma non si fa di propria iniziativa.
    extra = [t for t in TWEAKS if t.gruppo == "opzionale" and t not in scelti]
    proposte = []
    for t in extra:
        try:
            if t.stato()[0] == "da_fare":
                proposte.append(f"  – {t.nome}: {t.stato()[1]}")
        except Exception:
            pass
    if proposte:
        righe += ["", "Ci sarebbero anche queste, ma non le tocco senza "
                      "che tu lo dica:"] + proposte
    return "\n".join(righe)


def _applica(scelti: list[Tweak]) -> str:
    diario = _leggi_diario()
    fatte, saltate, fallite = [], [], []

    for t in scelti:
        try:
            esito, dettaglio = t.stato()
        except Exception as e:
            fallite.append(f"{t.nome} ({e})")
            continue
        if esito == "a_posto":
            continue
        if esito == "non_disponibile":
            saltate.append(f"{t.nome}: {dettaglio}")
            continue
        if t.admin and not siamo_amministratori():
            saltate.append(f"{t.nome}: serve l'amministratore")
            continue
        try:
            descrizione, prima = t.applica()
        except Exception as e:
            fallite.append(f"{t.nome} ({e})")
            continue
        fatte.append(f"  ✓ {t.nome} — {descrizione}")
        if t.reversibile and prima and t.id not in diario:
            # Solo la PRIMA volta: il diario deve dire com'era il computer
            # prima che V.O.I.D. lo toccasse, non com'era all'ultimo giro.
            # Se una regolazione viene rifatta a metà, sovrascrivere qui
            # significherebbe salvare come "originali" dei valori che
            # abbiamo messo noi, e l'annullamento non tornerebbe indietro.
            diario[t.id] = {"quando": datetime.now().isoformat(timespec="seconds"),
                            "prima": prima}
    _scrivi_diario(diario)

    if not fatte and not fallite:
        return ("Non c'era niente da fare: il computer è già come deve "
                "essere." + ("\nNon ho potuto guardare: " + "; ".join(saltate)
                             if saltate else ""))

    righe = ["Fatto." if fatte else "Non sono riuscito a fare niente."]
    righe += fatte
    if saltate:
        righe += ["", "Lasciate stare:"] + [f"  – {s}" for s in saltate]
    if fallite:
        righe += ["", "Non riuscite:"] + [f"  ! {f}" for f in fallite]
    if any(t.id in ("animazioni", "trasparenza", "suggerimenti")
           for t in scelti):
        righe += ["", "Qualche cambiamento si vede del tutto solo dopo aver "
                      "riavviato Esplora file o il computer."]
    righe += ["", "Se qualcosa non ti piace, dimmi di annullare le "
                  "modifiche e rimetto tutto com'era."]
    return "\n".join(righe)


def _ripristina(scelti: list[Tweak] | None) -> str:
    diario = _leggi_diario()
    if not diario:
        return "Non ho mai cambiato niente su questo computer: non c'è nulla da annullare."

    ids = {t.id for t in scelti} if scelti else set(diario)
    rimessi, falliti = [], []
    for tid in list(diario):
        if tid not in ids:
            continue
        tweak = PER_ID.get(tid)
        if tweak is None:
            continue
        try:
            descrizione = tweak.ripristina(diario[tid].get("prima", {}))
            rimessi.append(f"  ✓ {tweak.nome} — {descrizione}")
            del diario[tid]
        except Exception as e:
            falliti.append(f"  ! {tweak.nome} ({e})")
    _scrivi_diario(diario)

    if not rimessi and not falliti:
        return "Di quelle non avevo cambiato niente."
    righe = ["Rimesso com'era."] + rimessi
    if falliti:
        righe += ["", "Non riuscite:"] + falliti
    return "\n".join(righe)


def _elenco() -> str:
    righe = ["Ecco cosa so regolare su questo computer.", "",
             "Le faccio da solo quando me lo chiedi:"]
    for t in TWEAKS:
        if t.gruppo == "sicuro":
            righe.append(f"  • {t.nome} — {t.perche}")
    righe += ["", "Queste le faccio solo se me le chiedi tu:"]
    for t in TWEAKS:
        if t.gruppo == "opzionale":
            extra = " (serve l'amministratore)" if t.admin else ""
            righe.append(f"  • {t.nome}{extra} — {t.perche}")
    righe += ["", "Quello che non tocco per scelta: antivirus, firewall, "
                  "controllo account utente, aggiornamenti di Windows, "
                  "cestino e documenti, e tutto ciò che alza consumi o "
                  "temperature."]
    return "\n".join(righe)


def _spazio_libero() -> str:
    try:
        tot, _, libero = shutil.disk_usage("C:\\")
        return f"Disco C: {libero / 1e9:.0f} GB liberi su {tot / 1e9:.0f} GB."
    except Exception:
        return ""


# ══════════════════════════════════════════════════════════════════════
#  Punto d'ingresso per Gemini
# ══════════════════════════════════════════════════════════════════════

def pc_tweaks(parameters: dict, response=None, player=None,
              session_memory=None) -> str:
    """Analizza, applica o annulla le regolazioni del computer."""
    params = parameters or {}
    azione = (params.get("action") or "analizza").strip().lower()
    solo = params.get("solo") or ""

    if os.name != "nt":
        return "Queste regolazioni valgono solo su Windows."

    if player:
        player.write_log(f"[pc] {azione} {solo}".strip())

    scelti = _scegli(solo)

    try:
        if azione in ("analizza", "analisi", "controlla", "scan"):
            testo = _analizza(scelti)
            spazio = _spazio_libero()
            return f"{testo}\n\n{spazio}" if spazio else testo

        if azione in ("applica", "ottimizza", "migliora", "apply", "fai"):
            return _applica(scelti)

        if azione in ("ripristina", "annulla", "undo", "revert"):
            return _ripristina(scelti if solo else None)

        if azione in ("elenco", "lista", "cosa", "list"):
            return _elenco()

        return (f"Non conosco l'azione '{azione}'. So fare: analizza, "
                "applica, ripristina, elenco.")
    except Exception as e:
        return f"Le regolazioni non sono riuscite: {e}"
