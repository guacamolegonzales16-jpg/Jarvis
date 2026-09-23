"""
bench_trascrizione.py
----------------------
Misura quanto bene Gemini capisce quello che gli si dice dopo "ok void".

Non e' un test da passare o fallire: e' il banco con cui si decide come
trattare l'audio che arriva a Gemini, invece di deciderlo a orecchio
dopo tre prove. Il fratello di bench_wake_word.py, che misura il
richiamo; questo misura quello che viene dopo.

Due prove, con voce italiana sintetizzata da Windows e sessioni Live
vere, una sessione per frase (in una sessione sola, basta una frase che
non chiude il turno perche' tutte le trascrizioni dopo slittino di uno —
e' successo, e i numeri sembravano un disastro che non c'era):

--richiamo      "ok void" seguito dal comando, passato per la stessa
                catena di main.py: guadagno, pre-rullo, riconoscitore
                del richiamo, e il taglio con cui si decide da dove
                l'audio va a Gemini. Si confrontano il taglio vecchio e
                quello nuovo, e si controlla anche "ok void" da solo:
                un pezzetto di "void" non deve bastare a farlo rispondere.

--configurazioni  la configurazione della trascrizione: vuota, oppure
                con le lingue dichiarate e un vocabolario di nomi.

Due numeri:
  - parole sbagliate (WER) sul comando;
  - prima parola: se il comando arriva intero dall'inizio. "metti una
    canzone" che diventa "una canzone" e' una parola sola sbagliata, ma
    e' il verbo, cioe' il comando.

La voce sintetica e' piu' pulita di una vera: i numeri assoluti sono
ottimisti, il confronto fra le varianti no.

Uso:
    python bench_trascrizione.py [--richiamo] [--configurazioni] [--dettagli]
    (senza scelte le fa tutte e due)
"""

from __future__ import annotations

import asyncio
import re
import sys
import tempfile
import unicodedata
from pathlib import Path

import numpy as np
from google import genai
from google.genai import types

from bench_wake_word import SR, _leggi, _sintetizza
from config import get_config
from core.console import assicura_utf8
from core.mic_preprocess import (
    ANTICIPO_RICHIAMO_S,
    ATTESA_DOPO_RICHIAMO_S,
    AutoGain,
    PreRoll,
    inizio_comando,
)
from core.wake_word import WakeWordDetector

assicura_utf8()

MODELLO = "gemini-3.8-live"       # quello di main.LIVE_MODEL
BLOCCO = 512                      # come CHUNK_SIZE in main.py

# Le strategie da confrontare per decidere da dove l'audio va a Gemini
# dopo il richiamo:
#   vecchio  da 150 ms dopo l'istante in cui il riconoscitore se ne accorge;
#   anticipo da ANTICIPO_RICHIAMO_S prima, sempre;
#   attuale  quella di main.py: anticipo, poi un momento d'attesa, e se in
#            testa c'e' una pausa si parte da dopo (inizio_comando).
STRATEGIE = ("vecchio", "anticipo", "attuale")

# Frasi da comando vero, con i nomi che contengono.
FRASI: list[tuple[str, list[str]]] = [
    ("apri Spotify e metti una canzone dei Maneskin", ["Spotify", "Maneskin"]),
    ("manda un messaggio su WhatsApp a Simone", ["WhatsApp", "Simone"]),
    ("cerca su YouTube un video di Fedez", ["YouTube", "Fedez"]),
    ("apri Discord e poi Visual Studio Code", ["Discord", "Visual Studio Code"]),
    ("che tempo fa domani a Pontedera", ["Pontedera"]),
    ("ricordami di chiamare Alberto alle nove e mezza", ["Alberto"]),
    ("metti in pausa TikTok", ["TikTok"]),
    ("quanta memoria sta usando Chrome", ["Chrome"]),
]

# Il vocabolario della prova: i nomi delle frasi affogati in molti altri.
# Con i soli nomi giusti premierebbe un vocabolario che fa la spia.
DISTRATTORI = [
    "Sfera Ebbasta", "Lazza", "Geolier", "Ultimo", "Anna Pepe", "Tedua",
    "Marracash", "Blanco", "Mahmood", "Elodie", "Annalisa", "Salmo",
    "Firenze", "Pisa", "Livorno", "Lucca", "Cascina", "Empoli",
    "Telegram", "Instagram", "Steam", "Notepad", "Excel", "Outlook",
    "Marco", "Giulia", "Francesco", "Chiara", "Lorenzo", "Sofia",
]
VOCABOLARIO = sorted({n for _, nomi in FRASI for n in nomi} | set(DISTRATTORI))

CONFIGURAZIONI: dict[str, types.AudioTranscriptionConfig] = {
    "attuale (vuota)": types.AudioTranscriptionConfig(),
    "lingue + vocabolario": types.AudioTranscriptionConfig(
        language_codes=["it-IT", "en-US"], custom_vocabulary=VOCABOLARIO),
}

