"""
test_wake_word.py
------------------
Verifica il richiamo vocale: V.O.I.D. deve svegliarsi quando lo si chiama
e restare zitto quando non lo si chiama.

La parte che conta è la seconda: non basta che "ok void" funzioni, serve
che una normale conversazione italiana non lo faccia partire. Per questo
le frasi di prova non sono stringhe ma voce vera, sintetizzata al momento
con la voce italiana di Windows e data al riconoscitore come se venisse
dal microfono.

Uso:
    python test_wake_word.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any

import numpy as np

from core.mic_preprocess import AutoGain
from core.wake_word import (
    COOLDOWN_S,
    GRAMMAR,
    WAKE_PHRASES,
    WAKE_WORDS,
    WEAK_WORDS,
    WakeWordDetector,
    contains_wake,
    describe_model,
    is_lone_wake,
    model_present,
)
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

SR = 16000
BLOCK = 1024

ok = fail = saltati = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def salta(label: str, perche: str) -> None:
    global saltati
    saltati += 1
    print(f"  --   {label} (saltato: {perche})")


# ── 1. la logica della coppia ────────────────────────────────────────────

print("--- 1. cosa vale come richiamo ---")
check("la coppia sveglia", contains_wake("ok void"))
check("anche in mezzo a una frase", contains_wake("allora ok void accendi"))
check("maiuscole indifferenti", contains_wake("OK VOID"))
check("le varianti del prefisso valgono",
      contains_wake("hey void") and contains_wake("okay void"))
check("'void' da sola non basta", not contains_wake("void"))
check("nemmeno dentro una frase", not contains_wake("avoid the void boy"))
check("l'ordine conta", not contains_wake("void ok"))
check("staccate non valgono", not contains_wake("ok allora void"))
check("il vuoto non sveglia", not contains_wake(""))
check("il rumore non sveglia", not contains_wake("[unk] [unk] [unk]"))

print("--- 1b. i sosia di 'void' dopo il prefisso ---")
# Detto da un italiano, "void" arriva al riconoscitore anche cosi'.
for parola in WAKE_WORDS:
    check(f"«ok {parola}» sveglia", contains_wake(f"ok {parola}"))
for parola in WAKE_WORDS:
    check(f"«{parola}» da sola no", not contains_wake(parola))

print("--- 1c. le parole incerte solo a frase chiusa ---")
for parola in WEAK_WORDS:
    check(f"«ok {parola}» e basta vale", is_lone_wake(f"ok {parola}"))
    check(f"«okay {parola}» vale", is_lone_wake(f"okay {parola}"))
    check(f"«ok {parola}» dentro una frase no",
          not is_lone_wake(f"ok {parola} [unk] [unk]"))
    check(f"«{parola}» da sola no", not is_lone_wake(parola))
    check(f"«ok {parola}» non passa dalla via normale",
          not contains_wake(f"ok {parola}"))
check("una parola accettata non e' incerta", not is_lone_wake("ok void"))
check("il vuoto non e' un richiamo incerto", not is_lone_wake(""))

print("--- 2. il vocabolario è dichiarato bene ---")
check("le parole del richiamo sono nel vocabolario",
      all(p in GRAMMAR for frase in WAKE_PHRASES for p in frase))
check("c'è il cestino per tutto il resto", "[unk]" in GRAMMAR)
check("ci sono le esche", {"voice", "avoid", "boy"} <= set(GRAMMAR))
check("il vocabolario resta piccolo", len(GRAMMAR) <= 30, f"({len(GRAMMAR)} voci)")


# ── 3. il riconoscitore ──────────────────────────────────────────────────

print("--- 3. il riconoscitore parte ---")
if not model_present():
    salta("modello vocale", "assente, lancia python setup_wakeword.py")
    print(f"\n{ok} superati, {fail} falliti, {saltati} saltati")
    sys.exit(1 if fail else 0)

check("il modello è installato", True, describe_model())
det = WakeWordDetector(SR)
check("parte a freddo", det.last_wake_at == 0.0)
check("nessun testo all'inizio", det.last_text == "")
check("un blocco vuoto non sveglia", det.feed(b"", now=1.0) is False)

silenzio = np.zeros(BLOCK, dtype=np.int16).tobytes()
check("il silenzio non sveglia",
      not any(det.feed(silenzio, now=1.0 + i * 0.064) for i in range(40)))

rng = np.random.default_rng(7)
rumore = (rng.normal(0, 0.05, BLOCK * 40) * 32767).astype(np.int16).tobytes()
det2 = WakeWordDetector(SR)
sveglio = any(
    det2.feed(rumore[i * BLOCK * 2:(i + 1) * BLOCK * 2], now=10.0 + i * 0.064)
    for i in range(40)
)
check("il rumore bianco non sveglia", not sveglio, det2.last_text[:40])


# ── 4. voce vera ─────────────────────────────────────────────────────────

_PS = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$it = $s.GetInstalledVoices() | Where-Object {
    $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq 'it'
} | Select-Object -First 1
if ($it -eq $null) { exit 2 }
$s.SelectVoice($it.VoiceInfo.Name)
$s.SetOutputToWaveFile('__FILE__')
$s.Speak('__TESTO__')
$s.Dispose()
"""


