"""
test_conferma_azioni.py
-----------------------
Le azioni che non si disfano partono solo dopo un sì a voce dell'utente.

  1. la lista (core/azioni_irreversibili.py): cosa chiede conferma e cosa no;
  2. il giro completo lungo la strada vera (_tool_al_sicuro -> _execute_tool):
     domanda, sì, esecuzione, e una conferma vale una volta sola;
  3. cosa e' un sì: solo un sì chiaro, giudicato sulla frase intera;
  4. le interruzioni: un sì detto sopra la domanda non vale, un no sì;
  5. il silenzio: la richiesta scade, l'azione non parte, V.O.I.D. lo dice;
  6. due risposte ambigue: si lascia perdere;
  7. dati cambiati, modalita' autonoma dentro e fuori;
  8. il registro con data e ora di ogni richiesta e di ogni esito;
  9. l'uso normale non chiede niente e non aspetta niente;
 10. main.py: la voce che comincia, finisce o viene interrotta arriva alla
     conferma, e la scadenza arriva a Gemini.

Nessuna mail, nessun messaggio, nessuna app chiusa davvero: gli strumenti
sono finti.

    python test_conferma_azioni.py
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Prima di importare main: configurazione, ricordi, diario, registro dei
# tool e registro delle conferme in una cartella usa e getta.
import config as _config_vero  # noqa: E402

_PROVE = Path(tempfile.mkdtemp(prefix="void-conferma-"))
(_PROVE / "config").mkdir()
_config_vero._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
_config_vero._dimentica_cache()

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria_prova.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario_prova.db")

from core import registro_tool as _RT  # noqa: E402

_RT._registro = _RT.RegistroTool(_PROVE / "registro_prova.db")

from google.genai import types as T  # noqa: E402

import actions.impostazioni_pc as CS  # noqa: E402
import core.console as C  # noqa: E402
import main as M  # noqa: E402
from core import azioni_irreversibili as AI  # noqa: E402
from core import conferma as CF  # noqa: E402
from core import errori_tool as E  # noqa: E402

C.assicura_utf8()
CF.REGISTRO = _PROVE / "conferme.log"

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# La finestra in primo piano, finta e regolabile.
DAVANTI = {"h": 42, "processo": "notepad.exe", "titolo": "appunti.txt - Blocco note"}
AI._davanti = lambda: (DAVANTI["h"], DAVANTI["processo"], DAVANTI["titolo"])
# "Questa" per close_app senza nome: la stessa finta (la vera salta V.O.I.D., vedi test_finestre.py).
AI._app_davanti = lambda: (DAVANTI["h"], DAVANTI["processo"], DAVANTI["titolo"])


def davanti(processo: str, titolo: str, h: int = 42) -> None:
    DAVANTI.update(h=h, processo=processo, titolo=titolo)


# ══════════════════════════════════════════════════════════════════════
print("\n1. La lista delle azioni irreversibili")
# ══════════════════════════════════════════════════════════════════════
MAIL = {"action": "send", "to": "mario@esempio.it", "subject": "Riunione", "body": "Ci vediamo alle 5."}
irreversibili = [
    ("gmail", MAIL),
    ("gmail", {**MAIL, "action": "invia"}),
    ("send_message", {"receiver": "Marco", "message_text": "arrivo", "platform": "WhatsApp"}),
    ("calendar", {"action": "delete", "event_id": "2"}),
    ("calendar", {"action": "cancella", "query": "dentista"}),
    ("computer_settings", {"action": "close_app", "value": "Discord"}),
    ("computer_settings", {"action": "close_app"}),
    ("computer_settings", {"action": "close app", "value": "Word", "force": True}),
    ("computer_settings", {"action": "close_window"}),
    ("computer_settings", {"action": "close_tab"}),
    ("computer_settings", {"action": "restart"}),
    ("computer_settings", {"action": "shutdown"}),
    ("browser_control", {"action": "close_tab"}),
    ("browser_control", {"action": "close_all"}),
    ("computer_control", {"action": "hotkey", "keys": "alt+f4"}),
    ("computer_control", {"action": "hotkey", "keys": ["ctrl", "w"]}),
]
senza = [(t, a) for t, a in irreversibili if AI.trova(t, a) is None]
check(f"{len(irreversibili)} azioni irreversibili riconosciute", not senza, str(senza))
domande = [AI.trova(t, a) for t, a in irreversibili]
check("ognuna ha una domanda chiara che finisce con «Sì o no?»",
      all(d is not None and d.domanda.endswith("Sì o no?") for d in domande))
d = AI.trova("gmail", MAIL)
check("la domanda della mail dice a chi e che oggetto", d is not None and "mario@esempio.it" in d.domanda
      and "Riunione" in d.domanda, d.domanda if d else "")
d = AI.trova("computer_settings", {"action": "close_app", "value": "Word", "force": True})
check("chiudere forzando avvisa del lavoro perso", d is not None and "non salvato" in d.domanda)
d = AI.trova("computer_control", {"action": "hotkey", "keys": "alt+f4"})
check("Alt+F4 dice quale finestra chiude", d is not None and "Blocco note" in d.domanda, d.domanda if d else "")

innocue = [
    ("gmail", {"action": "inbox"}),
    ("gmail", {"action": "trash", "index": "2"}),            # si recupera per 30 giorni
    ("gmail", {"action": "send", "subject": "x"}),           # senza destinatario non parte
    ("calendar", {"action": "list"}),
    ("computer_settings", {"action": "volume_up"}),
    ("computer_settings", {"action": "minimize"}),
    ("computer_control", {"action": "click", "x": 1, "y": 2}),
    ("computer_control", {"action": "hotkey", "keys": "ctrl+c"}),
    ("computer_control", {"action": "type", "text": "ciao"}),
    ("browser_control", {"action": "go_to", "url": "https://esempio.it"}),
    ("spotify", {"action": "play"}),
    ("open_app", {"app_name": "Chrome"}),
    ("muovi_e_clicca", {"x": 1, "y": 1}),
    ("tiktok_control", {"action": "like"}),
]
davanti("winword.exe", "tesi.docx - Word")
innocue.append(("digita_testo", {"testo": "Ciao professore"}))
fermate = [(t, a) for t, a in innocue if AI.trova(t, a) is not None]
check("l'uso normale non chiede conferma (mouse, volume, lettura, testo in Word...)", not fermate, str(fermate))

davanti("whatsapp.root.exe", "WhatsApp")
check("digita_testo con WhatsApp davanti: è un invio, si chiede",
      AI.trova("digita_testo", {"testo": "arrivo"}) is not None)
davanti("chrome.exe", "(3) WhatsApp - Google Chrome")
check("anche WhatsApp Web nel browser", AI.trova("digita_testo", {"testo": "arrivo"}) is not None)
davanti("notepad.exe", "appunti.txt - Blocco note")

riprovabili = [f"{t}:{a.get('action')}" for t, a in irreversibili if E.ripetibile(t, a)]
check("nessuna azione irreversibile viene riprovata da sola (errori_tool)", not riprovabili, str(riprovabili))


# ── Controfigure ─────────────────────────────────────────────────────────


class _UI:
    muted = False

    def __init__(self) -> None:
        self.stati: list[str] = []
        self.righe: list[str] = []

    def set_state(self, s: str) -> None:
        self.stati.append(s)

    def write_log(self, t: str) -> None:
        self.righe.append(t)

    def silence_voice(self) -> None: ...

    def show_content(self, *_a) -> None: ...  # type: ignore[no-untyped-def]

    def wake_ack(self) -> None: ...


class _PonteFinto:
    declarations: list = []
    tool_names: set = set()

    def handles(self, _nome: str) -> bool:
        return False


class _Strumento:
    """Uno strumento finto: conta le chiamate e risponde."""

    def __init__(self, poi: str = "fatto") -> None:
        self.poi = poi
        self.chiamate: list[dict] = []

    def __call__(self, *_a: Any, parameters: dict | None = None, **_k: Any) -> str:
        self.chiamate.append(dict(parameters or {}))
        return self.poi


def void_per_strumenti() -> Any:
    v: Any = M.VoidLive.__new__(M.VoidLive)
    v.ui = _UI()
    v.session = None
    v._memory_bridge = _PonteFinto()
    v._autonomous_context = False
    v._passi_di_fila = 0
    v._corsie = {}
    v._scansione_attiva = False
    v._tool_in_volo = set()
    v._tool_annullati = set()
    v._spegnendo = False
    v._ascoltato_ora = ""
    return v


v = void_per_strumenti()


def prova(nome: str, args: dict) -> str:
    """Una tool_call lungo la strada vera; restituisce quello che torna a Gemini."""
    v._passi_di_fila = 0
    with contextlib.redirect_stdout(io.StringIO()):
        r = asyncio.run(v._tool_al_sicuro(T.FunctionCall(id="c1", name=nome, args=args)))
    contenuto = dict(r.response or {})
    return str(contenuto.get("result") or json.dumps(contenuto, ensure_ascii=False))


def domanda_detta() -> None:
    """V.O.I.D. fa la domanda e la finisce (in main.py: audio in arrivo, fine della riproduzione)."""
    CF.voce_in_arrivo()
    CF.voce_finita()


def risponde(*pezzi: str) -> None:
    """L'utente risponde a voce; la trascrizione arriva a pezzi, come dalla Live API."""
    for p in pezzi:
        CF.concedi(p, "voce")


