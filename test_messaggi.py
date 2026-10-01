"""
test_messaggi.py
----------------
Lo strumento `send_message` (actions/messaggi.py). Nessun messaggio parte:
finestre, tastiera, appunti, browser e orologio sono finti.

Le cose che contano:
- quale app: le sigle solo come parola intera ("ig" sta dentro "signal");
- un'app gia' aperta si porta davanti, non si riapre; chiusa si apre una
  volta e si aspetta la sua finestra, con un tetto;
- non si scrive niente se davanti non c'e' l'app giusta, e dopo la
  ricerca del nome si ricontrolla prima di scrivere il messaggio;
- Instagram e Messenger dal collegamento diretto alla chat, solo con un
  nome utente;
- gli appunti tornano com'erano.

Uso:
    python test_messaggi.py
"""

from __future__ import annotations

import ast
import sys
import types
from pathlib import Path
from typing import Any

import actions.messaggi as M
from core.console import assicura_utf8
from core.finestre import Finestra

assicura_utf8()


class Orologio:
    """Il tempo passa solo quando il modulo aspetta: un'attesa senza fine non blocca la prova."""

    def __init__(self) -> None:
        self.adesso = 0.0

    def monotonic(self) -> float:
        return self.adesso

    def sleep(self, s: float) -> None:
        self.adesso += s


class Mondo:
    def __init__(self, titoli: list[str], davanti: str = "", si_apre: bool = True, finestra_dopo: bool = True,
                 porta_davanti_riesce: bool = True) -> None:
        self.titoli = list(titoli)
        self.davanti = davanti
        self.si_apre = si_apre
        self.finestra_dopo = finestra_dopo
        self.porta_davanti_riesce = porta_davanti_riesce
        self.fatto: list[tuple[str, ...]] = []
        self.aperte: list[str] = []
        self.pagine: list[str] = []
        self.dopo_ricerca: str | None = None    # chi va davanti dopo l'Invio sul nome

    def visibili(self) -> list[Finestra]:
        return [Finestra(i + 1, t) for i, t in enumerate(self.titoli)]

    def porta_davanti(self, hwnd: int) -> bool:
        if not self.porta_davanti_riesce:
            return False
        self.davanti = self.titoli[hwnd - 1]
        return True

    def apri_app(self, nome: str) -> bool:
        self.aperte.append(nome)
        if self.si_apre and self.finestra_dopo:
            self.titoli.append(nome)
        return self.si_apre

    def apri_pagina(self, indirizzo: str) -> None:
        self.pagine.append(indirizzo)

    def hotkey(self, *tasti: str) -> None:
        self.fatto.append(("hotkey", "+".join(tasti)))

    def press(self, tasto: str) -> None:
        self.fatto.append(("press", tasto))
        if tasto == "enter" and self.dopo_ricerca is not None:
            self.davanti, self.dopo_ricerca = self.dopo_ricerca, None

    def incolla(self, testo: str) -> None:
        self.fatto.append(("incolla", testo))


def prepara(**come: Any) -> Mondo:
    mondo = Mondo(**come)
    M.time = Orologio()  # type: ignore[assignment]
    M.finestre.visibili = mondo.visibili  # type: ignore[assignment]
    M.finestre.porta_davanti = mondo.porta_davanti  # type: ignore[assignment]
    M.davanti = lambda: mondo.davanti  # type: ignore[assignment]
    M.apri_app = mondo.apri_app  # type: ignore[assignment]
    M.apri_pagina = mondo.apri_pagina  # type: ignore[assignment]
    M.pyautogui = mondo  # type: ignore[assignment]
    M.incolla = mondo.incolla  # type: ignore[assignment]
    return mondo


vera_incolla = M.incolla
ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


print("--- 1. quale app ---")
for detta, attesa in (("whatsapp", "whatsapp"), ("WhatsApp", "whatsapp"), ("wp", "whatsapp"), ("su whatsapp", "whatsapp"),
                      ("WhatsApp Web", "whatsapp"), ("telegram", "telegram"), ("tg", "telegram"), ("Signal", "signal"),
                      ("discord", "discord"), ("ig", "instagram"), ("insta", "instagram"), ("Instagram", "instagram"),
                      ("Facebook", "messenger"), ("fb", "messenger"), ("messenger", "messenger"), ("Slack", "slack"),
                      ("", "whatsapp"), ("Télégram", "telegram"), ("Whats App", "whatsapp"), ("Tiger", "tiger")):
    check(f"«{detta}» -> {attesa}", M.piattaforma(detta) == attesa, M.piattaforma(detta))

