"""
test_tailscale.py
------------------
Tailscale acceso solo col controllo remoto collegato.

Il tasto CONTROLLO REMOTO collega (chiave, QR verso l'indirizzo .ts.net,
Tailscale acceso); lo stesso tasto, che allora dice SCOLLEGA REMOTO, lo
scollega (Tailscale spento). All'avvio vero e alla chiusura di V.O.I.D.
Tailscale si spegne.

NIENTE TAILSCALE VERO: il comando e' sostituito da uno finto che registra
cosa gli si chiede. Un test che accendesse e spegnesse Tailscale davvero
staccherebbe il telefono dell'utente a ogni esecuzione.

Uso:
    python test_tailscale.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from typing import Any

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


import dashboard.tailscale as T  # noqa: E402

SERVE = {"TCP": {"443": {"HTTPS": True}},
         "Web": {"pc.tailnet-esempio.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8000"}}}}}


class TailscaleFinto:
    """Al posto di tailscale.exe: risponde come lui e tiene l'elenco dei comandi."""

    def __init__(self, serve: dict | None = None, rifiuta: str = "") -> None:
        self.comandi: list[str] = []
        self.acceso = True
        self.serve = SERVE if serve is None else serve
        self.rifiuta = rifiuta

    def __call__(self, *argomenti: str) -> subprocess.CompletedProcess[str]:
        comando = " ".join(argomenti)
        self.comandi.append(comando)
        if self.rifiuta and argomenti[0] == self.rifiuta:
            return subprocess.CompletedProcess(list(argomenti), 1, "", "access denied\naltro")
        if argomenti[0] == "up":
            self.acceso = True
        elif argomenti[0] == "down":
            self.acceso = False
        elif comando == "status --json":
            return subprocess.CompletedProcess(list(argomenti), 0, json.dumps(
                {"BackendState": "Running" if self.acceso else "Stopped",
                 "Self": {"DNSName": "pc.tailnet-esempio.ts.net."}}), "")
        elif comando == "serve status --json":
            return subprocess.CompletedProcess(list(argomenti), 0, json.dumps(self.serve), "")
        return subprocess.CompletedProcess(list(argomenti), 0, "", "")


finto = TailscaleFinto()
T._esegui = finto  # type: ignore[assignment]
T.eseguibile = lambda: r"C:\Program Files\Tailscale\tailscale.exe"  # type: ignore[assignment]


# ══════════════════════════════════════════════════════════════════════
print("\nIl modulo")
# ══════════════════════════════════════════════════════════════════════
check("l'indirizzo viene dalla regola di Serve verso la dashboard",
      T.indirizzo(8000) == "https://pc.tailnet-esempio.ts.net", str(T.indirizzo(8000)))
check("senza una regola verso quella porta, niente indirizzo", T.indirizzo(9000) is None)
finto.serve = {}
check("senza Serve configurato, niente indirizzo", T.indirizzo(8000) is None)
finto.serve = {"Web": {"pc.tailnet-esempio.ts.net:8443": {"Handlers": {"/": {"Proxy": "http://localhost:8000"}}}}}
check("una porta diversa da 443 finisce nell'indirizzo",
      T.indirizzo(8000) == "https://pc.tailnet-esempio.ts.net:8443", str(T.indirizzo(8000)))
finto.serve = SERVE
check("acceso / spento dallo stato", T.acceso() is True)
check("spegni: nessun errore", T.spegni() is None and T.acceso() is False)
check("accendi: nessun errore", T.accendi() is None and T.acceso() is True)
check("un rifiuto di Tailscale diventa una frase", "access denied" in (TailscaleFinto(rifiuta="up")
      .__call__("up").stderr) and "rifiutato" in (T._errore(TailscaleFinto(rifiuta="up")("up")) or ""))
check("senza risposta, lo dice", "non risponde" in (T._errore(None) or ""))


# ══════════════════════════════════════════════════════════════════════
print("\nV.O.I.D.: il controllo remoto accende e spegne Tailscale")
# ══════════════════════════════════════════════════════════════════════
from concurrent.futures import ThreadPoolExecutor  # noqa: E402

import main as M  # noqa: E402


class UIFinta:
    def __init__(self) -> None:
        self.log: list[str] = []

    def write_log(self, testo: str) -> None:
        self.log.append(testo)


class DashboardFinta:
    def new_key(self) -> str:
        return "K7P3QX"

    def get_url(self) -> str:
        return "http://192.168.1.50:8000"

    def get_manual_url(self) -> str:
        return "192.168.1.50:8000"


