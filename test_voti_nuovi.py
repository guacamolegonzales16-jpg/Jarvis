"""
test_voti_nuovi.py
-------------------
"Quanto devo prendere per avere 7 in chimica?" e i voti nuovi detti da
V.O.I.D. senza che li si chieda. Registro finto (httpx.MockTransport),
file dei voti visti in una cartella usa e getta, niente rete.

Si prova che:
- le materie si trovano come le dice chi parla ("latino" → «LINGUA E
  CULTURA LATINA», "inglese" → «LINGUA E CULTURA STRANIERA 1»);
- il secondo quadrimestre e' il periodo 3, come sul registro vero;
- il voto necessario e' giusto: pesi, piu' voti, irraggiungibile, gia'
  raggiunto, arrotondato per eccesso e detto come voto di scuola;
- "quanto serve" guarda il periodo di adesso;
- un voto nuovo si dice una volta sola, con la media e, sotto il 6, con
  quanto serve per tornarci; la prima volta non si dice l'anno intero; un
  elenco vuoto del registro non fa tornare nuovi i voti vecchi; quelli da
  dire sopravvivono a una chiusura;
- in main.py si dicono alla prima chiamata, dopo la risposta, in una pausa:
  mai da dormiente, mai sopra l'utente, mai prima della risposta.

Uso:
    python test_voti_nuovi.py
"""

from __future__ import annotations

import asyncio
import inspect
import json
import tempfile
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

# Prima di tutto: nessun file vero. main legge la configurazione gia'
# all'import, e _manda_al_modello tocca le lezioni (solo in memoria).
import config as _config_vero

_PROVE = Path(tempfile.mkdtemp(prefix="void-voti-"))
(_PROVE / "config").mkdir()
_config_vero._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
_config_vero._dimentica_cache()

import actions.voti_nuovi as VN  # noqa: E402

VN.FILE = _PROVE / "voti_visti.json"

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


def titolo(t: str) -> None:
    print(f"\n── {t} " + "─" * max(0, 56 - len(t)))


# ── Il registro finto ────────────────────────────────────────────────────

OGGI = date.today()
LATINO = "LINGUA E CULTURA LATINA"
SCIENZE = "SCIENZE NATURALI (BIOLOGIA, CHIMICA, SCIENZE DELLA TERRA)"


def g(n: int) -> str:
    return (OGGI + timedelta(days=n)).isoformat()


def voto(evt: int, materia: str, valore: float | None, giorni: int, pos: int = 3, *, mostrato: str = "",
         tipo: str = "Scritto", peso: float = 1, colore: str = "green", annullato: bool = False) -> dict[str, Any]:
    return {"evtId": evt, "subjectDesc": materia, "evtDate": g(giorni), "decimalValue": valore,
            "displayValue": mostrato or (CV._numero(valore) if valore is not None else "?"),
            "color": colore, "canceled": annullato, "periodPos": pos, "componentDesc": tipo,
            "weightFactor": peso, "notesForFamily": ""}


def voti_base() -> list[dict[str, Any]]:
    return [
        voto(1, LATINO, 9, -100, 1), voto(2, LATINO, 9, -90, 1),
        voto(3, LATINO, 5, -20), voto(4, LATINO, 6, -10, tipo="Orale"),
        voto(5, "MATEMATICA", 7, -15), voto(6, "MATEMATICA", 8, -14, peso=2),
        voto(7, "STORIA", 6, -12), voto(8, "DISEGNO E STORIA DELL'ARTE", 8, -11),
        voto(9, SCIENZE, 7, -9),
        voto(10, "SCIENZE MOTORIE E SPORTIVE", None, -8, mostrato="ottimo", colore="blue", tipo=""),
        # Blu: non fa media. Annullato: non esiste.
        voto(11, "MATEMATICA", 2, -5, colore="blue"),
        voto(12, LATINO, 1, -4, annullato=True),
    ]