_rng = np.random.default_rng(23)


def _rumore(x: np.ndarray) -> np.ndarray:
    """Microfono lontano in una stanza rumorosa: il rumore c'e' sempre,
    anche nel silenzio prima e dopo la frase. Metterlo solo sopra la voce
    rende il fondo della stanza zero, e nessuna stima del fondo si puo'
    provare cosi'."""
    return x * 0.18 + _rng.normal(0, 0.006, len(x))


def _parole(testo: str) -> list[str]:
    t = unicodedata.normalize("NFKD", testo.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", t)


def _wer(giusto: str, sentito: str) -> tuple[int, int]:
    """Distanza di modifica fra le parole: (errori, parole giuste)."""
    a, b = _parole(giusto), _parole(sentito)
    d = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        prec, d[0] = d[0], i
        for j in range(1, len(b) + 1):
            prec, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1,
                                   prec + (a[i - 1] != b[j - 1]))
    return d[len(b)], len(a)


def _senza_richiamo(sentito: str) -> list[str]:
    """Le parole sentite, tolto un eventuale "void" (o sosia) in testa."""
    p = _parole(sentito)
    while p and p[0] in ("ok", "okay", "okei", "void", "oid", "voi", "boyd", "voyd"):
        p = p[1:]
    return p


def _pcm(x: np.ndarray) -> bytes:
    return (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()


async def _trascrivi(client: genai.Client, trascr: types.AudioTranscriptionConfig,
                     blocchi: list[bytes], attesa_s: float = 8.0) -> str:
    """Una sessione, un pezzo d'audio: quello che Gemini ha sentito."""
    config = types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        # Deve rispondere il meno possibile: interessa solo cosa ha
        # sentito, e ogni parola detta e' quota spesa per niente.
        system_instruction="Rispondi sempre e soltanto con la parola: ok.",
        input_audio_transcription=trascr,
    )
    pezzi: list[str] = []
    fatto = asyncio.Event()
    async with client.aio.live.connect(model=MODELLO, config=config) as s:
        async def ricevi() -> None:
            async for r in s.receive():
                sc = r.server_content
                if sc is None:
                    continue
                if sc.input_transcription and sc.input_transcription.text:
                    pezzi.append(sc.input_transcription.text)
                if sc.turn_complete:
                    fatto.set()
                    return

        ricevitore = asyncio.create_task(ricevi())
        for b in blocchi:
            await s.send_realtime_input(
                audio=types.Blob(data=b, mime_type=f"audio/pcm;rate={SR}"))
            # Al doppio del tempo reale: abbastanza vicino al vero perche'
            # il rilevatore di voce si comporti come con un microfono.
            await asyncio.sleep(BLOCCO / SR / 2)
        # Silenzio vero dopo la frase, come quando si smette di parlare.
        muto = bytes(BLOCCO * 2)
        for _ in range(int(1.5 * SR / BLOCCO)):
            await s.send_realtime_input(
                audio=types.Blob(data=muto, mime_type=f"audio/pcm;rate={SR}"))
            await asyncio.sleep(BLOCCO / SR / 2)
        try:
            await asyncio.wait_for(fatto.wait(), timeout=attesa_s)
        except asyncio.TimeoutError:
            pass
        ricevitore.cancel()
    return " ".join("".join(pezzi).split())