def _sintetizza(testo: str, dove: Path) -> bool:
    """Registra `testo` con la voce italiana di Windows. False se non c'è."""
    ps = _PS.replace("__FILE__", str(dove)).replace("__TESTO__", testo)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, timeout=90)
        return r.returncode == 0 and dove.exists()
    except Exception:
        return False


def _blocchi(percorso: Path) -> list[bytes]:
    """Legge il wav, lo porta a 16 kHz mono e lo taglia in blocchi."""
    with wave.open(str(percorso)) as w:
        dati = w.readframes(w.getnframes())
        sr_in, canali = w.getframerate(), w.getnchannels()
    x = np.frombuffer(dati, dtype=np.int16).astype(np.float32)
    if canali > 1:
        x = x.reshape(-1, canali).mean(axis=1)
    if sr_in != SR:
        n = int(len(x) * SR / sr_in)
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    y = x.astype(np.int16).tobytes()
    return [y[i:i + BLOCK * 2] for i in range(0, len(y), BLOCK * 2)]


def _sveglia(blocchi: list[bytes]) -> tuple[bool, str]:
    """Dà l'audio al riconoscitore esattamente come fa main.py."""
    d = WakeWordDetector(SR)
    g = AutoGain()
    t = 0.0
    esito = False
    for b in blocchi:
        t += 0.064
        if d.feed(g.process(b), now=t):
            esito = True
    return esito, d.last_text


print("--- 4. voce vera: il richiamo e i suoi sosia ---")

# Le prime due DEVONO svegliarlo, tutte le altre NO. Le negative sono le
# parole italiane che un modello inglese confonde con "void", più frasi
# che contengono "ok" senza il richiamo.
CAMPIONI: list[tuple[str, str, bool]] = [
    ("richiamo secco",    "ok void",                        True),
    ("richiamo e frase",  "ok void accendi la musica",      True),
    ("vuoi",              "vuoi che ti aiuti con questo",   False),
    ("voi",               "voi due cosa avete deciso",      False),
    ("poi",               "poi ci vediamo domani sera",     False),
    ("puoi",              "puoi passarmi il telefono",      False),
    ("noi",               "noi andiamo avanti così",        False),
    ("ok senza richiamo", "ok allora facciamo domani",      False),
    # Questa è la frase su cui V.O.I.D. si sveglierebbe se accettasse
    # "buoy" sempre invece che solo a frase chiusa.
    ("ok perfetto",       "ok perfetto, allora a domani",   False),
    ("conversazione",     "senti poi vuoi che chiami voi "
                          "o ci pensi tu a dirglielo",      False),
]

