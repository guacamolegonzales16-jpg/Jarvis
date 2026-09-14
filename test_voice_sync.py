"""Verifica che la mesh si muova a tempo con l'audio riprodotto."""
import math
import os
import sys
import time
from typing import Any
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PyQt6.QtGui import QImage, QPainter  # noqa: E402

import main as M  # noqa: E402
import ui as U  # noqa: E402

ok = fail = 0


def check(label, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# --- audio finto ma realistico: tono a 180 Hz modulato in "sillabe" -------
SR = 24000


def speech_like(seconds: float, syll_hz: float = 4.0, amp: float = 0.35):
    n = int(SR * seconds)
    t = np.arange(n) / SR
    carrier = np.sin(2 * np.pi * 180 * t)
    envelope = (np.sin(2 * np.pi * syll_hz * t) * 0.5 + 0.5) ** 2
    sig = carrier * envelope * amp
    return (sig * 32767).astype(np.int16).tobytes(), envelope


print("--- 1. calcolo dell'inviluppo in main.py ---")
levels_captured = []


class StubUI:
    muted = False

    def push_voice_envelope(self, levels):
        levels_captured.extend(levels)

    def silence_voice(self):
        levels_captured.append("SILENZIO")


live: Any = M.VoidLive.__new__(M.VoidLive)
live.ui = StubUI()

pcm, env = speech_like(1.0)
live._send_voice_envelope(pcm)
attesi = math.ceil(SR / 512)
check("un campione ogni 512 (~21 ms)", len(levels_captured) == attesi,
      f"({len(levels_captured)} per 1 s, attesi {attesi})")
vals = [v for v in levels_captured if isinstance(v, float)]
check("RMS nell'intervallo atteso", min(vals) >= 0.0 and max(vals) < 0.4,
      f"(min {min(vals):.3f}  max {max(vals):.3f})")

# l'inviluppo misurato deve seguire quello vero del segnale
piene = SR // 512                      # finestre complete, senza padding
true_env = env[: piene * 512].reshape(piene, 512).mean(axis=1)
corr = float(np.corrcoef(vals[:piene], true_env)[0, 1])
check("l'inviluppo segue il segnale reale", corr > 0.9, f"(correlazione {corr:.3f})")

print("--- 2. robustezza del calcolo ---")
levels_captured.clear()
live._send_voice_envelope(b"")
check("blocco vuoto ignorato", len(levels_captured) == 0)
live._send_voice_envelope(b"\x00\x01" * 100)   # non multiplo di 512
check("blocco corto gestito col padding", len(levels_captured) == 1,
      f"({len(levels_captured)})")

print("--- 3. la mesh consuma l'inviluppo ---")
jui = U.VoidUI("face.png")
app, win = jui._app, jui._win
win.resize(1000, 760)
win.show()
app.processEvents()
mesh = win._mesh

jui.set_state("SPEAKING")
app.processEvents()
check("in RISPOSTA l'energia di fondo è bassa", mesh._floor <= 0.10,
      f"(floor {mesh._floor})")

mesh.silence_voice()
mesh._voice = 0.0
jui.push_voice_envelope([0.30] * 3)
before = len(mesh._voice_q)
mesh._tick()
check("un campione consumato per frame", len(mesh._voice_q) == before - 1,
      f"({before} -> {len(mesh._voice_q)})")
check("la voce alza il livello", mesh._voice > 0.15, f"({mesh._voice:.3f})")

print("--- 4. niente ritardo accumulato ---")
mesh.silence_voice()
jui.push_voice_envelope([0.2] * 200)     # molto più di quanto stia in coda
check("la coda resta corta", len(mesh._voice_q) <= mesh.VOICE_MAX_LAG,
      f"({len(mesh._voice_q)} campioni, tetto {mesh.VOICE_MAX_LAG})")

print("--- 5. silenzio: la massa torna a riposo ---")
mesh.silence_voice()
for _ in range(60):
    mesh._tick()
check("la voce decade a zero", mesh._voice < 0.02, f"({mesh._voice:.4f})")

print("--- 6. la massa segue il ritmo (test sul disegno) ---")
# Si alternano frame forti e frame deboli e si misura quanto la mesh
# disegna: se il movimento è agganciato alla voce, deve cambiare davvero.
def draw_area(level: float) -> int:
    mesh.silence_voice()
    mesh._voice = level
    img = QImage(mesh.width(), mesh.height(), QImage.Format.Format_RGB32)
    img.fill(0)
    mesh.render(img)
    step = 5
    return sum(
        1
        for x in range(0, img.width(), step)
        for y in range(0, img.height(), step)
        if img.pixelColor(x, y).lightness() > 40
    )


quiet = draw_area(0.0)
loud = draw_area(0.9)
check("a voce alta la massa è più estesa/luminosa", loud > quiet * 1.10,
      f"(silenzio {quiet} -> voce {loud}, +{(loud/quiet-1)*100:.0f}%)")

print("--- 7. sincronia su una frase intera ---")
mesh.silence_voice()
mesh._voice = 0.0
pcm, _ = speech_like(2.0, syll_hz=3.5)
levels_captured.clear()
live._send_voice_envelope(pcm)
env_full = [v for v in levels_captured if isinstance(v, float)]

# Si simula la riproduzione: il thread audio spinge un blocco alla volta,
# la UI ne consuma uno per frame — come accade davvero.
traccia = []
for i in range(0, len(env_full), 2):
    mesh.push_voice(env_full[i:i + 2])
    mesh._tick()
    mesh._tick()
    traccia.append(mesh._voice)

picchi = sum(
    1
    for i in range(1, len(traccia) - 1)
    if traccia[i] > traccia[i - 1] and traccia[i] > traccia[i + 1] and traccia[i] > 0.25
)
check("la mesh pulsa una volta per sillaba", 4 <= picchi <= 10,
      f"({picchi} picchi su 2 s a 3,5 sillabe/s)")
check("il livello resta nei limiti", min(traccia) >= 0.0 and max(traccia) <= 1.0,
      f"(max {max(traccia):.2f})")

print("--- 8. costo aggiuntivo ---")
target = QImage(mesh.width(), mesh.height(), QImage.Format.Format_RGB32)
mesh._voice = 0.6
t0 = time.perf_counter()
for _ in range(60):
    mesh._tick()
    mesh.render(target)
dt = (time.perf_counter() - t0) / 60
check("resta ampiamente entro il frame", dt < 0.022, f"({dt*1000:.1f} ms/frame)")

print("--- 9. la cadenza si adatta a quel che succede ---")
# La massa costava il 37% di un core in continuazione, anche ferma. Da
# ferma ruota lentissima: disegnarla 45 volte al secondo era spreco.
m = U.FlowMesh()
m._floor = 0.0
m._energy = 0.0
m._voice = 0.0
m._voice_q.clear()
m._tick()
check("da ferma rallenta", m._timer.interval() == U.FlowMesh.FRAME_MS_CALMO,
      f"({m._timer.interval()} ms)")

m.push_voice([0.5] * 3)
m._tick()
check("quando parla torna piena", m._timer.interval() == U.FlowMesh.FRAME_MS,
      f"({m._timer.interval()} ms)")

m2 = U.FlowMesh()
m2._floor = 0.0
m2.bump(0.9)
m2._tick()
check("anche quando si scrive", m2._timer.interval() == U.FlowMesh.FRAME_MS)

for _ in range(500):
    m2._tick()
check("e torna a riposo da sola",
      m2._timer.interval() == U.FlowMesh.FRAME_MS_CALMO)
check("la cadenza ridotta e' davvero piu' lenta",
      U.FlowMesh.FRAME_MS_CALMO > U.FlowMesh.FRAME_MS)

print("--- 10. rallentare non rallenta il movimento ---")
# Il punto della modifica: se il movimento dipendesse dai fotogrammi,
# a 24 al secondo la massa ruoterebbe alla meta' della velocita'.


def dopo_un_secondo(intervallo: int, attributo: str, partenza: float = 0.0):
    mm = U.FlowMesh()
    mm._scegli_cadenza = lambda: None          # type: ignore[method-assign]
    mm._timer.setInterval(intervallo)
    mm._floor = 0.0
    mm._energy = partenza
    for _ in range(round(1000 / intervallo)):
        mm._tick()
    return getattr(mm, attributo)


veloce = dopo_un_secondo(U.FlowMesh.FRAME_MS, "_rot_y")
lento = dopo_un_secondo(U.FlowMesh.FRAME_MS_CALMO, "_rot_y")
check("la rotazione e' la stessa a entrambe le cadenze",
      abs(veloce - lento) / veloce < 0.06,
      f"({veloce:.5f} vs {lento:.5f})")

veloce = dopo_un_secondo(U.FlowMesh.FRAME_MS, "_energy", 1.0)
lento = dopo_un_secondo(U.FlowMesh.FRAME_MS_CALMO, "_energy", 1.0)
check("e anche il decadimento dell'energia",
      abs(veloce - lento) / veloce < 0.06,
      f"({veloce:.5f} vs {lento:.5f})")

print("--- 11. la scia dura uguale ---")
# Il velo nero si applica una volta per fotogramma: a meta' dei
# fotogrammi, con lo stesso velo, la scia durerebbe il doppio.
resti = []
for intervallo in (U.FlowMesh.FRAME_MS, U.FlowMesh.FRAME_MS_CALMO):
    mm = U.FlowMesh()
    mm._timer.setInterval(intervallo)
    velo = mm._velo_scia() / 255.0
    resti.append((1 - velo) ** (250.0 / intervallo))
check("dopo 250 ms ne resta la stessa quantita'",
      abs(resti[0] - resti[1]) < 0.01, f"({resti[0]:.4f} vs {resti[1]:.4f})")
mm = U.FlowMesh()
mm._timer.setInterval(U.FlowMesh.FRAME_MS_CALMO)
check("alla cadenza ridotta il velo e' piu' opaco",
      mm._velo_scia() > 82, f"({mm._velo_scia()})")

print("--- 12. i punti non si riallocano ogni fotogramma ---")
m3 = U.FlowMesh()
m3.resize(700, 700)
primo_poligono = m3._meridiani[0][0]
img3 = QImage(700, 700, QImage.Format.Format_RGB32)
pp = QPainter(img3)
m3._draw_mesh(pp, 700, 700)
pp.end()
check("i poligoni sono gli stessi di prima", m3._meridiani[0][0] is primo_poligono)
check("e della misura giusta",
      len(m3._meridiani) == U.NLON and primo_poligono.size() == U.NLAT + 1
      and all(poly.size() == U.NLON + 1 for poly, _ in m3._paralleli))
check("i punti sono stati aggiornati, e la vista scrive nel poligono",
      primo_poligono.at(3).x() == m3._meridiani[0][1][3, 0] != 0.0)
penne = len(m3._penne)
pp = QPainter(img3)
m3._draw_mesh(pp, 700, 700)
pp.end()
check("allo stesso stato le penne si riusano", len(m3._penne) == penne, f"({penne})")

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
