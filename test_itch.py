"""
test_itch.py
-------------
Le vendite su itch.io: lo strumento `itch` e le vendite nuove dette da
V.O.I.D. senza che le si chieda. itch.io finto (httpx.MockTransport),
contatori e .env in una cartella usa e getta, niente rete.

Si prova che:
- la richiesta porta la chiave nell'intestazione, e la chiave non finisce
  mai in una risposta o nel log;
- i contatori si leggono anche quando mancano (niente incassi ancora), e una
  chiave rifiutata o un itch.io giu' si dicono per quello che sono;
- una vendita nuova si dice una volta sola, con copie, incasso e totale; la
  prima volta non si dice niente; le copie arrivate fra un controllo e
  l'altro si sommano, e quelle arrivate mentre se ne dicono altre restano;
  un rimborso non si dice; una risposta vuota non azzera niente;
- in main.py si dicono in una pausa dopo la risposta, come i voti, e mai
  subito dietro un'altra notizia;
- setup_itch.py salva solo una chiave che itch.io accetta.

Uso:
    python test_itch.py
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import io
import json
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

# Prima di tutto: nessun file vero. main legge la configurazione gia'
# all'import; spostare _CONFIG_PATH si porta dietro anche .env.
import config as _config_vero

_PROVE = Path(tempfile.mkdtemp(prefix="void-itch-"))
(_PROVE / "config").mkdir()
_config_vero._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
_config_vero._dimentica_cache()

import actions.vendite_nuove as VN  # noqa: E402

VN.FILE = _PROVE / "vendite_viste.json"

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria_prova.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario_prova.db")

from core import registro_tool as _RT  # noqa: E402

_RT._registro = _RT.RegistroTool(_PROVE / "registro_prova.db")

import httpx  # noqa: E402

import actions.classeviva_control as CV  # noqa: E402

CV.ACCESSI = _PROVE / "classeviva_accesso.json"
CV.REGISTRO_RIFIUTI = _PROVE / "classeviva.log"
import actions.itch_control as IT  # noqa: E402
import core.console as C  # noqa: E402
import main as M  # noqa: E402

C.assicura_utf8()

CHIAVE = "chiave-segreta-di-prova-1234567890"

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def titolo(t: str) -> None:
    print(f"\n── {t} " + "─" * max(0, 56 - len(t)))


# ── itch.io finto ─────────────────────────────────────────────────────────

class Itch:
    """Risponde a /profile/games con i progetti in `giochi`, come l'API vera."""

    def __init__(self) -> None:
        self.giochi: list[Any] = []         # Any: le prove ci mettono anche voci rotte
        self.richieste: list[httpx.Request] = []
        self.chiave_giusta = CHIAVE
        self.giu = False
        self.rete_giu = False
        self.errori_200 = False
        self.rifiuto_muto = False
        self.come_elenco = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.richieste.append(req)
        if self.rete_giu:
            raise httpx.ConnectError("rete giù", request=req)
        if self.giu:
            return httpx.Response(503, text="Service Unavailable")
        if req.headers.get("authorization") != f"Bearer {self.chiave_giusta}":
            if self.errori_200:
                return httpx.Response(200, json={"errors": ["invalid key"]})
            if self.rifiuto_muto:
                return httpx.Response(401, text="")
            return httpx.Response(401, json={"errors": ["invalid key"]})
        if req.url.path != "/profile/games":
            return httpx.Response(404, json={"errors": ["not found"]})
        return httpx.Response(200, json=self.giochi if self.come_elenco else {"games": self.giochi})


