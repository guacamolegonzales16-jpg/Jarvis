"""
actions/lettore_libri.py
-------------------------
Guida i lettori dei libri digitali — laZ Ebook (Zanichelli), myBSmart
(Palumbo e gli altri editori di bSmart) e HUB Young (Mondadori, DeA
Scuola) — per portarli a una pagina e fotografarla. Lo usano
actions/compiti_libro.py e actions/studio_libro.py.

COME SI GUIDA UN'APP CHE NON SI LASCIA GUIDARE
Nessuna delle due espone il contenuto all'accessibilita' di Windows:
laZ Ebook e' fatta in Flutter e l'albero di UI Automation contiene un
riquadro solo, FLUTTERVIEW; myBSmart e' Electron, e mostra soltanto
"Chrome Legacy Window", vuota (verificati tutti e due). HUB Young e' NW.js,
cioe' Chromium come myBSmart, e si guida allo stesso modo. Quindi si fa
quello che farebbe una persona: si guarda lo schermo e si usano mouse e
tastiera. Le app, viste da qui, sono sorprendentemente uguali:
- nella barra del lettore c'e' un riquadro col numero di pagina: cliccato
  diventa un campo vuoto, ci si scrive il numero STAMPATO sulla pagina e
  si preme Invio;
- il lettore apre le due pagine affiancate, pari a sinistra (HUB Young
  ne mostra una sola, se non si preme "Doppia": vedi pagine_affiancate);
- la libreria ha un pulsante per libro ("LEGGI EBOOK", "EBOOK", "Sfoglia"), che si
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
from typing import Any, Callable

from actions import copertine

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
    # Quante pagine mostra il lettore. True: sempre due affiancate, pari a
    # sinistra. None: lo si guarda sullo schermo a ogni fotografia, perche'
    # HUB Young ha il tasto Doppia/Singola e l'utente puo' averlo cambiato.
    affiancate: bool | None = True
    # I tasti da premere appena aperto un libro: HUB Young lo apre con
    # l'indice sopra le pagine (visto il 2026-09-26), e Esc lo chiude.
    dopo_apertura: tuple[str, ...] = ()
    # Vero se il titolo della finestra dice quale libro e' aperto ("HUB Young
    # - Il nuovo Codex - Esercizi 1"): dopo il clic si controlla di aver
    # aperto quello giusto. laZ Ebook non lo dice.
    titolo_in_finestra: bool = False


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

HUB = App(
    nome="HUB Young", processo="hub young.exe",
    avvio=(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "HUB Young", "HUB Young.exe"),
           "shell:AppsFolder\\{6D809377-6AF0-444B-8957-A3773F02200E}\\HUB Young\\HUB Young.exe"),
    # Misurati il 2026-09-26 a schermo intero (2560x1440, scala 100%): il
    # riquadro "Pagina › 337" e la casetta che torna alla libreria stanno
    # nella barra in alto, a sinistra; in fondo la barra degli strumenti
    # (Disegna, Doppia, Dizionario...). Un numero di pagina che il libro non
    # ha non da' nessun avviso: il riquadro torna al numero di prima, e
    # _vai() lo tratta come una pagina che non si raggiunge.
    campo_pagina=(290, 58, "client"), torna_alla_libreria=(55, 58, "client"),
    margini=(0, 96, 0, 96), pulsante="Sfoglia", affiancate=None, dopo_apertura=("esc",),
    titolo_in_finestra=True)

APP = LAZ.avvio[0].split("\\", 1)[1]          # compatibilita': l'id di laZ Ebook

# Per chi non passa l'app: i nomi di prima, che valgono per laZ Ebook.
PROCESSO = LAZ.processo
CAMPO_PAGINA = LAZ.campo_pagina[:2]
TORNA_ALLA_LIBRERIA = LAZ.torna_alla_libreria[:2]
MARGINE_SINISTRO, MARGINE_ALTO = LAZ.margini[:2]

_MATERIE_BSMART = ("italiano", "letteratura", "letterat", "antologia", "epica", "narrativa", "poesia")
_MATERIE_HUB = ("latin",)

# Il campo 'app' di config/libri.json.
APP_PER_NOME = {"laz": LAZ, "bsmart": BSMART, "hub": HUB}


def app_per_materia(materia: str) -> App:
    """Il lettore dove sta il libro di quella materia.

    Oggi matematica e' su laZ Ebook, letteratura su myBSmart e latino su
    HUB Young; un'altra materia si prova su laZ Ebook, che nella libreria
    dira' se il libro c'e'.
    """
    m = (materia or "").lower()
    if any(p in m for p in _MATERIE_HUB):
        return HUB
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
# Per quanto aspettare che lo schermo mostri davvero la finestra appena
# portata davanti (vedi _attendi_ridisegno).
ATTESA_RIDISEGNO_S = 1.5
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
#  I tempi di ogni fase
# ══════════════════════════════════════════════════════════════════════

class Tempi:
    """Quanto dura ogni fase di un lavoro, stampato e tenuto per la tabella.

    "Ci mette troppo" non dice dove: si misura prima di cambiare, e si
    rimisura dopo. Ogni fase scrive nel log `[COMPITI] fase | durata ms`.
    Le fasi di Gemini corrono in parallelo in piu' thread, quindi la
    somma delle righe e' piu' del tempo totale: il totale e' a parte.
    """

    def __init__(self, etichetta: str = "COMPITI") -> None:
        import threading

        self.etichetta = etichetta
        self.righe: list[tuple[str, float]] = []
        self._lucchetto = threading.Lock()
        self._inizio = time.perf_counter()

    def fase(self, nome: str) -> Any:
        from contextlib import contextmanager

        @contextmanager
        def cronometro() -> Any:
            inizio = time.perf_counter()
            try:
                yield
            finally:
                self.segna(nome, (time.perf_counter() - inizio) * 1000)

        return cronometro()

    def segna(self, nome: str, ms: float) -> None:
        with self._lucchetto:
            self.righe.append((nome, ms))
        print(f"[{self.etichetta}] {nome} | {ms:.0f} ms", flush=True)

    def totale_ms(self) -> float:
        return (time.perf_counter() - self._inizio) * 1000

    def tabella(self) -> str:
        """Le fasi con lo stesso nome sommate, nell'ordine in cui sono comparse."""
        somme: dict[str, list[float]] = {}
        with self._lucchetto:
            for nome, ms in self.righe:
                somme.setdefault(nome, []).append(ms)
        righe = [f"{nome:<34} {len(v):>3}x {sum(v):>9.0f} ms" for nome, v in somme.items()]
        return "\n".join([*righe, f"{'TOTALE (tempo reale)':<34}      {self.totale_ms():>9.0f} ms"])


