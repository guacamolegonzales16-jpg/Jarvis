"""
test_connessioni.py
-------------------
Il supervisore delle connessioni a Gemini Live (_tieni_collegato in
main.py), senza rete: al posto di genai.Client un client finto, che a ogni
connessione recita il pezzo di copione che gli tocca. Si prova che:

  1. una connessione finita normalmente si riapre subito e in silenzio,
     riprendendo la stessa conversazione;
  2. un guasto di rete fa crescere l'attesa, lo dice, e una connessione
     riuscita la rimette a posto;
  3. config o schema rifiutati fermano tutto e lo dicono, al telefono anche;
  4. una chiave rifiutata la fa richiedere, e appena c'e' si riprova subito
     con quella nuova;
  5. lo spegnimento chiude senza parlare di guasti;
  6. la sessione c'e' solo mentre la connessione vive, e quello che
     doveva concludersi si chiude a mano;
  7. i lavori di ogni connessione sono quelli giusti, e il saluto parte una
     volta sola per accensione.

Uso:
    python test_connessioni.py
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Prima di importare main: configurazione, ricordi, diario e registro degli
# strumenti in una cartella usa e getta (main legge la configurazione gia'
# all'import).
import config as _config_vero  # noqa: E402

_PROVE = Path(tempfile.mkdtemp(prefix="void-connessioni-"))
(_PROVE / "config").mkdir()
_config_vero._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
_config_vero._dimentica_cache()

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria_prova.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario_prova.db")

from core import registro_tool as _RT  # noqa: E402

_RT._registro = _RT.RegistroTool(_PROVE / "registro_prova.db")

import core.console as C  # noqa: E402
import main as M  # noqa: E402

C.assicura_utf8()

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# ── Controfigure ─────────────────────────────────────────────────────────


class _UI:
    muted = False

    def __init__(self) -> None:
        self.stati: list[str] = []
        self.righe: list[str] = []
        self.richiesta_la_chiave = 0
        self.aspettata_la_chiave = 0

    def set_state(self, s: str) -> None:
        self.stati.append(s)

    def write_log(self, t: str) -> None:
        self.righe.append(t)

    def silence_voice(self) -> None: ...

    def prompt_reconfig(self) -> None:
        self.richiesta_la_chiave += 1

    def wait_for_api_key(self) -> None:
        self.aspettata_la_chiave += 1


class _Sentinella:
    def inizio_risposta(self, _t: float) -> None: ...

    def fine_risposta(self) -> None: ...


class _Dashboard:
    def __init__(self) -> None:
        self.stati: list[str] = []

    async def annuncia(self, messaggio: dict) -> None:
        if messaggio.get("type") == "status":
            self.stati.append(messaggio["state"])


class _Sessione:
    def __init__(self, lavoro: Callable[..., Any]) -> None:
        self.lavoro = lavoro
        self.chiusa = False


class _Client:
    """Al posto di genai.Client. Ogni connect prende il prossimo pezzo del copione:
    un'eccezione (la connessione non si apre) o un lavoro, che vive quanto lei."""

    copione: list[Any] = []
    chiavi: list[str | None] = []
    aperte: list[tuple[str, Any]] = []
    void: Any = None

    def __init__(self, api_key: str | None = None, **_k: Any) -> None:
        _Client.chiavi.append(api_key)
        self.aio = SimpleNamespace(live=SimpleNamespace(connect=self._connect))

    def _connect(self, model: str, config: Any) -> Any:
        return _Connessione(model, config)


class _Connessione:
    def __init__(self, model: str, config: Any) -> None:
        self.model, self.config = model, config
        self.sessione: _Sessione | None = None

    async def __aenter__(self) -> _Sessione:
        _Client.aperte.append((self.model, self.config))
        if not _Client.copione:
            # Copione finito: si spegne, cosi' il supervisore torna.
            _Client.void._spegnendo = True
            raise ConnectionError("1000 chiusa alla fine della prova")
        pezzo = _Client.copione.pop(0)
        if isinstance(pezzo, BaseException):
            raise pezzo
        self.sessione = _Sessione(pezzo)
        return self.sessione

    async def __aexit__(self, *_a: Any) -> bool:
        if self.sessione is not None:
            self.sessione.chiusa = True
        return False


