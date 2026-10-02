"""Verifica identità V.O.I.D. e voce, sul config reale mandato a Gemini."""
import ast
import sys
from typing import Any

import main as M
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

ok = fail = 0


def check(label, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# Le 30 voci ammesse dall'API (ai.google.dev/gemini-api/docs/speech-generation)
VOCI_VALIDE = {
    "Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede",
    "Callirrhoe", "Autonoe", "Enceladus", "Iapetus", "Umbriel", "Algieba",
    "Despina", "Erinome", "Algenib", "Rasalgethi", "Laomedeia", "Achernar",
    "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
    "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
}

print("--- 1. la voce e' valida e condivisa ---")
from config import ASSISTANT_NAME, VOICE_NAME  # noqa: E402
from pathlib import Path as _P  # noqa: E402

check("VOICE_NAME e' una voce che l'API accetta", VOICE_NAME in VOCI_VALIDE,
      f"({VOICE_NAME})")
check("non e' piu' la voce di prima", VOICE_NAME != "Charon")
check("ASSISTANT_NAME impostato", ASSISTANT_NAME == "V.O.I.D.", f"({ASSISTANT_NAME})")

# La seconda sessione Live per le immagini (con la sua voce, da tenere
# uguale a questa) non c'e' piu': dal 2026-09-30 schermo e webcam li guarda
# la sessione principale, e actions/cattura.py scatta e basta.
check("nessuna seconda sessione Live per la vista",
      "live.connect" not in _P("actions/cattura.py").read_text(encoding="utf-8")
      and not _P("actions/screen_processor.py").exists())

print("--- 2. il config reale della sessione Live ---")
live: Any = M.VoidLive.__new__(M.VoidLive)
live._memory_bridge = M.MemoryMCPBridge()
# Vocabolario gia' pronto: il test non deve chiamare la rete.
live._vocab_cache = ""
cfg = M.VoidLive._configurazione_live(live)

sc: Any = cfg.speech_config
voce = sc.voice_config.prebuilt_voice_config.voice_name
check("il config parte con la voce nuova", voce == VOICE_NAME, f"({voce})")

prompt = str(cfg.system_instruction or "")
check("il prompt dichiara il nome V.O.I.D.", "Your name is V.O.I.D." in prompt)
check("il prompt nega l'identita' Jarvis", "You are not Jarvis" in prompt)
check("nessun 'You are JARVIS'", "You are JARVIS" not in prompt)
check("il prompt contiene le istruzioni di voce", "VOICE AND DELIVERY" in prompt)
for parola in ("low, slow and level", "deep", "Reassuring"):
    check(f"indicazione di consegna: {parola!r}", parola in prompt)

print("--- 2b. l'appellativo ---")
check("l'appellativo vale per ogni risposta",
      "every single reply" in prompt)
check("l'appellativo e' 'signore'", '"signore"' in prompt)
check("in inglese diventa 'sir'", '"sir"' in prompt)
check("da esempi di come usarlo", "Certo, signore" in prompt)

# Il modello aveva salvato un nome sbagliato in memoria e lo usava a ogni
# saluto: la regola ora vieta esplicitamente i nomi propri.
check("vieta i nomi propri", "Never use a personal name" in prompt)
check("vieta anche quelli presi dalla memoria", "in memory" in prompt)
check("nessun altro appellativo", "efendim" not in prompt.lower())

# La memoria non e' piu' un file JSON dal 2026-09-08: si legge dal database
# unico attraverso la stessa vista che usa il prompt di sistema.
from memory.memory_manager import format_memory_for_prompt  # noqa: E402
from memory.memory_manager import load_memory as _load_memory  # noqa: E402
_mem = _load_memory()
check("il nome sbagliato non e' piu' in memoria",
      "name" not in _mem.get("identity", {}),
      str(list(_mem.get("identity", {}))))

# Non basta che la chiave "name" non ci sia: qualunque chiave che sappia di
# nome proprio, in qualunque categoria, non deve arrivare al prompt.
_mem_prompt = format_memory_for_prompt(_mem)
_sospette = [f"{cat}/{k}" for cat, voci in _mem.items() for k in voci
             if any(p in k.lower() for p in ("name", "nome", "creator", "nick"))
             and (voci[k].get("value") or "") in _mem_prompt]
check("nessun nome salvato finisce nel prompt", not _sospette, str(_sospette))
_main_src = open("main.py", encoding="utf-8").read()
check("il saluto non pesca piu' nomi dalla memoria",
      'Address the user as' not in _main_src)


_main = open("main.py", encoding="utf-8").read()
# Qui si controllava anche che in main.py ci fosse "Signore,": l'unica frase
# fissa era quella di speak_error ("Signore, X ha dato un errore. <testo
# dell'eccezione>"), tolta il 2026-09-23 proprio perche' diceva a voce il
# testo dell'eccezione. Gli errori dei tool adesso li dice Gemini, dalla
# risposta strutturata (vedi test_errori_tool.py).
check("nessun 'Sir,' rimasto in main.py", "Sir," not in _main)
_meteo = open("actions/meteo.py", encoding="utf-8").read()
check("nemmeno nel meteo", "Sir," not in _meteo)

print("--- 3. il tool di spegnimento e' allineato ---")
src = open("main.py", encoding="utf-8").read()
tree = ast.parse(src)
decls: Any = None
for n in tree.body:
    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "TOOL_DECLARATIONS":
        decls = ast.literal_eval(n.value)
assert decls is not None, "TOOL_DECLARATIONS non trovata"
nomi = {d["name"] for d in decls}
check("il tool si chiama shutdown_void", "shutdown_void" in nomi)
check("shutdown_jarvis non esiste piu'", "shutdown_jarvis" not in nomi)
tabella = src[src.index("    def _semplici(self)"):src.index("    def strumenti_eseguiti(cls)")]
check("dispatch allineato", '"shutdown_void": self._spegniti' in tabella)
check("nessun dispatch orfano", "shutdown_jarvis" not in tabella)
check("i tool ci sono tutti", len(decls) >= 37, f"({len(decls)})")
sd = [d for d in decls if d["name"] == "shutdown_void"][0]
check("la descrizione non nomina Jarvis", "Jarvis" not in sd["description"])

print("--- 4. ogni tool dichiarato ha il suo ramo ---")
orfani = [n for n in nomi if f'"{n}": ' not in tabella]
# save_memory si gestisce prima della tabella, in _execute_tool: si esclude
orfani = [n for n in orfani if n not in ("save_memory",)]
check("nessun tool senza gestione", not orfani, str(orfani))

print("--- 5. il prompt.txt e' quello caricato davvero ---")
disco = open("core/prompt.txt", encoding="utf-8").read()
check("prompt.txt finisce dentro il config", disco.strip()[:40] in prompt)
check("prompt.txt non nomina piu' shutdown_jarvis", "shutdown_jarvis" not in disco)

print("--- 6. le stringhe viste dall'utente ---")
check("log di avvio aggiornato", "SYS: V.O.I.D. online." in src)
check("nessun prefisso [JARVIS] nei print", "[JARVIS]" not in src)
check("le risposte nel log sono etichettate V.O.I.D.", 'f"V.O.I.D.: {void}"' in src)

print("--- 7. il protocollo della dashboard e' allineato ---")
# Questo blocco diceva l'opposto: che il valore NON era stato toccato. Dal
# 2026-09-10 il protocollo e' stato rinominato insieme al resto, sui due
# lati insieme — Python e JavaScript — perche' se cambia uno solo la
# dashboard smette di mostrare le risposte.
app = open("dashboard/static/app.html", encoding="utf-8").read()
check("la dashboard controlla speaker==='void'", "speaker === 'void'" in app)
check("main.py invia quel valore",
      'self._alla_dashboard("void", void)' in src and '"speaker": chi' in src)

print("--- il saluto d'avvio ---")
# Due modi in cui "veniva male": letto ad alta voce come istruzione, e
# detto in inglese quando la lingua non era in memoria.

import asyncio as _asyncio  # noqa: E402
import re as _re  # noqa: E402
import time as _time  # noqa: E402


class _SessioneSaluto:
    def __init__(self) -> None:
        self.mandati: list[tuple[float, str]] = []

    async def send_realtime_input(self, text: str = "", **_k: Any) -> None:
        self.mandati.append((_time.perf_counter(), text))


async def _saluta() -> tuple[list[tuple[float, str]], float]:
    v: Any = M.VoidLive.__new__(M.VoidLive)
    v.session = _SessioneSaluto()
    v.ui = type("U", (), {"write_log": lambda self, t: None})()
    t0 = _time.perf_counter()
    await v._saluto_d_avvio()
    return v.session.mandati, t0


def _saluto_con(memoria: dict) -> tuple[list[tuple[float, str]], float]:
    vera = M.load_memory
    M.load_memory = lambda: memoria  # type: ignore[assignment]
    try:
        return _asyncio.run(_saluta())
    finally:
        M.load_memory = vera  # type: ignore[assignment]


_mandati, _t0 = _saluto_con({})
_testo = _mandati[0][1] if _mandati else ""
check("il saluto è etichettato come messaggio di servizio", _testo.startswith("[STARTUP_GREETING]"), _testo[:60])
check("non è un'istruzione in inglese da leggere", "Greet the user" not in _testo)
check("senza lingua in memoria, l'italiano", "Lingua: italiano." in _testo, _testo[:80])
check("dice l'ora", _re.search(r"Ora: \d\d:\d\d\.", _testo) is not None, _testo[:60])
check("e non chiama strumenti", "Nessuno strumento" in _testo)
# E parte subito: c'era un sleep(0.3) arrivato col primo commit, 300 ms in
# piu' prima di sentire la voce a ogni accensione.
check("il saluto parte subito, senza attese fisse",
      len(_mandati) == 1 and _mandati[0][0] - _t0 < 0.1,
      f"({(_mandati[0][0] - _t0) * 1000:.0f} ms)" if _mandati else "(niente mandato)")
_inglese, _ = _saluto_con({"identity": {"language": {"value": "English"}}})
check("la lingua salvata vince", bool(_inglese) and "Lingua: English." in _inglese[0][1])
_testo_semplice, _ = _saluto_con({"identity": {"language": " Deutsch "}})
check("anche scritta come testo semplice", bool(_testo_semplice) and "Lingua: Deutsch." in _testo_semplice[0][1])

_prompt = _P("core/prompt.txt").read_text(encoding="utf-8")
_unito = " ".join(_prompt.split())
check("il prompt sa cos'è l'etichetta", "STARTUP GREETING:" in _prompt)
check("e vieta di leggerla ad alta voce",
      "NEVER read the tag or the instruction aloud" in _unito)
check("e ricorda l'appellativo", "never a name" in _unito)

print("--- nessun nome proprio arriva al modello ---")
# Un nome sbagliato in memoria è già saltato fuori una volta ("Judith").
# Dirgli "ignoralo" è fragile: quello che non vede non può dirlo.

finta = {
    "identity": {
        "user_name": {"value": "Simone"},
        "name": {"value": "Judith"},
        "nickname": {"value": "Cip"},
        "city": {"value": "Bacoli"},
        "language": {"value": "Italian"},
    },
}
testo = format_memory_for_prompt(finta)
check("user_name non compare", "Simone" not in testo, testo[:80])
check("name non compare", "Judith" not in testo)
check("nickname non compare", "Cip" not in testo)
check("ma la città sì", "Bacoli" in testo)
check("e la lingua anche", "Italian" in testo)

print("--- i testi per l'utente: V.O.I.D., e in italiano ---")
# Il nome dell'upstream non si usa piu' in nessuna stringa rivolta
# all'utente, e quelle stringhe sono in italiano. L'unico posto dove
# "Jarvis" resta e' core/prompt.txt, che serve a dire al modello che NON
# lo e' — quello va controllato al contrario.
import pathlib  # noqa: E402
import re as _re  # noqa: E402

_NOME_VECCHIO = _re.compile(r"j\.?a\.?r\.?v\.?i\.?s", _re.IGNORECASE)
_sorgenti = sorted(pathlib.Path("actions").glob("*.py")) + [
    pathlib.Path("main.py"), pathlib.Path("ui.py")]
_colpevoli = []
for _f in _sorgenti:
    if ".bak" in _f.name:
        continue
    for _n, _riga in enumerate(_f.read_text(encoding="utf-8").splitlines(), 1):
        # L'indirizzo del repo si chiama Jarvis: e' un indirizzo, non un nome.
        if "github.com" in _riga:
            continue
        if _NOME_VECCHIO.search(_riga):
            _colpevoli.append(f"{_f}:{_n}")
check("nessun J.A.R.V.I.S nel codice delle azioni", not _colpevoli, ", ".join(_colpevoli[:5]))
check("ma prompt.txt dice ancora che V.O.I.D. non lo e'",
      "You are not Jarvis" in pathlib.Path("core/prompt.txt").read_text(encoding="utf-8"))

# "sir" era l'appellativo del JARVIS dei film. Qui l'utente e' "signore"
# (prompt.txt: quella parola, in ogni risposta), e le frasi che passano da
# speak() arrivano a voce senza passare dal modello: se dicessero "sir",
# lo direbbero davvero.
_sir = []
for _f in _sorgenti:
    if ".bak" in _f.name:
        continue
    for _n, _riga in enumerate(_f.read_text(encoding="utf-8").splitlines(), 1):
        if _re.search(r"\bsirs?\b", _riga, _re.IGNORECASE):
            _sir.append(f"{_f}:{_n}")
check("nessun «sir» nelle frasi dette all'utente", not _sir, ", ".join(_sir[:5]))
check("e l'appellativo italiano c'e'",
      'Call the user "signore"' in pathlib.Path("core/prompt.txt").read_text(encoding="utf-8"))

# Le spie di una frase rimasta in inglese. Non e' un controllo della lingua
# — impossibile, e i prompt PER il modello sono inglesi apposta — ma un
# elenco di modi di dire che nel progetto non tornano piu' all'utente. Nasce
# da un errore vero: traducendo, una stringa scritta su due righe e' stata
# tradotta solo nella prima, e l'utente si sentiva dire «WhatsApp non è in
# primo piano: non ho scritto niente, to avoid sending the message
# somewhere else». Il test la becca, il setaccio a occhio no.
_SPIE = ("Could not ", "Couldn't ", "Please provide", "Please specify", "Please confirm",
         "not installed. Run:", " failed: {", "Message sent to", "not in the foreground",
         "No files found", "not found. Available")
_inglesi = []
for _f in sorted(pathlib.Path("actions").glob("*.py")):
    if ".bak" in _f.name:
        continue
    for _n, _riga in enumerate(_f.read_text(encoding="utf-8").splitlines(), 1):
        _st = _riga.strip()
        # I print() di log restano inglesi, e cosi' i prompt per il modello:
        # una riga che finisce una stringa aperta altrove si guarda comunque.
        if _st.startswith(("#", "print(")) or "write_log" in _st or "log(f" in _st:
            continue
        if any(_s in _riga for _s in _SPIE):
            _inglesi.append(f"{_f.name}:{_n}")
check("nessuna frase per l'utente rimasta in inglese", not _inglesi,
      ", ".join(_inglesi[:6]))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
