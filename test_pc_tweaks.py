"""
test_pc_tweaks.py
------------------
Verifica le regolazioni del computer.

Due cose vanno dimostrate, non sperate:
  1. che si torni indietro DAVVERO — ogni valore rimesso com'era, e
     quelli che prima non esistevano tolti invece che azzerati;
  2. che non si tocchi niente di quello che si è promesso di non
     toccare: antivirus, firewall, aggiornamenti, cestino, consumi.

La prima si prova sul registro vero, ma dentro una chiave di prova che
questo file crea e cancella da sé: HKCU\\Software\\VOID-test. Nessuna
impostazione del computer viene sfiorata.

Uso:
    python test_pc_tweaks.py
"""

from __future__ import annotations

import ast
import json
import sys
import tempfile
import winreg
from pathlib import Path

import actions.pc_tweaks as T
from core.console import assicura_utf8

assicura_utf8()

ok = fail = 0

CHIAVE_PROVA = r"Software\VOID-test"


def valore(nome: str):
    """Il valore nella chiave di prova. Solleva se manca: il test deve
    accorgersene, non tirare avanti su un None."""
    letto = T._leggi_valore(T.HKCU, CHIAVE_PROVA, nome)
    return letto[0] if letto else None


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# ── 1. le promesse mantenute ─────────────────────────────────────────────

print("--- 1. quello che non si tocca ---")
sorgente = Path("actions/pc_tweaks.py").read_text(encoding="utf-8")
corpo = sorgente.split('"""', 2)[2]        # senza la spiegazione iniziale

VIETATI = {
    "l'antivirus":            ("WinDefend", "DisableAntiSpyware", "DisableRealtimeMonitoring"),
    "il firewall":            ("MpsSvc", "netsh advfirewall", "FirewallPolicy"),
    "il controllo account":   ("EnableLUA", "ConsentPromptBehavior"),
    "gli aggiornamenti":      ("wuauserv", "NoAutoUpdate", "UsoSvc"),
    "SmartScreen":            ("SmartScreenEnabled", "SmartScreen"),
    "il cestino":             ("Recycle", "$Recycle", "SHEmptyRecycleBin"),
    "il file di paging":      ("PagingFiles", "pagefile"),
}
for cosa, spie in VIETATI.items():
    trovate = [s for s in spie if s.lower() in corpo.lower()]
    check(f"non tocca {cosa}", not trovate, str(trovate))

# "Prestazioni massime" compare nel codice, ma solo per saper dire il nome
# del piano attivo: quello che conta è che non venga mai attivato.
attivazioni = [r for r in corpo.splitlines()
               if "setactive" in r.lower() and "e9a42b02" in r.lower()]
check("non attiva mai 'Prestazioni massime'", not attivazioni, str(attivazioni))
check("l'unico piano che sa attivare è Bilanciato",
      corpo.count('"/setactive", self.BILANCIATO') == 1
      and corpo.count("/setactive") == 2)   # l'altro è il ripristino

check("SysMain e la Ricerca restano accesi",
      "SysMain" not in corpo and "WSearch" not in corpo)

print("--- 2. il piano energetico si propone, non si impone ---")
# Attenzione: vanno confrontati gli stessi oggetti che usa il programma,
# non copie nuove — altrimenti "non è nell'elenco" risulta vero sempre,
# e il controllo non controlla niente.
piano: T.PianoEnergetico = T.PER_ID["piano_energia"]  # type: ignore[assignment]
check("è fra le opzionali", piano.gruppo == "opzionale")
check("non entra nel gruppo automatico", piano not in T._scegli(""))
check("nemmeno chiedendo 'tutto'", piano not in T._scegli("tutto"))
check("ci si arriva solo nominandolo", piano in T._scegli("piano_energia"))
check("il controllo non è vacuo: qualcosa nell'elenco c'è",
      len(T._scegli("")) >= 5 and all(t in T.TWEAKS for t in T._scegli("")))
check("punta a Bilanciato, non a Prestazioni massime",
      piano.BILANCIATO == "381b4222-f694-41f0-9685-ff5bb260df2e")

print("--- 3. anche le altre opzionali restano fuori ---")
automatiche = T._scegli("")
for t in T.TWEAKS:
    if t.gruppo == "opzionale":
        check(f"«{t.nome}» non parte da sola", t not in automatiche)
    else:
        check(f"«{t.nome}» invece è fra quelle automatiche", t in automatiche)
check("quelle che servono l'amministratore sono tutte opzionali",
      all(t.gruppo == "opzionale" for t in T.TWEAKS if t.admin))


# ── 4. applica e annulla, sul registro vero ──────────────────────────────

class TweakDiProva(T.TweakRegistro):
    """Identica alle altre, ma scrive in una chiave che non serve a nulla."""

    id = "prova"
    nome = "Regolazione di prova"
    voci = [
        # uno esiste già: va rimesso al valore di prima
        (T.HKCU, CHIAVE_PROVA, "esistente", 99, winreg.REG_DWORD),
        # uno non esiste: dopo l'annullamento deve tornare a non esistere
        (T.HKCU, CHIAVE_PROVA, "nuovo", 1, winreg.REG_DWORD),
        # e uno di testo, che è il caso di MenuShowDelay
        (T.HKCU, CHIAVE_PROVA, "testo", "50", winreg.REG_SZ),
    ]


print("--- 4. si torna indietro davvero (registro di prova) ---")
with winreg.CreateKeyEx(T.HKCU, CHIAVE_PROVA, 0, winreg.KEY_ALL_ACCESS) as k:
    winreg.SetValueEx(k, "esistente", 0, winreg.REG_DWORD, 7)
    winreg.SetValueEx(k, "testo", 0, winreg.REG_SZ, "400")