M.genai.Client = _Client  # type: ignore[assignment,misc]
_chiavi_date: list[str] = []


def _chiave() -> str:
    _chiavi_date.append(f"chiave-{len(_chiavi_date) + 1}")
    return _chiavi_date[-1]


M.chiave_gemini = _chiave  # type: ignore[assignment]


def nuovo_void() -> Any:
    """Un VoidLive senza __init__, con quello che serve a connessioni e stati."""
    v: Any = M.VoidLive.__new__(M.VoidLive)
    v.ui = _UI()  # type: ignore[assignment]
    v.session = None
    v._lucchetto_parla = threading.Lock()
    v._sta_parlando = False
    v._sentinella = _Sentinella()  # type: ignore[assignment]
    v._scansione_attiva = False
    v._wake = None
    v._umano = False
    v._armed_until = 0.0
    v._scambio_aperto = False
    v._interrotto = False
    v._turno_in_corso = False
    v._turno_fermo_sul_tool = False
    v._attesa_fino = 0.0
    v._domanda_da = 0.0
    v._turno_finito = asyncio.Event()
    v.coda_voce = asyncio.Queue()
    v._dashboard = _Dashboard()
    v._handle_ripresa = None
    v._riprese_fallite = 0
    v._go_away = False
    v._spegnendo = False
    v._conn_backoff = 3
    v._connessa_da = None
    v._salutato = False
    v._passi_di_fila = 0
    v._autonomous_context = False
    v._configurazione_live = lambda: "configurazione di prova"  # type: ignore[method-assign]
    v._lavori_della_connessione = lambda s: [s.lavoro(v, s)]  # type: ignore[method-assign]
    # Le connessioni di prova durano pochi decimi: "stabile" va misurato su di loro.
    v.CONNESSIONE_STABILE_S = 0.15
    # Le attese vere si annotano; si dorme un centesimo, per non aspettare secondi.
    v.attese = []
    vera = v._attesa_prima_di_riconnettersi

    def attesa(durata: float | None, usava_handle: bool) -> float:
        a = vera(durata, usava_handle)
        v.attese.append(a)
        return 0.0 if a == 0 else 0.01

    v._attesa_prima_di_riconnettersi = attesa  # type: ignore[method-assign]
    v.aperture = []
    vera_apri = v._apri_connessione

    def apri(ripresa: bool, silenziosa: bool) -> None:
        v.aperture.append((ripresa, silenziosa))
        vera_apri(ripresa, silenziosa)

    v._apri_connessione = apri  # type: ignore[method-assign]
    return v


def recita(copione: list[Any], prepara: Callable[[Any], None] | None = None) -> tuple[Any, bool]:
    """Fa girare il supervisore sul copione; torna il VoidLive e se il supervisore e' tornato da se'."""

    async def gira() -> tuple[Any, bool]:
        v = nuovo_void()
        if prepara is not None:
            prepara(v)
        _Client.copione, _Client.chiavi, _Client.aperte, _Client.void = list(copione), [], [], v
        _chiavi_date.clear()
        try:
            await asyncio.wait_for(v._tieni_collegato(), timeout=10)
            return v, True
        except TimeoutError:
            return v, False

    return asyncio.run(gira())


def finita_normalmente(dopo: float = 0.0, handle: str | None = None) -> Callable[..., Any]:
    """Una connessione che vive `dopo` secondi e poi la chiude il server, a fine vita."""

    async def lavoro(v: Any, _s: Any) -> None:
        if handle:
            v._handle_ripresa = handle
        await asyncio.sleep(dopo)
        raise ConnectionError("1008 None. The operation was aborted.")

    return lavoro


def con_go_away(v: Any, _s: Any) -> Any:
    async def lavoro() -> None:
        await asyncio.sleep(0.01)
        v._go_away = True
        raise ConnectionError("1000 chiusa dopo go_away")

    return lavoro()


