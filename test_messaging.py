"""
test_messaging.py
------------------
Verifica come V.O.I.D. apre le applicazioni di messaggistica.

Le due cose che contano:
  - se WhatsApp è già aperta la si porta avanti, non la si riapre;
  - non si digita mai nulla senza aver verificato dove finiranno i tasti,
    altrimenti il messaggio può arrivare nella finestra sbagliata.

Nessun messaggio viene inviato: tastiera e finestre sono simulate.

Uso:
    python test_messaging.py
"""

from __future__ import annotations

import sys
from typing import Any

try:
    # I messaggi di servizio hanno delle emoji: senza questo, mandare
    # l'uscita in un file basta a far cadere il test.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
except (AttributeError, ValueError):
    pass

import actions.send_message as S

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# ── finta tastiera ───────────────────────────────────────────────────────

class FintaTastiera:
    """Registra i tasti invece di premerli davvero."""

    def __init__(self) -> None:
        self.azioni: list[str] = []
        self.FAILSAFE = False
        self.PAUSE = 0

    def press(self, tasto: str, *a, **k) -> None:
        self.azioni.append(f"press:{tasto}")

    def hotkey(self, *tasti, **k) -> None:
        self.azioni.append("hotkey:" + "+".join(tasti))

    def write(self, testo: str, **k) -> None:
        self.azioni.append(f"write:{testo}")


def prepara(finestre: list[str], primo_piano: str = "",
            avvio_riesce: bool = True) -> tuple[FintaTastiera, list[str]]:
    """Sostituisce finestre e tastiera con delle simulazioni."""
    tast = FintaTastiera()
    aperture: list[str] = []
    stato = {"finestre": list(finestre), "primo_piano": primo_piano}

    S.pyautogui = tast                                    # type: ignore[assignment]
    S._PYAUTOGUI = True                                   # type: ignore[assignment]
    S._WIN32 = True                                       # type: ignore[assignment]
    S._finestre = lambda: [                               # type: ignore[assignment]
        (i + 1, t) for i, t in enumerate(stato["finestre"])
    ]
    S._in_primo_piano = lambda: stato["primo_piano"]      # type: ignore[assignment]

    def porta_avanti(hwnd: int) -> bool:
        titoli = stato["finestre"]
        if 1 <= hwnd <= len(titoli):
            stato["primo_piano"] = titoli[hwnd - 1]
            return True
        return False

    def apri(nome: str) -> bool:
        aperture.append(nome)
        if avvio_riesce:
            stato["finestre"].append(nome)
            stato["primo_piano"] = nome
        return avvio_riesce

    S._porta_avanti = porta_avanti                        # type: ignore[assignment]
    S._open_app = apri                                    # type: ignore[assignment]
    S.time.sleep = lambda s: None                         # type: ignore[assignment]
    S._paste_text = lambda t: tast.azioni.append(f"incolla:{t}")  # type: ignore[assignment]
    return tast, aperture


_ORIGINALI = {n: getattr(S, n) for n in
              ("pyautogui", "_PYAUTOGUI", "_WIN32", "_finestre",
               "_in_primo_piano", "_porta_avanti", "_open_app", "_paste_text")}


def ripristina() -> None:
    for n, v in _ORIGINALI.items():
        setattr(S, n, v)


# ── 1. riconoscere la finestra giusta ────────────────────────────────────

print("--- 1. quale finestra è quell'applicazione ---")
check("titolo identico", S._punteggio("WhatsApp", "WhatsApp") == 3)
check("maiuscole indifferenti", S._punteggio("whatsapp", "WhatsApp") == 3)
check("il canale di Discord vale", S._punteggio("#tavolo | Ciao - Discord", "Discord") == 2)
check("Spotify Free vale", S._punteggio("Spotify Free", "Spotify") == 2)
check("una scheda del browser vale meno",
      S._punteggio("WhatsApp Web - Opera", "WhatsApp") == 1)
check("un'altra applicazione non vale", S._punteggio("Roblox", "WhatsApp") == 0)
check("titolo vuoto non vale", S._punteggio("", "WhatsApp") == 0)

prepara(["Roblox", "WhatsApp Web - Google Chrome", "WhatsApp"])
scelta = S._cerca_finestra("WhatsApp")
check("l'applicazione batte la scheda del browser",
      scelta is not None and S._finestre()[scelta - 1][1] == "WhatsApp")

prepara(["Roblox", "WhatsApp Web - Google Chrome"])
check("senza applicazione ripiega sul browser",
      S._cerca_finestra("WhatsApp") is not None)

prepara(["Roblox", "Spotify Free"])
check("se non c'è, non c'è", S._cerca_finestra("Telegram") is None)


# ── 2. non riaprire ciò che è già aperto ─────────────────────────────────

print("--- 2. l'applicazione già aperta non si riapre ---")
tast, aperture = prepara(["Roblox", "WhatsApp"], primo_piano="Roblox")
esito = S._attiva_o_avvia("WhatsApp")
check("la riconosce come già aperta", esito == "attivata", repr(esito))
check("NON passa dal menu Start", aperture == [], str(aperture))
check("ora è lei in primo piano", S._in_primo_piano() == "WhatsApp")

