"""
test_segnali.py
---------------
«Mi senti?» quindici volte in nove giorni, e 166 saluti in un mese.

Qui si prova, senza rete e senza scheda audio, che:
  1. i due segnali (core/segnali.py) sono brevi, piano, senza scatti, e
     «ti sento» sale mentre «a dormire» scende;
  2. riconosciuto il nome, «ti sento» parte dopo il recupero (non dove
     inizio_comando cerca la pausa dopo "void"), e una volta sola;
  3. un segnale non parte sopra la voce, dietro una frase in coda, col
     microfono spento;
  4. quando la finestra d'ascolto si chiude parte «a dormire», una volta;
     non da gia' dormienti, non in modalita' umana;
  5. un segnale va alle casse senza far "parlare" V.O.I.D.: niente stato,
     niente massa; la voce invece si', come prima;
  6. il saluto con l'ora parte alla prima accensione del giorno o dopo
     PAUSA_PER_SALUTARE_S di silenzio nel diario; riacceso dopo poco, al
     suo posto «a dormire», senza scomodare Gemini.

Uso:
    python test_segnali.py
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import config as _config_vero  # noqa: E402

_PROVE = Path(tempfile.mkdtemp(prefix="void-segnali-"))
(_PROVE / "config").mkdir()
_config_vero._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
_config_vero._dimentica_cache()

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria_prova.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario_prova.db")

from core import registro_tool as _RT  # noqa: E402

_RT._registro = _RT.RegistroTool(_PROVE / "registro_prova.db")

import core.console as C  # noqa: E402
import core.segnali as S  # noqa: E402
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

    def wake_ack(self) -> None: ...


class _Richiamo:
    last_wake_at = 0.0

    def reset(self) -> None: ...


def nuovo_void() -> Any:
    """Un VoidLive senza __init__, con quello che serve qui. Dentro il ciclo che lo usa."""
    v = M.VoidLive.__new__(M.VoidLive)
    v.ui = _UI()  # type: ignore[assignment]
    v.session = None
    v._lucchetto_parla = threading.Lock()
    v._sta_parlando = False
    v._umano = False
    v._richiamo_pronto = threading.Event()
    v._richiamo_pronto.set()
    v._wake = _Richiamo()  # type: ignore[assignment]
    v._gain = SimpleNamespace(gain=1.0)  # type: ignore[assignment]
    v._armed_until = 0.0
    v._scambio_aperto = False
    v._recupero_fino = 0.0
    v._attesa_fino = 0.0
    v._domanda_da = 0.0
    v._preroll = M.PreRoll(M.HZ_MICROFONO, block_samples=M.CHUNK_SIZE)
    v._turno_finito = asyncio.Event()
    v.coda_voce = asyncio.Queue()
    v._uscita_aperta = True                              # come con _riproduci acceso
    return v


def in_coda(v: Any) -> list[bytes]:
    pezzi = []
    while not v.coda_voce.empty():
        pezzi.append(v.coda_voce.get_nowait())
    return pezzi


# ══════════════════════════════════════════════════════════════════════
print("\n1. I due segnali")
# ══════════════════════════════════════════════════════════════════════
def campioni(segnale: bytes) -> np.ndarray:
    return np.frombuffer(segnale, dtype="<i2").astype(np.float64) / 32768.0


def nota_dominante(onda: np.ndarray, hz: int) -> float:
    spettro = np.abs(np.fft.rfft(onda))
    return float(np.fft.rfftfreq(onda.size, 1 / hz)[int(np.argmax(spettro))])


su, giu = campioni(M.SEGNALE_TI_SENTO), campioni(M.SEGNALE_A_DORMIRE)
check("sono Segnale, non voce", isinstance(M.SEGNALE_TI_SENTO, S.Segnale)
      and isinstance(M.SEGNALE_A_DORMIRE, S.Segnale))
check("alla frequenza della voce, meno di due decimi di secondo",
      su.size == giu.size == 2 * int(S.NOTA_S * M.HZ_VOCE) and su.size / M.HZ_VOCE < 0.2, f"{su.size / M.HZ_VOCE:.3f} s")
picco_su, picco_giu = 20 * np.log10(np.abs(su).max()), 20 * np.log10(np.abs(giu).max())
check("«ti sento» piano: sotto i -15 dBFS", -18 < picco_su < -15, f"{picco_su:.1f} dBFS")
check("«a dormire» ancora più piano", picco_giu < picco_su - 3, f"{picco_giu:.1f} dBFS")
nota = int(S.NOTA_S * M.HZ_VOCE)
attacco = int(0.001 * M.HZ_VOCE)
check("ogni nota parte morbida: nel primo millisecondo meno di un terzo del picco",
      all(np.abs(x[i:i + attacco]).max() < np.abs(x).max() / 3 for x in (su, giu) for i in (0, nota)))
check("niente scatti: ogni nota parte e finisce a zero",
      all(abs(x) < 0.002 for x in (su[0], su[nota - 1], su[nota], su[-1], giu[0], giu[-1])))
check("«ti sento» sale", nota_dominante(su[:nota], M.HZ_VOCE) < nota_dominante(su[nota:], M.HZ_VOCE))
check("«a dormire» scende", nota_dominante(giu[:nota], M.HZ_VOCE) > nota_dominante(giu[nota:], M.HZ_VOCE))


# ══════════════════════════════════════════════════════════════════════
print("\n2. Il nome riconosciuto")
# ══════════════════════════════════════════════════════════════════════
async def _richiamo() -> dict[str, Any]:
    v = nuovo_void()
    v._wake.last_wake_at = time.monotonic()
    v._on_wake()
    subito = in_coda(v)
    await asyncio.sleep(M.ATTESA_DOPO_RICHIAMO_S + 0.1)
    dopo = in_coda(v)
    v._on_wake()                         # di nuovo, gia' in ascolto
    await asyncio.sleep(M.ATTESA_DOPO_RICHIAMO_S + 0.1)
    return {"subito": subito, "dopo": dopo, "ancora": in_coda(v), "stati": v.ui.stati}

r = asyncio.run(_richiamo())
check("non subito: lì inizio_comando cerca la pausa dopo «void»", r["subito"] == [])
check("dopo il recupero, «ti sento»", r["dopo"] == [M.SEGNALE_TI_SENTO], str(len(r["dopo"])))
check("già in ascolto, il nome di nuovo non risuona", r["ancora"] == [])
check("e l'HUD va in ascolto come prima", r["stati"] == ["LISTENING"], str(r["stati"]))


# ══════════════════════════════════════════════════════════════════════
print("\n3. Quando un segnale non parte")
# ══════════════════════════════════════════════════════════════════════
async def _quando() -> dict[str, list[bytes]]:
    esiti = {}
    v = nuovo_void()
    v._segnala(M.SEGNALE_TI_SENTO)
    esiti["libero"] = in_coda(v)
    v._sta_parlando = True
    v._segnala(M.SEGNALE_TI_SENTO)
    esiti["mentre parla"] = in_coda(v)
    v._sta_parlando = False
    v.coda_voce.put_nowait(b"\x01\x00" * 600)
    v._segnala(M.SEGNALE_TI_SENTO)
    esiti["dietro la voce"] = in_coda(v)
    v.ui.muted = True
    v._segnala(M.SEGNALE_TI_SENTO)
    esiti["muto"] = in_coda(v)
    v.ui.muted = False
    v._uscita_aperta = False
    v._segnala(M.SEGNALE_TI_SENTO)
    esiti["senza uscita"] = in_coda(v)
    return esiti

esiti = asyncio.run(_quando())
check("a riposo parte", esiti["libero"] == [M.SEGNALE_TI_SENTO])
check("sopra la voce no", esiti["mentre parla"] == [])
check("dietro una frase in coda no", esiti["dietro la voce"] == [b"\x01\x00" * 600])
check("col microfono spento no", esiti["muto"] == [])
check("senza un'uscita audio aperta no: suonerebbe dopo, e intanto V.O.I.D. sembrerebbe occupato",
      esiti["senza uscita"] == [])
try:
    v = M.VoidLive.__new__(M.VoidLive)
    v._segnala(M.SEGNALE_TI_SENTO, 0.2)          # fuori dal ciclo, come le prove che chiamano _on_wake a mano
    check("fuori dal ciclo e senza uscita: niente, e nessun errore", True)
except Exception as e:
    check("fuori dal ciclo e senza uscita: niente, e nessun errore", False, repr(e))


# ══════════════════════════════════════════════════════════════════════
print("\n4. Di nuovo dormiente")
# ══════════════════════════════════════════════════════════════════════
async def _finestra(armato: bool, umano: bool = False, carica: bool = False) -> tuple[list[bytes], list[str]]:
    v = nuovo_void()
    v._umano = umano
    if carica:                                           # il richiamo sta ancora caricando
        v._wake = None
        v._richiamo_pronto.clear()
    if armato:
        v._armed_until = time.monotonic() - 0.1          # finestra appena scaduta
        v._scambio_aperto = True
    guardia = asyncio.create_task(v._watch_listen_window())
    await asyncio.sleep(1.0)
    guardia.cancel()
    return in_coda(v), v.ui.stati

pezzi, stati = asyncio.run(_finestra(armato=True))
check("finestra scaduta: «a dormire», una volta", pezzi == [M.SEGNALE_A_DORMIRE], str(len(pezzi)))
check("  e l'HUD dormiente", stati == ["DORMANT"], str(stati))
pezzi, _ = asyncio.run(_finestra(armato=False))
check("già dormiente: niente", pezzi == [])
pezzi, _ = asyncio.run(_finestra(armato=True, umano=True))
check("in modalità umana (ascolto sempre aperto): niente", pezzi == [])
pezzi, _ = asyncio.run(_finestra(armato=True, carica=True))
check("col richiamo ancora in caricamento la finestra non si chiude: niente, e non a ripetizione", pezzi == [],
      str(len(pezzi)))


# ══════════════════════════════════════════════════════════════════════
print("\n5. Alle casse, senza parlare")
# ══════════════════════════════════════════════════════════════════════
class _Uscita:
    scritti: list[bytes] = []

    def __init__(self, *_a: Any, **_k: Any) -> None: ...

    def start(self) -> None: ...

    def write(self, b: bytes) -> None:
        type(self).scritti.append(bytes(b))

    def stop(self) -> None: ...

    def close(self) -> None: ...


async def _alle_casse(pezzi: list[bytes]) -> dict[str, Any]:
    v = nuovo_void()
    v._uscita_audio = ThreadPoolExecutor(max_workers=1)
    parla: list[bool] = []
    inviluppi: list[bytes] = []
    v.imposta_parla = parla.append  # type: ignore[method-assign]
    v._send_voice_envelope = inviluppi.append  # type: ignore[method-assign]
    _Uscita.scritti = []
    for p in pezzi:
        v.coda_voce.put_nowait(p)
    lavoro = asyncio.create_task(v._riproduci())
    await asyncio.sleep(0.3)
    lavoro.cancel()
    try:
        await lavoro
    except asyncio.CancelledError:
        pass
    v._uscita_audio.shutdown(wait=True)
    return {"aperta_dopo": v._uscita_aperta, "scritti": _Uscita.scritti, "parla": parla, "inviluppi": inviluppi}

_uscita_vera = M.sd.RawOutputStream
M.sd.RawOutputStream = _Uscita  # type: ignore[assignment,misc]
try:
    r = asyncio.run(_alle_casse([M.SEGNALE_TI_SENTO]))
    check("il segnale arriva alla scheda, intero", r["scritti"] == [bytes(M.SEGNALE_TI_SENTO)])
    check("  senza far «parlare» V.O.I.D.", True not in r["parla"], str(r["parla"]))
    check("  senza muovere la massa", r["inviluppi"] == [])
    check("chiusa l'uscita, i segnali non partono più", r["aperta_dopo"] is False)
    voce = b"\x10\x00" * 1200
    r = asyncio.run(_alle_casse([voce]))
    check("la voce invece fa come prima: parla e muove la massa",
          r["parla"][:1] == [True] and r["inviluppi"] == [voce] and voce in r["scritti"])
finally:
    M.sd.RawOutputStream = _uscita_vera  # type: ignore[assignment,misc]


# ══════════════════════════════════════════════════════════════════════
print("\n6. Il saluto")
# ══════════════════════════════════════════════════════════════════════
def ultima_battuta(quando: str) -> None:
    d = _diario.diario()
    with d._conn:
        d._conn.execute("DELETE FROM scambi")
        d._conn.execute("INSERT INTO scambi (quando, sessione, chi, testo) VALUES (?, '', 'void', ?)",
                        (quando, "Buonasera, signore. Sono le diciotto."))


ADESSO = datetime(2026, 10, 10, 18, 0, 0)
with _diario.diario()._conn as conn:
    conn.execute("DELETE FROM scambi")
check("diario vuoto: si saluta", M._e_da_salutare(ADESSO))
casi = {
    "un minuto fa": (ADESSO - timedelta(minutes=1), False),
    "2 ore e 59 fa": (ADESSO - timedelta(hours=2, minutes=59), False),
    "3 ore e 1 fa": (ADESSO - timedelta(hours=3, minutes=1), True),
    "ieri sera": (datetime(2026, 10, 9, 23, 59), True),
    "nel futuro (orologio spostato)": (ADESSO + timedelta(minutes=5), True),
}
for nome, (quando, atteso) in casi.items():
    ultima_battuta(quando.isoformat(timespec="seconds"))
    check(f"ultima battuta {nome}: {'si saluta' if atteso else 'niente saluto'}", M._e_da_salutare(ADESSO) is atteso)
ultima_battuta("2026-10-09T23:59:00")
check("a mezzanotte e cinque, dopo le 23:59: un altro giorno, si saluta", M._e_da_salutare(datetime(2026, 10, 10, 0, 5)))
ultima_battuta("non è una data")
check("una data rotta: si saluta", M._e_da_salutare(ADESSO))


class _Sessione:
    def __init__(self) -> None:
        self.testi: list[str] = []

    async def send_realtime_input(self, text: str = "", **_k: Any) -> None:
        self.testi.append(text)


async def _accensione() -> dict[str, Any]:
    v = nuovo_void()
    v.session = _Sessione()
    await v._saluto_d_avvio()
    return {"testi": v.session.testi, "coda": in_coda(v), "righe": v.ui.righe}

class _Orologio(datetime):
    """L'orologio di main.py fermo alle 18 del 2026-10-10: la prova non dipende dall'ora in cui gira."""

    @classmethod
    def now(cls, tz: Any = None) -> Any:  # type: ignore[override]
        return ADESSO


M._lingua_salvata = lambda: "italiano"  # type: ignore[assignment]
M.datetime = _Orologio  # type: ignore[misc]
ultima_battuta((ADESSO - timedelta(minutes=2)).isoformat(timespec="seconds"))
r = asyncio.run(_accensione())
check("riacceso dopo due minuti: Gemini non saluta", r["testi"] == [], str(r["testi"]))
check("  al suo posto «a dormire»", r["coda"] == [M.SEGNALE_A_DORMIRE])
check("  e nel registro dell'HUD lo dice", "SYS: Riacceso dopo poco: niente saluto." in r["righe"])
ultima_battuta((ADESSO - timedelta(hours=5)).isoformat(timespec="seconds"))
r = asyncio.run(_accensione())
check("dopo cinque ore: il saluto con l'ora, come prima",
      len(r["testi"]) == 1 and r["testi"][0].startswith("[STARTUP_GREETING]") and r["coda"] == [], str(r["testi"]))

print(f"\n{ok} superati, {fail} falliti")
raise SystemExit(1 if fail else 0)