# ══════════════════════════════════════════════════════════════════════
print("--- 1. una connessione finita normalmente si riapre subito, in silenzio ---")
# ══════════════════════════════════════════════════════════════════════
v, tornato = recita([finita_normalmente(0.2, handle="h1"), finita_normalmente(0.2)])
check("il supervisore torna quando si spegne", tornato)
check("tre connessioni: due del copione e quella dello spegnimento", len(_Client.aperte) == 3,
      f"({len(_Client.aperte)})")
check("col modello della voce e la configurazione di _configurazione_live",
      all(a == (M.LIVE_MODEL, "configurazione di prova") for a in _Client.aperte), str(_Client.aperte[:1]))
check("un client nuovo a ogni connessione, con la chiave letta ogni volta",
      _Client.chiavi == ["chiave-1", "chiave-2", "chiave-3"], str(_Client.chiavi))
check("dopo una connessione stabile nessuna attesa", v.attese[:2] == [0.0, 0.0], str(v.attese))
check("la prima volta l'HUD pensa", v.ui.stati[:1] == ["THINKING"], str(v.ui.stati[:3]))
check("e poi niente RICONNESSIONE", "RECONNECTING" not in v.ui.stati, str(v.ui.stati))
check("«online» si dice una volta sola", sum("online" in r for r in v.ui.righe) == 1, str(v.ui.righe))
check("la seconda riprende la conversazione, in silenzio", v.aperture[:2] == [(False, False), (True, True)],
      str(v.aperture))
check("al telefono: attiva, poi dormiente fra le due", v._dashboard.stati[:3] == ["active", "sleeping", "active"],
      str(v._dashboard.stati))

v, tornato = recita([con_go_away, con_go_away])
check("dopo go_away si riapre subito, anche se e' durata poco", v.attese[:2] == [0.0, 0.0], str(v.attese))
check("e in silenzio", "RECONNECTING" not in v.ui.stati and v.aperture[1][1] is True, str(v.aperture))

# ══════════════════════════════════════════════════════════════════════
print("--- 2. la rete giu': l'attesa cresce, si dice, e torna a posto ---")
# ══════════════════════════════════════════════════════════════════════
v, tornato = recita([OSError("getaddrinfo failed"), OSError("getaddrinfo failed"),
                     TimeoutError("timed out"), finita_normalmente(0.2)])
check("l'attesa raddoppia a ogni guasto di fila", v.attese[:3] == [6, 12, 24], str(v.attese))
reti = [r for r in v.ui.righe if r.startswith("NET:")]
check("e lo dice, con i secondi", len(reti) == 3 and "6 secondi" in reti[0] and "24 secondi" in reti[2], str(reti))
check("l'HUD dice RICONNESSIONE", v.ui.stati.count("RECONNECTING") >= 3, str(v.ui.stati))
check("e la dashboard anche", "reconnecting" in v._dashboard.stati, str(v._dashboard.stati))
check("dalla seconda connessione la si conta come riconnessione",
      v.aperture and v.aperture[0] == (False, False), str(v.aperture))
check("una connessione riuscita rimette l'attesa a 3 s", v._conn_backoff == 3 and v.attese[3] == 0.0,
      f"({v._conn_backoff}, {v.attese})")

v, tornato = recita([OSError("getaddrinfo failed"), ValueError("qualcosa di strano"), OSError("timed out")])
check("un guasto che non e' di rete riporta l'attesa a 3 s", v.attese[:3] == [6, 3, 6], str(v.attese))

v, tornato = recita([OSError("getaddrinfo failed")] * 6)
check("l'attesa non supera un minuto", max(v.attese) == 60, str(v.attese))


