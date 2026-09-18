"""
bench/audio.py
---------------
Quanto ritardo aggiunge la scheda audio, misurato con il suono vero.

IL METODO
Si apre l'uscita e l'ingresso ESATTAMENTE come li apre main.py (stesse
frequenze, stesso blocco, stessa latenza chiesta), si suona un breve
fischio dalle casse e lo si ascolta col microfono. Il tempo fra la
chiamata a write() e il blocco del microfono in cui il fischio compare e'
la latenza di andata e ritorno vista dal programma: uscita + aria +
ingresso. E' quella che conta per V.O.I.D.: l'uscita ritarda la voce che
senti, l'ingresso ritarda la fine del tuo parlato vista da Gemini e
l'interruzione a voce.

Si ripete per ogni sistema audio di Windows (MME, DirectSound, WASAPI):
main.py oggi usa quello predefinito di PortAudio, cioe' MME.

LIMITI
- Serve che il microfono senta le casse (con le cuffie la misura fallisce
  e lo dice). Si sentiranno una ventina di fischi brevi.
- La latenza "riportata" da PortAudio si stampa accanto, ma su MME e'
  notoriamente imprecisa: il numero buono e' quello acustico.

Uso:
    .venv\\Scripts\\python.exe bench\\audio.py [--prove 5]
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Any

import numpy as np
import sounddevice as sd

from _comune import riassunto, salva, stampa_tabella

SR_IN, SR_OUT = 16000, 24000          # come SEND/RECEIVE_SAMPLE_RATE di main.py
BLOCCO = 512                          # come CHUNK_SIZE
LATENZA_USCITA = 0.05                 # come LATENZA_USCITA_S


def _fischio(sr: int) -> np.ndarray:
    """40 ms di sweep 1→4 kHz con finestra: facile da ritrovare, non fastidioso."""
    n = int(sr * 0.04)
    t = np.arange(n) / sr
    f = 1000 + 3000 * t / t[-1]
    x = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.hanning(n) * 0.35
    return (x * 32767).astype(np.int16)


def _dispositivo(api: str, uscita: bool) -> int | None:
    for h in sd.query_hostapis():
        if api.lower() in h["name"].lower():
            d = h["default_output_device" if uscita else "default_input_device"]
            return d if d >= 0 else None
    return None


def prova_api(api: str, prove: int) -> dict[str, Any]:
    ind_in, ind_out = _dispositivo(api, False), _dispositivo(api, True)
    if ind_in is None or ind_out is None:
        return {"errore": "dispositivi non trovati"}
    extra: dict[str, Any] = {}
    if "wasapi" in api.lower():
        # WASAPI condiviso lavora alla frequenza del mixer (48 kHz): senza
        # conversione automatica 16 e 24 kHz verrebbero rifiutati.
        extra = {"extra_settings": sd.WasapiSettings(auto_convert=True)}

    blocchi: list[tuple[float, np.ndarray]] = []
    lucchetto = threading.Lock()

    def cb(indata, frames, time_info, status):  # type: ignore[no-untyped-def]
        adesso = time.perf_counter()
        with lucchetto:
            blocchi.append((adesso, indata[:, 0].copy()))

    fischio = _fischio(SR_OUT)
    riferimento = _fischio(SR_IN).astype(np.float32)
    ritardi: list[float] = []
    try:
        ingresso = sd.InputStream(samplerate=SR_IN, channels=1, dtype="int16",
                                  blocksize=BLOCCO, latency="low", callback=cb,
                                  device=ind_in, **extra)
        uscita = sd.RawOutputStream(samplerate=SR_OUT, channels=1, dtype="int16",
                                    blocksize=BLOCCO, latency=LATENZA_USCITA,
                                    device=ind_out, **extra)
    except Exception as e:
        return {"errore": f"{type(e).__name__}: {e}"}

    riportata = {}
    with ingresso, uscita:
        # Con un canale solo latency e' un numero; pyright vede anche la
        # forma a coppia (ingresso, uscita) dei flussi duplex.
        riportata = {"ingresso_ms": round(float(ingresso.latency) * 1000, 1),  # type: ignore[arg-type]
                     "uscita_ms": round(float(uscita.latency) * 1000, 1)}  # type: ignore[arg-type]
        silenzio = np.zeros(int(SR_OUT * 0.3), dtype=np.int16)
        uscita.write(silenzio.tobytes())           # scalda la scheda
        time.sleep(0.5)
        for _ in range(prove):
            with lucchetto:
                blocchi.clear()
            time.sleep(0.25)
            # Il write parte da un buffer vuoto: si misura da quando il
            # programma consegna il suono, come fa _play_audio.
            t_write = time.perf_counter()
            uscita.write(fischio.tobytes())
            uscita.write(silenzio.tobytes())
            time.sleep(0.6)
            with lucchetto:
                copia = list(blocchi)
            dopo = [(t, b) for t, b in copia if t >= t_write]
            if not dopo:
                continue
            segnale = np.concatenate([b for _, b in dopo]).astype(np.float32)
            # Correlazione col fischio: il massimo e' dove comincia.
            corr = np.correlate(segnale, riferimento, mode="valid")
            k = int(np.argmax(np.abs(corr)))
            forza = float(np.abs(corr[k]) / (np.linalg.norm(riferimento) * (np.linalg.norm(segnale[k:k + len(riferimento)]) + 1e-9)))
            if forza < 0.35:
                continue                           # il microfono non l'ha sentito
            # In quale blocco e' finito l'inizio del fischio, e quando e'
            # stato consegnato al programma quel blocco.
            fine_blocco = (k // BLOCCO) + 1
            t_consegna = dopo[min(fine_blocco, len(dopo)) - 1][0]
            # Dal campione del fischio alla fine del suo blocco passano
            # (fine_blocco*BLOCCO - k) campioni che non sono latenza: si tolgono.
            attesa_nel_blocco = (fine_blocco * BLOCCO - k) / SR_IN
            ritardi.append((t_consegna - attesa_nel_blocco - t_write) * 1000)
            time.sleep(0.2)

    return {
        "riportata_portaudio": riportata,
        "andata_ritorno_ms": riassunto(ritardi, 1),
        "prove_riuscite": f"{len(ritardi)}/{prove}",
    }


def main() -> int:
    prove = 5
    if "--prove" in sys.argv:
        prove = int(sys.argv[sys.argv.index("--prove") + 1])

    predefinita = sd.query_hostapis(sd.query_devices(sd.default.device[1])["hostapi"])["name"]
    print(f"Sistema audio usato da main.py oggi: {predefinita} (quello predefinito)")
    risultati: dict[str, Any] = {"predefinita": predefinita}
    for api in ("MME", "DirectSound", "WASAPI"):
        print(f"  {api}...", flush=True)
        risultati[api] = prova_api(api, prove)
        time.sleep(0.5)

    percorso = salva("audio", risultati)
    righe = []
    for api in ("MME", "DirectSound", "WASAPI"):
        r = risultati[api]
        if "errore" in r:
            righe.append((api, r["errore"]))
            continue
        ar = r["andata_ritorno_ms"]
        righe.append((api, f"andata+ritorno mediana {ar.get('mediana', '—')} ms "
                           f"(min {ar.get('min', '—')}, max {ar.get('max', '—')}, {r['prove_riuscite']})"
                           f" · riportata in {r['riportata_portaudio'].get('ingresso_ms')} / "
                           f"out {r['riportata_portaudio'].get('uscita_ms')} ms"))
    stampa_tabella("Latenza acustica della scheda audio (impostazioni di main.py)", righe)
    print(f"\nRisultati: {percorso}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
