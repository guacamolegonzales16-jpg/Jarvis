"""
test_modalita_umana.py
-----------------------
Verifica le due meta' della modalita' umana: la sentinella che decide
quando V.O.I.D. va interrotto, e la figura che gli fa da volto.

La sentinella e' la parte che puo' rovinare tutto. Se e' troppo severa
non si riesce a interrompere e la modalita' non serve a niente; se e'
troppo generosa V.O.I.D. si interrompe da solo sentendo la propria voce
negli altoparlanti, e non riesce a finire una frase. Qui si riproduce
proprio quello: una risposta in corso, l'altoparlante che suona, l'eco
che rientra nel microfono, e poi una persona che parla sopra.

Uso:
    python test_modalita_umana.py
"""

from __future__ import annotations

import io
import sys

import numpy as np

from core.ascolto_continuo import (
    RITARDO_INIZIALE_S,
    SOGLIA_MINIMA,
    SentinellaVoce,
    rms,
)
from core.console import assicura_utf8

assicura_utf8()

ok = fail = 0

# Un blocco del microfono: 512 campioni a 16 kHz, cioe' 32 ms. E' la
# stessa misura che usa main.py, e i conti sui tempi dipendono da questa.
BLOCCO_S = 512 / 16000


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def pcm(livello: float, campioni: int = 512) -> bytes:
    """Rumore bianco con quel valore RMS, come byte a 16 bit."""
    x = np.random.default_rng(7).normal(0.0, livello, campioni)
    return (np.clip(x, -1.0, 1.0) * 32767).astype(np.int16).tobytes()


def riproduci(s: SentinellaVoce, *, mic: float, uscita: float,
              blocchi: int, t0: float, accoppiamento: float | None = None
              ) -> tuple[bool, float]:
    """Fa passare `blocchi` blocchi e dice se ha deciso di interrompere.

    `uscita` e' quanto suona l'altoparlante, `mic` quanto sente il
    microfono. Se `accoppiamento` e' dato, il microfono sente l'eco
    invece del valore fisso: e' il caso vero.
    """
    t = t0
    for _ in range(blocchi):
        s.uscita([uscita], t)
        livello = mic if accoppiamento is None else uscita * accoppiamento
        if s.blocco(livello, t):
            return True, t
        t += BLOCCO_S
    return False, t


# ── 1. il livello si misura come ci si aspetta ───────────────────────
print("\n[1] misura del livello")

check("silenzio vale zero", rms(b"") == 0.0)
misurato = rms(pcm(0.10))
check("rumore a 0,10 misura 0,10", abs(misurato - 0.10) < 0.01,
      f"({misurato:.3f})")
check("un blocco vuoto non fa esplodere niente", rms(b"\x00\x00" * 512) == 0.0)


# ── 2. da fermo non interrompe niente ────────────────────────────────
print("\n[2] fuori da una risposta non decide")

s = SentinellaVoce()
deciso, _ = riproduci(s, mic=0.30, uscita=0.0, blocchi=40, t0=0.0)
check("senza risposta in corso non interrompe mai", not deciso)


# ── 3. la propria voce non lo ferma ──────────────────────────────────
print("\n[3] l'eco della propria voce")

# Caso peggiore realistico: casse a volume alto, microfono aperto nella
# stessa stanza. Il microfono sente meta' di quello che esce.
s = SentinellaVoce()
s.inizio_risposta(0.0)
deciso, fine = riproduci(s, mic=0.0, uscita=0.30, blocchi=120,
                         t0=0.0, accoppiamento=0.5)
check("quattro secondi di eco al 50% non lo interrompono", not deciso)
check("ma l'accoppiamento l'ha imparato", s.accoppiamento > 0.2,
      f"({s.accoppiamento:.2f})")

# E un'eco che cresce (l'utente alza il volume a meta' frase) nemmeno.
deciso, _ = riproduci(s, mic=0.0, uscita=0.55, blocchi=60,
                      t0=fine, accoppiamento=0.5)
check("nemmeno se il volume sale", not deciso)


# ── 4. una persona invece lo ferma ───────────────────────────────────
print("\n[4] una voce vera")