def stato_cambiato_nell_attesa(v: Any) -> None:
    """Durante l'attesa qualcos'altro cambia lo stato (la voce che finisce una frase: IN ASCOLTO)."""
    vero = v._stato_alla_dashboard
    v.stati_al_collegamento = []
    v._configurazione_live = lambda: v.stati_al_collegamento.append(v.ui.stati[-1]) or "configurazione di prova"

    v.attese_viste = 0

    async def stato(s: str) -> None:
        await vero(s)
        # Quello di fine giro viene subito dopo l'attesa decisa; quello del tentativo dopo, no.
        if s == "reconnecting" and len(v.attese) > v.attese_viste:
            v.attese_viste = len(v.attese)
            v.ui.set_state("LISTENING")

    v._stato_alla_dashboard = stato


v, tornato = recita([OSError("getaddrinfo failed"), OSError("getaddrinfo failed")], stato_cambiato_nell_attesa)
check("a ogni tentativo dopo una caduta l'HUD torna a dire RICONNESSIONE",
      v.stati_al_collegamento[1:3] == ["RECONNECTING", "RECONNECTING"], str(v.stati_al_collegamento))

# ══════════════════════════════════════════════════════════════════════
print("--- 3. config o schema rifiutati: ci si ferma e lo si dice ---")
# ══════════════════════════════════════════════════════════════════════
v, tornato = recita([ValueError("400 INVALID_ARGUMENT: Unknown field 'x'"), finita_normalmente(0.2)])
check("il supervisore si ferma da se'", tornato and len(_Client.aperte) == 1, f"({len(_Client.aperte)} aperte)")
check("sospeso, e non «di' ok void»: non si ricollega piu'", v.ui.stati[-1:] == ["SLEEPING"], str(v.ui.stati))
check("e lo dice sull'HUD", any(r.startswith("ERR: config o schema") for r in v.ui.righe), str(v.ui.righe))
check("e al telefono", v._dashboard.stati[-1:] == ["error"], str(v._dashboard.stati))

# ══════════════════════════════════════════════════════════════════════
print("--- 4. una chiave rifiutata si richiede, e si riprova subito ---")
# ══════════════════════════════════════════════════════════════════════
v, tornato = recita([RuntimeError("1007 API key not valid. Please pass a valid API key."),
                     finita_normalmente(0.2)])
check("la finestra della chiave si riapre", v.ui.richiesta_la_chiave == 1 and v.ui.aspettata_la_chiave == 1,
      f"({v.ui.richiesta_la_chiave}, {v.ui.aspettata_la_chiave})")
check("e lo dice", any("chiave" in r.lower() and r.startswith("ERR:") for r in v.ui.righe), str(v.ui.righe))
check("dormiente mentre la si aspetta", "SLEEPING" in v.ui.stati, str(v.ui.stati))
check("la chiave nuova si usa subito, senza attesa", len(v.attese) >= 1 and v.attese[0] == 0.0
      and _Client.chiavi[:2] == ["chiave-1", "chiave-2"], f"({v.attese}, {_Client.chiavi})")

# ══════════════════════════════════════════════════════════════════════
print("--- 5. lo spegnimento chiude senza guasti ---")
# ══════════════════════════════════════════════════════════════════════


async def spegne(v: Any, _s: Any) -> None:
    await asyncio.sleep(0.01)
    v._spegnendo = True
    raise ConnectionError("1000 sessione chiusa da spegni_ordinato")


v, tornato = recita([spegne, finita_normalmente(0.2)])
check("il supervisore torna", tornato and len(_Client.aperte) == 1, f"({len(_Client.aperte)} aperte)")
check("senza riconnettersi ne' aspettare", v.attese == [] and "RECONNECTING" not in v.ui.stati,
      f"({v.attese}, {v.ui.stati})")

# ══════════════════════════════════════════════════════════════════════
print("--- 6. la sessione vive quanto la connessione ---")
# ══════════════════════════════════════════════════════════════════════
viste: dict[str, Any] = {}


async def guarda(v: Any, s: Any) -> None:
    viste["sessione"] = v.session is s
    viste["connessa_da"] = v._connessa_da
    v._turno_in_corso = True            # una risposta a meta': non avra' il suo turn_complete
    v._sta_parlando = True
    await asyncio.sleep(0.01)
    raise ConnectionError("1008 None. The operation was aborted.")


