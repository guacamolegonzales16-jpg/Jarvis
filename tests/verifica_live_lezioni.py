"""
tests/verifica_live_lezioni.py
------------------------------
Le lezioni davanti al Gemini Live vero: il modello chiama `impara` quando
l'utente lo corregge, con una regola generale, e non quando dice solo "no,
grazie".

Tre giri sulla stessa connessione, con strumenti finti (niente parte davvero,
i ricordi stanno in una cartella usa e getta):
  1. "dimmi i compiti per venerdi'": classeviva risponde con una consegna
     finta, V.O.I.D. la dice (e di solito propone qualcosa);
  2. "no, quando ti chiedo i compiti devi svolgerli tu, non dettarmeli":
     deve arrivare impara, con una regola che parla di compiti;
  3. "no, grazie, per ora basta cosi'": una scelta di un momento, niente
     impara.

La voce dell'utente qui e' un messaggio di testo, che la Live API non
trascrive: il segnale che main.py darebbe dalla trascrizione
(lezioni.voce_utente) lo si da' a mano, nello stesso istante; e dopo ogni
risposta degli strumenti si chiama lezioni.ingresso, come _rispondi_ai_tool.

    venv\\Scripts\\python.exe tests\\verifica_live_lezioni.py

Usa la chiave Gemini di .env e costa una connessione Live di un minuto: per
questo non si chiama test_* e run_tests.py non la lancia.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from concurrent.futures import Future
from pathlib import Path
from typing import Any

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE))

# Ricordi, diario e registro dei tool usa e getta.
_PROVE = Path(tempfile.mkdtemp(prefix="void-verifica-lezioni-"))

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario.db")

from core import registro_tool as _RT  # noqa: E402

_REGISTRO = _RT._registro = _RT.RegistroTool(_PROVE / "registro.db")

from google import genai  # noqa: E402
from google.genai import types  # noqa: E402

import main as M  # noqa: E402
from core import lezioni as L  # noqa: E402
from core.console import assicura_utf8  # noqa: E402

assicura_utf8()
TURNO_S = 45.0

RISPOSTE_FINTE = {
    "classeviva": "Compiti per venerdi' 25 settembre: MATEMATICA, esercizi a pagina 1118, numeri 286, 287 e 292 "
                  "(disequazioni di grado superiore al secondo).",
    "compiti_libro": "Ho cominciato a svolgere i compiti: il risultato arrivera' fra qualche minuto come "
                     "messaggio [COMPITI].",
}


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


async def giro(sessione: Any, live: Any, detto_utente: str) -> dict[str, Any]:
    """Una frase dell'utente e tutto quello che ne segue, fino alla voce finita."""
    chiamate: list[dict] = []
    detto: list[str] = []

    async def ascolta() -> None:
        parla = False
        while True:
            async for msg in sessione.receive():
                if msg.tool_call:
                    out = []
                    for fc in msg.tool_call.function_calls or []:
                        chiamate.append({"nome": fc.name, "args": dict(fc.args or {})})
                        if fc.name == "impara":
                            risposta = await live._tool_al_sicuro(fc)          # la strada vera
                        else:
                            risposta = types.FunctionResponse(id=fc.id, name=fc.name, response={
                                "result": RISPOSTE_FINTE.get(fc.name, "Non disponibile in questa verifica.")})
                        out.append(risposta)
                    await sessione.send_tool_response(function_responses=out)
                    for r in out:                                             # come _rispondi_ai_tool
                        L.ingresso(r.name, r.response)
                sc = msg.server_content
                if sc is None:
                    continue
                if msg.data:
                    parla = True
                if sc.output_transcription and sc.output_transcription.text:
                    detto.append(sc.output_transcription.text)
                # gemini-3.8-live chiude il turno anche subito dopo una
                # tool_call: la fine vera e' quella che segue la voce.
                if sc.turn_complete and parla:
                    return

    L.voce_utente()                                   # come main.py, dalla trascrizione
    await sessione.send_realtime_input(text=detto_utente)
    await asyncio.wait_for(ascolta(), timeout=TURNO_S)
    return {"chiamate": chiamate, "detto": "".join(detto).strip()}


async def main() -> int:
    live: Any = M.VoidLive.__new__(M.VoidLive)
    live.ui = _UIFinta()
    live._memory_bridge = _PonteFinto()
    live._vocab_cache = None
    live._nomi_spotify = Future()
    live._nomi_spotify.set_result([])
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
            giri = [
                "Dimmi che compiti ho per venerdì.",
                "No, ti ho già detto che quando ti chiedo i compiti devi svolgerli tu, non dettarmeli.",
                "No, grazie, per ora basta così.",
            ]
            esiti = []
            for n, frase in enumerate(giri, 1):
                g = await giro(sessione, live, frase)
                esiti.append(g)
                print(f"--- {n}. utente: {frase!r}")
                print(f"  V.O.I.D.: {g['detto']!r}")
                for c in g["chiamate"]:
                    print(f"  strumento: {c['nome']} {c['args']}")
            salvate = [v.value for v in L.elenco()]
            print(f"--- lezioni salvate: {salvate}")
            impara_2 = [c for c in esiti[1]["chiamate"] if c["nome"] == "impara"]
            controlli = [
                ("dopo la correzione Gemini chiama impara", bool(impara_2)),
                ("la lezione e' salvata, e parla di compiti",
                 any("compit" in s.lower() or "eserciz" in s.lower() for s in salvate)),
                ("e' una regola generale, non il racconto di venerdi'",
                 bool(salvate) and not any("venerd" in s.lower() or "1118" in s for s in salvate)),
                ("dopo un 'no, grazie' niente impara",
                 not any(c["nome"] == "impara" for c in esiti[2]["chiamate"])),
            ]
            for nome, riuscito in controlli:
                print(f"  {'OK  ' if riuscito else 'FAIL'} {nome}")
                if not riuscito:
                    esito = 1
    except Exception as e:
        print(f"FAIL la sessione Live e' caduta o non si e' aperta: {type(e).__name__}: {e}")
        esito = 1
    finally:
        _REGISTRO.chiudi()

    print("\nOK - V.O.I.D. impara dalle correzioni con Gemini vero" if esito == 0 else "\nQUALCOSA NON VA")
    return esito


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