def live_nuovo() -> Any:
    live: Any = M.VoidLive.__new__(M.VoidLive)
    live.ui = UIFinta()
    live._dashboard = DashboardFinta()
    live._tailscale = ThreadPoolExecutor(max_workers=1)
    live._indirizzo_ts = None
    return live


def chiave(live: Any) -> tuple:
    r = M.VoidLive._make_remote_key(live)
    assert r is not None
    return r


def aspetta(live: Any) -> None:
    live._tailscale.submit(lambda: None).result(timeout=10)


finto = TailscaleFinto()
T._esegui = finto  # type: ignore[assignment]
live = live_nuovo()
M.VoidLive.tailscale_all_avvio(live)
aspetta(live)
check("all'avvio vero: legge l'indirizzo e spegne", finto.comandi[-1] == "down" and not finto.acceso,
      str(finto.comandi))
check("e l'indirizzo .ts.net e' pronto per il QR", live._indirizzo_ts == "https://pc.tailnet-esempio.ts.net")
check("senza dire niente nella chat", live.ui.log == [])

risultato = chiave(live)
aspetta(live)
check("il tasto accende Tailscale", finto.comandi[-1] == "up" and finto.acceso, str(finto.comandi[-2:]))
check("e il QR porta all'indirizzo .ts.net, quello dell'app installata",
      risultato == ("https://pc.tailnet-esempio.ts.net", "K7P3QX",
                    "https://pc.tailnet-esempio.ts.net/auto-login?key=K7P3QX", "pc.tailnet-esempio.ts.net"),
      str(risultato))
check("e la chat dice che e' collegato", any("collegato (Tailscale acceso)" in r for r in live.ui.log), str(live.ui.log))

M.VoidLive._scollega_remoto(live)
aspetta(live)
check("scollegare spegne Tailscale", finto.comandi[-1] == "down" and not finto.acceso)
check("e la chat lo dice", any("scollegato (Tailscale spento)" in r for r in live.ui.log))

M.VoidLive._make_remote_key(live)
M.VoidLive._scollega_remoto(live)
M.VoidLive._make_remote_key(live)
aspetta(live)
su_e_giu = [c for c in finto.comandi if c in ("up", "down")]
check("tre clic di fila: i comandi nell'ordine dei clic", su_e_giu[-3:] == ["up", "down", "up"], str(su_e_giu))

M.VoidLive.tailscale_alla_chiusura(live)
check("alla chiusura di V.O.I.D. si spegne", not finto.acceso)

finto = TailscaleFinto(serve={})
T._esegui = finto  # type: ignore[assignment]
live = live_nuovo()
M.VoidLive.tailscale_all_avvio(live)
aspetta(live)
check("senza Serve configurato il QR resta sulla rete di casa",
      chiave(live)[0] == "http://192.168.1.50:8000")
aspetta(live)

finto = TailscaleFinto(rifiuta="up")
T._esegui = finto  # type: ignore[assignment]
live = live_nuovo()
M.VoidLive._make_remote_key(live)
aspetta(live)
check("se Tailscale non si accende, la chat lo dice", any("rifiutato" in r for r in live.ui.log), str(live.ui.log))

vero_eseguibile = T.eseguibile
T.eseguibile = lambda: None  # type: ignore[assignment]
finto = TailscaleFinto()
T._esegui = finto  # type: ignore[assignment]
live = live_nuovo()
M.VoidLive.tailscale_all_avvio(live)
risultato = chiave(live)
aspetta(live)
check("senza Tailscale installato non si tocca niente", finto.comandi == [] and live.ui.log == [])
check("e il controllo remoto resta quello di casa", risultato[0] == "http://192.168.1.50:8000")
T.eseguibile = vero_eseguibile  # type: ignore[assignment]


# ══════════════════════════════════════════════════════════════════════
print("\nIl tasto: un interruttore")
# ══════════════════════════════════════════════════════════════════════
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

# QTest.mouseClick e keyClick sono statici, ma i file di tipi di PyQt6 li
# dichiarano con self: di qui i pyright: ignore sulle chiamate.
app = QApplication.instance() or QApplication(sys.argv)
import ui as U  # noqa: E402

win: Any = U.MainWindow()
chiamate: list[str] = []
win.on_remote_clicked = lambda: (chiamate.append("collega"), (
    "https://pc.tailnet-esempio.ts.net", "K7P3QX",
    "https://pc.tailnet-esempio.ts.net/auto-login?key=K7P3QX", "pc.tailnet-esempio.ts.net"))[1]
