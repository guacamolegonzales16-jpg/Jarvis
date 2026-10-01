"""
test_giochi.py
--------------
Lo strumento `game_updater` (actions/giochi.py), con uno Steam e un Epic
finti in una cartella usa e getta. Niente si avvia, niente si apre, niente
si spegne e nessuna attivita' finisce nell'Utilita' di pianificazione:
`in_esecuzione`, `avvia`, `apri_indirizzo`, `cerca_nel_negozio`,
`spazio_libero`, `schtasks` e `spegni_fra` sono sostituiti in testa al file.

Qui si prova che:
- il formato KeyValues di Valve si legge (annidato, stringhe vuote, segni
  di escape, chiavi con maiuscole diverse);
- Steam si trova dal registro, le librerie da libraryfolders.vdf (senza
  doppioni), i giochi dai manifesti, senza i redistribuibili di Steamworks;
- lo stato viene dai bit di StateFlags: aggiornato, da aggiornare, in
  pausa, in download con la percentuale;
- aggiornare avvia Steam se e' spento (in silenzio) e apre i Download solo
  se c'e' qualcosa in attesa; Epic si avvia, e nessun gioco parte;
- installare: un gioco gia' installato non si reinstalla, l'AppID dev'essere
  un numero, il negozio si interroga e si sceglie il risultato col nome
  giusto, e si apre steam://install/<id>;
- lo spegnimento a download finito aspetta che un download parta e finisca,
  non spegne se non parte o dura troppo, e chiede un si' a voce;
- l'aggiornamento di ogni notte e' un'attivita' giornaliera che lancia
  `-m actions.giochi notte`, con ora e minuti controllati;
- main.py usa questo modulo e gli passa il modo di avvisare.

Uso:
    python test_giochi.py
"""

from __future__ import annotations

import ast
import json
import os
import sys
import tempfile
import types
from datetime import datetime
from pathlib import Path
from typing import Any

import actions.giochi as G
from core.console import assicura_utf8

assicura_utf8()

CASA = Path(tempfile.mkdtemp(prefix="void_test_giochi_")).resolve()
STEAM = CASA / "Steam"
SECONDA = CASA / "D" / "SteamLibrary"
(STEAM / "steamapps").mkdir(parents=True)
(SECONDA / "steamapps").mkdir(parents=True)
(STEAM / "steam.exe").write_bytes(b"MZ")
DATI_PROGRAMMI = CASA / "ProgramData"
EPIC = DATI_PROGRAMMI / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
EPIC.mkdir(parents=True)
LAUNCHER = CASA / "Epic" / "EpicGamesLauncher.exe"
LAUNCHER.parent.mkdir()
LAUNCHER.write_bytes(b"MZ")
os.environ["PROGRAMDATA"] = str(DATI_PROGRAMMI)

# Tutto quello che toccherebbe il sistema.
accesi: set[str] = set()
avviati: list[tuple[str, ...]] = []
aperti: list[str] = []
negozio: list[Any] = []
cercati: list[str] = []
comandi: list[tuple[str, ...]] = []
esiti_schtasks: list[Any] = []
spegnimenti: list[int] = []
G.in_esecuzione = lambda nome: nome.lower() in accesi  # type: ignore[assignment]
G.avvia = lambda programma, *argomenti: avviati.append((Path(programma).name, *argomenti))  # type: ignore[assignment]
G.apri_indirizzo = aperti.append  # type: ignore[assignment]
G.spazio_libero = lambda cartella: (500 if "SteamLibrary" in str(cartella) else 20) * 1024 ** 3  # type: ignore[assignment]
G.spegni_fra = spegnimenti.append  # type: ignore[assignment]


def negozio_finto(nome: str) -> list[tuple[str, str]]:
    cercati.append(nome)
    r = negozio.pop(0) if negozio else []
    if isinstance(r, Exception):
        raise r
    return r


def schtasks_finto(*argomenti: str) -> Any:
    comandi.append(argomenti)
    if "/XML" in argomenti and "/Create" in argomenti:
        comandi.append(("xml", Path(argomenti[argomenti.index("/XML") + 1]).read_text(encoding="utf-16")))
    codice, uscita = esiti_schtasks.pop(0) if esiti_schtasks else (0, "")
    return types.SimpleNamespace(returncode=codice, stdout=uscita, stderr="errore finto" if codice else "")