def gioco(id_: int, titolo_: str, acquisti: int = 0, dollari: int = 0, download: int = 0, visite: int = 0,
          pubblicato: bool = True, **altre: int) -> dict[str, Any]:
    g: dict[str, Any] = {"id": id_, "title": titolo_, "url": f"https://prova.itch.io/{titolo_.lower()}",
                         "published": pubblicato, "views_count": visite, "downloads_count": download,
                         "purchases_count": acquisti, "min_price": 499, "classification": "tool"}
    guadagni = [{"currency": "USD", "amount": dollari, "amount_formatted": f"${dollari / 100:.2f}"}] if dollari else []
    guadagni += [{"currency": v, "amount": c, "amount_formatted": f"{c / 100:.2f}"} for v, c in altre.items()]
    if guadagni:
        g["earnings"] = guadagni        # l'API vera li omette finche' non si e' incassato niente
    return g


def nuovo_itch() -> Itch:
    finto = Itch()
    IT._trasporto = httpx.MockTransport(finto)
    return finto


def collega(chiave: str | None = CHIAVE) -> None:
    env = _PROVE / ".env"
    righe = [r for r in (env.read_text(encoding="utf-8").splitlines() if env.exists() else [])
             if not r.startswith("ITCH_API_KEY=")]
    if chiave:
        righe.append(f"ITCH_API_KEY={chiave}")
    env.write_text("\n".join(righe) + "\n", encoding="utf-8")
    _config_vero._dimentica_cache()


# ══════════════════════════════════════════════════════════════════════
titolo("0. Tutto in una cartella usa e getta")
check(".env e contatori sono quelli di prova", _config_vero._percorso_env().parent == _PROVE
      and VN.VenditeNuove().percorso == _PROVE / "vendite_viste.json")
check("la chiave e' un segreto: sta in .env", _config_vero.SEGRETI.get("itch_api_key") == "ITCH_API_KEY")

# ══════════════════════════════════════════════════════════════════════
titolo("1. La richiesta e i contatori")
itch = nuovo_itch()
collega(None)
check("senza chiave: non collegato, e lo strumento dice come collegarlo",
      not IT.collegato() and "setup_itch.py" in IT.itch_control({}) and itch.richieste == [])
collega()
check("con la chiave in .env: collegato", IT.collegato())
itch.giochi = [gioco(1, "Sfera", acquisti=3, dollari=1497, download=40, visite=250),
               gioco(2, "Bozza", pubblicato=False)]
elenco = IT.progetti()
check("la chiave va nell'intestazione, non nell'indirizzo",
      itch.richieste[-1].headers["authorization"] == f"Bearer {CHIAVE}" and CHIAVE not in str(itch.richieste[-1].url))
sfera = elenco[0]
check("i contatori di un progetto", (sfera.id, sfera.titolo, sfera.acquisti, sfera.download, sfera.visite)
      == ("1", "Sfera", 3, 40, 250) and sfera.guadagni == {"USD": 1497})
check("senza incassi (earnings manca) vale zero, e la bozza lo sa", elenco[1].guadagni == {} and not elenco[1].pubblicato)
itch.come_elenco = True
check("anche se l'API rispondesse con l'elenco nudo", [p.titolo for p in IT.progetti()] == ["Sfera", "Bozza"])
itch.come_elenco = False
itch.giochi = [gioco(1, "Sfera", acquisti=2, dollari=998, EUR=450), {"id": None}, "rotto", {"title": "senza id"}]
check("due valute si tengono separate, le voci rotte si saltano",
      [(p.titolo, p.guadagni) for p in IT.progetti()] == [("Sfera", {"USD": 998, "EUR": 450})])

risposta = IT.itch_control({})
check("lo strumento: copie, incassi a voce, download con la demo, visite",
      "Sfera: 2 copie vendute, incassati 4,50 euro e 9,98 dollari; 0 download (demo gratuita compresa)" in risposta,
      risposta.splitlines()[0])
check("e l'avvertenza sul netto", "non è detto che siano già al netto" in risposta and "senza calcolare il netto" in risposta)
itch.giochi = [gioco(1, "Sfera", acquisti=1, dollari=499), gioco(2, "Bozza", pubblicato=False)]
check("un progetto per nome, senza maiuscole", "\nSfera: 1 copia venduta" in IT.itch_control({"progetto": "sfera"})
      and "Bozza" not in IT.itch_control({"progetto": "sfera"}))
