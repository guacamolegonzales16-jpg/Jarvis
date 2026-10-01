"""
tests/verifica_live_ripetizioni.py
----------------------------------
V.O.I.D. che dice la stessa frase due volte, davanti al Gemini Live vero.

Nel diario del 2026-09-24 ci sono quattro coppie di battute identiche a 2-3
secondi l'una dall'altra, senza niente detto dall'utente in mezzo:
«Certamente, signore.» due volte dopo «attiva le tue mani», «Perfetto,
signore.» due volte dopo «disattiviamo le tue mani» — tutte e quattro
attorno a una chiamata di human_mode, che finisce in 0 ms.

Qui si parla a Gemini come fa il microfono vero: la voce italiana di
Windows, a blocchi di 32 ms a tempo reale, e silenzio quando nessuno parla;
mentre V.O.I.D. "parla" (il tempo del suo audio, che qui non si suona) il
microfono tace, come in main.py fuori dalla modalita' umana. Gli strumenti
sono finti e rispondono subito. Per ogni comando si contano i turni con la
voce di V.O.I.D., fino a otto secondi di quiete.

    venv\\Scripts\\python.exe tests\\verifica_live_ripetizioni.py
    venv\\Scripts\\python.exe tests\\verifica_live_ripetizioni.py --giri 3
    venv\\Scripts\\python.exe tests\\verifica_live_ripetizioni.py --eco

--eco: finita ogni risposta, al microfono arrivano gli ultimi 250 ms della
voce di V.O.I.D., abbassati di 20 dB — la coda che un altoparlante lascia
nella stanza quando il microfono si riapre.

Usa la chiave Gemini di .env e costa una connessione Live di qualche
minuto: per questo non si chiama test_* e run_tests.py non la lancia.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import subprocess
import sys
import tempfile
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import numpy as np

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE))

# Ricordi, diario e registro dei tool usa e getta.
_PROVE = Path(tempfile.mkdtemp(prefix="void-verifica-ripetizioni-"))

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

SR = 16000
BLOCCO = 512                       # campioni per blocco, come CHUNK_SIZE
QUIETE_S = 8.0                     # tanto senza niente, e il comando e' finito
TETTO_S = 45.0                     # un comando non dura piu' di cosi'
VOCI = RADICE / "bench" / "risultati" / "voci"

COMANDI = [
    "Attiva le tue mani.",
    "Disattiviamo le tue mani.",
    "Fammi i compiti di matematica per martedì con Claude Sonnet.",
    # Una risposta muta resta nel contesto? Il libro lo dice solo la risposta dei compiti.
    "Da quale libro li stai facendo?",
    "Fammi il riassunto delle pagine di italiano per domani con Gemini.",
    "Riassumimi il video che ho aperto.",
]

_PS = """
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice('Microsoft Elsa Desktop')
$s.SetOutputToWaveFile('__FILE__')
$s.Speak('__TESTO__')
$s.Dispose()
"""


def voce(testo: str) -> np.ndarray:
    """La frase detta dalla voce italiana di Windows: int16 a 16 kHz."""
    import wave

    VOCI.mkdir(parents=True, exist_ok=True)
    wav = VOCI / ("".join(c if c.isalnum() else "_" for c in testo.lower())[:60] + ".wav")
    if not wav.exists():
        ps = _PS.replace("__FILE__", str(wav)).replace("__TESTO__", testo.replace("'", "''"))
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=90)
        if r.returncode != 0 or not wav.exists():
            raise RuntimeError(f"Sintesi vocale fallita per {testo!r}: {r.stderr[-300:]!r}")
    with wave.open(str(wav)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
        sr, canali = w.getframerate(), w.getnchannels()
    if canali > 1:
        x = x.reshape(-1, canali).mean(axis=1)
    if sr != SR:
        x = np.interp(np.linspace(0, len(x) - 1, int(len(x) * SR / sr)), np.arange(len(x)), x)
    return x.astype(np.int16)


def _norm(t: str) -> str:
    return re.sub(r"\W+", " ", t.lower()).strip()


def simili(a: str, b: str) -> bool:
    return bool(_norm(a)) and SequenceMatcher(None, _norm(a), _norm(b)).ratio() > 0.8


def _radici(t: str) -> set[str]:
    """Le parole che portano il contenuto, tagliate a cinque lettere ("riassumerlo" ~ "riassumo")."""
    return {p[:5] for p in _norm(t).split() if len(p) >= 4 and p not in ("signore", "signor")}


def stessa_cosa(a: str, b: str) -> bool:
    """Uguali, o con altre parole: meta' del contenuto della piu' corta sta nell'altra."""
    if simili(a, b):
        return True
    ra, rb = _radici(a), _radici(b)
    corta = min(ra, rb, key=len)
    return bool(corta) and len(ra & rb) / len(corta) >= 0.5