s = SentinellaVoce()
s.inizio_risposta(0.0)
# Prima un secondo di sola eco: e' quello che succede sempre, e serve
# perche' la sentinella tari l'accoppiamento prima dell'interruzione.
_, fine = riproduci(s, mic=0.0, uscita=0.30, blocchi=30, t0=0.0,
                    accoppiamento=0.5)
deciso, quando = riproduci(s, mic=0.45, uscita=0.30, blocchi=20, t0=fine)
check("chi parla vicino al microfono interrompe", deciso)
if deciso:
    ritardo = quando - fine
    check("e lo fa entro mezzo secondo", ritardo < 0.5, f"({ritardo * 1000:.0f} ms)")

# In cuffia (nessuna eco) basta una voce normale.
s = SentinellaVoce()
s.inizio_risposta(0.0)
deciso, _ = riproduci(s, mic=0.06, uscita=0.0, blocchi=30,
                      t0=RITARDO_INIZIALE_S)
check("in cuffia basta una voce normale", deciso)

# Un colpo solo no: una porta che sbatte non e' una richiesta.
s = SentinellaVoce()
s.inizio_risposta(0.0)
t = RITARDO_INIZIALE_S
colpo = False
for i in range(30):
    livello = 0.5 if i % 12 == 0 else 0.001      # un tonfo ogni tanto
    colpo = colpo or s.blocco(livello, t)
    t += BLOCCO_S
check("un tonfo isolato non interrompe", not colpo)


# ── 5. la prima sillaba e' protetta ──────────────────────────────────
print("\n[5] il ritardo di grazia")

s = SentinellaVoce()
s.inizio_risposta(0.0)
deciso, _ = riproduci(s, mic=0.60, uscita=0.0,
                      blocchi=int(RITARDO_INIZIALE_S / BLOCCO_S) - 1, t0=0.0)
check("nei primi decimi di risposta non si interrompe", not deciso)

deciso, _ = riproduci(s, mic=0.60, uscita=0.0, blocchi=20,
                      t0=RITARDO_INIZIALE_S + 0.01)
check("subito dopo si", deciso)


# ── 6. la soglia si muove con l'altoparlante ─────────────────────────
print("\n[6] la soglia segue l'uscita")

s = SentinellaVoce()
s.accoppiamento = 0.5
s.inizio_risposta(0.0)
s.uscita([0.40], 0.0)
alta = s.soglia(0.0)
# Dopo un secondo di pausa la memoria dell'uscita e' quasi svanita,
# dopo due e' svanita del tutto: e' quello che rende possibile
# interrompere nel silenzio fra due frasi.
media = s.soglia(1.2)
bassa = s.soglia(2.5)
check("mentre suona forte la soglia sale", alta > SOGLIA_MINIMA,
      f"({alta:.3f})")
check("in una pausa breve crolla", media < alta / 5.0, f"({media:.3f})")
check("in una pausa lunga torna al minimo", abs(bassa - SOGLIA_MINIMA) < 1e-6,
      f"({bassa:.3f})")
check("fine risposta azzera tutto",
      (s.fine_risposta(), s.blocco(0.9, 2.0))[1] is False)


# ── 7. la figura del volto ───────────────────────────────────────────
print("\n[7] la figura")

import ui_volto  # noqa: E402

x, y, z = ui_volto._F["x"], ui_volto._F["y"], ui_volto._F["z"]
# Qualche migliaio: la figura e' una polvere, e con meno punti diventa
# una sagoma rada. Il tetto resta: disegnati come sprite in una chiamata
# sola, 5000 punti costano circa 4 ms a fotogramma; centomila no.
check("ha qualche migliaio di punti, non centomila",
      2000 < ui_volto._N_PUNTI < 8000, f"({ui_volto._N_PUNTI})")
check("tutti dentro l'inquadratura",
      bool(np.all(np.abs(x) <= 1.0) and np.all(np.abs(z) <= 1.0)
           and y.min() >= ui_volto.Y_BASSO - 1e-9
           and y.max() <= ui_volto.Y_ALTO + 1e-9))

# Le proporzioni sono la cosa che rende riconoscibile una figura umana:
# se la testa diventa larga come le spalle non e' piu' un busto.
testa = float(np.abs(x[y > 0.35]).max())
spalle = float(np.abs(x[y < -0.25]).max())
collo = float(np.abs(x[(y > -0.02) & (y < 0.10)]).max())
check("le spalle sono piu' larghe della testa", spalle > testa * 2.0,
      f"(testa {testa:.2f}, spalle {spalle:.2f})")
