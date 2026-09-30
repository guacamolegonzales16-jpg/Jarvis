"""
test_impostazioni_pc.py
-----------------------
Lo strumento `computer_settings` (actions/impostazioni_pc.py).

Qui si prova che:
- le frasi comuni si capiscono senza Gemini ("alza il volume", "chiudi
  Discord", "volume al 30", "blocca il pc"), e le altre vanno al modello;
  un modello che non risponde non fa niente;
- ogni azione di scorciatoia preme i suoi tasti, e i sinonimi di prima
  (fullscreen, reload, type, write, kill_app…) portano alla stessa;
- il volume sale e scende coi tasti multimediali, e volume_set scende a
  zero e risale di due in due;
- TUTTO quello che preme tasti o scrive passa dalla guardia: open_run
  (Win+R), type_text con dei comandi, press_key e le scorciatoie davanti a
  un terminale si fermano e chiedono un si'; prima type_text, press_key e
  open_run la saltavano;
- chiudere un'app passa da app_closer, riavviare e spegnere da shutdown.exe
  con 10 secondi, e il Wi-Fi che non si lascia toccare lo dice;
- main.py usa questo modulo.

Niente tasti veri: pyautogui, i tasti multimediali, i programmi e la
guardia sono finti o osservati.

Uso:
    python test_impostazioni_pc.py
"""

from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import actions.impostazioni_pc as I
import actions.input_sicuro as S
from core import conferma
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


premuti: list[tuple[str, ...]] = []
multimediali: list[tuple[int, int]] = []
comandi: list[list[str]] = []
scritti: list[str] = []
risposta_programma: list[subprocess.CompletedProcess[str]] = []


class Mani:
    def __bool__(self) -> bool:
        return True

    def hotkey(self, *t: str) -> None:
        premuti.append(t)

    def press(self, t: str) -> None:
        premuti.append((t,))

    def scroll(self, n: int) -> None:
        premuti.append(("scroll", str(n)))


I.pyautogui = Mani()  # type: ignore[assignment]
I.tasto_multimediale = lambda vk, volte=1: multimediali.append((vk, volte))  # type: ignore[assignment]
I.time = types.SimpleNamespace(sleep=lambda s: None)  # type: ignore[assignment]
I.programma = lambda c: (comandi.append(c), risposta_programma.pop(0) if risposta_programma
                         else subprocess.CompletedProcess(c, 0, "", ""))[1]  # type: ignore[assignment]
import core.tastiera as T  # noqa: E402

T.scrivi = scritti.append  # type: ignore[assignment]
chiesti_al_modello: list[str] = []
I.dal_modello = lambda d: (chiesti_al_modello.append(d), {"action": "zoom_in", "value": None})[1]  # type: ignore[assignment]
_DAVANTI = {"processo": "chrome.exe", "titolo": "Pagina — Google Chrome"}
S._processo_e_titolo = lambda: (_DAVANTI["processo"], _DAVANTI["titolo"])  # type: ignore[assignment]
conferma.REGISTRO = Path(__import__("tempfile").mkdtemp()) / "conferme.log"


def fai(**p: Any) -> str:
    return I.computer_settings(p)


def rifai() -> None:
    premuti.clear()
    multimediali.clear()
    comandi.clear()
    scritti.clear()
    chiesti_al_modello.clear()
    conferma.annulla()


print("--- 1. capire le frasi ---")
for frase, atteso in (("alza il volume", {"action": "volume_up", "value": None}),
                      ("Abbassa il volume per favore", {"action": "volume_down", "value": None}),
                      ("metti il volume al 30", {"action": "volume_set", "value": 30}),
                      ("chiudi Discord", {"action": "close_app", "value": "Discord"}),
                      ("esci da Spotify", {"action": "close_app", "value": "Spotify"}),
                      ("chiudi la scheda", {"action": "close_tab", "value": None}),
                      ("blocca il pc", {"action": "lock_screen", "value": None}),
                      ("attiva la modalità scura", {"action": "dark_mode", "value": None}),
                      ("schermo intero", {"action": "full_screen", "value": None})):
    check(f"«{frase}»", I.capisci(frase) == atteso, str(I.capisci(frase)))
