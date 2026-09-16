"""
actions/lettore_libri.py
-------------------------
Guida i lettori dei libri digitali — laZ Ebook (Zanichelli) e myBSmart
(Palumbo e gli altri editori di bSmart) — per portarli a una pagina e
fotografarla. Lo usano actions/compiti_libro.py e actions/studio_libro.py.

COME SI GUIDA UN'APP CHE NON SI LASCIA GUIDARE
Nessuna delle due espone il contenuto all'accessibilita' di Windows:
laZ Ebook e' fatta in Flutter e l'albero di UI Automation contiene un
riquadro solo, FLUTTERVIEW; myBSmart e' Electron, e mostra soltanto
"Chrome Legacy Window", vuota (verificati tutti e due). Quindi si fa quello
che farebbe una persona: si guarda lo schermo e si usano mouse e tastiera.
Le due app, viste da qui, sono sorprendentemente uguali:
- nella barra del lettore c'e' un riquadro col numero di pagina: cliccato
  diventa un campo vuoto, ci si scrive il numero STAMPATO sulla pagina e
  si preme Invio;
- il lettore apre le due pagine affiancate, pari a sinistra;
- la libreria ha un pulsante per libro ("LEGGI EBOOK", "EBOOK"), che si
  dispone secondo la larghezza: quello giusto lo trova il modello sulla
  fotografia.
Cambia solo dove stanno le cose, e quello sta in un profilo, App.

L'INGRANDIMENTO CHE FA CADERE laZ Ebook
ShowWindow(SW_MAXIMIZE) chiamato da un altro processo la fa crashare
(violazione d'accesso in flutter_windows.dll, visto il 2026-09-15). Il
pulsante della finestra invece funziona, e manda WM_SYSCOMMAND/SC_MAXIMIZE:
si usa quello, per tutte e due. A finestra piccola le cifre degli
esponenti non si leggono con certezza ("8y³" o "9y³"), e il testo di una
pagina di letteratura nemmeno, quindi ingrandirla non e' un vezzo.

IL LIBRO NON SI TOCCA
Si fotografa la pagina che l'app mostra all'utente, col suo account, e
solo le pagine che servono. Niente download del libro, niente estrazione
dei contenuti protetti.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# ══════════════════════════════════════════════════════════════════════
#  Le app
# ══════════════════════════════════════════════════════════════════════

# Un punto nella finestra: (x, y, rispetto a cosa), in pixel a scala 100%.
#   "finestra"      dall'angolo della finestra (bordi invisibili compresi);
#   "client"        dall'angolo dell'area interna;
#   "client_basso"  x dall'angolo dell'area interna, y dal suo FONDO.
Punto = tuple[float, float, str]


@dataclass(frozen=True)
class App:
    nome: str
    processo: str
    # Come si apre: un eseguibile da cercare, o un id di shell:AppsFolder.
    avvio: tuple[str, ...]
    campo_pagina: Punto
    torna_alla_libreria: Punto
    # Cosa togliere dalla fotografia per avere solo le pagine: barre e
    # menu, in pixel dall'orlo dell'immagine (sinistra, alto, destra, basso).
    margini: tuple[int, int, int, int]
    pulsante: str


LAZ = App(
    nome="laZ Ebook", processo="laz_ebook.exe",
    avvio=("shell:AppsFolder\\ZanichelliEditore.laZEbook_jyj39qhejnf34!lazebook",),
    # Misurati sulla finestra: stanno nello stesso punto a 1200x800 e a
    # schermo intero.
    campo_pagina=(505, 112, "finestra"), torna_alla_libreria=(133, 58, "finestra"),
    margini=(180, 130, 0, 0), pulsante="LEGGI EBOOK")

BSMART = App(
    nome="myBSmart", processo="mybsmart.exe",
    avvio=(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "mybsmart", "MybSmart.exe"),
           "shell:AppsFolder\\com.electron.my-bsmart"),
    # Misurati il 2026-09-16 a 1046x813 e a schermo intero (2560x1440): la
    # barra col numero di pagina sta in fondo, la freccia per tornare alla
    # libreria in alto a sinistra. L'area interna comincia 23 pixel sotto
    # la finestra (la barra del titolo e' dell'app), per questo si conta da li'.
    campo_pagina=(102, 24, "client_basso"), torna_alla_libreria=(30, 31, "client"),
    margini=(0, 95, 64, 46), pulsante="EBOOK")

APP = LAZ.avvio[0].split("\\", 1)[1]          # compatibilita': l'id di laZ Ebook

# Per chi non passa l'app: i nomi di prima, che valgono per laZ Ebook.
PROCESSO = LAZ.processo
CAMPO_PAGINA = LAZ.campo_pagina[:2]
TORNA_ALLA_LIBRERIA = LAZ.torna_alla_libreria[:2]
MARGINE_SINISTRO, MARGINE_ALTO = LAZ.margini[:2]

_MATERIE_BSMART = ("italiano", "letteratura", "letterat", "antologia", "epica", "narrativa", "poesia")


def app_per_materia(materia: str) -> App:
    """Il lettore dove sta il libro di quella materia.

    Oggi matematica e' su laZ Ebook e letteratura su myBSmart; un'altra
    materia si prova su laZ Ebook, che nella libreria dira' se il libro c'e'.
    """
    m = (materia or "").lower()
    return BSMART if any(p in m for p in _MATERIE_BSMART) else LAZ


ATTESA_AVVIO_S = 25.0
# Le attese sono tetti, non pause: si guarda lo schermo e si va avanti
# appena ha finito di cambiare (vedi _attendi_calma). Prima erano pause
# fisse, 9 secondi per aprire il libro e 4,5 per ogni pagina, anche quando
# la pagina era pronta dopo uno.
ATTESA_LIBRO_S = 15.0
ATTESA_PAGINA_S = 6.0
ATTESA_RIQUADRO_S = 8.0
# Quanto a lungo lo schermo deve restare fermo per dirlo pronto. Il lettore
# disegna la pagina in un colpo, ma un'animazione di caricamento si muove:
# finche' si muove, si aspetta.
CALMA_S = 0.7
PASSO_S = 0.15
# Per quanto insistere quando davanti c'e' un'altra finestra per un attimo.
ATTESA_PRIMO_PIANO_S = 6.0
# Per quanto cercare la strada fino alla libreria (caricamento, un libro
# gia' aperto, un avviso da chiudere), e quante volte guardare.
ATTESA_LIBRERIA_S = 45.0
SGUARDI_MASSIMI = 8
PAUSA_CARICAMENTO_S = 2.0
# Dove si lascia la fotografia dell'ultima schermata non capita: per sapere
# la volta dopo che cosa c'era davanti, invece di indovinarlo.
CARTELLA_DIAGNOSI = Path(__file__).resolve().parent.parent / ".cache" / "lettore"


class LettoreError(RuntimeError):
    """Errore con un messaggio già comprensibile all'utente."""


