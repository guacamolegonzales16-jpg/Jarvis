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


def batti(det, t, blocchi_dopo=10):
    """Un battito completo: l'impulso e il silenzio che lo segue.

    Il rilevatore conferma solo al blocco successivo, perche' e' li' che
    si vede se il suono e' decaduto: un battito si spegne, una tastiera no.
    """
    esito = det.feed(battito(), now=t)
    t += 0.064
    for _ in range(blocchi_dopo):
        esito = det.feed(silenzio(), now=t) or esito
        t += 0.064
    return esito, t


def rumore_ripetuto(det, t, colpi, passo=0.13):
    """Impulsi secchi ravvicinati: tastiera, dita che tamburellano."""
    attivazioni = 0
    for _ in range(colpi):
        if det.feed(battito(), now=t):
            attivazioni += 1
        t += passo / 2
        if det.feed(silenzio(), now=t):
            attivazioni += 1
        t += passo / 2
    return attivazioni, t


print("--- 1. il battito viene riconosciuto ---")
d = ClapDetector(SR)
t = _stabilizza(d)
check("il fondo si è assestato basso", d.noise_floor < 0.01,
      f"({d.noise_floor:.4f})")
riconosciuto, t = batti(d, t)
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
primo, t = batti(d, t)
check("il primo battito passa", primo is True)
for _ in range(8):                    # pausa lunga
    d.feed(silenzio(), now=t); t += 0.064
secondo, t = batti(d, t)
check("un secondo battito dopo la pausa passa", secondo is True)

print("--- 4b. RUMORI RIPETUTI: non devono attivare ---")
d = ClapDetector(SR)
t = _stabilizza(d)
attivazioni, t = rumore_ripetuto(d, t, colpi=8, passo=0.13)
check("8 impulsi ravvicinati (tastiera) non aprono l'ascolto",
      attivazioni <= 1, f"({attivazioni} attivazioni su 8 colpi)")

d = ClapDetector(SR)
t = _stabilizza(d)
attivazioni, t = rumore_ripetuto(d, t, colpi=15, passo=0.10)
check("15 impulsi rapidi (tamburellare) non aprono l'ascolto",
      attivazioni <= 1, f"({attivazioni} attivazioni su 15 colpi)")

print("--- 4c. un impulso che non decade viene scartato ---")
d = ClapDetector(SR)
t = _stabilizza(d)
d.feed(battito(), now=t); t += 0.064
# il blocco dopo resta forte: e' un rumore che continua, non un battito
attivato = d.feed(rumore_continuo(amp=0.5), now=t)
check("suono che non si spegne: rifiutato", attivato is False)

print("--- 4d. dopo una raffica resta sordo un momento ---")
d = ClapDetector(SR)
t = _stabilizza(d)
_, t = rumore_ripetuto(d, t, colpi=10, passo=0.11)
subito, t2 = batti(d, t)
check("un battito subito dopo la raffica non passa", subito is False)
for _ in range(40):                   # oltre il blocco di sordita'
    d.feed(silenzio(), now=t2); t2 += 0.064
dopo, _ = batti(d, t2)
check("passata la sordita' il battito torna a funzionare", dopo is True)

print("--- 5. doppio battito ---")


def doppio(det, t, colpi=2, distanza=0.26):
    """Colpi ravvicinati come li farebbe una persona, poi silenzio."""
    esito = False
    for i in range(colpi):
        det.feed(battito(), now=t); t += 0.064
        det.feed(silenzio(), now=t); t += 0.064
        if i < colpi - 1:
            attesa = distanza - 0.128
            while attesa > 0:
                det.feed(silenzio(), now=t); t += 0.064; attesa -= 0.064
    for _ in range(12):                 # silenzio: chiude l'isolamento
        esito = det.feed(silenzio(), now=t) or esito
        t += 0.064
    return esito, t


d2 = ClapDetector(SR, claps_required=2)
t = _stabilizza(d2)
uno, t = batti(d2, t)
check("un solo battito non basta", uno is False)
due, t = doppio(d2, t)
check("due battiti ravvicinati attivano", due is True)

# Con un solo battito richiesto, batterne due resta un richiamo valido:
# capita di farlo per abitudine e non deve essere scambiato per rumore.
d1 = ClapDetector(SR, claps_required=1)
t = _stabilizza(d1)
tolleranza, t = doppio(d1, t)
check("due battiti valgono comunque come richiamo", tolleranza is True)

# Tre o piu' invece sono rumore.
d1b = ClapDetector(SR, claps_required=1)
t = _stabilizza(d1b)
troppi, t = doppio(d1b, t, colpi=4, distanza=0.20)
check("quattro colpi ravvicinati sono rumore, non richiamo",
      troppi is False)

print("--- 6. il fondo non si alza dopo i battiti ---")
d = ClapDetector(SR)
t = _stabilizza(d)
fondo_prima = d.noise_floor
for _ in range(5):
    _, t = batti(d, t, blocchi_dopo=12)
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
# _on_clap consegna il pre-rullo: senza questi attributi non gira.
from core.mic_preprocess import AutoGain, PreRoll  # noqa: E402

live._preroll = PreRoll(SR, block_samples=BLOCK)
live._gain = AutoGain()
live._enqueue_audio = lambda _b: None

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
cb = src[j:src.find("with sd.InputStream", j)]
check("il rilevatore gira sempre", "self._clap.feed(data" in cb)
check("senza battito l'audio viene scartato", "if not self._is_armed():" in cb)
check("il cancello precede l'invio",
      cb.find("if not self._is_armed():") < cb.find("_enqueue_audio"))
check("il pre-rullo registra anche da dormiente",
      cb.find("_preroll.push") < cb.find("if not self._is_armed():"))
check("il rilevatore riceve l'audio grezzo, non amplificato",
      cb.find("_clap.feed(data") < cb.find("_gain.process"))
check("solo cio che si invia passa dal guadagno", "_gain.process(data)" in cb)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