class Registro:
    def __init__(self) -> None:
        self.voti = voti_base()
        self.periodi_rotti = False
        self.giu = False
        self.vuoto = False
        self.solo: set[int] | None = None
        self.richieste: list[str] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        percorso = req.url.path
        self.richieste.append(percorso)
        if self.giu:
            return httpx.Response(503, text="manutenzione")
        if percorso.endswith("/auth/login"):
            return httpx.Response(200, json={"ident": "S1234567X", "firstName": "MARIO", "lastName": "ROSSI",
                                             "token": "tok", "expire": f"{g(1)}T00:00:00+02:00"})
        if percorso.endswith("/grades"):
            voti = [x for x in self.voti if self.solo is None or x["evtId"] in self.solo]
            return httpx.Response(200, json={"grades": [] if self.vuoto else voti})
        if percorso.endswith("/periods"):
            if self.periodi_rotti:
                return httpx.Response(404, json={"error": "non trovato"})
            # Come sul registro vero (2026-09-26): Q1 e Q3, periodPos 1 e 3.
            return httpx.Response(200, json={"periods": [
                {"periodCode": "Q3", "periodPos": 3, "periodDesc": "Quadrimestre", "isFinal": True,
                 "dateStart": g(-59), "dateEnd": g(100)},
                {"periodCode": "Q1", "periodPos": 1, "periodDesc": "Quadrimestre", "isFinal": False,
                 "dateStart": g(-200), "dateEnd": g(-60)}]})
        if percorso.endswith("/subjects"):
            return httpx.Response(200, json={"subjects": [
                {"description": d} for d in (LATINO, "MATEMATICA", "STORIA", "DISEGNO E STORIA DELL'ARTE",
                                             SCIENZE, "SCIENZE MOTORIE E SPORTIVE", "FISICA",
                                             "LINGUA E CULTURA STRANIERA 1", "LINGUA E LETTERATURA ITALIANA")]})
        return httpx.Response(404)

    def quante(self, fine: str) -> int:
        return sum(1 for r in self.richieste if r.endswith(fine))


CV.get_config = lambda: {"classeviva_user": "S1234567X", "classeviva_password": "x"}  # type: ignore[assignment]


def nuovo_registro() -> Registro:
    r = Registro()
    CV._trasporto = httpx.MockTransport(r)
    CV._dimentica_sessione()
    CV._periodi_letti.clear()
    return r


def tool(**args: Any) -> str:
    return CV.classeviva_control(parameters=args)


# ══════════════════════════════════════════════════════════════════════
titolo("1. Le materie come le dice chi parla")
for richiesta, registro, atteso in (
        ("latino", LATINO, True), ("latino", "LINGUA E LETTERATURA ITALIANA", False),
        ("italiano", LATINO, False), ("inglese", "LINGUA E CULTURA STRANIERA 1", True),
        ("inglese", "LINGUA INGLESE", True), ("chimica", SCIENZE, True),
        ("fisica", "MATEMATICA", False), ("greco", "LINGUA E CULTURA GRECA", True)):
    check(f"«{richiesta}» {'trova' if atteso else 'non trova'} {registro}",
          CV.materia_corrisponde(richiesta, registro) is atteso)
check("«storia»: Storia, non Disegno e storia dell'arte",
      CV._scegli_materie({"Storia", "Disegno e storia dell'arte"}, "storia") == ["Storia"])
check("«scienze»: due materie dette a metà, restano tutte e due",
      len(CV._scegli_materie({"Scienze naturali (biologia)", "Scienze motorie e sportive"}, "scienze")) == 2)


# ══════════════════════════════════════════════════════════════════════
titolo("2. I periodi: il secondo quadrimestre è il 3")
reg = nuovo_registro()
elenco = CV.periodi()
check("in ordine di data", [p["pos"] for p in elenco] == [1, 3], f"({elenco})")
check("«secondo quadrimestre» → periodo 3", CV._periodo_richiesto("secondo quadrimestre", elenco) == 3)
check("«primo» → periodo 1", CV._periodo_richiesto("primo", elenco) == 1)
check("senza l'elenco vale il numero detto", CV._periodo_richiesto("secondo") == 2)
check("un terzo periodo che non c'è non trova niente", CV._periodo_richiesto("terzo", elenco) == 0)
check("vuoto: tutto l'anno", CV._periodo_richiesto("", elenco) is None)
check("il periodo di adesso", CV.periodo_corrente(elenco) == 3)
check("fra un periodo e l'altro, l'ultimo cominciato",
      CV.periodo_corrente(elenco, OGGI + timedelta(days=150)) == 3
      and CV.periodo_corrente(elenco, OGGI - timedelta(days=300)) is None)
