"""
test_libri.py
--------------
Verifica la scelta del libro (actions/libri.py, config/libri.json) e il
lettore che apre QUEL libro, senza app vere e senza Gemini.

Il guasto da cui nasce: nella libreria di laZ Ebook ci sono due volumi di
Matematica multimediale.blu, e chiesta la pagina 1131 V.O.I.D. ha aperto
il Volume 1 (visto il 2026-09-19). Qui si prova che:
- un nome esatto o un alias sceglie un libro solo, senza modello;
- un nome ambiguo o poco somigliante fa CHIEDERE, uno inesistente lo dice;
- nella libreria si clicca il pulsante sotto il titolo giusto, e il
  Volume 1 non passa per il Volume 2;
- una pagina rifiutata dal lettore fa riaprire il libro una volta, poi
  fermarsi dicendolo;
- il libro lasciato aperto si riusa solo se nessuno l'ha toccato;
- i compiti avvisano a voce, liberano lo schermo e si fermano a comando.

Uso:
    python test_libri.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

import actions.compiti_libro as C
import actions.lettore_libri as L
from actions import libri as B
from core.console import assicura_utf8

# Le copertine imparate vanno in una cartella usa e getta: senza questo i
# test scrivevano ritagli finti in .cache/copertine, e a una richiesta vera
# V.O.I.D. avrebbe provato a "riconoscerli" sulla libreria dell'utente.
L.copertine.CARTELLA = Path(tempfile.mkdtemp(prefix="void_test_copertine_"))
# Ogni scenario e' un mondo nuovo, e un libro mai aperto non ha una
# copertina imparata: dimenticare il libro aperto dimentica anche il suo
# ritaglio, altrimenti uno scenario lo farebbe "riconoscere" a quelli dopo.
_vera_dimentica = L.dimentica


def _dimentica_tutto(app=None):
    _vera_dimentica(app)
    L.copertine.dimentica()


L.dimentica = _dimentica_tutto  # type: ignore[assignment]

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


def esito(s: B.Scelta) -> str:
    if s.libro is not None:
        return s.libro.id
    if s.domanda:
        return "DOMANDA:" + ",".join(sorted(c.id for c in s.candidati))
    if s.errore:
        return "ERRORE"
    return "VUOTA"


# Una libreria di prova, fissa: i test non dipendono da come l'utente
# compila il suo config/libri.json.
VOL1 = B.Libro("mate_1", "Matematica multimediale.blu", "Volume 1 con Tutor", "matematica", "laz",
               ("matematica 1", "mate 1", "volume 1"), (("1", "700"),))
VOL2 = B.Libro("mate_2", "Matematica multimediale.blu", "Volume 2 con Tutor", "matematica", "laz",
               ("matematica 2", "mate 2", "volume 2"), (("701", "1400"),))
# Biologia.azzurro numera le pagine per sezione: B24, B25.
BIO = B.Libro("bio", "Biologia.azzurro", "Ecologia, biodiversità, cellula", "biologia", "laz", ("biologia", "bio"),
              (("B1", "B300"),))
TERRA = B.Libro("terra", "La scienza del pianeta Terra", "", "scienze della terra", "laz",
                ("scienze della terra", "astronomia"))
LIBRI = [VOL1, VOL2, BIO, TERRA]


print("--- 1. nomi esatti e alias: nessun modello, nessun dubbio ---")
for detto, atteso in (("mate 1", "mate_1"), ("Matematica 2", "mate_2"), ("VOLUME 2", "mate_2"),
                      ("biologia", "bio"), ("Biologia.azzurro", "bio"), ("bio", "bio"),
                      ("mate_2", "mate_2"), ("la scienza del pianeta terra", "terra"),
                      ("Matematica multimediale.blu Volume 1 con Tutor", "mate_1"), ("  Biología ", "bio")):
    check(f"«{detto}» → {atteso}", esito(B.scegli(detto, libri=LIBRI)) == atteso,
          f"({esito(B.scegli(detto, libri=LIBRI))})")

print("--- 2. nomi ambigui: chiede, non tira a indovinare ---")
s = B.scegli("Matematica multimediale.blu", libri=LIBRI)
check("il titolo comune ai due volumi: chiede quale", esito(s) == "DOMANDA:mate_1,mate_2", f"({esito(s)})")
check("e la domanda dice i due libri e come richiamare", "NON HO ANCORA COMINCIATO" in s.domanda
      and "Volume 1 con Tutor" in s.domanda and "Volume 2 con Tutor" in s.domanda and "'libro'" in s.domanda,
      f"({s.domanda})")
s = B.scegli("matematica", libri=LIBRI)
check("«matematica» è la materia di tutti e due (non un alias): chiede", esito(s).startswith("DOMANDA"),
      f"({esito(s)})")
s = B.scegli("Matematica multimediale.blu", pagine=[1131], libri=LIBRI)
check("ma con la pagina 1131 e le pagine dei volumi note: il Volume 2", esito(s) == "mate_2", f"({esito(s)})")
s = B.scegli("Matematica multimediale.blu", pagine=[1131], libri=[
    B.Libro("a", "Matematica multimediale.blu", "Volume 1 con Tutor"),
    B.Libro("b", "Matematica multimediale.blu", "Volume 2 con Tutor")])
check("pagine dei volumi non note: chiede lo stesso", esito(s) == "DOMANDA:a,b", f"({esito(s)})")
s = B.scegli("scienze terra", libri=LIBRI)
check("«scienze terra», somigliante a uno solo ma non abbastanza: chiede conferma",
      esito(s) == "DOMANDA:terra" and "il più simile" in s.domanda, f"({esito(s)}: {s.domanda[:80]})")
s = B.scegli("matematica", libri=[B.Libro("x", "Matematica.verde", alias=("matematica verde",)),
                                   B.Libro("y", "Matematica.rossa", alias=("matematica rossa",))])
check("due candidati vicini per somiglianza: chiede", esito(s).startswith("DOMANDA"), f"({esito(s)})")

print("--- 3. nomi inesistenti: lo dice ---")
for detto in ("storia", "fisica", "italiano", "matematica 3", "chimica organica", "scienze naturali"):
    s = B.scegli(detto, libri=LIBRI)
    check(f"«{detto}»: non c'è, e dice quali ci sono", s.errore != "" and "Biologia.azzurro" in s.errore,
          f"({esito(s)})")
s = B.scegli("mate 1", pagine=[1131], libri=LIBRI)
check("la pagina fuori dal libro scelto: si ferma prima di aprirlo", "1131" in s.errore and "700" in s.errore,
      f"({s.errore})")
check("somiglianza per errori di battitura: «biolgia» → bio", esito(B.scegli("biolgia", libri=LIBRI)) == "bio")
check("libri.json assente: scelta vuota, si fa come prima",
      esito(B.scegli("matematica", libri=[])) == "VUOTA"
      and B.carica(Path(tempfile.gettempdir()) / "non_esiste_libri.json") == [])
rotto = Path(tempfile.mkdtemp(prefix="void_test_libri_")) / "libri.json"
rotto.write_text("{ non è json", encoding="utf-8")
try:
    B.carica(rotto)
    check("libri.json rotto: errore chiaro", False)
except B.LibriError as e:
    check("libri.json rotto: errore chiaro", "libri.json" in str(e), f"({e})")

print("--- 3-bis. pagine con la lettera della sezione (Biologia.azzurro) ---")
for detto, atteso in (("B24", ("B", 24)), ("b24", ("B", 24)), (" B 24 ", ("B", 24)), (1131, ("", 1131)),
                      ("1131", ("", 1131))):
    check(f"«{detto}» → {atteso}", B.parti_pagina(detto) == atteso, f"({B.parti_pagina(detto)})")
check("quello che non è una pagina si riconosce", B.parti_pagina("fondamentali") is None)
check("l'etichetta è quella da scrivere nel riquadro", B.etichetta("b24") == "B24" and B.etichetta(1131) == "1131")
check("la pagina dopo tiene la lettera", B.pagina_vicina("B24") == "B25" and B.pagina_vicina("1131") == "1132")
check("la pagina di sinistra della coppia", B.pagina_pari("B25") == "B24" and B.pagina_pari("B24") == "B24"
      and B.pagina_pari(1131) == "1130")
check("due scritture della stessa pagina", B.stessa_pagina("b24", "B24") and not B.stessa_pagina("B24", "B25"))
check("il libro a sezioni sa quali pagine ha", BIO.ha_pagina("B24") is True and BIO.ha_pagina("B900") is False)
check("un numero senza lettera non è una sua pagina", BIO.ha_pagina(24) is False)
s = B.scegli("biologia", pagine=["B24"], libri=LIBRI)
check("«biologia» con pag B24: si parte", esito(s) == "bio", f"({esito(s)})")
s = B.scegli("biologia", pagine=["B900"], libri=LIBRI)
check("pag B900, che il libro non ha: si ferma e dice l'intervallo",
      "B900" in s.errore and "da B1 a B300" in s.errore, f"({s.errore})")
check("gli intervalli si leggono anche scritti come numeri",
      B._intervalli([1, 740]) == (("1", "740"),) and B._intervalli([["B1", "B300"], ["C1", "C40"]])
      == (("B1", "B300"), ("C1", "C40")))
check("una consegna con la lettera: «pag B24 n 3, 5»",
      [(r.pagina, r.numeri) for r in C.riferimenti("pag B24 n 3, 5")] == [("B24", ["3", "5"])],
      f"({[(r.pagina, r.numeri) for r in C.riferimenti('pag B24 n 3, 5')]})")


print("--- 4. il config/libri.json vero ---")
veri = B.carica()
check("si legge, e ha libri", len(veri) >= 1, f"({len(veri)})")
check("ogni id è unico", len({b.id for b in veri}) == len(veri))
doppi = {n for b in veri for n in b.alias if sum(B.normalizza(n) in x.nomi() for x in veri) > 1}
check("nessun alias vale per due libri", not doppi, f"({doppi})")
if any(b.id == "matematica_blu_2" for b in veri):
    check("«matematica» → Volume 2", esito(B.scegli("matematica")) == "matematica_blu_2")
    check("«matematica 1» → Volume 1", esito(B.scegli("matematica 1")) == "matematica_blu_1")
    check("«Matematica multimediale.blu» → chiede", esito(B.scegli("Matematica multimediale.blu")).startswith("DOMANDA"))
check("«chimica», con la pagina del registro → Chimica più",
      esito(B.scegli("chimica", pagine=["394"])) == "chimica_piu", f"({esito(B.scegli('chimica', pagine=['394']))})")

print("--- 5. il titolo letto nella libreria ---")
check("titolo e volume esatti", B.titolo_coincide("Matematica multimediale.blu Volume 2 con Tutor", VOL2) == 1.0)
check("il Volume 1 non passa per il Volume 2", B.titolo_coincide("Matematica multimediale.blu Volume 1 con Tutor",
                                                                  VOL2) == 0.0)
check("una lettera letta male sì", B.titolo_coincide("Matematica multimediale.bIu Volume 2 con Tutor", VOL2) > 0.9)
# Il libro di chimica mancava da libri.json (2026-09-24: "non ho il libro di
# chimica"), e la sua copertina aggiunge una coda al sottotitolo.
CHIMICA = B.Libro("chimica_piu", "Chimica più", "Dalla materia all'elettrochimica", "chimica", "laz", ("chimica",))
check("una coda in più nella libreria: è lui",
      B.titolo_coincide("Chimica più Dalla materia all'elettrochimica con Gli elementi chimici basteranno?",
                        CHIMICA) > L.SOGLIA_TITOLO)
check("ma una coda con un altro numero di volume no",
      B.titolo_coincide("Matematica multimediale.blu Volume 2 con Tutor Esercizi 1", VOL2) == 0.0)
centro, _ = L.scegli_nella_libreria(
    [{"titolo": "Chimica più", "sottotitolo": "Dalla materia all'elettrochimica con Gli elementi chimici basteranno?",
      "centro": (0.3, 0.5)},
     {"titolo": "Matematica multimediale.blu", "sottotitolo": "Volume 2 con Tutor", "centro": (0.6, 0.5)}], CHIMICA)
check("nella libreria clicca Chimica più", centro == (0.3, 0.5), f"({centro})")
voci = [{"titolo": "Biologia.azzurro", "sottotitolo": "Ecologia, biodiversità, cellula", "centro": (0.1, 0.5)},
        {"titolo": "Matematica multimediale.blu", "sottotitolo": "Volume 1 con Tutor", "centro": (0.4, 0.5)},
        {"titolo": "Matematica multimediale.blu", "sottotitolo": "Volume 2 con Tutor", "centro": (0.6, 0.5)}]
centro, letto = L.scegli_nella_libreria(voci, VOL2)
check("fra i due volumi clicca il 2", centro == (0.6, 0.5) and "Volume 2" in letto, f"({centro}, {letto})")
centro, _ = L.scegli_nella_libreria(voci[:2], VOL2)
check("il Volume 2 non c'è: non clicca il 1", centro is None)
centro, _ = L.scegli_nella_libreria([voci[2], {**voci[2], "centro": (0.9, 0.5)}], VOL2)
check("lo stesso titolo due volte: non sceglie", centro is None)
centro, _ = L.scegli_nella_libreria([{"titolo": "Matematica multimediale.blu", "sottotitolo": "",
                                      "centro": (0.5, 0.5)}], VOL2)
check("titolo senza volume, chiesto un volume: non clicca", centro is None)

vero_chiedi_json = C.chiedi_json
C.chiedi_json = lambda motore, parti, *a, **k: {  # type: ignore[assignment]
    "schermata": "libreria", "descrizione": "4 libri", "libri": [
        {"titolo": "Matematica multimediale.blu", "sottotitolo": "Volume 1 con Tutor",
         "pulsante": [540, 350, 590, 480]},
        {"titolo": "Matematica multimediale.blu", "sottotitolo": "Volume 2 con Tutor",
         "pulsante": [540, 510, 590, 640]}]}
stato = L.guarda(Image.new("RGB", (1000, 600)), "matematica", "gemini", L.LAZ, VOL2)
check("guarda con il libro (Gemini): il centro del pulsante del Volume 2",
      stato["centro"] == (0.575, 0.565) and "Volume 2" in stato["titolo_scelto"], f"({stato['centro']})")
check("e i titoli letti, per i messaggi", len(stato["titoli"]) == 2)
C.chiedi_json = lambda motore, parti, *a, **k: {  # type: ignore[assignment]
    "schermata": "libreria", "descrizione": "", "libri": [
        {"titolo": "Matematica multimediale.blu", "sottotitolo": "Volume 2 con Tutor", "punto": [500, 300]}]}
stato = L.guarda(Image.new("RGB", (1000, 600)), "matematica", "claude_sonnet", L.LAZ, VOL2)
check("guarda con il libro (Claude): il punto in pixel diventa il centro", stato["centro"] == (0.5, 0.5),
      f"({stato['centro']})")
C.chiedi_json = vero_chiedi_json  # type: ignore[assignment]

print("--- 6. il riquadro del numero di pagina ---")
a = np.zeros((40, 120, 3), dtype=np.uint8)
b = a.copy()
b[10:30, 20:100] = 255          # un numero diverso: tanti punti cambiati
c = a.copy()
c[0, 0] = 255                   # un punto di antialias
check("lo stesso numero: uguale", L.riquadro_uguale(a, c))
check("un altro numero: diverso", not L.riquadro_uguale(a, b))


def riquadro(testo: str) -> Any:
    """Il riquadro di laZ Ebook, piccolo come sullo schermo vero."""
    from PIL import ImageDraw, ImageFont

    img = Image.new("RGB", (120, 40), "white")
    disegno = ImageDraw.Draw(img)
    disegno.rectangle((5, 5, 114, 34), outline=(60, 60, 60))
    disegno.text((22, 14), testo, fill="black", font=ImageFont.load_default(size=11))
    return np.asarray(img)


# Il guasto vero del 2026-09-19: due cifre su nove cambiano meno dell'1%
# del riquadro, e la pagina cambiata sembrava rifiutata.
check("«1130-1131» → «1132-1133»: diverso (cambiano due cifre sole)",
      not L.riquadro_uguale(riquadro("1130-1131"), riquadro("1132-1133")))
check("«1130-1131» ridisegnato: uguale", L.riquadro_uguale(riquadro("1130-1131"), riquadro("1130-1131")))

# Dopo Invio: il lettore resta dov'e' (gia' su quella pagina) o si muove.
import time  # noqa: E402

FERME = np.zeros((40, 60, 3), dtype=np.int16)
MOSSE = np.full((40, 60, 3), 200, dtype=np.int16)
PRIMA = riquadro("1130-1131")
inizio = time.monotonic()
mosso = L.aspetta_cambio(lambda: FERME, lambda: PRIMA, FERME, PRIMA, 6.0)
durata = time.monotonic() - inizio
check("già su quella pagina: «ferma» in un secondo, non nei 6 del tetto",
      not mosso and durata < L.FERMO_DOPO_S + 0.6, f"({durata:.2f}s)")
campo = [riquadro("1131"), riquadro("1131"), riquadro("1131")]
sequenza = [FERME, FERME, FERME, MOSSE]
inizio = time.monotonic()
mosso = L.aspetta_cambio(lambda: sequenza.pop(0) if len(sequenza) > 1 else sequenza[0],
                         lambda: campo.pop(0) if campo else riquadro("1132-1133"), FERME, PRIMA, 6.0)
check("pagina nuova: appena le pagine cambiano", mosso and time.monotonic() - inizio < 1.5)
inizio = time.monotonic()
mosso = L.aspetta_cambio(lambda: FERME, lambda: riquadro("1131"), FERME, PRIMA, 1.0)
check("riquadro diverso e pagine ferme: si aspetta fino al tetto, poi «ferma»",
      not mosso and time.monotonic() - inizio >= 0.9)


print("--- 6-ter. l'avviso «numero di pagina valido» non è un cambio pagina ---")
rng2 = np.random.default_rng(7)
PAGINE_PRIMA = rng2.integers(0, 255, (40, 60, 3)).astype(np.int16)
PAGINE_DOPO = rng2.integers(0, 255, (40, 60, 3)).astype(np.int16)
# Il velo misurato sull'app vera: tutte le pagine al 70% della luce, con
# sopra il riquadro chiaro dell'avviso.
con_velo = (PAGINE_PRIMA * 0.7).astype(np.int16)
con_velo[18:22, 24:36] = 240             # il riquadro dell'avviso: poca area, come quello vero
check("velo scuro sulle stesse pagine: è l'avviso, non una pagina nuova",
      L.solo_un_avviso(con_velo, PAGINE_PRIMA))
check("pagina voltata davvero: non è un avviso", not L.solo_un_avviso(PAGINE_DOPO, PAGINE_PRIMA))
check("niente di cambiato: non è un avviso", not L.solo_un_avviso(PAGINE_PRIMA, PAGINE_PRIMA))
check("una pagina nuova più scura, ma non un velo: non è un avviso",
      not L.solo_un_avviso((PAGINE_DOPO * 0.7).astype(np.int16), PAGINE_PRIMA))


print("--- 6-bis. la finestra davanti dev'essere anche ridisegnata ---")
# Il guasto vero del 2026-09-20: laZ Ebook stava dietro il terminale, e'
# stata portata davanti, Windows diceva che il primo piano era suo, e la
# fotografia ha preso i pixel della finestra di prima.
VECCHIA_FINESTRA = np.zeros((30, 40, 3), dtype=np.int16)
NUOVA_FINESTRA = np.full((30, 40, 3), 180, dtype=np.int16)
vero_grezzo = L._schermo_grezzo
try:
    coda = [VECCHIA_FINESTRA, VECCHIA_FINESTRA, NUOVA_FINESTRA]
    L._schermo_grezzo = lambda h: coda.pop(0) if len(coda) > 1 else coda[0]  # type: ignore[assignment]
    check("aspetta finché i pixel cambiano davvero", L._attendi_ridisegno(1, VECCHIA_FINESTRA, 2.0))
    L._schermo_grezzo = lambda h: VECCHIA_FINESTRA  # type: ignore[assignment]
    inizio = time.monotonic()
    check("schermo che non si ridisegna: lo dice invece di fotografare l'altra finestra",
          not L._attendi_ridisegno(1, VECCHIA_FINESTRA, 0.5) and time.monotonic() - inizio >= 0.4)
    check("senza un «prima» da confrontare non aspetta", not L._attendi_ridisegno(1, None, 5.0))

    # E chi porta la finestra davanti si ferma invece di fotografare
    # quella di qualcun altro.
    if sys.platform == "win32":
        import win32gui as _w

        FINESTRA, ALTRA = 501, 502
        veri = (_w.GetForegroundWindow, L._processo, L.ATTESA_RIDISEGNO_S)
        # Prima c'e' davanti un'altra applicazione; dopo lo scambio Windows
        # dice che il primo piano e' nostro, ma i pixel non cambiano mai:
        # e' il guasto vero del 2026-09-20.
        sguardi = [0]

        def _davanti() -> int:
            sguardi[0] += 1
            return ALTRA if sguardi[0] == 1 else FINESTRA

        _w.GetForegroundWindow = _davanti  # type: ignore[assignment]
        L._processo = lambda h: "laz_ebook.exe" if h == FINESTRA else "altra.exe"  # type: ignore[assignment]
        L.ATTESA_RIDISEGNO_S = 0.3
        vero_rect_p = _w.GetWindowRect
        try:
            # Con due schermi la finestra davanti sta spesso sull'ALTRO
            # monitor: li' non copre niente, e aspettare un ridisegno che
            # non puo' arrivare faceva dire "resta coperta" a schermo
            # libero (visto il 2026-09-20 con Visual Studio Code).
            _w.GetWindowRect = lambda h: (0, 0, 1000, 800) if h == FINESTRA else (2000, 0, 3000, 800)  # type: ignore[assignment]
            check("finestre su schermi diversi: non si sovrappongono",
                  not L._si_sovrappongono(FINESTRA, ALTRA))
            L._porta_davanti(FINESTRA, L.LAZ)
            check("e portare avanti la finestra non si lamenta", True)
            _w.GetWindowRect = lambda h: (0, 0, 1000, 800)  # type: ignore[assignment]
            check("stesso schermo: si sovrappongono", L._si_sovrappongono(FINESTRA, ALTRA))
            # Pixel che non cambiano: non ci si ferma qui (lo dice
            # _chi_copre, qui sotto), ma non si deve nemmeno sbagliare.
            L._porta_davanti(FINESTRA, L.LAZ)
            check("pixel fermi: lo annota e va avanti", True)
        except L.LettoreError as e:
            check("portare avanti la finestra non solleva errori", False, f"({e})")
        finally:
            _w.GetWindowRect = vero_rect_p  # type: ignore[assignment]
            _w.GetForegroundWindow, L._processo, L.ATTESA_RIDISEGNO_S = veri  # type: ignore[assignment]

        # Una finestra "sempre in primo piano" copre anche chi ha il primo
        # piano: il 2026-09-20 era l'app Claude sopra laZ Ebook, e le
        # fotografie prendevano lei.
        veri2 = (L.finestra_sotto, L._processo)
        L._processo = lambda h: "laz_ebook.exe" if h == FINESTRA else "claude.exe"  # type: ignore[assignment]
        try:
            L.finestra_sotto = lambda x, y: ALTRA  # type: ignore[assignment]
            check("finestra sopra la nostra: si dice chi è", "claude" in L._chi_copre(FINESTRA, 10, 10, L.LAZ),
                  f"({L._chi_copre(FINESTRA, 10, 10, L.LAZ)})")
            L.finestra_sotto = lambda x, y: FINESTRA  # type: ignore[assignment]
            check("niente sopra: nessun avviso", L._chi_copre(FINESTRA, 10, 10, L.LAZ) == "")
        finally:
            L.finestra_sotto, L._processo = veri2  # type: ignore[assignment]
finally:
    L._schermo_grezzo = vero_grezzo  # type: ignore[assignment]


print("--- 7. il lettore apre QUEL libro, e si ferma se la pagina non c'è ---")
if sys.platform == "win32":
    import win32gui

    FINTA = 777
    clic: list[tuple[int, int]] = []
    schermate: list[dict[str, Any]] = []
    avvisi: list[str] = []
    pagine_ora = {"img": np.zeros((40, 60, 3), dtype=np.int16)}
    nomi = ("avvia", "prepara_finestra", "_attendi_calma", "fotografa", "guarda", "_clic_schermo",
            "_pagine_ridotte", "finestre", "PAUSA_CARICAMENTO_S", "CARTELLA_DIAGNOSI", "punto_sullo_schermo")
    veri_l = {n: getattr(L, n) for n in nomi}
    vero_rect, vero_davanti = win32gui.GetWindowRect, win32gui.GetForegroundWindow
    guardati: list[Any] = []
    L.avvia = lambda app=None: FINTA  # type: ignore[assignment]
    L.prepara_finestra = lambda h, app=None: None  # type: ignore[assignment]
    L._attendi_calma = lambda h, prima, massimo, app=None, pagine=False: True  # type: ignore[assignment]
    L.fotografa = lambda h, app=None: (Image.new("RGB", (1000, 500)), (0, 0))  # type: ignore[assignment]
    L._clic_schermo = lambda h, x, y, app=None: clic.append((x, y))  # type: ignore[assignment]
    L._pagine_ridotte = lambda h, app=None: pagine_ora["img"]  # type: ignore[assignment]
    L.finestre = lambda app=None: [FINTA]  # type: ignore[assignment]
    L.punto_sullo_schermo = lambda h, punto: (30, 54)  # type: ignore[assignment]
    L.PAUSA_CARICAMENTO_S = 0.0
    L.CARTELLA_DIAGNOSI = Path(tempfile.mkdtemp(prefix="void_test_diagnosi_"))
    win32gui.GetWindowRect = lambda h: (0, 0, 1000, 500)  # type: ignore[assignment]
    win32gui.GetForegroundWindow = lambda: FINTA  # type: ignore[assignment]

    def in_fila(*stati: dict[str, Any]) -> None:
        schermate[:] = list(stati)
        clic.clear()

        def guarda_finto(img: Any, materia: str, motore: str = "gemini", app: Any = None, libro: Any = None) -> Any:
            guardati.append(libro)
            return schermate.pop(0) if len(schermate) > 1 else schermate[0]

        L.guarda = guarda_finto  # type: ignore[assignment]

    LIBRERIA = {"schermata": "libreria", "descrizione": "i libri", "centro": (0.6, 0.2),
                "titolo_scelto": "Matematica multimediale.blu Volume 2 con Tutor", "titoli": ["..."]}
    SENZA = {"schermata": "libreria", "descrizione": "i libri", "centro": None, "titoli": ["Biologia.azzurro"]}

    def lettore_con(esiti: list[Any], libro: Any = VOL2) -> L.Lettore:
        lettore = L.Lettore("matematica", libro=libro, avvisa=avvisi.append)
        coda = list(esiti)
        lettore._scrivi_pagina = lambda h, n: coda.pop(0) if len(coda) > 1 else coda[0]  # type: ignore[method-assign]
        return lettore

    try:
        L.dimentica()
        in_fila({"schermata": "lettore", "descrizione": "un libro"}, LIBRERIA)
        guardati.clear()
        lettore = lettore_con(["cambiata"])
        png = lettore.pagina(1130)
        check("il libro giusto: torna alla libreria e clicca il suo pulsante", clic == [(30, 54), (600, 100)]
              and png is not None, f"({clic})")
        check("al modello si passa il libro, non la materia", bool(guardati) and guardati[-1] is VOL2)
        check("e avvisa a voce che il libro è aperto", avvisi[-1:] == [f"libro aperto: {VOL2.nome}"], f"({avvisi})")

        L.dimentica()
        in_fila(SENZA)
        try:
            lettore_con(["cambiata"]).pagina(1130)
            check("titolo non trovato nella libreria: si ferma senza cliccare", False)
        except L.LettoreError as e:
            check("titolo non trovato nella libreria (due sguardi): si ferma senza cliccare",
                  clic == [] and "non trovo «Matematica multimediale.blu — Volume 2 con Tutor»" in str(e)
                  and "Biologia.azzurro" in str(e), f"({e})")

        # Un nuovo lavoro, lo schermo com'e' rimasto: il libro si riusa.
        L.dimentica()
        in_fila(LIBRERIA)
        lettore_con(["cambiata"]).pagina(1130)
        in_fila(LIBRERIA)
        clic.clear()
        guardati.clear()
        lettore_con(["cambiata"]).pagina(1132)
        check("stesso libro, schermo non toccato: niente libreria, niente modello", clic == [] and guardati == [],
              f"({clic}, {len(guardati)} sguardi)")
        scritte: list[int] = []
        in_fila(LIBRERIA)
        stessa = lettore_con(["cambiata"])
        stessa._scrivi_pagina = lambda h, n: scritte.append(n) or "cambiata"  # type: ignore[method-assign]
        png = stessa.pagina(1133)
        check("e la pagina chiesta è già sullo schermo (1132-1133): nessuna navigazione",
              scritte == [] and clic == [] and png is not None, f"({scritte})")

        # Un avviso rimasto aperto dalla richiesta prima ("numero di pagina
        # non valido"): le pagine sotto sono quelle di sempre, solo velate.
        # Va chiuso e si riparte puliti, senza ripassare dalla libreria —
        # con l'avviso aperto il riquadro del numero non si attiva nemmeno.
        import pyautogui as _pa

        PULITO = np.random.default_rng(5).integers(0, 255, (40, 60, 3)).astype(np.int16)
        VELATO = (PULITO * 0.7).astype(np.int16)
        VELATO[18:22, 24:36] = 240
        vera_press = _pa.press
        try:
            L.dimentica()
            pagine_ora["img"] = PULITO
            in_fila(LIBRERIA)
            lettore_con(["cambiata"]).pagina(1130)          # il ricordo: pagine pulite
            pagine_ora["img"] = VELATO                      # l'avviso è rimasto lì
            premuti: list[str] = []

            def chiude(tasto: str) -> None:
                premuti.append(tasto)
                pagine_ora["img"] = PULITO

            _pa.press = chiude  # type: ignore[assignment]
            in_fila(LIBRERIA)
            clic.clear()
            guardati.clear()
            png = lettore_con(["cambiata"]).pagina(1131)
            check("avviso rimasto aperto dalla richiesta prima: lo chiude e riusa il libro",
                  premuti[:1] == ["enter"] and clic == [] and guardati == [] and png is not None,
                  f"(tasti {premuti}, clic {clic})")
            # E se non si chiude, il libro non si riusa: si ripassa dalla libreria.
            pagine_ora["img"] = VELATO
            _pa.press = lambda tasto: premuti.append(tasto)  # type: ignore[assignment]
            in_fila({"schermata": "lettore", "descrizione": "un libro"}, LIBRERIA)
            lettore_con(["cambiata"]).pagina(1131)
            check("avviso che non si chiude: niente riuso, si ripassa dalla libreria",
                  clic == [(30, 54), (600, 100)], f"({clic})")
        finally:
            _pa.press = vera_press  # type: ignore[assignment]
            L.dimentica()
        # Qualcuno sfoglia il lettore fra un lavoro e l'altro.
        pagine_ora["img"] = np.full((40, 60, 3), 200, dtype=np.int16)
        in_fila({"schermata": "lettore", "descrizione": "un libro"}, LIBRERIA)
        lettore_con(["cambiata"]).pagina(1134)
        check("schermo toccato: si ripassa dalla libreria", clic == [(30, 54), (600, 100)], f"({clic})")
        in_fila({"schermata": "lettore", "descrizione": "un libro"}, LIBRERIA)
        lettore_con(["cambiata"], libro=VOL1).pagina(40)
        check("un altro libro chiesto: si ripassa dalla libreria", clic == [(30, 54), (600, 100)], f"({clic})")

        # La pagina rifiutata ("numero di pagina non valido"), una volta.
        L.dimentica()
        in_fila(LIBRERIA)
        lettore = lettore_con(["rifiutata", "cambiata"])
        png = lettore.pagina(1131)
        check("pagina rifiutata una volta: riapre il libro dalla libreria e va avanti",
              png is not None and clic.count((600, 100)) == 2, f"({clic})")
        L.dimentica()
        in_fila(LIBRERIA)
        try:
            lettore_con(["rifiutata"]).pagina(1131)
            check("pagina rifiutata due volte: si ferma e lo dice", False)
        except L.LettoreError as e:
            check("pagina rifiutata due volte: si ferma e lo dice", "pagina 1131 non esiste" in str(e)
                  and "Mi fermo" in str(e) and clic.count((600, 100)) == 2, f"({e})")
        check("e dopo un guasto non si ricorda il libro", L._RICORDO == {})

        # L'avviso che non si chiude con Invio: si insiste, e se resta lo
        # si dice invece di lasciare il lettore bloccato.
        import pyautogui as _p

        tasti: list[str] = []
        veri_tasti = (_p.press, L._attendi_calma, L._pagine_ridotte, L.nostra)
        PULITE = np.random.default_rng(11).integers(0, 255, (20, 30, 3)).astype(np.int16)
        VELATE = (PULITE * 0.7).astype(np.int16)
        try:
            L._attendi_calma = lambda h, prima, massimo, app=None, pagine=False: True  # type: ignore[assignment]
            L.nostra = lambda h, app=None: True  # type: ignore[assignment]
            schermo = {"ora": VELATE}
            L._pagine_ridotte = lambda h, app=None: schermo["ora"]  # type: ignore[assignment]

            def premi(t: str) -> None:
                tasti.append(t)
                if len(tasti) >= 2:          # il primo Invio non chiude, il secondo sì
                    schermo["ora"] = PULITE

            _p.press = premi  # type: ignore[assignment]
            L.Lettore("matematica", libro=VOL2)._chiudi_avviso(1, PULITE)
            # L'ultimo Esc non chiude l'avviso: lascia il cursore nel
            # riquadro del numero, che altrimenti resta in modifica.
            check("avviso che non si chiude al primo Invio: insiste, e poi esce dal riquadro",
                  tasti == ["enter", "esc", "esc"], f"({tasti})")
            tasti.clear()
            schermo["ora"] = VELATE
            _p.press = lambda t: tasti.append(t)  # type: ignore[assignment]
            try:
                L.Lettore("matematica", libro=VOL2)._chiudi_avviso(1, PULITE)
                check("avviso che non si chiude mai: lo dice", False)
            except L.LettoreError as e:
                check("avviso che non si chiude mai: lo dice", "avviso" in str(e) and len(tasti) == 3, f"({e})")
        finally:
            _p.press, L._attendi_calma, L._pagine_ridotte, L.nostra = veri_tasti  # type: ignore[assignment]
            L._pagine_ridotte = lambda h, app=None: pagine_ora["img"]  # type: ignore[assignment]

        fermati = threading.Event()
        fermati.set()
        try:
            L.Lettore("matematica", libro=VOL2, fermati=fermati).pagina(1130)
            check("fermato da fuori: non tocca niente", False)
        except L.LettoreError as e:
            check("fermato da fuori: non tocca niente", "fermato" in str(e))
    finally:
        for n, v in veri_l.items():
            setattr(L, n, v)
        win32gui.GetWindowRect, win32gui.GetForegroundWindow = vero_rect, vero_davanti  # type: ignore[assignment]
        L.dimentica()


print("--- 8. prepara: il libro si sceglie prima di toccare lo schermo ---")
vero_carica = B.carica
B.carica = lambda percorso=None: LIBRI  # type: ignore[assignment]
try:
    p = C.prepara({"materia": "matematica", "consegna": "pag 40 n 1", "modello": "gemini"})
    check("«matematica» con due volumi e pagina 40 (Volume 1 da 1 a 700): Volume 1",
          isinstance(p, C.Preparato) and p.libro is VOL1, f"({p})")
    p = C.prepara({"materia": "matematica", "consegna": "pag 1131 n 491", "modello": "gemini"})
    check("pag 1131: Volume 2", isinstance(p, C.Preparato) and p.libro is VOL2, f"({p})")
    p = C.prepara({"materia": "matematica", "libro": "mate 1", "consegna": "pag 1131 n 491", "modello": "gemini"})
    check("libro detto ma pagina fuori: non parte, e dice perché", isinstance(p, str) and "1131" in p, f"({p})")
    p = C.prepara({"materia": "storia", "consegna": "pag 12 n 3", "modello": "gemini"})
    check("materia senza libro: lo dice", isinstance(p, str) and "non ho un libro «storia»" in p, f"({p})")
    p = C.prepara({"materia": "Matematica multimediale.blu", "consegna": "pag 12 n 3", "modello": "gemini"})
    check("titolo comune ai due volumi, pagina 12: la pagina sceglie il Volume 1",
          isinstance(p, C.Preparato) and p.libro is VOL1, f"({p})")
    B.carica = lambda percorso=None: [B.Libro("a", "Matematica multimediale.blu", "Volume 1 con Tutor"),  # type: ignore[assignment]
                                      B.Libro("b", "Matematica multimediale.blu", "Volume 2 con Tutor")]
    p = C.prepara({"materia": "Matematica multimediale.blu", "consegna": "pag 12 n 3", "modello": "gemini"})
    check("nome ambiguo, pagine dei volumi non note: chiede quale", isinstance(p, str) and p.startswith("NON HO ANCORA COMINCIATO"), f"({p})")
    p = C.prepara({"materia": "matematica", "libro": "b", "consegna": "pag 1118 n 3", "modello": "gemini"})
    check("richiamato con l'id proposto: parte con quel libro", isinstance(p, C.Preparato) and p.libro is not None
          and p.libro.id == "b", f"({p})")
finally:
    B.carica = vero_carica  # type: ignore[assignment]


print("--- 9. svolgi: aggiornamenti a voce, schermo liberato, stop ---")


def finto_genera(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    testo = contenuto[-1] if isinstance(contenuto, list) else contenuto
    if "Cerca gli" in testo:
        return json.dumps({"pagina_visibile": "40", "esercizi": [
            {"numero": "1", "testo": "x^2-4>0", "completo": True,
             "conti": [{"azione": "disequazione", "espressione": "x^2-4>0"}]}], "non_trovati": []})
    return json.dumps({"esercizi": [{"numero": "1", "svolgimento": ["passo"], "risultato": "x<-2 o x>2"}]})


C.genera = finto_genera  # type: ignore[assignment]
cartella = Path(tempfile.mkdtemp(prefix="void_test_libri_compiti_"))
detti: list[str] = []
liberato: list[int] = []
percorso, riassunto = C.svolgi("pag 40 n 1", "matematica", None, lambda n: b"png", cartella=cartella,
                               a_voce=detti.append, fine_schermo=lambda: liberato.append(1),
                               libro=VOL1.nome, tempi=L.Tempi())
check("lo schermo si libera una volta, dopo le fotografie", liberato == [1])
check("a voce: quanti esercizi letti", any("ho letto 1 esercizi su 1" in d for d in detti), f"({detti})")
from docx import Document  # noqa: E402

testo_doc = "\n".join(p.text for p in Document(str(percorso)).paragraphs)
check("nel file c'è da quale libro", f"Libro: {VOL1.nome}" in testo_doc)
fermati = threading.Event()
fermati.set()
try:
    C.svolgi("pag 40 n 1", "matematica", None, lambda n: b"png", cartella=cartella, fermati=fermati)
    check("fermato: non sfoglia niente", False)
except C.CompitiError as e:
    check("fermato: non sfoglia niente, e lo dice", "mi sono fermato" in str(e))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