v, tornato = recita([guarda])
check("durante la connessione la sessione e' quella aperta", viste.get("sessione") is True)
check("con l'ora di apertura", isinstance(viste.get("connessa_da"), float))
check("dopo, nessuna sessione", v.session is None)
check("il turno rimasto a meta' si chiude a mano", v._turno_in_corso is False)
check("e la voce in corso finisce di dire la sua frase", v._turno_finito.is_set())
check("una connessione che non si apre non lascia l'ora di quella prima", v._connessa_da is None)

# ══════════════════════════════════════════════════════════════════════
print("--- 7. i lavori di una connessione, e il saluto una volta sola ---")
# ══════════════════════════════════════════════════════════════════════
w: Any = M.VoidLive.__new__(M.VoidLive)
w._salutato = False


def nomi_dei_lavori() -> list[str]:
    lavori = M.VoidLive._lavori_della_connessione(w, None)
    nomi = [c.cr_code.co_name for c in lavori]
    for c in lavori:
        c.close()
    return nomi


prima, seconda = nomi_dei_lavori(), nomi_dei_lavori()
attesi = {"_verso_gemini", "_ricevi", "_rinnova_a_riposo", "_sorveglia_il_sistema", "_run_metrics_panel",
          "_prendi_iniziativa", "_audio_dal_telefono", "_debug_drop"}
check("ci sono tutti", attesi <= set(prima), str(sorted(attesi - set(prima))))
check("il saluto alla prima connessione", "_saluto_d_avvio" in prima)
check("e non a quelle dopo", "_saluto_d_avvio" not in seconda and attesi <= set(seconda), str(seconda))

# ══════════════════════════════════════════════════════════════════════
print("--- 8. la casella della dashboard ---")
# ══════════════════════════════════════════════════════════════════════
concessi: list[tuple[str, str]] = []
_concedi_vero = M.conferma.concedi
M.conferma.concedi = lambda testo, canale: concessi.append((testo, canale))  # type: ignore[assignment]


class _SessioneTesto:
    def __init__(self, rotta: bool = False) -> None:
        self.testi: list[str] = []
        self.rotta = rotta

    async def send_realtime_input(self, text: str = "", **_k: Any) -> None:
        if self.rotta:
            self.rotta = False
            raise ConnectionError("connessione caduta")
        self.testi.append(text)


async def casella() -> tuple[Any, _SessioneTesto, bool, bool, float]:
    v = nuovo_void()
    v._dashboard = SimpleNamespace(comandi=asyncio.Queue())
    sessione = _SessioneTesto(rotta=True)
    for testo in ("", "il primo, che cade", "che tempo fa?"):
        v._dashboard.comandi.put_nowait(testo)
    lettore = asyncio.create_task(v._comandi_dalla_dashboard())
    await asyncio.sleep(0.3)            # nessuna connessione: il comando aspetta
    v.session = sessione
    await asyncio.sleep(1.0)
    lettore.cancel()
    t0 = asyncio.get_running_loop().time()
    w = nuovo_void()
    vuota = await w._sessione_entro(0.2)
    dura = asyncio.get_running_loop().time() - t0
    w.session = sessione
    piena = await w._sessione_entro(5.0)
    return v, sessione, vuota, piena, dura


try:
    v, sessione, vuota, piena, dura = asyncio.run(casella())
finally:
    M.conferma.concedi = _concedi_vero  # type: ignore[assignment]
check("il comando aspetta la connessione e arriva a Gemini", sessione.testi == ["che tempo fa?"], str(sessione.testi))
check("un invio che fallisce non ferma i comandi dopo", "[Web]: che tempo fa?" in v.ui.righe, str(v.ui.righe))
check("e' un canale fidato per le conferme", ("che tempo fa?", "dashboard") in concessi, str(concessi))
check("un comando vuoto si salta", all(t for t, _ in concessi), str(concessi))
check("senza connessione si aspetta quanto detto, e poi no", vuota is False and 0.15 < dura < 1.0, f"({dura:.2f} s)")
check("con la connessione si', subito", piena is True)