check("il nome detto", CV.nome_periodo(3, elenco) == "secondo quadrimestre"
      and CV.nome_periodo(1, elenco) == "primo quadrimestre" and CV.nome_periodo(None, elenco) == "tutto l'anno")
check("senza l'elenco del registro: vago, non sbagliato",
      CV.nel_periodo(3, []) == "in questo periodo" and CV.nel_periodo(3, elenco) == "nel secondo quadrimestre"
      and CV.nel_periodo(None, elenco) == "in tutto l'anno")
out = tool(action="voti", materia="latino", periodo="secondo quadrimestre")
check("«voti di latino del secondo quadrimestre» li trova", out.count("\n- ") == 2 and ": 5 " in out
      and ": 9" not in out, f"({out!r})")
out = tool(action="medie", materia="latino", periodo="primo")
check("e le medie del primo", "Lingua e cultura latina: 9, su 2 voti" in out, f"({out!r})")
CV.periodi()
check("i periodi si chiedono al registro una volta sola", reg.quante("/periods") == 1,
      f"({reg.quante('/periods')})")


# ══════════════════════════════════════════════════════════════════════
titolo("3. Il voto che serve")


def v(*valori: float, pesi: tuple[float, ...] = ()) -> list[dict[str, Any]]:
    return [voto(100 + i, "X", x, -i, peso=pesi[i] if i < len(pesi) else 1) for i, x in enumerate(valori)]


check("5 e 6, per il 6: serve 7", abs(CV.voto_necessario(v(5, 6), 6) - 7) < 1e-9)
check("con i pesi: 6 (peso 2) e 4, per il 6: serve 8", abs(CV.voto_necessario(v(6, 4, pesi=(2, 1)), 6) - 8) < 1e-9)
check("nei prossimi due: 4 e 5, per il 6: 7,5 di media", abs(CV.voto_necessario(v(4, 5), 6, 2) - 7.5) < 1e-9)
check("blu e annullati non contano",
      abs(CV.voto_necessario(v(5, 6) + [voto(200, "X", 2, 0, colore="blue"),
                                        voto(201, "X", 1, 0, annullato=True)], 6) - 7) < 1e-9)
check("quanti 10 servono: 2, 2, 3 per il 6 → tre", CV.dieci_necessari(v(2, 2, 3), 6) == 3)
check("voti di scuola", [CV.voto_da_scuola(x) for x in (6.63, 6.25, 6.5, 7.0, 6.01, 9.7, 9.9)]
      == ["7-", "6+", "6 e mezzo", "7", "6+", "10-", "10"])
frase = CV.cosa_serve(v(5, 6), 6)
check("la frase semplice", frase == "Per arrivare a 6 ti serve almeno 7 nel prossimo voto.", f"({frase})")
frase = CV.cosa_serve(v(5, 6.5), 6)
check("detto anche come voto di scuola", frase.endswith("almeno 6,5 nel prossimo voto, cioè un 6 e mezzo."),
      f"({frase})")
# 6,621 serve davvero: "almeno 6,62" non basterebbe.
frase = CV.cosa_serve(v(6, 6, 5.379), 6)
check("arrotondato per eccesso", "almeno 6,63" in frase and "7-" in frase, f"({frase})")
frase = CV.cosa_serve(v(2, 2, 3), 6)
check("irraggiungibile: con 10 dove arriva, e quanti 10 servono",
      "non ci arrivi" in frase and "4,25" in frase and "almeno 3 voti da 10" in frase, f"({frase})")
frase = CV.cosa_serve(v(9, 9), 6)
check("già sopra, qualunque voto", frase.startswith("Sei sopra 6 qualunque voto") and "6,33" in frase,
      f"({frase})")
