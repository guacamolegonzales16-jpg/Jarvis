"""
test_no_sources.py
-------------------
Verifica che le risposte alle ricerche arrivino come testo unico, senza
link né elenchi di fonti, e che il riquadro dei contenuti stia in basso
a destra senza sovrapporsi all'anteprima della camera.

Uso:
    python test_no_sources.py
"""

from __future__ import annotations

import os
import sys
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from actions.web_search import _strip_sources, testo_dei_risultati  # noqa: E402

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


print("--- 1. via i link nudi ---")
t = _strip_sources(
    "Il litio si estrae in Cile. https://example.com/litio Maggiori dettagli "
    "su www.miniere.it nel rapporto annuale."
)
check("nessun http", "http" not in t, t)
check("nessun www", "www." not in t, t)
check("il testo resta leggibile", "Il litio si estrae in Cile." in t, t)
check("resta anche il seguito", "rapporto annuale" in t, t)

print("--- 2. via le righe di bibliografia ---")
t = _strip_sources(
    "La batteria dura circa otto ore.\n"
    "Fonti:\n"
    "- https://sito-uno.it/articolo\n"
    "- https://sito-due.com/pagina\n"
)
check("l'intestazione 'Fonti:' sparisce", "Fonti" not in t, repr(t))
check("il contenuto resta", "otto ore" in t, repr(t))
check("non restano trattini orfani", "-" not in t.replace("–", ""), repr(t))

for intestazione in ("Sources:", "Riferimenti:", "References:", "Link:",
                     "Bibliografia:", "Fonte: qualcosa"):
    t = _strip_sources(f"Testo utile.\n{intestazione}\nhttps://x.it")
    check(f"riconosce '{intestazione.split(':')[0]}'",
          intestazione.split(":")[0] not in t, repr(t))

print("--- 3. via le note numerate ---")
t = _strip_sources("Il fenomeno è noto [1] e documentato [2, 3] da tempo.")
check("le note fra parentesi quadre spariscono",
      "[1]" not in t and "[2, 3]" not in t, t)
check("la frase resta intera",
      "Il fenomeno è noto" in t and "documentato" in t and "da tempo" in t, t)

print("--- 4. i link markdown lasciano il testo ---")
t = _strip_sources("Vedi la [relazione ufficiale](https://gov.it/doc) del 2024.")
check("l'indirizzo sparisce", "gov.it" not in t, t)
check("il testo del link resta", "relazione ufficiale" in t, t)
check("la frase è intera", "del 2024" in t, t)

print("--- 5. niente righe vuote a raffica ---")
t = _strip_sources("Primo.\n\n\n\n\nSecondo.")
check("al massimo una riga vuota", "\n\n\n" not in t, repr(t))

print("--- 6. casi limite ---")
check("stringa vuota", _strip_sources("") == "")
check("solo un link diventa vuoto", _strip_sources("https://solo-link.it") == "",
      repr(_strip_sources("https://solo-link.it")))
t = _strip_sources("Testo senza nulla da togliere.")
check("un testo pulito non viene toccato", t == "Testo senza nulla da togliere.", t)

print("--- 7. gli estratti di DuckDuckGo senza indirizzi ---")
risultati = [
    {"title": "Guida al litio", "snippet": "Il litio è un metallo leggero.",
     "url": "https://esempio.it/litio"},
    {"title": "Estrazione", "snippet": "Avviene per evaporazione.",
     "url": "https://altro.com/estrazione"},
]
t = testo_dei_risultati(risultati)
check("nessun 'Source:'", "Source" not in t, t[:80])
check("nessun indirizzo", "http" not in t, t[:80])
check("i titoli restano", "Guida al litio" in t and "Estrazione" in t)
check("i contenuti restano", "metallo leggero" in t and "evaporazione" in t)
check("niente numerazione a elenco", not t.lstrip().startswith("1."), t[:40])

print("--- 8. l'istruzione arriva al modello ---")
import actions.web_search as W  # noqa: E402

check("lo stile chiede un testo unico", "testo unico" in W._ANSWER_STYLE)
check("lo stile vieta i link", "link" in W._ANSWER_STYLE.lower())
check("lo stile chiede di spiegare", "SPIEGA" in W._ANSWER_STYLE)
src = open("actions/web_search.py", encoding="utf-8").read()
check("viene accodato alla query", "query + _ANSWER_STYLE" in src)
check("il Pro e' il primo della catena",
      W.SEARCH_MODELS[0].endswith("pro-preview"), W.SEARCH_MODELS[0])
check("c'e' un ripiego se la quota finisce", len(W.SEARCH_MODELS) >= 2,
      str(W.SEARCH_MODELS))

print("--- 9. tutte le modalità passano dal ripulitore ---")
_vero_ripiego = W._con_ripiego
W._con_ripiego = lambda *a, **k: "Il litio costa poco [1].\nFonti:\n- https://esempio.it"  # type: ignore[assignment]
try:
    for par in ({"query": "litio"}, {"query": "litio", "mode": "research"}, {"query": "litio", "mode": "price"},
                {"query": "litio", "items": ["litio", "sodio"]}):
        r = W.web_search(par)
        check(f"{par.get('mode') or ('compare' if 'items' in par else 'search')} ripulita",
              "http" not in r and "Fonti" not in r and "[1]" not in r and "litio costa poco" in r, r)
