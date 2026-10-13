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
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

import main as M
from core.mic_preprocess import (
    ANTICIPO_RICHIAMO_S,
    ATTESA_DOPO_RICHIAMO_S,
    PAUSA_BLOCCHI,
    AutoGain,
    PreRoll,
    inizio_comando,
)
from core.wake_word import WakeWordDetector
from core.console import assicura_utf8

# Prima di qualunque prova: i nomi di Spotify "per il prossimo avvio" si
# scrivono in una cartella usa e getta. Quelli veri li legge l'avvio di
# V.O.I.D., e un nome finto finirebbe nel suo prompt.
M.NOMI_SPOTIFY_PATH = Path(tempfile.mkdtemp(prefix="void-test-hearing-")) / "nomi_spotify.json"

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
recuperati = pr.drain_since(istante_richiamo)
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

print("--- 8. la catena in VoidLive ---")
live: Any = M.VoidLive.__new__(M.VoidLive)
live._wake = WakeWordDetector(SR)
live._armed_until = 0.0
# La modalita' umana tiene l'ascolto sempre aperto: qui si prova il
# richiamo, quindi va spenta. L'oggetto e' costruito a mano e non
# passa da __init__, che e' dove il campo nasce.
live._umano = False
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
live._recupero_fino = 0.0
for i in range(6):
    live._preroll.push(parlato(), adesso + 0.2 + i * 0.064)
live._on_wake()
check("al richiamo non si consegna subito: si aspetta un attimo",
      len(inviati) == 0 and live._recupero_fino > adesso,
      f"(attesa {live._recupero_fino - adesso:.2f} s)")
check("e l'attesa e' quella dichiarata",
      abs(live._recupero_fino - adesso - ATTESA_DOPO_RICHIAMO_S) < 1e-9)
check("l'ascolto e' aperto", live._is_armed() is True)


class FintoLoop:
    """call_soon_threadsafe che esegue subito: qui non c'e' un event loop."""

    def call_soon_threadsafe(self, fn, *args):
        fn(*args)


live._consegna_recupero(FintoLoop())
check("passata l'attesa il pre-rullo viene consegnato", len(inviati) > 0,
      f"({len(inviati)} blocchi)")
check("l'audio consegnato ha il formato giusto",
      all(b["mime_type"].startswith("audio/pcm") for b in inviati))
check("l'anello si svuota", len(live._preroll) == 0)
check("e l'attesa e' finita", live._recupero_fino == 0.0)

# Gia' sveglio (un secondo richiamo dentro la finestra): l'audio sta gia'
# andando a Gemini, e recuperarlo lo manderebbe due volte.
live._wake.last_wake_at = M.time.monotonic()
live._on_wake()
check("un richiamo da gia' svegli non ricomincia il recupero", live._recupero_fino == 0.0)

print("--- 8b. da dove comincia il comando ---")
# Blocchi da 32 ms come quelli veri, attorno a un richiamo all'istante 10.
PASSO = 512 / SR
RICHIAMO = 10.0


def fila(livelli: list[float], da: float) -> list[tuple[float, bytes]]:
    return [(da + i * PASSO, parlato(amp=a, n=512) if a > 0 else bytes(1024))
            for i, a in enumerate(livelli)]


# Tutta la finestra, da 0,33 s prima a 0,2 s dopo: circa 17 blocchi.
N = int(round((ANTICIPO_RICHIAMO_S + 0.20) / PASSO))
inizio = RICHIAMO - ANTICIPO_RICHIAMO_S

# a) comando attaccato a "void": voce dall'inizio alla fine.
bl = fila([0.3] * N, inizio)
check("comando attaccato: si manda tutto dall'anticipo", inizio_comando(bl, RICHIAMO) == 0)

# b) "ok void" e poi silenzio: coda di void, poi pausa lunga.
bl = fila([0.3] * 4 + [0.0] * (N - 4), inizio)
check("richiamo da solo: la coda di void resta fuori", inizio_comando(bl, RICHIAMO) == N,
      f"({inizio_comando(bl, RICHIAMO)} su {N})")