frase = CV.cosa_serve(v(7, 7), 7)
check("già lì: per non scendere sotto", frase == "Per non scendere sotto 7 ti serve almeno 7 nel prossimo voto.",
      f"({frase})")
frase = CV.cosa_serve(v(4, 5), 6, 2)
check("nei prossimi due, in voti di scuola",
      frase == "Per arrivare a 6 ti serve una media di almeno 7,5 nei prossimi 2 voti (in voti di scuola, 7 e mezzo).",
      f"({frase})")
frase = CV.cosa_serve([], 7)
check("senza voti: serve l'obiettivo stesso", frase == "Per arrivare a 7 ti serve almeno 7 nel prossimo voto.",
      f"({frase})")


# ══════════════════════════════════════════════════════════════════════
titolo("4. «Quanto devo prendere» dal tool")
reg = nuovo_registro()
out = tool(action="obiettivo", materia="latino", obiettivo=6)
check("latino per il 6: nel periodo di adesso, 5 e 6 → 7",
      "Lingua e cultura latina, secondo quadrimestre: media 5,5 su 2 voti. "
      "Per arrivare a 6 ti serve almeno 7 nel prossimo voto." in out, f"({out!r})")
check("e dice che la media è calcolata da V.O.I.D.", "il docente può tenere conto d'altro" in out)
out = tool(action="obiettivo", materia="latino", obiettivo="6", periodo="primo")
check("nel primo quadrimestre: già sopra", "primo quadrimestre: media 9" in out and "Sei sopra 6" in out,
      f"({out!r})")
out = tool(action="obiettivo", materia="latino", obiettivo=8)
check("per l'8: non basta un voto, servono tre 10",
      "non ci arrivi" in out and "salirebbe a 7" in out and "almeno 3 voti da 10" in out, f"({out!r})")
out = tool(action="obiettivo", materia="latino", obiettivo="7", prossimi=2)
check("nelle prossime due", "una media di almeno 8,5 nei prossimi 2 voti" in out, f"({out!r})")
out = tool(action="obiettivo", materia="matematica", obiettivo=8)
check("matematica, con un voto che pesa 2: serve 9", "media 7,67 su 2 voti" in out and "almeno 9 " in out,
      f"({out!r})")
check("e dice come ha contato il prossimo", "peso diverso da 1" in out)
check("in latino, senza pesi, non lo dice", "peso" not in tool(action="obiettivo", materia="latino", obiettivo=6))
out = tool(action="obiettivo", materia="chimica", obiettivo=7.5)
check("chimica trova Scienze naturali: 7 → serve 8",
      out.startswith("- Scienze naturali (biologia, chimica, scienze della terra), secondo quadrimestre: media 7")
      and "almeno 8 nel prossimo voto" in out, f"({out!r})")
out = tool(action="obiettivo", materia="storia", obiettivo=7)
check("storia: solo Storia", "- Storia," in out and "Disegno" not in out, f"({out!r})")
out = tool(action="obiettivo", materia="fisica", obiettivo=6)
check("fisica, ancora senza voti: la trova fra le materie dell'anno",
      "Fisica, secondo quadrimestre: ancora nessun voto che faccia media. Per arrivare a 6 ti serve almeno 6" in out,
      f"({out!r})")
out = tool(action="obiettivo", materia="astronomia", obiettivo=6)
check("una materia che non c'è: lo dice, con quelle che ci sono",
      "non trovo la materia «astronomia»" in out and "Fisica" in out, f"({out!r})")
check("senza materia: la chiede", "mi manca la materia" in tool(action="obiettivo", obiettivo=6))
check("obiettivo impossibile: lo dice", "fra 1 e 10" in tool(action="obiettivo", materia="latino", obiettivo=12)
      and "fra 1 e 10" in tool(action="obiettivo", materia="latino"))
reg = nuovo_registro()
reg.periodi_rotti = True
out = tool(action="obiettivo", materia="latino", obiettivo=6)
check("senza i periodi del registro: il periodo dell'ultimo voto, detto vago",
      "Lingua e cultura latina, questo periodo: media 5,5 su 2 voti" in out, f"({out!r})")