def ripetuta(frasi: list[str]) -> bool:
    """Due turni che dicono la stessa cosa, o l'avviso di mouse e tastiera due volte."""
    if any(stessa_cosa(a, b) for i, a in enumerate(frasi) for b in frasi[i + 1:]):
        return True
    return sum(1 for f in frasi if "mouse" in f.lower()) > 1


# Le risposte degli strumenti finti: quelle di main.py, senza toccare niente. Un
# annuncio (modalita' umana, compiti e riassunti partiti) e' segnato come lo segna
# _execute_tool: e' quello che decide se la risposta parte muta.
def _risposta(nome: str, args: dict[str, Any]) -> dict[str, Any]:
    if nome == "human_mode":
        testo = ("Modalita' umana attiva. Il microfono resta aperto: non serve chiamarmi, e puoi fermarmi "
                 "parlandomi sopra." if args.get("attiva", True) else
                 "Modalita' umana disattivata. Torno ad aspettare che mi chiami.")
    elif nome == "compiti_libro":
        testo = M._avvio_compiti("Claude Sonnet", 3, "matematica", " dal libro Matematica multimediale.blu "
                                 "Volume 2", "pag 1131 n 491, 496, 498")
    elif nome == "studio_libro":
        testo = M._avvio_studio("Gemini", "65-66", "italiano")
    elif nome == "riassumi":
        testo = M._avvio_riassunto("il video", " «Come funziona un motore»")
    elif nome == "save_memory":
        return {"result": "ok", "silent": True}
    else:
        return {"result": "Non disponibile in questa verifica."}
    return {"result": testo, "basta_annunciarlo": True}