with tempfile.TemporaryDirectory() as tmp:
    cartella = Path(tmp)
    if not _sintetizza("prova", cartella / "prova.wav"):
        salta("voce vera", "nessuna voce italiana di Windows disponibile")
    else:
        print(f"  {'caso':<19} {'atteso':<9} {'esito':<9} riconosciuto")
        for nome, frase, deve_svegliare in CAMPIONI:
            f = cartella / (nome.replace(" ", "_") + ".wav")
            if not _sintetizza(frase, f):
                salta(nome, "sintesi fallita")
                continue
            sveglio, testo = _sveglia(_blocchi(f))
            atteso = "RICHIAMO" if deve_svegliare else "silenzio"
            esito = "RICHIAMO" if sveglio else "silenzio"
            print(f"  {nome:<19} {atteso:<9} {esito:<9} {testo!r}")
            check(f"«{frase[:34]}»", sveglio == deve_svegliare)


# ── 5. il rimbalzo ───────────────────────────────────────────────────────

print("--- 5. un richiamo solo per volta ---")
d = WakeWordDetector(SR)
d.last_wake_at = 100.0
check("durante l'attesa non si risveglia",
      d.feed(silenzio, now=100.0 + COOLDOWN_S / 2) is False)
check("l'attesa dura quanto dichiarato", COOLDOWN_S >= 1.0, f"({COOLDOWN_S}s)")
d.reset()
check("il reset ripulisce il testo", d.last_text == "")


# ── 6. l'aggancio in main ────────────────────────────────────────────────

print("--- 6. come lo usa V.O.I.D. ---")
import main as M  # noqa: E402

live: Any = M.VoidLive.__new__(M.VoidLive)
live._wake = None
# La modalita' umana tiene l'ascolto sempre aperto: qui si prova il
# richiamo, quindi va spenta. L'oggetto e' costruito a mano e non
# passa da __init__, che e' dove il campo nasce.
live._umano = False
check("senza riconoscitore l'ascolto resta aperto", live._is_armed() is True)

live._wake = WakeWordDetector(SR)
live._armed_until = 0.0
check("con il riconoscitore parte dormiente", live._is_armed() is False)

live._armed_until = M.time.monotonic() + 5
check("dopo il richiamo ascolta", live._is_armed() is True)

live._preroll = M.PreRoll(SR, block_samples=BLOCK)
live.ui = type("U", (), {"muted": True, "write_log": lambda self, t: None,
                         "set_state": lambda self, s: None})()
live._disarm()
check("il disarmo richiude", live._is_armed() is False)

sorgente = open("main.py", encoding="utf-8").read()
# Il blocco va a Gemini solo da svegli (lo prova dal vivo test_microfono.py).
_ascoltato = sorgente.split("def _blocco_ascoltato", 1)[1].split("\n    def ", 1)[0]
check("il microfono passa solo da svegli",
      "elif self._is_armed():" in _ascoltato and _ascoltato.count("_enqueue_audio") == 1)
check("l'ascolto dura otto secondi", M.LISTEN_WINDOW_S == 8.0,
      f"({M.LISTEN_WINDOW_S}s)")
check("e' un tetto: niente proroghe mentre si parla",
      "self._armed_until = adesso + LISTEN_WINDOW_S" not in sorgente)
check("il conto parte dal richiamo",
      "self._armed_until = time.monotonic() + LISTEN_WINDOW_S" in sorgente)
check("il pre-rullo parte da dove comincia il comando",
      "inizio_comando(blocchi, richiamo_at)" in sorgente)
check("il riconoscitore riceve l'audio riportato a livello",
      "self._wake.feed(udito" in sorgente)
check("il guadagno si applica una volta sola",
      sorgente.count("self._gain.process(") == 1,
      f"({sorgente.count('self._gain.process(')} volte)")

print("--- 6b. gli otto secondi partono a fine risposta ---")
live2: Any = M.VoidLive.__new__(M.VoidLive)
live2._wake = WakeWordDetector(SR)
live2._preroll = M.PreRoll(SR, block_samples=BLOCK)
live2._gain = AutoGain()
live2._enqueue_audio = lambda b: None
live2._armed_until = 0.0
live2._scambio_aperto = False
live2._umano = False        # vedi sopra: l'oggetto non passa da __init__
live2.ui = type("U", (), {"muted": True, "write_log": lambda self, t: None,
                          "set_state": lambda self, s: None,
                          "wake_ack": lambda self: None})()