print("--- 2. quale finestra ---")
check("l'app stessa", M.somiglianza("WhatsApp", "WhatsApp") == 3)
check("senza maiuscole", M.somiglianza("whatsapp", "WhatsApp") == 3)
check("una sua finestra", M.somiglianza("#generale | Amici - Discord", "Discord") == 2)
check("una scheda del browser vale meno", M.somiglianza("WhatsApp Web - Google Chrome", "WhatsApp") == 1)
check("un'altra app no", M.somiglianza("Roblox", "WhatsApp") == 0 and M.somiglianza("", "WhatsApp") == 0)
prepara(titoli=["Roblox", "WhatsApp Web - Google Chrome", "WhatsApp"])
f = M.finestra_di("WhatsApp")
check("l'app batte la scheda del browser", f is not None and f.titolo == "WhatsApp")
prepara(titoli=["Telegram (2)", "Telegram"])
f = M.finestra_di("Telegram")
check("a parita' di somiglianza, l'app vera", f is not None and f.titolo == "Telegram")
prepara(titoli=["Chat 1 - Discord", "Chat 2 - Discord"])
f = M.finestra_di("Discord")
check("a parita', quella davanti", f is not None and f.titolo == "Chat 1 - Discord")
check("se non c'e', non c'e'", M.finestra_di("Signal") is None)

print("--- 3. app gia' aperta ---")
mondo = prepara(titoli=["Roblox", "WhatsApp"], davanti="Roblox")
r = M.send_message({"receiver": "Mamma", "message_text": "arrivo tra dieci minuti", "platform": "WhatsApp"})
check("mandato", r == "Messaggio mandato a Mamma su WhatsApp.", r)
check("non si riapre", mondo.aperte == [])
check("cerca il nome, apre la chat, scrive, invia", mondo.fatto == [
    ("hotkey", "ctrl+f"), ("hotkey", "ctrl+a"), ("incolla", "Mamma"), ("press", "enter"),
    ("incolla", "arrivo tra dieci minuti"), ("press", "enter")], str(mondo.fatto))

print("--- 4. app chiusa ---")
mondo = prepara(titoli=["Roblox"], davanti="Roblox")
r = M.send_message({"receiver": "Luca", "message_text": "ciao", "platform": "telegram"})
check("si apre una volta", mondo.aperte == ["Telegram"], str(mondo.aperte))
check("e il messaggio parte", r == "Messaggio mandato a Luca su Telegram." and ("incolla", "ciao") in mondo.fatto, r)
mondo = prepara(titoli=["Roblox"], davanti="Roblox", si_apre=False)
r = M.send_message({"receiver": "Luca", "message_text": "ciao", "platform": "signal"})
check("non si apre: lo dice e non scrive, senza aspettare", mondo.fatto == [] and "non ho scritto niente" in r
      and M.time.adesso < 1, r)  # type: ignore[attr-defined]
mondo = prepara(titoli=["Roblox"], davanti="Roblox", finestra_dopo=False)
r = M.send_message({"receiver": "Luca", "message_text": "ciao", "platform": "discord"})
check("si apre ma la finestra non arriva: aspetta col tetto, e non scrive", mondo.fatto == []
      and "non ho scritto niente" in r
      and M.ATTESA_FINESTRA_S <= M.time.adesso <= M.ATTESA_FINESTRA_S + 1, r)  # type: ignore[attr-defined]

print("--- 5. mai nella finestra sbagliata ---")
mondo = prepara(titoli=["Roblox", "WhatsApp"], davanti="Roblox", porta_davanti_riesce=False)
r = M.send_message({"receiver": "Mamma", "message_text": "segreto", "platform": "WhatsApp"})
check("non arriva davanti: niente tasti", mondo.fatto == [] and "non ho scritto niente" in r, r)
mondo = prepara(titoli=["Roblox", "WhatsApp"], davanti="Roblox")
mondo.porta_davanti = lambda hwnd: True  # type: ignore[method-assign]
M.finestre.porta_davanti = mondo.porta_davanti  # type: ignore[assignment]
r = M.send_message({"receiver": "Mamma", "message_text": "segreto", "platform": "WhatsApp"})
check("dice di si' ma davanti c'e' altro: niente tasti", mondo.fatto == [] and "non ho scritto niente" in r, r)
mondo = prepara(titoli=["Roblox", "WhatsApp"], davanti="Roblox")
mondo.dopo_ricerca = "Roblox"
r = M.send_message({"receiver": "Mamma", "message_text": "segreto", "platform": "WhatsApp"})
check("persa dopo la ricerca: il messaggio non si scrive", ("incolla", "segreto") not in mondo.fatto
      and "il messaggio non l'ho scritto" in r, r)
mondo = prepara(titoli=["Slack"], davanti="Slack")
r = M.send_message({"receiver": "Team", "message_text": "fatto", "platform": "Slack"})
check("un'app sconosciuta si prova col suo nome", r == "Messaggio mandato a Team su Slack.", r)