def misura(tempi: Tempi | None, nome: str) -> Any:
    """La fase misurata, o niente se nessuno misura."""
    from contextlib import nullcontext

    return tempi.fase(nome) if tempi is not None else nullcontext()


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


def _e_nostra(h: int) -> bool:
    """Vero se la finestra e' di V.O.I.D. stesso (l'HUD, un riquadro suo)."""
    if not h or sys.platform != "win32":
        return False
    import win32process

    try:
        return win32process.GetWindowThreadProcessId(h)[1] == os.getpid()
    except Exception:  # noqa: BLE001 — win32 solleva pywintypes.error
        return False


def _mettila_sotto(h: int) -> None:
    """Manda una finestra di V.O.I.D. in fondo, senza chiuderla."""
    import win32con
    import win32gui

    try:
        win32gui.SetWindowPos(h, win32con.HWND_BOTTOM, 0, 0, 0, 0,
                              win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)
    except Exception as e:  # noqa: BLE001
        print(f"[Lettore] non sono riuscito a spostare dietro una finestra di V.O.I.D.: {e}")


def _chi_copre(h: int, x: int, y: int, app: App = LAZ) -> str:
    """Chi c'e' sopra la finestra nel punto (x, y); "" se c'e' lei.

    Windows tiene il primo piano e la sovrapposizione separati: una
    finestra "sempre in primo piano" copre anche chi ha il primo piano.
    Se a coprire e' una finestra di V.O.I.D. (l'HUD, un riquadro), non ci
    si ferma: e' roba nostra, la si manda dietro e si va avanti. Oggi
    nessuna finestra di V.O.I.D. e' "sempre in primo piano" (controllate
    il 2026-09-20), ma una che lo diventasse non deve finire nella
    fotografia del libro.
    """
    import win32gui

    sotto = finestra_sotto(x, y)
    if not sotto or sotto == h or _processo(sotto) == app.processo:
        return ""
    if _e_nostra(sotto):
        print("[Lettore] una finestra di V.O.I.D. copriva il libro: la metto dietro")
        _mettila_sotto(sotto)
        time.sleep(0.2)
        dopo = finestra_sotto(x, y)
        if not dopo or dopo == h or _processo(dopo) == app.processo or _e_nostra(dopo):
            return ""
        sotto = dopo
    titolo = win32gui.GetWindowText(sotto)[:40]
    return f"{_processo(sotto) or 'un\'altra finestra'}" + (f" «{titolo}»" if titolo else "")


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
    print(f"[Lettore] apro {app.nome}")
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
            # Il tempo di disegnare la libreria: finche' lo schermo cambia,
            # non di piu'. Era una pausa fissa di 3 secondi.
            try:
                _attendi_calma(h, None, 3.0, app)
            except LettoreError:
                time.sleep(1.0)      # non ancora davanti: ci pensa chi chiama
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
    # Se davanti c'e' un'altra applicazione E sta proprio sopra la nostra
    # finestra, quello che si vede adesso li' e' roba sua: quando il cambio
    # sara' vero, quei pixel cambieranno. Con due schermi la finestra
    # davanti e' spesso sull'ALTRO monitor (il 2026-09-20 era Visual Studio
    # Code): li' non copre niente, e aspettare un cambio che non puo'
    # arrivare faceva dire "resta coperta" a schermo libero.
    copriva = (bool(davanti) and davanti != h and _processo(davanti) != app.processo
               and _si_sovrappongono(davanti, h))
    prima = _schermo_grezzo(h) if copriva else None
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
    if prima is not None and nostra(h, app) and not _attendi_ridisegno(h, prima):
        # Windows dice che il primo piano e' nostro, ma li' non e' cambiato
        # niente: puo' essere una finestra "sempre in primo piano" che resta
        # sopra. Non ci si ferma qui — a dirlo con certezza e' _chi_copre,
        # che guarda la vera sovrapposizione prima di ogni fotografia — ma
        # si lascia detto nel log.
        print(f"[Lettore] {app.nome} è davanti ma lo schermo non si è ridisegnato")


# Quante volte si prova a riprendersi il primo piano prima di arrendersi.
RIPRESE_PRIMO_PIANO = 2


def _assicura_primo_piano(h: int, app: App = LAZ, tentativi: int = RIPRESE_PRIMO_PIANO) -> None:
    """Prima di premere un tasto: il primo piano dev'essere dell'app. Se non lo e', se lo riprende.

    I tasti vanno alla finestra in primo piano, qualunque sia. Prima qui
    ci si fermava e basta — "non e' piu' in primo piano, non scrivo
    nell'altra finestra" — e una finestra passata davanti per un attimo
    (un aggiornamento, una notifica, un terminale lasciato aperto)
    buttava via tutti i compiti fatti fino a quel momento.

    Fermarsi pero' era giusto per una ragione che resta: se davanti c'e'
    un **terminale** o la finestra Esegui, scrivere "1131" e Invio non
    scrive un numero di pagina, esegue un comando. E' lo stesso pericolo
    che `actions/input_sicuro` presidia per i tool di tastiera, e qui si
    usa la sua stessa definizione di "finestra pericolosa" per non avere
    due idee diverse della stessa cosa.

    La via d'uscita non e' chiedere conferma all'utente (i compiti girano
    in sottofondo, e una domanda a meta' lavoro sarebbe un lavoro perso):
    e' **riportare davanti il lettore** e ricontrollare. Si scrive solo
    quando il primo piano e' tornato suo; se dopo i tentativi non lo e',
    allora ci si ferma davvero, dicendo chi c'e'.
    """
    if nostra(h, app):
        return
    from actions.input_sicuro import finestra_pericolosa

    for _ in range(max(1, tentativi)):
        pericolosa = finestra_pericolosa()
        chi = _chi_davanti()
        if pericolosa:
            print(f"[Lettore] davanti c'è {pericolosa}: lì un tasto è un comando, "
                  f"riporto {app.nome} davanti prima di scrivere")
        else:
            print(f"[Lettore] davanti c'è {chi}: riporto {app.nome} davanti")
        _porta_davanti(h, app)
        if nostra(h, app):
            return
    raise LettoreError(f"{app.nome} non riesce a tornare in primo piano (davanti c'è {_chi_davanti()}): "
                       "non scrivo nell'altra finestra")