# ══════════════════════════════════════════════════════════════════════
titolo("5. I voti nuovi")


def leggi_file(p: Path) -> dict[str, Any]:
    return json.loads(p.read_text(encoding="utf-8"))


reg = nuovo_registro()
file = _PROVE / "visti-1.json"
vn = VN.VotiNuovi(file)
check("la prima volta: nessun voto da dire", vn.controlla() == 0 and not vn.da_dire())
dati = leggi_file(file)
check("ma prende nota di tutti quelli che ci sono", len(dati["visti"]) == 12 and dati["da_dire"] == [])
check("nel file solo gli id", set(dati) == {"visti", "da_dire"} and all(x.isdigit() for x in dati["visti"]))
prima = file.read_bytes()
check("niente di nuovo: zero, e il file non si tocca", vn.controlla() == 0 and file.read_bytes() == prima)

reg.voti.append(voto(20, LATINO, 4, 0))
check("un voto nuovo", vn.controlla() == 1 and vn.da_dire())
testo, ids = vn.messaggio()
check("il voto, la materia e il giorno", testo.startswith("Un voto nuovo sul registro:\n- oggi, Lingua e cultura latina: 4 "
                                                          "(scritto, insufficiente)"), f"({testo!r})")
check("la media sotto il 6, e quanto serve per tornarci",
      "Media di Lingua e cultura latina nel secondo quadrimestre: 5 (prima 5,5), sotto il 6. "
      "Per arrivare a 6 ti serve almeno 9 nel prossimo voto." in testo, f"({testo!r})")
check("gli id di quello che dice", ids == ["20"])
check("e nel file, per una riaccensione", leggi_file(file)["da_dire"] == ["20"] and "20" in leggi_file(file)["visti"])

vn2 = VN.VotiNuovi(file)
check("chiuso V.O.I.D. prima di dirlo: alla riaccensione è ancora da dire", vn2.controlla() == 1
      and vn2.messaggio()[0] == testo)
reg.voti.append(voto(21, "MATEMATICA", 3, 0))
vn2.controlla()
vn2.detti(ids)
testo2, ids2 = vn2.messaggio()
check("detto il primo, quello arrivato nel frattempo resta", ids2 == ["21"] and "Matematica: 3" in testo2
      and "latina" not in testo2.lower(), f"({testo2!r})")
vn2.detti(ids2)
check("detti tutti: niente da dire, anche nel file", not vn2.da_dire() and leggi_file(file)["da_dire"] == [])
check("e non tornano", vn2.controlla() == 0)

reg.voti.append(voto(22, LATINO, 10, 0, tipo="Orale"))
vn2.controlla()
testo, ids = vn2.messaggio()
check("tornata sopra il 6: lo dice", "6,25 (prima 5): è tornata sopra il 6." in testo, f"({testo!r})")
vn2.detti(ids)

reg.voti.append(voto(23, SCIENZE, 8, 0))
reg.voti.append(voto(24, "STORIA", 7, 0, mostrato="7"))
vn2.controlla()
testo, ids = vn2.messaggio()
check("due materie insieme: due voti e due medie",
      testo.startswith("2 voti nuovi sul registro:") and testo.count("Media di ") == 2 and "prima 7)" in testo,
      f"({testo!r})")
vn2.detti(ids)

reg.voti.append(voto(25, "MATEMATICA", 2, 0, colore="blue"))
vn2.controlla()
testo, ids = vn2.messaggio()
check("un voto blu: detto, ma che non fa media", "Matematica: 2 (scritto, non fa media)" in testo, f"({testo!r})")
vn2.detti(ids)

reg.voti.append(voto(26, "STORIA", 3, 0, annullato=True))
check("uno già annullato quando lo si vede: non si dice", vn2.controlla() == 0 and not vn2.da_dire())
reg.voti.append(voto(27, "STORIA", 4, 0))
vn2.controlla()
reg.voti[-1]["canceled"] = True
vn2.controlla()
check("uno annullato prima di dirlo: non si dice più", not vn2.da_dire() and vn2.messaggio() == ("", [])
      and leggi_file(file)["da_dire"] == [])

