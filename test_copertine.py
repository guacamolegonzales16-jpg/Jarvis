"""
test_copertine.py
-----------------
La copertina di un libro si ritrova in locale, senza chiedere a Gemini.

Da quando `config/libri.json` dice esattamente quale libro aprire, la
domanda al modello ("elencami i titoli con i loro pulsanti") non serve più
a **decidere**: serve solo a sapere **dove** sta la copertina sullo
schermo. Quella è una ricerca di immagine dentro un'immagine, e OpenCV la
fa in locale in qualche decina di millisecondi — contro i 2÷12 secondi
misurati per la stessa lettura affidata a Gemini.

Si prova che:
- una copertina imparata si ritrova nella schermata, anche se la finestra
  nel frattempo è stata ridimensionata;
- una copertina che non c'è non si trova (e quindi si chiede a Gemini)
  invece di cliccare a caso;
- il riconoscimento non confonde due libri diversi;
- due pagine di testo del lettore non passano per una copertina;
- si impara solo dopo un'apertura riuscita, e una volta sola;
- un guasto qualunque costa una richiesta a Gemini, non i compiti;
- il lettore prova prima in locale e chiama il modello solo se serve.

Le immagini sono costruite qui: nessuna copertina vera, nessuna schermata
dell'utente.

Uso:
    python test_copertine.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

import actions.copertine as C
from core.console import assicura_utf8

assicura_utf8()

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


C.CARTELLA = Path(tempfile.mkdtemp(prefix="copertine_"))


def copertina(seme: int, larghezza: int = 150, altezza: int = 210) -> Image.Image:
    """Una copertina finta ma con struttura: bande, cornice, glifi.

    Una tinta piatta non servirebbe: il template matching normalizzato su
    due rettangoli uniformi dà punteggi senza senso, e il test direbbe
    tutt'altro da quello che succede su una copertina vera.
    """
    img = Image.new("RGB", (larghezza, altezza), (240, 240, 235))
    d = ImageDraw.Draw(img)
    colori = [(200, 40, 40), (40, 90, 200), (30, 150, 90), (230, 170, 20)]
    base = colori[seme % len(colori)]
    d.rectangle([0, 0, larghezza, altezza // 3], fill=base)
    for i in range(6):
        y = altezza // 3 + 12 + i * 14
        fine = larghezza - 20 - (i * 13 + seme * 7) % 60
        d.rectangle([14, y, fine, y + 6], fill=(60, 60, 60))
    d.rectangle([0, 0, larghezza - 1, altezza - 1], outline=(20, 20, 20), width=3)
    for i in range(seme + 2):
        d.ellipse([18 + i * 17, 16, 30 + i * 17, 28], fill=(255, 255, 255))
    return img


def libreria(copertine_dentro: list[tuple[Image.Image, int, int]],
             dimensione: tuple[int, int] = (1280, 717)) -> Image.Image:
    """Una schermata di libreria: sfondo chiaro e qualche copertina incollata."""
    schermo = Image.new("RGB", dimensione, (250, 250, 250))
    d = ImageDraw.Draw(schermo)
    d.rectangle([0, 0, dimensione[0], 54], fill=(35, 35, 45))
    for img, x, y in copertine_dentro:
        schermo.paste(img, (x, y))
    return schermo


def pagine_di_testo(dimensione: tuple[int, int] = (1280, 717)) -> Image.Image:
    """Due pagine del lettore: righe di testo su bianco, nessuna copertina."""
    schermo = Image.new("RGB", dimensione, (255, 255, 255))
    d = ImageDraw.Draw(schermo)
    for colonna in (60, 680):
        for i in range(40):
            y = 70 + i * 15
            d.rectangle([colonna, y, colonna + 480 - (i * 31) % 120, y + 4], fill=(40, 40, 40))
    return schermo


APP = "laz_ebook.exe"
LIBRO, ALTRO_LIBRO = "matematica_blu_vol2", "biologia_azzurro"

cop = copertina(1)
cop_altra = copertina(2)
# Nella schermata: la nostra a (300, 180), un'altra a (600, 180).
schermata = libreria([(cop, 300, 180), (cop_altra, 600, 180)])
centro_vero = ((300 + cop.width / 2) / schermata.width, (180 + cop.height / 2) / schermata.height)


# ══════════════════════════════════════════════════════════════════════
print("--- 1. senza aver imparato niente, non si riconosce ---")
C.dimentica()
check("non è imparata", not C.imparata(APP, LIBRO))
check("e non si trova", C.riconosci(schermata, APP, LIBRO) is None)

print("--- 2. imparata una volta, si ritrova ---")
check("impara dal centro dato dal modello", C.impara(schermata, centro_vero, APP, LIBRO))
check("ora è imparata", C.imparata(APP, LIBRO))
trovato = C.riconosci(schermata, APP, LIBRO)
check("la ritrova", trovato is not None)
if trovato:
    check("nel punto giusto (entro il 2% della schermata)",
          abs(trovato[0] - centro_vero[0]) < 0.02 and abs(trovato[1] - centro_vero[1]) < 0.02,
          f"(trovato {trovato[0]:.3f},{trovato[1]:.3f} — vero {centro_vero[0]:.3f},{centro_vero[1]:.3f})")

print("--- 3. la copertina spostata si ritrova comunque ---")
spostata = libreria([(cop_altra, 200, 180), (cop, 800, 400)])
atteso = ((800 + cop.width / 2) / spostata.width, (400 + cop.height / 2) / spostata.height)
trovato = C.riconosci(spostata, APP, LIBRO)
check("trovata nella posizione nuova", trovato is not None
      and abs(trovato[0] - atteso[0]) < 0.02 and abs(trovato[1] - atteso[1]) < 0.02, str(trovato))

print("--- 4. la finestra ridimensionata non la perde ---")
# La libreria disegnata più piccola: le copertine sono più piccole, ed è
# il caso per cui esistono le SCALE.
piccola = libreria([(cop.resize((int(cop.width * 0.8), int(cop.height * 0.8))), 240, 140)],
                   dimensione=(1024, 574))
trovato = C.riconosci(piccola, APP, LIBRO)
check("trovata all'80% della dimensione", trovato is not None, str(trovato))
grande = libreria([(cop.resize((int(cop.width * 1.25), int(cop.height * 1.25))), 400, 200)],
                  dimensione=(1600, 900))
check("e al 125%", C.riconosci(grande, APP, LIBRO) is not None)

print("--- 5. un libro diverso non passa per questo ---")
check("l'altro libro non è imparato", not C.imparata(APP, ALTRO_LIBRO))
check("e non si riconosce", C.riconosci(schermata, APP, ALTRO_LIBRO) is None)
C.impara(schermata, ((600 + cop_altra.width / 2) / schermata.width,
                     (180 + cop_altra.height / 2) / schermata.height), APP, ALTRO_LIBRO)
c1 = C.riconosci(schermata, APP, LIBRO)
c2 = C.riconosci(schermata, APP, ALTRO_LIBRO)
check("i due libri finiscono in due punti diversi",
      c1 is not None and c2 is not None and abs(c1[0] - c2[0]) > 0.15, f"({c1} / {c2})")

print("--- 6. senza la copertina sullo schermo non si clicca ---")
senza = libreria([(cop_altra, 300, 180)])
check("copertina assente: niente", C.riconosci(senza, APP, LIBRO) is None)
check("due pagine di testo non sono una copertina",
      C.riconosci(pagine_di_testo(), APP, LIBRO) is None)
check("uno schermo vuoto nemmeno",
      C.riconosci(Image.new("RGB", (1280, 717), (255, 255, 255)), APP, LIBRO) is None)

print("--- 7. ogni app ha le sue copertine ---")
check("bsmart non vede quelle di laZ", not C.imparata("mybsmart.exe", LIBRO))
C.impara(schermata, centro_vero, "mybsmart.exe", LIBRO)
check("ora sì", C.imparata("mybsmart.exe", LIBRO))
C.dimentica("mybsmart.exe")
check("dimenticare un'app non tocca l'altra",
      not C.imparata("mybsmart.exe", LIBRO) and C.imparata(APP, LIBRO))

print("--- 8. un guasto costa una richiesta a Gemini, non i compiti ---")
check("un'immagine che non è un'immagine", C.riconosci("non sono un'immagine", APP, LIBRO) is None)
check("None non fa esplodere niente", C.riconosci(None, APP, LIBRO) is None)
check("imparare senza id non fa niente", not C.impara(schermata, centro_vero, APP, ""))
check("un centro assurdo si rifiuta", not C.impara(schermata, (5.0, 5.0), APP, "fuori"))
rotto = C.CARTELLA / f"laz_ebook_{LIBRO}.png"
rotto.write_bytes(b"non e' un png")
check("un file rovinato non solleva", C.riconosci(schermata, APP, LIBRO) is None)
C.dimentica(APP, LIBRO)

print("--- 9. il lettore prova prima in locale ---")
sorgente = (Path(__file__).resolve().parent / "actions" / "lettore_libri.py").read_text(encoding="utf-8")
corpo = sorgente.split("def _apri_libro", 1)[1].split("\n    def ", 1)[0]
check("chiede a copertine.riconosci", "copertine.riconosci" in corpo)
check("prima di chiamare guarda()",
      corpo.index("copertine.riconosci") < corpo.index("guarda(img"))
check("e chiama guarda solo se il locale non ha trovato",
      "if centro_locale is not None:" in corpo and "else:" in corpo)
check("impara dopo un'apertura riuscita", "copertine.impara" in corpo)
check("ma non se era già riconosciuta in locale",
      "if centro_locale is None:" in corpo)
check("studio_libro (senza libro deciso) usa ancora il modello",
      "if self.libro is not None:" in corpo)

print("--- 10. due volumi della stessa collana: non si indovina, si chiede ---")
# È il guasto del 2026-09-19: nella libreria di laZ ci sono due volumi di
# Matematica multimediale.blu, e V.O.I.D. apriva il Volume 1 al posto del
# 2. Le copertine sono la stessa grafica con un numero diverso.
C.dimentica()


def volume(numero: int) -> Image.Image:
    img = copertina(1)          # stessa identica grafica
    d = ImageDraw.Draw(img)
    d.rectangle([110, 175, 140, 200], fill=(255, 255, 255))
    d.text((118, 180), str(numero), fill=(0, 0, 0))
    return img


vol1, vol2 = volume(1), volume(2)
solo_vol1 = libreria([(vol1, 300, 180)])
tutti_e_due = libreria([(vol1, 300, 180), (vol2, 600, 180)])
C.impara(tutti_e_due, ((300 + vol1.width / 2) / tutti_e_due.width,
                       (180 + vol1.height / 2) / tutti_e_due.height), APP, "blu_vol1")
C.impara(tutti_e_due, ((600 + vol2.width / 2) / tutti_e_due.width,
                       (180 + vol2.height / 2) / tutti_e_due.height), APP, "blu_vol2")
# Nella schermata c'è SOLO il volume 1: chiedere il 2 non deve trovarlo lì.
trovato2 = C.riconosci(solo_vol1, APP, "blu_vol2")
check("il volume 2 non si trova dove c'è solo il volume 1", trovato2 is None, str(trovato2))
# E con tutti e due presenti, ognuno va al suo posto o si dichiara incerto.
t1 = C.riconosci(tutti_e_due, APP, "blu_vol1")
t2 = C.riconosci(tutti_e_due, APP, "blu_vol2")
check("col volume 1 non si finisce sul 2",
      t1 is None or abs(t1[0] - (300 + vol1.width / 2) / tutti_e_due.width) < 0.05, str(t1))
check("col volume 2 non si finisce sull'1",
      t2 is None or abs(t2[0] - (600 + vol2.width / 2) / tutti_e_due.width) < 0.05, str(t2))
C.dimentica()
C.impara(schermata, centro_vero, APP, LIBRO)

print("--- 11. il ritaglio non esce dalla schermata ---")
bordo = libreria([(cop, 0, 0)])
check("copertina all'angolo: si impara comunque",
      C.impara(bordo, (cop.width / 2 / bordo.width, cop.height / 2 / bordo.height), APP, "angolo"))
ritaglio = Image.open(C.CARTELLA / "laz_ebook_angolo.png")
check("e il ritaglio ha una dimensione sensata",
      20 <= ritaglio.width <= bordo.width and 20 <= ritaglio.height <= bordo.height,
      f"({ritaglio.size})")

# ══════════════════════════════════════════════════════════════════════
shutil.rmtree(C.CARTELLA, ignore_errors=True)

print()
print(f"Totale: {ok} OK, {fail} FAIL")
if fail:
    sys.exit(1)