# ══════════════════════════════════════════════════════════════════════
#  La finestra
# ══════════════════════════════════════════════════════════════════════

def _processo(h: int) -> str:
    """Il nome del programma a cui appartiene la finestra, in minuscolo."""
    if not h or sys.platform != "win32":
        return ""
    import psutil
    import win32process

    try:
        return psutil.Process(win32process.GetWindowThreadProcessId(h)[1]).name().lower()
    except (psutil.Error, Exception):  # noqa: B014 — win32 solleva pywintypes.error
        return ""


def finestre(app: App = LAZ) -> list[int]:
    """Le finestre visibili dell'app, in ordine di z (davanti prima)."""
    if sys.platform != "win32":
        return []
    import win32gui

    trovate: list[int] = []

    def guarda(h: int, _: Any) -> bool:
        if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) and _processo(h) == app.processo:
            trovate.append(h)
        return True

    win32gui.EnumWindows(guarda, None)
    return trovate


def finestra(app: App = LAZ) -> int | None:
    """La finestra principale dell'app, se e' aperta."""
    trovate = finestre(app)
    return trovate[0] if trovate else None


def nostra(h: int, app: App = LAZ) -> bool:
    """Vero se davanti c'e' la finestra `h`, o un'altra finestra della stessa app.

    Aprendo il libro laZ Ebook cambia finestra (visto il 2026-09-15: il
    lettore prende il primo piano e V.O.I.D. si fermava dicendo "non e' piu'
    in primo piano", con davanti laZ Ebook stessa). Fotografare o cliccare
    la finestra dell'app va bene comunque: quello che non deve succedere e'
    finire in un'ALTRA applicazione.
    """
    if sys.platform != "win32":
        return False
    import win32gui

    davanti = win32gui.GetForegroundWindow()
    return bool(davanti) and (davanti == h or _processo(davanti) == app.processo)


def _chi_davanti() -> str:
    """Chi c'e' davanti, per scriverlo nel messaggio d'errore."""
    if sys.platform != "win32":
        return "?"
    import win32gui

    davanti = win32gui.GetForegroundWindow()
    titolo = win32gui.GetWindowText(davanti)[:40] if davanti else ""
    return f"{_processo(davanti) or 'sconosciuto'}" + (f" «{titolo}»" if titolo else "")


def avvia(app: App = LAZ) -> int:
    """La finestra dell'app, aprendola se non lo e'."""
    h = finestra(app)
    if h is not None:
        return h
    for modo in app.avvio:
        try:
            if modo.startswith("shell:"):
                subprocess.Popen(["explorer.exe", modo])
            elif os.path.exists(modo):
                subprocess.Popen([modo])
            else:
                continue
            break
        except OSError:
            continue
    else:
        raise LettoreError(f"non riesco ad aprire {app.nome}: è installata?")
    fine = time.monotonic() + ATTESA_AVVIO_S
    while time.monotonic() < fine:
        time.sleep(1.0)
        h = finestra(app)
        if h is not None:
            time.sleep(3.0)          # il tempo di disegnare la libreria
            return h
    raise LettoreError(f"{app.nome} non si è aperta: controlla che sia installata e che tu abbia fatto l'accesso")


