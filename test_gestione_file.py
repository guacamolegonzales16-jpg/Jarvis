"""
test_gestione_file.py
---------------------
Lo strumento `file_controller` (actions/gestione_file.py), in una casa
finta: Desktop, Documenti, Download, piu' AppData e una "cartella di
V.O.I.D." che non si devono toccare. L'apertura la prova test_apri_file.py.

Qui si prova che:
- i percorsi si dicono come si dicono ("documents/Scuola", "downloads", un
  nome solo = sul Desktop), e name si aggiunge a path;
- elencare, creare, scrivere (anche in coda), leggere, rinominare, copiare,
  spostare, informazioni e cancellare (nel Cestino) funzionano;
- niente si sovrascrive per sbaglio: creare, copiare, spostare e
  rinominare su un nome preso si fermano; una cartella non va dentro se
  stessa; le cartelle principali non si cancellano; senza send2trash non
  si cancella niente;
- fuori dalle cartelle personali (AppData, la cartella di V.O.I.D., un
  percorso con ..) non si legge, non si scrive e non si cancella niente;
- cercare e i piu' grandi partono anche da casa, ma guardano solo nelle
  cartelle personali; elencare casa mostra solo quelle;
- ordinare il Desktop per tipo o per mese lascia al loro posto cartelle,
  collegamenti e file con un doppione;
- main.py usa questo modulo, con le stesse azioni.

Uso:
    python test_gestione_file.py
"""

from __future__ import annotations

import ast
import os
import sys
import tempfile
import time
import types
from pathlib import Path
from typing import Any

import actions.apri_file as AF
import actions.gestione_file as G
from core.console import assicura_utf8

assicura_utf8()

CASA = Path(tempfile.mkdtemp(prefix="void_test_file_")).resolve()
CARTELLE = {"desktop": CASA / "Desktop", "documenti": CASA / "Documents", "download": CASA / "Downloads",
            "immagini": CASA / "Pictures", "musica": CASA / "Music", "video": CASA / "Videos", "casa": CASA}
for c in CARTELLE.values():
    c.mkdir(exist_ok=True)
APPDATA = CASA / "AppData" / "Roaming"
APPDATA.mkdir(parents=True)
VOID = CARTELLE["download"] / "Mark-XLVIII-main"
VOID.mkdir()
(VOID / ".env").write_text("GEMINI_API_KEY=segreta\n", encoding="utf-8")
(APPDATA / "password.txt").write_text("segreta\n", encoding="utf-8")


def personali() -> list[Path]:
    return [v for k, v in CARTELLE.items() if k != "casa"]


G.cartella_nota = AF.cartella_nota = lambda nome: CARTELLE[nome]  # type: ignore[assignment]
G.cartelle_personali = AF.cartelle_personali = personali  # type: ignore[assignment]
AF.CARTELLA_VOID = VOID
cestino: list[Path] = []
sys.modules["send2trash"] = types.SimpleNamespace(  # type: ignore[assignment]
    send2trash=lambda p: (cestino.append(Path(p)), Path(p).unlink() if Path(p).is_file() else os.rmdir(p)))

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def fai(**p: Any) -> str:
    return G.file_controller(p)


D, DOC, DL = CARTELLE["desktop"], CARTELLE["documenti"], CARTELLE["download"]

print("--- 1. i percorsi ---")
check("vuoto = Desktop", G.risolvi("") == D)
check("documents/Scuola", G.risolvi("documents/Scuola") == DOC / "Scuola")
check("Download con la barra alla Windows", G.risolvi("Downloads\\x.zip") == DL / "x.zip")
check("un nome solo va sul Desktop", G.risolvi("appunti.txt") == D / "appunti.txt")
check("home", G.risolvi("home") == CASA)

print("--- 2. creare, scrivere, leggere ---")
r = fai(action="create_folder", path="documents", name="Scuola")
check("create_folder", (DOC / "Scuola").is_dir(), r)
check("  due volte: lo dice, senza errore", "c'è già" in fai(action="create_folder", path="documents", name="Scuola"))
r = fai(action="create_file", path="documents/Scuola", name="compiti.txt", content="pag 12\n")
check("create_file con name aggiunto a path", (DOC / "Scuola" / "compiti.txt").read_text(encoding="utf-8") == "pag 12\n", r)
r = fai(action="create_file", path="documents/Scuola", name="compiti.txt", content="altro")
check("create_file su un file che c'e': non lo sovrascrive", r.startswith("Non l'ho fatto")
      and (DOC / "Scuola" / "compiti.txt").read_text(encoding="utf-8") == "pag 12\n", r)
