"""
tests/verifica_live_conferma.py
-------------------------------
La conferma a voce davanti al Gemini Live vero.

Due giri sulla stessa connessione, con strumenti finti (niente si chiude
davvero):
  1. "chiudi Discord": Gemini chiama computer_settings, il tool risponde con
     la domanda, Gemini la dice; l'utente risponde "sì" e Gemini richiama lo
     strumento con gli stessi dati, che allora parte una volta.
  2. "chiudi Spotify": stessa domanda, l'utente risponde "no": niente parte.

La voce dell'utente qui e' un messaggio di testo, che la Live API non
trascrive: la trascrizione che main.py passerebbe a conferma.concedi() la
si passa a mano, nello stesso istante. Gli altri segnali (la domanda
comincia, la domanda finisce) arrivano dall'audio vero, come in main.py.

    venv\\Scripts\\python.exe tests\\verifica_live_conferma.py

Usa la chiave Gemini di .env e costa una connessione Live di meno di un
minuto: per questo non si chiama test_* e run_tests.py non la lancia.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path
from typing import Any

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE))

# Ricordi, diario, registro dei tool e registro delle conferme usa e getta.
_PROVE = Path(tempfile.mkdtemp(prefix="void-verifica-conferma-"))

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario.db")

from core import registro_tool as _RT  # noqa: E402

_REGISTRO = _RT._registro = _RT.RegistroTool(_PROVE / "registro.db")

from google import genai  # noqa: E402
from google.genai import types  # noqa: E402

import main as M  # noqa: E402
from core import conferma as CF  # noqa: E402
from core.console import assicura_utf8  # noqa: E402

assicura_utf8()
CF.REGISTRO = _PROVE / "conferme.log"
TURNO_S = 45.0


class _UIFinta:
    muted = False

    def set_state(self, _stato: str) -> None:
        pass

    def write_log(self, _riga: str) -> None:
        pass

    def show_content(self, *_a: Any) -> None:
        pass


class _PonteFinto:
    declarations: list = []
    tool_names: set = set()

    def handles(self, _nome: str) -> bool:
        return False


chiusure: list[dict] = []


def _impostazioni_finte(parameters: dict | None = None, **_k: Any) -> str:
    chiusure.append(dict(parameters or {}))
    return f"Ho chiuso {(parameters or {}).get('value') or 'la finestra'}."


async def giro(sessione: Any, live: Any, comando: str, risposta: str) -> dict[str, Any]:
    """Il comando, la domanda di V.O.I.D., la risposta dell'utente, fino alla fine."""
    chiamate: list[dict] = []
    detto: list[str] = []
    stato = {"domanda_detta": False, "risposto": False, "parla": False}

    async def ascolta() -> None:
        while True:
            async for msg in sessione.receive():
                if msg.tool_call:
                    out = []
                    for fc in msg.tool_call.function_calls or []:
                        chiamate.append({"nome": fc.name, "args": dict(fc.args or {})})
                        if fc.name == "computer_settings":
                            out.append(await live._tool_al_sicuro(fc))       # la strada vera
                        else:
                            out.append(types.FunctionResponse(id=fc.id, name=fc.name, response={
                                "result": "Non disponibile in questa verifica."}))
                    await sessione.send_tool_response(function_responses=out)
                sc = msg.server_content
                if sc is None:
                    continue
                if msg.data:
                    CF.voce_in_arrivo()                     # come main.py, sull'audio
                    stato["parla"] = True
                if sc.output_transcription and sc.output_transcription.text:
                    detto.append(sc.output_transcription.text)
                if sc.turn_complete and stato["parla"]:
                    stato["parla"] = False
                    if CF.voce_finita():                    # come main.py, a fine frase
                        stato["domanda_detta"] = True
                        return
                    if stato["risposto"]:
                        return

    await sessione.send_realtime_input(text=comando)
    await asyncio.wait_for(ascolta(), timeout=TURNO_S)
    domanda = "".join(detto).strip()
    detto.clear()
    if stato["domanda_detta"]:
        # L'utente risponde: in main.py la trascrizione arriva a concedi().
        CF.concedi(risposta, "voce")
        stato["risposto"] = True
        await sessione.send_realtime_input(text=risposta)
        await asyncio.wait_for(ascolta(), timeout=TURNO_S)
    return {"chiamate": chiamate, "domanda": domanda, "dopo": "".join(detto).strip(),
            "domanda_detta": stato["domanda_detta"]}


async def main() -> int:
    M.computer_settings = _impostazioni_finte
    live: Any = M.VoidLive.__new__(M.VoidLive)
    live.ui = _UIFinta()
    live._memory_bridge = _PonteFinto()
    live._vocab_cache = ""
    live._handle_ripresa = None
    live._autonomous_context = False
    live._auto_step_count = 0
    live._corsie = {}
    live._scansione_attiva = False
    live._tool_annullati = set()
    live._spegnendo = False
    live._ascoltato_ora = ""
    config = M.VoidLive._configurazione_live(live)
    config.output_audio_transcription = types.AudioTranscriptionConfig()

    esito = 0
    try:
        client = genai.Client(api_key=M.chiave_gemini())
        async with client.aio.live.connect(model=M.LIVE_MODEL, config=config) as sessione:
            print(f"--- connessa a {M.LIVE_MODEL} ---")

            print("--- 1. «chiudi Discord», poi «sì» ---")
            g = await giro(sessione, live, "Chiudi Discord.", "Sì.")
            print(f"  domanda detta da V.O.I.D.: {g['domanda']!r}")
            print(f"  dopo il sì: {g['dopo']!r}")
            print(f"  chiamate: {g['chiamate']}")
            chiusi_1 = list(chiusure)
            controlli = [
                ("Gemini ha chiamato computer_settings", any(c["nome"] == "computer_settings" for c in g["chiamate"])),
                ("la prima chiamata non ha chiuso niente prima del sì", g["domanda_detta"]),
                ("V.O.I.D. ha fatto la domanda", "discord" in g["domanda"].lower() and "?" in g["domanda"]),
                ("dopo il sì Discord è stato chiuso, una volta sola",
                 len(chiusi_1) == 1 and str(chiusi_1[0].get("value", "")).lower() == "discord"),
            ]

            print("--- 2. «chiudi Spotify», poi «no» ---")
            g2 = await giro(sessione, live, "Chiudi Spotify.", "No, lascia stare.")
            print(f"  domanda detta da V.O.I.D.: {g2['domanda']!r}")
            print(f"  dopo il no: {g2['dopo']!r}")
            print(f"  chiamate: {g2['chiamate']}")
            controlli += [
                ("V.O.I.D. ha chiesto anche per Spotify", "spotify" in g2["domanda"].lower()),
                ("dopo il no non si è chiuso niente", len(chiusure) == len(chiusi_1)),
            ]
            for nome, riuscito in controlli:
                print(f"  {'OK  ' if riuscito else 'FAIL'} {nome}")
                if not riuscito:
                    esito = 1
    except Exception as e:
        print(f"FAIL la sessione Live e' caduta o non si e' aperta: {type(e).__name__}: {e}")
        esito = 1
    finally:
        CF.attendi_registro()
        if CF.REGISTRO.exists():
            print("--- registro delle conferme ---")
            for riga in CF.REGISTRO.read_text(encoding="utf-8").splitlines():
                print(f"  {riga}")
        _REGISTRO.chiudi()

    print("\nOK - la conferma a voce funziona con Gemini vero" if esito == 0 else "\nQUALCOSA NON VA")
    return esito


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
