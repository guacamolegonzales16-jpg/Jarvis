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

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from actions.web_search import _format_ddg, _strip_sources  # noqa: E402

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

print("--- 7. _format_ddg non mette più gli indirizzi ---")
risultati = [
    {"title": "Guida al litio", "snippet": "Il litio è un metallo leggero.",
     "url": "https://esempio.it/litio"},
    {"title": "Estrazione", "snippet": "Avviene per evaporazione.",
     "url": "https://altro.com/estrazione"},
]
t = _format_ddg("litio", risultati)
check("nessun 'Source:'", "Source" not in t, t[:80])
check("nessun indirizzo", "http" not in t, t[:80])
check("i titoli restano", "Guida al litio" in t and "Estrazione" in t)
check("i contenuti restano", "metallo leggero" in t and "evaporazione" in t)
check("niente numerazione a elenco", not t.lstrip().startswith("1."), t[:40])

print("--- 8. l'istruzione arriva al modello ---")
import actions.web_search as W  # noqa: E402

check("_NO_SOURCES chiede un testo unico", "testo unico" in W._NO_SOURCES)
check("_NO_SOURCES vieta i link", "link" in W._NO_SOURCES.lower())
src = open("actions/web_search.py", encoding="utf-8").read()
check("viene accodata alla query", "contents=query + _NO_SOURCES" in src)

print("--- 9. tutte le modalità passano dal ripulitore ---")
i = src.find("def web_search(")
corpo = src[i:]
for modo in ("_compare(items, aspect)", "_research(query)", "_price(query)",
             "_search(query)"):
    check(f"{modo.split('(')[0]} ripulita",
          f"_strip_sources({modo})" in corpo)

print("--- 10. il riquadro sta in basso a destra ---")
from PyQt6.QtWidgets import QApplication  # noqa: E402

import ui as U  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
win = U.MainWindow("")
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
                  ("log", win._log), ("nome file", win._file_hint)):
    check(f"il riquadro non copre {nome}", not r.intersects(wdg.geometry()),
          f"({wdg.geometry().right()} vs {r.left()})")

win._content_veil.hide()
app.processEvents()
check("chiuso il riquadro, il prompt torna a tutta larghezza",
      win._prompt.width() > W_ * 0.9, f"({win._prompt.width()} su {W_})")

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