def pulisci() -> None:
    CF.annulla()


# ══════════════════════════════════════════════════════════════════════
print("\n2. Il giro completo: domanda, sì, esecuzione")
# ══════════════════════════════════════════════════════════════════════
M.gmail_control = posta = _Strumento("Inviata a mario@esempio.it.")
pulisci()
r = prova("gmail", MAIL)
check("la prima volta non spedisce", posta.chiamate == [] and r.startswith("NON L'HO FATTO"), r[:60])
check("e dà a Gemini la domanda esatta", "«Vuoi che invii la mail a mario@esempio.it" in r and "Sì o no?" in r)
check("dice che vale solo la voce dell'utente, non lo schermo", "a voce" in r and "sullo schermo" in r)
domanda_detta()
risponde("Sì,", " grazie.")
r = prova("gmail", MAIL)
check("dopo il sì a voce la mail parte, una volta", len(posta.chiamate) == 1 and "Inviata" in r, r[:60])
r = prova("gmail", MAIL)
check("e il sì vale una volta sola: la volta dopo si richiede",
      len(posta.chiamate) == 1 and r.startswith("NON L'HO FATTO"))
pulisci()


# ══════════════════════════════════════════════════════════════════════
print("\n3. Solo un sì chiaro è un sì")
# ══════════════════════════════════════════════════════════════════════
attesi = {
    "sì": CF.SI, "Sì, grazie.": CF.SI, "certo signore": CF.SI, "va bene": CF.SI, "ok, vai pure": CF.SI,
    "sì sì": CF.SI, "ok void, sì": CF.SI, "procedi": CF.SI, "mandala": CF.SI,
    "no": CF.NO, "no, lascia stare": CF.NO, "annulla": CF.NO, "no grazie": CF.NO, "fermati": CF.NO,
    "ok void": CF.AMBIGUA, "sì ma cambia l'oggetto": CF.AMBIGUA, "sì, anzi no": CF.AMBIGUA,
    "boh": CF.AMBIGUA, "non lo so": CF.AMBIGUA, "non va bene": CF.AMBIGUA, "aspetta": CF.AMBIGUA,
    "che ore sono?": CF.AMBIGUA, "": CF.AMBIGUA,
}
sbagliati = {t: (CF.giudica(t), a) for t, a in attesi.items() if CF.giudica(t) != a}
check(f"{len(attesi)} risposte giudicate come si deve", not sbagliati, str(sbagliati))