G.cerca_nel_negozio = negozio_finto  # type: ignore[assignment]
G.schtasks = schtasks_finto  # type: ignore[assignment]
vera_cartella_steam = G.cartella_steam
G.cartella_steam = lambda: STEAM  # type: ignore[assignment]
G.launcher_epic = lambda: LAUNCHER  # type: ignore[assignment]

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def manifesto(cartella: Path, id_: str, nome: str, stato: int, byte: int = 0, da: int = 0, fatti: int = 0) -> None:
    (cartella / "steamapps" / f"appmanifest_{id_}.acf").write_text(
        f'"AppState"\n{{\n\t"appid"\t\t"{id_}"\n\t"name"\t\t"{nome}"\n\t"StateFlags"\t\t"{stato}"\n'
        f'\t"SizeOnDisk"\t\t"{byte}"\n\t"BytesToDownload"\t\t"{da}"\n\t"BytesDownloaded"\t\t"{fatti}"\n}}\n',
        encoding="utf-8")


def fai(**par: Any) -> str:
    return G.game_updater(par)


def azzera() -> None:
    avviati.clear()
    aperti.clear()
    comandi.clear()
    cercati.clear()


# ══════════════════════════════════════════════════════════════════════
print("--- 1. nomi ---")
check("semplice", G.semplice("PUBG: BATTLEGROUNDS™") == "pubg battlegrounds")
check("accenti e apostrofi", G.semplice("Baldur's Gate 3 — Édition") == "baldurs gate 3 edition")
check("una parte del nome", G.corrisponde("rocket", "Rocket League"))
check("le parole in un altro ordine", G.corrisponde("league rocket", "Rocket League"))
check("una sigla", G.corrisponde("GTA 5", "Grand Theft Auto V") and G.corrisponde("cs2", "Counter-Strike 2"))
check("un nome diverso no", not G.corrisponde("rocket", "Wallpaper Engine"))
check("vuoto no", not G.corrisponde("", "Rocket League"))

print("--- 2. il formato di Valve ---")
dati = G.leggi_vdf('"radice"\n{\n\t"vuoto"\t\t""\n\t"percorso"\t\t"C:\\\\Giochi\\\\Steam"\n'
                   '\t"citazione"\t\t"detto \\"ciao\\""\n\t"dentro"\n\t{\n\t\t"a"\t\t"1"\n\t}\n'
                   '\t"dopo"\t\t"2"\n}\n')
check("annidato", G.campo(G.campo(dati, "radice"), "dentro") == {"a": "1"}, str(dati))
check("una stringa vuota e' un valore", G.campo(dati, "radice").get("vuoto") == "")
check("le barre raddoppiate", G.campo(dati, "radice")["percorso"] == "C:\\Giochi\\Steam")
check("le virgolette dentro", G.campo(dati, "radice")["citazione"] == 'detto "ciao"')
check("dopo un blocco si continua", G.campo(dati, "radice")["dopo"] == "2")
check("le chiavi senza maiuscole", G.campo({"StateFlags": "4"}, "stateflags") == "4")
check("una graffa in piu' non rompe", G.leggi_vdf('"a" "1" } } "b" "2"') == {"a": "1", "b": "2"})

print("--- 3. dov'e' Steam ---")
registro = {"Software\\Valve\\Steam": str(STEAM)}


class Chiave:
    def __init__(self, percorso: str) -> None:
        if percorso not in registro:
            raise OSError("manca")
        self.percorso = percorso

    def __enter__(self) -> Chiave:
        return self

    def __exit__(self, *_: Any) -> None:
        return None


finto_winreg = types.SimpleNamespace(HKEY_CURRENT_USER=1, HKEY_LOCAL_MACHINE=2,
                                     OpenKey=lambda radice, percorso: Chiave(percorso),
                                     QueryValueEx=lambda k, nome: (registro[k.percorso], 1))