def _si_sovrappongono(a: int, b: int) -> bool:
    """Vero se le due finestre occupano un pezzo di schermo in comune."""
    import win32gui

    try:
        ax0, ay0, ax1, ay1 = win32gui.GetWindowRect(a)
        bx0, by0, bx1, by1 = win32gui.GetWindowRect(b)
    except Exception:  # noqa: BLE001 — win32 solleva pywintypes.error
        return True
    return min(ax1, bx1) - max(ax0, bx0) > 0 and min(ay1, by1) - max(ay0, by0) > 0


def _schermo_grezzo(h: int) -> Any:
    """I pixel dello schermo nel rettangolo della finestra, senza chiedere
    di chi sia il primo piano: serve a confrontare prima e dopo."""
    import mss
    import numpy as np
    from PIL import Image
    import win32gui

    l, t, r, b = win32gui.GetWindowRect(h)
    crea = getattr(mss, "MSS", None) or mss.mss
    with crea() as sct:
        sc = sct.monitors[0]
        x0, y0 = max(l, sc["left"]), max(t, sc["top"])
        x1, y1 = min(r, sc["left"] + sc["width"]), min(b, sc["top"] + sc["height"])
        if x1 - x0 < 8 or y1 - y0 < 8:
            return None
        scatto = sct.grab({"left": x0, "top": y0, "width": x1 - x0, "height": y1 - y0})
    img = Image.frombytes("RGB", scatto.size, scatto.rgb).reduce(8)
    return np.asarray(img, dtype=np.int16)


def _attendi_ridisegno(h: int, prima: Any, massimo: float = ATTESA_RIDISEGNO_S) -> bool:
    """Aspetta che lo schermo mostri la finestra appena messa davanti.

    Windows dice "adesso il primo piano e' tuo" prima che il desktop si sia
    ridisegnato. Visto il 2026-09-20: laZ Ebook stava dietro il terminale,
    e' stata portata davanti, GetForegroundWindow diceva laZ, e la
    fotografia ha preso i pixel vecchi — la finestra di prima. Il modello
    ha descritto quella, e i compiti si sono fermati dicendo di non vedere
    la libreria. Uno schermo fermo non basta a capirlo (erano tutte e due
    immagini ferme): l'unica prova e' che i pixel cambino.
    """
    if prima is None:
        return False
    fine = time.monotonic() + massimo
    while time.monotonic() < fine:
        time.sleep(0.05)
        ora = _schermo_grezzo(h)
        if ora is not None and _quanto_diverse(ora, prima) > 0.02:
            return True
    return False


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
    chi = _chi_copre(h, (l + r) // 2, (t + b) // 2, app)
    if chi:
        # Essere "in primo piano" non basta: una finestra con l'opzione
        # "sempre in primo piano" (WS_EX_TOPMOST) resta sopra comunque.
        # Visto il 2026-09-20 con l'app Claude: laZ Ebook risultava davanti,
        # la fotografia prendeva la finestra di Claude, e il modello
        # descriveva quella ("un'interfaccia di chat, non l'app laZ Ebook").
        # Si guarda chi c'e' davvero sotto il centro della finestra, come si
        # fa gia' prima di ogni clic.
        raise LettoreError(f"{app.nome} è coperta da {chi}, che sta sempre in primo piano: riducila a icona "
                           "e richiedimelo")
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

# Con il libro preciso (config/libri.json) al modello non si chiede piu'
# "il libro di matematica": si chiede di LEGGERE tutti i libri, e quale
# cliccare lo decide il codice confrontando i titoli. Due volumi con lo
# stesso titolo sono proprio il caso in cui "quello di matematica" non
# vuol dire niente.
_ELENCO_LIBRI = """- se e' la libreria: 'libri' = TUTTI i libri visibili. Per ognuno 'titolo' e
  'sottotitolo' copiati ESATTAMENTE come sono scritti sotto la copertina
  (il sottotitolo e' la riga piu' piccola sotto il titolo, per esempio
  "Volume 2 con Tutor"; vuoto se non c'e'), e {dove} del SUO pulsante
  {pulsante};"""

_ISTRUZIONI_LIBRERIA = """Questa e' la finestra dell'app {app} per i libri digitali. Dimmi:
""" + _DESCRIZIONE_SCHERMATE + "\n" + _ELENCO_LIBRI + """
- se e' "altro": 'uscita' = il riquadro, [ymin, xmin, ymax, xmax] in
  millesimi dell'immagine, del pulsante che chiude l'avviso o riporta alla
  libreria, ed 'etichetta' la scritta su quel pulsante.
""" + _REGOLA_USCITA

_ISTRUZIONI_LIBRERIA_PUNTO = """Questa e' la finestra dell'app {app} per i libri digitali,
un'immagine larga {larga} e alta {alta} pixel. Dimmi:
""" + _DESCRIZIONE_SCHERMATE + "\n" + _ELENCO_LIBRI + """
- se e' "altro": 'uscita' = [x, y], il centro del pulsante che chiude
  l'avviso o riporta alla libreria, ed 'etichetta' la scritta su quel
  pulsante.
""" + _REGOLA_USCITA

_FORMA_LIBRERIA = ('{"schermata": "libreria", "descrizione": "...", "libri": [{"titolo": "...", "sottotitolo": '
                   '"...", "punto": [640, 480]}], "uscita": null, "etichetta": null}')


def _schema_libreria(gt: Any) -> Any:
    riquadro = gt.Schema(type=gt.Type.ARRAY, nullable=True, items=gt.Schema(type=gt.Type.INTEGER))
    return gt.Schema(type=gt.Type.OBJECT, properties={
        "schermata": gt.Schema(type=gt.Type.STRING, enum=list(SCHERMATE)),
        "descrizione": gt.Schema(type=gt.Type.STRING),
        "libri": gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.OBJECT, properties={
            "titolo": gt.Schema(type=gt.Type.STRING),
            "sottotitolo": gt.Schema(type=gt.Type.STRING),
            "pulsante": riquadro}, required=["titolo", "pulsante"])),
        "uscita": riquadro,
        "etichetta": gt.Schema(type=gt.Type.STRING, nullable=True),
    }, required=["schermata", "descrizione"])


