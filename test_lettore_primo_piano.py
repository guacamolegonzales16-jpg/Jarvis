"""
test_lettore_primo_piano.py
---------------------------
Un terminale davanti non deve né far scrivere V.O.I.D. dentro di lui, né
buttare via i compiti.

Due cose si incontrano qui:

1. `actions/input_sicuro` ferma la tastiera quando davanti c'è un
   terminale o la finestra Esegui. I compiti però **non** passano da lì:
   `lettore_libri` usa pyautogui direttamente, quindi la guardia non li
   tocca e non li può bloccare. Questa suite lo mette per iscritto, così
   se un domani il lettore venisse instradato sui tool di tastiera il
   test lo dica invece di farlo scoprire a metà di una verifica.

2. Il lettore però aveva il problema simmetrico: se il primo piano non
   era suo si **fermava** ("non scrivo nell'altra finestra"), e una
   finestra passata davanti per un attimo buttava via tutti i compiti
   fatti fino a quel momento. Adesso se lo riprende e prosegue, e si
   ferma solo se non ci riesce.

Il pericolo vero resta, e non si aggira: scrivere "1131" e Invio dentro
PowerShell non scrive un numero di pagina, esegue un comando. Quindi si
scrive **solo** dopo che il primo piano è tornato del lettore.

Nessuna finestra vera viene toccata: win32 è finto.

Uso:
    python test_lettore_primo_piano.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import actions.input_sicuro as S
import actions.lettore_libri as L
from core import conferma
from core.console import assicura_utf8

assicura_utf8()

# Qui si prova anche che digita_testo, con un terminale davanti, chiede
# conferma: quella domanda va in un registro usa e getta, non in
# logs/conferme.log, che e' la storia delle domande fatte davvero.
conferma.REGISTRO = Path(tempfile.mkdtemp(prefix="void-lettore-")) / "conferme.log"

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


LETTORE, TERMINALE = 901, 902

# Lo stato dello schermo finto: chi è davanti, e cosa fa il lettore
# quando prova a riprendersi il primo piano.
stato = {"davanti": TERMINALE, "cede_dopo": 1, "tentativi": 0}


def _nostra(h: int, app: L.App = L.LAZ) -> bool:
    return stato["davanti"] == LETTORE


def _porta_davanti(h: int, app: L.App = L.LAZ) -> None:
    stato["tentativi"] += 1
    if stato["tentativi"] >= stato["cede_dopo"]:
        stato["davanti"] = LETTORE


def _chi_davanti() -> str:
    return "powershell.exe «Windows PowerShell»" if stato["davanti"] == TERMINALE else "laz_ebook.exe"


L.nostra = _nostra                    # type: ignore[assignment]
L._porta_davanti = _porta_davanti     # type: ignore[assignment]
L._chi_davanti = _chi_davanti         # type: ignore[assignment]

# Chi ha il primo piano secondo input_sicuro: lo stesso schermo finto.
S._processo_e_titolo = lambda: (      # type: ignore[assignment]
    ("powershell.exe", "Windows PowerShell") if stato["davanti"] == TERMINALE
    else ("laz_ebook.exe", "Matematica multimediale.blu")
)


def riparti(davanti: int = TERMINALE, cede_dopo: int = 1) -> None:
    stato.update(davanti=davanti, cede_dopo=cede_dopo, tentativi=0)
    conferma.annulla()


# ══════════════════════════════════════════════════════════════════════
print("--- 1. i compiti non passano dalla guardia della tastiera ---")
sorgente = Path(L.__file__).read_text(encoding="utf-8")
check("il lettore usa pyautogui direttamente", "pyautogui.typewrite" in sorgente)
check("e non i tool di tastiera",
      "digita_testo" not in sorgente and "computer_control" not in sorgente)
check("quindi nessuna conferma può fermarlo",
      "conferma.chiedi" not in sorgente and "guardia_testo" not in sorgente)
# La prova che conta: sfogliare non lascia richieste di conferma in giro.
riparti(davanti=LETTORE)
L._assicura_primo_piano(LETTORE, L.LAZ)
check("sfogliare non chiede niente all'utente", conferma.in_sospeso() is None)

print("--- 2. il primo piano già suo non costa niente ---")
riparti(davanti=LETTORE)
L._assicura_primo_piano(LETTORE, L.LAZ)
check("non prova nemmeno a riportarlo davanti", stato["tentativi"] == 0)

print("--- 3. un terminale davanti: lo scavalca e prosegue ---")
riparti(davanti=TERMINALE, cede_dopo=1)
try:
    L._assicura_primo_piano(LETTORE, L.LAZ)
    check("non si ferma", True)
except L.LettoreError as e:
    check("non si ferma", False, f"({e})")
check("ha riportato davanti il lettore", stato["davanti"] == LETTORE)
check("con un tentativo solo", stato["tentativi"] == 1)

print("--- 4. la finestra Esegui (Win+R) è riconosciuta come pericolosa ---")
riparti(davanti=TERMINALE)
S._processo_e_titolo = lambda: ("explorer.exe", "Esegui")  # type: ignore[assignment]
check("input_sicuro la riconosce", bool(S.finestra_pericolosa()))
L._assicura_primo_piano(LETTORE, L.LAZ)
check("e il lettore se la scavalca lo stesso", stato["davanti"] == LETTORE)
S._processo_e_titolo = lambda: (       # type: ignore[assignment]
    ("powershell.exe", "Windows PowerShell") if stato["davanti"] == TERMINALE
    else ("laz_ebook.exe", "Matematica multimediale.blu")
)

print("--- 5. una finestra che non cede: si ferma, e dice chi c'è ---")
riparti(davanti=TERMINALE, cede_dopo=99)
try:
    L._assicura_primo_piano(LETTORE, L.LAZ)
    check("si ferma invece di scrivere nel terminale", False)
except L.LettoreError as e:
    check("si ferma invece di scrivere nel terminale", True)
    check("e dice chi c'è davanti", "powershell" in str(e).lower(), f"({e})")
check("dopo aver provato a riprenderselo", stato["tentativi"] == L.RIPRESE_PRIMO_PIANO)

print("--- 6. si scrive solo dopo che il primo piano è tornato suo ---")
# Prova d'ordine nel sorgente: il controllo deve stare PRIMA della
# scrittura, o il numero finirebbe nel terminale prima di accorgersene.
corpo = sorgente.split("def _scrivi_pagina", 1)[1].split("\n    def ", 1)[0]
check("_scrivi_pagina controlla il primo piano", "_assicura_primo_piano" in corpo)
check("e lo fa prima di scrivere",
      corpo.index("_assicura_primo_piano") < corpo.index("pyautogui.typewrite"))
check("il vecchio «non scrivo nell'altra finestra» non ferma più i compiti",
      "non è più in primo piano" not in corpo)

print("--- 7. anche chiudere l'avviso passa di lì ---")
avviso = sorgente.split("def _chiudi_avviso", 1)[1].split("\n    def ", 1)[0]
check("_chiudi_avviso assicura il primo piano", "_assicura_primo_piano" in avviso)
check("e non torna più indietro in silenzio",
      "if not nostra(h, app):\n                return" not in avviso)

print("--- 8. le due idee di «finestra pericolosa» sono una sola ---")
check("il lettore usa quella di input_sicuro",
      "from actions.input_sicuro import finestra_pericolosa" in sorgente)
check("e non se ne scrive una sua",
      "powershell.exe" not in sorgente.replace(
          "from actions.input_sicuro import finestra_pericolosa", ""))

print("--- 9. e la guardia della tastiera continua a fare il suo ---")
riparti(davanti=TERMINALE)
fermato = S.guardia_testo("digita_testo", "1131")
check("un tool di tastiera con un terminale davanti si ferma ancora",
      fermato is not None and "NON L'HO FATTO" in str(fermato))
conferma.annulla()

# ══════════════════════════════════════════════════════════════════════
print()
print(f"Totale: {ok} OK, {fail} FAIL")
if fail:
    sys.exit(1)