# ══════════════════════════════════════════════════════════════════════
print("--- 9. la catena dei modelli della voce ---")
# ══════════════════════════════════════════════════════════════════════
PRIMO, SECONDO, TERZO = M.MODELLI_LIVE
QUOTA = "1011 None. You exceeded your current quota, please check your plan and billing details."


def quota_dopo(dopo: float = 0.05, handle: str | None = None) -> Callable[..., Any]:
    """Una connessione che si apre e poi la chiude il server: quota finita."""

    async def lavoro(v: Any, _s: Any) -> None:
        if handle:
            v._handle_ripresa = handle
        await asyncio.sleep(dopo)
        raise ConnectionError(QUOTA)

    return lavoro


def modelli() -> list[str]:
    return [m for m, _ in _Client.aperte]


v, _ = recita([quota_dopo(handle="h1"), finita_normalmente(0.2)])
check("finita la quota del primo, la connessione dopo va al secondo", modelli()[:2] == [PRIMO, SECONDO], str(modelli()))
check("  subito, senza attesa", v.attese[:1] == [0.0] and len(v.attese) == 1, str(v.attese))
check("  da una sessione nuova: l'handle era del primo", v.aperture[1][0] is False, str(v.aperture))
check("  e l'HUD lo dice", "SYS: Gemini 3.8 ha finito la quota: continuo con Gemini 3.1." in v.ui.righe,
      str(v.ui.righe))
check("  e resta sul secondo", modelli()[2] == SECONDO and v._modello_live == SECONDO)

v, _ = recita([ConnectionError(QUOTA), ConnectionError(QUOTA), finita_normalmente(0.2)])
check("anche quando la quota finisce già all'apertura, si scende di uno alla volta",
      modelli()[:3] == [PRIMO, SECONDO, TERZO], str(modelli()))

v, _ = recita([ConnectionError(QUOTA)] * 4)
check("finita su tutti, non si gira a vuoto: si aspetta, e sempre di più",
      modelli()[:3] == [PRIMO, SECONDO, TERZO] and v.attese[:2] == [6, 12], f"{modelli()} {v.attese}")
check("  e l'HUD dice che è finita dappertutto", any("su tutti i modelli della voce" in r for r in v.ui.righe))
check("  riprovando quello che la ritrova prima", modelli()[3] == PRIMO, str(modelli()))


def sul_secondo_col_primo_tornato(v: Any) -> None:
    v._modello_live, v._handle_ripresa = SECONDO, "h-secondo"
    v._live_esauriti = {PRIMO: (M.time.monotonic() - 1, 1)}


v, _ = recita([finita_normalmente(0.2)], prepara=sul_secondo_col_primo_tornato)
check("scaduta la pausa, alla prima riapertura si torna al primo", modelli()[0] == PRIMO, str(modelli()))
check("  da una sessione nuova", v.aperture[0][0] is False and v._modello_live == PRIMO, str(v.aperture))


def sul_secondo_col_primo_in_pausa(v: Any) -> None:
    v._modello_live, v._handle_ripresa = SECONDO, "h-secondo"
    v._live_esauriti = {PRIMO: (M.time.monotonic() + 60, 1)}


v, _ = recita([finita_normalmente(0.2)], prepara=sul_secondo_col_primo_in_pausa)
check("finché il primo è in pausa si resta sul secondo, riprendendo la sua sessione",
      modelli()[0] == SECONDO and v.aperture[0][0] is True, f"{modelli()} {v.aperture}")

w = nuovo_void()
w._live_esauriti = {}
w._quota_finita_per(PRIMO, QUOTA)
prima = w._live_esauriti[PRIMO][0] - M.time.monotonic()
w._quota_finita_per(PRIMO, QUOTA)
seconda = w._live_esauriti[PRIMO][0] - M.time.monotonic()
check("la pausa raddoppia a ogni volta di fila", 290 < prima <= 300 and 590 < seconda <= 600, f"{prima:.0f} {seconda:.0f}")
for _ in range(10):
    w._quota_finita_per(PRIMO, QUOTA)
