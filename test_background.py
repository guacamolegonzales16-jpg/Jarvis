"""
test_background.py
-------------------
Verifica che le attività lanciate in sottofondo non possano sparire.

asyncio tiene solo un riferimento debole alle attività: chi lancia e
dimentica sta consegnando il proprio lavoro al raccoglitore di memoria.
Per un promemoria che aspetta un'ora, sparire vuol dire non suonare —
senza un errore, senza una riga di log, senza nulla.

Uso:
    python test_background.py
"""

from __future__ import annotations

import ast
import asyncio
import gc
import io
import sys
import time
from contextlib import redirect_stdout

from core.background import in_sottofondo, quante_vive
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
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


# ── 1. l'attività resta in vita ──────────────────────────────────────────

async def prova_riferimenti() -> tuple[bool, bool, int, int]:
    finita = False

    async def lenta() -> None:
        nonlocal finita
        await asyncio.sleep(0.05)
        finita = True

    prima = quante_vive()
    in_sottofondo(lenta(), "lenta")      # nessuno tiene il risultato
    durante = quante_vive()

    # Il caso che conta: il raccoglitore passa mentre l'attività dorme.
    gc.collect()
    trattenuta = quante_vive() > prima

    await asyncio.sleep(0.2)
    return finita, trattenuta, durante - prima, quante_vive() - prima


print("--- 1. quello che si lancia non svanisce ---")
finita, trattenuta, aperte, residue = asyncio.run(prova_riferimenti())
check("l'attività viene registrata", aperte == 1, f"({aperte})")
check("sopravvive al raccoglitore di memoria", trattenuta)
check("arriva davvero in fondo", finita)
check("a fine corsa si toglie di mezzo", residue == 0, f"({residue} residue)")


# ── 2. i guasti si vedono ────────────────────────────────────────────────

async def prova_errore() -> str:
    async def scoppia() -> None:
        raise ValueError("qualcosa è andato storto")

    buf = io.StringIO()
    with redirect_stdout(buf):
        in_sottofondo(scoppia(), "prova-guasto")
        await asyncio.sleep(0.05)
    return buf.getvalue()


print("--- 2. un'attività che va in errore non muore in silenzio ---")
uscita = asyncio.run(prova_errore())
check("il guasto viene stampato", "ValueError" in uscita, uscita.strip()[:70])
check("dice quale attività era", "prova-guasto" in uscita)
check("riporta il messaggio", "storto" in uscita)


async def prova_annullata() -> str:
    async def dorme() -> None:
        await asyncio.sleep(10)

    buf = io.StringIO()
    with redirect_stdout(buf):
        t = in_sottofondo(dorme(), "dormiente")
        await asyncio.sleep(0)
        t.cancel()
        await asyncio.sleep(0.05)
    return buf.getvalue()


print("--- 3. chiudere non è un guasto ---")
check("annullare non stampa errori", asyncio.run(prova_annullata()).strip() == "",
      asyncio.run(prova_annullata()).strip()[:60])


# ── 4. nessuno lancia più attività allo sbaraglio ────────────────────────

print("--- 4. nel codice non restano attività orfane ---")

SORGENTI = ("main.py", "dashboard/server.py",
            "ui.py")


def create_task_nudi(percorso: str) -> list[int]:
    """Righe con asyncio.create_task(...) senza tenerne il risultato."""
    with open(percorso, encoding="utf-8") as f:
        albero = ast.parse(f.read())
    righe = []
    for nodo in ast.walk(albero):
        # Solo le chiamate "a vuoto": se il risultato viene assegnato o
        # atteso, il riferimento c'e' gia'.
        if not isinstance(nodo, ast.Expr) or not isinstance(nodo.value, ast.Call):
            continue
        f_ = nodo.value.func
        if (isinstance(f_, ast.Attribute) and f_.attr == "create_task"
                and isinstance(f_.value, ast.Name) and f_.value.id == "asyncio"):
            righe.append(nodo.lineno)
    return righe


for percorso in SORGENTI:
    righe = create_task_nudi(percorso)
    check(f"{percorso}: nessuna create_task orfana", righe == [], str(righe))


def conta_avvii(percorso: str, metodo: str) -> int:
    with open(percorso, encoding="utf-8") as f:
        testo = f.read()
    return testo.count(f"self.{metodo}()")


print("--- 5. il consumatore dei comandi è uno solo ---")
# Girava sia per tutta la vita del programma sia dentro ogni sessione:
# due consumatori sulla stessa coda, e i comandi del telefono finivano
# all'uno o all'altro a caso.
avvii = conta_avvii("main.py", "_process_dashboard_commands")
check("avviato una volta sola", avvii == 1, f"({avvii} avvii)")

print("--- 6. nessun comando puo' restare appeso per sempre ---")
# V.O.I.D. lancia comandi di sistema per quasi tutto, e nessuno aveva un
# limite di tempo. Un comando che non torna piu' non e' lentezza: e' un
# thread dell'esecutore che non si libera. Bastano pochi comandi bloccati
# — una finestra di conferma che nessuno vede, WMI che non risponde —
# perche' V.O.I.D. smetta di rispondere restando apparentemente vivo.
import subprocess  # noqa: E402

import main as M  # noqa: E402

check("la patch su subprocess.run e' attiva",
      subprocess.run.__name__ == "_run_con_limite", subprocess.run.__name__)
