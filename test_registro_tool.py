"""
test_registro_tool.py
---------------------
Il registro delle chiamate ai tool: c'è, dice la verità, non rallenta la
voce e non contiene dati dell'utente.

Nasce da un buco concreto: il 2026-09-20, dovendo decidere se una
capacità tolta al tool del desktop servisse ancora, non c'era modo di
saperlo — il diario registra quello che è stato *detto*, non quale
strumento è partito.

Si prova che:
- ogni chiamata lascia data e ora, nome, esito e durata;
- i tre esiti si riconoscono da come finisce davvero la chiamata
  (ok / errore / rifiutato), rifiuti della conferma compresi;
- nei parametri non finisce niente: solo il nome dell'azione, e solo se
  è una parola di un elenco chiuso;
- `registra()` non aspetta il disco (è quello che gira nel ciclo della
  voce, che non deve fermarsi mai);
- le righe vecchie spariscono;
- main.py registra ogni chiamata in un punto solo, quello da cui i tool
  escono comunque vada.

Uso:
    python test_registro_tool.py
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from core import registro_tool as R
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


cartella = Path(tempfile.mkdtemp(prefix="registro_"))


def nuovo(nome: str = "prova.db") -> R.RegistroTool:
    return R.RegistroTool(cartella / nome)


def righe(reg: R.RegistroTool) -> list[sqlite3.Row]:
    reg.attendi_scrittura()
    conn = sqlite3.connect(str(reg.percorso))
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute("SELECT * FROM chiamate ORDER BY id").fetchall()
    finally:
        conn.close()


# ══════════════════════════════════════════════════════════════════════
print("--- 1. una chiamata lascia una riga completa ---")
reg = nuovo("uno.db")
reg.registra("compiti_libro", R.OK, 1234.7, "")
r = righe(reg)
check("c'è una riga", len(r) == 1, str(len(r)))
if r:
    riga = r[0]
    check("il nome c'è", riga["nome"] == "compiti_libro")
    check("l'esito c'è", riga["esito"] == "ok")
    check("la durata è in millisecondi interi", riga["durata_ms"] == 1234)
    check("la data è leggibile", datetime.fromisoformat(riga["quando"]).year >= 2026)
reg.chiudi()

print("--- 2. i tre esiti si riconoscono da come finisce ---")
casi = [
    ("Done.", R.OK),
    ("Ho aperto il sito web: https://google.com", R.OK),
    ("Tool 'open_app' failed: WinError 2", R.ERRORE),
    ("Il tool 'code_helper' non ha risposto entro 60 secondi", R.ERRORE),
    ("NON L'HO FATTO: «powershell» è un comando di sistema", R.RIFIUTATO),
    ("Non so fare «suonare il piano» sul desktop", R.RIFIUTATO),
    ("Chiedigli il permesso a voce, con una frase breve", R.RIFIUTATO),
]
for testo, atteso in casi:
    check(f"«{testo[:44]}» → {atteso}", R.esito_di(testo) == atteso, f"(ha detto {R.esito_di(testo)})")

print("--- 3. nei parametri non finisce niente ---")
sensibili = {
    "text": "la mia password è Alberto2011!",
    "testo": "Gentile professore, la mia email è ...",
    "query": "sintomi che non voglio si sappiano",
    "path": r"C:\Users\Alber\Documents\privato.docx",
    "destinatario": "qualcuno@example.com",
    "action": "sfondo",
}
check("solo l'azione sopravvive", R._azione_sicura(sensibili) == "sfondo")
for cattiva in ({"action": "sfondo; DROP TABLE"}, {"action": "C:\\Users\\Alber\\foto.png"},
                {"action": "manda una mail a mamma"}, {"action": "A" * 200},
                {"action": 42}, {"text": "ciao"}, None, "stringa"):
    check(f"scartata: {str(cattiva)[:40]}", R._azione_sicura(cattiva) == "")

reg = nuovo("due.db")
R.registro  # noqa: B018 — solo per leggibilità qui sotto
reg.registra("desktop_control", R.OK, 12, R._azione_sicura(sensibili))
r = righe(reg)
check("l'azione è nel registro", r[0]["azione"] == "sfondo")
contenuto = " ".join(str(v) for v in dict(r[0]).values())
for segreto in ("password", "Alberto2011", "example.com", "privato.docx", "sintomi"):
    check(f"«{segreto}» non è finito nel file", segreto not in contenuto)
reg.chiudi()

print("--- 4. registrare non aspetta il disco ---")
reg = nuovo("tre.db")
inizio = time.perf_counter()
for i in range(500):
    reg.registra("tool_finto", R.OK, i)
speso_ms = (time.perf_counter() - inizio) * 1000.0
check("500 righe in meno di 50 ms", speso_ms < 50.0, f"({speso_ms:.1f} ms)")
check("e arrivano tutte", len(righe(reg)) == 500)
reg.chiudi()

print("--- 5. con la coda piena si perdono righe, non tempo ---")
reg = R.RegistroTool(cartella / "quattro.db", avvia=False)   # nessuno svuota
for i in range(R.CODA_MASSIMA + 50):
    reg.registra("tool_finto", R.OK, i)
check("le righe in più si buttano", reg.perse == 50, f"(perse {reg.perse})")
check("e non si è sollevato niente", True)

print("--- 6. un registro che non si può aprire non ferma V.O.I.D. ---")
impossibile = cartella / "non_esiste_nessuna_cartella" / "x" / "reg.db"
try:
    rotto = R.RegistroTool(impossibile)
    rotto.registra("tool_finto", R.OK, 1)
    rotto.attendi_scrittura(0.5)
    check("si può chiamare lo stesso", True)
    rotto.chiudi(0.5)
except Exception as e:
    check("si può chiamare lo stesso", False, f"({type(e).__name__}: {e})")
# La scorciatoia di modulo usa l'istanza unica: qui la si punta su un file
# usa e getta, o il test scriverebbe nel registro vero dell'utente.
_vero = R._registro
try:
    R._registro = nuovo("scorciatoia.db")
    check("e registra() non solleva mai", R.registra("x", R.OK, 1, {"action": "y"}) is None)
    check("la scorciatoia scrive davvero", len(righe(R._registro)) == 1)
    R._registro.chiudi()
finally:
    R._registro = _vero

print("--- 7. le righe vecchie spariscono ---")
percorso = cartella / "cinque.db"
conn = sqlite3.connect(str(percorso))
conn.execute("CREATE TABLE chiamate (id INTEGER PRIMARY KEY AUTOINCREMENT, quando TEXT NOT NULL, "
             "nome TEXT NOT NULL, azione TEXT NOT NULL DEFAULT '', esito TEXT NOT NULL, "
             "durata_ms INTEGER NOT NULL)")
vecchia = (datetime.now() - timedelta(days=R.GIORNI_DA_TENERE + 5)).isoformat(timespec="seconds")
recente = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")
conn.executemany("INSERT INTO chiamate (quando, nome, azione, esito, durata_ms) VALUES (?,?,?,?,?)",
                 [(vecchia, "antico", "", "ok", 1), (recente, "recente", "", "ok", 1)])
conn.commit()
conn.close()
reg = R.RegistroTool(percorso)
nomi = [r["nome"] for r in righe(reg)]
check("la riga vecchia è sparita", "antico" not in nomi, str(nomi))
check("la recente è rimasta", "recente" in nomi)

print("--- 8. il riepilogo serve a decidere cosa manca ---")
reg.registra("desktop_control", R.RIFIUTATO, 10, "scrivi_nota")
reg.registra("desktop_control", R.RIFIUTATO, 12, "scrivi_nota")
reg.registra("desktop_control", R.OK, 30, "sfondo")
reg.registra("compiti_libro", R.OK, 40000, "")
reg.attendi_scrittura()
sommario = {v["nome"]: v for v in reg.riepilogo(giorni=7)}
check("il tool più chiamato è in cima", reg.riepilogo(7)[0]["nome"] == "desktop_control")
check("i rifiuti si contano", sommario["desktop_control"][R.RIFIUTATO] == 2)
check("e si vede QUALE azione viene rifiutata",
      sommario["desktop_control"]["azioni"].get("scrivi_nota") == 2)
check("la mediana c'è", sommario["compiti_libro"]["mediana_ms"] == 40000)
reg.chiudi()

print("--- 9. main.py registra in un punto solo, e comunque vada ---")
sorgente = (Path(__file__).resolve().parent / "main.py").read_text(encoding="utf-8")
check("il registro è importato", "from core import conferma, registro_tool" in sorgente)
check("si registra dentro _tool_al_sicuro",
      "_tool_al_sicuro" in sorgente and "_registra_esito" in sorgente)
# Tre uscite più la definizione: la riuscita, il tempo scaduto e
# l'eccezione. Se domani se ne aggiunge una quarta senza registrarla,
# questa prova lo dice.
check("tre uscite annotate (ok, timeout, eccezione)", sorgente.count("_registra_esito(") == 4,
      f"(trovate {sorgente.count('_registra_esito(')})")
check("il registro si chiude allo spegnimento", "registro degli strumenti" in sorgente)
check("non si registra nessun parametro fuori da _azione_sicura",
      "registro_tool.registra(fc.name" in sorgente)

print("--- 10. un giro realistico, come in main.py ---")
reg = nuovo("sei.db")


def finta_chiamata(nome: str, args: dict, risposta: str, durata_ms: float) -> None:
    reg.registra(nome, R.esito_di(risposta), durata_ms, R._azione_sicura(args))


finta_chiamata("digita_testo", {"testo": "powershell -c calc"},
               "NON L'HO FATTO: «powershell» è un comando di sistema", 3)
finta_chiamata("spotify", {"action": "play", "query": "Serena Brancale"},
               "Ho messo Serena Brancale.", 820)
finta_chiamata("open_app", {"app_name": "Chrome"}, "Tool 'open_app' failed: WinError 2", 45)
r = righe(reg)
check("tre righe", len(r) == 3)
check("il rifiuto è marcato", r[0]["esito"] == "rifiutato")
check("il successo è marcato", r[1]["esito"] == "ok")
check("l'errore è marcato", r[2]["esito"] == "errore")
check("della canzone non resta traccia",
      all("Brancale" not in str(dict(x)) for x in r))
check("ma l'azione sì", r[1]["azione"] == "play")
reg.chiudi()

# ══════════════════════════════════════════════════════════════════════
import shutil  # noqa: E402

shutil.rmtree(cartella, ignore_errors=True)

print()
print(f"Totale: {ok} OK, {fail} FAIL")
if fail:
    sys.exit(1)
