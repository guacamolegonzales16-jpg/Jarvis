"""
test_clap.py
-------------
Verifica il richiamo a battito di mani: che il battito venga riconosciuto,
che voce e rumori continui NON lo attivino, e che senza battito il
microfono non arrivi a Gemini.

Uso:
    python test_clap.py
"""

from __future__ import annotations

import sys
from typing import Any

import numpy as np

import main as M
from core.clap_detector import ClapDetector

SR = 16000
BLOCK = 1024          # come CHUNK_SIZE in main.py: 64 ms per blocco

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def _pcm(x: np.ndarray) -> bytes:
    return (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()


def silenzio(n: int = BLOCK, livello: float = 0.002) -> bytes:
    """Fondo di stanza: fruscio molto basso."""
    return _pcm(np.random.default_rng(1).normal(0, livello, n))


def battito(n: int = BLOCK) -> bytes:
    """Transiente secco a banda larga, come un colpo di mani."""
    rng = np.random.default_rng(7)
    t = np.arange(n) / SR
    # attacco istantaneo, decadimento in ~25 ms, rumore bianco = banda larga
    inviluppo = np.exp(-t / 0.025)
    return _pcm(rng.normal(0, 1, n) * inviluppo * 0.9)


def voce(n: int = BLOCK, f0: float = 180.0, amp: float = 0.25) -> bytes:
    """Parlato: energia concentrata in basso, inviluppo che sale piano."""
    t = np.arange(n) / SR
    sig = (np.sin(2 * np.pi * f0 * t)
           + 0.5 * np.sin(2 * np.pi * 2 * f0 * t)
           + 0.25 * np.sin(2 * np.pi * 3 * f0 * t))
    return _pcm(sig / 1.75 * amp)


def rumore_continuo(n: int = BLOCK, amp: float = 0.3) -> bytes:
    """Ventola, traffico: forte ma senza attacco secco."""
    return _pcm(np.random.default_rng(3).normal(0, amp, n))


def _stabilizza(det: ClapDetector, blocchi: int = 30, t0: float = 0.0) -> float:
    """Fa assestare il rumore di fondo, come nei primi secondi reali."""
    t = t0
    for _ in range(blocchi):
        det.feed(silenzio(), now=t)
        t += 0.064
    return t


print("--- 1. il battito viene riconosciuto ---")
d = ClapDetector(SR)
t = _stabilizza(d)
check("il fondo si è assestato basso", d.noise_floor < 0.01,
      f"({d.noise_floor:.4f})")
riconosciuto = d.feed(battito(), now=t)
check("un battito attiva il rilevatore", riconosciuto is True,
      f"(picco {d.last_peak:.2f}, acuti {d.last_hf_ratio:.2f})")

print("--- 2. la voce NON attiva ---")
d = ClapDetector(SR)
t = _stabilizza(d)
attivazioni = 0
for _ in range(40):          # ~2,5 s di parlato continuo
    if d.feed(voce(), now=t):
        attivazioni += 1
    t += 0.064
check("40 blocchi di voce non attivano nulla", attivazioni == 0,
      f"({attivazioni} falsi positivi, acuti {d.last_hf_ratio:.2f})")

print("--- 3. un rumore continuo NON attiva ---")
d = ClapDetector(SR)
t = _stabilizza(d)
attivazioni = 0
for _ in range(40):
    if d.feed(rumore_continuo(), now=t):
        attivazioni += 1
    t += 0.064
check("il rumore continuo non attiva (manca l'attacco secco)",
      attivazioni <= 1, f"({attivazioni} attivazioni)")

print("--- 4. periodo refrattario ---")
d = ClapDetector(SR)
t = _stabilizza(d)
primo = d.feed(battito(), now=t)
subito = d.feed(battito(), now=t + 0.05)      # 50 ms dopo: e' l'eco
dopo = d.feed(silenzio(), now=t + 0.3)
d.feed(silenzio(), now=t + 0.35)
secondo = d.feed(battito(), now=t + 0.6)
check("il primo battito passa", primo is True)
check("l'eco entro 250 ms viene ignorata", subito is False)
check("un secondo battito dopo la pausa passa", secondo is True)

print("--- 5. doppio battito ---")
d2 = ClapDetector(SR, claps_required=2)
t = _stabilizza(d2)
uno = d2.feed(battito(), now=t)
check("un solo battito non basta", uno is False)
d2.feed(silenzio(), now=t + 0.3)
due = d2.feed(battito(), now=t + 0.45)
check("il secondo entro la finestra attiva", due is True)

print("--- 6. il fondo non si alza dopo i battiti ---")
d = ClapDetector(SR)
t = _stabilizza(d)
fondo_prima = d.noise_floor
for _ in range(5):
    d.feed(battito(), now=t)
    t += 0.3
    d.feed(silenzio(), now=t)
    t += 0.064
check("il rilevatore non si assorda da solo",
      d.noise_floor < fondo_prima * 3 + 0.005,
      f"({fondo_prima:.4f} -> {d.noise_floor:.4f})")

print("--- 7. rilevamento del parlato per tenere aperta la finestra ---")
d = ClapDetector(SR)
_stabilizza(d)
d.feed(voce())
check("la voce risulta parlato", d.is_speech() is True, f"(rms {d.last_rms:.4f})")
d.feed(silenzio())
check("il silenzio no", d.is_speech() is False, f"(rms {d.last_rms:.4f})")

print("--- 8. la macchina a stati in JarvisLive ---")
live: Any = M.JarvisLive.__new__(M.JarvisLive)
live._clap = ClapDetector(SR)
live._armed_until = 0.0

logged: list[str] = []
stati: list[str] = []
live.ui = type("U", (), {
    "muted": False,
    "write_log": lambda self, t: logged.append(t),
    "set_state": lambda self, s: stati.append(s),
    "clap_ack": lambda self: logged.append("CLAP_ACK"),
})()

check("si parte dormienti", live._is_armed() is False)
live._on_clap()
check("dopo il battito è in ascolto", live._is_armed() is True)
check("la finestra dura LISTEN_WINDOW_S",
      abs((live._armed_until - M.time.monotonic()) - M.LISTEN_WINDOW_S) < 0.5,
      f"({M.LISTEN_WINDOW_S}s)")
check("la mesh ha avuto il riscontro", "CLAP_ACK" in logged)
check("lo stato passa a LISTENING", stati[-1] == "LISTENING")

live._disarm()
check("il disarmo riporta dormienti", live._is_armed() is False)
check("lo stato passa a DORMANT", stati[-1] == "DORMANT")

live._armed_until = M.time.monotonic() - 1.0
check("una finestra scaduta non è armata", live._is_armed() is False)

print("--- 9. lo stato DORMANT esiste nella UI ---")
import ui as U  # noqa: E402

check("DORMANT è fra gli stati", "DORMANT" in U.MainWindow.STATES)
etichetta, floor, gain = U.MainWindow.STATES["DORMANT"]
check("l'etichetta dice cosa fare", etichetta == "BATTI LE MANI", etichetta)
check("la massa si smorza", gain < 0.6, f"(gain {gain})")
check("nessuna energia di fondo", floor == 0.0)

print("--- 10. il proattivo tace da dormiente ---")
src = open("main.py", encoding="utf-8").read()
i = src.find("async def _run_proactive_mode")
corpo = src[i:i + 1200]
check("il proattivo controlla _is_armed", "_is_armed()" in corpo)

print("--- 11. il cancello è davvero nella callback ---")
j = src.find("def callback(indata")
cb = src[j:j + 1400]
check("il rilevatore gira sempre", "self._clap.feed(data)" in cb)
check("senza battito l'audio viene scartato", "if not self._is_armed():" in cb)
check("il cancello precede l'invio",
      cb.find("if not self._is_armed():") < cb.find("_enqueue_audio"))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
