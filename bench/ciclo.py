"""
bench/ciclo.py
---------------
Le prove mirate sul ciclo asyncio: niente rete, niente quota, niente audio.

Ogni prova gira in un processo nuovo (gli import pigri si pagano una volta
per processo: in uno solo, la seconda prova troverebbe tutto gia' caricato).

  diagnostica   get_detailed_diagnostics: quanto tiene fermo il ciclo
  matematica    il primo calcolo (sympy si importa al primo uso)
  pool_saturo   la voce mentre tutti i thread degli strumenti sono occupati:
                quanto tarda il primo blocco e quanto e' lungo il buco
                piu' lungo fra due blocchi
  segnali       quanti cambi di stato arrivano all'HUD in 4 s di voce
  interruzione  su quale thread gira interrompi_voce() quando lo chiama Qt
  vosk          RAM e tempo del richiamo su 10 minuti di fruscio (al
                massimo della velocita': ~20 s)
  vosk_richiami gli stessi 10 minuti con un "ok void" ogni 13,3 s, passato per
                il guadagno automatico come in main.py: quanti ne sente
  riconnessione il buco fra una connessione chiusa e la successiva aperta
                (sessione Gemini finta che chiude dopo due turni)
  tool_appeso   un tool (system_status) che ci mette 90 s: dopo quanto
                V.O.I.D. risponde comunque a Gemini

Uso:
    .venv\\Scripts\\python.exe bench\\ciclo.py                tutte
    .venv\\Scripts\\python.exe bench\\ciclo.py matematica     solo alcune
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from typing import Any

from _comune import RADICE, RitardoLoop, stampa_tabella, salva

PROVE = ("diagnostica", "matematica", "pool_saturo", "segnali", "interruzione", "vosk", "vosk_richiami",
         "riconnessione", "tool_appeso")
adesso = time.perf_counter


def _prepara() -> tuple[Any, Any, Any]:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.chdir(RADICE)
    sys.path.insert(0, str(RADICE / "bench"))
    import conversazione as C

    import main as M
    M.sd.RawOutputStream = C.UscitaFinta()  # type: ignore[assignment]
    M.sd.InputStream = C.MicFinto()  # type: ignore[assignment]
    ui = M.VoidUI("face.png")
    return M, C, ui


async def _con_ritardo(coro: Any) -> tuple[Any, float, float]:
    """Esegue coro misurando il ritardo massimo del ciclo intanto."""
    lag = RitardoLoop()
    sonda = asyncio.create_task(lag.gira())
    await asyncio.sleep(0.3)
    lag.ritardi_ms.clear()
    t0 = adesso()
    r = await coro
    durata = (adesso() - t0) * 1000
    await asyncio.sleep(0.2)
    sonda.cancel()
    return r, durata, max(lag.ritardi_ms, default=0.0)


def prova(nome: str) -> dict[str, Any]:
    M, C, ui = _prepara()
    from google.genai import types

    # L'aggancio va messo prima di costruire VoidLive: __init__ consegna a
    # Qt il metodo legato, e un aggancio successivo non lo vedrebbe.
    chi: list[str] = []
    if nome == "interruzione":
        originale = M.VoidLive.interrompi_voce

        def interrompi_voce(self):  # type: ignore[no-untyped-def]
            chi.append(threading.current_thread().name)
            return originale(self)
        M.VoidLive.interrompi_voce = interrompi_voce
    void = M.VoidLive(ui)

    if nome in ("diagnostica", "matematica"):
        fc = (types.FunctionCall(id="a", name="get_detailed_diagnostics", args={}) if nome == "diagnostica"
              else types.FunctionCall(id="a", name="matematica", args={"action": "calcola", "expression": "12*7"}))

        async def giro() -> dict[str, Any]:
            void._loop = asyncio.get_running_loop()
            _, ms, lag = await _con_ritardo(void._tool_in_corsia(fc))
            return {"tool_ms": round(ms), "ciclo_fermo_max_ms": round(lag, 1)}
        return asyncio.run(giro())

    if nome in ("pool_saturo", "segnali"):
        emessi: list[str] = []
        ui._win._state_sig.connect(lambda s: emessi.append(s))

        async def giro() -> dict[str, Any]:
            void._loop = asyncio.get_running_loop()
            void._turno_finito = asyncio.Event()
            suona = asyncio.create_task(void._play_audio())
            await asyncio.sleep(0.3)
            if nome == "pool_saturo":
                loop = asyncio.get_running_loop()
                quanti = min(32, (os.cpu_count() or 1) + 4) + 4
                for _ in range(quanti):
                    loop.run_in_executor(None, time.sleep, 6)
            emessi.clear()
            t0 = adesso()
            for _ in range(80):                        # 4 s di voce in blocchi da 50 ms
                void.coda_voce.put_nowait(b"\x00\x10" * 1200)
            void._turno_finito.set()
            await asyncio.sleep(8)
            suona.cancel()
            scritti = [t for t, _ in C.REG.dopo(t0, "write")]
            buchi = [(b - a) * 1000 for a, b in zip(scritti, scritti[1:], strict=False)]
            return {
                "blocchi_suonati": len(scritti),
                "primo_blocco_ms": round((scritti[0] - t0) * 1000, 1) if scritti else None,
                "buco_max_ms": round(max(buchi, default=0.0), 1),
                "cambi_di_stato_all_hud": len(emessi),
            }
        return asyncio.run(giro())

    if nome == "interruzione":
        async def giro() -> dict[str, Any]:
            void._loop = asyncio.get_running_loop()
            qt = threading.Thread(target=lambda: ui._win.on_interrupt(), name="thread-di-Qt")
            qt.start()
            qt.join()
            await asyncio.sleep(0.2)
            return {"interrupt_eseguita_su": chi[:1], "ciclo_asyncio_su": threading.current_thread().name}
        return asyncio.run(giro())

    if nome == "vosk":
        import numpy as np
        import psutil

        from core.wake_word import WakeWordDetector
        rng = np.random.default_rng(0)
        w = WakeWordDetector(16000)
        proc = psutil.Process()
        r0 = proc.memory_info().rss
        t0 = adesso()
        blocchi = int(10 * 60 * 16000 / 512)
        orologio = time.monotonic()
        for i in range(blocchi):
            w.feed(rng.normal(0, 120, 512).astype(np.int16).tobytes(), now=orologio + i * 0.032)
        return {"minuti_audio": 10, "secondi_per_elaborarli": round(adesso() - t0, 1),
                "rss_cresciuta_mb": round((proc.memory_info().rss - r0) / 2**20, 1)}

    if nome == "vosk_richiami":
        import numpy as np

        from core.mic_preprocess import AutoGain
        from core.wake_word import WakeWordDetector
        v = C.voce("ok void")
        richiamo = (v / (np.abs(v).max() + 1e-9) * 0.3 * 32767).astype(np.int16)
        rng = np.random.default_rng(1)
        durata = 10 * 60 * 16000

        def stanza(n: int, rms: float) -> np.ndarray:
            # Rumore grave come quello di una stanza (ventole, traffico):
            # col fruscio bianco la voce sintetica diventa "okay buoy"
            # anche a -64 dB, e la prova non misurerebbe piu' niente.
            b = np.cumsum(rng.normal(0, 1, n))
            b -= np.convolve(b, np.ones(400) / 400, "same")
            return (b / (b.std() + 1e-9) * rms).astype(np.int16)

        esito: dict[str, Any] = {}
        for condizione, rms in (("rumore_basso", 30.0), ("rumore_forte", 120.0)):
            x = stanza(durata, rms)
            passo = int(13.3 * 16000)
            inizi = list(range(passo, durata - len(richiamo), passo))
            for i in inizi:
                x[i:i + len(richiamo)] = np.clip(x[i:i + len(richiamo)].astype(np.int32) + richiamo,
                                                -32768, 32767)
            w, g = WakeWordDetector(16000), AutoGain()
            sentiti = []
            orologio = time.monotonic()
            for k in range(0, durata - 512, 512):
                if w.feed(g.process(x[k:k + 512].tobytes()), now=orologio + k / 16000):
                    sentiti.append(k)
            # Sentito: una rilevazione entro 1,5 s dalla fine del richiamo.
            presi = sum(1 for i in inizi if any(i <= k <= i + len(richiamo) + 24000 for k in sentiti))
            esito[condizione] = f"{presi}/{len(inizi)} (rilevazioni {len(sentiti)})"
        return esito

    if nome == "riconnessione":
        import perdite as P
        P.TURNI_PER_CONNESSIONE = 2
        P.PERIODO_TURNO_S = 0.5
        aperte: list[float] = []
        chiuse: list[float] = []
        crea, chiudi = P.SessioneFinta.__init__, P.SessioneFinta.chiudi

        def _init(self):  # type: ignore[no-untyped-def]
            aperte.append(adesso())
            crea(self)

        def _chiudi(self):  # type: ignore[no-untyped-def]
            chiuse.append(adesso())
            chiudi(self)
        P.SessioneFinta.__init__ = _init  # type: ignore[method-assign]
        P.SessioneFinta.chiudi = _chiudi  # type: ignore[method-assign]
        M.genai.Client = P.ClientFinto  # type: ignore[assignment,misc]

        async def giro() -> dict[str, Any]:
            corsa = asyncio.create_task(void.run())
            await asyncio.sleep(20)
            corsa.cancel()
            buchi = [round((a - c) * 1000) for c, a in zip(chiuse, aperte[1:], strict=False)]
            return {"connessioni": len(aperte), "ms_fra_chiusura_e_nuova_sessione": buchi}
        return asyncio.run(giro())

    if nome == "tool_appeso":
        def _appeso():  # type: ignore[no-untyped-def]
            time.sleep(90)
            return {}
        M.get_system_status = _appeso  # type: ignore[assignment]
        fc = types.FunctionCall(id="a", name="system_status", args={})

        async def giro() -> dict[str, Any]:
            void._loop = asyncio.get_running_loop()
            t0 = adesso()
            r = await void._tool_in_corsia(fc)
            return {"secondi_prima_della_risposta": round(adesso() - t0, 1),
                    "risposta": str((r.response or {}).get("result", ""))[:90]}
        return asyncio.run(giro())

    raise SystemExit(f"prova sconosciuta: {nome}")


def main() -> int:
    if "--figlio" in sys.argv:
        from _comune import CopieDatiPersonali
        nome = sys.argv[sys.argv.index("--figlio") + 1]
        with CopieDatiPersonali():
            r = prova(nome)
        print("ESITO " + json.dumps(r, ensure_ascii=False), flush=True)
        os._exit(0)

    scelte = [a for a in sys.argv[1:] if not a.startswith("-")] or list(PROVE)
    risultati: dict[str, Any] = {}
    for nome in scelte:
        r = subprocess.run([sys.executable, __file__, "--figlio", nome], cwd=RADICE,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        riga = next((x for x in r.stdout.splitlines() if x.startswith("ESITO ")), "")
        risultati[nome] = json.loads(riga[6:]) if riga else {"errore": (r.stdout + r.stderr)[-800:]}
        print(f"  {nome:<14} {risultati[nome]}", flush=True)
    percorso = salva("ciclo", risultati)
    stampa_tabella("Prove sul ciclo", [(k, v) for k, v in risultati.items()])
    print(f"\nRisultati: {percorso}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