# Quanto deve somigliare il titolo letto a quello di libri.json per cliccarlo.
SOGLIA_TITOLO = 0.9


def scegli_nella_libreria(voci: Any, libro: Any) -> tuple[tuple[float, float] | None, str]:
    """Fra i libri letti sulla libreria, il centro del pulsante di `libro`.

    (centro, titolo letto); centro None se nessuno coincide abbastanza, o
    se due coincidono uguale (lo stesso titolo due volte: non si sceglie).
    """
    from actions.libri import titolo_coincide

    punteggi = []
    for v in voci if isinstance(voci, list) else []:
        if not isinstance(v, dict) or v.get("centro") is None:
            continue
        letto = f"{v.get('titolo') or ''} {v.get('sottotitolo') or ''}".strip()
        punteggi.append((titolo_coincide(letto, libro), letto, v["centro"]))
    punteggi.sort(key=lambda x: x[0], reverse=True)
    if not punteggi or punteggi[0][0] < SOGLIA_TITOLO:
        return None, ""
    if len(punteggi) > 1 and punteggi[1][0] >= punteggi[0][0] - 0.02:
        return None, ""
    return punteggi[0][2], punteggi[0][1]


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


def guarda(img: Any, materia: str, motore: str = "gemini", app: App = LAZ, libro: Any = None) -> dict[str, Any]:
    """Cosa mostra l'app. 'centro' = dove cliccare il libro, 'centro_uscita' =
    dove chiudere un avviso; tutti e due in frazioni dell'immagine.

    Gemini da' i riquadri in millesimi; Claude, abituato a usare il
    computer, da' un punto in pixel dell'immagine che riceve — e le
    immagini oltre 1568 pixel le rimpicciolisce da se', quindi gliela si
    manda gia' di quella misura, per non sbagliare la scala.

    Con `libro` (un actions.libri.Libro) il modello elenca tutti i libri e
    'centro' e' il pulsante di quello col titolo giusto, scelto qui;
    'titolo_scelto' e' il titolo letto sotto quel pulsante.
    """
    from actions.compiti_libro import chiedi_json

    ridotta = img.copy()
    if motore == "gemini":
        ridotta.thumbnail((1600, 1600))
        if libro is not None:
            istruzioni = _ISTRUZIONI_LIBRERIA.format(
                app=app.nome, pulsante=app.pulsante,
                dove="'pulsante' = il riquadro [ymin, xmin, ymax, xmax] in millesimi dell'immagine")
            dati = chiedi_json(motore, [_png(ridotta), istruzioni], _schema_libreria, "", 0.0, veloce=True)
        else:
            dati = chiedi_json(motore, [_png(ridotta), _ISTRUZIONI_SCHERMATA.format(
                materia=materia, app=app.nome, pulsante=app.pulsante)], _schema_schermata, "", 0.0, veloce=True)

        def centro(valore: Any) -> tuple[float, float] | None:
            if isinstance(valore, list) and len(valore) == 4:
                ymin, xmin, ymax, xmax = (float(v) for v in valore)
                return (xmin + xmax) / 2000, (ymin + ymax) / 2000
            return None

        chiave_libro = "pulsante"
    else:
        ridotta.thumbnail((1568, 1568))
        if libro is not None:
            istruzioni = _ISTRUZIONI_LIBRERIA_PUNTO.format(
                app=app.nome, pulsante=app.pulsante, larga=ridotta.width, alta=ridotta.height,
                dove="'punto' = [x, y], il centro in pixel di questa immagine,")
            dati = chiedi_json(motore, [_png(ridotta), istruzioni], _schema_libreria, _FORMA_LIBRERIA, 0.0,
                               veloce=True)
        else:
            dati = chiedi_json(motore, [_png(ridotta), _ISTRUZIONI_SCHERMATA_PUNTO.format(
                materia=materia, larga=ridotta.width, alta=ridotta.height, app=app.nome, pulsante=app.pulsante)],
                _schema_schermata, _FORMA_SCHERMATA, 0.0, veloce=True)

        def centro(valore: Any) -> tuple[float, float] | None:
            if isinstance(valore, list) and len(valore) == 2:
                return float(valore[0]) / ridotta.width, float(valore[1]) / ridotta.height
            return None

        chiave_libro = "punto"

    def dentro(c: tuple[float, float] | None) -> tuple[float, float] | None:
        return c if c is not None and all(0.0 <= v <= 1.0 for v in c) else None

    dati["schermata"] = normalizza_schermata(dati.get("schermata"))
    dati["centro_uscita"] = dentro(centro(dati.get("uscita")))
    if libro is not None:
        voci = [v for v in dati.get("libri") or [] if isinstance(v, dict)]
        for v in voci:
            v["centro"] = dentro(centro(v.get(chiave_libro)))
        dati["libri"] = voci
        dati["titoli"] = [f"{v.get('titolo') or ''} {v.get('sottotitolo') or ''}".strip() for v in voci]
        dati["centro"], dati["titolo_scelto"] = scegli_nella_libreria(voci, libro)
    else:
        dati["centro"] = dentro(centro(dati.get(chiave_libro)))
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

# Oltre questo rapporto fra larghezza e altezza, la carta sullo schermo e'
# di due pagine. Misurato il 2026-09-26 su HUB Young: una pagina 0,75, due
# 1,5.
DUE_PAGINE_OLTRE = 1.2


def carta(area: Any) -> tuple[int, int, int, int] | None:
    """Il riquadro delle pagine dentro l'area, senza lo sfondo attorno.

    Lo sfondo e' il colore dei bordi a destra e a sinistra; la carta sono
    le colonne e le righe che per buona parte ne differiscono. Le frecce
    per sfogliare, piccole e sullo sfondo, non arrivano a contare.
    """
    import numpy as np

    a = np.asarray(area.convert("RGB"), dtype=np.int16)
    if a.shape[0] < 20 or a.shape[1] < 20:
        return None
    bordi = np.concatenate([a[:, :4].reshape(-1, 3), a[:, -4:].reshape(-1, 3)])
    diversi = (np.abs(a - np.median(bordi, axis=0)) > 15).any(axis=2)
    colonne = np.flatnonzero(diversi.mean(axis=0) > 0.5)
    righe = np.flatnonzero(diversi.mean(axis=1) > 0.3)
    if not len(colonne) or not len(righe):
        return None
    return int(colonne[0]), int(righe[0]), int(colonne[-1]) + 1, int(righe[-1]) + 1


