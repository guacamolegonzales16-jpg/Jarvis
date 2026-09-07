"""
test_voice_elevenlabs.py
-------------------------
Verifica la catena vocale esterna senza chiamare ElevenLabs davvero:
la risposta HTTP è simulata, ma il PCM che ne esce attraversa lo stesso
percorso reale (coda audio → player → inviluppo per la mesh).

Uso:
    python test_voice_elevenlabs.py
"""

from __future__ import annotations

import asyncio
import sys
from typing import Any

import numpy as np

import main as M
from core.elevenlabs_stream import (
    OUTPUT_FORMAT,
    ElevenLabsUnavailable,
    ElevenLabsVoice,
    split_sentences,
)

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


class _FakeUI:
    muted = False

    def set_state(self, _s): pass

    def write_log(self, _t): pass


def _pcm(seconds: float = 0.5) -> bytes:
    """Mezzo secondo di tono a 24 kHz, come lo manderebbe ElevenLabs."""
    n = int(24000 * seconds)
    t = np.arange(n) / 24000
    return (np.sin(2 * np.pi * 140 * t) * 0.3 * 32767).astype(np.int16).tobytes()


async def main() -> int:
    print("--- 1. divisione in frasi ---")
    frasi, resto = split_sentences("Buonasera. Il sistema è pronto. Sto ancora")
    check("estrae le frasi complete", frasi == ["Buonasera.", "Il sistema è pronto."],
          str(frasi))
    check("tiene da parte l'incompleta", resto.strip() == "Sto ancora", repr(resto))

    frasi, resto = split_sentences("La CPU è al 3.5 per cento adesso.")
    check("il punto nei numeri non spezza", frasi == ["La CPU è al 3.5 per cento adesso."],
          str(frasi))

    frasi, resto = split_sentences("Ok. Va bene.")
    check("le frasi cortissime si uniscono alla successiva",
          frasi == ["Ok. Va bene."], str(frasi))

    frasi, resto = split_sentences("Buonasera.")
    check("un saluto breve parte comunque subito", frasi == ["Buonasera."], str(frasi))

    print("--- 2. il motore senza chiave non parte ---")
    muto = ElevenLabsVoice("", "voice123")
    check("configured=False senza chiave", muto.configured is False)
    try:
        async for _ in muto.stream_pcm("prova"):
            pass
        check("solleva ElevenLabsUnavailable", False)
    except ElevenLabsUnavailable:
        check("solleva ElevenLabsUnavailable", True)

    print("--- 3. formato richiesto ---")
    check("chiede PCM a 24 kHz", OUTPUT_FORMAT == "pcm_24000", f"({OUTPUT_FORMAT})")
    check("coincide col player di main.py", M.RECEIVE_SAMPLE_RATE == 24000)

    print("--- 4. streaming: blocchi allineati ai campioni ---")
    voce: Any = ElevenLabsVoice("chiave-finta", "voce-finta")
    audio = _pcm(0.5)

    class _FakeResp:
        status_code = 200

        async def aiter_bytes(self):
            # Blocchi irregolari, come una rete vera: 1000 byte per volta,
            # cioè disallineati rispetto ai 2400 attesi a valle.
            for i in range(0, len(audio), 1000):
                yield audio[i:i + 1000]

        async def __aenter__(self): return self

        async def __aexit__(self, *a): return False

    class _FakeClient:
        is_closed = False

        def stream(self, *a, **k): return _FakeResp()

        async def aclose(self): pass

    voce._client = _FakeClient()

    pezzi = [p async for p in voce.stream_pcm("Una frase qualsiasi.")]
    check("ha prodotto audio", len(pezzi) > 0, f"({len(pezzi)} blocchi)")
    check("nessun campione spezzato a metà", all(len(p) % 2 == 0 for p in pezzi))
    check("i byte tornano tutti", sum(len(p) for p in pezzi) == len(audio),
          f"({sum(len(p) for p in pezzi)} di {len(audio)})")
    check("blocchi da 50 ms tranne l'ultimo",
          all(len(p) == 2400 for p in pezzi[:-1]), f"({[len(p) for p in pezzi[:3]]}...)")

    print("--- 5. errore HTTP gestito ---")
    class _ErrResp(_FakeResp):
        status_code = 401

        async def aread(self): return b'{"detail":"invalid api key"}'

    class _ErrClient(_FakeClient):
        def stream(self, *a, **k): return _ErrResp()

    voce._client = _ErrClient()
    try:
        async for _ in voce.stream_pcm("prova"):
            pass
        check("401 diventa ElevenLabsUnavailable", False)
    except ElevenLabsUnavailable as e:
        check("401 diventa ElevenLabsUnavailable", "401" in str(e), str(e)[:60])

    print("--- 6. la pipeline dentro JarvisLive ---")
    live: Any = M.JarvisLive.__new__(M.JarvisLive)
    live.ui = _FakeUI()
    live._interrupted = False
    live._turn_done_event = None
    live._text_buffer = ""
    live._tts_queue = asyncio.Queue()
    live.audio_in_queue = asyncio.Queue()
    live._voice = voce
    live._use_external_voice = True

    live._feed_external_voice("Buonasera. Tutto in ordine. Resto in")
    check("le frasi complete vanno in coda", live._tts_queue.qsize() == 2,
          f"({live._tts_queue.qsize()})")
    check("il resto aspetta", live._text_buffer.strip() == "Resto in",
          repr(live._text_buffer))
    live._flush_external_voice()
    check("il flush manda anche il resto", live._tts_queue.qsize() == 3)
    check("il buffer si svuota", live._text_buffer == "")

    print("--- 7. l'interruzione ferma tutto ---")
    live.interrupt()
    check("coda di sintesi svuotata", live._tts_queue.qsize() == 0)
    check("buffer di testo svuotato", live._text_buffer == "")
    check("coda audio svuotata", live.audio_in_queue.qsize() == 0)

    live._interrupted = False
    live._feed_external_voice("Questa non deve passare.")
    check("dopo il reset accetta di nuovo testo", live._tts_queue.qsize() == 1)
    live._interrupted = True
    live._feed_external_voice("Questa invece no.")
    check("mentre è interrotto ignora il testo", live._tts_queue.qsize() == 1)

    print("--- 8. il worker riempie la coda audio ---")
    live._interrupted = False
    live._tts_queue = asyncio.Queue()
    live.audio_in_queue = asyncio.Queue()
    voce._client = _FakeClient()
    live._tts_queue.put_nowait("Una frase da sintetizzare.")
    task = asyncio.create_task(live._run_external_voice())
    await asyncio.sleep(0.4)
    task.cancel()
    prodotti = live.audio_in_queue.qsize()
    check("il PCM è finito nella coda del player", prodotti > 0, f"({prodotti} blocchi)")

    print("--- 9. la mesh riceve l'inviluppo di questa voce ---")
    catturati: list[float] = []
    live.ui = type("U", (), {"muted": False,
                             "push_voice_envelope": lambda self, lv: catturati.extend(lv),
                             "silence_voice": lambda self: None,
                             "set_state": lambda self, s: None,
                             "write_log": lambda self, t: None})()
    live._send_voice_envelope(live.audio_in_queue.get_nowait())
    check("l'inviluppo si calcola sul PCM di ElevenLabs", len(catturati) > 0,
          f"({len(catturati)} campioni)")
    check("valori nell'intervallo giusto",
          all(0.0 <= v <= 1.0 for v in catturati), f"(max {max(catturati):.3f})")

    print("--- 10. senza chiave si torna alla voce Google ---")
    live2: Any = M.JarvisLive.__new__(M.JarvisLive)
    live2._voice = ElevenLabsVoice("", M.ELEVENLABS_VOICE_ID)
    live2._use_external_voice = live2._voice.configured
    check("use_external_voice=False senza chiave", live2._use_external_voice is False)

    live2._memory_bridge = M.MemoryMCPBridge()
    cfg = M.JarvisLive._build_config(live2)
    check("il config torna in modalità AUDIO",
          cfg.response_modalities == [M.types.Modality.AUDIO])
    sc: Any = cfg.speech_config
    check("con la voce Google", sc.voice_config.prebuilt_voice_config.voice_name == M.VOICE_NAME,
          f"({M.VOICE_NAME})")

    print("--- 11. con la chiave passa a TEXT ---")
    live3: Any = M.JarvisLive.__new__(M.JarvisLive)
    live3._voice = ElevenLabsVoice("chiave-finta", M.ELEVENLABS_VOICE_ID)
    live3._use_external_voice = True
    live3._memory_bridge = M.MemoryMCPBridge()
    cfg3 = M.JarvisLive._build_config(live3)
    check("il config passa a TEXT",
          cfg3.response_modalities == [M.types.Modality.TEXT])
    check("nessuna voce Google impostata", cfg3.speech_config is None)
    check("il voice_id è quello scelto",
          M.ELEVENLABS_VOICE_ID == "iZ2VMzuXOaJUrGnt4pbr", M.ELEVENLABS_VOICE_ID)

    await voce.aclose()
    print(f"\n{ok} superati, {fail} falliti")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