check("un nome che non c'e': lo dice, con i progetti che ci sono",
      "non c'è un progetto che si chiama «pippo»" in IT.itch_control({"progetto": "Pippo"})
      and "Sfera, Bozza" in IT.itch_control({"progetto": "Pippo"}))
check("la bozza si dice non ancora pubblica", "La pagina NON è ancora pubblica" in IT.itch_control({"progetto": "bozza"}))
# Il guasto del 2026-09-30: pubblicata alle 12:59, alle 15:09 V.O.I.D. ripeteva «non è pubblica» delle
# 12:57, perche' il risultato nuovo sulla pubblicazione taceva. Adesso lo dice sempre, e dice che e' fresco.
check("anche una pagina pubblica si dice pubblica, sempre",
      "La pagina è pubblica." in IT.itch_control({"progetto": "sfera"}))
pubblicata = gioco(1, "Sfera", acquisti=1, dollari=499)
pubblicata["published_at"] = "2026-09-30T10:59:17Z"
itch.giochi = [pubblicata]
ora_locale = datetime.fromisoformat("2026-09-30T10:59:17+00:00").astimezone()
atteso = f"La pagina è pubblica dal {ora_locale.day} settembre alle {ora_locale:%H:%M}."
check("con la data e l'ora di pubblicazione, nell'ora di questo computer", atteso in IT.itch_control({}),
      IT.itch_control({}).splitlines()[1])
check("e la risposta dice che e' letta adesso, e che vale piu' di quelle di prima",
      IT.itch_control({}).startswith("Letto adesso da itch.io: se prima avevi detto qualcosa di diverso, vale questo."))
pubblicata["published_at"] = "ieri"
check("una data che non si legge non rompe niente", "La pagina è pubblica." in IT.itch_control({}))
itch.giochi = []
check("nessun progetto: lo dice", "nessun progetto" in IT.itch_control({}))

itch.chiave_giusta = "un'altra"
uscita = io.StringIO()
with contextlib.redirect_stdout(uscita):
    rifiutata = IT.itch_control({})
check("chiave rifiutata (401): lo dice, e come rifarla", "non accetta la chiave API" in rifiutata
      and "setup_itch.py" in rifiutata)
itch.errori_200 = True
try:
    IT.progetti()
    rifiuto_200 = False
except IT.ChiaveRifiutata:
    rifiuto_200 = True
check("anche se arriva come {'errors': ['invalid key']} con 200", rifiuto_200)
itch.errori_200, itch.rifiuto_muto = False, True
try:
    IT.progetti()
    rifiuto_muto = False
except IT.ChiaveRifiutata:
    rifiuto_muto = True
check("e con un 401 senza spiegazioni", rifiuto_muto)
itch.rifiuto_muto = False
itch.chiave_giusta, itch.errori_200 = CHIAVE, False
itch.giu = True
check("itch.io giù: un problema suo, non la chiave", "problema suo (errore 503)" in IT.itch_control({}))
itch.giu = False
itch.rete_giu = True
try:
    IT.progetti()
    passa = False
except httpx.ConnectError:
    passa = True
check("un errore di rete passa com'è, per errori_tool (che lo riprova)", passa)
itch.rete_giu = False
check("la chiave non compare in nessuna risposta ne' nel log",
      all(CHIAVE not in t for t in (rifiutata, uscita.getvalue(), IT.itch_control({}))))
check("itch e' di sola lettura (si riprova) e puro (niente testo altrui)",
      "itch" in M.errori_tool._SOLO_LETTURA and "itch" in M.lezioni.PURI)