def pagine_affiancate(img: Any, pagina: Any, scala: float = 1.0, app: App = LAZ) -> dict[str, bytes]:
    """Le pagine mostrate, separate e col loro numero.

    Pari a sinistra e dispari a destra, come in ogni libro stampato: la
    1118 sta a sinistra della 1119, e la B24 a sinistra della B25. Si
    taglia qualche pixel oltre la meta', per non perdere un numero
    d'esercizio che stia a filo.

    Un lettore che puo' mostrare anche una pagina sola (HUB Young) si
    guarda: se la carta sullo schermo e' alta piu' che larga, e' una pagina
    sola, ed e' quella chiesta. Senza questo controllo la pagina singola
    sarebbe stata tagliata a meta' e chiamata "336" e "337".
    """
    from actions.libri import etichetta, pagina_pari, pagina_vicina

    area = _area_pagine(img, scala, app)
    if app.affiancate is None:
        riquadro = carta(area)
        if riquadro is not None:
            x0, y0, x1, y1 = riquadro
            area = area.crop((max(0, x0 - 10), max(0, y0 - 10), min(area.width, x1 + 10),
                              min(area.height, y1 + 10)))
        if riquadro is None or (riquadro[2] - riquadro[0]) < DUE_PAGINE_OLTRE * (riquadro[3] - riquadro[1]):
            return {etichetta(pagina): _png(area)}
    meta = area.width // 2
    sinistra = area.crop((0, 0, min(area.width, meta + 20), area.height))
    destra = area.crop((max(0, meta - 20), 0, area.width, area.height))
    pari = pagina_pari(pagina)
    return {pari: _png(sinistra), pagina_vicina(pari): _png(destra)}


# Il libro lasciato aperto dall'ultimo lavoro, per app: (finestra, id del
# libro, le pagine com'erano alla fine, le pagine mostrate — una o due, vedi
# pagine_affiancate). Serve a non rifare libreria e
# apertura (circa 10 secondi) quando si torna sullo stesso libro — ma SOLO
# se lo schermo e' identico a come lo si e' lasciato: se qualcuno ha
# toccato il lettore, anche solo sfogliato, non ci si fida e si ripassa
# dalla libreria. Un ricordo non verificato e' proprio lo "stato rimasto
# dalla richiesta prima" che fa aprire il libro sbagliato.
_RICORDO: dict[str, tuple[int, str, Any, tuple[str, ...]]] = {}
# Quanto possono differire le pagine per dirle "come le ho lasciate".
UGUALI_SOTTO = 0.01
# Quanti punti possono differire nel riquadro del numero di pagina per
# dirlo "lo stesso di prima" (vedi riquadro_uguale).
PUNTI_DI_TOLLERANZA = 3


def dimentica(app: App | None = None) -> None:
    """Toglie il ricordo del libro aperto (di un'app, o di tutte)."""
    if app is None:
        _RICORDO.clear()
    else:
        _RICORDO.pop(app.processo, None)


# Dopo Invio, per quanto il riquadro deve mostrare di nuovo il numero di
# prima, con le pagine ferme, per dire che il lettore non si muovera'.
FERMO_DOPO_S = 2.0


def aspetta_cambio(pagine: Callable[[], Any], barra: Callable[[], Any], prima_pagine: Any, riquadro: Any,
                   massimo: float) -> bool:
    """Vero appena le pagine cominciano a cambiare; falso se il lettore resta dov'e'.

    Il caso "resta dov'e'" e' frequente: laZ Ebook riapre il libro
    sull'ultima pagina vista, e chiederle la pagina che mostra gia' non
    cambia niente. Prima lo si capiva aspettando il tetto intero (6 s) che
    le pagine cambiassero; misurato il 2026-09-19, quasi 10 s di "apertura
    pagina" su 20 del compito intero. Ma se dopo Invio il riquadro mostra
    di nuovo il numero di prima e le pagine non si sono mosse per un
    secondo, il numero e' stato accettato e non c'e' niente da cambiare.
    """
    fine = time.monotonic() + massimo
    fermo_da: float | None = None
    while time.monotonic() < fine:
        time.sleep(PASSO_S)
        if _quanto_diverse(pagine(), prima_pagine) > 0.05:
            return True
        if riquadro_uguale(barra(), riquadro):
            fermo_da = fermo_da or time.monotonic()
            if time.monotonic() - fermo_da >= FERMO_DOPO_S:
                return False
        else:
            fermo_da = None
    return False


# Sotto questa luminosita' rispetto a prima, le pagine non sono cambiate:
# ci hanno messo sopra un velo. Misurato il 2026-09-20: l'avviso di laZ
# scurisce le pagine al 70%, voltare pagina le lascia al 103%.
VELO_SOTTO = 0.85
# Quanto puo' scostarsi il "dopo" dal "prima" solo scurito (0..1). Misurato:
# velo 0,035; pagina voltata 0,097.
RESIDUO_VELO = 0.06


def solo_un_avviso(dopo: Any, prima: Any) -> bool:
    """Vero se sulle pagine di prima e' comparso un avviso, invece di una
    pagina nuova.

    "Si prega di inserire il numero di pagina valido" non copre solo il
    centro: laZ Ebook scurisce TUTTE le pagine dietro, quindi "lo schermo
    e' cambiato" e un numero rifiutato sembrava accettato (visto il
    2026-09-20 con pagina 2400, e con 3000 in un altro libro). Ma un velo
    e' la stessa immagine moltiplicata: la struttura resta identica, cambia
    solo la luce. Voltare pagina cambia la struttura e lascia la luce dov'era.
    """
    import numpy as np

    if dopo is None or prima is None or dopo.shape != prima.shape:
        return False
    media_prima = float(prima.mean())
    if media_prima <= 1.0 or float(dopo.mean()) / media_prima >= VELO_SOTTO:
        return False
    x, y = prima.ravel().astype(np.float64), dopo.ravel().astype(np.float64)
    if x.std() < 1e-6:
        return False
    alfa, beta = np.polyfit(x, y, 1)
    residuo = float(np.abs(y - (alfa * x + beta)).mean()) / 255.0
    return residuo < RESIDUO_VELO