def _scala(h: int) -> float:
    try:
        import ctypes
        return ctypes.windll.user32.GetDpiForWindow(h) / 96.0 or 1.0
    except (AttributeError, OSError):
        return 1.0


def prepara_finestra(h: int, app: App = LAZ) -> None:
    """Davanti e ingrandita, senza farla cadere (vedi sopra)."""
    import win32api
    import win32con
    import win32gui

    if win32gui.GetWindowPlacement(h)[1] != win32con.SW_SHOWMAXIMIZED:
        win32api.PostMessage(h, win32con.WM_SYSCOMMAND, win32con.SC_MAXIMIZE, 0)
        fine = time.monotonic() + 3.0
        while time.monotonic() < fine and win32gui.GetWindowPlacement(h)[1] != win32con.SW_SHOWMAXIMIZED:
            time.sleep(PASSO_S)
        time.sleep(0.5)          # il tempo di ridisegnarsi alla nuova misura
    if not nostra(h, app):
        _porta_davanti(h, app)
    if not nostra(h, app):
        raise LettoreError(
            f"non riesco a portare davanti {app.nome}: davanti c'è {_chi_davanti()}, forse un gioco a "
            "schermo intero. Riducilo e poi richiedimelo")


def _porta_davanti(h: int, app: App = LAZ) -> None:
    """Porta davanti la finestra senza cliccare da nessuna parte.

    La prima versione cliccava sulla barra del titolo "come una persona":
    ma se davanti c'e' un'altra finestra a schermo intero il clic finisce
    a lei. E' successo con un gioco aperto: i clic sono arrivati al gioco.
    Qui si usa il meccanismo di Windows (agganciarsi per un attimo al
    thread della finestra in primo piano, che e' il permesso che Windows
    chiede per cedere il primo piano), e chi chiama controlla che abbia
    funzionato. Non il tasto Alt: provato, finiva a Flutter e il clic dopo
    andava perso.
    """
    import win32api
    import win32con
    import win32gui
    import win32process

    davanti = win32gui.GetForegroundWindow()
    mio = win32api.GetCurrentThreadId()
    suo = win32process.GetWindowThreadProcessId(davanti)[0] if davanti else 0
    agganciato = False
    try:
        if win32gui.GetWindowPlacement(h)[1] == win32con.SW_SHOWMINIMIZED:
            # Ridotta a icona non viene davanti: myBSmart ci stava. Per
            # riaprirla si usa lo stesso messaggio del suo pulsante.
            win32api.PostMessage(h, win32con.WM_SYSCOMMAND, win32con.SC_RESTORE, 0)
            time.sleep(0.5)
        if suo and suo != mio:
            win32process.AttachThreadInput(suo, mio, True)
            agganciato = True
        win32gui.BringWindowToTop(h)
        win32gui.SetForegroundWindow(h)
    except Exception:
        pass
    finally:
        if agganciato:
            try:
                win32process.AttachThreadInput(suo, mio, False)
            except Exception:
                pass
    fine = time.monotonic() + 0.8
    while time.monotonic() < fine and not nostra(h, app):
        time.sleep(0.05)


def finestra_sotto(x: int, y: int) -> int:
    """La finestra principale che sta nel punto (x, y) dello schermo."""
    import win32con
    import win32gui

    sotto = win32gui.WindowFromPoint((x, y))
    return win32gui.GetAncestor(sotto, win32con.GA_ROOT) if sotto else 0


def fotografa(h: int, app: App = LAZ) -> Any:
    """La finestra, come immagine PIL a piena risoluzione, e dove comincia
    l'immagine rispetto all'angolo della finestra."""
    import mss
    from PIL import Image
    import win32gui

    # Si fotografa lo SCHERMO nel rettangolo della finestra: se davanti c'e'
    # un'altra finestra, nella foto c'e' lei. Visto: un gioco a schermo
    # intero giudicato da Gemini come "la libreria non si vede".
    if not nostra(h, app):
        raise LettoreError(f"{app.nome} non è più in primo piano (davanti c'è {_chi_davanti()}): mi fermo "
                           "invece di leggere un'altra finestra")
    l, t, r, b = win32gui.GetWindowRect(h)
    crea = getattr(mss, "MSS", None) or mss.mss
    with crea() as sct:
        s = sct.monitors[0]
        x0, y0 = max(l, s["left"]), max(t, s["top"])
        x1, y1 = min(r, s["left"] + s["width"]), min(b, s["top"] + s["height"])
        scatto = sct.grab({"left": x0, "top": y0, "width": x1 - x0, "height": y1 - y0})
    return Image.frombytes("RGB", scatto.size, scatto.rgb), (x0 - l, y0 - t)