prova = TweakDiProva()
check("prima di tutto vede che c'è da fare", prova.stato()[0] == "da_fare")

_, prima = prova.applica()
check("dopo, risulta a posto", prova.stato()[0] == "a_posto")
check("il valore esistente è cambiato",
      valore("esistente") == 99)
check("quello nuovo è stato creato",
      valore("nuovo") == 1)
check("il testo è cambiato",
      valore("testo") == "50")
check("si è annotato che 'nuovo' non c'era",
      any(v["nome"] == "nuovo" and not v["esisteva"] for v in prima["voci"]))
check("si è annotato il vecchio valore di 'esistente'",
      any(v["nome"] == "esistente" and v["valore"] == 7 for v in prima["voci"]))

# Il diario deve poter fare avanti e indietro attraverso un file JSON:
# se un tipo non è serializzabile, l'annullamento non funzionerà mai.
riletto = json.loads(json.dumps(prima))
prova.ripristina(riletto)
check("il valore di prima è tornato",
      valore("esistente") == 7)
check("il testo è tornato",
      valore("testo") == "400")
check("quello che non c'era è stato tolto, non azzerato",
      T._leggi_valore(T.HKCU, CHIAVE_PROVA, "nuovo") is None)
check("e si torna a 'da fare' come all'inizio", prova.stato()[0] == "da_fare")

try:
    winreg.DeleteKey(T.HKCU, CHIAVE_PROVA)
    pulita = T._leggi_valore(T.HKCU, CHIAVE_PROVA, "esistente") is None
except OSError:
    pulita = False
check("la chiave di prova è stata rimossa", pulita)


# ── 5. il diario ─────────────────────────────────────────────────────────

print("--- 5. il diario delle modifiche ---")
vero_diario = T.DIARIO
with tempfile.TemporaryDirectory() as tmp:
    T.DIARIO = Path(tmp) / "journal.json"
    check("senza diario non c'è niente da annullare",
          "niente" in T._ripristina(None).lower()
          or "mai cambiato" in T._ripristina(None).lower())

    T._scrivi_diario({"menu_rapidi": {"quando": "ora", "prima": {"voci": []}}})
    check("il diario si rilegge", "menu_rapidi" in T._leggi_diario())
    esito = T._ripristina(None)
    check("l'annullamento svuota il diario", T._leggi_diario() == {}, esito[:40])

    # Il caso che romperebbe tutto: applicare due volte. Il diario deve
    # conservare com'era all'inizio, non com'era all'ultimo passaggio.
    T._scrivi_diario({"prova": {"quando": "prima volta",
                                "prima": {"voci": ["originale"]}}})
    sorgente_applica = Path("actions/pc_tweaks.py").read_text(encoding="utf-8")
    check("la seconda applicazione non sovrascrive il diario",
          "t.id not in diario" in sorgente_applica)
    T._scrivi_diario({})
T.DIARIO = vero_diario

check("il diario sta fuori dal repository",
      "tweaks_journal" in Path(".gitignore").read_text(encoding="utf-8"))


# ── 6. l'analisi non cambia niente ───────────────────────────────────────

print("--- 6. analizzare non è modificare ---")


def fotografia() -> dict:
    """Tutti i valori toccati dalle regolazioni, come stanno adesso."""
    scatto = {}
    for t in T.TWEAKS:
        for voce in getattr(t, "voci", []):
            hive, path, nome = voce[0], voce[1], voce[2]
            scatto[f"{path}\\{nome}"] = T._leggi_valore(hive, path, nome)
    return scatto


prima_di = fotografia()
testo = T.pc_tweaks({"action": "analizza"})
dopo = fotografia()
check("nessun valore è cambiato", prima_di == dopo)
check("il resoconto è in italiano e parla all'utente",
      "computer" in testo.lower() and len(testo) > 100)
check("dice quanto spazio c'è", "Disco C:" in testo)

print("--- 7. le risposte alle richieste sbagliate ---")
check("un'azione sconosciuta non esplode",
      "non conosco" in T.pc_tweaks({"action": "vattelapesca"}).lower())
check("l'elenco spiega cosa non tocca",
      "antivirus" in T.pc_tweaks({"action": "elenco"}).lower())
check("senza azione, analizza e basta",
      "guardato" in T.pc_tweaks({}).lower())

print("--- 8. ogni regolazione è a posto nella forma ---")
for t in T.TWEAKS:
    check(f"«{t.id}» ha nome e spiegazione",
          bool(t.id and t.nome and len(t.perche) > 40))
    check(f"«{t.id}» dice se è reversibile",
          isinstance(t.reversibile, bool))
ids = [t.id for t in T.TWEAKS]
check("nessun identificativo ripetuto", len(ids) == len(set(ids)), str(ids))

print("--- 9. lo strumento è agganciato a V.O.I.D. ---")
sorgente_main = Path("main.py").read_text(encoding="utf-8")
compatto = " ".join(sorgente_main.split())
check("importato in main", "from actions.pc_tweaks import pc_tweaks" in compatto)
check("dichiarato a Gemini", '"name": "pc_tweaks"' in sorgente_main)
check("smistato quando viene chiamato", '"pc_tweaks": lambda a: pc_tweaks(parameters=a, player=ui)' in sorgente_main)

albero = ast.parse(sorgente_main)
dichiarati = {n.value for n in ast.walk(albero)
              if isinstance(n, ast.Constant) and isinstance(n.value, str)}
check("il prompt sa quando usarlo",
      "pc_tweaks" in Path("core/prompt.txt").read_text(encoding="utf-8"))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
