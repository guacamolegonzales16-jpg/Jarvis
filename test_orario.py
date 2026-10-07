"""
test_orario.py
--------------
Lo strumento `orario` (actions/orario.py): che materie ci sono in un
giorno, e quando c'e' una materia.

Qui si prova che:
- il giorno detto ("domani", "venerdì", "lunedì prossimo", "venerdì della
  settimana prossima", una data) diventa la data giusta, e il giorno della
  settimana lo calcola il codice;
- sabato e domenica dicono che non c'e' scuola, e quale e' il prossimo
  giorno che c'e';
- le materie si trovano come le dice chi parla ("mate", "ginnastica"), e
  "educazione fisica" e' motoria, non fisica; "storia dell'arte" e' arte,
  non storia;
- le ore di fila della stessa materia si dicono insieme, e un'ora libera
  in mezzo tiene il numero delle ore dopo;
- un file che manca o e' scritto male diventa una frase, non un'eccezione;
- main.py dichiara ed esegue lo strumento, che e' fra quelli di sola
  lettura e fra i PURI, e il prompt e classeviva rimandano a lui.

L'orario delle prove e' finto e sta in una cartella usa e getta: il file
vero, config/orario.json, si legge soltanto, per vedere che si legge.

Uso:
    python test_orario.py
"""

from __future__ import annotations

import ast
import json
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

import actions.orario as O
from core.console import assicura_utf8

# Prima di qualunque chiamata: l'orario delle prove sta in una cartella usa e getta.
_PROVE = Path(tempfile.mkdtemp(prefix="void_orario_"))
_VERO = O.PERCORSO
O.PERCORSO = _PROVE / "orario.json"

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


def scrivi(giorni: object) -> None:
    O.PERCORSO.write_text(json.dumps({"giorni": giorni}, ensure_ascii=False), encoding="utf-8")


ORARIO = {
    "lunedì": ["filosofia", "filosofia", "latino", "fisica", "matematica", "inglese"],
    "martedi": ["matematica", "matematica", "italiano", "latino", "arte", "storia"],
    "mercoledi": ["filosofia", "religione", "scienze", "italiano", "italiano", "inglese"],
    "giovedi": ["fisica", "latino", "inglese", "storia", "motoria", "scienze"],
    "venerdi": ["matematica", "fisica", "arte", "scienze", "motoria", "italiano"],
}
scrivi(ORARIO)

MERCOLEDI = date(2026, 10, 7)
SABATO = date(2026, 10, 10)
assert MERCOLEDI.weekday() == 2 and SABATO.weekday() == 5


def chiedi(oggi: date = MERCOLEDI, **parametri: str) -> str:
    return O.orario(parametri, oggi=oggi)