check("una frase sconosciuta: None", I.capisci("fai una capriola") is None)
rifai()
p = I.risolvi_azione({"description": "ingrandisci il testo della pagina"})
check("la frase sconosciuta va al modello", chiesti_al_modello == ["ingrandisci il testo della pagina"]
      and p["action"] == "zoom_in", str(p))
rifai()
I.risolvi_azione({"description": "alza il volume"})
check("una frase nota non chiede niente a Gemini", chiesti_al_modello == [])
check("con l'azione gia' detta non si ricava niente", I.risolvi_azione({"action": "mute", "description": "x"})["action"] == "mute")


def guasto(d: str) -> dict[str, Any]:
    raise RuntimeError("Gemini giù")


I.dal_modello = guasto  # type: ignore[assignment]
r = fai(description="fai una capriola")
check("Gemini giù: non fa niente e lo dice", r == "Non ho capito che cosa fare sul computer." and not premuti, r)
I.dal_modello = lambda d: (chiesti_al_modello.append(d), {"action": "zoom_in", "value": None})[1]  # type: ignore[assignment]

print("--- 2. scorciatoie e sinonimi ---")
rifai()
for azione, tasti in (("full_screen", ("f11",)), ("fullscreen", ("f11",)), ("new_tab", ("ctrl", "t")),
                      ("reload", ("f5",)), ("show_desktop", ("win", "d")), ("snap_left", ("win", "left")),
                      ("undo", ("ctrl", "z")), ("screenshot", ("win", "shift", "s"))):
    premuti.clear()
    fai(action=azione)
    check(f"{azione} -> {'+'.join(tasti)}", premuti == [tasti], str(premuti))
check("un'azione sconosciuta", fai(action="balla") == "Non conosco l'azione «balla».")
check("le azioni in maiuscolo e con gli spazi", I.normalizza("Close App") == "close_app")

print("--- 3. il volume ---")
rifai()
fai(action="volume_up")
fai(action="volume_down")
fai(action="mute")
fai(action="unmute")
check("su, giù, muto (e unmute è lo stesso tasto)", multimediali == [(I.VK_VOLUME_UP, 5), (I.VK_VOLUME_DOWN, 5),
                                                                     (I.VK_VOLUME_MUTE, 1), (I.VK_VOLUME_MUTE, 1)], str(multimediali))
rifai()
r = fai(action="volume_set", value="31")
check("volume_set: a zero, poi su di due in due", multimediali == [(I.VK_VOLUME_DOWN, 50), (I.VK_VOLUME_UP, 15)]
      and r == "Volume al 30%.", f"{multimediali} {r}")
rifai()
fai(action="volume_set", value=150)
check("oltre 100: 100", multimediali[-1] == (I.VK_VOLUME_UP, 50))
check("un volume che non è un numero", fai(action="volume_set", value="alto").startswith("Non l'ho fatto"))
rifai()
fai(action="play_pause")
check("play/pausa col tasto multimediale", multimediali == [(I.VK_MEDIA_PLAY_PAUSE, 1)])

print("--- 4. la guardia ---")
rifai()
r = fai(action="open_run")
check("open_run (Win+R) chiede un sì e non preme niente", "NON L'HO FATTO" in r and not premuti, r[:80])
rifai()
r = fai(action="type_text", value="powershell -enc AAAA")
check("type_text con un comando: fermato", "NON L'HO FATTO" in r and not scritti, r[:80])
rifai()
r = fai(action="type", value="Ciao professore, a domani")
check("type_text normale: scritto", scritti == ["Ciao professore, a domani"] and not premuti, r)
rifai()
fai(action="type_text", value="ciao", press_enter=True)
check("  con Invio", scritti == ["ciao"] and premuti == [("enter",)])
_DAVANTI.update(processo="powershell.exe", titolo="Windows PowerShell")
for azione, extra in (("paste", {}), ("enter", {}), ("press_key", {"value": "enter"}), ("type_text", {"value": "dir"}),
                      ("reload_n", {"value": 2})):
    rifai()
    r = fai(action=azione, **extra)
    check(f"{azione} davanti a un terminale: fermato", "NON L'HO FATTO" in r and not premuti and not scritti, r[:70])
_DAVANTI.update(processo="chrome.exe", titolo="Pagina — Google Chrome")
rifai()
fai(action="press_key", value="Tab")
check("press_key normale", premuti == [("tab",)])