class Banco:
    """La connessione, il microfono finto e il registro di cosa succede."""

    def __init__(self, sessione: Any, eco: bool) -> None:
        self.s = sessione
        self.eco = eco
        self.da_dire: list[np.ndarray] = []      # blocchi della frase in corso
        self.parla_fino = 0.0                    # fin quando "suona" la voce di V.O.I.D.
        self.coda_eco: np.ndarray | None = None  # da mandare quando smette di suonare
        self.ultimo_evento = time.monotonic()
        self.turni: list[dict[str, Any]] = []
        self.turno = self._nuovo()
        self.tool_in_volo = 0
        self.audio_turno = bytearray()
        self.guasto: asyncio.Task | None = None

    @staticmethod
    def _nuovo() -> dict[str, Any]:
        return {"testo": "", "audio_s": 0.0, "tool": [], "udito": "", "prima_del_tool": "", "eventi": []}

    def _evento(self, cosa: str) -> None:
        """In che ordine arrivano voce, trascrizione, tool_call e turn_complete (ms dal primo)."""
        ev = self.turno["eventi"]
        adesso = time.monotonic()
        if not ev:
            self.turno["t0"] = adesso
        if not ev or ev[-1][1] != cosa:
            ev.append((int((adesso - self.turno["t0"]) * 1000), cosa))

    async def microfono(self) -> None:
        t = time.monotonic()
        while True:
            t += BLOCCO / SR
            await asyncio.sleep(max(0.0, t - time.monotonic()))
            adesso = time.monotonic()
            if self.da_dire:
                blocco = self.da_dire.pop(0)
            elif adesso < self.parla_fino:
                continue                         # V.O.I.D. parla: il microfono tace
            elif self.coda_eco is not None:
                blocco, self.coda_eco = self.coda_eco[:BLOCCO], self.coda_eco[BLOCCO:]
                if not len(self.coda_eco):
                    self.coda_eco = None
            else:
                blocco = np.zeros(BLOCCO, np.int16)
            if len(blocco) < BLOCCO:
                blocco = np.pad(blocco, (0, BLOCCO - len(blocco)))
            await self.s.send_realtime_input(
                audio=types.Blob(data=blocco.tobytes(), mime_type=f"audio/pcm;rate={SR}"))

    def pronuncia(self, testo: str) -> None:
        x = voce(testo)
        self.da_dire = [x[i:i + BLOCCO] for i in range(0, len(x), BLOCCO)]

    async def ricevi(self) -> None:
        try:
            await self._ricevi()
        except Exception as e:
            print(f"FAIL la ricezione si e' fermata: {type(e).__name__}: {e}")
            raise

    async def _ricevi(self) -> None:
        while True:
            async for msg in self.s.receive():
                self.ultimo_evento = time.monotonic()
                if msg.data:
                    self._evento("voce")
                    durata = len(msg.data) / (24000 * 2)
                    self.parla_fino = max(self.parla_fino, time.monotonic()) + durata
                    self.turno["audio_s"] += durata
                    self.audio_turno.extend(msg.data)
                if msg.tool_call:
                    self._evento("tool_call")
                    fcs = msg.tool_call.function_calls or []
                    self.turno["prima_del_tool"] = self.turno["testo"]
                    risposte = []
                    for fc in fcs:
                        self.turno["tool"].append(f"{fc.name}({dict(fc.args or {})})")
                        risposte.append(types.FunctionResponse(
                            id=fc.id, name=fc.name, response=_risposta(fc.name or "", dict(fc.args or {}))))
                    # Come _rispondi_ai_tool: con quello che l'utente ha gia' sentito. Una
                    # versione di main.py senza la nota (per misurare il prima) le manda come sono.
                    con_nota = getattr(M, "_con_gia_detto", None)
                    if con_nota is not None:
                        risposte = con_nota(risposte, [self.turno["testo"]])
                    await self.s.send_tool_response(function_responses=risposte)
                sc = msg.server_content
                if sc is None:
                    continue
                if sc.output_transcription and sc.output_transcription.text:
                    self._evento("trascrizione")
                    self.turno["testo"] += sc.output_transcription.text
                if sc.input_transcription and sc.input_transcription.text:
                    self.turno["udito"] += sc.input_transcription.text
                if sc.turn_complete:
                    self._evento("turn_complete")
                    self.turno["t"] = time.monotonic()
                    # Quanto forte: un turno "muto" puo' avere audio, e va saputo se si sente.
                    campioni = np.frombuffer(bytes(self.audio_turno[:len(self.audio_turno) // 2 * 2]), np.int16)
                    picco = int(np.abs(campioni.astype(np.int32)).max()) if len(campioni) else 0
                    self.turno["picco_db"] = 20 * np.log10(max(picco, 1) / 32768)
                    self.turni.append(self.turno)
                    if self.eco and self.audio_turno:
                        # Gli ultimi 250 ms a 24 kHz, portati a 16 kHz e abbassati di 20 dB.
                        coda = np.frombuffer(bytes(self.audio_turno[-int(0.25 * 24000) * 2:]), np.int16)
                        coda = np.interp(np.linspace(0, len(coda) - 1, int(len(coda) * SR / 24000)),
                                         np.arange(len(coda)), coda.astype(np.float32)) * 0.1
                        self.coda_eco = coda.astype(np.int16)
                    self.turno = self._nuovo()
                    self.audio_turno = bytearray()

    async def comando(self, testo: str) -> list[dict[str, Any]]:
        primo = len(self.turni)
        self.pronuncia(testo)
        inizio = time.monotonic()
        while True:
            await asyncio.sleep(0.1)
            adesso = time.monotonic()
            quieto = (not self.da_dire and adesso >= self.parla_fino and self.coda_eco is None
                      and adesso - self.ultimo_evento >= QUIETE_S and len(self.turni) > primo)
            if quieto or adesso - inizio > TETTO_S:
                return self.turni[primo:]
            if self.guasto is not None and self.guasto.done():
                raise RuntimeError("la ricezione si e' fermata")


def descrivi(turni: list[dict[str, Any]]) -> tuple[int, bool]:
    # Con la voce: parole trascritte, o audio che si sente (un turno muto arriva con
    # "<no speech>" o "..." e un secondo di silenzio).
    parlati = [t for t in turni if re.search(r"\w", M.ripulisci_trascrizione(t["testo"]))
               or t.get("picco_db", -99) > -40]
    for t in turni:
        segni = []
        if t["tool"]:
            segni.append("tool " + ", ".join(t["tool"]))
            if t["prima_del_tool"].strip():
                segni.append(f"prima del tool: {t['prima_del_tool'].strip()!r}")
        if t["udito"].strip():
            segni.append(f"udito: {t['udito'].strip()!r}")
        print(f"    turno: {t['testo'].strip()!r} ({t['audio_s']:.1f}s audio, picco {t.get('picco_db', -99):.0f} dBFS)"
              f" {' | '.join(segni)}")
        if t["tool"]:
            print(f"      ordine: {' → '.join(f'{c}@{ms}' for ms, c in t['eventi'])}")
    return len(parlati), ripetuta([t["testo"] for t in parlati])


async def main() -> int:
    argomenti = argparse.ArgumentParser()
    argomenti.add_argument("--giri", type=int, default=1)
    argomenti.add_argument("--eco", action="store_true")
    argomenti.add_argument("--solo", nargs="*", default=[], help="solo i comandi che contengono queste parole")
    a = argomenti.parse_args()

    live: Any = M.VoidLive.__new__(M.VoidLive)
    live._memory_bridge = type("P", (), {"declarations": [], "tool_names": set(),
                                        "handles": lambda self, n: False})()
    live._vocab_cache = ""
    live._handle_ripresa = None
    config = M.VoidLive._configurazione_live(live)
    config.output_audio_transcription = types.AudioTranscriptionConfig()

    esiti: list[tuple[str, int, bool, bool]] = []
    libro: list[bool] = []
    client = genai.Client(api_key=M.chiave_gemini())
    for giro in range(a.giri):
        # Una connessione per giro: nella stessa sessione il modello non richiama un compito
        # gia' avviato ("ci sto gia' lavorando"), e il giro non misurerebbe niente.
        async with client.aio.live.connect(model=M.LIVE_MODEL, config=config) as sessione:
            print(f"--- giro {giro + 1}: connessa a {M.LIVE_MODEL}{' (con la coda d eco)' if a.eco else ''} ---")
            banco = Banco(sessione, a.eco)
            compiti = [asyncio.create_task(banco.microfono()), asyncio.create_task(banco.ricevi())]
            banco.guasto = compiti[1]
            try:
                for testo in COMANDI:
                    if a.solo and not any(s.lower() in testo.lower() for s in a.solo):
                        continue
                    print(f"  «{testo}»")
                    turni = await banco.comando(testo)
                    parlati, doppia = descrivi(turni)
                    prima = any(t["tool"] and t["prima_del_tool"].strip() for t in turni)
                    print(f"    → {parlati} turni con la voce{'  ⚠ RIPETUTA' if doppia else ''}")
                    if testo.startswith("Da quale libro"):
                        detto = " ".join(t["testo"] for t in turni).lower()
                        sa = "multimediale" in detto or "volume 2" in detto or "volume due" in detto
                        libro.append(sa)
                        print(f"    → {'sa' if sa else 'NON sa'} quale libro: la risposta dei compiti e' nel contesto")
                        continue
                    esiti.append((testo, parlati, doppia, prima))
            finally:
                for c in compiti:
                    c.cancel()
    doppie = sum(1 for _, _, d, _ in esiti if d)
    con_frase = sum(1 for *_, p in esiti if p)
    print(f"\nDetto due volte in {doppie} comandi su {len(esiti)} "
          f"(con una frase gia' alla chiamata: {con_frase}); "
          f"turni con la voce per comando: {[p for _, p, _, _ in esiti]}")
    if libro:
        print(f"Il libro dei compiti, chiesto dopo: saputo {sum(libro)} volte su {len(libro)}")
    _REGISTRO.chiudi()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