# ══════════════════════════════════════════════════════════════════════
titolo("2. Le vendite nuove")
itch = nuovo_itch()
itch.giochi = [gioco(1, "Sfera", acquisti=2, dollari=998)]
file = _PROVE / "vendite.json"
vn = VN.VenditeNuove(file)
check("la prima volta: si prende nota, niente da dire", vn.controlla() == 0 and not vn.da_dire() and file.exists())
check("il file ha solo id e numeri", json.loads(file.read_text(encoding="utf-8"))
      == {"visti": {"1": {"acquisti": 2, "guadagni": {"USD": 998}}}, "da_dire": {}})
check("niente di nuovo: niente da dire", vn.controlla() == 0 and not vn.da_dire())
itch.giochi = [gioco(1, "Sfera", acquisti=3, dollari=1497)]
check("una copia in piu': una da dire", vn.controlla() == 1 and vn.da_dire())
testo, detti = vn.messaggio()
check("il messaggio: progetto, copia, incasso, totale",
      testo == "Una vendita nuova su itch.io:\n- Sfera: 1 copia in più, 4,99 dollari. In tutto 3 copie e 14,97 dollari.",
      repr(testo))
itch.giochi = [gioco(1, "Sfera", acquisti=5, dollari=2495)]
vn.controlla()
check("due copie arrivate prima di dirla: si sommano", vn.messaggio()[0].startswith("3 vendite nuove su itch.io:")
      and "3 copie in più, 14,97 dollari" in vn.messaggio()[0])
vn.detti(detti)            # quella detta: 1 copia, 4,99
testo2, detti2 = vn.messaggio()
check("detta la prima, restano solo le due arrivate intanto", vn.da_dire()
      and "2 copie in più, 9,98 dollari. In tutto 5 copie" in testo2, repr(testo2))
vn.detti(detti2)
check("dette tutte: niente da dire, e il file lo sa", not vn.da_dire()
      and json.loads(file.read_text(encoding="utf-8"))["da_dire"] == {})

itch.giochi = [gioco(1, "Sfera", acquisti=4, dollari=1996)]
check("un rimborso (il contatore scende): non si dice", vn.controlla() == 0 and not vn.da_dire())
itch.giochi = [gioco(1, "Sfera", acquisti=5, dollari=2495)]
check("e la copia dopo si conta dal numero nuovo", vn.controlla() == 1)
vn.detti(vn.messaggio()[1])
itch.giochi = []
check("una risposta vuota non azzera niente", vn.controlla() == 0
      and json.loads(file.read_text(encoding="utf-8"))["visti"]["1"]["acquisti"] == 5)
itch.giochi = [gioco(1, "Sfera", acquisti=6, dollari=2994)]
check("e la vendita dopo si conta dai numeri di prima, non da zero", vn.controlla() == 1
      and "Sfera: 1 copia in più, 4,99 dollari. In tutto 6 copie" in vn.messaggio()[0], repr(vn.messaggio()[0]))
vn.detti(vn.messaggio()[1])
itch.giochi = [gioco(1, "Sfera", acquisti=6, dollari=2994), gioco(7, "Nuovo", acquisti=2, dollari=600)]
check("un progetto nuovo: si parte dai suoi numeri, senza dirli", vn.controlla() == 0)
itch.giochi = [gioco(1, "Sfera", acquisti=6, dollari=2994), gioco(7, "Nuovo", acquisti=3, dollari=900)]
check("e le sue vendite dopo si dicono", vn.controlla() == 1 and "Nuovo: 1 copia in più" in vn.messaggio()[0])
vn.detti(vn.messaggio()[1])

itch.giochi = [gioco(1, "Sfera", acquisti=6, dollari=2994), gioco(7, "Nuovo", acquisti=3, dollari=900),
               gioco(9, "Terzo")]
vn.controlla()
itch.giochi = [gioco(1, "Sfera", acquisti=6, dollari=2994), gioco(7, "Nuovo", acquisti=3, dollari=900),
               gioco(9, "Terzo", acquisti=1, dollari=299)]
vn.controlla()
check("la prima copia di un progetto si dice come tale",
      "Terzo: 1 copia in più, 2,99 dollari. In tutto 1 copia e 2,99 dollari. È la prima copia venduta" in vn.messaggio()[0])