check("e vale su qualunque sistema, non solo Windows",
      "_platform.system()" not in
      " ".join(open("main.py", encoding="utf-8").read()
               .split("TIMEOUT_COMANDI_S")[0].splitlines()[-6:]))
check("anche check_output e' protetto",
      subprocess.check_output.__name__ == "_check_output_con_limite")
check("il limite e' dichiarato e ragionevole",
      60 <= getattr(M, "TIMEOUT_COMANDI_S", 0) <= 600,
      str(getattr(M, "TIMEOUT_COMANDI_S", None)))

# Un comando che dorme piu' del limite deve morire, non aspettare.
t0 = time.perf_counter()
try:
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Start-Sleep -Seconds 30"],
                   capture_output=True, timeout=1.5)
    scaduto = False
except subprocess.TimeoutExpired:
    scaduto = True
durata = time.perf_counter() - t0
check("un comando bloccato viene interrotto", scaduto, f"({durata:.1f}s)")
check("e non aspetta la fine", durata < 6.0, f"({durata:.1f}s)")

# I comandi normali non devono accorgersi di niente.
esito = subprocess.run(["powershell", "-NoProfile", "-Command", "2+2"],
                       capture_output=True)
check("i comandi normali passano come prima",
      esito.returncode == 0 and b"4" in esito.stdout, str(esito.stdout[:20]))

# E chi vuole aspettare per davvero puo' dirlo.
esito = subprocess.run(["powershell", "-NoProfile", "-Command", "1"],
                       capture_output=True, timeout=None)
check("chi passa timeout=None resta senza limite", esito.returncode == 0)


print("--- 6b. la patch di Popen aggiunge, non toglie ---")
# La patch serve a non far comparire finestre di terminale. Prima buttava
# anche via lo `startupinfo` di chi chiama, che su Windows e' il modo di
# dire come deve nascere il processo (quale finestra, quali handle, quale
# titolo): una libreria che lo passa — pywin32, playwright, ffmpeg, gli
# appunti — si trovava cambiata la richiesta in silenzio.
if sys.platform == "win32":
    check("la patch su Popen e' attiva", subprocess.Popen.__name__ == "_PopenSenzaFinestra",
          subprocess.Popen.__name__)
    # Il corpo della funzione, non il file: il commento sopra racconta la
    # riga tolta, ed e' giusto che la nomini.
    import inspect as _inspect  # noqa: E402

    _corpo = _inspect.getsource(M._PopenSenzaFinestra.__init__)
    check("lo startupinfo non viene piu' buttato", "startupinfo" not in _corpo, _corpo.strip())

    mio = subprocess.STARTUPINFO()
    mio.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    mio.wShowWindow = 0                       # SW_HIDE
    visti: dict[str, object] = {}
    _PopenVero = M._PopenSenzaFinestra.__bases__[0]
    _vero_init = _PopenVero.__init__

    def _spia(self, args, *a, **kw):           # noqa: ANN001, ANN002, ANN003, ANN202
        visti.update(kw)
        visti["posizionali"] = a
        return _vero_init(self, args, *a, **kw)

    _PopenVero.__init__ = _spia                # type: ignore[assignment]
    try:
        p = subprocess.Popen(["powershell", "-NoProfile", "-Command", "1"],
                             stdout=subprocess.PIPE, startupinfo=mio)
        p.communicate(timeout=30)
    finally:
        _PopenVero.__init__ = _vero_init       # type: ignore[assignment]
    check("lo startupinfo di chi chiama arriva a Popen", visti.get("startupinfo") is mio)
    check("e la finestra resta comunque esclusa",
          bool(int(visti.get("creationflags", 0)) & subprocess.CREATE_NO_WINDOW),  # type: ignore[arg-type]
          str(visti.get("creationflags")))

    # La firma vera di Popen ha bufsize, executable, stdin... posizionali:
    # `(self, args, **kw)` li rifiutava con un TypeError, e a rompersi
    # sarebbe stata una libreria, solo dentro V.O.I.D.
    try:
        p = subprocess.Popen(["powershell", "-NoProfile", "-Command", "1"], 0, None,
                             None, subprocess.PIPE)
        p.communicate(timeout=30)
        posizionali_ok = True
    except TypeError as e:
        posizionali_ok = False
        print(f"       ({e})")
    check("gli argomenti posizionali di Popen passano ancora", posizionali_ok)
else:
    print("  (non Windows: la patch di Popen non si applica)")


print("--- 7. tutti i moduli delle azioni si importano ---")
# Sono importati all'avvio apposta: un errore in uno di loro deve
# comparire adesso, non la prima volta che l'utente chiede quella cosa.
import importlib  # noqa: E402
import pathlib  # noqa: E402

moduli = sorted(f.stem for f in pathlib.Path("actions").glob("*.py")
                if f.stem != "__init__")
rotti = []
for nome in moduli:
    try:
        importlib.import_module(f"actions.{nome}")
    except Exception as e:
        rotti.append(f"{nome}: {type(e).__name__} {e}")
check(f"tutti e {len(moduli)} si importano", not rotti, "; ".join(rotti)[:120])

nucleo = sorted(f.stem for f in pathlib.Path("core").glob("*.py")
                if f.stem != "__init__")
rotti = []
for nome in nucleo:
    try:
        importlib.import_module(f"core.{nome}")
    except Exception as e:
        rotti.append(f"{nome}: {type(e).__name__} {e}")
check(f"e tutti e {len(nucleo)} moduli di core", not rotti, "; ".join(rotti)[:120])

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
