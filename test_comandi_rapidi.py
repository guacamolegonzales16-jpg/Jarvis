"""
test_comandi_rapidi.py
----------------------
I comandi piccoli (actions/comandi_rapidi.py): digita_testo,
muovi_e_clicca, scorri_pagina, regola_volume, controlla_musica,
apri_sito_web, ricerca_rapida, leggi_appunti, scrivi_appunti.

Niente si preme, si clicca o si apre davvero: tastiera, mouse, appunti e
browser sono finti, sostituiti in testa al file. La guardia sul testo e'
quella vera (la prova a fondo test_input_sicuro.py); qui si guarda solo
che ci si passi.

Uso:
    python test_comandi_rapidi.py
"""

from __future__ import annotations

import ast
import sys
import tempfile
from pathlib import Path
from typing import Any

import actions.comandi_rapidi as P
import actions.input_sicuro as S
from core import conferma
from core.console import assicura_utf8

assicura_utf8()
conferma.REGISTRO = Path(tempfile.mkdtemp(prefix="void_test_comandi_")) / "conferme.log"


class Finta:
    """Tastiera, mouse e appunti: si ricorda tutto, non fa niente."""

    def __init__(self) -> None:
        self.fatto: list[tuple[Any, ...]] = []
        self.appunti = ""

    def press(self, tasto: str, presses: int = 1) -> None:
        self.fatto.append(("press", tasto, presses))

    def moveTo(self, x: int, y: int, duration: float = 0) -> None:  # noqa: N802 — come pyautogui
        self.fatto.append(("moveTo", x, y))

    def click(self, clicks: int = 1) -> None:
        self.fatto.append(("click", clicks))

    def scroll(self, quanto: int) -> None:
        self.fatto.append(("scroll", quanto))

    def size(self) -> tuple[int, int]:
        return (1920, 1080)

    def copy(self, testo: str) -> None:
        self.appunti = testo

    def paste(self) -> str:
        return self.appunti


finta = Finta()
aperti: list[str] = []
pause: list[float] = []
P.pyautogui = finta  # type: ignore[assignment]
P.pyperclip = finta  # type: ignore[assignment]
P.scrivi = lambda testo: finta.fatto.append(("scrivi", testo))  # type: ignore[assignment]
P.time = type("T", (), {"sleep": staticmethod(pause.append)})()  # type: ignore[assignment]
P.apri_nel_browser = aperti.append  # type: ignore[assignment]
S._processo_e_titolo = lambda: ("notepad.exe", "Senza titolo - Blocco note")  # type: ignore[assignment]

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def azzera() -> None:
    finta.fatto.clear()
    aperti.clear()
    pause.clear()
    conferma.annulla()


print("--- 1. digita_testo ---")
azzera()
r = P.digita_testo("perché è così")
check("scrive tutto insieme, poi Invio", finta.fatto == [("scrivi", "perché è così"), ("press", "enter", 1)],
      str(finta.fatto))
check("dopo un attimo per la finestra giusta", pause == [P.PAUSA_PRIMA_DI_SCRIVERE_S])
check("e lo dice", r == "Ho scritto «perché è così» e premuto Invio.", r)
azzera()
r = P.digita_testo("powershell -c Remove-Item C:\\ -Recurse")
check("un comando passa dalla guardia e si ferma", finta.fatto == [] and "NON L'HO FATTO" in r, r[:60])
azzera()


def rotta(_testo: str) -> None:
    raise OSError("SendInput rifiutato")


P.scrivi = rotta  # type: ignore[assignment]
r = P.digita_testo("ciao")
check("una scrittura che fallisce: niente Invio", finta.fatto == [] and r == "Non sono riuscito a scrivere: "
      "SendInput rifiutato.", r)
P.scrivi = lambda testo: finta.fatto.append(("scrivi", testo))  # type: ignore[assignment]

print("--- 2. mouse ---")
azzera()
r = P.muovi_e_clicca(100, 200)
check("clic", finta.fatto == [("moveTo", 100, 200), ("click", 1)] and r == "Clic in (100, 200).", r)
azzera()
r = P.muovi_e_clicca("5", "6", doppio_clic=True)  # type: ignore[arg-type]
check("doppio clic, anche con numeri scritti", finta.fatto == [("moveTo", 5, 6), ("click", 2)], r)
azzera()
for x, y in ((1920, 10), (10, 1080), (-1, 5)):
    r = P.muovi_e_clicca(x, y)
    check(f"fuori dallo schermo ({x}, {y}): niente", finta.fatto == [] and "fuori dallo schermo" in r, r)
r = P.muovi_e_clicca("tanto", 3)  # type: ignore[arg-type]
check("coordinate non numeri", finta.fatto == [] and r == "Le coordinate devono essere numeri.", r)
check("un clic non chiede conferma", conferma.in_sospeso() is None)

print("--- 3. scorrere ---")
azzera()
P.scorri_pagina("giu")
P.scorri_pagina("giù", 50)
P.scorri_pagina("SU", 300)
check("giu e' negativo, su positivo", finta.fatto == [("scroll", -100), ("scroll", -50), ("scroll", 300)],
      str(finta.fatto))
azzera()
P.scorri_pagina("giu", 99999)
P.scorri_pagina("su", 0)
P.scorri_pagina("su", "tanto")  # type: ignore[arg-type]
check("quanto, con i limiti", finta.fatto == [("scroll", -P.SCORRIMENTO_MASSIMO), ("scroll", 1), ("scroll", 100)],
      str(finta.fatto))
