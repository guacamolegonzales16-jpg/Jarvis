"""
test_riassunto.py
------------------
Verifica lo strumento `riassumi` senza rete e senza Gemini: i modelli, le
pagine e il PowerShell che legge la barra degli indirizzi sono finti, ma
le chiamate passano dagli stessi percorsi reali.

Le cose che si provano qui sono quelle trovate provandolo davvero: che
"youtube.com/watch?v=..." senza https (come lo mostra Chrome) sia
riconosciuto, che un modello "pieno" faccia scendere al successivo invece
di far fallire il riassunto, che una pagina rifiutata (Wikipedia, 403)
passi a url_context, e che quando url_context non apre la pagina la sua
risposta di scuse non venga letta come fosse il riassunto.

Uso:
    python test_riassunto.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import actions.riassunto as R
from core import registro_tool as RT
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

# ── IL REGISTRO DI QUESTA PROVA E' USA E GETTA ────────────────────────
# `R.genera()` scrive in core/registro_tool.py chi ha risposto, com'e'
# andata e quanto ci ha messo, e da quelle righe `catena()` decide quale
# modello provare per primo la volta dopo. Qui i modelli sono finti e
# rispondono in zero millisecondi: righe cosi', nel registro vero, sono
# dati inventati che poi guidano V.O.I.D. per davvero.
#
# E non e' un'ipotesi: il 2026-09-21 in memory/registro_tool.db c'erano
# 211 righe, TUTTE con durata 0 ms, lasciate da sei esecuzioni di questa
# prova. Il registro non conteneva una sola richiesta vera, e l'ordine
# della catena si decideva su quelle.
#
# Nessun test deve scrivere in una cartella che il programma usa davvero.
_CARTELLA_REGISTRO = Path(tempfile.mkdtemp(prefix="void_test_registro_"))
RT._registro = RT.RegistroTool(_CARTELLA_REGISTRO / "prova.db")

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


# ══════════════════════════════════════════════════════════════════════
titolo("1. Indirizzi")
check("come lo mostra Chrome, senza https",
      R.normalizza_url("youtube.com/watch?v=jNQXAC9IVRw") == "https://youtube.com/watch?v=jNQXAC9IVRw")
check("con https resta com'è", R.normalizza_url("https://it.wikipedia.org/wiki/Gatto") == "https://it.wikipedia.org/wiki/Gatto")
check("una ricerca scritta nella barra non è un indirizzo", R.normalizza_url("ricetta carbonara") is None)
check("barra vuota (nuova scheda)", R.normalizza_url("") is None)
check("una parola sola non è un sito", R.normalizza_url("ciao") is None)
check("pagine interne del browser scartate", R.normalizza_url("chrome://settings") is None)

for url, atteso in (
        ("https://www.youtube.com/watch?v=jNQXAC9IVRw&t=5s", "jNQXAC9IVRw"),
        ("https://youtu.be/jNQXAC9IVRw?si=abc", "jNQXAC9IVRw"),
        ("https://youtube.com/shorts/jNQXAC9IVRw", "jNQXAC9IVRw"),
        ("https://m.youtube.com/watch?v=jNQXAC9IVRw", "jNQXAC9IVRw"),
        ("https://www.youtube.com/live/jNQXAC9IVRw", "jNQXAC9IVRw"),
        ("https://www.youtube.com/@canale", None),
        ("https://www.youtube.com/results?search_query=gatti", None),
        ("https://notyoutube.com.evil.it/watch?v=jNQXAC9IVRw", None),
        ("https://it.wikipedia.org/wiki/YouTube", None)):
    trovato = R.video_youtube(url)
    check(f"{url[8:50]} → {'video' if atteso else 'non video'}",
          trovato == (f"https://www.youtube.com/watch?v={atteso}" if atteso else None), f"({trovato})")

for grezzo, atteso in (
        ("Me at the zoo - YouTube - Google Chrome", "Me at the zoo"),
        ("(3) Me at the zoo - YouTube - Google Chrome", "Me at the zoo"),
        ("Gatto domestico - Wikipedia - Mozilla Firefox", "Gatto domestico - Wikipedia"),
        ("ANSA - Personale - Microsoft​ Edge", "ANSA - Personale"),
        ("Titolo con - trattino - Google Chrome", "Titolo con - trattino")):
    check(f"titolo «{atteso}»", R.titolo_da_finestra(grezzo) == atteso, f"({R.titolo_da_finestra(grezzo)!r})")


# ══════════════════════════════════════════════════════════════════════
titolo("2. Testo di una pagina")
PAGINA = """<html><head><title>Il gatto</title><style>.x{}</style></head><body>
<nav>Home Chi siamo Contatti</nav><header>Menu</header>
<div>Pubblicità</div>
<article><h1>Il gatto domestico</h1><p>Il gatto è un felino.</p><p>Vive con l'uomo da
novemila anni.</p><script>alert('no')</script>""" + "<p>Altro testo sul gatto.</p>" * 30 + """</article>
<footer>Copyright</footer></body></html>"""
tit, testo = R.testo_pagina(PAGINA.encode("utf-8"))
check("titolo della pagina", tit == "Il gatto")
check("prende l'articolo", testo.startswith("Il gatto domestico"), f"({testo[:40]!r})")
check("niente menu, pubblicità, script, piè di pagina",
      all(x not in testo for x in ("Chi siamo", "Pubblicità", "alert", "Copyright", ".x{}")))
check("i blocchi restano separati", "Il gatto domestico\nIl gatto è un felino." in testo)
check("gli a capo dentro un paragrafo diventano spazi", "Vive con l'uomo da novemila anni." in testo)
latino = '<html><head><meta charset="iso-8859-1"><title>Perch\xe9</title></head><body><p>citt\xe0</p></body></html>'
tit, testo = R.testo_pagina(latino.encode("latin-1"))
check("una pagina in latin-1 non perde gli accenti", tit == "Perché" and "città" in testo, f"({tit!r}, {testo!r})")
tit, testo = R.testo_pagina(b"<html><body><div>Abilita JavaScript</div></body></html>")
check("pagina senza articolo: il corpo", testo == "Abilita JavaScript")
check("spazzatura: niente, senza eccezioni", R.testo_pagina(b"") == ("", ""))


# ══════════════════════════════════════════════════════════════════════
titolo("3. La barra degli indirizzi")
chiamate: list[list[str]] = []
vero_run = subprocess.run


def finto_run(cmd: list[str], **kw: Any) -> Any:
    chiamate.append(cmd)
    return SimpleNamespace(stdout="youtube.com/watch?v=jNQXAC9IVRw\r\n\r\nit.wikipedia.org/wiki/Gatto\r\n".encode(),
                           returncode=0)


R.subprocess.run = finto_run  # type: ignore[assignment]
barre = R.indirizzi_nelle_barre([11, 22, 33])
check("tre finestre, un solo PowerShell", len(chiamate) == 1, f"({len(chiamate)})")
check("una riga per finestra, anche vuota",
      barre == ["youtube.com/watch?v=jNQXAC9IVRw", "", "it.wikipedia.org/wiki/Gatto"], f"({barre})")
check("nessuna finestra: nessun PowerShell", R.indirizzi_nelle_barre([]) == [] and len(chiamate) == 1)
check("niente finestra nera", chiamate[0][:3] == ["powershell", "-NoProfile", "-NonInteractive"])


def run_bloccato(cmd: list[str], **kw: Any) -> Any:
    raise subprocess.TimeoutExpired(cmd, 20)


R.subprocess.run = run_bloccato  # type: ignore[assignment]
check("PowerShell bloccato: barre vuote, nessuna eccezione", R.indirizzi_nelle_barre([1, 2]) == ["", ""])
R.subprocess.run = vero_run  # type: ignore[assignment]

vere_finestre, vere_barre = R.finestre_browser, R.indirizzi_nelle_barre
R.finestre_browser = lambda: [(1, "Nuova scheda - Google Chrome"),  # type: ignore[assignment]
                              (2, "Me at the zoo - YouTube - Google Chrome")]
R.indirizzi_nelle_barre = lambda hwnds: ["", "youtube.com/watch?v=jNQXAC9IVRw"][:len(hwnds)]  # type: ignore[assignment]
aperta = R.pagina_aperta()
check("la nuova scheda vuota si salta, si prende la finestra dopo",
      aperta is not None and aperta.video and aperta.titolo == "Me at the zoo"
      and aperta.url == "https://www.youtube.com/watch?v=jNQXAC9IVRw", f"({aperta})")
R.indirizzi_nelle_barre = lambda hwnds: ["", ""]  # type: ignore[assignment]
check("nessuna pagina vera: None", R.pagina_aperta() is None)
out = R.prepara({})
check("prepara lo dice subito", isinstance(out, str) and "Non vedo nessuna pagina" in out)


def esplode() -> list[tuple[int, str]]:
    raise OSError("UI Automation")


R.finestre_browser = esplode  # type: ignore[assignment]
check("se il browser non si legge: messaggio, non eccezione", isinstance(R.prepara({}), str))
R.finestre_browser, R.indirizzi_nelle_barre = vere_finestre, vere_barre  # type: ignore[assignment]

cosa = R.prepara({"url": "youtu.be/jNQXAC9IVRw"})
check("url dettato: non guarda il browser", isinstance(cosa, R.Da_riassumere) and cosa.video)
check("url sbagliato", isinstance(R.prepara({"url": "boh boh"}), str))

if sys.platform == "win32":
    try:
        finestre = R.finestre_browser()
        check("sul computer vero l'elenco delle finestre si legge", isinstance(finestre, list),
              f"({len(finestre)} finestre di browser)")
    except Exception as e:
        check("sul computer vero l'elenco delle finestre si legge", False, f"({e})")


# ══════════════════════════════════════════════════════════════════════
titolo("4. Catena dei modelli")


class Errore503(Exception):
    def __str__(self) -> str:
        return "503 UNAVAILABLE. This model is currently experiencing high demand."


class Errore429(Exception):
    def __str__(self) -> str:
        return "429 RESOURCE_EXHAUSTED. You exceeded your current quota"


class ErroreVideo(Exception):
    def __str__(self) -> str:
        return "400 INVALID_ARGUMENT. The video is private."


class FintoModelli:
    def __init__(self, esiti: dict[str, Any]) -> None:
        self.esiti = esiti
        self.provati: list[str] = []

    def generate_content(self, model: str, contents: Any, config: Any = None) -> Any:
        self.provati.append(model)
        esito = self.esiti.get(model, "testo di " + model)
        if isinstance(esito, Exception):
            raise esito
        return esito if not isinstance(esito, str) else SimpleNamespace(text=esito, candidates=[])


def con_modelli(esiti: dict[str, Any]) -> FintoModelli:
    finto = FintoModelli(esiti)
    # _client prende il tetto di tempo del tentativo: i primi della catena
    # ne hanno uno corto, l'ultimo quello pieno (vedi TIMEOUT_PRIMI_MS in
    # actions/riassunto.py e test_catena_modelli.py).
    R._client = lambda timeout_ms=R.TIMEOUT_GEMINI_MS: SimpleNamespace(models=finto)  # type: ignore[assignment]
    R._PAUSE.clear()
    R._FINITI_OGGI.clear()
    # L'ordine della catena lo decidono i log: qui si vuole quello scritto
    # a mano, perche' le prove parlano di "il primo", "il secondo".
    R.dimentica_ordine()
    R._ordine_deciso = time.monotonic()
    return finto


primo, secondo, terzo = R.MODELLI[0], R.MODELLI[1], R.MODELLI[2]
finto = con_modelli({primo: Errore503()})
check("il primo è pieno: risponde il secondo", R.genera("x") == f"testo di {secondo}")
finto.provati.clear()
R.genera("x")
check("e il primo si salta per un po'", finto.provati == [secondo], f"({finto.provati})")

finto = con_modelli({primo: Errore429(), secondo: Errore503()})
check("quota e pieno: scende ancora", R.genera("x") == f"testo di {terzo}")

finto = con_modelli({m: Errore503() for m in R.MODELLI})
try:
    R.genera("x")
    check("tutti pieni: ModelliOccupati", False)
except R.ModelliOccupati as e:
    check("tutti pieni: ModelliOccupati, detto chiaro", "occupati" in str(e))

finto = con_modelli({m: Errore429() for m in R.MODELLI})
try:
    R.genera("x")
except R.ModelliOccupati as e:
    check("tutti senza quota: lo dice", "quota" in str(e))

finto = con_modelli({primo: ErroreVideo()})
try:
    R.genera("x")
    check("video privato: si ferma", False)
except R.RiassuntoError as e:
    check("video privato: si ferma subito, cambiare modello non serve",
          finto.provati == [primo] and "privato" in str(e), f"({e})")


class Errore429Giorno(Exception):
    """Il testo vero del 2026-09-15, accorciato."""

    def __str__(self) -> str:
        return ("429 RESOURCE_EXHAUSTED. Quota exceeded for metric: generate_content_free_tier_requests, "
                "limit: 20\nPlease retry in 50.9s. 'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'")


class Errore429Minuto(Exception):
    def __str__(self) -> str:
        return ("429 RESOURCE_EXHAUSTED. Please retry in 7.5s. "
                "'quotaId': 'GenerateRequestsPerMinutePerProjectPerModel-FreeTier'")


finto = con_modelli({m: Errore429Giorno() for m in R.MODELLI})
try:
    R.genera("x")
    check("quota del giorno finita ovunque: QuotaFinita", False)
except R.QuotaFinita as e:
    check("quota del giorno finita ovunque: QuotaFinita, che e' anche ModelliOccupati",
          isinstance(e, R.ModelliOccupati) and "oggi" in str(e), f"({e})")
check("e quei modelli si saltano fino al rinnovo, almeno un minuto",
      min(R._PAUSE.values()) - time.monotonic() > 59)
check("e chi sta per cominciare un lavoro lungo lo sa prima", "quota gratuita di Gemini per oggi"
      in (R.quota_finita_per_oggi() or ""), f"({R.quota_finita_per_oggi()})")

finto = con_modelli({m: Errore429Giorno() for m in R.MODELLI[:-1]} | {R.MODELLI[-1]: Errore503()})
try:
    R.genera("x")
except R.QuotaFinita:
    check("se uno e' solo pieno, la quota non e' finita del tutto", False)
except R.ModelliOccupati as e:
    # Il caso vero delle 19:28: il messaggio diceva "tutti occupati, riprova
    # fra un minuto", e fra un minuto non tornava quasi niente.
    check("se uno e' solo pieno, la quota non e' finita del tutto, e il messaggio dice com'e'",
          "quota gratuita di oggi su 4 modelli" in str(e) and "la quota torna" in str(e), f"({e})")
check("con un modello ancora vivo non si rifiuta in anticipo", R.quota_finita_per_oggi() is None)

finto = con_modelli({primo: Errore429Minuto()})
R.genera("x")
check("troppe al minuto: si salta per quanto dice Google",
      6.0 < R._PAUSE[primo] - time.monotonic() <= 7.5, f"({R._PAUSE[primo] - time.monotonic():.1f}s)")


class ErrorePensiero(Exception):
    def __str__(self) -> str:
        return "400 INVALID_ARGUMENT. Thinking level is not supported for this model."


class ModelliSchizzinosi:
    """Rifiuta la richiesta se chiede un livello di ragionamento."""

    def __init__(self) -> None:
        self.config: list[Any] = []

    def generate_content(self, model: str, contents: Any, config: Any = None) -> Any:
        self.config.append(config)
        if config is not None and config.thinking_config is not None:
            raise ErrorePensiero()
        return SimpleNamespace(text="fatto", candidates=[])


from google.genai import types as gt  # noqa: E402

schizzinosi = ModelliSchizzinosi()
R._client = lambda timeout_ms=R.TIMEOUT_GEMINI_MS: SimpleNamespace(models=schizzinosi)  # type: ignore[assignment]
R._PAUSE.clear()
cfg = gt.GenerateContentConfig(temperature=0.0, thinking_config=gt.ThinkingConfig(thinking_level=gt.ThinkingLevel.LOW))
check("un modello che non conosce il livello di ragionamento: si riprova senza",
      R.genera("x", cfg) == "fatto" and len(schizzinosi.config) == 2
      and schizzinosi.config[1].thinking_config is None and schizzinosi.config[1].temperature == 0.0)


# ══════════════════════════════════════════════════════════════════════
titolo("5. Pagine e video")
testo_lungo = "<html><head><title>T</title></head><body><article>" + "<p>Frase vera.</p>" * 100 + "</article></body></html>"
richieste: list[Any] = []


def finto_genera(contenuto: Any, config: Any = None, controllo: Any = None,
                 lungo: bool = False) -> str:
    # `lungo` dice che il lavoro e' lento per natura (video, PDF intero) e
    # quindi non prende il tetto corto dei primi tentativi.
    richieste.append((contenuto, config, controllo, lungo))
    return "RIASSUNTO FINTO"


vero_genera, vero_scarica = R.genera, R.scarica
R.genera = finto_genera  # type: ignore[assignment]
R.scarica = lambda url: ("text/html", testo_lungo.encode(), url)  # type: ignore[assignment]
out = R.esegui(R.Da_riassumere("https://sito.it/a", "", False))
contenuto = richieste[-1][0]
check("pagina normale: il testo va al modello", out == "RIASSUNTO FINTO"
      and "Frase vera." in contenuto and richieste[-1][1] is None)
check("istruzioni per la voce", "senza elenchi puntati" in contenuto and "in italiano" in contenuto)


def chiusa(url: str) -> Any:
    raise R.PaginaChiusa("403")


R.scarica = chiusa  # type: ignore[assignment]
out = R.esegui(R.Da_riassumere("https://it.wikipedia.org/wiki/Gatto", "", False))
check("pagina che rifiuta: prova url_context, con il controllo",
      out == "RIASSUNTO FINTO" and richieste[-1][1] is not None and richieste[-1][1].tools
      and richieste[-1][2] is R._letta_davvero)

R.scarica = lambda url: ("text/html", b"<html><body>Accedi</body></html>", url)  # type: ignore[assignment]


def url_context_fallito(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    raise R.RiassuntoError("pagina non recuperata")


R.genera = url_context_fallito  # type: ignore[assignment]
out = R.esegui(R.Da_riassumere("https://classroom.google.com/x", "", False))
check("dietro accesso: lo dice e propone lo schermo", "serve l'accesso" in out and "schermo" in out, f"({out})")


def occupati(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    raise R.ModelliOccupati("I modelli di Gemini sono tutti occupati")


R.genera = occupati  # type: ignore[assignment]
out = R.esegui(R.Da_riassumere("https://classroom.google.com/x", "", False))
check("modelli occupati NON diventano 'la pagina non si legge'",
      "occupati" in out and "accesso" not in out, f"({out})")

R.genera = finto_genera  # type: ignore[assignment]
R.scarica = lambda url: ("application/pdf", b"%PDF-1.4 finto", url)  # type: ignore[assignment]
R.esegui(R.Da_riassumere("https://sito.it/doc", "", False))
parti = richieste[-1][0].parts
check("un PDF va al modello come PDF", parti[0].inline_data.mime_type == "application/pdf")

vero_titolo = R.titolo_video
R.titolo_video = lambda url: "Me at the zoo"  # type: ignore[assignment]
cosa = R.Da_riassumere("https://www.youtube.com/watch?v=jNQXAC9IVRw", "", True)
R.esegui(cosa, domanda="cosa dice degli elefanti?")
parti = richieste[-1][0].parts
check("video: il link va a Gemini così com'è",
      parti[0].file_data.file_uri == "https://www.youtube.com/watch?v=jNQXAC9IVRw")
check("un fotogramma ogni due secondi", parti[0].video_metadata.fps == R.FOTOGRAMMI_AL_SECONDO)
check("risoluzione bassa", "LOW" in str(richieste[-1][1].media_resolution))
check("la domanda arriva al modello", "cosa dice degli elefanti?" in parti[1].text)
check("il titolo si recupera se manca", cosa.titolo == "Me at the zoo" and "Me at the zoo" in parti[1].text)
check("breve ma proporzionato", "proporzionate al contenuto" in R.istruzioni("breve", "", "", True))
check("dettagliato", "una ventina di frasi" in R.istruzioni("dettagliato", "", "", False))
R.genera, R.scarica, R.titolo_video = vero_genera, vero_scarica, vero_titolo  # type: ignore[assignment]


def risposta(stato: str) -> Any:
    return SimpleNamespace(candidates=[SimpleNamespace(url_context_metadata=SimpleNamespace(
        url_metadata=[SimpleNamespace(url_retrieval_status=stato)]))])


try:
    R._letta_davvero(risposta("UrlRetrievalStatus.URL_RETRIEVAL_STATUS_SUCCESS"))
    check("url_context riuscito: si accetta", True)
except R.RiassuntoError:
    check("url_context riuscito: si accetta", False)
try:
    R._letta_davvero(risposta("UrlRetrievalStatus.URL_RETRIEVAL_STATUS_ERROR"))
    check("url_context fallito: le scuse del modello non passano per riassunto", False)
except R.RiassuntoError:
    check("url_context fallito: le scuse del modello non passano per riassunto", True)


# ══════════════════════════════════════════════════════════════════════
titolo("6. Collegato a V.O.I.D.")
radice = Path(__file__).parent
sorgente = (radice / "main.py").read_text(encoding="utf-8")
check("main.py dichiara lo strumento", '"name": "riassumi"' in sorgente)
check("prepara subito, riassume in sottofondo",
      "riassunto_prepara(args)" in sorgente and 'in_sottofondo(_riassunto(), "riassunto")' in sorgente)
# Da _manda_al_modello, che aspetta la connessione se in quel momento si
# sta riaprendo (vedi test_conversazione_lunga.py).
check("il riassunto arriva come [RIASSUNTO]", '_manda_al_modello(f"[RIASSUNTO] {testo}"' in sorgente)
prompt = (radice / "core" / "prompt.txt").read_text(encoding="utf-8")
check("il prompt dice quando usarlo e come leggere [RIASSUNTO]",
      "riassumi:" in prompt and "[RIASSUNTO]" in prompt)
check("youtube_video non promette più il suo riassunto",
      "summarizing a video's content" not in sorgente)
yt = (radice / "actions" / "youtube_video.py").read_text(encoding="utf-8")
check("il vecchio summarize passa dal modulo nuovo",
      "from actions.riassunto import riassunto" in yt and "youtube_transcript_api" not in yt)

print(f"\n{ok} passati, {fail} falliti")
sys.exit(1 if fail else 0)
