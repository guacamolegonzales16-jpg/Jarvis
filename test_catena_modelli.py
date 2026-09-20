"""
test_catena_modelli.py
----------------------
La catena dei modelli non perde più tempo dietro al primo.

Il tempo peggiore non è quello del modello che dice di no — lo dice in un
secondo — ma quello del modello che accetta la richiesta e poi non
finisce più: con un solo tetto da 150 s tutta la catena restava ferma ad
aspettare lui, mentre il secondo sarebbe stato libero.

Si prova che:
- i tentativi che hanno un seguito hanno il tetto corto, l'ultimo no;
- un tetto scaduto fa scendere di modello invece di far fallire tutto
  (senza questo, il tetto corto avrebbe PEGGIORATO le cose);
- i lavori lunghi per natura (video, PDF) il tetto corto non ce l'hanno;
- ogni richiesta finisce nel registro con modello, esito e durata;
- l'ordine della catena lo decidono i log, e davanti va chi ha l'attesa
  attesa più bassa — non il più veloce in assoluto, che può essere pieno
  due volte su tre;
- senza registro, o con pochi dati, resta l'ordine scritto a mano;
- chi usa riassunto.py (compiti, ospiti Discord) continua a funzionare.

Nessuna richiesta vera a Gemini: il client è finto.

Uso:
    python test_catena_modelli.py
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import httpx

import actions.riassunto as R
from core import registro_tool as RT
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


cartella = Path(tempfile.mkdtemp(prefix="catena_"))


class RispostaFinta:
    def __init__(self, testo: str) -> None:
        self.text = testo


class ClienteFinto:
    """Registra con che tetto è stato costruito e cosa gli è stato chiesto."""

    def __init__(self, timeout_ms: int) -> None:
        self.timeout_ms = timeout_ms
        self.models = self

    def generate_content(self, model: str, contents=None, config=None):
        chiamate.append((model, self.timeout_ms))
        esito = risposte.get(model, "ok")
        if isinstance(esito, Exception):
            raise esito
        return RispostaFinta(str(esito))


chiamate: list[tuple[str, int]] = []
risposte: dict[str, str | Exception] = {}

R._client = lambda timeout_ms=R.TIMEOUT_GEMINI_MS: ClienteFinto(timeout_ms)  # type: ignore[assignment]


def riparti(nuove: dict[str, str | Exception] | None = None) -> None:
    chiamate.clear()
    risposte.clear()
    risposte.update(nuove or {})
    R._PAUSE.clear()
    R._FINITI_OGGI.clear()
    R.dimentica_ordine()


PIENO = Exception("503 UNAVAILABLE: The model is overloaded")
LENTO = httpx.ReadTimeout("timed out")
QUOTA = Exception("429 RESOURCE_EXHAUSTED: GenerateRequestsPerDayPerProjectPerModel-FreeTier, limit: 20")


# ══════════════════════════════════════════════════════════════════════
print("--- 1. il tetto corto sui primi, pieno sull'ultimo ---")
# Nessun registro: l'ordine è quello scritto a mano.
RT._registro = RT.RegistroTool(cartella / "vuoto.db")
riparti({m: PIENO for m in R.MODELLI})
try:
    R.genera("ciao")
    check("con tutti pieni si solleva", False)
except R.ModelliOccupati:
    check("con tutti pieni si solleva ModelliOccupati", True)
check("ha provato tutti i modelli", len(chiamate) == len(R.MODELLI), str(len(chiamate)))
tetti = [t for _, t in chiamate]
check("i primi hanno il tetto corto",
      all(t == R.TIMEOUT_PRIMI_MS for t in tetti[:-1]), str(tetti))
check("l'ultimo ha il tetto pieno", tetti[-1] == R.TIMEOUT_LUNGO_MS, str(tetti[-1]))

print("--- 2. un lavoro lungo non ha il tetto corto ---")
riparti({m: PIENO for m in R.MODELLI})
try:
    R.genera("ciao", lungo=True)
except R.ModelliOccupati:
    pass
check("tutti col tetto pieno", all(t == R.TIMEOUT_LUNGO_MS for _, t in chiamate),
      str([t for _, t in chiamate]))

print("--- 3. un tetto scaduto fa scendere, non fallire ---")
riparti({R.MODELLI[0]: LENTO})
testo = R.genera("ciao")
check("il secondo modello risponde", testo == "ok")
check("ha provato due modelli", len(chiamate) == 2, str(chiamate))
check("«lento» non è «altro»", R._motivo(LENTO) == "lento")
check("e il lento va in castigo poco", R._PAUSE[R.MODELLI[0]] - time.monotonic() <= R.PAUSA_MODELLO_LENTO_S + 1)
check("meno di un pieno", R.PAUSA_MODELLO_LENTO_S < R.PAUSA_MODELLO_S)

print("--- 4. un errore vero ferma subito ---")
riparti({R.MODELLI[0]: Exception("400 INVALID_ARGUMENT: video is private")})
try:
    R.genera("ciao")
    check("si ferma al primo", False)
except R.RiassuntoError:
    check("si ferma al primo senza provare gli altri", len(chiamate) == 1, str(chiamate))

print("--- 5. ogni richiesta finisce nel registro ---")
RT._registro = RT.RegistroTool(cartella / "reg.db")
riparti({R.MODELLI[0]: PIENO, R.MODELLI[1]: LENTO})
R.genera("ciao")
RT._registro.attendi_scrittura()
import sqlite3  # noqa: E402

conn = sqlite3.connect(str(RT._registro.percorso))
conn.row_factory = sqlite3.Row
righe = conn.execute("SELECT * FROM modelli ORDER BY id").fetchall()
conn.close()
check("tre righe (pieno, lento, ok)", len(righe) == 3, str(len(righe)))
if len(righe) == 3:
    check("il primo è segnato pieno", righe[0]["esito"] == "pieno", righe[0]["esito"])
    check("il secondo lento", righe[1]["esito"] == "lento", righe[1]["esito"])
    check("il terzo ok", righe[2]["esito"] == "ok", righe[2]["esito"])
    check("con il nome del modello", righe[2]["modello"] == R.MODELLI[2])
    check("e una durata", all(r["durata_ms"] >= 0 for r in righe))

print("--- 6. l'ordine lo decidono i log ---")
reg = RT.RegistroTool(cartella / "ordine.db")
RT._registro = reg
lento_ma_sicuro, veloce_ma_pieno = R.MODELLI[3], R.MODELLI[1]
# Il quarto risponde sempre, in 8 secondi.
for _ in range(8):
    reg.registra_modello(lento_ma_sicuro, RT.OK, 8000)
# Il secondo risponde in 1 secondo, ma solo una volta su quattro:
# in media costa 4 tentativi, cioè 4 secondi. Deve stare DIETRO?  No:
# 1000/0.25 = 4000 ms contro 8000, quindi davanti. È il punto del calcolo.
for _ in range(3):
    reg.registra_modello(veloce_ma_pieno, "pieno", 900)
reg.registra_modello(veloce_ma_pieno, RT.OK, 1000)
reg.attendi_scrittura()

stat = reg.statistiche_modelli()
check("l'attesa attesa del sicuro", stat[lento_ma_sicuro]["attesa_ms"] == 8000,
      str(stat[lento_ma_sicuro]["attesa_ms"]))
check("l'attesa attesa del veloce-ma-pieno", stat[veloce_ma_pieno]["attesa_ms"] == 4000,
      str(stat[veloce_ma_pieno]["attesa_ms"]))
ordine = reg.ordina_modelli(R.MODELLI)
check("davanti va chi ha l'attesa più bassa", ordine[0] == veloce_ma_pieno, str(ordine))
check("poi l'altro misurato", ordine[1] == lento_ma_sicuro, str(ordine))
check("la catena resta la stessa, solo riordinata", set(ordine) == set(R.MODELLI))

R.dimentica_ordine()
check("riassunto la usa davvero", R.catena()[0] == veloce_ma_pieno, str(R.catena()))

print("--- 7. chi non risponde mai finisce in fondo ---")
reg2 = RT.RegistroTool(cartella / "mai.db")
RT._registro = reg2
for _ in range(6):
    reg2.registra_modello(R.MODELLI[0], "quota", 300)
for _ in range(6):
    reg2.registra_modello(R.MODELLI[4], RT.OK, 5000)
reg2.attendi_scrittura()
ordine = reg2.ordina_modelli(R.MODELLI)
check("chi risponde va davanti", ordine[0] == R.MODELLI[4], str(ordine))
check("chi non risponde mai va in fondo", ordine[-1] == R.MODELLI[0], str(ordine))
check("ma resta nella catena (domani la quota torna)", R.MODELLI[0] in ordine)

print("--- 8. pochi dati: l'ordine scritto a mano non si tocca ---")
reg3 = RT.RegistroTool(cartella / "pochi.db")
RT._registro = reg3
for _ in range(RT.RegistroTool.TENTATIVI_MINIMI - 1):
    reg3.registra_modello(R.MODELLI[4], RT.OK, 100)
reg3.attendi_scrittura()
check("due richieste non bastano a promuovere un modello",
      reg3.ordina_modelli(R.MODELLI) == R.MODELLI, str(reg3.ordina_modelli(R.MODELLI)))

print("--- 9. senza registro si va avanti lo stesso ---")


class RegistroRotto:
    def ordina_modelli(self, *a, **k):
        raise RuntimeError("disco pieno")

    def registra_modello(self, *a, **k):
        raise RuntimeError("disco pieno")


RT._registro = RegistroRotto()  # type: ignore[assignment]
R.dimentica_ordine()
check("la catena torna quella scritta a mano", R.catena() == R.MODELLI)
riparti()
check("e generare funziona ancora", R.genera("ciao") == "ok")

print("--- 10. l'ordine non si rilegge a ogni richiesta ---")
RT._registro = RT.RegistroTool(cartella / "cache.db")
R.dimentica_ordine()
letture = [0]
vero = RT._registro.ordina_modelli


def conta(*a, **k):
    letture[0] += 1
    return vero(*a, **k)


RT._registro.ordina_modelli = conta  # type: ignore[assignment]
for _ in range(5):
    R.catena()
check("una lettura sola per cinque richieste", letture[0] == 1, str(letture[0]))
check("ma si rilegge dopo RIORDINO_OGNI_S",
      R.catena(adesso=time.monotonic() + R.RIORDINO_OGNI_S + 1) is not None and letture[0] == 2,
      str(letture[0]))

print("--- 11. chi usa riassunto.py continua a funzionare ---")
RT._registro = RT.RegistroTool(cartella / "altri.db")
riparti()
from actions.compiti_libro import genera_paziente  # noqa: E402

check("compiti: genera_paziente risponde", genera_paziente("ciao") == "ok")
riparti({m: QUOTA for m in R.MODELLI})
try:
    genera_paziente("ciao")
    check("compiti: la quota finita si propaga", False)
except R.QuotaFinita:
    check("compiti: la quota finita si propaga (senza aspettare)", True)
except R.ModelliOccupati:
    check("compiti: modelli occupati si propaga", True)

riparti()
sorgente_ospiti = (Path(__file__).resolve().parent / "discord_bot" / "ospiti.py").read_text(encoding="utf-8")
check("ospiti Discord chiama genera con la stessa firma", "genera(contenuti, config)" in sorgente_ospiti)
check("e genera accetta ancora due argomenti posizionali", R.genera("ciao", None) == "ok")

print("--- 12. le firme pubbliche non sono cambiate ---")
import inspect  # noqa: E402

firma = inspect.signature(R.genera)
check("genera(contenuto, config, controllo, lungo)",
      list(firma.parameters) == ["contenuto", "config", "controllo", "lungo"], str(firma))
check("config e controllo hanno ancora il valore di prima",
      firma.parameters["config"].default is None and firma.parameters["controllo"].default is None)
check("lungo è facoltativo", firma.parameters["lungo"].default is False)

# ══════════════════════════════════════════════════════════════════════
import shutil  # noqa: E402

RT._registro = None
shutil.rmtree(cartella, ignore_errors=True)

print()
print(f"Totale: {ok} OK, {fail} FAIL")
if fail:
    sys.exit(1)