# c) coda di void, pausa, e poi il comando.
bl = fila([0.3] * 3 + [0.0] * 8 + [0.3] * (N - 11), inizio)
check("pausa e poi comando: si parte dal comando", inizio_comando(bl, RICHIAMO) == 11)

# d) un buco breve (la "tt" di "metti") non e' una pausa.
buco = PAUSA_BLOCCHI - 2
bl = fila([0.3] * 4 + [0.0] * buco + [0.3] * (N - 4 - buco), inizio)
check("un buco da consonante non taglia niente", inizio_comando(bl, RICHIAMO) == 0)

# e) una pausa che comincia tardi e' dentro il comando: non si taglia.
tardi = int(round((ANTICIPO_RICHIAMO_S + 0.15) / PASSO))
bl = fila([0.3] * tardi + [0.0] * (N - tardi), inizio)
check("una pausa dentro il comando non taglia l'inizio", inizio_comando(bl, RICHIAMO) == 0)

# f) col rumore: il silenzio non e' zero, e' il fondo della stanza —
#    misurato sui blocchi prima della finestra. Qui e' al 15% della voce:
#    sopra la soglia sul solo picco (8%), ma riconosciuto grazie al fondo.
rumore_prima = fila([0.045] * 20, inizio - 20 * PASSO)
bl = rumore_prima + fila([0.3] * 4 + [0.045] * (N - 4), inizio)
check("col rumore di fondo la pausa si riconosce lo stesso",
      inizio_comando(bl, RICHIAMO) == len(bl),
      f"({inizio_comando(bl, RICHIAMO)} su {len(bl)})")
check("e i blocchi prima della finestra non partono mai",
      inizio_comando(rumore_prima + fila([0.3] * N, inizio), RICHIAMO) == 20)

# g) il caso trovato dal test: pre-rullo tutto parlato, niente silenzio
#    prima. Il "fondo" e' la voce stessa, e non deve far sembrare silenzio
#    il comando.
parlato_prima = fila([0.3] * 20, inizio - 20 * PASSO)
check("parlando di fila il comando non viene tagliato",
      inizio_comando(parlato_prima + fila([0.3] * N, inizio), RICHIAMO) == 20)
variabile = fila([0.3, 0.12, 0.25, 0.1, 0.3, 0.15] * 4, inizio - 24 * PASSO)
check("nemmeno con una voce che sale e scende",
      inizio_comando(variabile + fila([0.3, 0.12, 0.25, 0.1, 0.3, 0.15] * 3, inizio), RICHIAMO) == 24)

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
live2: Any = M.VoidLive.__new__(M.VoidLive)
live2._vocab_cache = None
live2._memory_bridge = M.MemoryMCPBridge()
live2._use_external_voice = False
SP.is_linked = lambda: True           # type: ignore[assignment]
SP._api = lambda m, p, **k: {"items": [{"name": "Wais"}]}   # type: ignore[assignment]

hint = M.VoidLive._vocabulary_hint(live2)
check("l'artista finisce nel vocabolario", "Wais" in hint, hint[:80])
check("spiega al modello cosa farne", "invece" in hint and "orecchio" in hint)
check("la seconda chiamata usa la cache",
      M.VoidLive._vocabulary_hint(live2) is live2._vocab_cache)

live2._vocab_cache = None
cfg = M.VoidLive._configurazione_live(live2)
check("arriva nel prompt di sistema",
      "NOMI CONOSCIUTI" in str(cfg.system_instruction))

print("--- 10b. all'avvio i nomi dell'ultima volta, senza aspettare Spotify ---")
# La prima connessione aspettava i nomi freschi (tre chiamate di rete,
# ~0,5 s sul percorso dell'avvio). Adesso parte con quelli salvati.
import threading as _th  # noqa: E402
import time as _t  # noqa: E402
from concurrent.futures import Future as _Future  # noqa: E402

