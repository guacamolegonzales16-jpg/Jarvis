"""
test_comandi_pc.py
------------------
Lo strumento `computer_control` (actions/comandi_pc.py). La guardia sui
tasti e sul testo la prova test_input_sicuro.py; qui il resto.

Qui si prova che:
- scrivere passa da core/tastiera.scrivi; smart_type svuota il campo e
  incolla i testi lunghi, scrive quelli corti;
- click, double_click, right_click, move, drag, hotkey, press e scroll
  arrivano a pyautogui come devono (coordinate, tasti, verso);
- copy legge gli appunti, paste li scrive e incolla;
- la fotografia va sul Desktop, o in una cartella dell'utente, mai fuori;
- wait ha un tetto; focus_window cerca per titolo e dice com'e' andata,
  senza PowerShell;
- screen_find e screen_click convertono il riquadro 0-1000 di Gemini in
  coordinate del mouse, e "non si vede" non clicca niente;
- random_data fa dati finti italiani e password robuste; user_data prende
  il dato vero dalla memoria, e se non c'e' non ne inventa uno;
- main.py usa questo modulo, con le stesse azioni.

Niente tasti ne' clic veri: pyautogui, gli appunti, lo schermo, le
finestre, Gemini e la memoria sono finti.

Uso:
    python test_comandi_pc.py
"""

from __future__ import annotations

import ast
import json
import sys
import tempfile
import types
from pathlib import Path
from typing import Any

import actions.apri_file as AF
import actions.comandi_pc as C
from core.console import assicura_utf8

assicura_utf8()

_casa = Path(tempfile.mkdtemp(prefix="void_test_comandi_"))
DESKTOP, FUORI = _casa / "Desktop", _casa / "fuori"
for c in (DESKTOP, FUORI):
    c.mkdir()
AF.cartella_nota = lambda nome: DESKTOP  # type: ignore[assignment]
AF.cartelle_consentite = lambda: [DESKTOP]  # type: ignore[assignment]

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


class Mani:
    """pyautogui finto: registra, non tocca niente."""

    def __init__(self) -> None:
        self.fatto: list[tuple[Any, ...]] = []

    def __bool__(self) -> bool:
        return True

    def click(self, *a: Any, **k: Any) -> None:
        self.fatto.append(("click", a, k))

    def moveTo(self, *a: Any, **k: Any) -> None:  # noqa: N802 — nome di pyautogui
        self.fatto.append(("moveTo", a))

    def dragTo(self, *a: Any, **k: Any) -> None:  # noqa: N802
        self.fatto.append(("dragTo", a))

    def hotkey(self, *tasti: str) -> None:
        self.fatto.append(("hotkey", tasti))

    def press(self, tasto: str) -> None:
        self.fatto.append(("press", tasto))

    def scroll(self, n: int) -> None:
        self.fatto.append(("scroll", n))

    def hscroll(self, n: int) -> None:
        self.fatto.append(("hscroll", n))

    def size(self) -> tuple[int, int]:
        return (2560, 1440)


class Appunti:
    def __init__(self) -> None:
        self.dentro = ""

    def copy(self, t: str) -> None:
        self.dentro = t

    def paste(self) -> str:
        return self.dentro


mani, appunti, scritti = Mani(), Appunti(), []
C.pyautogui = mani  # type: ignore[assignment]
C.pyperclip = appunti  # type: ignore[assignment]
C.scrivi = scritti.append  # type: ignore[assignment]
C.time = types.SimpleNamespace(sleep=lambda s: None)  # type: ignore[assignment]
C.guardia = lambda azione, p: None  # type: ignore[assignment]  # la prova test_input_sicuro.py


def fai(**p: Any) -> str:
    return C.computer_control(p)


def rifai() -> None:
    mani.fatto.clear()
    scritti.clear()
    appunti.dentro = ""


print("--- 1. scrivere ---")
rifai()
r = fai(action="type", text="perché è così")
check("type passa da scrivi, accenti compresi", scritti == ["perché è così"] and mani.fatto == [], r)
rifai()
fai(action="smart_type", text="ciao")
check("smart_type corto: svuota e scrive", mani.fatto == [("hotkey", ("ctrl", "a")), ("press", "delete")]
      and scritti == ["ciao"], str(mani.fatto))
rifai()
lungo = "una frase abbastanza lunga da incollare"
fai(action="smart_type", text=lungo)
check("smart_type lungo: incolla", appunti.dentro == lungo and ("hotkey", ("ctrl", "v")) in mani.fatto and not scritti)
rifai()
fai(action="smart_type", text="ciao", clear_first=False)
check("smart_type senza svuotare", mani.fatto == [] and scritti == ["ciao"])