riaperto = VN.VenditeNuove(file)
check("da dire sopravvive a una chiusura, ma si dice dopo il primo controllo",
      not riaperto.da_dire() and riaperto.controlla() == 1 and riaperto.da_dire()
      and "È la prima copia venduta" in riaperto.messaggio()[0])
sparito = _PROVE / "sparito.json"
sparito.write_text(json.dumps({"visti": {"99": {"acquisti": 1, "guadagni": {}}},
                               "da_dire": {"99": {"acquisti": 1, "guadagni": {}, "prima": True}}}), encoding="utf-8")
senza = VN.VenditeNuove(sparito)
senza.controlla()
check("un progetto cancellato da itch.io con copie da dire: non resta 'da dire' per sempre",
      not senza.da_dire() and senza.messaggio() == ("", {}))
rotto = _PROVE / "rotto.json"
rotto.write_text("{ rotto", encoding="utf-8")
uscita = io.StringIO()
with contextlib.redirect_stdout(uscita):
    rotto_vn = VN.VenditeNuove(rotto)
    check("file rovinato: si riparte senza dire le vendite di sempre", rotto_vn.controlla() == 0)
itch.giu = True
fermo = VN.VenditeNuove(_PROVE / "giu.json")
try:
    fermo.controlla()
    sollevato = False
except IT.ItchError:
    sollevato = True
check("itch.io giù: solleva, e non scrive niente", sollevato and not (_PROVE / "giu.json").exists())
itch.giu = False

# ══════════════════════════════════════════════════════════════════════
titolo("3. In main.py: in una pausa, dopo la risposta")


class _UI:
    muted = False

    def __init__(self) -> None:
        self.righe: list[str] = []

    def set_state(self, s: str) -> None: ...

    def write_log(self, t: str) -> None:
        self.righe.append(t)

    def wake_ack(self) -> None: ...


class _Richiamo:
    last_wake_at = 0.0

    def reset(self) -> None: ...


class _Guadagno:
    gain = 1.0


class _Sessione:
    def __init__(self, rotta: bool = False) -> None:
        self.testi: list[str] = []
        self.rotta = rotta

    async def send_realtime_input(self, text: str | None = None, **_k: Any) -> None:
        if self.rotta:
            raise ConnectionError("chiusa")
        self.testi.append(text or "")


class _VotiFinti:
    """Un voto da dire, senza registro: serve solo a vedere l'ordine delle notizie."""

    def __init__(self) -> None:
        self.pronto = True

    def da_dire(self) -> bool:
        return self.pronto

    def messaggio(self) -> tuple[str, list[str]]:
        return ("Un voto nuovo sul registro:\n- 8 in Storia", ["v1"]) if self.pronto else ("", [])

    def detti(self, _ids: list[str]) -> None:
        self.pronto = False


def nuovo_void(file: Path) -> Any:
    vo: Any = M.VoidLive.__new__(M.VoidLive)
    vo.ui = _UI()
    vo.session = None
    vo._lucchetto_parla = threading.Lock()
    vo._sta_parlando = False
    vo._umano = False
    vo._richiamo_pronto = threading.Event()
    vo._richiamo_pronto.set()
    vo._wake = _Richiamo()
    vo._gain = _Guadagno()
    vo._armed_until = 0.0
    vo._scambio_aperto = False
    vo._recupero_fino = 0.0
    vo._turno_in_corso = False
    vo._tool_in_volo = set()
    vo._attesa_fino = 0.0
    vo.coda_voce = asyncio.Queue()
    vo._ultima_voce_utente = 0.0
    vo._chiamato_alle = 0.0
    vo._risposto_alle = 0.0
    vo._vendite_nuove = VN.VenditeNuove(file)
    return vo


def scambio(vo: Any) -> None:
    """"Ok void, che ore sono?" → risposta finita, 3 s fa."""
    vo._on_wake()
    ora = time.monotonic()
    vo._chiamato_alle = ora - 8
    vo._ultima_voce_utente = ora - 6
    vo._riapri_dopo_risposta()
    vo._risposto_alle = ora - 3