# Le risposte vere di logs/conferme.log, fino al 2026-09-27: la trascrizione
# scrive il sì anche alla spagnola, «Sí.», e 5 ambigue su 7 erano quello.
# Due azioni annullate con l'utente che aveva detto sì due volte.
dal_registro = {
    "Sí.": CF.SI, "Sí": CF.SI, "SÍ": CF.SI, "Si.": CF.SI, "Sì. Sì.": CF.SI,
    "Ho detto sì.": CF.SI, "Ti ho detto di sì.": CF.SI, "Sí, mándalo": CF.SI,
    "Nò": CF.NO, "Ho detto no.": CF.NO, "Ti ho detto di no": CF.NO,
    # Restano ambigue: un sì con altro dentro, una lettera sola, un sì e un no.
    "C": CF.AMBIGUA, "Sì. Cioè, ripetuto tre volte, mo.": CF.AMBIGUA, "Ho detto sì, anzi no": CF.AMBIGUA,
    "Sí, ma cambia l'oggetto": CF.AMBIGUA, "detto": CF.AMBIGUA,
}
sbagliati = {t: (CF.giudica(t), a) for t, a in dal_registro.items() if CF.giudica(t) != a}
check(f"le {len(dal_registro)} risposte del registro: «Sí» e «ho detto sì» sono un sì",
      not sbagliati, str(sbagliati))

