"""
tests/verifica_live_memoria.py
-------------------------------
I tool di memoria davanti al Gemini Live vero: costruisce il config di
V.O.I.D. (tool nativi + memoria, stesso prompt) e apre una sessione Live.

  1. Connessione a vuoto, senza audio, per qualche secondo: il server deve
     accettare il config — nessuna chiusura 1007/1008, nessun errore di
     schema sulle dichiarazioni.
  2. Un messaggio di testo chiede a Gemini di cercare un ricordo di prova
     con memory_search: la tool_call passa dal bridge, la risposta torna con
     send_tool_response, e Gemini chiude il turno senza far cadere niente.

    venv\\Scripts\\python.exe tests\\verifica_live_memoria.py

Usa la chiave Gemini di .env e costa una connessione Live di pochi secondi:
per questo non si chiama test_* e run_tests.py non la lancia da solo. Il
ricordo di prova sta in "smoke_test" e si cancella alla fine. I tool
nativi, se Gemini ne chiedesse uno, NON si eseguono: ricevono una risposta
finta.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE))

# I ricordi in una cartella usa e getta, prima di importare il bridge (il
# server MCP apre get_shared_db()). Nel database vero il ricordo di prova
# finiva anche nella nota del vault Obsidian, che e' sincronizzata sul
# server e sul PC di un'altra persona: una verifica non deve spedire
# ricordi finti a nessuno.
import tempfile  # noqa: E402

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(Path(tempfile.mkdtemp(prefix="void-verifica-memoria-")) / "memoria.db")

from google import genai  # noqa: E402
from google.genai import types  # noqa: E402

import main as M  # noqa: E402
import memory_bridge as B  # noqa: E402
from core.console import assicura_utf8  # noqa: E402

assicura_utf8()

A_VUOTO_S = 6.0
TURNO_S = 45.0
CATEGORIA = "smoke_test"
CHIAVE = "verifica_live_memoria"
VALORE = "la parola d'ordine della verifica e' zebra arancione"


class _UIFinta:
    muted = False

    def set_state(self, _stato: str) -> None:
        pass

    def write_log(self, _riga: str) -> None:
        pass


async def main() -> int:
    ponte = B.MemoryMCPBridge()
    print("--- bridge ---")
    if not await ponte.start():
        print("FAIL il bridge non parte:", ponte.last_error)
        return 1
    for _ in range(500):
        if ponte._vita is not None and (ponte._vita.client is not None or ponte._vita.guasto):
            break
        await asyncio.sleep(0.02)
    r = await ponte.call("memory_set", {"key": CHIAVE, "value": VALORE, "category": CATEGORIA})
    if "result" not in r:
        print("FAIL ricordo di prova non salvato:", r)
        return 1

    live: Any = M.VoidLive.__new__(M.VoidLive)
    live.ui = _UIFinta()
    live._memory_bridge = ponte
    live._vocab_cache = ""            # niente Spotify: qui conta solo il config
    live._handle_ripresa = None
    config = M.VoidLive._configurazione_live(live)
    nomi = {d.name for t in (config.tools or []) for d in (getattr(t, "function_declarations", None) or [])}
    memoria = sorted(n for n in nomi if n and n.startswith("memory_"))
    print(f"config: {len(nomi)} tool, di memoria {memoria}")
    if len(memoria) != 4:
        print("FAIL i tool di memoria non sono nel config")
        return 1
    # Solo per leggere la risposta di Gemini: le dichiarazioni sono quelle vere.
    config.output_audio_transcription = types.AudioTranscriptionConfig()

    esito = 0
    try:
        client = genai.Client(api_key=M.chiave_gemini())
        async with client.aio.live.connect(model=M.LIVE_MODEL, config=config) as sessione:
            print(f"--- 1. connessa a {M.LIVE_MODEL}, {A_VUOTO_S:.0f} s senza audio ---")

            async def ascolta_a_vuoto() -> list[str]:
                visti: list[str] = []
                async for msg in sessione.receive():
                    visti.append(type(msg).__name__)
                return visti

            try:
                visti = await asyncio.wait_for(ascolta_a_vuoto(), timeout=A_VUOTO_S)
                print(f"  (il ricevitore e' finito da solo dopo {visti})")
            except TimeoutError:
                pass
            print(f"  OK   nessuna chiusura in {A_VUOTO_S:.0f} s: il server ha accettato config e schemi")

            print("--- 2. giro completo con memory_search ---")
            await sessione.send_realtime_input(text=(
                "Verifica tecnica. Chiama memory_search con query 'zebra arancione' e poi dimmi "
                "in una frase breve qual e' la parola d'ordine della verifica."
            ))
            chiamate: list[str] = []
            risposte: list[dict] = []
            parlato: list[str] = []
            audio = 0
            # Voce arrivata dopo la risposta del bridge: gemini-3.8-live chiude
            # il turno subito dopo la tool_call e risponde in un turno nuovo,
            # quindi il turn_complete che conta e' quello dopo questa voce.
            audio_dopo = 0

            async def giro() -> None:
                nonlocal audio, audio_dopo
                # receive() finisce a ogni fine turno: si ricomincia finche'
                # non si chiude un turno dopo la ricerca in memoria.
                while True:
                    async for msg in sessione.receive():
                        if msg.tool_call:
                            out = []
                            for fc in msg.tool_call.function_calls or []:
                                chiamate.append(str(fc.name))
                                if ponte.handles(str(fc.name)):
                                    risposta = await ponte.call(str(fc.name), dict(fc.args or {}))
                                    risposte.append(risposta)
                                else:
                                    risposta = {"result": "Non disponibile in questa verifica."}
                                out.append(types.FunctionResponse(id=fc.id, name=fc.name, response=risposta))
                            await sessione.send_tool_response(function_responses=out)
                        sc = msg.server_content
                        if sc is not None:
                            if sc.output_transcription and sc.output_transcription.text:
                                parlato.append(sc.output_transcription.text)
                            if sc.model_turn:
                                for parte in sc.model_turn.parts or []:
                                    if parte.inline_data and parte.inline_data.data:
                                        audio += len(parte.inline_data.data)
                                        if risposte:
                                            audio_dopo += len(parte.inline_data.data)
                            if sc.turn_complete and "memory_search" in chiamate and audio_dopo > 0:
                                return

            inizio = time.monotonic()
            try:
                await asyncio.wait_for(giro(), timeout=TURNO_S)
                finito = True
            except TimeoutError:
                finito = False
            print(f"  turno chiuso in {time.monotonic() - inizio:.1f} s" if finito
                  else f"  nessun turno chiuso dopo la ricerca entro {TURNO_S:.0f} s")

            frase = "".join(parlato).strip()
            print(f"  tool chiamati da Gemini: {chiamate}")
            print(f"  risposte del bridge: {[list(r) for r in risposte]}")
            print(f"  audio ricevuto: {audio} byte; trascrizione: {frase[:200]!r}")
            ok_giro = ("memory_search" in chiamate and any("result" in r and "zebra" in r["result"] for r in risposte)
                       and finito and audio > 0)
            print(f"  {'OK  ' if ok_giro else 'FAIL'} tool_call -> bridge -> send_tool_response -> risposta vocale")
            if not ok_giro:
                esito = 1
    except Exception as e:
        print(f"FAIL la sessione Live e' caduta o non si e' aperta: {type(e).__name__}: {e}")
        esito = 1
    finally:
        await ponte.call("memory_delete", {"key": CHIAVE, "category": CATEGORIA})
        await ponte.stop()

    print("\nOK - memoria collegata a Gemini Live" if esito == 0 else "\nQUALCOSA NON VA")
    return esito


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