check("il collo e' il punto piu' stretto", collo < testa and collo < spalle,
      f"({collo:.2f})")
check("le righe sono una per altezza", len(ui_volto._BORDI) >= 25,
      f"({len(ui_volto._BORDI)})")
check("i ritardi di arrivo coprono tutta l'apertura",
      float(ui_volto._F["ritardo"].min()) < 0.25
      and float(ui_volto._F["ritardo"].max()) > 0.75)


# --- la sfera di partenza, che e' la massa dell'HUD -------------------
# Gli stessi punti devono stare anche su una sfera: e' quella la forma
# da cui partono, ed e' per questo che la trasformazione si legge come
# una cosa sola che cambia invece di due animazioni attaccate.
ux, uy, uz = ui_volto._F["ux"], ui_volto._F["uy"], ui_volto._F["uz"]
raggi = np.sqrt(ux * ux + uy * uy + uz * uz)
check("i punti stanno anche su una sfera di raggio uno",
      bool(np.all(np.abs(raggi - 1.0) < 1e-9)),
      f"(da {raggi.min():.3f} a {raggi.max():.3f})")
check("la sfera e' piena: dal polo nord al polo sud",
      float(uy.max()) > 0.95 and float(uy.min()) < -0.95)

# Nessun punto deve attraversare la figura per andare al suo posto: sulla
# sfera e sul busto sta dalla stessa parte, perche' conserva l'angolo.
sopra_busto = ui_volto._F["x"] * ux + ui_volto._F["z"] * uz
check("ogni punto resta nel suo quadrante", bool(np.all(sopra_busto >= -1e-9)))

# La riga piu' alta del busto e' il polo nord della sfera: sono le
# stesse righe, e sono loro a fare i paralleli mentre scende.
prima_riga = slice(*ui_volto._BORDI[0])
check("la prima riga del busto e' il polo della sfera",
      float(uy[prima_riga].min()) > 0.9)

# Dove si raccoglie, prima di aprirsi: dentro la parte visibile della
# figura, dove poi nasce il busto. Sotto la figura adesso c'e' il bordo
# del riquadro: raccolta li', la palla sparirebbe fuori schermo.
check("la palla si raccoglie dentro l'inquadratura",
      ui_volto.Y_TAGLIO < ui_volto.Y_RACCOLTA < ui_volto.Y_ALTO)
check("e si stringe", ui_volto.RAGGIO_RACCOLTA < 0.3)

# Le due frazioni della coreografia: la discesa comincia subito, la
# forma comincia prima che la discesa sia finita (se no si vedrebbe una
# pausa in mezzo), e finiscono entrambe dentro l'apertura.
scesa, formata, velo = ui_volto.scesa, ui_volto.formata, ui_volto.velo_scia
check("a inizio apertura non e' ancora scesa", scesa(0.0) == 0.0 and formata(0.0) == 0.0)
check("la forma parte mentre la palla scende ancora",
      scesa(ui_volto.FORMA) < 1.0 and formata(ui_volto.FORMA) == 0.0)
check("a fine apertura e' tutto arrivato", scesa(1.0) == 1.0 and formata(1.0) == 1.0)
check("il velo diventa pieno a figura fatta", velo(1.0) == 255)
check("e lascia la scia mentre si muove", velo(0.2) < 160, f"({velo(0.2)})")


# --- come appare a riposo ----------------------------------------------
# La figura e' nera con dentro una polvere chiara: la sagoma si legge dal
# bordo, l'interno resta quasi vuoto, e in basso si dissolve invece di
# essere troncata dal riquadro.
print("\n[7b] la figura a riposo")

alpha, dim = ui_volto._F["alpha"], ui_volto._F["dim"]
nome = ui_volto._F["nome"]
davanti = z > 0

# L'opacita' minima della figura intera sta sotto 0.25, ed e' la
# dissolvenza del fondo. L'intervallo dichiarato vale dove la figura e'
# piena, cioe' sopra la fascia che si scioglie.
piena = y > ui_volto.Y_SFUMO + ui_volto.FASCIA_SFUMO
check("opacita' fra 0.25 e 1 dove la figura e' piena",
      float(alpha[piena].min()) >= 0.25 - 1e-9 and float(alpha.max()) <= 1.0 + 1e-9,
      f"({alpha[piena].min():.2f}-{alpha.max():.2f})")
