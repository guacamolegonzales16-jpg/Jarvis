"""
test_desktop.py
----------------
Il tool del desktop non esegue più codice scritto dal modello.

Fino al 2026-09-20 l'azione "task" faceva scrivere a Gemini del codice
Python e lo eseguiva con exec() dentro una "sandbox" che non isolava
niente: fra i nomi a disposizione c'erano getattr (da cui si risale a
qualunque builtin) e ctypes (da cui si chiama qualunque funzione di
Windows). Bastava che una pagina web, una schermata o un messaggio
letti dal modello contenessero un'istruzione.

Qui si prova che:
- nel modulo non c'è più né exec né sandbox né richiesta di codice;
- le azioni sono un elenco chiuso, e quello che non c'è viene rifiutato
  con una frase da dire, non provato;
- i percorsi escono dalle cartelle dell'utente non si toccano;
- stringhe malevole nei parametri non eseguono niente.

Uso:
    python test_desktop.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import actions.desktop as D
from core.console import assicura_utf8

assicura_utf8()

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


print("--- 1. niente più codice eseguito ---")
sorgente = Path(D.__file__).read_text(encoding="utf-8")
codice = "\n".join(r for r in sorgente.splitlines() if not r.lstrip().startswith("#"))
import re as _re  # noqa: E402

for vietato in ("exec(", "eval(", "_build_sandbox", "__builtins__"):
    check(f"«{vietato}» non c'è più nel modulo", vietato not in codice)
# compile() sì, ma solo quello delle espressioni regolari.
check("«compile(» solo per le regex", not _re.search(r"(?<!re\.)compile\(", codice))
check("non si chiede più codice al modello", not hasattr(D, "_ask_gemini_for_desktop_action")
      and "generate_content" not in codice)
check("non esiste più l'esecutore", not hasattr(D, "_execute_generated_code"))
check("l'elenco delle azioni è chiuso", isinstance(D.AZIONI, tuple) and len(D.AZIONI) == 11)


print("--- 2. quello che non è nell'elenco non si fa ---")
# Le "azioni" che un tempo sarebbero finite in exec: adesso sono frasi da
# rifiutare, e la risposta dice a V.O.I.D. cosa raccontare all'utente.
malevole = [
    "__import__('os').system('calc')",
    "getattr(__builtins__, 'eval')('1+1')",
    "().__class__.__base__.__subclasses__()",
    "import ctypes; ctypes.windll.user32.MessageBoxW(0,'x','y',0)",
    "cancella tutti i file del desktop",
    "apri una shell",
    "task",
]
for cattiva in malevole:
    for campo in ("action", "task"):
        risposta = D.desktop_control({campo: cattiva})
        check(f"«{cattiva[:34]}» in {campo}: rifiutata",
              risposta.startswith("Non so fare") and "eseguire codice" in risposta,
              "" if risposta.startswith("Non so fare") else f"({risposta[:60]})")
check("niente azione, niente frase: lo dice", D.desktop_control({}).startswith("Non so fare"))


print("--- 3. i percorsi restano nelle cartelle dell'utente ---")
fuori = ["C:\\Windows\\System32\\drivers\\etc\\hosts", "/etc/passwd",
         str(Path.home() / ".." / ".." / "Windows" / "win.ini"),
         "C:\\Windows\\web\\wallpaper\\Windows\\img0.jpg"]
for percorso in fuori:
    try:
        D.percorso_utente(percorso)
        check(f"«{percorso[:38]}»: fuori, rifiutato", False)
    except D.DesktopError as e:
        check(f"«{percorso[:38]}»: fuori, rifiutato", "fuori dalle tue cartelle" in str(e) or "non trovo" in str(e),
              f"({e})")
for cattivo in ("__import__('os').system('calc')", "", "   ", "a" * 500, "x\x00y"):
    try:
        D.percorso_utente(cattivo)
        check(f"percorso «{cattivo[:26]}»: rifiutato", False)
    except D.DesktopError:
        check(f"percorso «{cattivo[:26]}»: rifiutato", True)
casa = Path.home() / "Desktop"
if casa.exists():
    check("un percorso dentro il Desktop va bene", D.percorso_utente(casa) == casa.resolve())

for nome in ("..", ".", "../fuori", "C:\\Windows", "cartella/dentro", "nome\\altro", "", "x" * 80,
             "__import__('os')"):
    try:
        D.nome_cartella(nome)
        check(f"nome di cartella «{nome[:24]}»: rifiutato", False)
    except D.DesktopError:
        check(f"nome di cartella «{nome[:24]}»: rifiutato", True)
check("un nome normale passa", D.nome_cartella(" Compiti 2026 (vecchi) ") == "Compiti 2026 (vecchi)")


print("--- 4. le azioni vere, su un desktop finto ---")
finta = Path(tempfile.mkdtemp(prefix="void_test_desktop_"))
vero_desktop, vera_casa = D._get_desktop, Path.home
D._get_desktop = lambda: finta  # type: ignore[assignment]
Path.home = staticmethod(lambda: finta)  # type: ignore[assignment,method-assign]
try:
    (finta / "foto.png").write_bytes(b"x")
    (finta / "appunti.txt").write_text("ciao", encoding="utf-8")
    risposta = D.desktop_control({"action": "elenca"})
    check("elenca: dice cosa c'è", "foto.png" in risposta and "appunti.txt" in risposta, f"({risposta[:60]})")
    check("statistiche: due file", "Files   : 2" in D.desktop_control({"action": "statistiche"}))
    check("spazio: in GB", "GB liberi" in D.desktop_control({"action": "spazio"}))
    risposta = D.desktop_control({"action": "cerca", "nome": "appunt"})
    check("cerca: trova il file", "appunti.txt" in risposta, f"({risposta[:60]})")
    check("cerca con meno di due lettere: lo dice",
          D.desktop_control({"action": "cerca", "nome": "a"}).startswith("Non posso"))
    risposta = D.desktop_control({"action": "crea_cartella", "nome": "Prove"})
    check("crea_cartella: la fa", (finta / "Prove").is_dir() and "Creata" in risposta, f"({risposta})")
    check("crea_cartella con un nome cattivo: rifiutata",
          D.desktop_control({"action": "crea_cartella", "nome": "../fuori"}).startswith("Non posso"))
    risposta = D.desktop_control({"action": "copia", "path": str(finta / "appunti.txt"), "dove": str(finta / "Prove")})
    check("copia: dentro le cartelle dell'utente", (finta / "Prove" / "appunti.txt").exists(), f"({risposta})")
    check("copia dalla stessa origine due volte: non sovrascrive",
          D.desktop_control({"action": "copia", "path": str(finta / "appunti.txt"),
                             "dove": str(finta / "Prove")}).startswith("Non posso"))
    check("copia da fuori: rifiutata",
          D.desktop_control({"action": "copia", "path": "C:\\Windows\\win.ini",
                             "dove": str(finta)}).startswith("Non posso"))
    check("organizza con un modo inventato: rifiutato",
          D.desktop_control({"action": "organizza", "mode": "per_colore"}).startswith("Non posso"))
    risposta = D.desktop_control({"action": "organizza", "mode": "by_type"})
    check("organizza: i file finiscono nelle cartelle", (finta / "Images" / "foto.png").exists(), f"({risposta[:60]})")
    check("sfondo con un file che non è un'immagine: lo dice",
          "formato" in D.desktop_control({"action": "sfondo", "path": str(finta / "Documents" / "x.txt")})
          or D.desktop_control({"action": "sfondo", "path": str(finta / "Documents" / "x.txt")}).startswith("Non posso"))
    check("sfondo_url con un indirizzo che non è http: rifiutato",
          D.desktop_control({"action": "sfondo_url", "url": "file:///C:/Windows/win.ini"}).startswith("Non posso"))
    check("i vecchi nomi inglesi funzionano ancora", "Files" in D.desktop_control({"action": "stats"}))
    check("una frase riconosciuta diventa un'azione",
          "Files" in D.desktop_control({"action": "", "task": "quanti file ci sono sul desktop?"}))
finally:
    D._get_desktop = vero_desktop  # type: ignore[assignment]
    Path.home = vera_casa  # type: ignore[assignment,method-assign]
    shutil.rmtree(finta, ignore_errors=True)


print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
