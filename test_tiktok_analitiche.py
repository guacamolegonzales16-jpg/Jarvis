"""
test_tiktok_analitiche.py
--------------------------
Verifica la lettura delle analitiche di TikTok senza aprire TikTok e senza
Gemini: la finestra, la fotografia e la trascrizione sono finte, lo
storico e' un database temporaneo. Il percorso del codice e' quello vero.

Le cose che si provano qui sono quelle trovate sul profilo vero: i
follower non stanno nella panoramica ma nella scheda Follower (14
rilevazioni su 14 li avevano vuoti), un modello "pieno" non deve far
rinunciare a tutta la lettura, e lo storico gia' esistente deve prendere
la colonna nuova senza perdere niente.

Uso:
    python test_tiktok_analitiche.py
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

import actions.tiktok_control as T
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


cartella = Path(tempfile.mkdtemp(prefix="void_test_tiktok_"))


def storico_nuovo(nome: str) -> Path:
    percorso = cartella / nome
    T._DB = percorso
    if T._db_conn is not None:
        T._db_conn.close()
    T._db_conn = None
    return percorso


# Niente attese vere fra un tentativo e l'altro.
T._ATTESE_LETTURA_S = (0.0, 0.0, 0.0)
T._fotografa_finestra = lambda: b"png finto"  # type: ignore[assignment]

PANORAMICA = {"pagina_analitiche": True, "caricata": True, "periodo": "Ultimi 7 giorni",
              "visualizzazioni": "6.4K", "visualizzazioni_profilo": "63", "mi_piace": "573",
              "commenti": "9", "condivisioni": "209"}
FOLLOWER = {"pagina_follower": True, "caricata": True, "periodo": "Ultimi 7 giorni",
            "follower_totali": "834", "follower_netti": "-3"}


class Errore503(Exception):
    def __str__(self) -> str:
        return "503 UNAVAILABLE. This model is currently experiencing high demand."


class Gemini:
    """La trascrizione finta: cosa risponde ogni modello per ogni pagina."""

    def __init__(self) -> None:
        self.chiamate: list[tuple[str, str]] = []
        self.occupati: set[str] = set()
        self.errore_vero: Exception | None = None
        self.follower: dict[str, Any] | None = dict(FOLLOWER)

    def __call__(self, png: bytes, modello: str, pagina: str = "panoramica") -> dict | str:
        self.chiamate.append((modello, pagina))
        if self.errore_vero is not None:
            raise self.errore_vero
        if modello in self.occupati:
            raise Errore503()
        if pagina == "panoramica":
            return dict(PANORAMICA)
        if self.follower is None:
            return {"pagina_follower": False, "caricata": False}
        return dict(self.follower)


aperte: list[str] = []


def finto_apri(url: str) -> bool:
    aperte.append(url)
    return True


T._apri = finto_apri  # type: ignore[assignment]


def nuova_gemini() -> Gemini:
    g = Gemini()
    T._trascrivi = g  # type: ignore[assignment]
    aperte.clear()
    return g


# ══════════════════════════════════════════════════════════════════════
print("--- 1. le pagine giuste ---")
check("i follower si leggono dalla scheda Follower",
      T._URL_FOLLOWER.endswith("/tiktokstudio/analytics/followers"))
from google.genai import types as gt  # noqa: E402

pan = T._schema_analitiche(gt).properties or {}
fol = T._schema_follower(gt).properties or {}
check("la panoramica non chiede follower (in quella pagina non ci sono)",
      "follower" not in pan and "visualizzazioni" in pan)
check("la scheda Follower chiede totali e netti", {"follower_totali", "follower_netti"} <= set(fol))
check("le istruzioni distinguono i netti dalla variazione piccola",
      "NON la variazione piccola" in T._ISTRUZIONI_FOLLOWER)
for testo, atteso in (("834", 834), ("0", 0), ("-3", -3), ("1,2K", 1200), ("12.345", 12345)):
    check(f"«{testo}» → {atteso}", T._numero(testo) == atteso, f"({T._numero(testo)})")


# ══════════════════════════════════════════════════════════════════════
print("--- 2. la lettura completa ---")
storico_nuovo("completa.db")
g = nuova_gemini()
out = T.tiktok_control({"action": "analytics_leggi"})
check("apre la scheda Follower dopo la panoramica", aperte == [T._URL_FOLLOWER], f"({aperte})")
check("legge tutte e due le pagine", [p for _, p in g.chiamate] == ["panoramica", "follower"])
check("follower totali e netti nella risposta",
      "834 follower" in out and "-3 follower netti nel periodo" in out, f"({out!r})")
check("il resto come prima", "6.400 visualizzazioni" in out and "573 mi piace" in out)
check("spiega cosa sono i netti", "guadagnati meno" in out)
riga = sqlite3.connect(T._DB).execute(
    "SELECT follower, follower_netti, visualizzazioni FROM rilevazioni").fetchone()
check("salvati nello storico", tuple(riga) == (834, -3, 6400), f"({riga})")

FOLLOWER["follower_totali"], FOLLOWER["follower_netti"] = "840", "3"
g = nuova_gemini()
out = T.tiktok_control({"action": "analytics_leggi"})
check("la volta dopo: il confronto dei follower", "+6 follower (+1%)" in out, f"({out!r})")


# ══════════════════════════════════════════════════════════════════════
print("--- 3. quando la scheda Follower non si legge ---")
storico_nuovo("senza_follower.db")
g = nuova_gemini()
g.follower = None
out = T.tiktok_control({"action": "analytics_leggi"})
check("la panoramica si salva lo stesso", "6.400 visualizzazioni" in out)
check("e il motivo dei follower si dice", "I follower non li ho letti: nella finestra non c'e' la scheda Follower" in out,
      f"({out!r})")
check("senza ripeterlo due volte", "Non erano leggibili: follower" not in out)
riga = sqlite3.connect(T._DB).execute("SELECT follower, follower_netti FROM rilevazioni").fetchone()
check("follower vuoti, non inventati", tuple(riga) == (None, None))


# ══════════════════════════════════════════════════════════════════════
print("--- 4. modelli pieni ---")
storico_nuovo("occupati.db")
g = nuova_gemini()
g.occupati = {T._MODELLI_LETTURA[0], T._MODELLI_LETTURA[1]}
out = T.tiktok_control({"action": "analytics_leggi"})
check("il primo e il secondo pieni: legge il terzo", "6.400 visualizzazioni" in out, f"({out[:80]!r})")
check("provandoli in ordine", [m for m, p in g.chiamate if p == "panoramica"][:3] == list(T._MODELLI_LETTURA))

storico_nuovo("tutti_occupati.db")
g = nuova_gemini()
g.occupati = set(T._MODELLI_LETTURA)
out = T.tiktok_control({"action": "analytics_leggi"})
check("tutti pieni: nessun numero, e il motivo giusto",
      "Non ho segnato" in out and "occupati" in out, f"({out[:120]!r})")
check("riprova a ogni tentativo invece di arrendersi al primo 503",
      len(g.chiamate) == len(T._ATTESE_LETTURA_S) * len(T._MODELLI_LETTURA), f"({len(g.chiamate)})")
tabelle = sqlite3.connect(T._DB).execute(
    "SELECT name FROM sqlite_master WHERE name = 'rilevazioni'").fetchall()
salvate = sqlite3.connect(T._DB).execute("SELECT COUNT(*) FROM rilevazioni").fetchone()[0] if tabelle else 0
check("e non salva niente", salvate == 0)

storico_nuovo("errore_vero.db")
g = nuova_gemini()
g.errore_vero = ValueError("chiave non valida")
out = T.tiktok_control({"action": "analytics_leggi"})
check("un errore che non passa: si ferma subito", len(g.chiamate) == 1 and "chiave non valida" in out)


# ══════════════════════════════════════════════════════════════════════
print("--- 5. lo storico che c'era gia' ---")
vecchio = storico_nuovo("vecchio.db")
c = sqlite3.connect(vecchio)
c.execute("""CREATE TABLE rilevazioni (id INTEGER PRIMARY KEY AUTOINCREMENT, quando TEXT NOT NULL,
             periodo TEXT NOT NULL, visualizzazioni INTEGER, follower INTEGER, mi_piace INTEGER,
             commenti INTEGER, condivisioni INTEGER)""")
c.execute("INSERT INTO rilevazioni (quando, periodo, visualizzazioni, follower, mi_piace, commenti, "
          "condivisioni) VALUES ('2026-09-14T19:24:00+00:00', '7 giorni', 6000, NULL, 500, 8, 200)")
c.commit()
c.close()
FOLLOWER["follower_totali"], FOLLOWER["follower_netti"] = "834", "0"
g = nuova_gemini()
out = T.tiktok_control({"action": "analytics_leggi"})
c = sqlite3.connect(vecchio)
colonne = [r[1] for r in c.execute("PRAGMA table_info(rilevazioni)")]
righe = c.execute("SELECT visualizzazioni, follower, follower_netti FROM rilevazioni ORDER BY id").fetchall()
check("la colonna dei netti si aggiunge", "follower_netti" in colonne, f"({colonne})")
check("la rilevazione vecchia resta", righe[0] == (6000, None, None), f"({righe})")
check("e quella nuova si confronta con lei", "+400" in out and len(righe) == 2, f"({out!r})")

storico = T.tiktok_control({"action": "analytics_history"})
check("lo storico elenca anche i netti", "0 follower netti nel periodo" in storico, f"({storico!r})")

if T._db_conn is not None:
    T._db_conn.close()
print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