def punto_sullo_schermo(h: int, punto: Punto) -> tuple[int, int]:
    """Il punto di un profilo, in coordinate dello schermo."""
    import win32gui

    x, y, rispetto = punto
    s = _scala(h)
    if rispetto == "finestra":
        l, t, _, _ = win32gui.GetWindowRect(h)
        return int(l + x * s), int(t + y * s)
    cx, cy = win32gui.ClientToScreen(h, (0, 0))
    _, _, _, alto = win32gui.GetClientRect(h)
    if rispetto == "client_basso":
        return int(cx + x * s), int(cy + alto - y * s)
    return int(cx + x * s), int(cy + y * s)


class _MouseNellAngolo:
    """Traduce il freno di pyautogui in un errore da dire all'utente.

    Portare il mouse in un angolo dello schermo ferma pyautogui: e' il modo
    di chi sta al computer per dire "basta". Visto il 2026-09-16 durante una
    prova: l'eccezione non era un LettoreError, e il lavoro sarebbe caduto
    in sottofondo senza una parola.
    """

    def __enter__(self) -> None:
        return None

    def __exit__(self, tipo: Any, errore: Any, traccia: Any) -> bool:
        import pyautogui

        if tipo is not None and issubclass(tipo, pyautogui.FailSafeException):
            raise LettoreError("hai portato il mouse in un angolo dello schermo: mi fermo") from None
        return False


def _clic_schermo(h: int, px: int, py: int, app: App = LAZ) -> None:
    """Un clic nella finestra dell'app, e SOLO li'.

    Prima di ogni clic si guarda quale finestra c'e' davvero sotto quel
    punto: se non e' l'app — un'altra app, un gioco a schermo intero, una
    notifica — non si clicca e ci si ferma. Un clic finito nella finestra
    sbagliata e' un'azione fatta a nome dell'utente in un posto dove non
    l'ha chiesta.
    """
    import pyautogui

    sotto = finestra_sotto(px, py)
    if (sotto != h and _processo(sotto) != app.processo) or not nostra(h, app):
        raise LettoreError(
            f"{app.nome} è coperta da un'altra finestra ({_chi_davanti()}): mi fermo invece di cliccare nel "
            "posto sbagliato")
    with _MouseNellAngolo():
        pyautogui.click(px, py)


def _clic(h: int, x: float, y: float, app: App = LAZ) -> None:
    """Un clic in pixel della finestra (a scala 100%)."""
    punto = punto_sullo_schermo(h, (x, y, "finestra"))
    _clic_schermo(h, punto[0], punto[1], app)


def _area_pagine(img: Any, scala: float, app: App) -> Any:
    sx, alto, dx, basso = (int(m * scala) for m in app.margini)
    return img.crop((sx, alto, max(sx + 1, img.width - dx), max(alto + 1, img.height - basso)))


def _pagine_ridotte(h: int, app: App = LAZ) -> Any:
    """Solo l'area delle pagine, rimpicciolita: basta per vedere se cambia.

    Le barre restano fuori, perche' il cursore che lampeggia nel riquadro
    del numero le farebbe sembrare sempre in movimento.
    """
    import numpy as np

    img, _ = fotografa(h, app)
    return np.asarray(_area_pagine(img, _scala(h), app).reduce(4), dtype=np.int16)


def _quanto_diverse(a: Any, b: Any) -> float:
    """La frazione di punti cambiati davvero (non il rumore della compressione)."""
    import numpy as np

    if a.shape != b.shape:
        return 1.0
    return float((np.abs(a - b) > 12).any(axis=2).mean())


def _guarda_con_pazienza(h: int, massimo: float, app: App = LAZ) -> Any:
    """Le pagine, riprovando se per un attimo l'app non e' davanti.

    Guardare lo schermo tante volte di fila significa incontrare anche il
    momento in cui il primo piano cambia: l'app che finisce di aprire il
    libro, una notifica, la finestra di V.O.I.D. che scrive nel registro.
    Prima ognuno di quegli attimi fermava i compiti; ora si riporta davanti
    l'app e si riprova, e ci si arrende solo se davanti resta un'altra
    applicazione.
    """
    fine = time.monotonic() + massimo
    ultimo: LettoreError | None = None
    while True:
        try:
            return _pagine_ridotte(h, app)
        except LettoreError as e:
            ultimo = e
            if time.monotonic() >= fine:
                raise
            _porta_davanti(h, app)
            if not nostra(h, app):
                time.sleep(PASSO_S)
    raise ultimo  # pragma: no cover