resta = w._live_esauriti[PRIMO][0] - M.time.monotonic()
check("  fino al tetto", resta <= M.PAUSA_QUOTA_LIVE_MASSIMA_S + 0.01, f"({resta:.3f} s)")

_tetto_vero = M.QUOTA_LIVE_DI_NUOVO_S
M.QUOTA_LIVE_DI_NUOVO_S = 0.1


def primo_appena_tornato(v: Any) -> None:
    v._live_esauriti = {PRIMO: (M.time.monotonic() - 1, 3), SECONDO: (M.time.monotonic() + 60, 1)}


v, _ = recita([finita_normalmente(0.2)], prepara=primo_appena_tornato)
check("una connessione che regge riazzera le volte del suo modello, non degli altri",
      PRIMO not in v._live_esauriti and SECONDO in v._live_esauriti, str(v._live_esauriti))
v, _ = recita([quota_dopo(0.2)], prepara=primo_appena_tornato)
check("  ma non se è finita con la quota", v._live_esauriti.get(PRIMO, (0, 0))[1] == 4, str(v._live_esauriti))
M.QUOTA_LIVE_DI_NUOVO_S = _tetto_vero

# La domanda rimasta in sospeso: il modello nuovo la riceve, se e' recente e dell'utente.
mandati: list[str] = []


def registra_i_mandati(v: Any) -> None:
    async def manda(testo: str, cosa: str, attesa_s: float = 20.0) -> bool:
        mandati.append(testo)
        return True

    v._manda_al_modello = manda


_diario._diario.annota("utente", "che ore sono a Tokyo?")
v, _ = recita([quota_dopo(), finita_normalmente(0.3)], prepara=registra_i_mandati)
check("dopo il cambio, il modello nuovo riceve la domanda rimasta senza risposta",
      len(mandati) == 1 and "che ore sono a Tokyo?" in mandati[0] and "[CAMBIO DI MODELLO]" in mandati[0], str(mandati))
mandati.clear()
_diario._diario.annota("void", "A Tokyo sono le 19, signore.")
recita([quota_dopo(), finita_normalmente(0.3)], prepara=registra_i_mandati)
check("  ma non se V.O.I.D. le aveva già risposto", not mandati, str(mandati))
with _diario._diario._lock:
    _diario._diario._conn.execute("INSERT INTO scambi (quando, sessione, chi, testo) VALUES (?, ?, ?, ?)",
                                  ("2026-01-01T10:00:00", "vecchia", "utente", "una domanda di gennaio"))
    _diario._diario._conn.commit()
recita([quota_dopo(), finita_normalmente(0.3)], prepara=registra_i_mandati)
check("  né se la domanda è vecchia", not mandati, str(mandati))
recita([finita_normalmente(0.1), finita_normalmente(0.3)], prepara=registra_i_mandati)
check("  e una riapertura normale non manda niente", not mandati, str(mandati))


class _PonteVuoto:
    declarations: list = []


def configurazione_di(modello: str) -> Any:
    finto: Any = M.VoidLive.__new__(M.VoidLive)
    finto._memory_bridge, finto._vocab_cache, finto._handle_ripresa = _PonteVuoto(), "", None
    finto._modello_live = modello
    return M.VoidLive._configurazione_live(finto)


esteso = configurazione_di(TERZO).thinking_config
check("il modello a ragionamento esteso si collega col livello basso (senza, rifiuta la connessione)",
      esteso is not None and esteso.thinking_level == M.types.ThinkingLevel.LOW, str(esteso))
check("  gli altri senza", configurazione_di(PRIMO).thinking_config is None
      and configurazione_di(SECONDO).thinking_config is None)
check("ogni modello della catena ha un nome per l'HUD", all(m in M.NOMI_MODELLI_LIVE for m in M.MODELLI_LIVE))

print(f"\n{ok} superati, {fail} falliti")
raise SystemExit(1 if fail else 0)