check("senza file, nessun nome salvato", M._nomi_spotify_salvati() == [])
M._salva_nomi_spotify([])
check("un elenco vuoto non si salva", not M.NOMI_SPOTIFY_PATH.exists())
M._salva_nomi_spotify(["Artista Salvato Zeta", "Måneskin"])
check("i nomi si salvano e si rileggono",
      M._nomi_spotify_salvati() == ["Artista Salvato Zeta", "Måneskin"], str(M._nomi_spotify_salvati()))


def _vivo_con(futuro: _Future[list[str]]) -> Any:
    v: Any = M.VoidLive.__new__(M.VoidLive)
    v._vocab_cache = None
    v._nomi_spotify = futuro
    return v


sp_in_attesa: _Future[list[str]] = _Future()      # Spotify che non ha ancora risposto
sp_avvio = _vivo_con(sp_in_attesa)
_t0 = _t.perf_counter()
sp_hint = M.VoidLive._vocabulary_hint(sp_avvio)
_attesa_ms = (_t.perf_counter() - _t0) * 1000
check("non aspetta Spotify", _attesa_ms < 300, f"({_attesa_ms:.0f} ms)")
check("usa i nomi dell'ultima volta", "Artista Salvato Zeta" in sp_hint, sp_hint[-80:])
check("e la connessione dopo li richiede", sp_avvio._vocab_cache is None)
sp_in_attesa.set_result(["Artista Salvato Zeta", "Nuovo Artista Kappa"])
sp_hint2 = M.VoidLive._vocabulary_hint(sp_avvio)
check("la connessione dopo ha quelli freschi", "Nuovo Artista Kappa" in sp_hint2)
check("e da li' in poi resta fisso", sp_avvio._vocab_cache == sp_hint2)

# Il primo avvio in assoluto non ha niente di salvato: si aspetta come prima.
M.NOMI_SPOTIFY_PATH.unlink()
sp_in_ritardo: _Future[list[str]] = _Future()
_th.Timer(0.2, lambda: sp_in_ritardo.set_result(["Artista Fresco Omega"])).start()
check("senza nomi salvati aspetta quelli freschi",
      "Artista Fresco Omega" in M.VoidLive._vocabulary_hint(_vivo_con(sp_in_ritardo)))

# Spotify che risponde vuoto (limite di richieste): restano quelli di prima.
M._salva_nomi_spotify(["Artista Salvato Zeta"])
sp_vuoto: _Future[list[str]] = _Future()
sp_vuoto.set_result([])
check("se Spotify risponde vuoto restano i nomi salvati",
      "Artista Salvato Zeta" in M.VoidLive._vocabulary_hint(_vivo_con(sp_vuoto)))

print("--- 11. l'istruzione sui nomi propri ---")
prompt = open("core/prompt.txt", encoding="utf-8").read()
check("il prompt parla dei nomi propri", "HEARING PROPER NAMES" in prompt)
check("dice di non inventare varianti", "do not invent a variant" in prompt)
check("per la musica manda a Spotify", "pass what you heard to the" in prompt)
check("meglio chiedere che sbagliare", "worse than asking" in prompt)

# Una conferma sola ("va bene", "ok") non e' una richiesta ne' un nome: nel
# banco un "Mhm." sentito "M&M" ha chiamato spotify con "Eminem", e nel
# diario una conferma su cinquanta riceveva un'offerta a voce. Il silenzio
# non e' fra le risposte possibili: chiesto "Say nothing", il modello
# pronuncia "Nessuna risposta richiesta" o tace senza chiudere il turno
# (docs/gemini-live.md). Una regola che zittisce tutto, poi, mangerebbe il
# "va bene" detto a una domanda: l'eccezione deve restare.
_regola_conferma = ""
for _riga in prompt.splitlines():
    if _riga.startswith("Acknowledgement alone:"):
        _regola_conferma = _riga
check("il prompt ha la regola della conferma sola, che non e' un nome",
      bool(_regola_conferma) and "it is not a name" in _regola_conferma)
check("si chiude con due parole fisse, non col silenzio",
      'exactly "Bene, signore."' in _regola_conferma and "Say nothing" not in _regola_conferma)
