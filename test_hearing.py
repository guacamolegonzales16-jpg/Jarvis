"""
test_hearing.py
----------------
Verifica gli accorgimenti che migliorano quanto V.O.I.D. capisce:
il pre-rullo che recupera la prima parola, il guadagno automatico che
alza un microfono debole, e il vocabolario dei nomi propri.

Uso:
    python test_hearing.py
"""

from __future__ import annotations

import sys
from typing import Any

import numpy as np

import main as M
from core.mic_preprocess import WAKE_SKIP_S, AutoGain, PreRoll
from core.wake_word import WakeWordDetector
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

SR = 16000
BLOCK = 1024          # 64 ms, come CHUNK_SIZE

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


def parlato(amp: float = 0.3, n: int = BLOCK) -> bytes:
    t = np.arange(n) / SR
    sig = np.sin(2 * np.pi * 180 * t) + 0.5 * np.sin(2 * np.pi * 400 * t)
    return _pcm(sig / 1.5 * amp)


def picco(v: bytes) -> float:
    x = np.frombuffer(v, dtype=np.int16).astype(np.float32) / 32768.0
    return float(np.abs(x).max()) if x.size else 0.0


print("--- 1. il pre-rullo tiene l'audio recente ---")
pr = PreRoll(SR, seconds=1.4, block_samples=BLOCK)
t = 100.0
for i in range(40):
    pr.push(bytes([i % 251]) * 8, t)
    t += 0.064
check("l'anello non cresce all'infinito", len(pr) <= 23, f"({len(pr)} blocchi)")
check("copre circa il tempo richiesto", 20 <= len(pr) <= 23, f"({len(pr)})")

print("--- 2. consegna solo ciò che segue il richiamo ---")
pr = PreRoll(SR, block_samples=BLOCK)
t = 200.0
istante_richiamo = t + 0.128
for i in range(20):
    pr.push(bytes([i]) * 8, t)
    t += 0.064
recuperati = pr.drain_since(istante_richiamo + WAKE_SKIP_S)
check("qualcosa viene recuperato", len(recuperati) > 0, f"({len(recuperati)})")
check("scarta ciò che precede il richiamo", len(recuperati) < 20,
      f"({len(recuperati)} su 20)")
check("l'anello si svuota dopo la consegna", len(pr) == 0)
check("una seconda consegna non ripete nulla",
      pr.drain_since(0.0) == [])

print("--- 3. il guadagno alza un microfono debole ---")
g = AutoGain()
debole = parlato(amp=0.05)          # microfono molto basso
uscita = debole
for _ in range(30):
    uscita = g.process(debole)
check("il guadagno è salito", g.gain > 2.0, f"({g.gain:.1f}x)")
check("il livello si avvicina al bersaglio",
      0.25 < picco(uscita) < 0.75, f"(picco {picco(uscita):.2f})")
check("non satura", picco(uscita) <= 1.0)

print("--- 4. un segnale già forte non viene toccato ---")
g2 = AutoGain()
forte = parlato(amp=0.6)
uscita = forte
for _ in range(30):
    uscita = g2.process(forte)
check("guadagno vicino a 1", g2.gain < 1.4, f"({g2.gain:.2f}x)")
check("nessuna distorsione", picco(uscita) <= 1.0, f"(picco {picco(uscita):.2f})")

print("--- 5. il silenzio non fa esplodere il guadagno ---")
g3 = AutoGain()
silenzio = _pcm(np.random.default_rng(2).normal(0, 0.002, BLOCK))
for _ in range(60):
    g3.process(silenzio)
check("il rumore di fondo non viene amplificato", g3.gain <= 1.5,
      f"({g3.gain:.2f}x)")

print("--- 6. il limitatore evita il taglio netto ---")
g4 = AutoGain()
g4.gain = 8.0
uscita = g4.process(parlato(amp=0.5))
x = np.frombuffer(uscita, dtype=np.int16).astype(np.float32) / 32768.0
saturati = int(np.sum(np.abs(x) >= 0.999))
check("quasi nessun campione al fondo scala", saturati < x.size * 0.02,
      f"({saturati} su {x.size})")