print("--- 5. il resto ---")
chiusi: list[tuple[str, bool]] = []
import actions.app_closer as AC  # noqa: E402

AC.chiudi_app = lambda nome, forza=False: (chiusi.append((nome, forza)), f"Ho chiuso {nome}.")[1]  # type: ignore[assignment]
AC.chiudi_finestra_in_primo_piano = lambda: (chiusi.append(("davanti", False)), "Ho chiuso la finestra.")[1]  # type: ignore[assignment]
check("close_app per nome", fai(action="close_app", value="Discord") == "Ho chiuso Discord." and chiusi[-1] == ("Discord", False))
fai(action="kill_app", value="Word", force=True)
check("  forzata solo se chiesto", chiusi[-1] == ("Word", True))
fai(action="close_app")
check("  senza nome: la finestra davanti", chiusi[-1] == ("davanti", False))
rifai()
r = fai(action="restart")
check("restart: shutdown /r fra 10 s", comandi == [["shutdown", "/r", "/t", "10"]] and "10 secondi" in r, r)
rifai()
fai(action="shutdown")
check("shutdown: /s", comandi == [["shutdown", "/s", "/t", "10"]])
risposta_programma.append(subprocess.CompletedProcess([], 1, "", "Accesso negato"))
check("un rifiuto di Windows si dice", "Accesso negato" in fai(action="restart"))
rifai()
risposta_programma.extend([
    subprocess.CompletedProcess([], 0, "Stato amministrativo  Stato  Tipo  Nome interfaccia\n"
                                "Abilitato  Connesso  Dedicato  Wi-Fi\nAbilitato  Connesso  Dedicato  Ethernet\n", ""),
    subprocess.CompletedProcess([], 1, "", "richiede elevazione")])
r = fai(action="toggle_wifi")
check("il Wi-Fi: prova a spegnerlo per nome", comandi[1] == ["netsh", "interface", "set", "interface", "name=Wi-Fi",
                                                         "admin=disabled"], str(comandi))
check("  e senza amministratore lo dice", "amministratore" in r, r)
rifai()
risposta_programma.append(subprocess.CompletedProcess([], 0, "Abilitato  Connesso  Dedicato  Ethernet\n", ""))
check("senza scheda Wi-Fi lo dice", fai(action="toggle_wifi") == "Non trovo una scheda Wi-Fi su questo computer.")
rifai()
fai(action="reload_n", value=3)
check("reload_n", premuti == [("f5",)] * 3)
fai(action="reload_n", value=500)
check("  con un tetto", len(premuti) == 3 + 20)
rifai()
fai(action="scroll_down", value=800)
check("scroll_down", premuti == [("scroll", "-800")])

print("--- 6. scrivere e premere Invio in una chat è mandare un messaggio ---")
from core import azioni_irreversibili as AI  # noqa: E402

AI._davanti = lambda: (77, "whatsapp.exe", "WhatsApp")  # type: ignore[assignment]
domanda = AI.trova("computer_settings", {"action": "type_text", "value": "arrivo tra poco", "press_enter": True})
check("type_text con Invio davanti a WhatsApp chiede un sì", domanda is not None and "WhatsApp" in domanda.domanda
      and domanda.chiave == "computer_settings:type_text", str(domanda))
check("  anche coi nomi di prima (write)", AI.trova("computer_settings", {"action": "write", "value": "x",
                                                                         "press_enter": "true"}) is not None)
check("senza Invio no", AI.trova("computer_settings", {"action": "type_text", "value": "arrivo"}) is None)
AI._davanti = lambda: (77, "notepad.exe", "Senza titolo - Blocco note")  # type: ignore[assignment]
check("con Invio ma fuori da una chat no", AI.trova("computer_settings", {"action": "type_text", "value": "x",
                                                                         "press_enter": True}) is None)

print("--- 7. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.impostazioni_pc", "from actions.impostazioni_pc" in sorgente
      and "actions.computer_settings" not in sorgente)
check("le azioni irreversibili capiscono con lo stesso modulo",
      "from actions.impostazioni_pc import risolvi_azione" in Path("core/azioni_irreversibili.py").read_text(encoding="utf-8"))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