# E il giro intero, come il 2026-09-27 per chiudere una finestra: «Sí.» e poi
# di nuovo «Sí.» finivano in «NON L'HO FATTO e non lo faccio».
posta.chiamate.clear()
prova("gmail", MAIL)
domanda_detta()
risponde("Sí.")
r = prova("gmail", MAIL)
check("«Sí.» detto a voce fa partire la mail al primo colpo", len(posta.chiamate) == 1, r[:80])
pulisci()

posta.chiamate.clear()
prova("gmail", MAIL)
domanda_detta()
risponde("Sì", " ma cambia l'oggetto")     # la trascrizione arriva a pezzi
r = prova("gmail", MAIL)
check("«sì» seguito da «ma cambia l'oggetto» non è un sì (si giudica la frase intera)",
      posta.chiamate == [] and "seconda conferma" in r, r[:90])
domanda_detta()
risponde("sì")
prova("gmail", MAIL)
check("alla seconda domanda un sì chiaro vale", len(posta.chiamate) == 1)
pulisci()


# ══════════════════════════════════════════════════════════════════════
print("\n4. Le interruzioni")
# ══════════════════════════════════════════════════════════════════════
posta.chiamate.clear()
prova("gmail", MAIL)
risponde("sì grazie")                      # la coda del comando, prima della domanda
check("un sì detto prima che la domanda cominci non conta",
      CF.in_sospeso() is not None and not CF.in_sospeso().risposta)  # type: ignore[union-attr]
CF.voce_in_arrivo()                        # la domanda comincia...
risponde("sì")                             # ...e l'utente risponde sopra
CF.voce_finita()
r = prova("gmail", MAIL)
check("un sì detto mentre V.O.I.D. fa ancora la domanda non vale: si richiede",
      posta.chiamate == [] and "mentre facevi ancora la domanda" in r, r[:100])
CF.voce_in_arrivo()
CF.voce_interrotta()                       # Esc, o l'utente parla sopra
risponde("sì")
r = prova("gmail", MAIL)
check("e nemmeno dopo una domanda interrotta", posta.chiamate == [] and r.startswith("NON L'HO FATTO"))
pulisci()

prova("gmail", MAIL)
CF.voce_in_arrivo()
risponde("no, ferma")                      # un no sopra la domanda
check("un no vale subito, anche sopra la domanda", CF.in_sospeso() is None)
r = prova("gmail", MAIL)
check("e se Gemini richiama subito, resta un no", posta.chiamate == [] and "ha detto di no" in r, r[:60])
pulisci()


# ══════════════════════════════════════════════════════════════════════
print("\n5. Il silenzio non è un sì")
# ══════════════════════════════════════════════════════════════════════
vera_attesa = CF.ATTESA_RISPOSTA_S
CF.ATTESA_RISPOSTA_S = 0.2
try:
    prova("gmail", MAIL)
    domanda_detta()
    time.sleep(0.3)
    avvisi = CF.scadute()
    check("senza risposta la richiesta scade", len(avvisi) == 1 and CF.in_sospeso() is None, str(avvisi))
    check("e V.O.I.D. deve dire che non l'ha fatto", bool(avvisi) and "NON l'ho fatto" in avvisi[0])
    r = prova("gmail", MAIL)
    check("un sì dopo la scadenza non esiste: si rifà la domanda",
          posta.chiamate == [] and "«Vuoi che invii" in r)
finally:
    CF.ATTESA_RISPOSTA_S = vera_attesa
    pulisci()


