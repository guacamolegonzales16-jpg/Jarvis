"""
test_scrivania.py
-----------------
Lo strumento `desktop_control` (actions/scrivania.py): un elenco chiuso di
azioni, e nessun codice scritto dal modello.

Fino al 2026-09-20 un'azione di questo strumento faceva scrivere Python a
Gemini e lo eseguiva con exec() dentro una "sandbox" che non isolava niente
(getattr, ctypes). Bastava che una pagina, una schermata o un messaggio
letti dal modello contenessero un'istruzione.

Qui si prova che:
- nel modulo non ci sono exec, eval, compile (se non delle regex) ne'
  richieste di codice a Gemini;
- le azioni sono un elenco chiuso di undici, i nomi inglesi di prima e le
  frasi riconosciute ci portano, e il resto si rifiuta con una frase da
  dire, senza provarlo — stringhe malevole comprese;
- i percorsi fuori dalle cartelle personali, vuoti, lunghissimi o con un
  carattere nullo si rifiutano; i nomi di cartella con percorsi dentro pure;
- su un Desktop finto: elenca, statistiche, spazio, cerca, crea_cartella,
  copia (senza sovrascrivere), organizza (per tipo e per data), pulisci;
- lo sfondo: solo immagini delle cartelle personali, il webp convertito,
  quello da un indirizzo solo http/https e solo se e' davvero un'immagine,
  salvato in Immagini\\V.O.I.D. Sfondi; lo sfondo di Windows non si tocca;
- main.py usa questo modulo, con la dichiarazione di sempre.

Uso:
    python test_scrivania.py
"""

from __future__ import annotations

import ast
import io
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

import actions.apri_file as AF
import actions.gestione_file as G
import actions.scrivania as S
from core.console import assicura_utf8

assicura_utf8()

CASA = Path(tempfile.mkdtemp(prefix="void_test_scrivania_")).resolve()
DESKTOP, IMMAGINI, FUORI = CASA / "Desktop", CASA / "Pictures", CASA / "fuori"
for c in (DESKTOP, IMMAGINI, FUORI):
    c.mkdir()
AF.cartelle_personali = lambda: [DESKTOP, IMMAGINI]  # type: ignore[assignment]
S.cartella_nota = lambda nome: {"desktop": DESKTOP, "immagini": IMMAGINI, "casa": CASA}[nome]  # type: ignore[assignment]
G.cartella_nota = S.cartella_nota  # type: ignore[assignment]
sfondi_messi: list[Path] = []
S.imposta_sfondo_windows = lambda p: (sfondi_messi.append(p), True)[1]  # type: ignore[assignment]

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
    return S.desktop_control(p)


print("--- 1. niente codice eseguito ---")
codice = "\n".join(r for r in Path(S.__file__).read_text(encoding="utf-8").splitlines() if not r.lstrip().startswith("#"))
for vietato in ("exec(", "eval(", "__builtins__", "generate_content", "genera("):
    check(f"«{vietato}» non c'è nel modulo", vietato not in codice)
check("compile( solo per le regex", not re.search(r"(?<!re\.)compile\(", codice))
check("l'elenco delle azioni è chiuso, di undici", isinstance(S.AZIONI, tuple) and len(S.AZIONI) == 11)

print("--- 2. quello che non è nell'elenco non si fa ---")
for cattiva in ("__import__('os').system('calc')", "getattr(__builtins__, 'eval')('1+1')",
                "().__class__.__base__.__subclasses__()", "import ctypes; ctypes.windll.user32.MessageBoxW(0,'x','y',0)",
                "cancella tutti i file del desktop", "apri una shell", "task"):
    for campo in ("action", "task"):
        r = S.desktop_control({campo: cattiva})
        check(f"«{cattiva[:30]}» in {campo}: rifiutata", r.startswith("Non so fare") and "eseguire codice" in r, r[:60])