tast, aperture = prepara(["Roblox"], primo_piano="Roblox")
esito = S._attiva_o_avvia("WhatsApp")
check("se è chiusa la avvia", esito == "avviata", repr(esito))
check("la avvia una volta sola", aperture == ["WhatsApp"], str(aperture))

tast, aperture = prepara(["Roblox"], primo_piano="Roblox", avvio_riesce=False)
check("se l'avvio fallisce lo dice", S._attiva_o_avvia("WhatsApp") == "")


# ── 3. non digitare nel posto sbagliato ──────────────────────────────────

print("--- 3. dove finiscono i tasti ---")
tast, aperture = prepara(["Roblox", "WhatsApp"], primo_piano="Roblox")
S._fuoco_giusto = _ORIGINALI.get("_fuoco_giusto", S._fuoco_giusto)
risposta = S._desktop_send("WhatsApp", "Mamma", "arrivo tra dieci minuti")
check("l'invio riesce", "sent to Mamma" in risposta, risposta)
check("ha cercato il destinatario",
      any(a == "incolla:Mamma" for a in tast.azioni), str(tast.azioni[:6]))
check("ha incollato il messaggio",
      "incolla:arrivo tra dieci minuti" in tast.azioni)
check("ha premuto invio dopo il messaggio",
      tast.azioni[-1] == "press:enter")
check("non ha riaperto nulla", aperture == [], str(aperture))

# Il caso che conta: la finestra non arriva in primo piano.
tast, aperture = prepara(["Roblox", "WhatsApp"], primo_piano="Roblox")
S._porta_avanti = lambda h: True          # type: ignore[assignment]
S._in_primo_piano = lambda: "Roblox"      # type: ignore[assignment]
risposta = S._desktop_send("WhatsApp", "Mamma", "segreto")
check("si ferma se il fuoco è altrove", "not in the foreground" in risposta,
      risposta)
check("e non digita NIENTE", tast.azioni == [], str(tast.azioni))
check("men che meno il messaggio",
      not any("segreto" in a for a in tast.azioni))

tast, aperture = prepara(["Roblox"], primo_piano="Roblox", avvio_riesce=False)
risposta = S._desktop_send("WhatsApp", "Mamma", "ciao")
check("se non si apre lo dice", "Could not open" in risposta, risposta)
check("e non digita niente", tast.azioni == [], str(tast.azioni))


# ── 4. l'instradamento delle piattaforme ─────────────────────────────────

print("--- 4. a quale applicazione va il messaggio ---")
usate: list[str] = []
_vero_desktop_send = S._desktop_send
_vero_browser = S._open_browser_url
S._desktop_send = lambda app, r, m: usate.append(app) or "sent"  # type: ignore[assignment]
# Il browser NON si apre davvero: qui si misura solo l'instradamento.
S._open_browser_url = lambda url: usate.append(f"browser:{url}") or True  # type: ignore[assignment]

# "signal" contiene "ig", "instagram" contiene "insta": le sigle non
# devono scattare dentro un'altra parola.
for detto, atteso in (("whatsapp", "WhatsApp"), ("WhatsApp", "WhatsApp"),
                      ("wp", "WhatsApp"), ("su whatsapp", "WhatsApp"),
                      ("telegram", "Telegram"), ("tg", "Telegram"),
                      ("signal", "Signal"), ("Signal", "Signal"),
                      ("discord", "Discord")):
    usate.clear()
    S._resolve_platform(detto)("Tizio", "ciao")
    check(f"«{detto}» → {atteso}", usate == [atteso], str(usate))

for detto in ("ig", "insta", "instagram"):
    usate.clear()
    S._resolve_platform(detto)("Tizio", "ciao")
    check(f"«{detto}» → Instagram",
          bool(usate) and usate[0].startswith("browser:https://www.instagram"),
          str(usate))

usate.clear()
S._resolve_platform("slack")("Tizio", "ciao")
check("un'app sconosciuta si prova comunque", usate == ["Slack"], str(usate))
S._desktop_send = _vero_desktop_send                  # type: ignore[assignment]
S._open_browser_url = _vero_browser                   # type: ignore[assignment]


# ── 5. i controlli prima di partire ──────────────────────────────────────

print("--- 5. cosa succede senza i dati ---")
ripristina()
inviati: list[Any] = []
S._resolve_platform = lambda p: (                    # type: ignore[assignment]
    lambda r, m: inviati.append((p, r, m)) or "sent"
)
check("senza destinatario non parte",
      "recipient" in S.send_message({"message_text": "ciao"}).lower())
check("senza testo non parte",
      "content" in S.send_message({"receiver": "Mamma"}).lower())
check("e non ha toccato la tastiera", inviati == [])
ripristina()


# ── 6. sulle finestre vere di questo computer ────────────────────────────

print("--- 6. sul computer vero ---")
vere = S._finestre()
check("legge le finestre aperte", len(vere) > 0, f"({len(vere)} finestre)")
check("hanno tutte un titolo", all(t.strip() for _, t in vere))
check("sa dire cosa ha in primo piano", isinstance(S._in_primo_piano(), str),
      repr(S._in_primo_piano()))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
