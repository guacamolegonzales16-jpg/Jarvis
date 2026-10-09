"""
tests/verifica_live_modelli.py
------------------------------
I modelli della catena della voce (`MODELLI_LIVE` in main.py), davanti al
Gemini Live vero: ognuno accetta la configurazione di V.O.I.D. com'e'
(prompt, strumenti, trascrizione in italiano, ripresa, compressione),
risponde a voce e chiama uno strumento quando serve?

Un modello che qui non passa non va in catena: quando il primo finisce la
quota, V.O.I.D. ci passerebbe sopra e resterebbe muto lo stesso.

    venv\\Scripts\\python.exe tests\\verifica_live_modelli.py
    venv\\Scripts\\python.exe tests\\verifica_live_modelli.py gemini-3.1-flash-live-preview

Usa la chiave Gemini di .env e costa una connessione Live breve per
modello: per questo non si chiama test_* e run_tests.py non la lancia da
solo. Nessuno strumento vero si esegue: a ogni chiamata arriva una
risposta finta. Memoria, diario e registro sono cartelle usa e getta.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE))

_PROVE = Path(tempfile.mkdtemp(prefix="void-verifica-modelli-"))

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario.db")

from core import registro_tool as _RT  # noqa: E402

_REGISTRO = _RT._registro = _RT.RegistroTool(_PROVE / "registro.db")

from google import genai  # noqa: E402
from google.genai import types  # noqa: E402

import main as M  # noqa: E402
from core.console import assicura_utf8  # noqa: E402

assicura_utf8()

TURNO_S = 45.0


class _UIFinta:
    muted = False

    def set_state(self, _stato: str) -> None:
        pass

    def write_log(self, riga: str) -> None:
        print(f"  [HUD] {riga}")

    def show_content(self, *_a: Any) -> None:
        pass


class _PonteFinto:
    declarations: list = []
    tool_names: set = set()

    def handles(self, _nome: str) -> bool:
        return False


def _configurazione(modello: str) -> types.LiveConnectConfig:
    """La configurazione vera di V.O.I.D. per quel modello (CONFIG_PER_MODELLO_LIVE compreso)."""
    live: Any = M.VoidLive.__new__(M.VoidLive)
    live.ui = _UIFinta()
    live._memory_bridge = _PonteFinto()
    live._vocab_cache = ""
    live._handle_ripresa = None
    live._modello_live = modello
    config = M.VoidLive._configurazione_live(live)
    config.output_audio_transcription = types.AudioTranscriptionConfig()   # solo per leggere cosa dice
    return config


async def _turno(sessione: Any, testo: str, serve_tool: bool) -> tuple[str, int, list[str]]:
    """Manda un messaggio e ascolta fino alla fine del turno: (detto, byte di audio, strumenti chiamati)."""
    await sessione.send_realtime_input(text=testo)
    detto: list[str] = []
    chiamati: list[str] = []
    audio = audio_dopo = 0

    async def giro() -> None:
        nonlocal audio, audio_dopo
        while True:
            async for msg in sessione.receive():
                if msg.tool_call:
                    risposte = []
                    for fc in msg.tool_call.function_calls or []:
                        chiamati.append(str(fc.name))
                        risposte.append(types.FunctionResponse(id=fc.id, name=fc.name, response={
                            "result": "391" if fc.name == "matematica" else "Non disponibile in questa verifica."}))
                    await sessione.send_tool_response(function_responses=risposte)
                sc = msg.server_content
                if sc is None:
                    continue
                if sc.output_transcription and sc.output_transcription.text:
                    detto.append(sc.output_transcription.text)
                for parte in (sc.model_turn.parts or []) if sc.model_turn else []:
                    if parte.inline_data and parte.inline_data.data:
                        audio += len(parte.inline_data.data)
                        if chiamati:
                            audio_dopo += len(parte.inline_data.data)
                # 3.8 chiude il turno subito dopo la tool_call e risponde in uno nuovo.
                if sc.turn_complete and (not serve_tool or audio_dopo > 0):
                    return

    try:
        await asyncio.wait_for(giro(), timeout=TURNO_S)
    except TimeoutError:
        pass
    return "".join(detto).strip(), audio, chiamati


async def prova(modello: str) -> bool:
    print(f"\n=== {modello} ===")
    config = _configurazione(modello)
    client = genai.Client(api_key=M.chiave_gemini())
    inizio = time.monotonic()
    try:
        async with client.aio.live.connect(model=modello, config=config) as sessione:
            print(f"  connessa in {time.monotonic() - inizio:.1f} s")
            detto, audio, _ = await _turno(sessione, "Verifica tecnica: rispondi solo con la parola pronto.", False)
            print(f"  a voce: {detto!r} ({audio} byte di audio)")
            inizio = time.monotonic()
            detto2, audio2, chiamati = await _turno(
                sessione, "Verifica tecnica: usa lo strumento matematica per calcolare 4817 per 293, poi dimmi "
                "il risultato in una frase.", True)
            print(f"  strumenti: {chiamati}; poi a voce: {detto2!r} ({audio2} byte, {time.monotonic() - inizio:.1f} s)")
    except Exception as e:
        print(f"  FAIL non si apre o cade: {type(e).__name__}: {M._testo_errore(e)[:300]}")
        return False
    controlli = [("risponde a voce", audio > 0), ("chiama uno strumento", bool(chiamati)),
                 ("e dopo lo strumento risponde a voce", audio2 > 0)]
    for nome, riuscito in controlli:
        print(f"  {'OK  ' if riuscito else 'FAIL'} {nome}")
    return all(r for _, r in controlli)


async def main() -> int:
    modelli = sys.argv[1:] or list(getattr(M, "MODELLI_LIVE", (M.LIVE_MODEL,)))
    esiti = {}
    try:
        for modello in modelli:
            esiti[modello] = await prova(modello)
    finally:
        _REGISTRO.chiudi()
    print("\n" + "\n".join(f"  {'OK  ' if ok else 'FAIL'} {m}" for m, ok in esiti.items()))
    return 0 if all(esiti.values()) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