check("e il 'va bene' a una domanda o a un'offerta e' ancora il si'",
      "asked a question or made an offer" in _regola_conferma and "so do it" in _regola_conferma)

print("--- 12. la latenza: dove si aspettava senza motivo ---")
# Tre punti, tutti misurati. Insieme fanno circa quattro decimi di
# secondo su OGNI scambio, che si sentono tutti.
from pathlib import Path as _P  # noqa: E402

_sorgente = _P("main.py").read_text(encoding="utf-8")

blocco_ms = 1000 * M.CHUNK_SIZE / M.HZ_MICROFONO
check("il blocco del microfono è corto", blocco_ms <= 32,
      f"({blocco_ms:.0f} ms, era 64)")
check("ed è una potenza di due", M.CHUNK_SIZE in (256, 512, 1024))

check("l'uscita audio chiede un buffer piccolo",
      "latency=LATENZA_USCITA_S" in _sorgente)
check("e non lascia decidere a Windows",
      0.01 <= M.LATENZA_USCITA_S <= 0.12, f"({M.LATENZA_USCITA_S * 1000:.0f} ms)")
check("anche l'ingresso lo chiede", 'latency="low"' in _sorgente)

check("il silenzio di fine turno è breve",
      400 <= M.SILENZIO_FINE_TURNO_MS <= 600,
      f"({M.SILENZIO_FINE_TURNO_MS} ms, erano 700)")
check("ma non così breve da tagliare le pause",
      M.SILENZIO_FINE_TURNO_MS >= 350)

# I compromessi vanno spostati senza toccare il codice: il punto giusto
# dipende dal computer e da come parla la persona.
check("le regolazioni sono sovrascrivibili",
      "silenzio_fine_turno_ms" in _sorgente and "latenza_uscita_s" in _sorgente)
check("con un valore di riserva se la configurazione tace",
      M._regolazione("chiave_che_non_esiste", 42.0) == 42.0)

# E la configurazione arriva davvero fino alla sessione.

live_lat: Any = M.VoidLive.__new__(M.VoidLive)
live_lat._vocab_cache = None
live_lat._memory_bridge = M.MemoryMCPBridge()
live_lat._use_external_voice = False
cfg = M.VoidLive._configurazione_live(live_lat)
# I campi della configurazione sono tutti opzionali per la libreria: qui
# devono esserci, e se mancano il test deve fermarsi, non tirare avanti.
rtc = cfg.realtime_input_config
assert rtc is not None
vad = rtc.automatic_activity_detection
assert vad is not None
check("il valore arriva nella sessione",
      vad.silence_duration_ms == M.SILENZIO_FINE_TURNO_MS,
      str(vad.silence_duration_ms))
check("e la fine frase resta sensibile",
      "HIGH" in str(vad.end_of_speech_sensitivity))
check("parlargli sopra lo interrompe",
      "INTERRUPT" in str(rtc.activity_handling))

print("--- 13. il blocco corto non peggiora il richiamo ---")
# Cambiare la dimensione del blocco cambia cosa sente il riconoscitore:
# andava misurato, non supposto. Sul banco il blocco da 512 fa meglio di
# quello da 1024 — 89% contro 86%, e zero falsi invece di uno.
from core.wake_word import WakeWordDetector  # noqa: E402

det_corto = WakeWordDetector(SR)
silenzio_corto = np.zeros(M.CHUNK_SIZE, dtype=np.int16).tobytes()
check("il riconoscitore accetta il blocco nuovo",
      det_corto.feed(silenzio_corto, now=1.0) is False)
pr_corto = PreRoll(SR, block_samples=M.CHUNK_SIZE)
for i in range(80):
    pr_corto.push(silenzio_corto, 100.0 + i * blocco_ms / 1000)
atteso_blocchi = int(1.4 / (blocco_ms / 1000))
check("il pre-rullo copre ancora lo stesso tempo",
      abs(len(pr_corto) - atteso_blocchi) <= 2,
      f"({len(pr_corto)} blocchi per 1,4 s)")

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
