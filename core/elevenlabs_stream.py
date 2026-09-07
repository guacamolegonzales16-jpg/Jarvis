"""
core/elevenlabs_stream.py
--------------------------
Sintesi vocale ElevenLabs in streaming, per la voce di V.O.I.D.

Perché non si riusa ElevenLabsTTSEngine di core/tts.py: quello fa una POST
e aspetta l'intero file MP3 prima di riprodurre una sola sillaba. In una
conversazione parlata significa secondi di silenzio a ogni risposta.
Qui invece si chiede PCM grezzo dall'endpoint /stream e lo si inoltra a
blocchi appena arriva, così V.O.I.D. comincia a parlare mentre ElevenLabs
sta ancora sintetizzando il resto della frase.

Il formato richiesto è pcm_24000: 16 bit, mono, 24 kHz — esattamente quello
che si aspetta il player audio di main.py (RECEIVE_SAMPLE_RATE = 24000),
quindi niente riconversione e niente decodifica MP3.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx

API_BASE = "https://api.elevenlabs.io/v1/text-to-speech"

# Flash 2.5: il modello a latenza più bassa che supporta l'italiano.
DEFAULT_MODEL = "eleven_flash_v2_5"

# 16 bit mono a 24 kHz, come il player di main.py.
OUTPUT_FORMAT = "pcm_24000"

# Impostazioni scelte per un timbro posato: stabilità medio-alta (meno
# oscillazioni espressive), stile a zero (niente enfasi teatrale) e
# velocità appena sotto l'unità, che è ciò che rende la voce "non di corsa".
DEFAULT_SETTINGS = {
    "stability": 0.55,
    "similarity_boost": 0.75,
    "style": 0.0,
    "use_speaker_boost": True,
    "speed": 0.95,
}


class ElevenLabsUnavailable(RuntimeError):
    """La sintesi non è utilizzabile: chiave mancante, quota finita, ecc."""


class ElevenLabsVoice:
    """Trasforma testo in PCM 24 kHz, un blocco alla volta."""

    def __init__(
        self,
        api_key: str,
        voice_id: str,
        model_id: str = DEFAULT_MODEL,
        settings: dict | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.voice_id = (voice_id or "").strip()
        self.model_id = model_id
        self.settings = dict(settings or DEFAULT_SETTINGS)
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.voice_id)

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    async def stream_pcm(self, text: str, chunk: int = 2400) -> AsyncIterator[bytes]:
        """Genera il PCM della frase, a blocchi da `chunk` byte.

        2400 byte = 50 ms a 24 kHz: la stessa granularità che main.py usa già
        per poter interrompere la riproduzione in fretta.
        """
        text = (text or "").strip()
        if not text:
            return
        if not self.configured:
            raise ElevenLabsUnavailable(
                "Chiave API o voice_id ElevenLabs mancanti."
            )

        client = await self._get_client()
        url = f"{API_BASE}/{self.voice_id}/stream"
        payload = {
            "text": text,
            "model_id": self.model_id,
            "voice_settings": self.settings,
        }
        headers = {"xi-api-key": self.api_key, "Content-Type": "application/json"}

        buffer = bytearray()
        async with client.stream(
            "POST",
            url,
            json=payload,
            headers=headers,
            params={"output_format": OUTPUT_FORMAT},
        ) as resp:
            if resp.status_code != 200:
                body = (await resp.aread())[:300].decode("utf-8", "replace")
                raise ElevenLabsUnavailable(
                    f"ElevenLabs ha risposto {resp.status_code}: {body}"
                )
            async for part in resp.aiter_bytes():
                buffer.extend(part)
                # Si emettono solo blocchi interi e allineati ai campioni:
                # mezzo campione manderebbe fuori fase tutto il resto.
                while len(buffer) >= chunk:
                    yield bytes(buffer[:chunk])
                    del buffer[:chunk]

        if buffer:
            if len(buffer) % 2:          # mai troncare un campione a metà
                buffer.append(0)
            yield bytes(buffer)


# Sotto questa lunghezza una frase non viene sintetizzata da sola ma unita
# alla successiva: ogni richiesta ha il suo costo di rete, e spezzare
# "Ok. Va bene." in due chiamate raddoppia l'attesa senza guadagno.
# Il valore è però basso apposta — un saluto come "Buonasera." deve partire
# subito, perché è la prima cosa che si sente e la latenza lì pesa il doppio.
MIN_SENTENCE = 8


def split_sentences(text: str, min_len: int = MIN_SENTENCE) -> tuple[list[str], str]:
    """Divide il testo in frasi complete e restituisce (frasi, resto).

    Serve a non aspettare la fine della risposta: appena c'è una frase
    intera la si manda a sintetizzare, mentre Gemini scrive ancora.
    Il resto (frase incompleta) torna al chiamante per il giro dopo.

    Una frase più corta di `min_len` non viene persa: resta accodata a
    quella dopo, e in ogni caso `_flush_external_voice` la recupera a fine
    turno.
    """
    frasi: list[str] = []
    inizio = 0
    for i, ch in enumerate(text):
        if ch in ".!?…\n":
            # Un punto dentro "3.5" o "ecc." non chiude una frase: si
            # richiede che segua uno spazio o la fine del testo.
            coda = text[i + 1 : i + 2]
            if coda and not coda.isspace():
                continue
            pezzo = text[inizio : i + 1].strip()
            if len(pezzo) >= min_len:
                frasi.append(pezzo)
                inizio = i + 1
    return frasi, text[inizio:]