finally:
    W._con_ripiego = _vero_ripiego  # type: ignore[assignment]

print("--- 9b. la ricerca: qualita e ripieghi ---")
check("il primo modello e un Pro", "pro" in W.SEARCH_MODELS[0].lower(),
      W.SEARCH_MODELS[0])
check("c e almeno un ripiego", len(W.SEARCH_MODELS) >= 2, str(W.SEARCH_MODELS))
check("lo stile chiede di entrare nel merito",
      "numeri concreti" in W._ANSWER_STYLE)
check("lo stile vieta le premesse", "non aprire con premesse" in W._ANSWER_STYLE)
check("esiste la sintesi senza ricerca integrata", hasattr(W, "_synthesize"))

# La domanda intera manda fuori strada un motore a parole chiave.
kw = W._ddg_query("Come funziona una batteria allo stato solido e perche non e diffusa")
check("le parole di servizio spariscono",
      "come" not in kw.split() and "perche" not in kw.split(), kw)
check("restano i termini che contano",
      "batteria" in kw and "solido" in kw, kw)
check("una query gia corta resta intatta", W._ddg_query("litio") == "litio")

# Memoria dei modelli esauriti.
W._EXHAUSTED.clear()
check("un modello nuovo e utilizzabile", W._usable("search:x") is True)
W._mark_exhausted("search:x")
check("dopo un 429 viene saltato", W._usable("search:x") is False)
W._EXHAUSTED.clear()

print("--- 9c. nessun modello inesistente nel codice ---")
import re  # noqa: E402

# Gli ultimi tre sono la catena di riserva di actions/riassunto.py:
# verificati nell'elenco dei modelli dell'API il 2026-09-14, e
# gemini-3-flash-preview ha fatto davvero i riassunti di prova.
# gemini-3.8-live (la voce, dal 2026-09-23) e' nell'elenco dei modelli
# Live della chiave, verificato quel giorno.
# Il 2026-10-09, nell'elenco dei modelli della chiave e provati davvero: la catena
# della voce (gemini-3.1-flash-live-preview e gemini-3.8-live-extended-thinking,
# tests/verifica_live_modelli.py).
ESISTENTI = {"gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.1-flash-lite",
             "gemini-3.8-live", "gemini-3.1-pro-preview",
             "gemini-3-flash-preview", "gemini-flash-latest", "gemini-2.5-flash",
             "gemini-3.1-flash-live-preview", "gemini-3.8-live-extended-thinking"}
usati = set()
for root, dirs, files in os.walk("."):
    dirs[:] = [d for d in dirs if d not in (".venv", "venv", "__pycache__", ".git")]
    for f in files:
        if f.endswith(".py") and ".bak" not in f:
            testo = open(os.path.join(root, f), encoding="utf-8", errors="replace").read()
            usati |= set(re.findall(r"[\"'](gemini-[a-z0-9.-]+)[\"']", testo))
sconosciuti = sorted(usati - ESISTENTI)
check("tutti i modelli citati esistono", not sconosciuti, str(sconosciuti))

print("--- 10. il riquadro sta in basso a destra ---")
from PySide6.QtWidgets import QApplication  # noqa: E402

import ui as U  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
win = U.MainWindow()
win.resize(1280, 860)
win.show()
app.processEvents()

cw = win.centralWidget()
assert cw is not None
W_, H_ = cw.width(), cw.height()
r = win._content_veil.geometry()

check("attaccato al bordo destro", W_ - r.right() < 40, f"(margine {W_ - r.right()}px)")
check("attaccato al bordo inferiore", H_ - r.bottom() < 40, f"(margine {H_ - r.bottom()}px)")
check("largo una frazione normale dello schermo", 0.20 < r.width() / W_ < 0.45,
      f"({r.width()}px = {r.width()/W_*100:.0f}% della larghezza)")
check("alto una frazione normale", 0.30 < r.height() / H_ < 0.60,
      f"({r.height()}px = {r.height()/H_*100:.0f}% dell'altezza)")
check("non copre il centro dello schermo", r.left() > W_ * 0.5,
      f"(inizia a {r.left()}px su {W_})")

cam = win._cam.geometry()
check("l'anteprima camera non si sovrappone più",
      not r.intersects(cam), f"(camera {cam.left()},{cam.top()} — riquadro {r.left()},{r.top()})")

# Col riquadro aperto la colonna in basso deve spostarsi a sinistra.
win._content_veil.show_content("PROVA", "contenuto")
app.processEvents()
r = win._content_veil.geometry()
for nome, wdg in (("prompt", win._prompt), ("stato", win._status),
                  ("log", win._log), ("allegati", win._riquadro_allegati)):
    check(f"il riquadro non copre {nome}", not r.intersects(wdg.geometry()),
          f"({wdg.geometry().right()} vs {r.left()})")

win._content_veil.hide()
app.processEvents()
check("chiuso il riquadro, il prompt torna a tutta larghezza",
      win._prompt.width() > W_ * 0.9, f"({win._prompt.width()} su {W_})")

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