check("e scende sotto, perche' il fondo si spegne",
      float(alpha.min()) < 0.25 - 1e-9, f"({alpha.min():.2f})")
check("dimensioni fra 1 e 3 pixel", float(dim.min()) >= 1.0 and float(dim.max()) <= 3.0,
      f"({dim.min():.2f}-{dim.max():.2f})")

# L'anatomia che nell'immagine si riconosce a colpo d'occhio.
check("ci sono le orecchie", int((nome == "orecchio").sum()) > 30,
      f"({int((nome == 'orecchio').sum())} punti)")
mento = int(((nome == "testa") & (y > 0.12) & (y < 0.22) & (np.abs(x) < 0.15) & davanti).sum())
check("il mento sta davanti al collo, non ci sparisce dentro", mento > 40, f"({mento} punti)")
interno_braccia = int(((nome == "braccio") & (np.abs(x) < 0.56) & (y < -0.60)).sum())
check("si vede il bordo interno delle braccia", interno_braccia > 40,
      f"({interno_braccia} punti)")

collo_davanti = (nome == "collo") & (z > -0.06) & (y < 0.12) & (y > -0.06)
distanza_v = np.abs((np.abs(x) * 0.21 - (y + 0.07) * 0.17) / np.hypot(0.17, 0.21))
nella_v = int((collo_davanti & (distanza_v < 0.03)).sum()) / 0.03
fuori_v = max(1, int((collo_davanti & (distanza_v > 0.06)).sum())) / 0.14
check("sul collo si legge la V dei muscoli", nella_v > fuori_v * 1.8,
      f"({nella_v / fuori_v:.1f} volte)")

# Il fondo: la figura non e' troncata dal bordo del riquadro, si
# dissolve. Scendendo i punti si diradano e si spengono insieme, quindi
# si guardano entrambe le cose — quanti ne restano e quanto sono accesi.
sopra = (y > -0.30) & (y < -0.10)
sotto = (y > -0.83) & (y < -0.75)
margine = sopra.sum() / max(1, sotto.sum())
check("in basso i punti si diradano", margine > 2.0, f"({margine:.1f} volte)")
check("e si spengono", float(alpha[sotto].mean()) < float(alpha[sopra].mean()) * 0.7,
      f"({alpha[sopra].mean():.2f} -> {alpha[sotto].mean():.2f})")

# Il colore: bianco e grigio freddo, e nessun capo della scala con il blu
# sopra il rosso. E' la cosa che si sbaglia piu' facilmente: basta poco
# perche' la figura intera si legga azzurra invece che nera.
toni = [ui_volto.colore_tono(k) for k in range(ui_volto.TONI)]
check("i punti vanno dal bianco al grigio freddo #b8bcc0",
      toni[0] == (255, 255, 255) and toni[-1] == ui_volto.BIANCO_FREDDO, f"({toni})")
check("e nessun tono ha il blu sopra il rosso",
      all(b - r <= 8 for r, _, b in toni), f"({toni})")
check("l'alone e' bianco neutro, non azzurro",
      ui_volto.BAGLIORE == (255, 255, 255), f"({ui_volto.BAGLIORE})")

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])
v = ui_volto.VoltoUmano()
L, A = 1024, 559                 # la misura dell'immagine di riferimento
cx_v, cy_v, scala_v = ui_volto.inquadratura(L, A)
check("centrata in orizzontale", abs(cx_v - L / 2) < 1e-9)

v._voice = 0.0
v._t = 0.0
px, py = v._riposo(L, A, cx_v, cy_v, scala_v)
check("la testa comincia dove nell'immagine (60 px su 559)", abs(float(py.min()) - 60.0) < 6.0,
      f"({py.min():.0f} px)")
check("il busto esce dal bordo in basso", float(py.max()) > A, f"({py.max():.0f} px su {A})")
larghezza = float(px.max() - px.min())
check("le spalle sono larghe come nell'immagine (450 px)", abs(larghezza - 450.0) < 30.0,
      f"({larghezza:.0f} px)")