async def prove_main() -> None:
    itch = nuovo_itch()
    itch.giochi = [gioco(1, "Sfera", acquisti=1, dollari=499)]
    file = _PROVE / "vendite-main.json"
    vo = nuovo_void(file)
    vo._vendite_nuove.controlla()                 # prima volta: prende nota
    itch.giochi = [gioco(1, "Sfera", acquisti=2, dollari=998)]
    vo._vendite_nuove.controlla()
    vo.session = _Sessione()

    vo._on_wake()
    check("appena chiamato: non si dicono", not await vo._di_le_vendite_nuove() and vo.session.testi == [])
    vo._armed_until = 0.0
    scambio(vo)
    vo._armed_until = 0.0
    check("dormiente: non si dicono", not await vo._di_le_vendite_nuove() and vo.session.testi == [])
    scambio(vo)
    vo._tool_in_volo = {"x"}
    check("con uno strumento in volo: no", not await vo._di_le_vendite_nuove())
    vo._tool_in_volo = set()
    vo.session = _Sessione(rotta=True)
    check("invio fallito: restano da dire", not await vo._di_le_vendite_nuove() and vo._vendite_nuove.da_dire())
    vo.session = _Sessione()
    check("al momento giusto si dicono, come [VENDITE]", await vo._di_le_vendite_nuove()
          and vo.session.testi == ["[VENDITE] Una vendita nuova su itch.io:\n- Sfera: 1 copia in più, 4,99 dollari. "
                                   "In tutto 2 copie e 9,98 dollari."], f"({vo.session.testi})")
    check("dette: non restano da dire, e il file lo sa", not vo._vendite_nuove.da_dire()
          and json.loads(file.read_text(encoding="utf-8"))["da_dire"] == {} and "SYS: Vendite nuove su itch.io." in vo.ui.righe)
    vo._voti_nuovi = _VotiFinti()
    check("e un voto pronto aspetta la risposta alla vendita", not await vo._di_i_voti_nuovi()
          and len(vo.session.testi) == 1)

    # Due notizie pronte: la seconda aspetta la risposta alla prima. Un
    # V.O.I.D. nuovo: quello di prima ha appena detto una vendita, e finche'
    # Gemini non risponde a quella non ne dice altre (e' la regola stessa).
    itch.giochi = [gioco(1, "Sfera", acquisti=3, dollari=1497)]
    vo = nuovo_void(file)
    vo._vendite_nuove.controlla()
    vo._voti_nuovi = _VotiFinti()
    vo.session = _Sessione()
    scambio(vo)
    check("prima i voti", await vo._di_i_voti_nuovi() and vo.session.testi[0].startswith("[VOTI]"))
    check("subito dopo, mentre Gemini non ha ancora risposto: le vendite aspettano",
          not await vo._di_le_vendite_nuove() and len(vo.session.testi) == 1)
    # Come in un minuto vero: il voto e' partito 10 s fa, V.O.I.D. ha finito
    # di dirlo 3 s fa, e da allora nessuno parla.
    vo._notizia_alle = time.monotonic() - 10
    vo._risposto_alle = time.monotonic() - 3
    check("detta la risposta al voto, e passata la pausa: le vendite", await vo._di_le_vendite_nuove()
          and vo.session.testi[1].startswith("[VENDITE]"))

    # Il giro intero: il compito controlla itch.io in un thread e dice.
    itch.giochi = [gioco(1, "Sfera", acquisti=4, dollari=1996)]
    vo = nuovo_void(file)
    vo.session = _Sessione()
    scambio(vo)
    vo.VENDITE_OGNI_S = 3600
    vero_collegato = M.itch_collegato
    M.itch_collegato = lambda: True  # type: ignore[assignment]
    compito = asyncio.ensure_future(vo._guarda_le_vendite())
    try:
        limite = time.monotonic() + 5
        while not vo.session.testi and time.monotonic() < limite:
            await asyncio.sleep(0.05)
        check("il compito guarda itch.io e le dice", len(vo.session.testi) == 1
              and "In tutto 4 copie" in vo.session.testi[0], f"({vo.session.testi})")
        await asyncio.sleep(1.2)
        check("una volta sola", len(vo.session.testi) == 1)
    finally:
        compito.cancel()

    itch = nuovo_itch()
    vo = nuovo_void(_PROVE / "vendite-scollegato.json")
    M.itch_collegato = lambda: False  # type: ignore[assignment]
    compito = asyncio.ensure_future(vo._guarda_le_vendite())
    await asyncio.sleep(0.3)
    check("itch.io non collegato: nessuna richiesta", itch.richieste == [])
    compito.cancel()
    itch.giu = True
    M.itch_collegato = lambda: True  # type: ignore[assignment]
    uscita = io.StringIO()
    with contextlib.redirect_stdout(uscita):
        compito = asyncio.ensure_future(vo._guarda_le_vendite())
        await asyncio.sleep(0.5)
    check("itch.io giù: il compito resta vivo", not compito.done() and itch.richieste != [])
    compito.cancel()
    M.itch_collegato = vero_collegato  # type: ignore[assignment]