fai(action="write", path="documents/Scuola/compiti.txt", content="pag 13\n", append=True)
check("write in coda", (DOC / "Scuola" / "compiti.txt").read_text(encoding="utf-8") == "pag 12\npag 13\n")
fai(action="write", path="documents/Scuola/compiti.txt", content="da capo\n")
check("write riscrive", (DOC / "Scuola" / "compiti.txt").read_text(encoding="utf-8") == "da capo\n")
check("read", fai(action="read", path="documents", name="Scuola/compiti.txt") == "da capo\n")
(DOC / "lungo.txt").write_text("x" * 10_000, encoding="utf-8")
r = fai(action="read", path="documents/lungo.txt")
check("read di un file lungo si tronca e lo dice", len(r) < 4_200 and "10000 caratteri" in r)
r = fai(action="list", path="documents")
check("list: cartelle prima, coi pesi", r.splitlines()[1] == "📁 Scuola/" and "lungo.txt (9,8 KB)" in r, r)
r = fai(action="info", path="documents/lungo.txt")
check("info", "Nome: lungo.txt" in r and "Tipo: file .txt" in r and "Peso: 9,8 KB" in r, r)

print("--- 3. rinominare, copiare, spostare ---")
r = fai(action="rename", path="documents/lungo.txt", new_name="lunghissimo.txt")
check("rename", (DOC / "lunghissimo.txt").exists() and not (DOC / "lungo.txt").exists(), r)
for cattivo in ("../fuori.txt", "a/b.txt", "con:due.txt", ".."):
    r = fai(action="rename", path="documents/lunghissimo.txt", new_name=cattivo)
    check(f"rename in {cattivo!r}: no", r.startswith("Non l'ho fatto") and (DOC / "lunghissimo.txt").exists(), r)
(DOC / "altro.txt").write_text("a", encoding="utf-8")
check("rename su un nome preso: no", fai(action="rename", path="documents/altro.txt",
                                          new_name="lunghissimo.txt").startswith("Non l'ho fatto"))
r = fai(action="copy", path="documents/altro.txt", destination="desktop")
check("copy in una cartella", (D / "altro.txt").exists() and (DOC / "altro.txt").exists(), r)
check("copy su un file che c'e': no", fai(action="copy", path="documents/altro.txt", destination="desktop")
      .startswith("Non l'ho fatto"))
r = fai(action="move", path="desktop/altro.txt", destination="downloads/rinominato.txt")
check("move con nome nuovo", (DL / "rinominato.txt").exists() and not (D / "altro.txt").exists(), r)
r = fai(action="copy", path="documents/Scuola", destination="documents/Scuola/dentro")
check("una cartella dentro sé stessa: no", r.startswith("Non l'ho fatto") and "sé stessa" in r, r)
check("move senza destinazione", fai(action="move", path="documents/altro.txt") == "Non l'ho fatto: non mi hai detto dove.")

print("--- 4. cancellare ---")
r = fai(action="delete", path="downloads/rinominato.txt")
check("delete manda al Cestino", cestino == [DL / "rinominato.txt"] and not (DL / "rinominato.txt").exists(), r)
check("  e lo dice", "Cestino" in r)
r = fai(action="delete", path="videos")
check("le cartelle principali non si cancellano, neanche vuote", "cartelle principali" in r and CARTELLE["video"].is_dir()
      and not cestino[1:], r)
check("un file che non c'e'", "non trovo" in fai(action="delete", path="documents/fantasma.txt"))
vero = sys.modules.pop("send2trash")
sys.modules["send2trash"] = None  # type: ignore[assignment]  # import impossibile
r = fai(action="delete", path="documents/altro.txt")
check("senza send2trash non si cancella niente", r.startswith("Non l'ho fatto") and (DOC / "altro.txt").exists(), r)
sys.modules["send2trash"] = vero

print("--- 5. fuori dalle cartelle personali ---")
for azione, extra in (("read", {}), ("write", {"content": "x"}), ("delete", {}), ("info", {}),
                      ("rename", {"new_name": "y.txt"}), ("list", {})):
    r = fai(action=azione, path=str(APPDATA / "password.txt") if azione != "list" else str(APPDATA), **extra)
    check(f"{azione} in AppData: no", r.startswith("Non l'ho fatto"), r)
check("AppData resta com'era", (APPDATA / "password.txt").read_text(encoding="utf-8") == "segreta\n")
for azione in ("read", "delete", "write"):
    r = fai(action=azione, path=str(VOID / ".env"), content="rotto")
    check(f"{azione} del .env di V.O.I.D.: no, anche se sta in Download", r.startswith("Non l'ho fatto"), r)