# ══════════════════════════════════════════════════════════════════════
print("\n6. Due risposte ambigue: si lascia perdere")
# ══════════════════════════════════════════════════════════════════════
prova("gmail", MAIL)
domanda_detta()
risponde("boh")
r1 = prova("gmail", MAIL)
domanda_detta()
risponde("mah, forse")
r2 = prova("gmail", MAIL)
check("la prima volta chiede una seconda conferma", "seconda conferma" in r1, r1[:60])
check("la seconda si ferma e non spedisce", posta.chiamate == [] and "per due volte" in r2, r2[:60])
check("niente resta in sospeso", CF.in_sospeso() is None)
pulisci()


# ══════════════════════════════════════════════════════════════════════
print("\n7. Dati cambiati e modalità autonoma")
# ══════════════════════════════════════════════════════════════════════
prova("gmail", MAIL)
domanda_detta()
risponde("sì")
r = prova("gmail", {**MAIL, "to": "altro@esempio.it"})
check("il sì per un destinatario non vale per un altro", posta.chiamate == [] and "altro@esempio.it" in r)
pulisci()

M.send_message = messaggio = _Strumento("Messaggio mandato.")
for autonoma in (True, False):
    v._autonomous_context = autonoma
    r = prova("send_message", {"receiver": "Marco", "message_text": "arrivo", "platform": "WhatsApp"})
    check(f"{'in' if autonoma else 'fuori dalla'} modalità autonoma il messaggio aspetta il sì",
          messaggio.chiamate == [] and r.startswith("NON L'HO FATTO"))
    pulisci()
v._autonomous_context = False

M.computer_settings = impostazioni = _Strumento("Ho chiuso Discord.")
vero_detect = CS.dal_modello
CS.dal_modello = lambda descrizione: {"action": "close_app", "value": "Discord"}  # type: ignore[assignment]
try:
    r = prova("computer_settings", {"description": "chiudi discord"})
    check("anche detta a parole («chiudi discord»), la chiusura chiede conferma",
          impostazioni.chiamate == [] and "chiuda discord" in r.lower(), r[:80])
finally:
    CS.dal_modello = vero_detect
pulisci()


# ══════════════════════════════════════════════════════════════════════
print("\n8. Il registro, con data e ora")
# ══════════════════════════════════════════════════════════════════════
CF.attendi_registro()
righe = CF.REGISTRO.read_text(encoding="utf-8").splitlines() if CF.REGISTRO.exists() else []
formato = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d \| (\S+)\s* \| ")
esiti = {m.group(1) for r in righe if (m := formato.match(r))}
check("ogni riga comincia con data e ora", bool(righe) and all(formato.match(r) for r in righe),
      f"({len(righe)} righe)")
check("ci sono richieste ed esiti: confermata, negata, scaduta, ambigua, annullata",
      {"richiesta", "confermata", "negata", "scaduta", "ambigua", "annullata"} <= esiti, str(sorted(esiti)))
check("si vede chi l'aveva decisa", any("decisa da V.O.I.D." in r for r in righe)
      and any("chiesta dall'utente" in r for r in righe))
check("il testo della mail e dei messaggi non finisce nel registro",
      not any("Ci vediamo alle 5" in r or "arrivo" in r for r in righe))


# ══════════════════════════════════════════════════════════════════════
print("\n9. L'uso normale non chiede e non aspetta")
# ══════════════════════════════════════════════════════════════════════
M.get_system_status = lambda: "CPU 12%"
impostazioni.chiamate.clear()
t0 = time.perf_counter()
r_stato = prova("system_status", {})
r_volume = prova("computer_settings", {"action": "volume_up"})
durata = time.perf_counter() - t0
check("uno strumento fuori dalla lista parte subito, senza domande",
      r_stato == "CPU 12%" and len(impostazioni.chiamate) == 1 and CF.in_sospeso() is None)
inizio = time.perf_counter()
for _ in range(10000):
    AI.trova("system_status", {})
costo_us = (time.perf_counter() - inizio) / 10000 * 1e6
check("il controllo costa pochissimo a chi non è in lista", costo_us < 5, f"({costo_us:.2f} µs a chiamata)")


# ══════════════════════════════════════════════════════════════════════
print("\n10. main.py: la voce arriva alla conferma, la scadenza a Gemini")
# ══════════════════════════════════════════════════════════════════════


class _Sessione:
    def __init__(self, messaggi: list) -> None:
        self._msg = list(messaggi)

    async def receive(self):  # type: ignore[no-untyped-def]
        while self._msg:
            m = self._msg.pop(0)
            if isinstance(m, float):
                await asyncio.sleep(m)
                continue
            yield m
        await asyncio.sleep(3600)