def vuota(area: Any) -> bool:
    """Vero se l'area e' tutta di un colore: un caricamento, non delle pagine.

    Aprendo un libro laZ Ebook mostra per un secondo uno schermo bianco e
    poi uno grigio, ognuno fermo abbastanza da sembrare "pronto" (misurato
    il 2026-09-16). V.O.I.D. scriveva il numero di pagina li' sopra, il
    numero si perdeva, e quando il libro compariva sull'ultima pagina vista
    quel cambio sembrava la pagina chiesta: fotografata la 1119 come 1121.
    Misure: caricamento 0% di punti lontani dal colore dominante, libreria
    di laZ 3,7%, due pagine di testo 40-45%.
    """
    import numpy as np

    dominante = np.median(area, axis=(0, 1))
    return float((np.abs(area - dominante) > 24).any(axis=2).mean()) < 0.02


def _attendi_calma(h: int, prima: Any, massimo: float, app: App = LAZ, pagine: bool = False) -> bool:
    """Aspetta che le pagine cambino rispetto a `prima` e poi stiano ferme.

    Vero se sono cambiate. Con `prima` None aspetta solo che stiano ferme.
    Con `pagine`, uno schermo tutto di un colore non conta come pronto: e'
    il libro che sta ancora caricando. Mai piu' di `massimo` secondi.
    """
    inizio = time.monotonic()
    ultimo = _guarda_con_pazienza(h, ATTESA_PRIMO_PIANO_S, app)

    def pronta(area: Any) -> bool:
        return not (pagine and vuota(area))

    cambiato = (prima is None or _quanto_diverse(ultimo, prima) > 0.05) and pronta(ultimo)
    fermo_da = time.monotonic()
    while time.monotonic() - inizio < massimo:
        if cambiato and time.monotonic() - fermo_da >= CALMA_S:
            return True
        time.sleep(PASSO_S)
        ora = _guarda_con_pazienza(h, ATTESA_PRIMO_PIANO_S, app)
        if _quanto_diverse(ora, ultimo) > 0.001:
            fermo_da = time.monotonic()
        if not pronta(ora):
            cambiato = False
        elif not cambiato and (prima is None or _quanto_diverse(ora, prima) > 0.05):
            cambiato, fermo_da = True, time.monotonic()
        ultimo = ora
    return cambiato


def _png(img: Any) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ══════════════════════════════════════════════════════════════════════
#  Cosa c'e' sullo schermo: lo dice il modello
# ══════════════════════════════════════════════════════════════════════

# Le schermate che si possono incontrare aprendo l'app. La prima versione
# ne conosceva due, libreria e lettore, e tutto il resto diventava "forse
# devi ancora fare l'accesso": anche un caricamento o un avviso da
# chiudere. Visto il 2026-09-16: "ogni volta che apre l'app non trova il
# libro e dice che devo fare l'accesso".
SCHERMATE = ("libreria", "lettore", "accesso", "caricamento", "altro")

_DESCRIZIONE_SCHERMATE = """- 'schermata':
  "libreria" se mostra l'elenco dei libri con i pulsanti {pulsante}, anche
  se sopra c'e' un avviso o se i libri sono piccoli in un angolo;
  "lettore" se mostra le pagine di un libro aperto;
  "accesso" SOLO se chiede di entrare con email o nome utente e password;
  "caricamento" se e' vuota, mostra solo il logo o una rotellina;
  "altro" in tutti gli altri casi (un avviso, un'altra sezione dell'app);
- 'descrizione': in una frase, che cosa si vede;
- 'titoli': i titoli dei libri, se se ne vedono;"""

_REGOLA_USCITA = """  Scegli SOLO pulsanti che chiudono o tornano indietro: Chiudi, X, OK, Ho
  capito, Annulla, Indietro, Libreria. Mai Esci, Logout, Elimina, Acquista,
  Aggiorna, Scarica, Installa. Se non ce n'e' uno cosi', null."""

_ISTRUZIONI_SCHERMATA = """Questa e' la finestra dell'app {app} per i libri digitali. Dimmi:
""" + _DESCRIZIONE_SCHERMATE + """
- se e' la libreria: 'pulsante' = il riquadro del pulsante {pulsante} del
  libro di {materia} (il libro il cui titolo corrisponde a quella materia),
  come [ymin, xmin, ymax, xmax] in millesimi dell'immagine; null se nessun
  libro e' di {materia};
- se e' "altro": 'uscita' = il riquadro, nello stesso formato, del
  pulsante che chiude l'avviso o riporta alla libreria, ed 'etichetta' la
  scritta su quel pulsante.
""" + _REGOLA_USCITA


def _schema_schermata(gt: Any) -> Any:
    riquadro = gt.Schema(type=gt.Type.ARRAY, nullable=True, items=gt.Schema(type=gt.Type.INTEGER))
    return gt.Schema(type=gt.Type.OBJECT, properties={
        "schermata": gt.Schema(type=gt.Type.STRING, enum=list(SCHERMATE)),
        "descrizione": gt.Schema(type=gt.Type.STRING),
        "titoli": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.STRING)),
        "pulsante": riquadro,
        "uscita": riquadro,
        "etichetta": gt.Schema(type=gt.Type.STRING, nullable=True),
    }, required=["schermata", "descrizione"])