reg.vuoto = True
vn2.controlla()
reg.vuoto = False
check("un elenco vuoto del registro non fa tornare nuovi i voti vecchi", vn2.controlla() == 0)
reg.voti.append(voto(28, "STORIA", 6, 0))
reg.solo = {3, 4, 28}
vn2.controlla()
testo, ids = vn2.messaggio()
check("una risposta a metà, con un voto nuovo: dice quello", ids == ["28"] and "Storia: 6" in testo, f"({testo!r})")
vn2.detti(ids)
reg.solo = None
check("e quelli che mancavano, quando tornano, non sono nuovi", vn2.controlla() == 0 and not vn2.da_dire())

prima = file.read_bytes()
reg.giu = True
try:
    vn2.controlla()
    errore = False
except CV.ClasseVivaError:
    errore = True
reg.giu = False
check("registro giù: errore per chi chiama, e il file non cambia", errore and file.read_bytes() == prima)

reg.voti += [voto(30 + i, "FISICA", 6 + i * 0.25, 0) for i in range(8)]
vn2.controlla()
testo, ids = vn2.messaggio()
check("tanti insieme: sei detti, gli altri contati",
      testo.startswith("8 voti nuovi") and testo.count("\n- ") == 7 and "e altri 2" in testo and len(ids) == 8,
      f"({testo!r})")
vn2.detti(ids)

rotto = _PROVE / "visti-rotto.json"
rotto.write_text("{non è json", encoding="utf-8")
vn3 = VN.VotiNuovi(rotto)
check("file illeggibile: si riparte senza dire l'anno intero", vn3.controlla() == 0 and not vn3.da_dire())