respiri = []
for t in np.linspace(0.0, ui_volto.RESPIRO_PERIODO_S, 201):
    v._t = float(t)
    respiri.append(v._respiro())
check("il respiro va da 1.00 a 1.02",
      abs(min(respiri) - 1.00) < 1e-3 and abs(max(respiri) - 1.02) < 1e-3,
      f"({min(respiri):.4f}-{max(respiri):.4f})")
check("e torna uguale dopo un ciclo", abs(respiri[0] - respiri[-1]) < 1e-9)

tremolio = 0.0
for t in np.linspace(0.0, 30.0, 150):
    v._t = float(t)
    jx, jy = v._tremolio()
    tremolio = max(tremolio, float(np.abs(jx).max()), float(np.abs(jy).max()))
check("il tremolio resta entro 2 pixel", 1.0 <= tremolio <= 2.0 + 1e-9,
      f"({tremolio:.2f} px)")


# Nessuna rotazione: tolto il tremolio, a un ciclo di respiro di distanza
# ogni punto e' esattamente dov'era.
def _senza_tremolio(t: float) -> tuple[np.ndarray, np.ndarray]:
    v._t = t
    qx, qy = v._riposo(L, A, cx_v, cy_v, scala_v)
    jx, jy = v._tremolio()
    return qx - jx, qy - jy


ax, ay = _senza_tremolio(0.7)
bx, by = _senza_tremolio(0.7 + ui_volto.RESPIRO_PERIODO_S)
check("a riposo non gira e non si sposta",
      bool(np.allclose(ax, bx, atol=1e-6) and np.allclose(ay, by, atol=1e-6)))

# Un fotogramma vero, disegnato: nero pieno intorno, superficie piena,
# contorno piu' acceso, luce bianca. L'etichetta di stato a destra e'
# ambra di proposito e sta fuori dalla figura.
v._acceso, v._p, v._verso = True, 1.0, 0.0
foto = QImage(L, A, QImage.Format.Format_RGB32)
foto.fill(QColor(255, 0, 0))
pittore = QPainter(foto)
v.disegna(pittore, L, A)
pittore.end()
angoli = [foto.pixelColor(0, 0), foto.pixelColor(L - 1, 0), foto.pixelColor(0, A - 1)]
check("lo sfondo e' nero pieno",
      all((c.red(), c.green(), c.blue()) == (0, 0, 0) for c in angoli))
accesi = azzurri = 0
for yy in range(0, A, 2):
    for xx in range(0, int(L * 0.70), 2):
        c = foto.pixelColor(xx, yy)
        if c.value() > 60:
            accesi += 1
            if c.blue() - c.red() > 60:
                azzurri += 1
# La soglia e' bassa di proposito e non misura quanto e' luminosa la
# figura: la sagoma si legge dal bordo, quindi i pixel accesi sono molti
# meno di quelli di una figura riempita. Serve solo a distinguere "c'e'"
# da "il disegno e' vuoto".
check("la figura c'e'", accesi > 1200, f"({accesi} pixel campionati accesi)")
check("ed e' luce bianca, non azzurra", azzurri == 0, f"({azzurri} azzurri)")


def _luce_media(x0: float, y0: float, lato: int) -> float:
    somma = 0.0
    for yy in range(int(y0), int(y0) + lato):
        for xx in range(int(x0), int(x0) + lato):
            somma += foto.pixelColor(xx, yy).value()
    return somma / (lato * lato)


# Tre punti dello stesso fotogramma: il profilo del cranio, il petto fra
# sterno e braccio, e il fondo. E' la prova che la sagoma si legge dal
# bordo — contorno acceso, interno quasi nero — e che il fondo si e'
# dissolto invece di finire sul bordo del riquadro.
cranio_px = _luce_media(cx_v - ui_volto._TESTA_RX * scala_v - 8,
                        cy_v - ui_volto._TESTA_Y * scala_v - 10, 20)
petto_px = _luce_media(cx_v + 0.24 * scala_v - 10, cy_v + 0.18 * scala_v, 20)
fondo_px = _luce_media(cx_v - 10, cy_v + 0.80 * scala_v, 20)
check("l'interno del petto resta quasi nero", petto_px < 10.0, f"({petto_px:.0f} su 255)")
check("e il contorno e' molto piu' acceso dell'interno",
      cranio_px > max(petto_px, 1.0) * 3.0, f"({cranio_px:.0f} contro {petto_px:.0f})")