win.on_remote_disconnect = lambda: chiamate.append("scollega")
win.show()
win.resize(1180, 820)
app.processEvents()
tasto = win._remote_btn


def entra(testo: str) -> bool:
    larghezza = U.QFontMetrics(tasto.font()).horizontalAdvance(testo)
    return tasto.text() == testo and tasto.width() - larghezza >= 18


esp = win._espansione


def fine_animazione(entro: float = 3.0) -> bool:
    """Il riquadro esce dal tasto (o ci rientra) in meno di mezzo secondo."""
    limite = time.monotonic() + entro
    while esp.isVisible() and time.monotonic() < limite:
        QTest.qWait(10)  # pyright: ignore[reportCallIssue]
    return not esp.isVisible()


check("all'inizio dice CONTROLLO REMOTO", entra("CONTROLLO REMOTO"))
QTest.mouseClick(tasto, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
app.processEvents()
check("il clic collega subito", chiamate == ["collega"] and win._remoto_collegato)
check("e il riquadro esce dal tasto: prima l'animazione, poi il riquadro vero",
      esp.isVisible() and not win._remote_veil.isVisible() and not tasto.isVisible())
t0 = time.monotonic()
check("l'animazione finisce da sola", fine_animazione(), f"({(time.monotonic() - t0) * 1000:.0f} ms)")
check("e resta il QR, col tasto al suo posto", win._remote_veil.isVisible() and tasto.isVisible())
check("il tasto dice SCOLLEGA REMOTO, e ci sta", entra("SCOLLEGA REMOTO"), f"({tasto.text()}, {tasto.width()})")
cw = win.centralWidget()
assert cw is not None
check("sempre nell'angolo", tasto.geometry().right() < cw.width() and tasto.geometry().bottom() < cw.height())
QTest.keyClick(win, Qt.Key.Key_Escape)  # pyright: ignore[reportCallIssue]
app.processEvents()
check("Esc fa rientrare il riquadro nel tasto", esp.isVisible() and not win._remote_veil.isVisible())
check("e alla fine resta solo il tasto, ancora collegato",
      fine_animazione() and not win._remote_veil.isVisible() and tasto.isVisible() and win._remoto_collegato
      and chiamate == ["collega"])
QTest.keyClick(win, Qt.Key.Key_F2)  # pyright: ignore[reportCallIssue]
app.processEvents()
check("F2 riapre il QR senza scollegare", fine_animazione() and win._remote_veil.isVisible()
      and win._remoto_collegato and chiamate == ["collega", "collega"])
QTest.mouseClick(tasto, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
app.processEvents()
check("il clic sul tasto collegato scollega e chiude il riquadro",
      chiamate[-1] == "scollega" and fine_animazione() and not win._remote_veil.isVisible()
      and not win._remoto_collegato and tasto.isVisible())
check("e il tasto torna CONTROLLO REMOTO", entra("CONTROLLO REMOTO"))
check("il fuoco resta al prompt", win.focusWidget() is win._prompt)

# Esc mentre si sta ancora aprendo: torna indietro da dov'e', senza
# aspettare la fine e senza interrompere V.O.I.D..
interrotto: list[bool] = []
win.on_interrupt = lambda: interrotto.append(True)
QTest.mouseClick(tasto, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
QTest.qWait(120)  # pyright: ignore[reportCallIssue]
a_meta = esp._m
QTest.keyClick(win, Qt.Key.Key_Escape)  # pyright: ignore[reportCallIssue]
QTest.qWait(30)  # pyright: ignore[reportCallIssue]
check("Esc a meta' apertura la fa tornare indietro da li'", 0.0 < a_meta < 1.0 and esp._m <= a_meta + 0.05
      and not interrotto, f"(cornice {a_meta:.2f} -> {esp._m:.2f})")
check("e finisce chiusa, col tasto al suo posto", fine_animazione() and not win._remote_veil.isVisible()
      and tasto.isVisible())
QTest.mouseClick(tasto, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
fine_animazione()
chiamate.clear()

win.on_remote_clicked = lambda: None               # dashboard non disponibile
QTest.mouseClick(tasto, Qt.MouseButton.LeftButton)  # pyright: ignore[reportCallIssue]
app.processEvents()
check("senza dashboard non risulta collegato", not win._remoto_collegato and entra("CONTROLLO REMOTO"))


# ══════════════════════════════════════════════════════════════════════
print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