class _Richiamo:
    last_wake_at = 0.0

    def reset(self) -> None: ...


class _Sentinella:
    def inizio_risposta(self, _t: float) -> None: ...

    def fine_risposta(self) -> None: ...


def void_in_ascolto(sessione: Any) -> Any:
    w = void_per_strumenti()
    w.session = sessione
    w._lucchetto_parla = threading.Lock()
    w._sta_parlando = False
    w._sentinella = _Sentinella()
    w._umano = False
    w._richiamo_pronto = threading.Event()
    w._richiamo_pronto.set()
    w._wake = _Richiamo()
    w._armed_until = time.monotonic() + 60
    w._scambio_aperto = True
    w._recupero_fino = 0.0
    w._preroll = M.PreRoll(M.HZ_MICROFONO, block_samples=M.CHUNK_SIZE)
    w._interrotto = False
    w._turno_in_corso = False
    w._attesa_fino = 0.0
    w._domanda_da = 0.0
    w._turno_finito = asyncio.Event()
    w.coda_voce = asyncio.Queue()
    w.coda_verso_gemini = asyncio.Queue(maxsize=200)
    w._ultima_voce_utente = 0.0
    w._dashboard = None
    w._risposta_testo = None
    w._annota = lambda *_a: None
    w._handle_ripresa = None
    w._go_away = False
    w._telefono_attivo = False
    w._mic_ultimo_blocco = 0.0
    w._vista_in_attesa = None
    w._chiudi_camera_dopo = False
    w._camera_per_la_vista = False
    return w


VOCE = T.LiveServerMessage(server_content=T.LiveServerContent(model_turn=T.Content(parts=[
    T.Part(inline_data=T.Blob(data=b"\x10\x00" * 1200, mime_type="audio/pcm;rate=24000"))])))
INTERROTTO = T.LiveServerMessage(server_content=T.LiveServerContent(interrupted=True))


async def _ricezione() -> tuple[bool, bool]:
    w = void_in_ascolto(_Sessione([VOCE, 0.1, INTERROTTO]))
    ricevi = asyncio.create_task(w._ricevi())
    await asyncio.sleep(0.4)
    ricevi.cancel()
    r = CF.in_sospeso()
    return (r is not None and r.domanda_iniziata > 0, r is not None and r.interrotta)


with contextlib.redirect_stdout(io.StringIO()):
    prova("gmail", MAIL)
    iniziata, interrotta = asyncio.run(_ricezione())
check("l'audio che arriva da Gemini segna l'inizio della domanda", iniziata)
check("un'interruzione del server la segna come interrotta", interrotta)
pulisci()


async def _scadenza_detta() -> list[str]:
    w = void_in_ascolto(_Sessione([]))
    detti: list[str] = []

    async def _manda(testo: str, _cosa: str, **_k: Any) -> bool:
        detti.append(testo)
        return True
    w._manda_al_modello = _manda
    guarda = asyncio.create_task(w._watch_listen_window())
    await asyncio.sleep(1.0)
    guarda.cancel()
    return detti


CF.ATTESA_RISPOSTA_S = 0.2
try:
    with contextlib.redirect_stdout(io.StringIO()):
        prova("gmail", MAIL)
        domanda_detta()
        detti = asyncio.run(_scadenza_detta())
    check("la scadenza arriva a Gemini come [CONFERMA], perché lo dica",
          len(detti) == 1 and detti[0].startswith("[CONFERMA]") and "NON l'ho fatto" in detti[0], str(detti)[:120])
finally:
    CF.ATTESA_RISPOSTA_S = vera_attesa
    pulisci()

sorgente = (Path(__file__).resolve().parent / "main.py").read_text(encoding="utf-8")
check("finita la domanda, main.py tiene aperto l'ascolto per la risposta",
      "conferma.voce_finita()" in sorgente and "self._tieni_aperto(conferma.ATTESA_RISPOSTA_S)" in sorgente)
check("il vecchio blocco solo-in-modalità-autonoma non c'è più", "Chiedigli il permesso" not in sorgente)

_RT._registro.chiudi()
print(f"\n{ok} superati, {fail} falliti")
raise SystemExit(1 if fail else 0)
