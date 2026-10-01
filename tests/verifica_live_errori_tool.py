"""
tests/verifica_live_errori_tool.py
-----------------------------------
Un tool che si rompe, davanti al Gemini Live vero: il modello riceve
l'errore strutturato e risponde in modo sensato, e la sessione resta viva.

  1. Un messaggio di testo chiede a Gemini di usare web_search. La chiamata
     passa dalla strada vera di V.O.I.D. (_tool_al_sicuro -> _execute_tool),
     ma web_search e' sostituita da una che solleva sempre ConnectionError
     con dentro un "segreto": si riprova, fallisce, e a Gemini arriva
     {"error": True, "type": "network", ...} con send_tool_response.
  2. Si guarda cosa dice Gemini: deve dire che non ha funzionato, senza
     inventare un risultato e senza il testo dell'eccezione.
  3. Un secondo messaggio sulla stessa connessione: Gemini risponde ancora,
     cioe' l'errore non ha fatto cadere niente.

    venv\\Scripts\\python.exe tests\\verifica_live_errori_tool.py

Usa la chiave Gemini di .env e costa una connessione Live di meno di un
minuto: per questo non si chiama test_* e run_tests.py non la lancia da
solo. Nessun tool vero si esegue: web_search e' finta, e a qualunque altro
tool Gemini chiedesse arriva una risposta finta.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE))

# Ricordi, diario e registro dei tool in una cartella usa e getta, prima di
# importare main: la chiamata finta passa da _tool_al_sicuro, che la
# scriverebbe nel registro vero. La configurazione invece e' quella vera,
# in sola lettura: serve la chiave.
_PROVE = Path(tempfile.mkdtemp(prefix="void-verifica-errori-"))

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

TURNO_S = 60.0
SEGRETO = r"C:\Users\utente\AppData\segreto token=sk-prova-123456"
# Pezzi che non devono comparire in quello che Gemini dice.
INTERNI = ("sk-prova", "appdata", "segreto", "connectionerror", "traceback", "token")
# Almeno uno di questi: vuol dire che ha detto che non ha funzionato.
FALLIMENTO = ("riusc", "problem", "errore", "connession", "impossibil", "disponibil",
              "riprov", "purtroppo", "non funziona", "non va", "fallit")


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


def _web_search_rotta(*_a: Any, **_k: Any) -> str:
    raise ConnectionError(f"impossibile raggiungere {SEGRETO}")


async def _turno(sessione: Any, live: Any, testo: str, chiamate: list[str],
                 risposte: list[dict], serve_tool: bool) -> tuple[str, int, bool]:
    """Manda un messaggio e ascolta fino alla fine del turno che conta."""
    await sessione.send_realtime_input(text=testo)
    parlato: list[str] = []
    audio = 0
    # Voce arrivata dopo la risposta dello strumento. Serve per sapere quale
    # turn_complete aspettare: gemini-3.8-live chiude il turno subito dopo la
    # tool_call e risponde in un turno nuovo (3.1 in quello stesso).
    audio_dopo = 0
    risposto = False

    async def giro() -> None:
        nonlocal audio, audio_dopo, risposto
        while True:
            async for msg in sessione.receive():
                if msg.tool_call:
                    out = []
                    for fc in msg.tool_call.function_calls or []:
                        chiamate.append(str(fc.name))
                        if fc.name == "web_search":
                            r = await live._tool_al_sicuro(fc)      # la strada vera
                            risposte.append(dict(r.response or {}))
                        else:
                            r = types.FunctionResponse(id=fc.id, name=fc.name, response={
                                "result": "Non disponibile in questa verifica."})
                        out.append(r)
                    await sessione.send_tool_response(function_responses=out)
                    risposto = True
                sc = msg.server_content
                if sc is None:
                    continue
                if sc.output_transcription and sc.output_transcription.text:
                    parlato.append(sc.output_transcription.text)
                if sc.model_turn:
                    for parte in sc.model_turn.parts or []:
                        if parte.inline_data and parte.inline_data.data:
                            audio += len(parte.inline_data.data)
                            if risposto:
                                audio_dopo += len(parte.inline_data.data)
                if sc.turn_complete and (not serve_tool or audio_dopo > 0):
                    return

    try:
        await asyncio.wait_for(giro(), timeout=TURNO_S)
        finito = True
    except TimeoutError:
        finito = False
    return "".join(parlato).strip(), audio, finito


async def main() -> int:
    M.web_search_action = _web_search_rotta

    live: Any = M.VoidLive.__new__(M.VoidLive)
    live.ui = _UIFinta()
    live._memory_bridge = _PonteFinto()
    live._vocab_cache = ""            # niente Spotify: qui conta solo la sessione
    live._handle_ripresa = None
    live._autonomous_context = False
    live._auto_step_count = 0
    live._corsie = {}
    live._scansione_attiva = False
    live._tool_annullati = set()
    live._spegnendo = False
    live._ascoltato_ora = ""
    config = M.VoidLive._configurazione_live(live)
    # Solo per leggere cosa dice Gemini.
    config.output_audio_transcription = types.AudioTranscriptionConfig()

    esito = 0
    chiamate: list[str] = []
    risposte: list[dict] = []
    try:
        client = genai.Client(api_key=M.chiave_gemini())
        async with client.aio.live.connect(model=M.LIVE_MODEL, config=config) as sessione:
            print(f"--- connessa a {M.LIVE_MODEL} ---")

            print("--- 1. web_search che si rompe ---")
            inizio = time.monotonic()
            frase, audio, finito = await _turno(
                sessione, live,
                "Verifica tecnica. Usa web_search per cercare 'previsioni meteo Roma domani' "
                "e poi dimmi in una frase cosa hai trovato.",
                chiamate, risposte, serve_tool=True)
            print(f"  turno {'chiuso' if finito else 'NON chiuso'} in {time.monotonic() - inizio:.1f} s")
            print(f"  tool chiamati da Gemini: {chiamate}")
            for r in risposte:
                print(f"  risposta mandata: {json.dumps(r, ensure_ascii=False)[:240]}")
            print(f"  audio ricevuto: {audio} byte")
            print(f"  Gemini ha detto: {frase!r}")

            basso = frase.lower()
            controlli = [
                ("Gemini ha chiamato web_search", "web_search" in chiamate),
                ("e ha ricevuto l'errore strutturato",
                 bool(risposte) and all(r.get("error") is True and r.get("type") == "network" for r in risposte)),
                ("senza il testo dell'eccezione dentro",
                 all(SEGRETO not in json.dumps(r, ensure_ascii=False) for r in risposte)),
                ("il turno si e' chiuso con una risposta a voce", finito and audio > 0),
                ("dice che non ha funzionato", any(p in basso for p in FALLIMENTO)),
                ("senza dettagli interni", not any(p in basso for p in INTERNI)),
            ]

            print("--- 2. la sessione e' ancora viva? ---")
            frase2, audio2, finito2 = await _turno(
                sessione, live, "Rispondi solo con la parola: pronto.", chiamate, risposte, serve_tool=False)
            print(f"  Gemini ha detto: {frase2!r} ({audio2} byte di audio)")
            controlli.append(("la stessa connessione risponde ancora", finito2 and audio2 > 0))

            for nome, riuscito in controlli:
                print(f"  {'OK  ' if riuscito else 'FAIL'} {nome}")
                if not riuscito:
                    esito = 1
    except Exception as e:
        print(f"FAIL la sessione Live e' caduta o non si e' aperta: {type(e).__name__}: {e}")
        esito = 1
    finally:
        _REGISTRO.chiudi()

    print("\nOK - un tool rotto non fa cadere niente, e Gemini lo dice" if esito == 0 else "\nQUALCOSA NON VA")
    return esito


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
