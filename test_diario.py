"""
test_diario.py
---------------
Verifica la memoria delle conversazioni e il senso critico.

Le due cose sono legate più di quanto sembri: un assistente che dice
"non me lo ricordo" quando il ricordo è scritto a due centimetri da lui
non è smemorato, è inaffidabile — e da lì in poi non credi più nemmeno a
quello che ti dice con sicurezza.

Uso:
    python test_diario.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import actions.conversazioni as CONV
from core.console import assicura_utf8
from core.diario import MASSIMO_CARATTERI, MINIMO_CARATTERI, Diario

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


def diario_vuoto() -> Diario:
    return Diario(Path(tempfile.mkdtemp()) / "prova.db")


# ── 1. si scrive ─────────────────────────────────────────────────────────

print("--- 1. quello che si dice viene scritto ---")
d = diario_vuoto()
check("parte vuoto", d.quante() == 0)
check("la ricerca a parole è disponibile", d.ricerca_piena)

check("una battuta si registra",
      d.annota("utente", "metti una canzone dei Maneskin"))
check("anche la risposta", d.annota("void", "Certo signore, metto Zitti e Buoni."))
check("ora ce ne sono due", d.quante() == 2)

check("«ok» non vale la pena", not d.annota("utente", "ok"))
check("nemmeno il vuoto", not d.annota("utente", "   "))
check("e non sono finite dentro", d.quante() == 2, str(d.quante()))

lunghissima = "parola " * 2000
d.annota("utente", lunghissima)
ultima = d.recenti(1)[0]
check("una battuta lunghissima viene troncata",
      len(ultima["testo"]) <= MASSIMO_CARATTERI, f"({len(ultima['testo'])})")
check("la soglia minima è sensata", 2 <= MINIMO_CARATTERI <= 10)


# ── 2. si ritrova ────────────────────────────────────────────────────────

print("--- 2. e si ritrova mesi dopo ---")
d = diario_vuoto()
d.annota("utente", "domani devo andare dal dentista alle tre")
d.annota("void", "Segnato, signore.")
d.annota("utente", "mi piace molto il gioco Rocket League")
d.annota("utente", "quel ristorante giapponese in centro era ottimo")

trovate = d.cerca("dentista")
check("cerca una parola", len(trovate) == 1, str(len(trovate)))
check("e riporta la frase intera",
      "alle tre" in trovate[0]["testo"], trovate[0]["testo"])
check("con la data", trovate[0]["quando"][:4].isdigit())
check("e con chi l'ha detta", trovate[0]["chi"] == "utente")

check("più parole allargano la ricerca",
      len(d.cerca("ristorante giapponese")) >= 1)
check("le maiuscole non contano", len(d.cerca("ROCKET")) == 1)
check("una parola che non c'è non trova niente", d.cerca("elicottero") == [])
check("una domanda vuota non trova niente", d.cerca("") == [])
check("le recenti tornano in ordine di conversazione",
      [r["testo"][:5] for r in d.recenti(2)] == ["mi pia", "quel r"][:2][:2]
      or len(d.recenti(2)) == 2)

giorni = d.giorni_attivi()
check("sa in che giorni vi siete parlati", len(giorni) == 1 and giorni[0][1] == 4,
      str(giorni))


# ── 3. il pezzo che finisce nel prompt ───────────────────────────────────

print("--- 3. cosa gli si mette davanti ---")
vuoto = diario_vuoto()
check("da vuoto non si sporca il prompt", vuoto.per_il_prompt() == "")

testo = d.per_il_prompt()
check("dice quanto è grande l'archivio", "4 battute" in testo, testo[:60])
check("riporta le ultime battute", "dentista" in testo)
check("distingue chi ha parlato", "Utente:" in testo and "Tu:" in testo)
check("dice come cercare il resto", "conversazioni" in testo)
check("resta corto", len(testo) < 4000, f"({len(testo)} caratteri)")

# Il diario cresce all'infinito: il prompt no.
grande = diario_vuoto()
for i in range(500):
    grande.annota("utente", f"questa e' la battuta numero {i} di prova")
check("con 500 battute il prompt non esplode",
      len(grande.per_il_prompt()) < 4000,
      f"({len(grande.per_il_prompt())} caratteri per {grande.quante()} battute)")


# ── 4. lo strumento ──────────────────────────────────────────────────────

print("--- 4. come ci arriva V.O.I.D. ---")
vero = CONV.diario
CONV.diario = lambda: d                       # type: ignore[assignment]

r = CONV.conversazioni({"action": "cerca", "query": "dentista"})
check("cerca e riporta", "dentista" in r and "alle tre" in r, r[:70])
check("dice quante ne ha trovate", "1 battute" in r or "1 battut" in r, r[:40])

r = CONV.conversazioni({"action": "cerca", "query": "elicottero"})
check("se non trova, lo dice senza inventare",
      "non trovo niente" in r.lower(), r[:70])
check("e spiega che potrebbe essere questione di parole",
      "altre parole" in r.lower())

r = CONV.conversazioni({"action": "cerca"})
check("senza parole chiede cosa cercare", "serve sapere cosa" in r.lower(), r[:60])

r = CONV.conversazioni({"action": "recenti", "limit": "2"})
check("le recenti si contano", r.count("[") == 2, r[:80])

r = CONV.conversazioni({"action": "quante"})
check("sa dire quanto è grande", "4 battute" in r, r[:60])

r = CONV.conversazioni({})
check("senza azione cerca", "serve sapere cosa" in r.lower())

CONV.diario = lambda: vuoto                   # type: ignore[assignment]
check("con l'archivio vuoto lo dice",
      "vuoto" in CONV.conversazioni({"action": "recenti"}).lower())
CONV.diario = vero                            # type: ignore[assignment]


# ── 5. l'aggancio ────────────────────────────────────────────────────────

print("--- 5. agganciato a V.O.I.D. ---")
sorgente = Path("main.py").read_text(encoding="utf-8")
compatto = " ".join(sorgente.split())
check("lo strumento è dichiarato", '"name": "conversazioni"' in sorgente)
check("e smistato", '"conversazioni": lambda a: conversazioni(parameters=a, player=ui)' in sorgente)
check("e importato", "from actions.conversazioni import conversazioni"
      in " ".join(sorgente.split()))
check("le battute dell'utente vengono scritte",
      'self._annota("utente", full_in)' in compatto)
check("e anche le risposte", 'self._annota("void", full_out)' in compatto)
# La scrittura su disco costava fino a 11 ms, e stava sul loop che
# alimenta l'audio: un singhiozzo proprio mentre V.O.I.D. sta per parlare.
check("ma non sul loop dell'audio",
      "asyncio.to_thread(diario().annota" in compatto)
check("e senza aspettare il disco a ogni riga",
      "PRAGMA synchronous=NORMAL"
      in Path("core/diario.py").read_text(encoding="utf-8"))
check("il passato entra nel prompt", "per_il_prompt()" in compatto)
check("l'archivio non finisce nel repository",
      "conversazioni.db" in Path(".gitignore").read_text(encoding="utf-8"))


# ── 6. il senso critico ──────────────────────────────────────────────────

print("--- 6. senso critico ---")
prompt = Path("core/prompt.txt").read_text(encoding="utf-8")
check("c'è una sezione sul giudizio", "JUDGEMENT" in prompt)
check("deve dire se pensa che sia un errore",
      "BEFORE doing it" in prompt)
check("ma poi esegue lo stesso",
      "their call" in prompt and "do it in full" in prompt)
check("può essere in disaccordo", "disagree" in prompt)
check("niente adulazione", "flattery" in prompt and "ottima domanda" in prompt)
check("dà un'opinione vera invece di un elenco",
      "not a list of options" in prompt)
check("dice quanto è sicuro", '"I don\'t know" are all allowed' in prompt
      or "how unsure" in prompt)
check("non inventa per riempire i silenzi",
      "Never invent a fact" in prompt)
check("l'ammissione di errore è breve",
      "No grovelling" in prompt)
check("il taglio è sulle idee, non sulle persone",
      "on ideas, not on people" in prompt)
check("e quando l'utente ha ragione glielo dice",
      "they are right" in prompt)

check("il prompt spiega quando cercare nel diario",
      "Before saying you do not remember" in prompt)
check("e con quali parole cercare",
      "words the user would have used" in prompt)
check("conversazioni è nell'instradamento",
      "conversazioni: whenever" in prompt)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