asyncio.run(prove_main())

check("parte a V.O.I.D. collegato, con il resto dell'avvio differito",
      "_guarda_le_vendite()" in inspect.getsource(M.VoidLive._dopo_la_prima_connessione))
dichiarazione = next(d for d in M.TOOL_DECLARATIONS if d["name"] == "itch")
check("la descrizione chiede di richiamarlo a ogni domanda", "a OGNI" in dichiarazione["description"]
      and "non ripetere" in dichiarazione["description"])
check("lo strumento `itch` e' dichiarato, col progetto facoltativo",
      dichiarazione["parameters"]["properties"]["progetto"]["type"] == "STRING"
      and "required" not in dichiarazione["parameters"])
check("e main lo esegue", 'elif name == "itch":' in inspect.getsource(M.VoidLive._execute_tool))
prompt = (Path(M.__file__).parent / "core" / "prompt.txt").read_text(encoding="utf-8")
check("il prompt spiega [VENDITE] e lo strumento", "[VENDITE]" in prompt and "\nitch:" in prompt)

# ══════════════════════════════════════════════════════════════════════
titolo("4. setup_itch.py")
import setup_itch as S  # noqa: E402

itch = nuovo_itch()
itch.giochi = [gioco(1, "Sfera", acquisti=2, dollari=998)]
collega(None)
S.chiedi = lambda: "sbagliata"  # type: ignore[assignment]
uscita = io.StringIO()
with contextlib.redirect_stdout(uscita):
    esito = S.main()
check("una chiave rifiutata non si salva", esito == 1 and not IT.collegato() and "Non l'ho salvata" in uscita.getvalue())
S.chiedi = lambda: CHIAVE  # type: ignore[assignment]
uscita = io.StringIO()
with contextlib.redirect_stdout(uscita):
    esito = S.main()
_config_vero._dimentica_cache()
check("una chiave accettata si salva in .env (quello di prova)", esito == 0 and IT.chiave() == CHIAVE
      and f"ITCH_API_KEY={CHIAVE}" in (_PROVE / ".env").read_text(encoding="utf-8").replace("'", ""))
check("e dice cosa ha trovato, senza mostrare la chiave",
      "Sfera: 2 copie vendute" in uscita.getvalue() and CHIAVE not in uscita.getvalue())
check("nel JSON delle impostazioni la chiave non c'e'",
      not (_PROVE / "config" / "api_keys.json").exists()
      or CHIAVE not in (_PROVE / "config" / "api_keys.json").read_text(encoding="utf-8"))

print(f"\n{ok} superati, {fail} falliti")
raise SystemExit(1 if fail else 0)