try:
    print("--- 1. il giorno detto ---")
    for detto, atteso in (
        ("oggi", date(2026, 10, 7)), ("domani", date(2026, 10, 8)), ("dopodomani", date(2026, 10, 9)),
        ("ieri", date(2026, 10, 6)), ("Venerdì", date(2026, 10, 9)), ("venerdi", date(2026, 10, 9)),
        ("ven", date(2026, 10, 9)), ("mercoledì", date(2026, 10, 7)), ("mercoledì prossimo", date(2026, 10, 14)),
        ("lunedì prossimo", date(2026, 10, 12)), ("lunedì", date(2026, 10, 12)),
        ("venerdì della settimana prossima", date(2026, 10, 16)), ("giovedì prossima settimana", date(2026, 10, 15)),
        ("2026-10-12", date(2026, 10, 12)), ("domani mattina", date(2026, 10, 8)),
    ):
        trovato = O.giorno_da(detto, MERCOLEDI)
        check(f"«{detto}» → {atteso}", trovato == atteso, str(trovato))
    for detto in ("boh", "2026-02-30", "la prossima volta", ""):
        check(f"«{detto}» non e' un giorno", O.giorno_da(detto, MERCOLEDI) is None)

    print("--- 2. le lezioni di un giorno ---")
    r = chiedi(giorno="domani")
    check("domani e' giovedi' 8 ottobre", r.startswith("Domani, giovedì 8 ottobre, 6 ore:"), r)
    check("con le materie in ordine d'ora",
          "fisica (1ª ora), latino (2ª ora), inglese (3ª ora), storia (4ª ora), motoria (5ª ora), scienze (6ª ora)"
          in r, r)
    r = chiedi(giorno="lunedì")
    check("le ore di fila insieme: filosofia (1ª e 2ª ora)", "filosofia (1ª e 2ª ora), latino (3ª ora)" in r, r)
    check("un giorno senza nome relativo comincia con il giorno", r.startswith("Lunedì 12 ottobre"), r)
    r = chiedi(giorno="2026-10-13")
    check("una data: martedi', matematica (1ª e 2ª ora)", r.startswith("Martedì 13 ottobre")
          and "matematica (1ª e 2ª ora)" in r, r)
    r = chiedi()
    check("senza giorno, di mercoledi': oggi", r.startswith("Oggi, mercoledì 7 ottobre"), r)
    r = chiedi(oggi=SABATO)
    check("senza giorno, di sabato: direttamente il prossimo giorno di scuola, lunedi'",
          r.startswith("Dopodomani, lunedì 12 ottobre, 6 ore:") and "filosofia (1ª e 2ª ora)" in r, r)
    r = chiedi(giorno="domenica")
    check("domenica: non c'e' scuola, e quando c'e'",
          r.startswith("Domenica 11 ottobre non c'è scuola") and "lunedì 12 ottobre" in r, r)
    r = chiedi(giorno="settimana")
    righe = r.splitlines()
    check("la settimana: cinque righe, da lunedi' a venerdi'", len(righe) == 5 and righe[0].startswith("Lunedì")
          and righe[4].startswith("Venerdì"), r)
    check("'tutto l'orario' e' la settimana", chiedi(giorno="tutto l'orario") == r)
    r = chiedi(giorno="boh")
    check("un giorno che non si capisce: lo dice, e come richiamarlo", r.startswith("Non ho capito")
          and "AAAA-MM-GG" in r, r)

    print("--- 3. le materie come le dice chi parla ---")
    tabella = O.carica()
    for detta, attesa in (
        ("matematica", "matematica"), ("Matematica", "matematica"), ("mate", "matematica"),
        ("di matematica", "matematica"), ("ginnastica", "motoria"), ("educazione fisica", "motoria"),
        ("Educazione Fisica", "motoria"), ("scienze motorie", "motoria"), ("fisica", "fisica"),
        ("storia dell'arte", "arte"), ("disegno", "arte"), ("storia", "storia"), ("chimica", "scienze"),
        ("biologia", "scienze"), ("filo", "filosofia"), ("ita", "italiano"), ("l'ora di ginnastica", "motoria"),
        ("lingua e cultura latina", "latino"), ("religione cattolica", "religione"),
    ):
        trovata = O.materia_da(detta, tabella)
        check(f"«{detta}» → {attesa}", trovata == attesa, str(trovata))
    for detta in ("fi", "chitarra", "matematica e fisica", ""):
        check(f"«{detta}»: nessuna materia", O.materia_da(detta, tabella) is None)

    print("--- 4. quando c'e' una materia ---")
    r = chiedi(materia="mate")
    check("tutte le ore della settimana", r.startswith("Matematica: lunedì 5ª ora; martedì 1ª e 2ª ora; venerdì 1ª ora.")
          and "4 ore a settimana" in r, r)
    check("e la prossima volta dopo oggi", "La prossima volta dopo oggi: dopodomani, venerdì 9 ottobre, alla 1ª ora" in r, r)
    check("oggi non c'e', e non lo dice", "Oggi c'è" not in r, r)
    r = chiedi(materia="scienze")
    check("oggi c'e': lo dice, e la prossima e' domani", "Oggi c'è, alla 3ª ora" in r
          and "dopo oggi: domani, giovedì 8 ottobre, alla 6ª ora" in r, r)
    r = chiedi(materia="religione")
    check("un'ora sola: '1 ora a settimana'", "1 ora a settimana" in r, r)
    r = chiedi(giorno="domani", materia="latino")
    check("domani c'e' latino? si', alla 2ª ora", r == "Sì: domani, giovedì 8 ottobre, c'è latino, alla 2ª ora.", r)
    r = chiedi(giorno="domani", materia="matematica")
    check("domani c'e' matematica? no, e quando c'e'", r.startswith("No. Domani, giovedì 8 ottobre, matematica non c'è.")
          and "La prossima volta: dopodomani, venerdì 9 ottobre, alla 1ª ora" in r, r)
    r = chiedi(giorno="sabato", materia="matematica")
    check("sabato: non c'e' scuola, e la prossima e' lunedi'", "Sabato 10 ottobre non c'è scuola" in r
          and "lunedì 12 ottobre, alla 5ª ora" in r, r)
    r = chiedi(giorno="settimana", materia="arte")
    check("la settimana di una materia: i suoi giorni", r.startswith("Arte: martedì 5ª ora; venerdì 3ª ora."), r)
    r = chiedi(materia="chitarra")
    check("una materia che non c'e': lo dice, con le materie che ci sono",
          "non trovo «chitarra»" in r and "filosofia, latino, fisica, matematica" in r, r)

    print("--- 5. un'ora libera ---")
    scrivi({"lunedi": ["italiano", "", "storia", "", ""], "martedi": ["", "fisica"]})
    tabella = O.carica()
    check("le ore vuote in fondo si tolgono", tabella[0] == ["italiano", "", "storia"], str(tabella))
    r = chiedi(giorno="lunedì")
    check("quella in mezzo si dice, e storia resta alla 3ª", "2 ore: italiano (1ª ora), ora libera (2ª ora), "
          "storia (3ª ora)" in r, r)
    check("entrata alla seconda: fisica alla 2ª", "fisica, alla 2ª ora" in chiedi(giorno="martedì", materia="fisica"))
    scrivi(ORARIO)

    print("--- 6. un file che non va ---")
    for descrizione, contenuto, nel_messaggio in (
        ("JSON rotto", "{non e' json", "non si legge"),
        ("senza 'giorni'", json.dumps({"lunedi": []}), "manca la sezione"),
        ("un giorno che non esiste", json.dumps({"giorni": {"lunedo": ["storia"]}}), "«lunedo»"),
        ("ore che non sono un elenco", json.dumps({"giorni": {"lunedi": "storia"}}), "non sono un elenco"),
        ("una materia che non e' testo", json.dumps({"giorni": {"lunedi": [3]}}), "non sono un elenco"),
        ("nessun giorno", json.dumps({"giorni": {"lunedi": ["", ""]}}), "nemmeno un giorno"),
    ):
        O.PERCORSO.write_text(contenuto, encoding="utf-8")
        try:
            r = chiedi(giorno="domani")
            check(f"{descrizione}: una frase", r.startswith("Non ho l'orario") and nel_messaggio in r, r)
        except Exception as e:
            check(f"{descrizione}: una frase, non un'eccezione", False, repr(e))
    O.PERCORSO.unlink()
    r = chiedi()
    check("il file che manca: lo dice, col suo nome", r.startswith("Non ho l'orario") and "config/orario.json" in r, r)
    scrivi(ORARIO)
    check("riscritto, vale subito: si rilegge a ogni domanda", chiedi(giorno="domani").startswith("Domani, giovedì"))

    print("--- 7. il file vero ---")
    try:
        vero = O.carica(_VERO)
        check("config/orario.json si legge", bool(vero), f"({len(vero)} giorni)")
        sconosciute = [m for ore in vero.values() for m in ore if m and O.materia_da(m, vero) != m]
        check("ogni sua materia si ritrova per nome", not sconosciute, str(sconosciute))
    except O.OrarioError as e:
        check("config/orario.json si legge", False, str(e))

    print("--- 8. main.py, il prompt e gli elenchi ---")
    sorgente = Path("main.py").read_text(encoding="utf-8")
    check("main.py importa lo strumento da actions.orario", "from actions.orario" in sorgente)
    elenco = next(n for n in ast.parse(sorgente).body if isinstance(n, ast.Assign)
                  and getattr(n.targets[0], "id", "") == "TOOL_DECLARATIONS")
    dichiarazioni = {d["name"]: d for d in ast.literal_eval(elenco.value)}
    dichiarazione = dichiarazioni.get("orario")
    check("la dichiarazione c'e'", dichiarazione is not None)
    if dichiarazione is not None:
        parametri = dichiarazione["parameters"]
        check("con giorno e materia, nessuno obbligatorio", set(parametri["properties"]) == {"giorno", "materia"}
              and "required" not in parametri)
        check("e dice che non sa le campanelle", "campanelle" in dichiarazione["description"])
    check("classeviva rimanda a orario per le materie del giorno", "`orario`" in dichiarazioni["classeviva"]["description"])
    tabella_main = sorgente[sorgente.index("    def _semplici(self)"):sorgente.index("    def _speciali(self)")]
    check("main lo esegue", '"orario": lambda a: orario(a, player=ui)' in tabella_main)
    from core import errori_tool, lezioni  # noqa: E402
    check("si riprova da solo: e' di sola lettura", "orario" in errori_tool._SOLO_LETTURA)
    check("e' fra i PURI: dopo di lui la voce dell'utente vale ancora", "orario" in lezioni.PURI)
    prompt = Path("core/prompt.txt").read_text(encoding="utf-8")
    check("il prompt lo spiega", "\norario:" in prompt)
    check("e il file vero e' protetto dalle prove", "config/orario.json" in Path("run_tests.py").read_text(encoding="utf-8"))
finally:
    O.PERCORSO = _VERO
    shutil.rmtree(_PROVE, ignore_errors=True)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
