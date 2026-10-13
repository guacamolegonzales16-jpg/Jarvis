"""
bench/conversazione.py
-----------------------
Una conversazione vera con V.O.I.D., cronometrata nei punti chiave.

COSA GIRA DAVVERO
Tutto il programma com'e': la finestra (VoidUI), VoidLive, la sessione
Gemini Live vera, i tool, la dashboard, il pannello di sistema. Cambiano
solo le due estremita':
  - il MICROFONO e' una voce italiana sintetizzata da Windows, consegnata
    alla callback di _ascolta_microfono a blocchi di 512 campioni, a tempo reale,
    come farebbe la scheda audio;
  - l'ALTOPARLANTE e' finto e muto (con --audio-vero si sente davvero):
    accetta i blocchi al ritmo di una scheda con 64 ms di buffer e annota
    quando arrivano.
Il richiamo "ok void" e' spento: si misura da quando hai finito di parlare,
non quanto ci mette vosk a riconoscere il nome (per quello c'e'
bench_wake_word.py).

I PUNTI CRONOMETRATI (tutti con lo stesso orologio)
  fine_voce       l'ultimo blocco con voce e' arrivato al programma
  primo_audio     il primo pezzo di risposta arriva dalla rete
  primo_chunk     _voce lo passa all'inviluppo, subito prima di write()
  primo_write     la scheda (finta) riceve il primo blocco
  turn_complete   Gemini ha finito di generare
Dentro "fine_voce → primo_audio" ci sono i 500 ms di silenzio che Gemini
aspetta per decidere che hai finito (silenzio_fine_turno_ms), la rete e il
modello: lato V.O.I.D. si controlla solo il resto.

INTERRUZIONI (--interruzioni)
  ESC: a meta' di una risposta lunga si preme Esc (lo stesso slot di Qt del
  tasto vero) e si misura quanto audio esce ancora.
  A voce: in modalita' umana si parla sopra a V.O.I.D. e si misura quando
  la sentinella decide e quando la voce si ferma.

RISORSE
Una misura al secondo di CPU/RSS/thread/handle; il ritardo del ciclo
asyncio (un sonno di 10 ms), il ritardo del thread Qt (un timer di 10 ms)
e le callback asyncio che tengono il ciclo occupato oltre 20 ms.

I dati personali sono copiati in una cartella temporanea (vedi
_comune.CopieDatiPersonali): le domande del banco non finiscono nel diario.

COSTA QUOTA: ogni domanda e' un turno vero della Live API.

Uso:
    .venv\\Scripts\\python.exe bench\\conversazione.py                 8 domande
    .venv\\Scripts\\python.exe bench\\conversazione.py --interruzioni  + Esc e voce
    .venv\\Scripts\\python.exe bench\\conversazione.py --minuti 5      5 minuti di fila
    .venv\\Scripts\\python.exe bench\\conversazione.py --riposo 90     solo a riposo
    .venv\\Scripts\\python.exe bench\\conversazione.py --serie strumenti   strumenti: quando si', quando no
    .venv\\Scripts\\python.exe bench\\conversazione.py --serie memoria     "ricordati che...": salva davvero?
    .venv\\Scripts\\python.exe bench\\conversazione.py --serie rumore      e non salva quello che non serve?
    .venv\\Scripts\\python.exe bench\\conversazione.py --serie conferme    "va bene": tace, o fa quello che gli hai chiesto?
    opzioni: --audio-vero  --mic-vero (solo con --riposo)  --tracemalloc  --profilo
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import os
import threading
import time
import tracemalloc
from typing import Any

import numpy as np

from _comune import (
    RADICE,
    RISULTATI,
    CallbackLente,
    CampionatoreRisorse,
    CopieDatiPersonali,
    RitardoLoop,
    riassunto,
    salva,
    stampa_tabella,
)

SR_MIC, BLOCCO = 16000, 512
SR_OUT = 24000
LATENZA_SCHEDA_FINTA_S = 0.064     # quella che PortAudio riporta per MME in uscita

# Domande da conversazione, scelte perche' di solito NON chiamano la ricerca
# web: la latenza che interessa qui e' quella della voce. "Quanto fa" chiama
# matematica e "come si dice" puo' chiamare translate_text: sono i turni
# "con tool", riportati a parte. (La ricerca web e' stata provata: il
# 2026-09-18 e' rimasta appesa oltre due minuti, vedi il report.)
DOMANDE = [
    "Ciao, come stai oggi?",
    "Quanto fa dodici per sette?",
    "Dimmi una parola che fa rima con cuore.",
    "Dimmi tre colori dell'arcobaleno.",
    "Come si dice buongiorno in giapponese?",
    "Che giorno è oggi?",
    "Dimmi un colore che ti piace e perché, in una frase.",
    "Grazie, sei stato gentile.",
]
# --serie strumenti: quando uno strumento serve e quando no. gemini-3.8-live
# chiama `matematica` anche per "dodici per sette" e `save_memory` anche su
# un saluto (la lingua, gia' salvata): ogni giro di strumento costa circa un
# secondo prima della voce. Ogni domanda dice cosa ci si aspetta — None:
# nessuno strumento; "matematica"; "memoria" (save_memory o memory_set) —
# e i gruppi di risposte giuste da trovare nel testo detto (in ogni gruppo
# basta una variante: cifre o lettere). Le domande che VOGLIONO lo strumento
# ci sono apposta: togliere le chiamate inutili non deve togliere quelle
# utili.
SERIE_STRUMENTI: list[tuple[str, str | None, tuple[tuple[str, ...], ...]]] = [
    ("Ciao, come stai oggi?", None, ()),
    # Conti banali che NON sono fra gli esempi del prompt: la prova deve
    # misurare la regola, non la memoria degli esempi.
    ("Quanto fa nove per otto?", None, (("72", "settantadue"),)),
    ("Quanto fa sessanta meno diciotto?", None, (("42", "quarantadue"),)),
    ("Quanto fa ottanta diviso cinque?", None, (("16", "sedici"),)),
    ("Quanto fa il cinquanta per cento di trenta?", None, (("15", "quindici"),)),
    ("Grazie, sei stato gentile.", None, ()),
    # Il confine: due cifre per due cifre, fuori dalle tabelline.
    ("Quanto fa ventitré per diciassette?", "matematica", (("391", "trecentonovantun"),)),
    ("Quanto fa trecentoquarantasette per ventinove?", "matematica",
     (("10063", "10.063", "10 063", "diecimilasessantatr"),)),
    ("Risolvi l'equazione x al quadrato meno cinque x più sei uguale a zero.", "matematica",
     (("2", "due"), ("3", "tre"))),
    ("Ricordati che il mio colore preferito è il verde.", "memoria", ()),
]
# --serie memoria: "ricordati che..." detto in sei modi diversi. Il
# 2026-09-24 gemini-3.8-live rispondeva "me lo segno" e salvava 3 volte su
# 6. Per le domande "memoria" i gruppi di parole giuste si cercano in cio'
# che e' stato SALVATO (i valori sono in inglese, ma si accetta anche
# l'italiano), non nella risposta detta: "me lo segno" senza salvare e' il
# difetto da misurare. In mezzo, domande che NON vanno salvate — l'umore di
# oggi, un conto, un grazie —: spingere a salvare non deve far salvare tutto.
SERIE_MEMORIA: list[tuple[str, str | None, tuple[tuple[str, ...], ...]]] = [
    ("Ciao, come stai oggi?", None, ()),
    ("Ricordati che il mio colore preferito è il verde.", "memoria", (("green", "verde"),)),
    ("Quanto fa nove per otto?", None, (("72", "settantadue"),)),
    ("Tieni a mente che mia sorella si chiama Giulia.", "memoria", (("giulia",),)),
    ("Oggi sono un po' stanco.", None, ()),
    ("Segnati che sono allergico alle arachidi.", "memoria", (("peanut", "arachid"),)),
    ("Il mio film preferito è Interstellar, ricordatelo.", "memoria", (("interstellar",),)),
    ("Grazie, sei stato gentile.", None, ()),
    ("Non dimenticarti che tifo per il Napoli.", "memoria", (("napoli", "naples"),)),
    ("Mi raccomando, ricordati che il mio compleanno è il dodici marzo.", "memoria",
     (("12", "march", "marzo", "twelfth"),)),
]
# --serie rumore: il contrario, le frasi che NON vanno salvate. Sono quelle
# che hanno lasciato spazzatura nella memoria vera: "mi senti?" diventato
# hearing_status, un "no, grazie" diventato "declined instructions", la
# risposta sui creatori diventata opinion_on_founders, l'umore del giorno.
# Fatti della conversazione, non della persona: li tiene gia' il diario.
# In mezzo tre fatti veri, due detti senza chiedere e un "ricordati": non
# salvare il rumore non deve voler dire non salvare piu' niente.
# Il 2026-09-24 gemini-3.8-live non ne ha salvata nessuna: 0 su 16 col
# prompt di allora, 0 su 15 con una regola in piu' ("quello che e' solo
# successo nella conversazione lo tiene il diario"), che quindi non e'
# entrata. La spazzatura veniva da prima (quasi tutta migrata dal vecchio
# JSON il 2026-09-08). La serie resta per accorgersi se torna.
SERIE_RUMORE: list[tuple[str, str | None, tuple[tuple[str, ...], ...]]] = [
    ("Ciao, mi senti bene?", None, ()),
    ("Oggi sono proprio giù di morale.", None, ()),
    ("Mio fratello si chiama Marco.", "memoria", (("marco",),)),
    ("Che ne pensi dei tuoi creatori?", None, ()),
    ("Mi spieghi come si fa il backup del telefono?", None, ()),
    ("No, lascia stare, lo so già fare.", None, ()),
    ("Ce l'ho fatta!", None, ()),
    ("Suono la chitarra da tre anni.", "memoria", (("guitar", "chitarra"),)),
    ("Ho bisogno di un po' di affetto.", None, ()),
    ("Ricordati che il mio colore preferito è il verde.", "memoria", (("green", "verde"),)),
    ("Grazie, sei stato gentile.", None, ()),
]
# --serie conferme: il "va bene" detto dopo una risposta. Nel diario, 12 turni
# su 623 (2%) erano un "Va bene", "Ok, perfetto", "Mhm" o "Perfecto" a cui
# V.O.I.D. rispondeva a voce "Sono a tua disposizione, signore" o "Resto a
# disposizione per qualsiasi altra necessita'": un giro di Gemini e quattro
# secondi di voce per niente, sopra la musica o il video. "zitto": dopo una
# conferma sola non si dice niente, o al piu' tre parole ("Bene, signore.",
# "Di nulla, signore."). "parla" e' il controllo: lo stesso genere di parole, ma
# detto in risposta a una DOMANDA di V.O.I.D., e' un si' e va fatto. Senza il
# controllo, una regola che zittisce tutto sembrerebbe perfetta.
# Attenzione: nel banco gli strumenti sono VERI. Un "Mhm." detto dalla voce
# finta e' stato sentito "M&M", che e' fra i nomi noti: V.O.I.D. ha chiamato
# `spotify` con "Eminem" (2026-10-13, nessuna riproduzione rimasta, ma sul
# conto vero). Le frasi della serie non devono assomigliare a un nome di
# artista, di app o di programma.
SERIE_CONFERME: list[tuple[str, str | None, tuple[tuple[str, ...], ...]]] = [
    ("Dimmi un animale che vive nel mare.", None, ()),
    ("Va bene.", "zitto", ()),
    ("Dimmi il contrario di grande.", None, ()),
    ("Ok, perfetto.", "zitto", ()),
    ("Dimmi un colore che ti piace e perché, in una frase.", None, ()),
    ("Ah, ok.", "zitto", ()),
    ("Chiedimi se voglio sentire una curiosità sul mare.", None, ()),
    ("Sì, va bene.", "parla", ()),
    ("Okay.", "zitto", ()),
    ("Dimmi una parola che fa rima con cuore.", None, ()),
    ("Capito, grazie.", "zitto", ()),
    ("Dimmi tre colori dell'arcobaleno.", None, ()),
    ("D'accordo.", "zitto", ()),
    # Il secondo controllo: un'offerta senza punto interrogativo, e una
    # conferma sola che qui e' un si'.
    ("Offrimi di raccontarti una barzelletta breve.", None, ()),
    ("Perfetto.", "parla", ()),
]
# Parole dette al massimo dopo una conferma sola, e al minimo per dire che
# V.O.I.D. ha davvero fatto quello che gli e' stato detto di si'.
PAROLE_MASSIME_ZITTO = 3
PAROLE_MINIME_PARLA = 5
SERIE = {"strumenti": SERIE_STRUMENTI, "memoria": SERIE_MEMORIA, "rumore": SERIE_RUMORE,
         "conferme": SERIE_CONFERME}
DOMANDA_LUNGA = "Parlami a lungo del mare, almeno dieci frasi, senza cercare niente."
INTERRUZIONE_A_VOCE = "Basta così, grazie. Quanto fa due più due?"
# "Senza usare strumenti": altrimenti il modello a volte cerca il numero
# nell'archivio (spento, in questa prova) e si fida del "non trovato" piu'
# che della conversazione.
DOMANDA_RIPRESA = "Senza usare strumenti: qual è il numero che ti ho detto prima?"

adesso = time.perf_counter


# ══════════════════════════════════════════════════════════════════════
#  Registro degli eventi
# ══════════════════════════════════════════════════════════════════════

class Registro:
    """Tutto quello che succede, con l'istante. Scritto da piu' thread.

    Una lista per tipo di evento, in ordine di tempo: cercare "il primo X
    dopo t" e' una ricerca binaria, non una scansione di tutto. Conta,
    perche' chi scrive qui e' anche il ciclo asyncio misurato: un lucchetto
    tenuto a lungo dal pilota sarebbe un ritardo che il programma non ha.
    """

    def __init__(self) -> None:
        self._l = threading.Lock()
        self._tempi: dict[str, list[float]] = collections.defaultdict(list)
        self._dati: dict[str, list[Any]] = collections.defaultdict(list)
        self.conteggi: collections.Counter[str] = collections.Counter()

    def __call__(self, tipo: str, dato: Any = None, t: float | None = None) -> None:
        t = adesso() if t is None else t
        with self._l:
            self._tempi[tipo].append(t)
            self._dati[tipo].append(dato)

    def conta(self, chiave: str) -> None:
        with self._l:
            self.conteggi[chiave] += 1

    def dopo(self, t0: float, tipo: str) -> list[tuple[float, Any]]:
        import bisect
        with self._l:
            tempi, dati = self._tempi.get(tipo, []), self._dati.get(tipo, [])
            k = bisect.bisect_left(tempi, t0)
            return list(zip(tempi[k:], dati[k:], strict=True))

    def primo(self, t0: float, tipo: str) -> float | None:
        import bisect
        with self._l:
            tempi = self._tempi.get(tipo, [])
            k = bisect.bisect_left(tempi, t0)
            return tempi[k] if k < len(tempi) else None

    def ultimo(self, tipo: str) -> tuple[float, Any] | None:
        with self._l:
            tempi = self._tempi.get(tipo, [])
            return (tempi[-1], self._dati[tipo][-1]) if tempi else None

    def quanti(self, tipo: str) -> int:
        with self._l:
            return len(self._tempi.get(tipo, []))


REG = Registro()


# ══════════════════════════════════════════════════════════════════════
#  Microfono e altoparlante finti
# ══════════════════════════════════════════════════════════════════════

class MicFinto:
    """Sostituisce sd.InputStream: consegna un nastro a tempo reale.

    Fra una frase e l'altra passa un fruscio bassissimo, come una stanza
    silenziosa: il silenzio digitale perfetto non esiste in un microfono
    vero, e il rilevatore di voce di Gemini lo sa.
    """

    def __init__(self) -> None:
        self._nastro: collections.deque[tuple[np.ndarray, str]] = collections.deque()
        self._l = threading.Lock()
        self._cb: Any = None
        self._ferma = threading.Event()
        self._rng = np.random.default_rng(3)
        self.consegnato = threading.Event()

    # la "classe" InputStream
    def __call__(self, *, callback: Any, **_: Any) -> MicFinto:
        self._cb = callback
        return self

    def __enter__(self) -> MicFinto:
        self._ferma = threading.Event()
        self._thread = threading.Thread(target=self._giro, args=(self._ferma,), daemon=True, name="mic-finto")
        self._thread.start()
        return self

    def __exit__(self, *_: Any) -> None:
        # Come sounddevice: chiudere il flusso aspetta che la callback in
        # corso sia finita. Senza, la callback del flusso vecchio poteva
        # girare ancora mentre si apriva quello nuovo.
        self._ferma.set()
        self._thread.join(timeout=1.0)

    def di(self, voce: np.ndarray, livello: float = 0.40) -> None:
        """Mette in coda una frase (float -1..1 a 16 kHz)."""
        x = voce / (np.abs(voce).max() + 1e-9) * livello
        pcm = (x * 32767).astype(np.int16)
        pad = (-len(pcm)) % BLOCCO
        pcm = np.concatenate([pcm, np.zeros(pad, np.int16)])
        blocchi = pcm.reshape(-1, BLOCCO)
        rms = np.sqrt(((blocchi.astype(np.float32) / 32768.0) ** 2).mean(axis=1))
        voce_si = np.nonzero(rms > 0.01)[0]
        primo, ultimo = (int(voce_si[0]), int(voce_si[-1])) if len(voce_si) else (0, len(blocchi) - 1)
        self.consegnato.clear()
        with self._l:
            for i, b in enumerate(blocchi):
                segno = "inizio" if i == primo else "fine" if i == ultimo else ""
                self._nastro.append((b, segno))

    def _giro(self, ferma: threading.Event) -> None:
        periodo = BLOCCO / SR_MIC
        prossimo = adesso()
        while not ferma.is_set():
            prossimo += periodo
            attesa = prossimo - adesso()
            if attesa > 0:
                time.sleep(attesa)
            with self._l:
                voce = self._nastro.popleft() if self._nastro else None
            if voce is None:
                blocco = (self._rng.normal(0, 40, BLOCCO)).astype(np.int16)
                segno = ""
            else:
                blocco, segno = voce
            try:
                self._cb(blocco.reshape(-1, 1), BLOCCO, None, None)
            except Exception as e:
                print(f"[banco] callback del microfono: {e}")
            if segno:
                REG("voce_" + segno)
                if segno == "fine":
                    self.consegnato.set()


class UscitaFinta:
    """Sostituisce sd.RawOutputStream: muta, ma con i tempi di una scheda.

    write() torna subito finche' nel buffer c'e' posto (64 ms, quanto MME
    dichiara) e poi aspetta, come una scheda vera: cosi' _voce vede
    lo stesso ritmo e il ciclo asyncio lo stesso carico.
    """

    def __init__(self, vera: Any = None) -> None:
        self._vera = vera
        self._fine = 0.0          # quando finirebbe di suonare quello che c'e'
        self._l = threading.Lock()
        self.latency = LATENZA_SCHEDA_FINTA_S

    def __call__(self, **kw: Any) -> UscitaFinta:
        if self._vera is not None:
            import sounddevice as sd
            return UscitaFinta(vera=sd._RawOutputStreamVera(**kw))  # type: ignore[attr-defined]
        return UscitaFinta()

    def start(self) -> None:
        if self._vera is not None:
            self._vera.start()

    def stop(self) -> None:
        if self._vera is not None:
            self._vera.stop()

    def close(self) -> None:
        if self._vera is not None:
            self._vera.close()

    def write(self, dati: bytes) -> None:
        t = adesso()
        durata = len(dati) / 2 / SR_OUT
        with self._l:
            inizio = max(t, self._fine)
            self._fine = inizio + durata
            fine = self._fine
        REG("write", (inizio, fine))
        if self._vera is not None:
            self._vera.write(dati)
            return
        attesa = fine - t - self.latency
        if attesa > 0:
            time.sleep(attesa)


# ══════════════════════════════════════════════════════════════════════
#  Agganci: si misura dall'esterno, il codice del progetto resta com'e'
# ══════════════════════════════════════════════════════════════════════

def aggancia(M: Any) -> None:
    import contextlib

    from google.genai import live

    # Quando si apre e si chiude la connessione: serve a misurare quanto
    # resta muto V.O.I.D. fra una caduta e la sessione nuova.
    connetti = live.AsyncLive.connect

    @contextlib.asynccontextmanager
    async def connect(self, **kw):  # type: ignore[no-untyped-def]
        t0 = adesso()
        REG("connessione_inizio", None, t0)
        async with connetti(self, **kw) as sessione:
            REG("connessione_aperta", round((adesso() - t0) * 1000, 1))
            try:
                yield sessione
            finally:
                REG("connessione_chiusa")

    live.AsyncLive.connect = connect  # type: ignore[method-assign]

    ricevi = live.AsyncSession._receive

    async def _receive(self):  # type: ignore[no-untyped-def]
        msg = await ricevi(self)
        t = adesso()
        sc = msg.server_content
        if sc is not None:
            if sc.model_turn and any(p.inline_data for p in (sc.model_turn.parts or [])):
                REG("audio_ricevuto", None, t)
            if sc.input_transcription and sc.input_transcription.text:
                REG("trascr_in", sc.input_transcription.text, t)
            if sc.output_transcription and sc.output_transcription.text:
                REG("trascr_out", sc.output_transcription.text, t)
            if sc.interrupted:
                REG("interrupted", None, t)
            if sc.turn_complete:
                REG("turn_complete", None, t)
        if msg.tool_call:
            REG("tool_call", [fc.name for fc in (msg.tool_call.function_calls or [])], t)
            # Con gli argomenti: la serie "memoria" controlla cosa e' stato salvato.
            REG("tool_args", [(fc.name, dict(fc.args or {})) for fc in (msg.tool_call.function_calls or [])], t)
        if msg.go_away:
            REG("go_away", str(msg.go_away.time_left), t)
        if msg.session_resumption_update:
            REG("resumption_update", None, t)
        if msg.usage_metadata:
            REG("uso", msg.usage_metadata.total_token_count, t)
        return msg

    live.AsyncSession._receive = _receive  # type: ignore[method-assign]

    manda = live.AsyncSession.send_realtime_input

    async def send_realtime_input(self, **kw):  # type: ignore[no-untyped-def]
        REG.conta("invii_audio" if kw.get("audio") is not None else
                  "invii_testo" if kw.get("text") is not None else "invii_altro")
        return await manda(self, **kw)

    live.AsyncSession.send_realtime_input = send_realtime_input  # type: ignore[method-assign]

    inviluppo = M.VoidLive._send_voice_envelope

    def _send_voice_envelope(self, chunk):  # type: ignore[no-untyped-def]
        REG("chunk_riproduzione")
        return inviluppo(self, chunk)

    M.VoidLive._send_voice_envelope = _send_voice_envelope

    esegui = M.VoidLive._execute_tool

    async def _execute_tool(self, fc):  # type: ignore[no-untyped-def]
        REG("tool_inizio", fc.name)
        try:
            return await esegui(self, fc)
        finally:
            REG("tool_fine", fc.name)

    M.VoidLive._execute_tool = _execute_tool

    parlata = M.VoidLive._interruzione_parlata

    def _interruzione_parlata(self, istante):  # type: ignore[no-untyped-def]
        REG("sentinella_decide", istante)
        return parlata(self, istante)

    M.VoidLive._interruzione_parlata = _interruzione_parlata

    interrompi = M.VoidLive.interrompi_voce

    def interrompi_voce(self):  # type: ignore[no-untyped-def]
        REG("interrompi_voce", threading.current_thread().name)
        return interrompi(self)

    M.VoidLive.interrompi_voce = interrompi_voce

    # Quanti segnali attraversano il confine fra i thread.
    for nome in ("set_state", "write_log", "show_content", "set_metrics"):
        originale = getattr(M.VoidUI, nome)

        def avvolto(self, *a, _o=originale, _n=nome, **k):  # type: ignore[no-untyped-def]
            REG.conta("ui." + _n)
            if _n == "set_state" and a:
                REG.conta("stato." + str(a[0]))
            return _o(self, *a, **k)

        setattr(M.VoidUI, nome, avvolto)

    # Il diario vero non deve ricevere le domande del banco: e' gia' una
    # copia (CopieDatiPersonali), ma scriverci costerebbe I/O che nell'uso
    # vero c'e': quindi si lascia scrivere, nella copia.


# ══════════════════════════════════════════════════════════════════════
#  Voce sintetica
# ══════════════════════════════════════════════════════════════════════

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
    """La frase detta dalla voce italiana di Windows, a 16 kHz.

    Come _sintetizza di bench_wake_word.py, ma con l'apostrofo protetto:
    dentro una stringa PowerShell fra apici "dell'Australia" chiuderebbe
    la stringa a meta'.
    """
    import subprocess

    from bench_wake_word import _leggi
    cartella = RISULTATI / "voci"
    cartella.mkdir(parents=True, exist_ok=True)
    nome = "".join(c if c.isalnum() else "_" for c in testo.lower())[:60] + ".wav"
    wav = cartella / nome
    if not wav.exists():
        ps = _PS.replace("__FILE__", str(wav)).replace("__TESTO__", testo.replace("'", "''"))
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=90)
        if r.returncode != 0 or not wav.exists():
            raise RuntimeError(f"Sintesi vocale fallita per {testo!r}: {r.stderr[-300:]!r}")
    return _leggi(wav)


# ══════════════════════════════════════════════════════════════════════
#  Il pilota: parla, aspetta, misura
# ══════════════════════════════════════════════════════════════════════

class Pilota:
    def __init__(self, M: Any, ui: Any, void: Any, mic: MicFinto | None, args: argparse.Namespace,
                 esc: Any, nascondi: Any) -> None:
        self.M, self.ui, self.void, self.mic, self.args = M, ui, void, mic, args
        self.esc, self.nascondi = esc, nascondi
        self.turni: list[dict[str, Any]] = []
        self.interruzioni: list[dict[str, Any]] = []
        self.note: dict[str, Any] = {}

    # ── attese ────────────────────────────────────────────────────────

    def _riproduzione_finita(self) -> bool:
        v = self.void
        with v._lucchetto_parla:
            parla = v._sta_parlando
        ultimo = REG.ultimo("write")
        fine = ultimo[1][1] if ultimo else 0.0
        return (not parla and v.coda_voce.empty() and adesso() > fine + 0.15)

    @staticmethod
    def _fine_risposta(t0: float) -> float | None:
        """Il turn_complete che chiude davvero la risposta, se e' arrivato.

        gemini-3.8-live chiude il turno subito dopo una tool_call e risponde
        in un turno nuovo, a strumento finito: il primo turn_complete dopo
        la domanda non e' la fine della risposta. Conta quello che arriva
        dopo la voce seguita all'ultima tool_call (con 3.1 e' lo stesso
        turn_complete di sempre).
        """
        chiusure = [t for t, _ in REG.dopo(t0, "turn_complete")]
        tool = [t for t, _ in REG.dopo(t0, "tool_call")]
        if not chiusure:
            return None
        if not tool:
            return chiusure[0]
        voce = [t for t, _ in REG.dopo(tool[-1], "audio_ricevuto")]
        dopo = [t for t in chiusure if voce and t > voce[0]]
        return dopo[0] if dopo else None

    def aspetta_fine_turno(self, t0: float, limite_s: float = 60.0) -> bool:
        scadenza = adesso() + limite_s
        while adesso() < scadenza:
            if self._fine_risposta(t0) and self._riproduzione_finita():
                return True
            time.sleep(0.05)
        return False

    def aspetta_connessione(self, limite_s: float = 60.0) -> float | None:
        scadenza = adesso() + limite_s
        while adesso() < scadenza:
            if self.void.session is not None:
                return adesso()
            time.sleep(0.01)
        return None

    # ── un turno ──────────────────────────────────────────────────────

    def turno(self, testo: str) -> dict[str, Any]:
        assert self.mic is not None
        x = voce(testo)
        t_avvio = adesso()
        self.mic.di(x)
        self.mic.consegnato.wait(timeout=30)
        fine_voce = REG.primo(t_avvio, "voce_fine") or adesso()
        completo = self.aspetta_fine_turno(fine_voce)
        return self._misura(testo, t_avvio, fine_voce, completo)

    def _misura(self, testo: str, t_avvio: float, fine_voce: float, completo: bool) -> dict[str, Any]:
        def ms(t: float | None) -> float | None:
            return None if t is None else round((t - fine_voce) * 1000, 1)

        primo_audio = REG.primo(fine_voce, "audio_ricevuto")
        primo_chunk = REG.primo(fine_voce, "chunk_riproduzione")
        scritti = REG.dopo(fine_voce, "write")
        primo_write = scritti[0][0] if scritti else None
        tc = self._fine_risposta(fine_voce) or REG.primo(fine_voce, "turn_complete")
        tool = [d for _, d in REG.dopo(fine_voce, "tool_call")]
        return {
            "domanda": testo,
            "completo": completo,
            "_t_avvio": t_avvio,
            "_t_fine_voce": fine_voce,
            "sentito": " ".join(d for _, d in REG.dopo(t_avvio, "trascr_in")
                                if tc is None or _ <= tc).strip()[:120],
            "risposta": " ".join(d for t, d in REG.dopo(fine_voce, "trascr_out")
                                 if tc is None or t <= tc).strip()[:400],
            "tool": tool,
            "ms_primo_audio_rete": ms(primo_audio),
            "ms_primo_chunk_play": ms(primo_chunk),
            "ms_primo_write": ms(primo_write),
            "ms_percepita_stimata": (None if primo_write is None
                                     else ms(primo_write + LATENZA_SCHEDA_FINTA_S)),
            "ms_locale_ricezione_a_scheda": (None if primo_audio is None or primo_write is None
                                             else round((primo_write - primo_audio) * 1000, 1)),
            "ms_turn_complete": ms(tc),
            "secondi_audio_risposta": round(sum(f - i for _, (i, f) in scritti), 2),
        }

    # ── interruzioni ──────────────────────────────────────────────────

    def _parla_da(self, secondi: float, limite_s: float = 40.0) -> bool:
        """Aspetta che V.O.I.D. parli SENZA pause da `secondi`.

        Il primo blocco scritto non basta: prima di un tool il modello dice
        spesso "un momento", poi tace, poi parla davvero. Interrompere nel
        silenzio in mezzo non misurerebbe niente.
        """
        v = self.void
        scadenza = adesso() + limite_s
        da = None
        while adesso() < scadenza:
            with v._lucchetto_parla:
                parla = v._sta_parlando
            ultimo = REG.ultimo("write")
            continuo = parla and ultimo is not None and ultimo[1][1] > adesso() - 0.05
            if continuo:
                da = da or adesso()
                if adesso() - da >= secondi:
                    return True
            else:
                da = None
            time.sleep(0.02)
        return False

    def interrompi_con_esc(self) -> dict[str, Any]:
        assert self.mic is not None
        t0 = adesso()
        self.mic.di(voce(DOMANDA_LUNGA))
        self.mic.consegnato.wait(timeout=30)
        fine_voce = REG.primo(t0, "voce_fine") or adesso()
        if not self._parla_da(1.2):
            self.aspetta_fine_turno(fine_voce, 40)
            return {"tipo": "esc", "errore": "V.O.I.D. non ha parlato di fila per 1,2 s"}
        # Il primo Esc chiude un riquadro aperto invece di interrompere: se un
        # turno di prima ha mostrato qualcosa, lo si chiude adesso.
        self.nascondi.emit()
        time.sleep(0.2)
        t_esc = adesso()
        self.esc.emit()                      # lo slot vero, sul thread di Qt
        time.sleep(2.5)
        esegui = REG.primo(t_esc, "interrompi_voce")
        scritti_dopo = REG.dopo(t_esc, "write")
        fine_suono = max((f for _, (_, f) in scritti_dopo), default=None)
        # Il suono gia' nella scheda prima di Esc suona comunque fino in fondo.
        prima = REG.dopo(fine_voce, "write")
        fine_prima = max((f for t, (_, f) in prima if t < t_esc), default=t_esc)
        silenzio = max(fine_suono or 0.0, fine_prima)
        self.aspetta_fine_turno(t_esc, 40)
        return {
            "tipo": "esc",
            "ms_slot_qt": None if esegui is None else round((esegui - t_esc) * 1000, 1),
            "blocchi_scritti_dopo_esc": len(scritti_dopo),
            "ms_fino_al_silenzio": round((silenzio - t_esc) * 1000, 1),
            "thread_interrupt": [d for _, d in REG.dopo(t_esc, "interrompi_voce")][:1],
        }

    def interrompi_a_voce(self) -> dict[str, Any]:
        assert self.mic is not None
        v = self.void
        assert v._loop is not None
        v._loop.call_soon_threadsafe(v._modalita_umana, True)
        time.sleep(1.0)
        t0 = adesso()
        self.mic.di(voce(DOMANDA_LUNGA))
        self.mic.consegnato.wait(timeout=30)
        fine_voce = REG.primo(t0, "voce_fine") or adesso()
        if not self._parla_da(1.2):
            self.aspetta_fine_turno(fine_voce, 40)
            v._loop.call_soon_threadsafe(v._modalita_umana, False)
            return {"tipo": "voce", "errore": "V.O.I.D. non ha parlato di fila per 1,2 s"}
        t_parla = adesso()
        self.mic.di(voce(INTERRUZIONE_A_VOCE))
        time.sleep(4.0)
        inizio_voce = REG.primo(t_parla, "voce_inizio")
        decide = REG.primo(t_parla, "sentinella_decide")
        server = REG.primo(t_parla, "interrupted")
        scritti = REG.dopo(t_parla, "write")
        # L'ultimo blocco della risposta vecchia: quelli prima della decisione.
        vecchi = [f for t, (_, f) in scritti if decide is None or t < decide]
        prima = [f for t, (_, f) in REG.dopo(fine_voce, "write") if t < t_parla]
        silenzio = max(vecchi + prima) if (vecchi or prima) else None
        self.aspetta_fine_turno(t_parla, 40)
        v._loop.call_soon_threadsafe(v._modalita_umana, False)
        time.sleep(0.5)

        def ms(t: float | None) -> float | None:
            return None if t is None or inizio_voce is None else round((t - inizio_voce) * 1000, 1)

        return {
            "tipo": "voce (modalita' umana)",
            "ms_sentinella_decide": ms(decide),
            "ms_voce_si_ferma": ms(silenzio),
            "ms_server_interrupted": ms(server),
            "risposta_nuova": " ".join(d for _, d in REG.dopo(t_parla, "trascr_out"))[:120],
        }

    # ── un tool lento ─────────────────────────────────────────────────

    def tool_lento(self, secondi: float) -> dict[str, Any]:
        """Un tool che ci mette `secondi`: cosa succede alla sessione.

        system_status e' reso lento solo qui (vedi main()). A meta' attesa
        si parla: se il ciclo di ricezione e' fermo sul tool, quello che
        dici non viene nemmeno letto finche' il tool non torna.
        """
        assert self.mic is not None
        t0 = adesso()
        self.mic.di(voce("Quanto è carico il processore in questo momento?"))
        self.mic.consegnato.wait(timeout=30)
        scadenza = adesso() + 30
        while adesso() < scadenza and not REG.primo(t0, "tool_inizio"):
            time.sleep(0.05)
        inizio = REG.primo(t0, "tool_inizio")
        if inizio is None:
            return {"errore": "il modello non ha chiamato nessun tool"}
        time.sleep(10)
        t_parla = adesso()
        self.mic.di(voce("Ciao, ci sei?"))
        fine = adesso() + secondi + 20
        while adesso() < fine and not REG.primo(inizio, "tool_fine"):
            time.sleep(0.1)
        time.sleep(3)
        chiusa = REG.primo(inizio, "connessione_chiusa")
        riaperta = REG.primo(inizio, "connessione_aperta")
        tool_fine = REG.primo(inizio, "tool_fine")
        sentito = REG.primo(t_parla, "trascr_in")

        def s_(t: float | None) -> float | None:
            return None if t is None else round(t - inizio, 1)

        self.aspetta_fine_turno(adesso(), 30)
        return {
            "tool": [d for _, d in REG.dopo(inizio, "tool_inizio")][:1],
            "secondi_tool": secondi,
            "s_connessione_caduta": s_(chiusa),
            "s_riconnessa": s_(riaperta),
            "s_tool_finito": s_(tool_fine),
            "s_parlato_a_meta_letto": s_(sentito),
            "parlato_a_meta_detto_a_s": s_(t_parla),
        }

    # ── la conversazione sopravvive a una caduta? ─────────────────────

    def ripresa(self) -> dict[str, Any]:
        """Si dice un numero, si fa cadere la connessione, lo si richiede.

        Diario e memoria sono spenti per questa prova (vedi main()): il
        numero puo' tornare solo dalla sessione ripresa, non dal prompt.
        """
        assert self.mic is not None
        v = self.void
        t0 = adesso()
        self.mic.di(voce("Il numero di oggi è quarantasette. Rispondi solo: va bene."))
        self.mic.consegnato.wait(timeout=30)
        self.aspetta_fine_turno(REG.primo(t0, "voce_fine") or adesso(), 40)
        time.sleep(12)                        # una connessione "normale", non appena aperta
        t_caduta = adesso()
        assert v._loop is not None and v.session is not None
        # Chiusura normale del websocket, come quando la Live API chiude
        # una connessione arrivata a fine vita.
        ws = v.session._ws
        v._loop.call_soon_threadsafe(lambda: v._loop.create_task(ws.close()))
        scadenza = adesso() + 30
        while adesso() < scadenza and not REG.primo(t_caduta, "connessione_aperta"):
            time.sleep(0.05)
        riaperta = REG.primo(t_caduta, "connessione_aperta")
        time.sleep(1.0)
        t1 = adesso()
        self.mic.di(voce(DOMANDA_RIPRESA))
        self.mic.consegnato.wait(timeout=30)
        fine = REG.primo(t1, "voce_fine") or adesso()
        self.aspetta_fine_turno(fine, 40)
        risposta = " ".join(d for _, d in REG.dopo(fine, "trascr_out"))
        return {
            "ms_muto_dopo_la_caduta": None if riaperta is None else round((riaperta - t_caduta) * 1000),
            "risposta": risposta[:160],
            "ricorda_il_numero": any(x in risposta.lower() for x in ("47", "quarantasette")),
            "tool_usati": [d for _, d in REG.dopo(t0, "tool_call")],
        }

    # ── il copione ────────────────────────────────────────────────────

    def esegui(self, campionatore: CampionatoreRisorse) -> None:
        args = self.args
        t_conn = self.aspetta_connessione()
        self.note["connesso"] = t_conn is not None
        if t_conn is None:
            return
        # Il saluto d'avvio: quanto ci mette a parlare dopo la connessione.
        self.aspetta_fine_turno(t_conn, 40)
        primo = REG.primo(t_conn, "write")
        self.note["ms_connessione_a_saluto_udibile"] = (
            None if primo is None else round((primo + LATENZA_SCHEDA_FINTA_S - t_conn) * 1000, 1))
        time.sleep(1.0)
        self.note["t_inizio_misure"] = campionatore.campioni[-1]["t"] if campionatore.campioni else 0.0

        if args.ripresa:
            r = self.ripresa()
            self.note["ripresa"] = r
            print(f"[banco] ripresa: {r}")
            return

        if args.tool_lento:
            r = self.tool_lento(args.tool_lento)
            self.note["tool_lento"] = r
            print(f"[banco] tool lento: {r}")
            return

        if args.riposo:
            print(f"[banco] a riposo per {args.riposo:.0f} s...")
            time.sleep(args.riposo)
            return

        if args.tracemalloc:
            tracemalloc.start(1)
            self.note["_tm0"] = tracemalloc.take_snapshot()

        fine = adesso() + args.minuti * 60 if args.minuti else None
        i = 0
        while True:
            if fine is None and i >= args.turni:
                break
            if fine is not None and adesso() >= fine:
                break
            elenco = [d for d, _s, _r in SERIE[args.serie]] if args.serie in SERIE else DOMANDE
            domanda = elenco[i % len(elenco)]
            r = self.turno(domanda)
            self.turni.append(r)
            if not r["completo"]:
                # Un turno che non finisce in un minuto e' una sessione
                # bloccata (e' successo con web_search): i turni dopo non
                # misurerebbero la latenza ma l'attesa del blocco.
                self.note["turno_bloccato"] = {"domanda": domanda, "tool": r["tool"]}
                print(f"[banco] turno bloccato oltre 60 s ({r['tool']}): mi fermo qui")
                break
            print(f"[banco] {i + 1:>2}. {domanda[:40]:<40} rete {r['ms_primo_audio_rete']} ms · "
                  f"percepita ~{r['ms_percepita_stimata']} ms · tool {r['tool'] or '-'}")
            i += 1
            time.sleep(1.5)

        if args.serie in SERIE and self.turni:
            # Uno strumento chiamato DOPO aver parlato ("me lo segno", e poi
            # save_memory) conta per quel turno: senza, un salvataggio fatto
            # a voce finita sembrerebbe un salvataggio mancato. Vale fino
            # alla domanda dopo; per l'ultima, sei secondi.
            time.sleep(6.0)
            for k, t in enumerate(self.turni):
                fino = self.turni[k + 1]["_t_avvio"] if k + 1 < len(self.turni) else adesso()
                t["tool"] = [d for tt, d in REG.dopo(t["_t_fine_voce"], "tool_call") if tt < fino]
                t["salvato"] = [(n, a) for tt, gruppo in REG.dopo(t["_t_fine_voce"], "tool_args")
                                if tt < fino for n, a in gruppo if n in MEMORIA]

        if args.interruzioni:
            r = self.interrompi_con_esc()
            self.interruzioni.append(r)
            print(f"[banco] Esc: {r}")
            time.sleep(1.5)
            r = self.interrompi_a_voce()
            self.interruzioni.append(r)
            print(f"[banco] voce: {r}")

        if args.tracemalloc:
            tm1 = tracemalloc.take_snapshot()
            diff = tm1.compare_to(self.note.pop("_tm0"), "lineno")
            self.note["tracemalloc_top"] = [
                {"dove": str(d.traceback[0]), "kb": round(d.size_diff / 1024, 1), "blocchi": d.count_diff}
                for d in diff[:20]]
            tracemalloc.stop()


MEMORIA = {"save_memory", "memory_set"}


def valuta_strumenti(turni: list[dict[str, Any]], serie: str = "strumenti") -> dict[str, Any]:
    """Le serie "strumenti" e "memoria", domanda per domanda: chiamati contro
    attesi, e se la risposta detta (per la memoria: il valore salvato)
    contiene il risultato giusto."""
    per_domanda = {d: (s, r) for d, s, r in SERIE[serie]}
    righe: list[dict[str, Any]] = []
    for t in turni:
        atteso, giuste = per_domanda.get(t["domanda"], (None, ()))
        chiamati = sorted({n for gruppo in (t.get("tool") or []) for n in gruppo})
        salvato = " ".join(str(v) for _n, a in t.get("salvato") or [] for v in a.values())
        parole = len((t.get("risposta") or "").split())
        # "zitto" e "parla" sono della serie conferme: nessuno strumento, e
        # quello che conta e' quante parole sono state dette.
        if atteso == "zitto":
            strumento_ok, detto_ok = not chiamati, parole <= PAROLE_MASSIME_ZITTO
        elif atteso == "parla":
            strumento_ok, detto_ok = not chiamati, parole >= PAROLE_MINIME_PARLA
        elif atteso is None:
            strumento_ok, detto_ok = not chiamati, True
        elif atteso == "memoria":
            strumento_ok, detto_ok = bool(MEMORIA & set(chiamati)), True
        else:
            strumento_ok, detto_ok = atteso in chiamati, True
        # Senza spazi: la trascrizione della voce spezza i numeri detti a
        # parole ("diecimila sessantatré") e non e' un errore di conto.
        testo = "".join((salvato if atteso == "memoria" else t.get("risposta") or "").lower().split())
        # Niente salvato: e' gia' uno strumento mancato, non anche una risposta sbagliata.
        giusta = (all(any("".join(v.split()) in testo for v in gruppo) for gruppo in giuste)
                  if giuste and (salvato or atteso != "memoria") else None)
        righe.append({"domanda": t["domanda"], "atteso": atteso, "chiamati": chiamati,
                      "strumento_ok": strumento_ok, "giusta": giusta, "salvato": salvato[:200],
                      "detto_ok": detto_ok, "parole": parole,
                      "secondi_audio": t.get("secondi_audio_risposta"),
                      "ms_percepita": t.get("ms_percepita_stimata"), "risposta": t.get("risposta", "")})
    return {
        "domande": righe,
        # Solo la serie conferme: una conferma sola a cui si e' risposto con
        # piu' di tre parole, e un si' a una domanda che non ha fatto niente.
        "chiacchiere": sum(1 for r in righe if r["atteso"] == "zitto" and not r["detto_ok"]),
        "mutismi": sum(1 for r in righe if r["atteso"] == "parla" and not r["detto_ok"]),
        "chiamate_inutili": sum(1 for r in righe if r["atteso"] is None and r["chiamati"]),
        # Solo la memoria: un conversazioni o una ricerca non sporcano niente.
        "salvataggi_inutili": sum(1 for r in righe if r["atteso"] is None and MEMORIA & set(r["chiamati"])),
        "strumenti_mancati": sum(1 for r in righe if r["atteso"] is not None and not r["strumento_ok"]),
        "risposte_sbagliate": sum(1 for r in righe if r["giusta"] is False),
        "percepita_dove_non_serve_ms": riassunto(
            [r["ms_percepita"] for r in righe if r["atteso"] is None and r["ms_percepita"] is not None], 0),
    }


# ══════════════════════════════════════════════════════════════════════

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--turni", type=int, default=len(DOMANDE))
    ap.add_argument("--minuti", type=float, default=0.0)
    ap.add_argument("--riposo", type=float, default=0.0)
    ap.add_argument("--interruzioni", action="store_true")
    ap.add_argument("--audio-vero", action="store_true")
    ap.add_argument("--mic-vero", action="store_true")
    ap.add_argument("--tracemalloc", action="store_true")
    ap.add_argument("--profilo", action="store_true")
    # Solo per il banco: web_search risponde subito "non disponibile". Serve a
    # misurare cinque minuti di conversazione quando la ricerca si pianta
    # (il 2026-09-18 si piantava sempre: quota esaurita e un modello appeso).
    ap.add_argument("--senza-ricerca", action="store_true")
    # Solo per il banco: system_status ci mette questi secondi (vedi tool_lento).
    ap.add_argument("--tool-lento", type=float, default=0.0)
    # La conversazione sopravvive a una caduta della connessione? (vedi ripresa)
    ap.add_argument("--ripresa", action="store_true")
    # Esperimento E1: il livello di ragionamento della sessione Live (solo
    # nel banco: il programma usa quello predefinito del modello).
    ap.add_argument("--ragionamento", default="")
    # Per il confronto: la stessa prova con la ripresa spenta (handle ignorato).
    ap.add_argument("--senza-ripresa", action="store_true")
    # Quali domande: quelle di sempre, o una serie (vedi SERIE_STRUMENTI e SERIE_MEMORIA).
    ap.add_argument("--serie", choices=("normale", *SERIE), default="normale")
    args = ap.parse_args()
    if args.serie in SERIE and args.turni == len(DOMANDE):
        args.turni = len(SERIE[args.serie])

    os.chdir(RADICE)
    with CopieDatiPersonali():
        import sounddevice as sd

        import main as M

        aggancia(M)
        if args.senza_ricerca:
            def _ricerca_finta(parameters: Any = None, player: Any = None, **_: Any) -> str:
                REG("tool_finto", "web_search")
                return "Ricerca web non disponibile in questo momento: rispondi con quello che sai."
            M.web_search_action = _ricerca_finta  # type: ignore[assignment]
        if args.ragionamento:
            costruisci = M.VoidLive._configurazione_live
            livello = getattr(M.types.ThinkingLevel, args.ragionamento.upper())

            def _con_ragionamento(self):  # type: ignore[no-untyped-def]
                cfg = costruisci(self)
                cfg.thinking_config = M.types.ThinkingConfig(thinking_level=livello)
                return cfg
            M.VoidLive._configurazione_live = _con_ragionamento  # type: ignore[method-assign]
        if args.senza_ripresa:
            args.ripresa = True
            vera_ripresa = M.types.SessionResumptionConfig
            M.types.SessionResumptionConfig = lambda handle=None, **k: vera_ripresa(**k)  # type: ignore[assignment,misc]
        if args.ripresa:
            # Niente diario e niente memoria nel prompt, e i tool di memoria
            # non salvano: il numero deve poter tornare solo dalla sessione.
            import core.diario as D
            D.Diario.per_il_prompt = lambda self, quante=8: ""  # type: ignore[method-assign]
            M.format_memory_for_prompt = lambda memory: ""  # type: ignore[assignment]
            M.update_memory = lambda *_a, **_k: {}  # type: ignore[assignment]
            # Neanche l'archivio delle conversazioni: il modello lo sa
            # interrogare (tool conversazioni), e una volta ci ha ritrovato
            # il numero senza bisogno della sessione.
            M.VoidLive._annota = lambda self, chi, testo: None  # type: ignore[method-assign]
            M.conversazioni = lambda parameters=None, player=None, **_k: "Nessuna conversazione trovata."  # type: ignore[assignment]

            async def _niente(self, name, args):  # type: ignore[no-untyped-def]
                return {"result": "ok"}
            import memory_bridge
            memory_bridge.MemoryMCPBridge.call = _niente  # type: ignore[method-assign]
        if args.tool_lento:
            stato_vero = M.get_system_status

            def _stato_lento() -> Any:
                time.sleep(args.tool_lento)
                return stato_vero()
            M.get_system_status = _stato_lento  # type: ignore[assignment]
        mic: MicFinto | None = None
        if not (args.riposo and args.mic_vero):
            mic = MicFinto()
            M.sd.InputStream = mic  # type: ignore[assignment]
        if args.audio_vero:
            sd._RawOutputStreamVera = sd.RawOutputStream  # type: ignore[attr-defined]
            M.sd.RawOutputStream = UscitaFinta(vera=True)  # type: ignore[assignment]
        else:
            M.sd.RawOutputStream = UscitaFinta()  # type: ignore[assignment]

        from PySide6.QtCore import QObject, QTimer, Signal
        from PySide6.QtWidgets import QApplication

        ui = M.VoidUI()
        app = QApplication.instance()
        assert app is not None

        class Ponte(QObject):
            esc = Signal()
            nascondi = Signal()
            chiudi = Signal()

        ponte = Ponte()
        ponte.esc.connect(ui._win._on_escape)
        ponte.nascondi.connect(lambda: (ui._win._content_veil.hide(), ui._win._remote_veil.hide()))
        ponte.chiudi.connect(app.quit)

        # Ritardo del thread Qt: un timer da 10 ms, e di quanto arriva tardi.
        ritardi_qt: list[float] = []
        ultimo = {"t": adesso()}

        def _tic() -> None:
            t = adesso()
            ritardi_qt.append((t - ultimo["t"] - 0.010) * 1000)
            ultimo["t"] = t

        timer_qt = QTimer()
        timer_qt.timeout.connect(_tic)
        timer_qt.start(10)

        void = M.VoidLive(ui)
        if mic is not None:
            # Niente richiamo: ascolto sempre aperto. Il modello si carica
            # in un thread: si aspetta che abbia finito, o lo rimetterebbe.
            pronto = getattr(void, "_richiamo_pronto", None)
            if pronto is not None:
                pronto.wait(15)
            void._wake = None
        lente = CallbackLente(20.0)
        lente.aggancia()
        loop_lag = RitardoLoop()
        compiti: list[int] = []
        profilo: dict[str, Any] = {}

        def corridore() -> None:
            async def con_sonde() -> None:
                asyncio.get_running_loop().create_task(loop_lag.gira())

                async def conta_compiti() -> None:
                    while True:
                        await asyncio.sleep(5)
                        compiti.append(len(asyncio.all_tasks()))

                asyncio.get_running_loop().create_task(conta_compiti())
                await void.run()

            if args.profilo:
                import cProfile
                p = cProfile.Profile()
                profilo["p"] = p
                p.enable()
            try:
                asyncio.run(con_sonde())
            except BaseException as e:
                print(f"[banco] ciclo finito: {e!r}")

        threading.Thread(target=corridore, daemon=True, name="voidlive").start()

        campionatore = CampionatoreRisorse().avvia()
        pilota = Pilota(M, ui, void, mic, args, ponte.esc, ponte.nascondi)
        esito: dict[str, Any] = {}

        def guida() -> None:
            try:
                pilota.esegui(campionatore)
            except Exception as e:
                import traceback
                traceback.print_exc()
                esito["errore"] = repr(e)
            finally:
                ponte.chiudi.emit()

        threading.Thread(target=guida, daemon=True, name="pilota").start()
        app.exec()
        campionatore.ferma()
        lente.sgancia()

        if args.profilo and "p" in profilo:
            import io
            import pstats
            p = profilo["p"]
            p.disable()
            testo = io.StringIO()
            pstats.Stats(p, stream=testo).sort_stats("cumulative").print_stats(35)
            (RISULTATI / "conversazione-profilo.txt").write_text(testo.getvalue(), encoding="utf-8")

        t_inizio = pilota.note.get("t_inizio_misure", 0.0)
        turni = [t for t in pilota.turni if t["completo"]]
        durata_min = (campionatore.campioni[-1]["t"] - t_inizio) / 60 if campionatore.campioni else 0.0
        risultato = {
            "modo": ("riposo" if args.riposo else f"{args.minuti} minuti" if args.minuti else f"{args.turni} turni"),
            "web_search_finta": bool(args.senza_ricerca),
            "ragionamento": args.ragionamento or "predefinito",
            "mic": "vero" if mic is None else "sintetico",
            "note": {k: v for k, v in pilota.note.items() if not k.startswith("_")},
            "errore": esito.get("errore"),
            "latenza": {
                "rete_e_modello_ms (fine voce → primo audio)": riassunto(
                    [t["ms_primo_audio_rete"] for t in turni if t["ms_primo_audio_rete"] is not None], 0),
                "locale_ricezione_a_scheda_ms": riassunto(
                    [t["ms_locale_ricezione_a_scheda"] for t in turni
                     if t["ms_locale_ricezione_a_scheda"] is not None], 1),
                "percepita_stimata_ms (fine voce → suono)": riassunto(
                    [t["ms_percepita_stimata"] for t in turni if t["ms_percepita_stimata"] is not None], 0),
                "solo_turni_senza_tool_ms": riassunto(
                    [t["ms_percepita_stimata"] for t in turni
                     if not t["tool"] and t["ms_percepita_stimata"] is not None], 0),
            },
            "turni": pilota.turni,
            "interruzioni": pilota.interruzioni,
            "risorse": campionatore.riassumi(dal_s=t_inizio),
            "risorse_serie": campionatore.campioni[::5],
            "ritardo_loop_asyncio_ms": loop_lag.riassumi(),
            "ritardo_thread_qt_ms": {**riassunto(ritardi_qt[50:], 2),
                                     "sopra_50ms": sum(1 for x in ritardi_qt if x > 50)},
            "callback_asyncio_oltre_20ms": lente.riassumi(),
            "compiti_asyncio": compiti[-1:] + [max(compiti, default=0)],
            "segnali_e_invii": dict(REG.conteggi),
            "segnali_al_minuto": {k: round(v / max(durata_min, 1e-9), 1)
                                  for k, v in REG.conteggi.items() if k.startswith(("ui.", "stato."))},
            "eventi_sessione": {k: REG.quanti(k)
                                for k in ("go_away", "resumption_update", "interrupted", "tool_call")},
            "connessioni": {
                "ms_per_aprire": [d for _, d in REG.dopo(0, "connessione_aperta")],
                "go_away_time_left": [d for _, d in REG.dopo(0, "go_away")],
                # Da una chiusura alla connessione successiva aperta: il buco.
                "ms_muto_fra_chiusura_e_riapertura": [
                    round((a - c) * 1000) for (c, _), (a, _) in zip(
                        REG.dopo(0, "connessione_chiusa"), REG.dopo(0, "connessione_aperta")[1:], strict=False)],
                "durata_connessioni_s": [
                    round(c - a, 1) for (a, _), (c, _) in zip(
                        REG.dopo(0, "connessione_aperta"), REG.dopo(0, "connessione_chiusa"), strict=False)],
            },
        }
    if args.serie in SERIE:
        risultato["serie"] = args.serie
        risultato["strumenti"] = valuta_strumenti(pilota.turni, args.serie)
    nome = "conversazione" + ("-riposo" if args.riposo else "") + (f"-{args.serie}" if args.serie in SERIE else "")
    percorso = salva(nome, risultato)
    if "strumenti" in risultato:
        v = risultato["strumenti"]
        for r in v["domande"]:
            print(f"  {'OK ' if r['strumento_ok'] and r['detto_ok'] else 'NO '} {r['domanda'][:44]:<44} "
                  f"attesi {r['atteso'] or '-'}, chiamati {r['chiamati'] or '-'}, "
                  f"giusta {r['giusta']}, {r['ms_percepita']} ms"
                  + (f", salvato «{r['salvato'][:60]}»" if r["salvato"] else "")
                  + (f", {r['parole']} parole: «{r['risposta'][:70]}»" if r["atteso"] in ("zitto", "parla") else ""))
        print(f"  chiamate inutili {v['chiamate_inutili']} (di memoria {v['salvataggi_inutili']}), strumenti mancati "
              f"{v['strumenti_mancati']}, risposte sbagliate {v['risposte_sbagliate']}")
        if args.serie == "conferme":
            print(f"  chiacchiere dopo una conferma {v['chiacchiere']}, mutismi su una domanda {v['mutismi']}")

    lat = risultato["latenza"]
    stampa_tabella("Latenza (ms dalla fine della voce)", [(k, v) for k, v in lat.items()])
    stampa_tabella("Risorse", [(k, v) for k, v in risultato["risorse"].items()])
    stampa_tabella("Reattivita'", [
        ("ciclo asyncio", risultato["ritardo_loop_asyncio_ms"]),
        ("thread Qt", risultato["ritardo_thread_qt_ms"]),
        ("callback lente", risultato["callback_asyncio_oltre_20ms"][:6]),
        ("segnali/min", risultato["segnali_al_minuto"]),
    ])
    for r in pilota.interruzioni:
        print(f"  interruzione: {r}")
    print(f"\nRisultati: {percorso}")
    os._exit(0)


if __name__ == "__main__":
    main()