_ISTRUZIONI_SCHERMATA_PUNTO = """Questa e' la finestra dell'app {app} per i libri digitali,
un'immagine larga {larga} e alta {alta} pixel. Dimmi:
""" + _DESCRIZIONE_SCHERMATE + """
- se e' la libreria: 'punto' = [x, y], il centro del pulsante {pulsante} del
  libro di {materia} (il libro il cui titolo corrisponde a quella materia),
  in pixel di questa immagine; null se nessun libro e' di {materia};
- se e' "altro": 'uscita' = [x, y], il centro del pulsante che chiude
  l'avviso o riporta alla libreria, ed 'etichetta' la scritta su quel
  pulsante.
""" + _REGOLA_USCITA

_FORMA_SCHERMATA = ('{"schermata": "libreria", "descrizione": "...", "titoli": ["..."], "punto": [640, 480], '
                    '"uscita": null, "etichetta": null}')

# Parole che non si cliccano mai, qualunque cosa dica il modello.
_MAI = ("esci", "logout", "log out", "disconnett", "elimina", "cancella", "rimuovi", "acquist", "compra",
        "aggiorna", "scarica", "installa", "abbonati", "paga")


def uscita_sicura(etichetta: Any) -> bool:
    """Vero se il pulsante proposto per uscire da un avviso si puo' cliccare."""
    testo = str(etichetta or "").strip().lower()
    return bool(testo) and not any(p in testo for p in _MAI)


def normalizza_schermata(valore: Any) -> str:
    """Lo stato detto dal modello, fra quelli conosciuti.

    Gemini ha lo schema e risponde con uno dei cinque; Claude no, e puo'
    scrivere "Libreria" o "la libreria dei libri": prima bastava quello
    per sentirsi dire di fare l'accesso.
    """
    t = str(valore or "").strip().lower()
    for nome, radici in (("libreria", ("librer", "bibliotec", "library")), ("lettore", ("lettor", "reader", "libro aperto")),
                         ("accesso", ("access", "login", "log in")), ("caricamento", ("caric", "loading"))):
        if any(r in t for r in radici):
            return nome
    return "altro"


def guarda(img: Any, materia: str, motore: str = "gemini", app: App = LAZ) -> dict[str, Any]:
    """Cosa mostra l'app. 'centro' = dove cliccare il libro, 'centro_uscita' =
    dove chiudere un avviso; tutti e due in frazioni dell'immagine.

    Gemini da' i riquadri in millesimi; Claude, abituato a usare il
    computer, da' un punto in pixel dell'immagine che riceve — e le
    immagini oltre 1568 pixel le rimpicciolisce da se', quindi gliela si
    manda gia' di quella misura, per non sbagliare la scala.
    """
    from actions.compiti_libro import chiedi_json

    ridotta = img.copy()
    if motore == "gemini":
        ridotta.thumbnail((1600, 1600))
        dati = chiedi_json(motore, [_png(ridotta), _ISTRUZIONI_SCHERMATA.format(
            materia=materia, app=app.nome, pulsante=app.pulsante)], _schema_schermata, "", 0.0, veloce=True)

        def centro(valore: Any) -> tuple[float, float] | None:
            if isinstance(valore, list) and len(valore) == 4:
                ymin, xmin, ymax, xmax = (float(v) for v in valore)
                return (xmin + xmax) / 2000, (ymin + ymax) / 2000
            return None

        dati["centro"], dati["centro_uscita"] = centro(dati.get("pulsante")), centro(dati.get("uscita"))
    else:
        ridotta.thumbnail((1568, 1568))
        dati = chiedi_json(motore, [_png(ridotta), _ISTRUZIONI_SCHERMATA_PUNTO.format(
            materia=materia, larga=ridotta.width, alta=ridotta.height, app=app.nome, pulsante=app.pulsante)],
            _schema_schermata, _FORMA_SCHERMATA, 0.0, veloce=True)

        def centro(valore: Any) -> tuple[float, float] | None:
            if isinstance(valore, list) and len(valore) == 2:
                return float(valore[0]) / ridotta.width, float(valore[1]) / ridotta.height
            return None

        dati["centro"], dati["centro_uscita"] = centro(dati.get("punto")), centro(dati.get("uscita"))
    dati["schermata"] = normalizza_schermata(dati.get("schermata"))
    for chiave in ("centro", "centro_uscita"):
        if dati[chiave] is not None and not all(0.0 <= v <= 1.0 for v in dati[chiave]):
            dati[chiave] = None
    return dati