check("niente di niente: lo dice", fai().startswith("Non so fare"))
check("i nomi inglesi valgono", S.azione_da({"action": "stats"}) == "statistiche"
      and S.azione_da({"action": "new_folder"}) == "crea_cartella" and S.azione_da({"action": "wallpaper_url"}) == "sfondo_url")
check("un'azione inventata non diventa un'azione", S.azione_da({"action": "__import__('os')"}) == ""
      and S.azione_da({"action": "formatta_disco"}) == "")
check("una frase riconosciuta diventa un'azione", S.azione_da({"task": "quanti file ci sono sul desktop?"}) == "statistiche")

print("--- 3. percorsi e nomi ---")
(FUORI / "segreto.jpg").write_bytes(b"x")
for cattivo in (str(FUORI / "segreto.jpg"), "C:\\Windows\\win.ini", str(DESKTOP / ".." / "fuori" / "segreto.jpg"),
                "", "   ", "a" * 500, "x\x00y", "__import__('os').system('calc')"):
    try:
        S.percorso_utente(cattivo)
        check(f"percorso «{cattivo[:30]}»: rifiutato", False)
    except S.DesktopError as e:
        check(f"percorso «{cattivo[:30]}»: rifiutato", True, str(e)[:50])
check("un percorso sul Desktop va bene", S.percorso_utente(DESKTOP, deve_esistere=True) == DESKTOP)
for nome in ("..", ".", "../fuori", "C:\\Windows", "cartella/dentro", "nome\\altro", "", "x" * 80, "__import__('os')"):
    try:
        S.nome_cartella(nome)
        check(f"nome di cartella «{nome[:20]}»: rifiutato", False)
    except S.DesktopError:
        check(f"nome di cartella «{nome[:20]}»: rifiutato", True)
check("un nome normale passa", S.nome_cartella(" Compiti 2026 (vecchi) ") == "Compiti 2026 (vecchi)")

print("--- 4. i file del Desktop ---")
(DESKTOP / "foto.png").write_bytes(b"x")
(DESKTOP / "appunti.txt").write_text("ciao", encoding="utf-8")
(DESKTOP / "Chrome.lnk").write_bytes(b"x")
r = fai(action="elenca")
check("elenca", "foto.png" in r and "appunti.txt" in r, r[:60])
r = fai(action="statistiche")
check("statistiche: tre file", r.startswith("Sul Desktop ci sono 3 file e 0 cartelle"), r)
check("spazio", "liberi" in fai(action="spazio"))
check("cerca", "appunti.txt" in fai(action="cerca", nome="appunt"))
check("cerca con una lettera: no", fai(action="cerca", nome="a").startswith("Non posso"))
check("cerca fuori: no", fai(action="cerca", nome="segreto", dove=str(FUORI)).startswith("Non posso"))
r = fai(action="crea_cartella", nome="Prove")
check("crea_cartella", (DESKTOP / "Prove").is_dir() and "Ho creato" in r, r)
check("crea_cartella con un nome cattivo: no", fai(action="crea_cartella", nome="../fuori").startswith("Non posso"))
r = fai(action="copia", path=str(DESKTOP / "appunti.txt"), dove=str(DESKTOP / "Prove"))
check("copia", (DESKTOP / "Prove" / "appunti.txt").exists(), r)
check("copia di nuovo: non sovrascrive", fai(action="copia", path=str(DESKTOP / "appunti.txt"),
                                             dove=str(DESKTOP / "Prove")).startswith("Non posso"))
check("copia da fuori: no", fai(action="copia", path=str(FUORI / "segreto.jpg"), dove=str(DESKTOP)).startswith("Non posso"))
check("copia verso fuori: no", fai(action="copia", path=str(DESKTOP / "appunti.txt"), dove=str(FUORI)).startswith("Non posso")
      and not (FUORI / "appunti.txt").exists())