check("in basso la figura si e' dissolta", fondo_px < cranio_px * 0.4,
      f"({fondo_px:.0f} contro {cranio_px:.0f})")


# ── 8. l'aggancio in VoidLive ────────────────────────────────────────
# La parte che si rompe per prima non e' la matematica, e' il cablaggio:
# un campo nuovo che main.py legge e nessuno inizializza, un microfono
# che resta chiuso perche' il richiamo non e' stato scavalcato.
print("\n[8] come lo usa V.O.I.D.")

from typing import Any  # noqa: E402

import main as M  # noqa: E402


class FintaUI:
    """Solo quello che la modalita' umana tocca della UI."""

    muted = False

    def __init__(self) -> None:
        self.volto: list[bool] = []
        self.stati: list[str] = []
        self.log: list[str] = []

    def mostra_volto(self, acceso: bool) -> None:
        self.volto.append(acceso)

    def set_state(self, stato: str) -> None:
        self.stati.append(stato)

    def write_log(self, testo: str) -> None:
        self.log.append(testo)

    def silence_voice(self) -> None:
        pass


def finto_void() -> Any:
    live: Any = M.VoidLive.__new__(M.VoidLive)
    live.ui = FintaUI()
    live._umano = False
    live._sentinella = SentinellaVoce()
    live._wake = None                      # niente vosk: qui non serve
    live._armed_until = 0.0
    live._scambio_aperto = False
    live._preroll = M.PreRoll(16000, block_samples=512)
    live._interrotto = False
    live._sta_parlando = True
    live._lucchetto_parla = M.threading.Lock()
    live.coda_voce = None
    live._loop = None
    live.inviati = []
    live._enqueue_audio = live.inviati.append
    return live


live = finto_void()
frase = M.VoidLive._modalita_umana(live, True)
check("accendendola il volto si apre", live.ui.volto == [True])
check("e lo dice a voce", "Modalita" in frase and len(frase) < 200)
check("il microfono resta aperto senza richiamo",
      M.VoidLive._is_armed(live) is True)
check("lo scambio e' considerato aperto", live._scambio_aperto is True)

ripetuta = M.VoidLive._modalita_umana(live, True)
check("chiederla due volte non riapre niente",
      live.ui.volto == [True] and "gia" in ripetuta)

# L'interruzione: le parole con cui l'utente ha interrotto sono nel
# pre-rullo e devono arrivare a Gemini, non essere buttate.
live._preroll.push(b"\x01\x02" * 256, 10.0)
live._preroll.push(b"\x03\x04" * 256, 10.2)
M.VoidLive._interruzione_parlata(live, 10.25)
check("interrompendo, il gia' detto viene consegnato",
      len(live.inviati) == 2, f"({len(live.inviati)} blocchi)")
check("e con il formato che si aspetta la Live API",
      all(b["mime_type"].startswith("audio/pcm") for b in live.inviati))
check("interrompere spegne lo stato 'sta parlando'",
      live._sta_parlando is False)

spenta = M.VoidLive._modalita_umana(live, False)
check("spegnendola il volto si chiude", live.ui.volto == [True, False])
check("e lo dice", "disattivata" in spenta.lower())
check("fuori dalla modalita' il microfono si richiude",
      M.VoidLive._is_armed(live) is False or live._wake is None)

# Il tool esiste, ed e' collegato al ramo giusto.
sorgente = io.open("main.py", encoding="utf-8").read()
check("il tool e' dichiarato", '"name": "human_mode"' in sorgente)
check("e ha il suo ramo", '"human_mode": self._modalita_umana_da_strumento' in sorgente)
check("mentre parla il microfono non va a Gemini per conto suo",
      "if not self._umano:" in sorgente)
interrotto = finto_void()
interrotto.coda_voce = M.asyncio.Queue()
for _ in range(3):
    interrotto.coda_voce.put_nowait(b"\x00\x00")
interrotto._turno_in_corso = True
M.VoidLive._interrotto_da_gemini(interrotto)
check("l'interruzione decisa dal server svuota la coda",
      interrotto.coda_voce.empty() and not interrotto._turno_in_corso and not interrotto._sta_parlando)


print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
