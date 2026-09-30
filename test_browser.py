"""
test_browser.py
---------------
Lo strumento `browser_control` (actions/browser.py), con un Chromium vero
ma invisibile (quello di Playwright) e un sito finto su 127.0.0.1.

Qui si prova che:
- gli indirizzi si completano ("instagram" -> https://instagram.com) e
  solo http e https si aprono: file://, javascript: e una frase no;
- go_to, search, get_text, get_url, click (testo e selettore), type,
  smart_click, smart_type, fill_form, press, scroll, back, forward,
  reload, new_tab, close_tab funzionano su una pagina vera;
- la fotografia va sul Desktop, o in una cartella dell'utente, mai fuori;
- piu' browser insieme: switch, list_browsers, close, close_all;
- un browser che non si pilota, un'azione sconosciuta e un elemento che
  non c'e' diventano frasi; un lavoro appeso non ferma chi chiama oltre
  il tetto;
- main.py usa questo modulo, con lo stesso nome e le stesse azioni.

Il profilo e il Desktop sono cartelle usa e getta; nessun browser vero
dell'utente si apre.

Uso:
    python test_browser.py
"""

from __future__ import annotations

import ast
import http.server
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import actions.apri_file as AF
import actions.browser as B
from core.console import assicura_utf8

assicura_utf8()

# In testa: niente profili veri, niente Desktop vero, niente finestre.
_casa = Path(tempfile.mkdtemp(prefix="void_test_browser_"))
B.PROFILI = _casa / "profili"
B.VISIBILE = False
DESKTOP = _casa / "Desktop"
DOCUMENTI = _casa / "Documenti"
FUORI = _casa / "fuori"          # fuori dalle cartelle dell'utente: qui non si deve scrivere
for c in (DESKTOP, DOCUMENTI):
    c.mkdir()
AF.cartella_nota = lambda nome: {"desktop": DESKTOP, "documenti": DOCUMENTI}.get(nome, _casa / nome)  # type: ignore[assignment]
AF.cartelle_consentite = lambda: [DESKTOP, DOCUMENTI]  # type: ignore[assignment]
B.motore_per = lambda nome: B.Motore("chromium") if nome in ("chrome", "edge") else None  # type: ignore[assignment]
B.browser_predefinito = lambda: "chrome"  # type: ignore[assignment]

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


PAGINE = {
    "/": """<html><head><title>Casa</title></head><body>
<h1>Benvenuto nel sito finto</h1>
<p id="stato">niente</p>
<button onclick="document.getElementById('stato').textContent='premuto il bottone'">Premi qui</button>
<button aria-label="Chiudi finestra" onclick="document.getElementById('stato').textContent='chiusa'">X</button>
<input id="nome" placeholder="Il tuo nome" oninput="document.getElementById('eco').textContent=this.value">
<label>Città <input id="citta"></label>
<p id="eco"></p>
<a href="/seconda">Vai alla seconda</a>
<div style="height:3000px"></div>
<script>document.addEventListener('keydown', e => {
  if (e.key === 'Escape') document.getElementById('stato').textContent = 'premuto Esc'; });</script>
</body></html>""",
    "/seconda": "<html><head><title>Seconda</title></head><body><p>Questa e' la seconda pagina</p></body></html>",
    "/cerca": "<html><body><p>risultati finti</p></body></html>",
}