check("organizza con un modo inventato: no", fai(action="organizza", mode="per_colore").startswith("Non posso"))
r = fai(action="organizza", mode="by_type")
check("organizza per tipo", (DESKTOP / "Immagini" / "foto.png").exists() and (DESKTOP / "Documenti" / "appunti.txt").exists(), r)
check("  i collegamenti restano", (DESKTOP / "Chrome.lnk").exists())
(DESKTOP / "nuovo.txt").write_text("x", encoding="utf-8")
fai(action="organizza", mode="by_date")
check("organizza per data", any(p.name == "nuovo.txt" for p in DESKTOP.glob("20??-??/*")))
(DESKTOP / "sciolto.pdf").write_text("x", encoding="utf-8")
r = fai(action="pulisci")
archivi = list(DESKTOP.glob("Archivio del Desktop *"))
check("pulisci archivia i file sciolti", len(archivi) == 1 and (archivi[0] / "sciolto.pdf").exists(), r)
check("  e non i collegamenti", (DESKTOP / "Chrome.lnk").exists())
check("pulisci a vuoto", fai(action="pulisci").startswith("Sul Desktop non c'erano file"))

print("--- 5. lo sfondo ---")
Image.new("RGB", (8, 8), "red").save(DESKTOP / "rosso.png")
r = fai(action="sfondo", path=str(DESKTOP / "rosso.png"))
check("un png del Desktop", sfondi_messi == [DESKTOP / "rosso.png"] and "rosso.png" in r, r)
Image.new("RGB", (8, 8), "blue").save(DESKTOP / "blu.webp")
fai(action="sfondo", path=str(DESKTOP / "blu.webp"))
check("un webp si converte in Immagini\\V.O.I.D. Sfondi", sfondi_messi[-1] == IMMAGINI / "V.O.I.D. Sfondi" / "blu.jpg"
      and sfondi_messi[-1].exists())
check("un file che non è un'immagine", "formato" in fai(action="sfondo", path=str(DESKTOP / "Prove" / "appunti.txt")))
check("un'immagine fuori: no", fai(action="sfondo", path=str(FUORI / "segreto.jpg")).startswith("Non posso"))
scaricati: list[str] = []
risposte: list[Any] = []


def scarica_finto(url: str) -> tuple[bytes, str]:
    scaricati.append(url)
    r = risposte.pop(0)
    if isinstance(r, Exception):
        raise r
    return r


S.scarica = scarica_finto  # type: ignore[assignment]
buf = io.BytesIO()
Image.new("RGB", (8, 8), "green").save(buf, "PNG")
risposte.append((buf.getvalue(), "image/png"))
r = fai(action="sfondo_url", url="https://esempio.it/verde.png")
salvato = sfondi_messi[-1]
check("da un indirizzo: scaricato, salvato e messo", scaricati == ["https://esempio.it/verde.png"]
      and salvato.parent == IMMAGINI / "V.O.I.D. Sfondi" and salvato.exists() and "V.O.I.D. Sfondi" in r, r)
for vietato in ("file:///C:/Windows/win.ini", "javascript:alert(1)", "ftp://x/y.png", ""):
    check(f"indirizzo {vietato!r}: no", fai(action="sfondo_url", url=vietato).startswith("Non posso"))
check("  e niente scaricato", scaricati == ["https://esempio.it/verde.png"])
risposte.append((b"<html>non sono un'immagine</html>", "text/html"))
r = fai(action="sfondo_url", url="https://esempio.it/pagina")
check("una pagina che non è un'immagine: no", r.startswith("Non posso") and "text/html" in r, r)
risposte.append(OSError("rete giù"))
check("la rete giù: una frase", fai(action="sfondo_url", url="https://esempio.it/x.jpg").startswith("Non posso"))

print("--- 6. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.scrivania", "from actions.scrivania" in sorgente and "actions.desktop " not in sorgente)
dichiarazione = None
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value == "desktop_control":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione desktop_control c'e'", dichiarazione is not None)
if dichiarazione:
    check("con le stesse azioni del modulo", tuple(dichiarazione["parameters"]["properties"]["action"]["enum"]) == S.AZIONI)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
