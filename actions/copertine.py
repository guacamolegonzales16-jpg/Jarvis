"""
actions/copertine.py
--------------------
Riconoscere la copertina di un libro nella libreria senza chiedere a Gemini.

PERCHE'
Per aprire un libro il lettore fotografava la libreria e chiedeva a
Gemini l'elenco dei titoli con i loro pulsanti — fino a due volte, perche'
il modello ogni tanto salta una riga. Sono due richieste di rete con
un'immagine dentro, ed e' la fase piu' lenta e piu' variabile dei compiti:
misurata il 2026-09-19 fra 2,3 e 11,8 secondi per la stessa identica
lettura, a seconda di quanto fosse carico il modello.

Ma da quando `config/libri.json` dice **esattamente** quale libro aprire,
quella domanda non serve piu' a decidere: serve solo a trovare **dove** sta
la copertina sullo schermo. E trovare un'immagine dentro un'altra immagine
e' esattamente cio' che fa il template matching di OpenCV, in locale, in
qualche decina di millisecondi.

COME SI IMPARA UNA COPERTINA
Non esiste un archivio di copertine da scaricare, e non si vuole
scaricarlo: il libro e' dell'utente e resta nella sua app. Quindi il
ritaglio se lo fa V.O.I.D. da solo, la prima volta che apre quel libro
seguendo Gemini. Da li' in poi quel libro si riconosce da solo, e Gemini
interviene solo se il riconoscimento fallisce — libreria cambiata,
finestra ridimensionata, libro nuovo.

Vuol dire che **la prima apertura di ogni libro costa come prima**: e'
il prezzo di non avere un archivio, e si paga una volta sola per libro.

PERCHE' MULTI-SCALA
La finestra dell'app non e' sempre grande uguale, e la libreria ridispone
le copertine: la stessa copertina puo' essere sullo schermo piu' grande o
piu' piccola di quando e' stata imparata. Si prova quindi il modello a
piu' ingrandimenti e si tiene il migliore. Sotto SOGLIA non si clicca:
meglio pagare una richiesta a Gemini che cliccare sul libro sbagliato.

PERCHE' NON PUO' CLICCARE A CASO
Una copertina e' un'immagine colorata con del testo grafico. Un punteggio
alto (TM_CCOEFF_NORMED sopra SOGLIA) contro due pagine di testo del
lettore non capita: in pratica "ho trovato la copertina" vuol dire anche
"sono nella libreria". E se anche sbagliasse, dopo il clic c'e' il
controllo di sempre — la pagina chiesta e il numero stampato sulla
fotografia — che se ne accorge.

IL PERICOLO VERO: DUE VOLUMI DELLA STESSA COLLANA
Non e' la schermata sbagliata, e' il **libro accanto**. Nella libreria di
laZ ci sono due volumi di Matematica multimediale.blu, e il guasto da cui
e' nato tutto il lavoro su `libri.json` (2026-09-19) era proprio aprire il
Volume 1 al posto del 2. Le loro copertine sono la stessa identica
grafica con un numero diverso: in scala di grigi si confondono — provato,
una copertina prendeva 0,94 su una schermata dove non c'era nemmeno.

Due difese, tutte e due necessarie:
- si confronta **a colori** (tre canali), non in scala di grigi, perche'
  il grigio butta via meta' di quel poco che distingue due volumi;
- **se un'altra copertina imparata prende un punteggio simile nello
  stesso punto, non si decide**: e' ambiguo, e si chiede a Gemini. E' la
  stessa regola che `actions/libri.py` applica ai titoli — due candidati
  vicini non si tirano a indovinare, si domanda.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

CARTELLA = Path(__file__).resolve().parent.parent / ".cache" / "copertine"

# Sotto questo punteggio non si clicca: si chiede a Gemini.
# TM_CCOEFF_NORMED va da -1 a 1; su due immagini della stessa copertina a
# scale diverse sta sopra 0,8, mentre su contenuti diversi sta sotto 0,4.
SOGLIA = 0.72

# Quanto deve staccare la copertina giusta da un'ALTRA copertina imparata
# che prenda un buon punteggio nello stesso punto. Sotto questo stacco non
# si decide: due volumi della stessa collana si somigliano troppo perche'
# un pixel in piu' o in meno possa dire quale sia (vedi la docstring).
STACCO_MINIMO = 0.06
# Due punti piu' vicini di cosi' (in frazione di schermata) sono "lo
# stesso posto": se due copertine diverse ci vanno tutte e due, e' ambiguo.
STESSO_PUNTO = 0.05

# Gli ingrandimenti che si provano (la finestra puo' essere piu' piccola o
# piu' grande di quando la copertina e' stata imparata).
SCALE = (1.0, 0.85, 1.18, 0.7, 1.4, 0.55)

# Quanto ritagliare attorno al centro della copertina, in frazione della
# schermata. Una copertina nella griglia della libreria e' alta circa un
# quarto della finestra; si prende un po' meno per non includere il titolo
# del libro accanto.
LARGHEZZA_RITAGLIO = 0.13
ALTEZZA_RITAGLIO = 0.22

# Una copertina imparata piu' di tanto tempo fa si reimpara: le librerie
# cambiano (copertine aggiornate, libri aggiunti).
GIORNI_VALIDA = 120


def _cv2() -> Any:
    import cv2

    return cv2


def _nome(app_processo: str, id_libro: str) -> Path:
    pulito = "".join(c for c in str(id_libro) if c.isalnum() or c in "-_")[:64]
    app = str(app_processo or "app").split(".")[0]
    return CARTELLA / f"{app}_{pulito}.png"


def _colore(immagine: Any) -> Any:
    """Da immagine PIL a matrice a tre canali, come la vuole OpenCV.

    A colori e non in scala di grigi: il grigio butta via proprio quel
    poco che distingue due volumi della stessa collana (vedi la docstring
    del modulo).
    """
    import numpy as np

    return np.asarray(immagine.convert("RGB"))


def dimentica(app_processo: str = "", id_libro: str = "") -> None:
    """Butta via le copertine imparate (di un libro, di un'app, o tutte)."""
    if not CARTELLA.exists():
        return
    if app_processo and id_libro:
        _nome(app_processo, id_libro).unlink(missing_ok=True)
        return
    modello = f"{str(app_processo).split('.')[0]}_*.png" if app_processo else "*.png"
    for f in CARTELLA.glob(modello):
        f.unlink(missing_ok=True)


def imparata(app_processo: str, id_libro: str) -> bool:
    """C'è già un ritaglio utilizzabile per questo libro?"""
    f = _nome(app_processo, id_libro)
    if not f.exists():
        return False
    if (time.time() - f.stat().st_mtime) > GIORNI_VALIDA * 86400:
        f.unlink(missing_ok=True)
        return False
    return True


def impara(immagine: Any, centro: tuple[float, float], app_processo: str, id_libro: str) -> bool:
    """Ritaglia la copertina attorno a `centro` (relativo) e la conserva.

    Si chiama dopo un'apertura riuscita guidata da Gemini: è quello il
    momento in cui si sa con certezza dove fosse quel libro.
    """
    if not id_libro:
        return False
    try:
        larghezza, altezza = immagine.size
        cx, cy = float(centro[0]) * larghezza, float(centro[1]) * altezza
        mezza_l = larghezza * LARGHEZZA_RITAGLIO / 2
        mezza_a = altezza * ALTEZZA_RITAGLIO / 2
        riquadro = (max(0, int(cx - mezza_l)), max(0, int(cy - mezza_a)),
                    min(larghezza, int(cx + mezza_l)), min(altezza, int(cy + mezza_a)))
        if riquadro[2] - riquadro[0] < 20 or riquadro[3] - riquadro[1] < 20:
            return False
        CARTELLA.mkdir(parents=True, exist_ok=True)
        immagine.crop(riquadro).save(_nome(app_processo, id_libro))
        print(f"[Copertine] imparata «{id_libro}» ({riquadro[2] - riquadro[0]}×{riquadro[3] - riquadro[1]})")
        return True
    except (OSError, ValueError, TypeError, IndexError) as e:
        print(f"[Copertine] non riesco a imparare «{id_libro}»: {e}")
        return False


def riconosci(immagine: Any, app_processo: str, id_libro: str) -> tuple[float, float] | None:
    """Dove sta quella copertina nella schermata, in coordinate relative.

    None se non c'è, se non è mai stata imparata o se il punteggio è
    troppo basso — e allora chi chiama fa la domanda a Gemini, come prima.
    Non solleva mai: un guasto qui deve costare una richiesta in più, non
    i compiti.
    """
    if sys.platform != "win32" and not CARTELLA.exists():
        return None
    percorso = _nome(app_processo, id_libro)
    if not imparata(app_processo, id_libro):
        return None
    try:
        from PIL import Image

        schermo = _colore(immagine)
        punteggio, cx, cy = _cerca(schermo, _colore(Image.open(percorso)))
        if punteggio < SOGLIA:
            print(f"[Copertine] «{id_libro}» non riconosciuta ({punteggio:.2f} < {SOGLIA}): chiedo a Gemini")
            return None

        # Un'altra copertina imparata che prende quasi lo stesso punteggio
        # nello stesso punto vuol dire che li' non si capisce quale delle
        # due ci sia — tipicamente due volumi della stessa collana. Non si
        # tira a indovinare: si chiede.
        for altro in CARTELLA.glob(f"{str(app_processo).split('.')[0]}_*.png"):
            if altro.name == percorso.name:
                continue
            p2, x2, y2 = _cerca(schermo, _colore(Image.open(altro)))
            vicine = abs(x2 - cx) < STESSO_PUNTO and abs(y2 - cy) < STESSO_PUNTO
            if vicine and (punteggio - p2) < STACCO_MINIMO:
                print(f"[Copertine] «{id_libro}» ({punteggio:.2f}) e «{altro.stem}» ({p2:.2f}) si somigliano "
                      "troppo nello stesso punto: chiedo a Gemini")
                return None

        print(f"[Copertine] «{id_libro}» riconosciuta in locale ({punteggio:.2f})")
        return (cx, cy)
    except Exception as e:  # noqa: BLE001 — qualunque guasto vale una richiesta a Gemini
        print(f"[Copertine] riconoscimento fallito per «{id_libro}»: {e}")
        return None


def _cerca(schermo: Any, modello_pieno: Any) -> tuple[float, float, float]:
    """Il punteggio migliore del modello dentro la schermata, e dove (relativo)."""
    cv2 = _cv2()
    migliore = (-1.0, 0.0, 0.0)
    for scala in SCALE:
        if scala == 1.0:
            modello = modello_pieno
        else:
            larghezza = max(12, int(modello_pieno.shape[1] * scala))
            altezza = max(12, int(modello_pieno.shape[0] * scala))
            modello = cv2.resize(modello_pieno, (larghezza, altezza),
                                 interpolation=cv2.INTER_AREA if scala < 1 else cv2.INTER_LINEAR)
        if modello.shape[0] > schermo.shape[0] or modello.shape[1] > schermo.shape[1]:
            continue
        risultato = cv2.matchTemplate(schermo, modello, cv2.TM_CCOEFF_NORMED)
        _, punteggio, _, dove = cv2.minMaxLoc(risultato)
        if punteggio > migliore[0]:
            cx = (dove[0] + modello.shape[1] / 2) / schermo.shape[1]
            cy = (dove[1] + modello.shape[0] / 2) / schermo.shape[0]
            migliore = (float(punteggio), float(cx), float(cy))
    return migliore