print("--- 2. mouse e tasti ---")
rifai()
fai(action="click", x="100", y=200)
fai(action="left_click")
fai(action="double_click", x=5, y=6)
fai(action="right_click", x=7, y=8)
check("i clic", mani.fatto == [("click", (100, 200), {"button": "left", "clicks": 1}),
                               ("click", (), {"button": "left", "clicks": 1}),
                               ("click", (5, 6), {"button": "left", "clicks": 2}),
                               ("click", (7, 8), {"button": "right", "clicks": 1})], str(mani.fatto))
check("una coordinata che non e' un numero", fai(action="click", x="qui", y=1).startswith("Non l'ho fatto"))
rifai()
fai(action="move", x=10, y=20)
fai(action="drag", x1=1, y1=2, x2=3, y2=4)
check("move e drag", mani.fatto == [("moveTo", (10, 20)), ("moveTo", (1, 2)), ("dragTo", (3, 4))], str(mani.fatto))
rifai()
fai(action="hotkey", keys="Ctrl + Shift + Esc")
fai(action="hotkey", keys=["alt", "tab"])
fai(action="press", key="Enter")
fai(action="press")
check("hotkey e press", mani.fatto == [("hotkey", ("ctrl", "shift", "esc")), ("hotkey", ("alt", "tab")),
                                       ("press", "enter"), ("press", "enter")], str(mani.fatto))
check("hotkey senza tasti", fai(action="hotkey", keys=" + ").startswith("Non l'ho fatto"))
rifai()
fai(action="scroll", direction="down", amount=5)
fai(action="scroll", direction="up")
fai(action="scroll", direction="right", amount=2)
fai(action="scroll", direction="left", amount=999)
check("scroll: verso, quantità, orizzontale, tetto", mani.fatto == [("scroll", -5), ("scroll", 3), ("hscroll", 2),
                                                                   ("hscroll", -50)], str(mani.fatto))

print("--- 3. appunti ---")
rifai()
appunti.dentro = "la lista della spesa"
check("copy legge gli appunti", fai(action="copy") == "Negli appunti c'è: la lista della spesa")
appunti.dentro = ""
check("appunti vuoti", fai(action="copy") == "Gli appunti sono vuoti.")
fai(action="paste", text="incollami")
check("paste scrive e incolla", appunti.dentro == "incollami" and ("hotkey", ("ctrl", "v")) in mani.fatto)

print("--- 4. la fotografia ---")
presi: list[str] = []


class _Mss:
    monitors = [{"tutti": 1}, {"principale": 1}]

    def __enter__(self) -> _Mss:
        return self

    def __exit__(self, *a: Any) -> None:
        pass

    def grab(self, m: dict[str, int]) -> Any:
        presi.append(next(iter(m)))
        return types.SimpleNamespace(rgb=b"\x00\x00\x00" * 4, size=(2, 2))


mss_finto = types.ModuleType("mss")
mss_finto.mss = _Mss  # type: ignore[attr-defined]
strumenti = types.ModuleType("mss.tools")
strumenti.to_png = lambda rgb, size, output: Path(output).write_bytes(b"png")  # type: ignore[attr-defined]
mss_finto.tools = strumenti  # type: ignore[attr-defined]
sys.modules["mss"], sys.modules["mss.tools"] = mss_finto, strumenti
r = fai(action="screenshot")
check("sul Desktop, lo schermo principale", (DESKTOP / "void_screenshot.png").exists() and presi == ["principale"], r)
fai(action="screenshot", path="cattura.jpg")
check("un nome relativo va sul Desktop, sempre .png", (DESKTOP / "cattura.png").exists())
r = fai(action="screenshot", path=str(FUORI / "x.png"))
check("fuori dalle cartelle no", r.startswith("Non l'ho fatto") and not (FUORI / "x.png").exists(), r)
r = fai(action="screenshot", path=str(DESKTOP / ".." / "fuori" / "y.png"))
check("neanche con ..", r.startswith("Non l'ho fatto") and not (FUORI / "y.png").exists(), r)

print("--- 5. aspettare e finestre ---")
dormite: list[float] = []
C.time = types.SimpleNamespace(sleep=dormite.append)  # type: ignore[assignment]
fai(action="wait", seconds=2.5)
fai(action="wait", seconds=500)
check("wait, con un tetto di 30 s", dormite == [2.5, 30.0], str(dormite))
C.time = types.SimpleNamespace(sleep=lambda s: None)  # type: ignore[assignment]
import core.finestre as F  # noqa: E402