def salva_diagnosi(img: Any, stato: dict[str, Any], app: App) -> Path | None:
    """La schermata non capita e cosa ne ha detto il modello, in .cache/lettore.

    Si tengono le ultime cinque: servono a capire un guasto, non a
    conservare le pagine dell'utente.
    """
    import json

    try:
        CARTELLA_DIAGNOSI.mkdir(parents=True, exist_ok=True)
        base = CARTELLA_DIAGNOSI / f"{app.processo.split('.')[0]}_{time.strftime('%Y%m%d_%H%M%S')}"
        ridotta = img.copy()
        ridotta.thumbnail((1280, 1280))
        ridotta.save(base.with_suffix(".png"))
        base.with_suffix(".json").write_text(json.dumps(stato, ensure_ascii=False, indent=1, default=str),
                                             encoding="utf-8")
        vecchie = sorted(CARTELLA_DIAGNOSI.glob("*.png"))[:-5]
        for v in vecchie:
            v.unlink(missing_ok=True)
            v.with_suffix(".json").unlink(missing_ok=True)
        return base.with_suffix(".png")
    except OSError:
        return None


# ══════════════════════════════════════════════════════════════════════
#  Il lettore
# ══════════════════════════════════════════════════════════════════════

def pagine_affiancate(img: Any, pagina: int, scala: float = 1.0, app: App = LAZ) -> dict[int, bytes]:
    """Le due pagine mostrate, separate e col loro numero.

    Pari a sinistra e dispari a destra, come in ogni libro stampato: la
    1118 sta a sinistra della 1119. Si taglia qualche pixel oltre la meta',
    per non perdere un numero d'esercizio che stia a filo.
    """
    area = _area_pagine(img, scala, app)
    meta = area.width // 2
    sinistra = area.crop((0, 0, min(area.width, meta + 20), area.height))
    destra = area.crop((max(0, meta - 20), 0, area.width, area.height))
    pari = pagina if pagina % 2 == 0 else pagina - 1
    return {pari: _png(sinistra), pari + 1: _png(destra)}