print("--- 7. il rilevatore dice quando è avvenuto il richiamo ---")
d = WakeWordDetector(SR)
check("last_wake_at esiste da subito", hasattr(d, "last_wake_at"))
check("parte a zero", d.last_wake_at == 0.0)

print("--- 8. la catena in JarvisLive ---")
live: Any = M.JarvisLive.__new__(M.JarvisLive)
live._wake = WakeWordDetector(SR)
live._armed_until = 0.0
live._preroll = PreRoll(SR, block_samples=BLOCK)
live._gain = AutoGain()
inviati: list[dict] = []
live._enqueue_audio = inviati.append
live.ui = type("U", (), {
    "muted": False, "write_log": lambda self, t: None,
    "set_state": lambda self, s: None, "wake_ack": lambda self: None,
})()

# Si simula: richiamo, e subito dopo l'utente parla mentre il
# riconoscitore sta ancora chiudendo la frase.
adesso = M.time.monotonic()
live._wake.last_wake_at = adesso
for i in range(6):
    live._preroll.push(parlato(), adesso + 0.2 + i * 0.064)
live._on_wake()
check("il pre-rullo viene consegnato", len(inviati) > 0,
      f"({len(inviati)} blocchi)")
check("l'audio consegnato ha il formato giusto",
      all(b["mime_type"].startswith("audio/pcm") for b in inviati))
check("l'anello si svuota", len(live._preroll) == 0)
check("l'ascolto e' aperto", live._is_armed() is True)

print("--- 9. il vocabolario dei nomi propri ---")
import actions.spotify_control as SP  # noqa: E402

SP.is_linked = lambda: False          # type: ignore[assignment]
check("senza Spotify non solleva", SP.known_names() == [])

SP.is_linked = lambda: True           # type: ignore[assignment]
SP._api = lambda m, p, **k: {         # type: ignore[assignment]
    "items": [{"name": "Måneskin"}, {"name": "Pink Floyd"},
              {"name": "Måneskin"}],
}
nomi = SP.known_names()
check("raccoglie i nomi", "Måneskin" in nomi and "Pink Floyd" in nomi, str(nomi))
check("niente duplicati", len(nomi) == len(set(n.lower() for n in nomi)),
      str(nomi))


def _esplode(*a, **k):
    raise RuntimeError("Spotify giù")


SP._api = _esplode                    # type: ignore[assignment]
check("se Spotify cade non solleva", SP.known_names() == [])

print("--- 10. il vocabolario entra nel prompt ---")
live2: Any = M.JarvisLive.__new__(M.JarvisLive)
live2._vocab_cache = None
live2._memory_bridge = M.MemoryMCPBridge()
live2._use_external_voice = False
SP.is_linked = lambda: True           # type: ignore[assignment]
SP._api = lambda m, p, **k: {"items": [{"name": "Wais"}]}   # type: ignore[assignment]

hint = M.JarvisLive._vocabulary_hint(live2)
check("l'artista finisce nel vocabolario", "Wais" in hint, hint[:80])
check("spiega al modello cosa farne", "invece" in hint and "orecchio" in hint)
check("la seconda chiamata usa la cache",
      M.JarvisLive._vocabulary_hint(live2) is live2._vocab_cache)

live2._vocab_cache = None
cfg = M.JarvisLive._build_config(live2)
check("arriva nel prompt di sistema",
      "NOMI CONOSCIUTI" in str(cfg.system_instruction))

print("--- 11. l'istruzione sui nomi propri ---")
prompt = open("core/prompt.txt", encoding="utf-8").read()
check("il prompt parla dei nomi propri", "HEARING PROPER NAMES" in prompt)
check("dice di non inventare varianti", "do not invent a variant" in prompt)
check("per la musica manda a Spotify", "pass what you heard to the" in prompt)
check("meglio chiedere che sbagliare", "worse than asking" in prompt)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