finestre = [F.Finestra(11, "Documento1 - Word"), F.Finestra(22, "Città - Blocco note")]
davanti: list[int] = []
F.visibili = lambda: finestre  # type: ignore[assignment]
F.porta_davanti = lambda h: (davanti.append(h), h != 99)[1]  # type: ignore[assignment]
r = fai(action="focus_window", title="citta")
check("per titolo, senza maiuscole e accenti", davanti == [22] and "Blocco note" in r, r)
r = fai(action="focus_window", title="Excel")
check("una finestra che non c'e'", r.startswith("Non vedo nessuna finestra") and davanti == [22], r)
finestre.append(F.Finestra(99, "Ostinata"))
r = fai(action="focus_window", title="ostinata")
check("Windows che non la lascia venire davanti: lo dice", "non me l'ha lasciata" in r, r)
check("niente PowerShell ne' altri comandi: il titolo non diventa mai un comando",
      all("subprocess" not in Path(f).read_text(encoding="utf-8") for f in ("actions/comandi_pc.py", "core/finestre.py")))

print("--- 6. trovare sullo schermo ---")
import actions.cattura as CA  # noqa: E402

CA.schermo = lambda: (b"jpeg", "image/jpeg")  # type: ignore[assignment]
risposte: list[str] = []
domande: list[Any] = []
C.chiedi_a_gemini = lambda c: (domande.append(c), risposte.pop(0))[1]  # type: ignore[assignment]
risposte.append('```json\n{"box_2d": [100, 200, 300, 400]}\n```')
check("il centro del riquadro, sullo schermo 2560x1440", fai(action="screen_find", description="il tasto Invia") == "768,288")
check("  mandando la fotografia e la descrizione", "il tasto Invia" in str(domande[-1][1]))
rifai()
risposte.append('{"box_2d": [0, 0, 100, 100]}')
r = fai(action="screen_click", description="la X")
check("screen_click clicca il centro", mani.fatto == [("click", (128, 72), {})], str(mani.fatto))
rifai()
for vuota in ('{"box_2d": null}', "NOT_FOUND", '{"box_2d": [1, 2]}', "{rotto"):
    risposte.append(vuota)
    r = fai(action="screen_click", description="un fantasma")
    check(f"{vuota!r}: non clicca niente", mani.fatto == [] and r == "Non vedo «un fantasma» sullo schermo.", r)
risposte.append('{"box_2d": [-50, 900, 2000, 1200]}')
check("un riquadro fuori scala si tiene dentro lo schermo", fai(action="screen_find", description="x") == "2432,720")

print("--- 7. dati per i moduli ---")
check("un nome finto italiano", fai(action="random_data", type="first_name") in C.NOMI)
posta = fai(action="random_data", type="email")
check("una mail finta", "@" in posta and posta.split("@")[1] in C.DOMINI, posta)


def robusta(parola: str) -> bool:
    return (len(parola) == 14 and any(c.islower() for c in parola) and any(c.isupper() for c in parola)
            and any(c.isdigit() for c in parola) and any(c in "!@#$%&*" for c in parola))


password = fai(action="random_data", type="password")
# Duecento, non una: una password a caso senza simboli capita una volta su cinque.
check("le password sono sempre robuste", robusta(password) and all(robusta(C.dato_finto("password")) for _ in range(200)),
      password)
check("le password non si ripetono", len({C.dato_finto("password") for _ in range(20)}) == 20)
check("un telefono italiano", fai(action="random_data", type="phone").startswith("+39 3"))
check("un tipo sconosciuto", fai(action="random_data", type="codice_fiscale").startswith("prova_codice_fiscale_"))
import memory.memory_manager as MM  # noqa: E402

MM.load_memory = lambda: {"identity": {"Nome": {"value": "Alberto"}, "email": {"value": "a@b.it"}}}  # type: ignore[assignment]
check("user_data: il nome vero, anche scritto «Nome»", fai(action="user_data", field="name") == "Alberto")
check("user_data: la mail", fai(action="user_data", field="email") == "a@b.it")
r = fai(action="user_data", field="phone")
check("user_data che non c'e': non se ne inventa uno", r.startswith("Non conosco") and "random_data" in r, r)

print("--- 8. il resto ---")
check("senza azione", fai() == "Non mi hai detto che cosa fare.")
check("un'azione sconosciuta", fai(action="balla") == "Col computer non so fare «balla».")
C.pyautogui = None  # type: ignore[assignment]
check("senza pyautogui lo dice", fai(action="click").startswith("Non l'ho fatto: manca PyAutoGUI"))
check("ma i dati finti funzionano lo stesso", fai(action="random_data", type="city") in C.CITTA)
C.pyautogui = mani  # type: ignore[assignment]

print("--- 9. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.comandi_pc", "from actions.comandi_pc" in sorgente and "actions.computer_control" not in sorgente)
dichiarazione = None
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value == "computer_control":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione computer_control c'e'", dichiarazione is not None)
if dichiarazione:
    check("con le stesse azioni del modulo", set(dichiarazione["parameters"]["properties"]["action"]["enum"]) == set(C.AZIONI))
    check("e la frase sulla guardia resta", "solo la risposta dell'utente vale" in dichiarazione["description"])
json.dumps({})

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