vero_winreg = sys.modules.get("winreg")
sys.modules["winreg"] = finto_winreg  # type: ignore[assignment]
vecchie = {v: os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles")}
try:
    for v in vecchie:
        os.environ[v] = str(CASA / "niente")
    check("dal registro dell'utente", vera_cartella_steam() == STEAM)
    registro.clear()
    registro["SOFTWARE\\WOW6432Node\\Valve\\Steam"] = str(CASA / "vuota")
    check("una chiave che porta dove steam.exe non c'e': no", vera_cartella_steam() is None)
    os.environ["ProgramFiles(x86)"] = str(CASA)
    check("poi Programmi", vera_cartella_steam() == STEAM)
finally:
    if vero_winreg is not None:
        sys.modules["winreg"] = vero_winreg
    for v, valore in vecchie.items():
        if valore is None:
            os.environ.pop(v, None)
        else:
            os.environ[v] = valore

print("--- 4. librerie e giochi ---")
(STEAM / "steamapps" / "libraryfolders.vdf").write_text(
    '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"' + str(STEAM).replace("\\", "\\\\").upper() + '"\n\t}\n'
    '\t"1"\n\t{\n\t\t"path"\t\t"' + str(SECONDA).replace("\\", "\\\\") + '"\n\t}\n'
    '\t"2"\n\t{\n\t\t"path"\t\t"' + str(CASA / "E" / "staccato").replace("\\", "\\\\") + '"\n\t}\n}\n',
    encoding="utf-8")
check("le librerie, senza doppioni ne' dischi staccati", G.librerie(STEAM) == [STEAM / "steamapps", SECONDA / "steamapps"],
      str(G.librerie(STEAM)))
manifesto(STEAM, "252950", "Rocket League", 4, 20 * 1024 ** 3)
manifesto(STEAM, "228980", "Steamworks Common Redistributables", 4)
manifesto(SECONDA, "1091500", "Cyberpunk 2077", 6, 70 * 1024 ** 3)
manifesto(SECONDA, "252950", "Rocket League", 4)
(STEAM / "steamapps" / "appmanifest_1.acf").write_bytes(b"\xff\xfe rotto")
giochi = G.giochi_steam(STEAM)
check("i giochi, in ordine, senza Steamworks ne' doppioni", [g.nome for g in giochi] == ["Cyberpunk 2077", "Rocket League"],
      str([g.nome for g in giochi]))
check("con stato e peso", giochi[1].stato == 4 and giochi[1].byte == 20 * 1024 ** 3)

print("--- 5. lo stato ---")
check("4: aggiornato", G.stato_di(G.Gioco("Steam", "1", "A", 4)) == "«A» è aggiornato")
check("6: da aggiornare", G.Gioco("Steam", "1", "A", 6).da_aggiornare)
check("1026: scarica, non da aggiornare", G.Gioco("Steam", "1", "A", 1026).scarica
      and not G.Gioco("Steam", "1", "A", 1026).da_aggiornare)
check("516: in pausa", G.Gioco("Steam", "1", "A", 516).in_pausa and not G.Gioco("Steam", "1", "A", 516).scarica)
check("con la percentuale", G.stato_di(G.Gioco("Steam", "1", "A", 1026, 0, 400, 100)) == "«A» sta scaricando (25%)")
check("percentuale al massimo 100", G.Gioco("Steam", "1", "A", 1026, 0, 100, 300).avanzamento() == " (100%)")
check("senza byte niente percentuale", G.Gioco("Steam", "1", "A", 1026).avanzamento() == "")

print("--- 6. aggiornare Steam ---")
azzera()
r = G.aggiorna_steam(None)
check("Steam spento: si avvia in silenzio", avviati == [("steam.exe", "-silent")] and r.startswith("Steam era chiuso"), r)
check("Cyberpunk aspetta: si aprono i Download", aperti == ["steam://open/downloads"] and "Cyberpunk 2077" in r, r)
check("gli altri: aggiornati", "1 giochi su 2 sono già aggiornati." in r, r)
accesi.add("steam.exe")
azzera()
r = G.aggiorna_steam("rocket")
check("acceso: non si riavvia", avviati == [], str(avviati))
check("un gioco aggiornato: niente Download", aperti == [] and r == "«Rocket League» è aggiornato.", r)
r = G.aggiorna_steam("minecraft")
check("un gioco che non c'e': lo dice e dice quali ci sono", r == "«minecraft» non è fra i giochi di Steam. Ci sono: "
      "Cyberpunk 2077, Rocket League.", r)
manifesto(STEAM, "730", "Counter-Strike 2", 1026, 0, 1000, 600)
manifesto(STEAM, "570", "Dota 2", 516, 0, 1000, 100)
azzera()
r = G.aggiorna_steam(None)
check("chi scarica: con la percentuale", "Sta già scaricando: Counter-Strike 2 (60%)." in r, r)
check("in pausa: premi Riprendi", "per Dota 2 premi Riprendi" in r and aperti == ["steam://open/downloads"], r)
r = G.aggiorna_steam("cs2")
check("la sigla trova il gioco", r == "Sta già scaricando: Counter-Strike 2 (60%).", r)
nessun_gioco = CASA / "SteamVuoto"
(nessun_gioco / "steamapps").mkdir(parents=True)
G.cartella_steam = lambda: nessun_gioco  # type: ignore[assignment]
check("Steam senza giochi", G.aggiorna_steam(None) == "Su Steam non c'è nessun gioco installato.")
G.cartella_steam = lambda: None  # type: ignore[assignment]
check("Steam non installato", G.aggiorna_steam(None) == "Steam non è installato.")
G.cartella_steam = lambda: STEAM  # type: ignore[assignment]

print("--- 7. Epic ---")
(EPIC / "a.item").write_text(json.dumps({"DisplayName": "Fortnite", "AppName": "Fortnite", "InstallSize": 30}),
                             encoding="utf-8")
(EPIC / "b.item").write_text(json.dumps({"DisplayName": "Alan Wake 2", "AppName": "Dill",
                                         "bIsIncompleteInstall": True}), encoding="utf-8")
(EPIC / "c.item").write_text("{rotto", encoding="utf-8")
epic = G.giochi_epic()
check("i titoli di Epic, in ordine", [g.nome for g in epic] == ["Alan Wake 2", "Fortnite"], str(epic))
check("un'installazione a meta' e' da aggiornare", epic[0].da_aggiornare and not epic[1].da_aggiornare)
azzera()
r = G.aggiorna_epic(None)
check("Epic spento: si avvia in silenzio", avviati == [("EpicGamesLauncher.exe", "-silent")] and "Ho avviato" in r, r)
accesi.add("epicgameslauncher.exe")
azzera()
r = G.aggiorna_epic("fortnite")
check("acceso: la finestra davanti, nessun gioco avviato", avviati == [("EpicGamesLauncher.exe",)] and aperti == [], r)
check("un titolo che non c'e'", G.aggiorna_epic("halo").startswith("«halo» non è fra i titoli di Epic. Ci sono:"))
G.launcher_epic = lambda: None  # type: ignore[assignment]
check("Epic non installato", G.aggiorna_epic(None) == "Epic Games non è installato.")
G.launcher_epic = lambda: LAUNCHER  # type: ignore[assignment]
check("installare su Epic un titolo che c'e'", G.installa_epic("fortnite") == "«Fortnite» è già installato su Epic.")
azzera()
check("e uno che non c'e': si apre Epic", "ti ho aperto Epic Games" in G.installa_epic("halo")
      and avviati == [("EpicGamesLauncher.exe",)])

print("--- 8. installare ---")
azzera()
r = fai(action="install", game_name="rocket league")
check("gia' installato: non si reinstalla", r == "«Rocket League» è aggiornato: è già installato." and not aperti
      and not cercati, r)
r = fai(action="install", game_name="cyberpunk")
check("installato ma da aggiornare: si aggiorna", "è già installato" in r and aperti == ["steam://open/downloads"], r)
azzera()
negozio[:] = [[("1", "Rocket League Sideswipe"), ("2", "Hollow Knight"), ("3", "Hollow Knight: Silksong")]]
r = fai(action="install", game_name="hollow knight", platform="steam")
check("dal negozio, il risultato col nome giusto", aperti == ["steam://install/2"] and "«Hollow Knight»" in r, r)
check("e il disco con piu' spazio", f"La libreria con più spazio è {SECONDA} (500,0 GB liberi)." in r, r)
azzera()
negozio[:] = [[("9", "Grand Theft Auto V Legacy")]]
fai(action="install", game_name="gta 5", platform="steam")
check("la sigla si cerca col nome intero", cercati == ["grand theft auto v"] and aperti == ["steam://install/9"])
azzera()
negozio[:] = [[("7", "Qualcos'altro")]]
fai(action="install", game_name="giochino", platform="steam")
check("nessun nome uguale: il primo risultato", aperti == ["steam://install/7"])
azzera()
negozio[:] = [[]]
r = fai(action="install", game_name="non esiste", platform="steam")
check("nessun risultato: chiede l'AppID", r == "Nel negozio di Steam non trovo «non esiste». Se lo sai, dimmi il suo AppID."
      and not aperti, r)
negozio[:] = [TimeoutError("lento")]
r = fai(action="install", game_name="hades", platform="steam")
check("negozio irraggiungibile: lo dice", r == "Non riesco a cercare «hades» nel negozio di Steam adesso (TimeoutError)."
      and not aperti, r)
azzera()
r = fai(action="install", app_id="1145360", platform="steam")
check("con l'AppID: diretto, senza cercare", aperti == ["steam://install/1145360"] and not cercati, r)
azzera()
r = fai(action="install", app_id="1145360 && calc", platform="steam")
check("un AppID che non e' un numero non arriva a Steam", r == "Non l'ho fatto: l'AppID di Steam è un numero." and not aperti, r)
r = fai(action="install", app_id="steam://uninstall/252950")
check("nemmeno un indirizzo", r.startswith("Non l'ho fatto") and not aperti, r)
check("senza nome ne' AppID", fai(action="install", platform="steam") == "Dimmi quale gioco installare.")
azzera()
r = fai(action="install", game_name="halo")
negozio.clear()
check("install con both: solo Steam, Epic non si apre", not any(a[0] == "EpicGamesLauncher.exe" for a in avviati), r)
azzera()
r = fai(action="install", game_name="halo", platform="epic")
check("install su Epic: si apre Epic, niente Steam", not aperti and not cercati and "Epic" in r, r)

print("--- 9. elenco e download ---")
r = fai(action="list")
check("elenco di Steam con il peso", r.startswith("Su Steam 4 giochi: Counter-Strike 2, Cyberpunk 2077, Dota 2, "
                                                  "Rocket League, 90,0 GB in tutto."), r)
check("ed Epic", "Su Epic 2 titoli: Alan Wake 2, Fortnite." in r, r)
check("solo Epic", fai(action="list", platform="EPIC").startswith("Su Epic"))
r = fai(action="download_status", platform="steam")
check("i download", r == "Steam sta scaricando: Counter-Strike 2 (60%). In pausa: Dota 2. Con un aggiornamento in "
      "attesa: Cyberpunk 2077.", r)
check("Epic: non lo sa dire", "Di Epic non so dire" in fai(action="download_status"))
for i in range(12):
    manifesto(SECONDA, str(9000 + i), f"Gioco {i:02d}", 4)
r = fai(action="list", platform="steam")
check("un elenco lungo si taglia", r.count(",") <= 12 and "e altri 6" in r, r)
for i in range(12):
    (SECONDA / "steamapps" / f"appmanifest_{9000 + i}.acf").unlink()
G.cartella_steam = lambda: None  # type: ignore[assignment]
check("senza Steam", fai(action="download_status", platform="steam") == "Steam non è installato.")
G.cartella_steam = lambda: STEAM  # type: ignore[assignment]
(STEAM / "steamapps" / "appmanifest_730.acf").unlink()
(STEAM / "steamapps" / "appmanifest_570.acf").unlink()
manifesto(SECONDA, "1091500", "Cyberpunk 2077", 4)
check("niente in corso", fai(action="download_status", platform="steam")
      == "Steam non sta scaricando niente, e non ci sono aggiornamenti in attesa.")

print("--- 10. spegnere a download finito ---")
adesso = [0.0]
dormite: list[float] = []


def dormi(s: float) -> None:
    dormite.append(s)
    adesso[0] += s
    passi.pop(0)() if passi else None


avvisi: list[str] = []
passi: list[Any] = []
G.sorveglia(avvisi.append, dormi, lambda: adesso[0])
check("non parte nessun download: non spegne", avvisi == ["Steam non ha cominciato a scaricare niente: non spengo il "
                                                           "computer."] and not spegnimenti, str(avvisi))
check("dopo averlo aspettato tre minuti", adesso[0] >= G.ATTESA_INIZIO_S)
avvisi.clear()
adesso[0] = 0.0
dormite.clear()
passi[:] = [lambda: manifesto(STEAM, "730", "Counter-Strike 2", 1026, 0, 10, 1), lambda: None, lambda: None,
            lambda: manifesto(STEAM, "730", "Counter-Strike 2", 4)]
G.sorveglia(avvisi.append, dormi, lambda: adesso[0])
check("download partito e finito: spegne fra un minuto", spegnimenti == [60] and avvisi
      == ["Steam ha finito di scaricare: spengo il computer fra 60 secondi."], str(avvisi))
check("guardando ogni 30 secondi mentre scarica", dormite.count(G.OGNI_S) == 3, str(dormite))
spegnimenti.clear()
avvisi.clear()
adesso[0] = 0.0
manifesto(STEAM, "730", "Counter-Strike 2", 1026, 0, 10, 1)
ore: list[float] = []


def un_ora(_s: float) -> None:
    ore.append(_s)
    if len(ore) > 100:
        raise RuntimeError("la sorveglianza non smette mai")
    adesso[0] += 3600


try:
    G.sorveglia(avvisi.append, un_ora, lambda: adesso[0])
except RuntimeError as e:
    avvisi.append(str(e))
check("un download che non finisce: dopo dodici ore lascia perdere", not spegnimenti and "dodici ore" in avvisi[0],
      str(avvisi))
manifesto(STEAM, "730", "Counter-Strike 2", 4)
G.cartella_steam = lambda: None  # type: ignore[assignment]
avvisi.clear()
G.sorveglia(avvisi.append, dormi, lambda: 0.0)
check("senza Steam: non spegne", not spegnimenti and avvisi == ["Steam non è installato: non spengo il computer."])
G.cartella_steam = lambda: STEAM  # type: ignore[assignment]

partiti: list[Any] = []
vero_thread = G.threading.Thread


class ThreadFinto:
    def __init__(self, target: Any, args: tuple[Any, ...], name: str, daemon: bool) -> None:
        partiti.append((target, args, daemon))

    def start(self) -> None:
        return None

    def is_alive(self) -> bool:
        return True


G.threading.Thread = ThreadFinto  # type: ignore[assignment,misc]
try:
    r = fai(action="update", platform="steam", shutdown_when_done=True)
    check("shutdown_when_done: parte la sorveglianza", len(partiti) == 1 and partiti[0][0] is G.sorveglia
          and partiti[0][2] and "spengo il computer" in r, r)
    r = fai(action="update", platform="steam", shutdown_when_done="true")
    check("una seconda volta: e' gia' attiva", len(partiti) == 1 and "già attivo" in r, r)
    G._sorveglianza = None
    fai(action="update", platform="epic", shutdown_when_done=True)
    check("solo Epic: niente sorveglianza (guarda Steam)", len(partiti) == 1)
    fai(action="update", platform="steam", shutdown_when_done=False)
    check("senza: niente", len(partiti) == 1)
finally:
    G.threading.Thread = vero_thread  # type: ignore[misc]
    G._sorveglianza = None

from core import azioni_irreversibili as AI  # noqa: E402

chiesta = AI.trova("game_updater", {"action": "update", "game_name": "Cyberpunk", "shutdown_when_done": True})
check("lo spegnimento chiede un si'", chiesta is not None and chiesta.domanda
      == "Vuoi che spenga il computer quando è finito il download di Cyberpunk? Sì o no?",
      chiesta.domanda if chiesta else "")
check("anche senza azione (update)", AI.trova("game_updater", {"shutdown_when_done": "true"}) is not None)
check("anche installando", AI.trova("game_updater", {"action": "install", "shutdown_when_done": True}) is not None)
check("senza spegnimento no", AI.trova("game_updater", {"action": "update"}) is None)
check("con lo spegnimento falso no", AI.trova("game_updater", {"action": "update", "shutdown_when_done": False}) is None)
check("solo Epic no", AI.trova("game_updater", {"platform": "epic", "shutdown_when_done": True}) is None)
check("elencare no", AI.trova("game_updater", {"action": "list", "shutdown_when_done": True}) is None)

print("--- 11. ogni notte ---")
xml = G.xml_ogni_giorno(3, 5, datetime(2026, 10, 1, 17, 40, 12))
check("ogni giorno", "<CalendarTrigger>" in xml and "<DaysInterval>1</DaysInterval>" in xml, xml[:120])
check("all'ora detta", "<StartBoundary>2026-10-01T03:05:00</StartBoundary>" in xml)
check("lancia questo modulo, senza console", "<Arguments>-m actions.giochi notte</Arguments>" in xml
      and f"<WorkingDirectory>{G.RADICE}</WorkingDirectory>" in xml)
check("senza privilegi", "<RunLevel>LeastPrivilege</RunLevel>" in xml and "HighestAvailable" not in xml)
check("un giorno saltato non si recupera a caso", "<StartWhenAvailable>false</StartWhenAvailable>" in xml)
check("xml valido per l'Utilita' di pianificazione", xml.startswith('<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task"'))
azzera()
r = fai(action="schedule", hour=4, minute="30")
check("programmato", r == "Ogni giorno alle 04:30 avvio Steam ed Epic, che aggiornano i giochi.", r)
check("con il nome dell'attivita' e /F", comandi[0][:4] == ("/Create", "/TN", G.ATTIVITA, "/XML") and "/F" in comandi[0])
check("e l'xml con l'ora", "T04:30:00" in comandi[1][1])
check("senza ora: le 3", fai(action="schedule") == "Ogni giorno alle 03:00 avvio Steam ed Epic, che aggiornano i giochi.")
azzera()
check("un'ora fuori misura", fai(action="schedule", hour=25) == "Non l'ho fatto: «hour» va da 0 a 23." and not comandi)
check("minuti non numeri", fai(action="schedule", minute="mezza") == "Non l'ho fatto: «minute» dev'essere un numero."
      and not comandi)
esiti_schtasks[:] = [(1, "")]
check("schtasks rifiuta: lo dice", fai(action="schedule").startswith("Non l'ho fatto: Windows non ha preso l'attività"))
esiti_schtasks[:] = [(0, "")]
check("togliere", fai(action="cancel_schedule") == "Ho tolto l'aggiornamento di ogni giorno."
      and comandi[-1] == ("/Delete", "/TN", G.ATTIVITA, "/F"))
esiti_schtasks[:] = [(1, "")]
check("togliere quello che non c'e'", fai(action="cancel_schedule") == "Non c'era nessun aggiornamento dei giochi programmato.")
esiti_schtasks[:] = [(0, xml)]
check("lo stato, dall'xml (non dipende dalla lingua di Windows)", fai(action="schedule_status")
      == "L'aggiornamento dei giochi è programmato ogni giorno alle 03:05.")
esiti_schtasks[:] = [(0, xml.replace("<Enabled>true</Enabled></Settings>", "<Enabled>false</Enabled></Settings>"))]
check("anche se e' disattivato", fai(action="schedule_status").endswith(", ma è disattivato."))
esiti_schtasks[:] = [(1, "")]
check("non programmato", fai(action="schedule_status") == "Non c'è nessun aggiornamento dei giochi programmato.")
azzera()
accesi.clear()
check("la notte: avvia Steam ed Epic", G.notte() == 0 and avviati == [("steam.exe", "-silent"),
                                                                      ("EpicGamesLauncher.exe", "-silent")], str(avviati))
accesi.update({"steam.exe", "epicgameslauncher.exe"})
azzera()
G.notte()
check("gia' accesi: niente", avviati == [])

print("--- 12. il resto ---")
check("un'azione sconosciuta", fai(action="balla").startswith("Coi giochi non so fare «balla»"))
registro_hud: list[str] = []
G.game_updater({"action": "list", "platform": "epic"},
               player=types.SimpleNamespace(write_log=registro_hud.append))
check("scrive nel registro dell'HUD", registro_hud == ["[Giochi] Su Epic 2 titoli: Alan Wake 2, Fortnite."], str(registro_hud))
sorgente_modulo = Path("actions/giochi.py").read_text(encoding="utf-8")
check("niente clic alla cieca ne' shell", "pyautogui" not in sorgente_modulo and "shell=True" not in sorgente_modulo)
check("nessun gioco si avvia (steam://run)", "steam://run" not in sorgente_modulo and "action=launch" not in sorgente_modulo)
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.giochi", "from actions.giochi" in sorgente and "actions.game_updater" not in sorgente)
check("e gli passa il modo di avvisare", '"game_updater": lambda a: game_updater(a, player=ui, avvisa=self._avviso_giochi)' in sorgente)
check("il vecchio file non c'e' piu'", not Path("actions/game_updater.py").exists())
check("il prompt sa cos'e' [GIOCHI]", "[GIOCHI]" in Path("core/prompt.txt").read_text(encoding="utf-8"))
dichiarazione = None
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value == "game_updater":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione c'e'", dichiarazione is not None)
if dichiarazione:
    check("con gli stessi parametri", set(dichiarazione["parameters"]["properties"]) == {
        "action", "platform", "game_name", "app_id", "hour", "minute", "shutdown_when_done"})

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