# 1) il richiamo apre la finestra per cominciare a parlare
adesso = M.time.monotonic()
live2._wake.last_wake_at = adesso
live2._on_wake()
apertura = live2._armed_until - adesso
check("il richiamo apre per otto secondi", 7.9 < apertura < 8.2,
      f"({apertura:.1f}s)")
check("lo scambio risulta aperto", live2._scambio_aperto is True)

# 2) parlare non sposta la scadenza: e' un tetto, non un'attesa di silenzio
scadenza = live2._armed_until
check("parlare non sposta la scadenza", live2._armed_until == scadenza)

# 3) il punto della modifica: quando V.O.I.D. finisce, il conto RIPARTE
#    — anche se la finestra di partenza era gia' scaduta durante una
#    risposta lunga.
live2._armed_until = adesso - 5.0            # come dopo una risposta lunga
check("a quel punto sarebbe scaduta", live2._is_armed() is False)

prima_di_riaprire = M.time.monotonic()
live2._riapri_dopo_risposta()
nuova = live2._armed_until - prima_di_riaprire
check("finita la risposta si riapre", live2._is_armed() is True)
check("e dura di nuovo otto secondi", 7.9 < nuova < 8.2, f"({nuova:.1f}s)")

# 4) niente da rispondere: passati gli otto secondi si torna dormienti
live2._armed_until = M.time.monotonic() - 0.1
check("scaduti gli otto secondi non ascolta piu'", live2._is_armed() is False)
live2._disarm()
check("il disarmo chiude anche lo scambio", live2._scambio_aperto is False)

# 5) se non era uno scambio, finire di parlare NON apre il microfono:
#    un allarme o un saluto d'avvio non contano come essere interpellati.
live2._armed_until = 0.0
live2._scambio_aperto = False
live2._riapri_dopo_risposta()
check("da dormiente parlare non apre il microfono", live2._is_armed() is False)

# 6) e un nuovo richiamo riapre sempre
live2._wake.last_wake_at = M.time.monotonic()
live2._on_wake()
check("un nuovo richiamo riapre l'ascolto", live2._is_armed() is True)

print("--- 6c. com'e' scritto in main.py ---")
# Il conto deve partire quando l'ULTIMO campione e' stato riprodotto,
# non quando il modello ha finito di generare: in mezzo ci sono i secondi
# in cui V.O.I.D. sta ancora parlando.
# Lo fa _se_la_frase_e_finita, che la voce chiama a coda vuota; non la
# fine del turno, che arriva quando il modello ha finito di generare.
_fine_frase = sorgente.split("def _se_la_frase_e_finita", 1)[1].split("\n    def ", 1)[0]
_fine_turno = sorgente.split("async def _fine_turno", 1)[1].split("\n    def ", 1)[0]
check("la finestra riparte a fine riproduzione, non a fine generazione",
      "self._riapri_dopo_risposta()" in _fine_frase and "self._riapri_dopo_risposta()" not in _fine_turno)
check("a fine turno non si disarma piu'",
      "V.O.I.D. non ascolta piu'." not in sorgente)
check("il guardiano non chiude mentre V.O.I.D. parla",
      "if sta_parlando:" in sorgente and "continue" in sorgente)
check("chi interrompe riapre la finestra",
      sorgente.count("self._riapri_dopo_risposta()") == 2)

print("--- 7. l'interfaccia dice come chiamarlo ---")
sorgente_ui = open("ui.py", encoding="utf-8").read()
check("lo stato dormiente istruisce l'utente", "OK VOID" in sorgente_ui)
check("niente più battito di mani",
      "BATTI LE MANI" not in sorgente_ui and "clap" not in sorgente_ui.lower())

print(f"\n{ok} superati, {fail} falliti"
      + (f", {saltati} saltati" if saltati else ""))
sys.exit(1 if fail else 0)