check(".env intatto", (VOID / ".env").read_text(encoding="utf-8") == "GEMINI_API_KEY=segreta\n")
r = fai(action="copy", path="documents/lunghissimo.txt", destination=str(APPDATA))
check("copy verso AppData: no", r.startswith("Non l'ho fatto") and not (APPDATA / "lunghissimo.txt").exists(), r)
r = fai(action="move", path=str(APPDATA / "password.txt"), destination="desktop")
check("move da AppData: no", r.startswith("Non l'ho fatto") and (APPDATA / "password.txt").exists(), r)
r = fai(action="read", path="documents/../AppData/Roaming/password.txt")
check("con .. per uscire: no", r.startswith("Non l'ho fatto"), r)
r = fai(action="create_file", path="documents", name="../AppData/x.txt", content="x")
check("name con .. per uscire: no", r.startswith("Non l'ho fatto") and not (CASA / "AppData" / "x.txt").exists(), r)
r = fai(action="create_file", path="documents", name=str(APPDATA / "x.txt"), content="x")
check("name come percorso intero: no", "va detto come nome" in r and not (APPDATA / "x.txt").exists(), r)

print("--- 6. cercare, i più grandi, casa ---")
(DOC / "Scuola" / "verifica latino.pdf").write_bytes(b"x" * 3000)
(DL / "LATINO esercizi.PDF").write_bytes(b"x" * 9000)
(APPDATA / "latino segreto.pdf").write_bytes(b"x" * 99)
(VOID / "latino.pdf").write_bytes(b"x" * 99)
(CASA / "latino nella casa.pdf").write_bytes(b"x" * 99)        # la cartella di casa non e' personale
r = fai(action="find", name="latino")
check("find da casa: nei personali", "verifica latino.pdf" in r and "LATINO esercizi.PDF" in r, r)
check("  e non in AppData, né in V.O.I.D., né sciolti in casa", "segreto" not in r and str(VOID) not in r
      and "nella casa" not in r, r)
check("find per estensione, senza il punto", "verifica latino.pdf" in fai(action="find", extension="pdf", path="documents"))
check("find senza niente da cercare", fai(action="find").startswith("Non l'ho fatto"))
r = fai(action="largest", path="home", count=2)
check("largest da casa: dal più grande, fra i personali", "lunghissimo.txt" in r.splitlines()[1]
      and "LATINO esercizi.PDF" in r.splitlines()[2] and len(r.splitlines()) == 3, r)
check("  e mai quelli di AppData", "segreto" not in fai(action="largest", path="home", count=50))
r = fai(action="list", path="home")
check("list di casa: solo le cartelle personali", r.startswith("Le tue cartelle") and "AppData" not in r
      and "Documents/" in r, r)
r = fai(action="disk_usage")
check("disk_usage", r.startswith("Disco ") and "liberi" in r, r)

print("--- 7. ordinare il Desktop ---")
for nome in ("foto.JPG", "tesi.pdf", "canzone.mp3", "script.py", "strano.xyz", "Chrome.lnk", "desktop.ini"):
    (D / nome).write_text("x", encoding="utf-8")
(D / "Immagini").mkdir()
(D / "Immagini" / "foto.JPG").write_text("gia' qui", encoding="utf-8")
(D / "Cartella mia").mkdir()
r = fai(action="organize_desktop")
check("per tipo", (D / "Documenti" / "tesi.pdf").exists() and (D / "Musica" / "canzone.mp3").exists()
      and (D / "Codice" / "script.py").exists() and (D / "Altro" / "strano.xyz").exists(), r)
check("i collegamenti e desktop.ini restano", (D / "Chrome.lnk").exists() and (D / "desktop.ini").exists())
check("un doppione resta dov'era, e lo dice", (D / "foto.JPG").exists() and "1 lasciati" in r, r)
check("le cartelle restano", (D / "Cartella mia").is_dir())
(D / "foto.JPG").unlink()
(D / "vecchio.txt").write_text("x", encoding="utf-8")
settembre = time.mktime((2026, 9, 15, 12, 0, 0, 0, 0, -1))
os.utime(D / "vecchio.txt", (settembre, settembre))
fai(action="organize_desktop", mode="by_date")
check("per mese", (D / "2026-09" / "vecchio.txt").exists())
check("in ordine: lo dice", fai(action="organize_desktop") == "Il Desktop è già in ordine: non c'erano file sciolti.")

print("--- 8. il resto ---")
check("un'azione sconosciuta", fai(action="balla") == "Coi file non so fare «balla».")
check("open passa da apri_file", fai(action="open", path="C:/fuori/x.exe").startswith("NON L'HO APERTO"))
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.gestione_file", "from actions.gestione_file" in sorgente
      and "actions.file_controller" not in sorgente)
dichiarazione = None
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value == "file_controller":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione file_controller c'e'", dichiarazione is not None)
if dichiarazione:
    check("con le stesse azioni del modulo", set(dichiarazione["parameters"]["properties"]["action"]["enum"]) == set(G.AZIONI))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