print("--- 6. Instagram e Messenger ---")
mondo = prepara(titoli=[], davanti="Roblox")
mondo.apri_pagina = lambda i: (mondo.pagine.append(i), setattr(mondo, "davanti", "Instagram • Chat - Opera"))  # type: ignore[method-assign]
M.apri_pagina = mondo.apri_pagina  # type: ignore[assignment]
r = M.send_message({"receiver": "@marco.rossi_", "message_text": "ci vediamo", "platform": "ig"})
check("con il nome utente: la chat diretta", mondo.pagine == ["https://ig.me/m/marco.rossi_"], str(mondo.pagine))
check("e il messaggio", mondo.fatto == [("incolla", "ci vediamo"), ("press", "enter")]
      and r == "Messaggio mandato a marco.rossi_ su Instagram.", r)
mondo = prepara(titoli=[], davanti="Roblox")
r = M.send_message({"receiver": "Marco Rossi", "message_text": "ciao", "platform": "instagram"})
check("con un nome con gli spazi: chiede il nome utente", mondo.pagine == [] and mondo.fatto == []
      and "nome utente" in r, r)
mondo = prepara(titoli=[], davanti="Roblox")
r = M.send_message({"receiver": "marco", "message_text": "ciao", "platform": "instagram"})
check("la pagina non arriva davanti: niente tasti", mondo.pagine == ["https://ig.me/m/marco"] and mondo.fatto == []
      and "non ho scritto niente" in r, r)
mondo = prepara(titoli=[], davanti="Roblox")
mondo.apri_pagina = lambda i: (mondo.pagine.append(i), setattr(mondo, "davanti", "Messenger"))  # type: ignore[method-assign]
M.apri_pagina = mondo.apri_pagina  # type: ignore[assignment]
r = M.send_message({"receiver": "giulia.b", "message_text": "ok", "platform": "Facebook"})
check("Messenger dal suo collegamento", mondo.pagine == ["https://m.me/giulia.b"] and "su Messenger" in r, r)

print("--- 7. lo strumento ---")
mondo = prepara(titoli=["WhatsApp"], davanti="WhatsApp")
check("senza destinatario", M.send_message({"message_text": "ciao"}) == "Non mi hai detto a chi scrivere.")
check("senza testo", M.send_message({"receiver": "Mamma", "message_text": "  "}) == "Non mi hai detto cosa scrivere.")
check("e niente tasti", mondo.fatto == [])
check("senza app: WhatsApp", M.send_message({"receiver": "Mamma", "message_text": "ciao"}).endswith("su WhatsApp."))


def rotto(*_a: Any) -> None:
    raise RuntimeError("appunti occupati")


mondo = prepara(titoli=["WhatsApp"], davanti="WhatsApp")
M.incolla = rotto  # type: ignore[assignment]
r = M.send_message({"receiver": "Mamma", "message_text": "ciao", "platform": "WhatsApp"})
check("un guasto diventa una frase", r == "Non sono riuscito a mandare il messaggio: RuntimeError: appunti occupati", r)
registro: list[str] = []
mondo = prepara(titoli=["WhatsApp"], davanti="WhatsApp")
M.send_message({"receiver": "Mamma", "message_text": "ciao"}, player=types.SimpleNamespace(write_log=registro.append))
check("nel registro dell'HUD: chi e com'e' finita, non il testo", registro == [
    "[Messaggio] whatsapp → Mamma", "[Messaggio] Messaggio mandato a Mamma su WhatsApp."], str(registro))

print("--- 8. gli appunti tornano com'erano ---")
appunti = ["la lista della spesa"]
sys.modules["pyperclip"] = types.SimpleNamespace(paste=lambda: appunti[0],  # type: ignore[assignment]
                                                 copy=lambda t: appunti.__setitem__(0, t))
incollati: list[str] = []
mondo = prepara(titoli=[])
mondo.hotkey = lambda *t: incollati.append(appunti[0])  # type: ignore[method-assign]
vera_incolla("messaggio")
check("si incolla il messaggio", incollati == ["messaggio"])
check("e poi gli appunti di prima", appunti == ["la lista della spesa"])

print("--- 9. main.py ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
check("usa actions.messaggi", "from actions.messaggi" in sorgente and "actions.send_message" not in sorgente)
check("e lo chiama cosi'", '"send_message": lambda a: send_message(a, player=ui)' in sorgente)
check("il vecchio file non c'e' piu'", not Path("actions/send_message.py").exists())
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi and "parameters" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value == "send_message":
                d = ast.literal_eval(nodo)
                check("stessi parametri", set(d["parameters"]["properties"]) == {"receiver", "message_text", "platform"})

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