class Lettore:
    """Il lettore portato al libro di una materia, pagina per pagina.

    Si ricorda le coppie di pagine gia' fotografate: gli esercizi di una
    consegna stanno quasi sempre su due pagine affiancate, e la seconda
    non va cercata di nuovo.
    """

    def __init__(self, materia: str, motore: str = "gemini", app: App | None = None) -> None:
        self.materia = materia
        self.motore = motore
        self.app = app or app_per_materia(materia)
        self.h: int | None = None
        self._scatti: dict[int, bytes] = {}
        # Se questo lavoro ha gia' aperto il libro della materia. Non basta
        # che l'app sia aperta: puo' mostrare la libreria, un altro libro o
        # un avviso. Visto il 2026-09-16: con l'app gia' aperta si saltava
        # la libreria e si scriveva il numero di pagina nel posto sbagliato.
        self._libro_aperto = False

    def _apri_libro(self) -> None:
        """Dall'app come la si trova al libro della materia aperto.

        Si guarda e si agisce, piu' volte: l'app puo' essere ancora in
        caricamento, avere un libro aperto (si torna alla libreria), un
        avviso davanti (lo si chiude con un pulsante innocuo). Solo il
        modulo di accesso vero ferma tutto subito.
        """
        import win32gui

        app = self.app
        h = self.h = avvia(app)
        # La finestra puo' cambiare mentre il libro si apre: chi chiama
        # fotografa e clicca su self.h, che va tenuto aggiornato.
        prepara_finestra(h, app)
        _attendi_calma(h, None, 5.0, app)
        fine = time.monotonic() + ATTESA_LIBRERIA_S
        img: Any = None
        stato: dict[str, Any] = {}
        for _ in range(SGUARDI_MASSIMI):
            if time.monotonic() > fine:
                break
            self._riaggancia()
            h = self.h or h
            prepara_finestra(h, app)
            img, inizio = fotografa(h, app)
            stato = guarda(img, self.materia, self.motore, app)
            schermata = stato["schermata"]
            print(f"[Lettore] {app.nome}: {schermata} — {str(stato.get('descrizione') or '')[:80]}")
            l, t, _, _ = win32gui.GetWindowRect(h)

            if schermata == "libreria":
                centro = stato.get("centro")
                if not centro:
                    titoli = ", ".join(stato.get("titoli") or []) or "nessuno"
                    raise LettoreError(
                        f"nella libreria di {app.nome} non vedo un libro di {self.materia} (ci sono: {titoli})")
                prima = _pagine_ridotte(h, app)
                _clic_schermo(h, int(l + inizio[0] + centro[0] * img.width),
                              int(t + inizio[1] + centro[1] * img.height), app)
                self._riaggancia()
                _attendi_calma(self.h or h, prima, ATTESA_LIBRO_S, app, pagine=True)
                self._libro_aperto = True
                return
            if schermata == "lettore":
                # Un libro e' gia' aperto, ma quale non si vede dalla barra:
                # si torna alla libreria e si apre quello giusto.
                prima = _pagine_ridotte(h, app)
                _clic_schermo(h, *punto_sullo_schermo(h, app.torna_alla_libreria), app)
                _attendi_calma(h, prima, 6.0, app)
                continue
            if schermata == "accesso":
                raise LettoreError(f"{app.nome} chiede di fare l'accesso: aprila, entra col tuo account e poi "
                                   "richiedimelo")
            uscita = stato.get("centro_uscita")
            if schermata == "altro" and uscita and uscita_sicura(stato.get("etichetta")):
                prima = _pagine_ridotte(h, app)
                _clic_schermo(h, int(l + inizio[0] + uscita[0] * img.width),
                              int(t + inizio[1] + uscita[1] * img.height), app)
                _attendi_calma(h, prima, 6.0, app)
                continue
            time.sleep(PAUSA_CARICAMENTO_S)          # caricamento, o niente da cliccare: si riguarda
        vista = str(stato.get("descrizione") or "una schermata che non riconosco").rstrip(".")
        if img is not None:
            salva_diagnosi(img, stato, app)
        raise LettoreError(f"{app.nome} non arriva alla libreria dei libri (vedo: {vista})")

    def _scrivi_pagina(self, h: int, numero: int) -> bool:
        """Porta il lettore a `numero`. Vero se le pagine sono cambiate.

        Il riquadro, cliccato, diventa un campo vuoto col cursore: si
        controlla che la barra sia davvero cambiata prima di scrivere.
        Senza quel controllo le cifre finivano nella pagina (che e' una
        pagina web dentro l'app) e il Ctrl+A di prima selezionava tutto
        il libro: visto, con la fotografia della 1118 salvata come 1120.
        """
        import numpy as np
        import pyautogui
        import win32gui

        app = self.app
        s = _scala(h)
        px, py = punto_sullo_schermo(h, app.campo_pagina)

        def barra() -> Any:
            img, inizio = fotografa(h, app)
            l, t, _, _ = win32gui.GetWindowRect(h)
            x, y = px - l - inizio[0], py - t - inizio[1]
            return np.asarray(img.crop((int(x - 60 * s), int(y - 20 * s), int(x + 60 * s), int(y + 20 * s))))

        prima_pagine = _pagine_ridotte(h, app)
        riquadro = barra()
        # Appena aperto, il libro puo' metterci ancora un attimo a mostrare
        # la barra: si riclicca per qualche secondo prima di arrendersi.
        fine = time.monotonic() + ATTESA_RIQUADRO_S
        attivo = False
        while not attivo and time.monotonic() < fine:
            _clic_schermo(h, px, py, app)
            limite = time.monotonic() + 1.2
            while time.monotonic() < limite:
                time.sleep(0.1)
                if (barra() != riquadro).any():
                    attivo = True
                    break
        if not attivo:
            raise LettoreError(f"non riesco ad attivare il riquadro del numero di pagina di {app.nome}")
        # I tasti vanno alla finestra in primo piano, qualunque sia: se nel
        # frattempo e' passata davanti un'altra, non si scrive niente.
        if not nostra(h, app):
            raise LettoreError(f"{app.nome} non è più in primo piano (davanti c'è {_chi_davanti()}): non "
                               "scrivo nell'altra finestra")
        with _MouseNellAngolo():
            pyautogui.typewrite(str(numero), interval=0.02)
            pyautogui.press("enter")
        return _attendi_calma(h, prima_pagine, ATTESA_PAGINA_S, app, pagine=True)

    def _riaggancia(self) -> None:
        """Se l'app ha aperto il libro in un'altra finestra, si segue quella."""
        import win32gui

        aperte = finestre(self.app)
        if self.h in aperte:
            return
        davanti = win32gui.GetForegroundWindow()
        self.h = davanti if davanti in aperte else (aperte[0] if aperte else None)

    def pagina(self, numero: int) -> bytes | None:
        if numero in self._scatti:
            return self._scatti[numero]
        self._riaggancia()
        if self.h is None or not self._libro_aperto:
            self._apri_libro()
        h = self.h
        assert h is not None
        prepara_finestra(h, self.app)
        if not self._scrivi_pagina(h, numero):
            # Niente e' cambiato: o il lettore era gia' su quella pagina, o
            # il numero non e' entrato. Per saperlo si va alla pagina dopo
            # la coppia e si torna: questa volta il cambio si deve vedere.
            altrove = (numero // 2) * 2 + 2
            if not (self._scrivi_pagina(h, altrove) and self._scrivi_pagina(h, numero)):
                raise LettoreError(f"{self.app.nome} non va a pagina {numero}: forse il libro non ha quella pagina")
        img, _ = fotografa(h, self.app)
        self._scatti.update(pagine_affiancate(img, numero, _scala(h), self.app))
        return self._scatti.get(numero)