# ══════════════════════════════════════════════════════════════════════
titolo("6. In main.py: alla prima chiamata, dopo la risposta")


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
    vo._voti_nuovi = VN.VotiNuovi(file)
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
    reg = nuovo_registro()
    file = _PROVE / "visti-main.json"
    vo = nuovo_void(file)
    vo._voti_nuovi.controlla()                      # prima volta: prende nota
    reg.voti.append(voto(40, LATINO, 5, 0))
    vo._voti_nuovi.controlla()
    vo.session = _Sessione()

    vo._on_wake()
    check("appena chiamato: il momento non è", vo._chiamato_alle > 0 and not vo._momento_per_i_voti())
    vo._risposto_alle = time.monotonic() - 30       # la risposta dello scambio di prima
    check("la risposta dello scambio di prima non conta", not vo._momento_per_i_voti())
    # L'orologio di Windows va a scatti di ~15 ms: due istanti presi di
    # fila possono coincidere. Nella realta' fra chiamata, domanda e fine
    # della risposta passano secondi.
    await asyncio.sleep(0.05)
    vo._ultima_voce_utente = time.monotonic()
    await asyncio.sleep(0.05)
    vo._riapri_dopo_risposta()
    check("finita la risposta di questo scambio, se ne prende nota",
          vo._risposto_alle > vo._chiamato_alle and vo._risposto_alle > vo._ultima_voce_utente)
    check("ma non subito: prima la pausa", not vo._momento_per_i_voti())
    scambio(vo)
    check("dopo la risposta e la pausa: è il momento", vo._momento_per_i_voti())
    vo._ultima_voce_utente = time.monotonic()
    check("l'utente ha ripreso a parlare: no", not vo._momento_per_i_voti())
    scambio(vo)
    vo._attesa_fino = time.monotonic() + 30         # il rilevatore sente l'utente
    check("l'utente sta parlando: no", not vo._momento_per_i_voti())
    vo._attesa_fino = 0.0
    vo._sta_parlando = True
    check("V.O.I.D. sta parlando: no", not vo._momento_per_i_voti())
    vo._sta_parlando = False
    vo._tool_in_volo = {"x"}
    check("uno strumento lavora: no", not vo._momento_per_i_voti())
    vo._tool_in_volo = set()
    vo.ui.muted = True
    check("muto: no", not vo._momento_per_i_voti())
    vo.ui.muted = False
    vo._armed_until = 0.0
    check("dormiente: no", not vo._momento_per_i_voti())

    scambio(vo)
    vo.session = _Sessione(rotta=True)
    check("invio fallito: restano da dire", not await vo._di_i_voti_nuovi() and vo._voti_nuovi.da_dire())
    vo.session = None
    check("senza connessione: restano da dire", not await vo._di_i_voti_nuovi() and vo._voti_nuovi.da_dire())
    vo.session = _Sessione()
    vo._armed_until = 0.0
    check("dormiente: non si mandano", not await vo._di_i_voti_nuovi() and vo.session.testi == [])
    scambio(vo)
    check("al momento giusto si mandano", await vo._di_i_voti_nuovi())
    testi = vo.session.testi
    check("come [VOTI], con il voto", len(testi) == 1 and testi[0].startswith("[VOTI] Un voto nuovo sul registro:")
          and "Lingua e cultura latina: 5" in testi[0], f"({testi})")
    check("e non si ridicono", not vo._voti_nuovi.da_dire() and not await vo._di_i_voti_nuovi()
          and len(vo.session.testi) == 1 and json.loads(file.read_text(encoding="utf-8"))["da_dire"] == [])

    # Il giro intero: il compito controlla il registro in un thread e dice.
    reg.voti.append(voto(41, "MATEMATICA", 9, 0))
    vo = nuovo_void(file)
    vo.session = _Sessione()
    scambio(vo)
    vo.VOTI_OGNI_S = 3600
    vero_collegato = M.registro_collegato
    M.registro_collegato = lambda: True  # type: ignore[assignment]
    compito = asyncio.ensure_future(vo._guarda_i_voti())
    try:
        limite = time.monotonic() + 5
        while not vo.session.testi and time.monotonic() < limite:
            await asyncio.sleep(0.05)
        check("il compito guarda il registro e li dice", len(vo.session.testi) == 1
              and "Matematica: 9" in vo.session.testi[0], f"({vo.session.testi})")
        await asyncio.sleep(1.2)
        check("una volta sola", len(vo.session.testi) == 1)
    finally:
        compito.cancel()

    # Registro non collegato: non si chiede niente.
    reg = nuovo_registro()
    vo = nuovo_void(_PROVE / "visti-scollegato.json")
    M.registro_collegato = lambda: False  # type: ignore[assignment]
    compito = asyncio.ensure_future(vo._guarda_i_voti())
    await asyncio.sleep(0.3)
    check("registro non collegato: nessuna richiesta", reg.richieste == [])
    compito.cancel()

    # Registro giù: il compito non muore.
    reg.giu = True
    M.registro_collegato = lambda: True  # type: ignore[assignment]
    compito = asyncio.ensure_future(vo._guarda_i_voti())
    await asyncio.sleep(0.5)
    check("registro giù: il compito resta vivo", not compito.done() and reg.richieste != [])
    compito.cancel()
    M.registro_collegato = vero_collegato  # type: ignore[assignment]


asyncio.run(prove_main())

check("parte a V.O.I.D. collegato, con il resto dell'avvio differito",
      "_guarda_i_voti()" in inspect.getsource(M.VoidLive._dopo_la_prima_connessione))
dichiarazione = next(d for d in M.TOOL_DECLARATIONS if d["name"] == "classeviva")
proprieta = dichiarazione["parameters"]["properties"]
check("il tool offre l'azione obiettivo", "obiettivo" in proprieta["action"]["description"]
      and proprieta["obiettivo"]["type"] == "NUMBER" and proprieta["prossimi"]["type"] == "INTEGER")
prompt = (Path(M.__file__).parent / "core" / "prompt.txt").read_text(encoding="utf-8")
check("il prompt spiega [VOTI] e l'azione obiettivo", "[VOTI]" in prompt and "action='obiettivo'" in prompt)

print(f"\n{ok} superati, {fail} falliti")
raise SystemExit(1 if fail else 0)