class Servitore(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 — nome di http.server
        percorso = self.path.split("?")[0]
        corpo = PAGINE.get(percorso, "<html><body>non trovato</body></html>").encode("utf-8")
        self.send_response(200 if percorso in PAGINE else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 — il nome e' di http.server
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Servitore)
threading.Thread(target=server.serve_forever, daemon=True).start()
SITO = f"http://127.0.0.1:{server.server_address[1]}"
B.MOTORI_DI_RICERCA["google"] = SITO + "/cerca?q="


def fai(**p: Any) -> str:
    return B.browser_control(p)


def testo_stato() -> str:
    s = B.SESSIONI.prendi(None)
    return s.fai(lambda: s.pagina().inner_text("#stato"))


try:
    print("--- 1. gli indirizzi ---")
    for dato, atteso in (("instagram", "https://instagram.com"), ("it.wikipedia.org/wiki/Roma", "https://it.wikipedia.org/wiki/Roma"),
                         ("github/void", "https://github.com/void"), ("http://127.0.0.1:8000/x", "http://127.0.0.1:8000/x"),
                         ("localhost:8000/x", "https://localhost:8000/x"), ("127.0.0.1:5000", "https://127.0.0.1:5000")):
        check(f"{dato!r} -> {atteso}", B.indirizzo(dato) == atteso, B.indirizzo(dato))
    for vietato in ("file:///C:/Windows/win.ini", "javascript:alert(1)", "chrome://settings", "", "le previsioni di domani",
                    "mailto:a@b.it", "data:text/html,<script>x</script>"):
        try:
            B.indirizzo(vietato)
            check(f"{vietato!r}: rifiutato", False)
        except B.BrowserError as e:
            check(f"{vietato!r}: rifiutato", True, str(e))
    r = fai(action="go_to", url="file:///C:/Windows/win.ini")
    check("dallo strumento: file:// non si apre, e lo dice", r.startswith("Non l'ho fatto"), r)
    check("  e nessun browser e' partito per niente", B.SESSIONI.elenco() == [], str(B.SESSIONI.elenco()))
    fai(action="screenshot", path=str(FUORI / "x.png"))
    fai(action="new_tab", url="javascript:alert(1)")
    check("  nemmeno per una fotografia fuori posto o una scheda rifiutata", B.SESSIONI.elenco() == [])

    print("--- 2. una pagina vera ---")
    r = fai(action="go_to", url=SITO + "/")
    check("go_to apre la pagina", r == f"Aperto: {SITO}/", r)
    check("get_text legge il testo", "Benvenuto nel sito finto" in fai(action="get_text"))
    check("get_url", fai(action="get_url") == SITO + "/")
    r = fai(action="click", text="Premi qui")
    check("click col testo", "Premi qui" in r and testo_stato() == "premuto il bottone", r)
    fai(action="click", selector="button[aria-label]")
    check("click col selettore", testo_stato() == "chiusa")
    r = fai(action="smart_click", description="Chiudi finestra")
    check("smart_click dal nome accessibile", r == "Ho cliccato «Chiudi finestra».", r)
    r = fai(action="smart_type", description="Il tuo nome", text="Alberto")
    s = B.SESSIONI.prendi(None)
    check("smart_type dal segnaposto", "Il tuo nome" in r and s.fai(lambda: s.pagina().inner_text("#eco")) == "Alberto", r)
    fai(action="type", selector="#nome", text="Bea")
    check("type svuota prima", s.fai(lambda: s.pagina().input_value("#nome")) == "Bea")
    fai(action="type", selector="#nome", text="trice", clear_first=False)
    check("type senza svuotare aggiunge", s.fai(lambda: s.pagina().input_value("#nome")) == "Beatrice")
    r = fai(action="fill_form", fields={"#manca": "x", "#citta": "Roma"})
    check("fill_form compila quello che c'e' e dice cosa manca",
          s.fai(lambda: s.pagina().input_value("#citta")) == "Roma" and "Compilati 1 campi su 2" in r and "#manca" in r, r)
    fai(action="press", key="Escape")
    check("press", testo_stato() == "premuto Esc")
    fai(action="scroll", direction="down", amount=800)
    time.sleep(0.3)
    check("scroll", s.fai(lambda: s.pagina().evaluate("window.scrollY")) > 0)
    r = fai(action="smart_click", description="Pulsante che non esiste")
    check("un elemento che non c'e': una frase", r == "Non trovo «Pulsante che non esiste» nella pagina.", r)
    vecchia = B.ATTESA_ELEMENTO_MS
    B.ATTESA_ELEMENTO_MS = 800
    r = fai(action="click", text="Scritta assente")
    B.ATTESA_ELEMENTO_MS = vecchia
    check("click su un testo assente: frase, non eccezione", r.startswith("Col browser «click» non è riuscito"), r)

    print("--- 3. storia e schede ---")
    fai(action="click", text="Vai alla seconda")
    s.fai(lambda: s.pagina().wait_for_url("**/seconda"))
    check("il link porta alla seconda", fai(action="get_url") == SITO + "/seconda")
    r = fai(action="back")
    check("back", r == f"Tornato indietro: {SITO}/", r)
    r = fai(action="forward")
    check("forward", r == f"Andato avanti: {SITO}/seconda", r)
    check("reload", fai(action="reload") == f"Ricaricata: {SITO}/seconda")
    r = fai(action="search", query="gatti & cani")
    check("search col motore, e la ricerca codificata", r == f"Aperto: {SITO}/cerca?q=gatti+%26+cani", r)
    fai(action="new_tab", url=SITO + "/")
    schede = s.fai(lambda: len(s._contesto.pages))
    check("new_tab apre una scheda in piu'", schede == 2, str(schede))
    check("  e ci si lavora", fai(action="get_url") == SITO + "/")
    check("close_tab", fai(action="close_tab") == "Ho chiuso la scheda." and fai(action="get_url").startswith(SITO + "/cerca"))

    print("--- 4. la fotografia ---")
    r = fai(action="screenshot")
    check("senza percorso: sul Desktop", (DESKTOP / "void_screenshot.png").exists(), r)
    r = fai(action="screenshot", path=str(DOCUMENTI / "pagina.jpg"))
    check("in una cartella dell'utente, sempre .png", (DOCUMENTI / "pagina.png").exists(), r)
    r = fai(action="screenshot", path=str(FUORI / "y.png"))
    check("fuori dalle cartelle: no", r.startswith("Non l'ho fatto") and not (FUORI / "y.png").exists(), r)
    r = fai(action="screenshot", path=r"..\..\fuori.png")
    check("con .. per uscire: no", r.startswith("Non l'ho fatto"), r)

    print("--- 5. piu' browser ---")
    r = fai(action="switch", browser="Microsoft Edge")
    check("switch col nome lungo", r == "Adesso uso edge.", r)
    fai(action="go_to", url=SITO + "/seconda")
    r = fai(action="list_browsers")
    check("list_browsers dice quale e' in uso", r == "Browser aperti: chrome, edge (in uso)", r)
    check("ogni browser ha il suo profilo", (B.PROFILI / "chrome").is_dir() and (B.PROFILI / "edge").is_dir())
    check("switch senza nome", fai(action="switch") == "Non mi hai detto quale browser usare.")
    r = fai(action="go_to", browser="safari", url=SITO)
    check("un browser che non si pilota: una frase", r == "Non l'ho fatto: non so pilotare «safari» su questo computer.", r)
    check("close chiude quello in uso", fai(action="close") == "Ho chiuso edge." and B.SESSIONI.elenco() == ["chrome"])
    fai(action="get_url")
    check("  e dopo si torna al predefinito, senza riaprire quello chiuso", B.SESSIONI.elenco() == ["chrome"],
          str(B.SESSIONI.elenco()))
    check("close_all", fai(action="close_all") == "Ho chiuso chrome." and B.SESSIONI.elenco() == [])
    check("close_all a vuoto", fai(action="close_all") == "Non c'era nessun browser aperto.")
    check("un'azione sconosciuta", fai(action="balla") == "Col browser non so fare «balla».")

    print("--- 6. un lavoro appeso ---")
    s = B.SESSIONI.prendi("chrome")
    # Col browser aperto davvero: Playwright avviato e fermato senza aprirne
    # uno lascia nel log, all'uscita, un "Task was destroyed" suo.
    s.fai(s.pagina)
    B.ATTESA_S, vecchia_attesa = 0.5, B.ATTESA_S
    partito = time.monotonic()
    try:
        s.fai(lambda: time.sleep(2.0), attesa_s=B.ATTESA_S)
        check("oltre il tetto chi chiama non aspetta", False)
    except B.TempoScaduto:
        check("oltre il tetto chi chiama non aspetta", time.monotonic() - partito < 1.5,
              f"{time.monotonic() - partito:.2f}s")
    B.ATTESA_S = vecchia_attesa
    B.SESSIONI.chiudi_tutte()

    print("--- 7. main.py ---")
    sorgente = Path("main.py").read_text(encoding="utf-8")
    check("main.py usa actions.browser", "from actions.browser import" in sorgente
          and "actions.browser_control" not in sorgente)
    dichiarazione = None
    for nodo in ast.walk(ast.parse(sorgente)):
        if isinstance(nodo, ast.Dict):
            chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
            if "name" in chiavi:
                v = nodo.values[chiavi.index("name")]
                if isinstance(v, ast.Constant) and v.value == "browser_control":
                    dichiarazione = ast.literal_eval(nodo)
    check("la dichiarazione browser_control c'e'", dichiarazione is not None)
    if dichiarazione:
        dette = set(dichiarazione["parameters"]["properties"]["action"]["enum"])
        check("con tutte le azioni del modulo, e solo quelle", dette == set(B.AZIONI), str(dette ^ set(B.AZIONI)))
finally:
    B.SESSIONI.chiudi_tutte()
    server.shutdown()

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