def riquadro_uguale(a: Any, b: Any) -> bool:
    """Vero se il riquadro del numero di pagina mostra la stessa cosa di prima.

    Lo stesso testo ridisegnato e' identico al pixel; si lascia margine
    per qualche punto e basta. Una soglia in percentuale NON va: visto il
    2026-09-19, da "1130-1131" a "1132-1133" cambiano due cifre, meno
    dell'1% del riquadro, e con la soglia all'1% la pagina cambiata
    sembrava rifiutata.
    """
    import numpy as np

    if a.shape != b.shape:
        return False
    diversi = int((np.abs(a.astype(np.int16) - b.astype(np.int16)) > 24).any(axis=2).sum())
    return diversi <= PUNTI_DI_TOLLERANZA


class Lettore:
    """Il lettore portato al libro di una materia, pagina per pagina.

    Si ricorda le coppie di pagine gia' fotografate: gli esercizi di una
    consegna stanno quasi sempre su due pagine affiancate, e la seconda
    non va cercata di nuovo. Il ricordo vive quanto il Lettore, cioe' una
    richiesta: ogni richiesta ne crea uno nuovo.

    Con `libro` (un actions.libri.Libro, da config/libri.json) apre quel
    libro preciso, riconosciuto dal titolo; senza, come prima, "il libro
    di `materia`" scelto dal modello (lo usa ancora studio_libro).
    """

    def __init__(self, materia: str, motore: str = "gemini", app: App | None = None,
                 tempi: Tempi | None = None, libro: Any = None,
                 avvisa: Callable[[str], None] | None = None, fermati: Any = None) -> None:
        self.materia = materia
        self.motore = motore
        self.libro = libro
        self.app = app or (APP_PER_NOME.get(libro.app, LAZ) if libro is not None else app_per_materia(materia))
        self.tempi = tempi
        self.avvisa = avvisa
        # Un threading.Event: chi ha smesso di aspettare lo alza, e il
        # lettore si ferma al passo dopo invece di continuare a cliccare.
        self.fermati = fermati
        self.h: int | None = None
        self._scatti: dict[str, bytes] = {}
        # Se questo lavoro ha gia' aperto il libro della materia. Non basta
        # che l'app sia aperta: puo' mostrare la libreria, un altro libro o
        # un avviso. Visto il 2026-09-16: con l'app gia' aperta si saltava
        # la libreria e si scriveva il numero di pagina nel posto sbagliato.
        self._libro_aperto = False
        # Il titolo letto sotto il pulsante cliccato: e' il libro aperto.
        self.titolo_aperto = ""

    def _di(self, testo: str) -> None:
        if self.avvisa is not None:
            try:
                self.avvisa(testo)
            except Exception as e:  # noqa: BLE001 — un avviso perso non ferma il lavoro
                print(f"[Lettore] avviso non riuscito: {e}")

    def _controlla_fermati(self) -> None:
        if self.fermati is not None and self.fermati.is_set():
            raise LettoreError("il lavoro è stato fermato perché ci stava mettendo troppo")

    def _apri_libro(self) -> None:
        """Dall'app come la si trova al libro della materia aperto.

        Si guarda e si agisce, piu' volte: l'app puo' essere ancora in
        caricamento, avere un libro aperto (si torna alla libreria), un
        avviso davanti (lo si chiude con un pulsante innocuo). Solo il
        modulo di accesso vero ferma tutto subito.
        """
        import win32gui

        app = self.app
        with misura(self.tempi, "avvio app"):
            h = self.h = avvia(app)
            # La finestra puo' cambiare mentre il libro si apre: chi chiama
            # fotografa e clicca su self.h, che va tenuto aggiornato.
            prepara_finestra(h, app)
            _attendi_calma(h, None, 5.0, app)
        fine = time.monotonic() + ATTESA_LIBRERIA_S
        img: Any = None
        stato: dict[str, Any] = {}
        # Un titolo che non si trova si cerca con un secondo sguardo: il
        # modello a volte salta una riga. Due volte no: allora non c'e'.
        sguardi_senza_titolo = 0
        for _ in range(SGUARDI_MASSIMI):
            if time.monotonic() > fine:
                break
            self._controlla_fermati()
            self._riaggancia()
            h = self.h or h
            prepara_finestra(h, app)
            # Prima si guarda in casa: se la copertina di QUESTO libro e'
            # gia' stata imparata, trovarla e' template matching in locale
            # (decine di millisecondi) invece di una richiesta a Gemini con
            # un'immagine dentro (da 2 a 12 secondi, misurato). Vedi
            # actions/copertine.py. Serve solo quando il libro e' deciso:
            # studio_libro chiede "il libro della materia" e lascia
            # scegliere al modello.
            with misura(self.tempi, "fotografia libreria"):
                img, inizio = fotografa(h, app)
            centro_locale = None
            if self.libro is not None:
                with misura(self.tempi, "ricerca libro (copertina in locale)"):
                    centro_locale = copertine.riconosci(img, app.processo, self.libro.id)
            if centro_locale is not None:
                stato = {"schermata": "libreria", "centro": centro_locale,
                         "titolo_scelto": self.libro.nome if self.libro else "",
                         "descrizione": "copertina riconosciuta in locale"}
            else:
                with misura(self.tempi, "ricerca libro (modello guarda)"):
                    # Senza libro, la chiamata di sempre (la usa studio_libro).
                    stato = (guarda(img, self.materia, self.motore, app) if self.libro is None
                             else guarda(img, self.materia, self.motore, app, self.libro))
            schermata = stato["schermata"]
            print(f"[Lettore] {app.nome}: {schermata} — {str(stato.get('descrizione') or '')[:80]}")
            l, t, _, _ = win32gui.GetWindowRect(h)

            if schermata == "libreria":
                centro = stato.get("centro")
                if not centro:
                    titoli = ", ".join(stato.get("titoli") or []) or "nessuno"
                    if self.libro is not None:
                        sguardi_senza_titolo += 1
                        print(f"[Lettore] «{self.libro.nome}» non trovato fra: {titoli}")
                        if sguardi_senza_titolo < 2:
                            continue
                        raise LettoreError(
                            f"nella libreria di {app.nome} non trovo «{self.libro.nome}» (ci sono: {titoli}): "
                            "controlla il titolo in config/libri.json")
                    raise LettoreError(
                        f"nella libreria di {app.nome} non vedo un libro di {self.materia} (ci sono: {titoli})")
                with misura(self.tempi, "apertura libro"):
                    prima = _pagine_ridotte(h, app)
                    _clic_schermo(h, int(l + inizio[0] + centro[0] * img.width),
                                  int(t + inizio[1] + centro[1] * img.height), app)
                    self._riaggancia()
                    _attendi_calma(self.h or h, prima, ATTESA_LIBRO_S, app, pagine=True)
                    self._dopo_apertura()
                self._libro_aperto = True
                self.titolo_aperto = str(stato.get("titolo_scelto") or "")
                self._controlla_titolo()
                if self.libro is not None:
                    print(f"[Lettore] aperto «{self.titolo_aperto}» (chiesto «{self.libro.nome}»)")
                    self._di(f"libro aperto: {self.libro.nome}")
                    # Il momento in cui si sa con certezza dov'era quel
                    # libro: si ritaglia la copertina, e la prossima volta
                    # non serve piu' chiedere a Gemini. Se il centro l'ha
                    # trovato il riconoscimento locale, era gia' imparata.
                    if centro_locale is None:
                        copertine.impara(img, (centro[0], centro[1]), app.processo, self.libro.id)
                return
            if schermata == "lettore":
                # Un libro e' gia' aperto, ma quale non si vede dalla barra:
                # si torna alla libreria e si apre quello giusto.
                with misura(self.tempi, "ritorno alla libreria"):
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

    def _dopo_apertura(self) -> None:
        """I tasti che l'app vuole appena aperto un libro (l'indice di HUB Young)."""
        import pyautogui

        if not self.app.dopo_apertura or self.h is None:
            return
        for tasto in self.app.dopo_apertura:
            _assicura_primo_piano(self.h, self.app)
            with _MouseNellAngolo():
                pyautogui.press(tasto)
        _attendi_calma(self.h, None, 3.0, self.app)

    def _controlla_titolo(self) -> None:
        """Se il titolo della finestra dice il libro aperto, dev'essere quello chiesto.

        Il libro si sceglie dal titolo letto nella libreria; HUB Young lo
        scrive anche nel titolo della finestra, e guardarlo costa niente.
        Un titolo non ancora aggiornato ("HUB Young" e basta) non dice
        niente e non ferma niente.
        """
        import win32gui
        from actions.libri import titolo_coincide

        if not self.app.titolo_in_finestra or self.libro is None or self.h is None:
            return
        _, _, aperto = win32gui.GetWindowText(self.h).partition(" - ")
        if aperto and titolo_coincide(aperto, self.libro) < SOGLIA_TITOLO:
            dimentica(self.app)
            raise LettoreError(f"ho aperto «{aperto.strip()}» invece di «{self.libro.nome}»: mi fermo invece di "
                               "leggere il libro sbagliato")
        if aperto:
            self.titolo_aperto = aperto.strip()

    def _scrivi_pagina(self, h: int, numero: Any) -> str:
        """Porta il lettore a `numero`: "cambiata", "ferma" o "rifiutata".

        Il riquadro, cliccato, diventa un campo vuoto col cursore: si
        controlla che la barra sia davvero cambiata prima di scrivere.
        Senza quel controllo le cifre finivano nella pagina (che e' una
        pagina web dentro l'app) e il Ctrl+A di prima selezionava tutto
        il libro: visto, con la fotografia della 1118 salvata come 1120.

        "rifiutata": il libro non ha quella pagina. laZ Ebook mostra
        "Si prega di inserire il numero di pagina valido" sopra le pagine
        (che quindi cambiano) e il riquadro torna al numero di prima. Visto
        il 2026-09-19 col Volume 1 aperto al posto del 2: prima quel
        cambio sembrava la pagina chiesta, e si fotografava l'avviso.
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
            # Il riquadro puo' essere GIA' in modifica: dopo un numero
            # rifiutato laZ ci lascia dentro il cursore (visto il
            # 2026-09-20, col bordo blu), e allora cliccarlo non cambia
            # niente da vedere. Prima ci si fermava qui; adesso si scrive
            # lo stesso e a giudicare e' il risultato — le cifre che
            # finissero sulla pagina non fanno danno, non c'e' nessun
            # Ctrl+A che selezioni il libro.
            print(f"[Lettore] il riquadro di {app.nome} non cambia al clic: forse è già in modifica, scrivo")
        # I tasti vanno alla finestra in primo piano, qualunque sia: se nel
        # frattempo e' passata davanti un'altra (un terminale, un avviso di
        # Windows), la si rimanda dietro e si va avanti invece di buttare
        # via i compiti a meta'.
        _assicura_primo_piano(h, app)
        from actions.libri import etichetta

        with _MouseNellAngolo():
            pyautogui.typewrite(etichetta(numero), interval=0.02)
            pyautogui.press("enter")
        if not aspetta_cambio(lambda: _pagine_ridotte(h, app), barra, prima_pagine, riquadro, ATTESA_PAGINA_S):
            return "ferma"
        if not _attendi_calma(h, prima_pagine, ATTESA_PAGINA_S, app, pagine=True):
            return "ferma"
        if solo_un_avviso(_pagine_ridotte(h, app), prima_pagine) or riquadro_uguale(barra(), riquadro):
            self._chiudi_avviso(h, prima_pagine)
            return "rifiutata"
        return "cambiata"

    def _chiudi_avviso(self, h: int, prima_pagine: Any) -> None:
        """Chiude l'avviso del numero di pagina, e controlla che sia sparito.

        Il pulsante OK e' gia' selezionato, quindi Invio basta quasi
        sempre; ma "quasi" non serve: un avviso rimasto aperto blocca il
        riquadro del numero, e la richiesta dopo si ferma dicendo "non
        riesco ad attivare il riquadro" (visto il 2026-09-20, con il libro
        seguente). Finche' il velo scuro c'e', l'avviso c'e': si riprova,
        anche con Esc.
        """
        import pyautogui

        app = self.app
        for tasto in ("enter", "esc", "enter"):
            # Prima si tornava indietro in silenzio se il primo piano non
            # era nostro: l'avviso restava aperto e a rompersi era la
            # richiesta DOPO, con un messaggio che parlava d'altro.
            _assicura_primo_piano(h, app)
            with _MouseNellAngolo():
                pyautogui.press(tasto)
            _attendi_calma(h, None, 1.5, app)
            if not solo_un_avviso(_pagine_ridotte(h, app), prima_pagine):
                # Chiuso l'avviso, il cursore puo' restare nel riquadro del
                # numero: Esc lo lascia, cosi' il prossimo clic si vede.
                with _MouseNellAngolo():
                    pyautogui.press("esc")
                return
        raise LettoreError(f"in {app.nome} è rimasto aperto l'avviso del numero di pagina e non si chiude: "
                           "chiudilo tu e richiedimelo")

    def _riaggancia(self) -> None:
        """Se l'app ha aperto il libro in un'altra finestra, si segue quella."""
        import win32gui

        aperte = finestre(self.app)
        if self.h in aperte:
            return
        davanti = win32gui.GetForegroundWindow()
        self.h = davanti if davanti in aperte else (aperte[0] if aperte else None)

    def _riusa(self) -> bool:
        """Vero se il libro giusto e' ancora aperto come l'ultimo lavoro l'ha lasciato."""
        ricordo = _RICORDO.get(self.app.processo)
        if self.libro is None or ricordo is None:
            return False
        h, libro_id, pagine, _ = ricordo
        if libro_id != self.libro.id or h not in finestre(self.app):
            dimentica(self.app)
            return False
        prepara_finestra(h, self.app)
        ora = _pagine_ridotte(h, self.app)
        if solo_un_avviso(ora, pagine):
            # Un avviso rimasto aperto dalla richiesta prima (per esempio
            # "numero di pagina non valido"): le pagine sotto sono ancora
            # quelle che si ricorda, solo velate. Si chiude e si riparte
            # pulito, invece di ripassare dalla libreria — o peggio, di
            # trovarsi il riquadro del numero bloccato dall'avviso.
            print(f"[Lettore] in {self.app.nome} era rimasto aperto un avviso: lo chiudo")
            try:
                self._chiudi_avviso(h, pagine)
            except LettoreError:
                dimentica(self.app)
                return False
            ora = _pagine_ridotte(h, self.app)
        if _quanto_diverse(ora, pagine) >= UGUALI_SOTTO:
            print("[Lettore] il lettore è stato toccato dall'ultima volta: ripasso dalla libreria")
            dimentica(self.app)
            return False
        self.h, self._libro_aperto, self.titolo_aperto = h, True, self.libro.nome
        print(f"[Lettore] «{self.libro.nome}» è ancora aperto come l'ho lasciato: lo riuso")
        self._di(f"libro aperto: {self.libro.nome}")
        return True

    def _scrivi(self, h: int, numero: Any) -> str:
        """_scrivi_pagina, accettando anche il vero/falso di prima (cambiata/ferma)."""
        esito: Any = self._scrivi_pagina(h, numero)
        if isinstance(esito, bool):
            return "cambiata" if esito else "ferma"
        return str(esito)

    def _vai(self, h: int, numero: Any) -> str:
        """Porta il lettore a `numero`: "cambiata" o "rifiutata"; errore se non si muove."""
        from actions.libri import pagina_pari, pagina_vicina

        esito = self._scrivi(h, numero)
        if esito != "ferma":
            return esito
        # Niente e' cambiato: o il lettore era gia' su quella pagina, o
        # il numero non e' entrato. Per saperlo si va alla pagina dopo
        # la coppia e si torna: questa volta il cambio si deve vedere. Se
        # dopo non si puo' andare, si prova prima: in fondo al libro la
        # pagina dopo non c'e' (visto il 2026-09-26 su HUB Young, fermo
        # sulla 464, l'ultima: "non va a pagina 464").
        for passo in (2, -2):
            if self._scrivi(h, pagina_vicina(pagina_pari(numero), passo)) != "cambiata":
                continue
            esito = self._scrivi(h, numero)
            if esito != "ferma":
                return esito
            break
        raise LettoreError(f"{self.app.nome} non va a pagina {numero}: forse il libro non ha quella pagina")

    def pagina(self, numero: Any) -> bytes | None:
        from actions.libri import etichetta

        numero = etichetta(numero)
        if numero in self._scatti:
            return self._scatti[numero]
        self._controlla_fermati()
        try:
            return self._pagina(numero)
        except LettoreError:
            # Dopo un guasto lo schermo non e' piu' quello che si ricorda.
            dimentica(self.app)
            raise

    def _pagina(self, numero: str) -> bytes | None:
        from actions.libri import stessa_pagina

        self._riaggancia()
        gia_qui = False
        if self.h is None or not self._libro_aperto:
            ricordo = _RICORDO.get(self.app.processo)
            if self._riusa():
                # Lo schermo e' identico a come lo si e' lasciato: se mostra
                # gia' questa pagina, non c'e' niente da sfogliare. Si
                # guardano le pagine mostrate davvero, non "la coppia della
                # pari": con una pagina sola sullo schermo (HUB Young) la 336
                # non c'e' solo perche' c'e' la 337.
                gia_qui = ricordo is not None and any(stessa_pagina(numero, p) for p in ricordo[3])
            else:
                self._apri_libro()
        h = self.h
        for tentativo in (1, 2):
            if gia_qui:
                print(f"[Lettore] pagina {numero} è già sullo schermo")
                break
            h = self.h
            assert h is not None
            with misura(self.tempi, "apertura pagina"):
                prepara_finestra(h, self.app)
                esito = self._vai(h, numero)
            if esito == "cambiata":
                break
            # Pagina rifiutata: o si e' aperto il libro sbagliato, o la
            # pagina non e' in questo libro. Si riapre il libro dalla
            # libreria UNA volta; se la pagina resta rifiutata, ci si ferma
            # e lo si dice, invece di fotografare l'avviso.
            nome = self.titolo_aperto or (self.libro.nome if self.libro is not None else self.app.nome)
            print(f"[Lettore] «{nome}» rifiuta pagina {numero} (tentativo {tentativo})")
            dimentica(self.app)
            if tentativo == 2:
                raise LettoreError(
                    f"ho aperto «{nome}», ma il libro dice che la pagina {numero} non esiste: forse quella "
                    "pagina è in un altro libro (o in un altro volume). Mi fermo")
            self._libro_aperto = False
            self._apri_libro()
        assert h is not None
        with misura(self.tempi, "fotografia pagine"):
            img, _ = fotografa(h, self.app)
            mostrate = pagine_affiancate(img, numero, _scala(h), self.app)
            self._scatti.update(mostrate)
        if self.libro is not None:
            _RICORDO[self.app.processo] = (h, self.libro.id, _pagine_ridotte(h, self.app), tuple(mostrate))
        return self._scatti.get(numero)
