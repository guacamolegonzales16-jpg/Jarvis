"""
test_microfono.py
-----------------
Dove va ogni blocco del microfono (_dal_microfono in main.py), senza
scheda audio. Il blocco arriva dal thread di sounddevice, e da li' le
strade sono poche, ma sbagliarne una vuol dire un V.O.I.D. sordo, o uno
che manda a Gemini tutto quello che si dice in casa:

  1. qualunque blocco, anche scartato, dice che la scheda e' viva;
  2. col muto, o col microfono del telefono acceso, non va da nessuna parte;
  3. da dormiente resta nel pre-rullo e basta: a Gemini non arriva niente;
  4. "ok void" sveglia, chiamato va a Gemini (amplificato), appena
     chiamato aspetta il recupero;
  5. mentre V.O.I.D. parla non si ascolta, tranne in modalita' umana, dove
     si guarda se qualcuno lo interrompe;
  6. microfono e uscita audio si aprono nel formato della Live API.

Uso:
    python test_microfono.py
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Prima di importare main: configurazione, ricordi, diario e registro in
# una cartella usa e getta.
import config as _config_vero  # noqa: E402

_PROVE = Path(tempfile.mkdtemp(prefix="void-microfono-"))
(_PROVE / "config").mkdir()
_config_vero._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
_config_vero._dimentica_cache()

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria_prova.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario_prova.db")

from core import registro_tool as _RT  # noqa: E402

_RT._registro = _RT.RegistroTool(_PROVE / "registro_prova.db")

import numpy as np  # noqa: E402

import core.console as C  # noqa: E402
import main as M  # noqa: E402

C.assicura_utf8()

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# ── Controfigure ─────────────────────────────────────────────────────────


class _UI:
    muted = False


class _Ciclo:
    """Al posto del ciclo asyncio: annota quello che il thread del microfono gli passa."""

    def __init__(self) -> None:
        self.chiamate: list[tuple[Any, tuple]] = []

    def call_soon_threadsafe(self, funzione: Any, *argomenti: Any) -> None:
        self.chiamate.append((funzione, argomenti))


class _PreRullo:
    def __init__(self) -> None:
        self.blocchi: list[bytes] = []

    def push(self, pcm: bytes, _t: float) -> None:
        self.blocchi.append(pcm)


class _Guadagno:
    """Raddoppia: cosi' si vede se a Gemini va l'audio amplificato o quello grezzo."""

    def process(self, pcm: bytes) -> bytes:
        return (np.frombuffer(pcm, np.int16) * 2).astype(np.int16).tobytes()


class _Richiamo:
    def __init__(self, sente: bool = False) -> None:
        self.sente = sente
        self.ascoltati: list[bytes] = []

    def feed(self, pcm: bytes, now: float = 0.0) -> bool:
        self.ascoltati.append(pcm)
        return self.sente


class _Sentinella:
    def __init__(self, interrompe: bool = False) -> None:
        self.interrompe = interrompe
        self.blocchi = 0

    def blocco(self, _livello: float, _t: float) -> bool:
        self.blocchi += 1
        return self.interrompe


def nuovo_void(**diversi: Any) -> Any:
    v: Any = M.VoidLive.__new__(M.VoidLive)
    v.ui = _UI()
    v._telefono_attivo = False
    v._lucchetto_parla = threading.Lock()
    v._sta_parlando = False
    v._umano = False
    v._preroll = _PreRullo()
    v._gain = _Guadagno()
    v._wake = _Richiamo()
    v._sentinella = _Sentinella()
    v._recupero_fino = 0.0
    v._armed_until = 0.0
    v._mic_ultimo_blocco = 0.0
    v._ciclo_mic = _Ciclo()
    v.recuperi = 0
    v._consegna_recupero = lambda ciclo: setattr(v, "recuperi", v.recuperi + 1)
    for nome, valore in diversi.items():
        setattr(v, nome, valore)
    return v


BLOCCO = (np.arange(512, dtype=np.int16) % 100 + 1).reshape(-1, 1)
GREZZO = BLOCCO.tobytes()
AMPLIFICATO = (BLOCCO * 2).astype(np.int16).tobytes()


def a_gemini(v: Any) -> list[dict]:
    return [argomenti[0] for funzione, argomenti in v._ciclo_mic.chiamate if funzione == v._enqueue_audio]


def chiamate(v: Any, metodo: Any) -> list[tuple]:
    return [argomenti for funzione, argomenti in v._ciclo_mic.chiamate if funzione == metodo]


def blocco(v: Any, stato: Any = None) -> None:
    v._dal_microfono(BLOCCO, len(BLOCCO), None, stato)


# ══════════════════════════════════════════════════════════════════════
print("--- 1. ogni blocco dice che la scheda e' viva ---")
# ══════════════════════════════════════════════════════════════════════
v = nuovo_void()
v.ui.muted = True
prima = time.monotonic()
blocco(v)
check("anche col muto, il blocco segna l'ora", v._mic_ultimo_blocco >= prima)

# ══════════════════════════════════════════════════════════════════════
print("--- 2. muto e telefono ---")
# ══════════════════════════════════════════════════════════════════════
v = nuovo_void(_armed_until=time.monotonic() + 60)
v.ui.muted = True
blocco(v)
check("col muto non va da nessuna parte", not v._ciclo_mic.chiamate and not v._preroll.blocchi
      and not v._wake.ascoltati)
v = nuovo_void(_armed_until=time.monotonic() + 60, _telefono_attivo=True)
blocco(v)
check("col microfono del telefono acceso nemmeno", not v._ciclo_mic.chiamate and not v._preroll.blocchi)

# ══════════════════════════════════════════════════════════════════════
print("--- 3. da dormiente ---")
# ══════════════════════════════════════════════════════════════════════
v = nuovo_void()
blocco(v)
check("a Gemini non arriva niente", a_gemini(v) == [], str(len(a_gemini(v))))
check("ma resta nel pre-rullo, amplificato", v._preroll.blocchi == [AMPLIFICATO])
check("e il riconoscitore lo sente, amplificato", v._wake.ascoltati == [AMPLIFICATO])

# ══════════════════════════════════════════════════════════════════════
print("--- 4. richiamo, ascolto aperto, recupero ---")
# ══════════════════════════════════════════════════════════════════════
v = nuovo_void(_wake=_Richiamo(sente=True))
blocco(v)
check("«ok void» sveglia", len(chiamate(v, v._on_wake)) == 1)
check("e quel blocco non va a Gemini", a_gemini(v) == [])

v = nuovo_void(_armed_until=time.monotonic() + 60)
blocco(v)
pacchetti = a_gemini(v)
check("chiamato, il blocco va a Gemini", len(pacchetti) == 1)
check("amplificato e col formato della Live API",
      bool(pacchetti) and pacchetti[0] == {"data": AMPLIFICATO, "mime_type": "audio/pcm;rate=16000"},
      str(pacchetti[0]["mime_type"]) if pacchetti else "")

v = nuovo_void(_armed_until=time.monotonic() + 60, _recupero_fino=time.monotonic() + 60)
blocco(v)
check("appena chiamato si aspetta: niente a Gemini, niente recupero ancora",
      a_gemini(v) == [] and v.recuperi == 0 and v._preroll.blocchi == [AMPLIFICATO])
v._recupero_fino = time.monotonic() - 0.01
blocco(v)
check("passata l'attesa, il recupero parte", v.recuperi == 1 and a_gemini(v) == [])

v = nuovo_void(_armed_until=time.monotonic() + 60, _umano=True, _wake=_Richiamo(sente=True))
blocco(v)
check("in modalita' umana il richiamo non si ascolta, e il blocco va a Gemini",
      v._wake.ascoltati == [] and len(a_gemini(v)) == 1)

# ══════════════════════════════════════════════════════════════════════
print("--- 5. mentre V.O.I.D. parla ---")
# ══════════════════════════════════════════════════════════════════════
v = nuovo_void(_armed_until=time.monotonic() + 60, _sta_parlando=True)
blocco(v)
check("fuori dalla modalita' umana non si guarda nemmeno",
      not v._ciclo_mic.chiamate and not v._preroll.blocchi and v._sentinella.blocchi == 0)

v = nuovo_void(_sta_parlando=True, _umano=True)
blocco(v)
check("in modalita' umana il blocco grezzo va nel pre-rullo e alla sentinella",
      v._preroll.blocchi == [GREZZO] and v._sentinella.blocchi == 1)
check("ma a Gemini no, e senza voce sopra nessuna interruzione",
      a_gemini(v) == [] and chiamate(v, v._interruzione_parlata) == [])
v = nuovo_void(_sta_parlando=True, _umano=True, _sentinella=_Sentinella(interrompe=True))
blocco(v)
check("una voce sopra la sua interrompe", len(chiamate(v, v._interruzione_parlata)) == 1)

# ══════════════════════════════════════════════════════════════════════
print("--- 6. il formato delle schede ---")
# ══════════════════════════════════════════════════════════════════════
aperte: list[dict] = []


class _Scheda:
    def __init__(self, **impostazioni: Any) -> None:
        aperte.append(impostazioni)

    def __enter__(self) -> _Scheda:
        raise OSError("basta cosi'")          # aperta: per la prova basta

    def __exit__(self, *_a: Any) -> bool:
        return False

    def start(self) -> None:
        raise OSError("basta cosi'")

    def stop(self) -> None: ...

    def close(self) -> None: ...


async def apri_le_schede() -> None:
    v = nuovo_void()
    ascolto = asyncio.create_task(v._ascolta_microfono())
    await asyncio.sleep(0.05)
    ascolto.cancel()
    v.imposta_parla = lambda _p: None
    v.ui.silence_voice = lambda: None
    try:
        await v._riproduci()
    except OSError:
        pass


_in_vero, _out_vero = M.sd.InputStream, M.sd.RawOutputStream
M.sd.InputStream = _Scheda  # type: ignore[assignment,misc]
M.sd.RawOutputStream = _Scheda  # type: ignore[assignment,misc]
try:
    asyncio.run(apri_le_schede())
finally:
    M.sd.InputStream, M.sd.RawOutputStream = _in_vero, _out_vero  # type: ignore[misc]
microfono = aperte[0] if aperte else {}
uscita = aperte[1] if len(aperte) > 1 else {}
check("il microfono a 16 kHz, mono, 16 bit, a blocchi di CHUNK_SIZE",
      {k: microfono.get(k) for k in ("samplerate", "channels", "dtype", "blocksize")}
      == {"samplerate": 16000, "channels": 1, "dtype": "int16", "blocksize": M.CHUNK_SIZE}, str(microfono))
check("con la latenza bassa, e i blocchi a _dal_microfono",
      microfono.get("latency") == "low" and getattr(microfono.get("callback"), "__name__", "") == "_dal_microfono")
check("l'uscita a 24 kHz, mono, 16 bit, col suo buffer",
      {k: uscita.get(k) for k in ("samplerate", "channels", "dtype", "blocksize", "latency")}
      == {"samplerate": 24000, "channels": 1, "dtype": "int16", "blocksize": M.CHUNK_SIZE,
          "latency": M.LATENZA_USCITA_S}, str(uscita))

# ══════════════════════════════════════════════════════════════════════
print("--- 7. la fine della frase ---")
# ══════════════════════════════════════════════════════════════════════


def alla_fine(in_coda: int, era_una_domanda: bool) -> Any:
    v = nuovo_void(_attesa_fino=0.0)
    v._turno_finito = asyncio.Event()
    v._turno_finito.set()
    v.coda_voce = asyncio.Queue()
    for _ in range(in_coda):
        v.coda_voce.put_nowait(b"\x00\x00")
    v.parla = True
    v.imposta_parla = lambda parla: setattr(v, "parla", parla)
    v.ui.silence_voice = lambda: None
    v.riaperte = 0
    v._riapri_dopo_risposta = lambda: setattr(v, "riaperte", v.riaperte + 1)
    vera = M.conferma.voce_finita
    M.conferma.voce_finita = lambda: era_una_domanda  # type: ignore[assignment]
    try:
        v._se_la_frase_e_finita()
    finally:
        M.conferma.voce_finita = vera  # type: ignore[assignment]
    return v


v = alla_fine(in_coda=3, era_una_domanda=False)
check("con la voce ancora in coda la frase non e' finita",
      v.parla is True and v._turno_finito.is_set() and v.riaperte == 0)
v = alla_fine(in_coda=0, era_una_domanda=False)
check("a coda vuota e' finita: smette di parlare e riapre l'ascolto",
      v.parla is False and not v._turno_finito.is_set() and v.riaperte == 1)
check("una frase qualunque non tiene aperto l'ascolto per la conferma", v._attesa_fino == 0.0)
v = alla_fine(in_coda=0, era_una_domanda=True)
check("dopo una domanda di conferma l'ascolto resta aperto per la risposta",
      v._attesa_fino >= time.monotonic() + M.conferma.ATTESA_RISPOSTA_S - 1)

# ══════════════════════════════════════════════════════════════════════
print("--- 8. il microfono del telefono ---")
# ══════════════════════════════════════════════════════════════════════


async def telefono() -> tuple[bool, bool]:
    v = nuovo_void()
    v.coda_verso_gemini = asyncio.Queue(maxsize=200)
    dal_telefono: asyncio.Queue[bytes] = asyncio.Queue()
    v._dashboard = SimpleNamespace(audio_telefono=dal_telefono)
    v._dashboard_decisa = asyncio.Event()
    v._dashboard_decisa.set()
    lettore = asyncio.create_task(v._audio_dal_telefono())
    dal_telefono.put_nowait(GREZZO)
    await asyncio.sleep(0.2)
    acceso = v._telefono_attivo
    await asyncio.sleep(1.2)                  # un secondo senza blocchi: ha chiuso il suo microfono
    spento = not v._telefono_attivo
    lettore.cancel()
    return acceso, spento


acceso, spento = asyncio.run(telefono())
check("finche' il telefono manda, il microfono del PC tace", acceso)
check("un secondo senza blocchi, e torna quello del PC", spento)

print(f"\n{ok} superati, {fail} falliti")
raise SystemExit(1 if fail else 0)