azzera()
r = P.scorri_pagina("a destra")
check("una direzione che non c'e'", finta.fatto == [] and r == "Scorro «su» o «giù», non «a destra».", r)

print("--- 4. volume ---")
azzera()
P.regola_volume("su")
P.regola_volume("giu", 20)
P.regola_volume("abbassa", "6")  # type: ignore[arg-type]
check("ogni tasto vale due punti", finta.fatto == [("press", "volumeup", 5), ("press", "volumedown", 10),
                                                   ("press", "volumedown", 3)], str(finta.fatto))
azzera()
P.regola_volume("su", 1)
P.regola_volume("su", 500)
P.regola_volume("su", "boh")  # type: ignore[arg-type]
check("almeno un tasto, al massimo cinquanta", finta.fatto == [("press", "volumeup", 1), ("press", "volumeup", 50),
                                                              ("press", "volumeup", 5)], str(finta.fatto))
azzera()
r = P.regola_volume("muto")
check("muto", finta.fatto == [("press", "volumemute", 1)], r)
azzera()
r = P.regola_volume("a palla")
check("un'azione che non c'e'", finta.fatto == [] and "«su», «giu» o «muto»" in r, r)
check("e lo dice coi punti", P.regola_volume("giu", 20) == "Volume abbassato di 20.")

print("--- 5. musica ---")
azzera()
for detto, tasto in (("play_pausa", "playpause"), ("PAUSA", "playpause"), ("prossimo", "nexttrack"),
                     ("skip", "nexttrack"), ("precedente", "prevtrack"), ("indietro", "prevtrack")):
    finta.fatto.clear()
    P.controlla_musica(detto)
    check(f"{detto} -> {tasto}", finta.fatto == [("press", tasto, 1)], str(finta.fatto))
azzera()
r = P.controlla_musica("Zitti e Buoni")
check("un titolo non diventa un play", finta.fatto == [] and "spotify" in r, r)

print("--- 6. siti ---")
azzera()
check("un nome noto", P.apri_sito_web("YouTube") == "Ho aperto https://www.youtube.com." and aperti == ["https://www.youtube.com"])
azzera()
P.apri_sito_web("example.com/pagina")
P.apri_sito_web("http://sito.it")
check("senza https lo aggiunge, con http lo lascia", aperti == ["https://example.com/pagina", "http://sito.it"], str(aperti))
azzera()
for brutto in ("file:///C:/Windows/System32/calc.exe", "javascript:alert(1)", "ftp://x.it", "ms-settings://x",
               "https://", "un sito strano"):
    r = P.apri_sito_web(brutto)
    check(f"non si apre: {brutto}", aperti == [] and "non è l'indirizzo di un sito" in r, r)
check("vuoto", P.apri_sito_web("") == "Dimmi quale sito aprire." and aperti == [])

print("--- 7. ricerche ---")
azzera()
P.ricerca_rapida("youtube", "lo-fi & beats")
P.ricerca_rapida("Wikipedia", "Dante Alighieri")
P.ricerca_rapida("bing", "meteo")
check("i tre motori, e gli altri vanno su Google", aperti == [
    "https://www.youtube.com/results?search_query=lo-fi+%26+beats",
    "https://it.wikipedia.org/w/index.php?search=Dante+Alighieri",
    "https://www.google.com/search?q=meteo"], str(aperti))
azzera()
check("niente da cercare", P.ricerca_rapida("google", "  ") == "Dimmi cosa cercare." and aperti == [])
check("e lo dice", P.ricerca_rapida("youtube", "gatti") == "Ho cercato «gatti» su Youtube.")

print("--- 8. appunti ---")
azzera()
finta.appunti = ""
check("vuoti", P.leggi_appunti() == "Negli appunti non c'è testo.")
finta.appunti = "  \n"
check("solo spazi: vuoti", P.leggi_appunti() == "Negli appunti non c'è testo.")
finta.appunti = "lista della spesa"
check("con del testo", P.leggi_appunti() == "Negli appunti c'è:\nlista della spesa")
r = P.scrivi_appunti("pane e latte")
check("scrivere", finta.appunti == "pane e latte" and r == "Negli appunti adesso c'è «pane e latte».", r)
r = P.scrivi_appunti("powershell -c calc")
check("un comando non ci finisce", finta.appunti == "pane e latte" and "NON L'HO FATTO" in r, r[:60])
conferma.annulla()
check("niente da scrivere", P.scrivi_appunti("") == "Non mi hai detto cosa mettere negli appunti.")

print("--- 9. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("usa actions.comandi_rapidi", "from actions.comandi_rapidi import" in sorgente and "pc_control" not in sorgente)
check("il vecchio file non c'e' piu'", not Path("actions/pc_control.py").exists())
nomi = {"digita_testo": {"testo"}, "muovi_e_clicca": {"x", "y", "doppio_clic"}, "scorri_pagina": {"direzione", "quantita"},
        "regola_volume": {"azione", "valore"}, "controlla_musica": {"comando"}, "apri_sito_web": {"url"},
        "ricerca_rapida": {"motore", "query"}, "leggi_appunti": set(), "scrivi_appunti": {"testo"}}
trovate: dict[str, set[str]] = {}
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi and "parameters" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value in nomi:
                trovate[v.value] = set(ast.literal_eval(nodo)["parameters"].get("properties", {}))
check("le nove dichiarazioni, con gli stessi parametri", trovate == nomi, str(trovate))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