def catena_richiamo(x: np.ndarray, strategia: str) -> list[bytes] | None:
    """Quello che main.py manderebbe a Gemini, con quella strategia.

    Stessi passi del callback del microfono: guadagno su ogni blocco,
    pre-rullo, riconoscitore; al richiamo si decide da dove consegnare, e
    da li' ogni blocco va dritto. None se il richiamo non viene sentito.
    """
    pcm = _pcm(x)
    d = WakeWordDetector(SR)
    g = AutoGain()
    pre = PreRoll(SR, block_samples=BLOCCO)
    fuori: list[bytes] | None = None
    attesa_fino = 0.0
    for i in range(0, len(pcm), BLOCCO * 2):
        t = (i // 2 + BLOCCO) / SR           # quando arriva la fine del blocco
        udito = g.process(pcm[i:i + BLOCCO * 2])
        pre.push(udito, t)
        if fuori is not None:
            fuori.append(udito)
            continue
        if attesa_fino:
            if t < attesa_fino:
                continue
            blocchi = pre.drain_con_tempi(0.0)
            fuori = [b for _, b in blocchi[inizio_comando(blocchi, d.last_wake_at):]]
            continue
        if d.feed(udito, now=t):
            if strategia == "vecchio":
                fuori = pre.drain_since(d.last_wake_at + 0.15)
            elif strategia == "anticipo":
                fuori = pre.drain_since(d.last_wake_at - ANTICIPO_RICHIAMO_S)
            else:
                attesa_fino = d.last_wake_at + ATTESA_DOPO_RICHIAMO_S
    return fuori


async def prova_richiamo(client: genai.Client, cartella: Path, dettagli: bool) -> None:
    print("── dopo \"ok void\": da dove parte l'audio per Gemini ──\n")
    casi = []
    for n, (frase, _) in enumerate(FRASI):
        wav = cartella / f"richiamo{n}.wav"
        if not _sintetizza(f"ok void {frase}", 0, wav):
            print(f"sintesi fallita: {frase}")
            continue
        pulito = _leggi(wav)
        coda = np.zeros(int(SR * 0.4), dtype=np.float32)
        casi.append((frase, "vicino", np.concatenate([coda, pulito])))
        casi.append((frase, "lontano+rumore", _rumore(np.concatenate([coda, pulito]))))

    for nome in STRATEGIE:
        errori = parole = verbi = totale = 0
        for frase, cond, x in casi:
            blocchi = catena_richiamo(x, nome)
            if blocchi is None:
                if dettagli:
                    print(f"   (richiamo non riconosciuto) [{cond}] {frase}")
                continue
            sentito = await _trascrivi(client, CONFIGURAZIONI["attuale (vuota)"], blocchi)
            comando = " ".join(_senza_richiamo(sentito))
            e, t = _wer(frase, comando)
            errori += e
            parole += t
            prima_giusta = _parole(comando)[:1] == _parole(frase)[:1]
            verbi += prima_giusta
            totale += 1
            if dettagli:
                print(f"   {'  ' if prima_giusta else '✗ '}[{cond:14s}] {sentito!r}")
        print(f"{nome:20s} parole sbagliate {100 * errori / max(1, parole):5.1f}%   "
              f"prima parola giusta {verbi}/{totale}\n")

    # "ok void" da solo, e poi silenzio: con il taglio nuovo a Gemini
    # arriva un pezzetto di "void". Non deve bastare a far partire un turno.
    print("── \"ok void\" da solo ──")
    wav = cartella / "solo.wav"
    _sintetizza("ok void", 0, wav)
    solo = np.concatenate([np.zeros(int(SR * 0.4), dtype=np.float32), _leggi(wav),
                           np.zeros(int(SR * 1.2), dtype=np.float32)])
    for cond, x in (("vicino", solo), ("lontano+rumore", _rumore(solo))):
        for nome in STRATEGIE:
            blocchi = catena_richiamo(x, nome)
            if blocchi is None:
                print(f"[{cond:14s}] {nome:10s} richiamo non riconosciuto")
                continue
            sentito = await _trascrivi(client, CONFIGURAZIONI["attuale (vuota)"], blocchi)
            print(f"[{cond:14s}] {nome:10s} Gemini ha sentito: {sentito!r}")
    print()


async def prova_configurazioni(client: genai.Client, cartella: Path, dettagli: bool) -> None:
    print("── configurazione della trascrizione ──\n")
    casi = []
    for n, (frase, nomi) in enumerate(FRASI):
        wav = cartella / f"frase{n}.wav"
        if not _sintetizza(frase, 0, wav):
            continue
        pulito = _leggi(wav)
        for cond, x in (("vicino", pulito), ("lontano+rumore", _rumore(pulito))):
            y = _pcm(x)
            casi.append((frase, cond, nomi, [y[i:i + BLOCCO * 2] for i in range(0, len(y), BLOCCO * 2)]))

    for nome, trascr in CONFIGURAZIONI.items():
        errori = parole = nomi_ok = nomi_tot = 0
        for frase, cond, nomi, blocchi in casi:
            try:
                sentito = await _trascrivi(client, trascr, blocchi)
            except Exception as e:
                print(f"{nome:24s} RIFIUTATA: {type(e).__name__}: {str(e)[:160]}")
                break
            e, t = _wer(frase, sentito)
            errori += e
            parole += t
            ok = sum(" ".join(_parole(n)) in " ".join(_parole(sentito)) for n in nomi)
            nomi_ok += ok
            nomi_tot += len(nomi)
            if dettagli:
                print(f"   {'  ' if ok == len(nomi) else '✗ '}[{cond:14s}] {sentito!r}")
        print(f"{nome:24s} parole sbagliate {100 * errori / max(1, parole):5.1f}%   "
              f"nomi giusti {nomi_ok}/{nomi_tot}\n")


async def main() -> int:
    dettagli = "--dettagli" in sys.argv
    tutte = not ({"--richiamo", "--configurazioni"} & set(sys.argv))
    chiave = get_config().get("gemini_api_key")
    if not chiave:
        print("Manca gemini_api_key in config/api_keys.json")
        return 1
    cartella = Path(tempfile.gettempdir()) / "void_bench_trascrizione"
    cartella.mkdir(exist_ok=True)
    client = genai.Client(api_key=chiave)
    if tutte or "--richiamo" in sys.argv:
        await prova_richiamo(client, cartella, dettagli)
    if tutte or "--configurazioni" in sys.argv:
        await prova_configurazioni(client, cartella, dettagli)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
