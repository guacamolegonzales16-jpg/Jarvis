"""
test_sysmon.py
---------------
Verifica il pannello SYS MONITOR e i sensori che lo alimentano.

Il punto di tutta questa parte è uno solo: **una misura che non c'è deve
vedersi come assente**. Prima la temperatura della CPU, quando il sensore
non rispondeva, veniva calcolata come 38 + carico × 0.3 — un numero che
sembrava una temperatura e si muoveva come una temperatura, senza esserlo.
Qui si controlla che quel ripiego non torni, in nessuna forma.

Uso:
    python test_sysmon.py
"""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import actions.system_monitor as SM
import ui as U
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


_app = QApplication.instance() or QApplication([])


# ── 1. niente numeri inventati ───────────────────────────────────────────

print("--- 1. il ripiego finto non deve tornare ---")
sorgente = Path("actions/system_monitor.py").read_text(encoding="utf-8")
corpo = sorgente.split('"""', 2)[2]

check("la formula finta non c'è più", "38.0 + (carico * 0.3)" not in corpo)
check("nessun 42 di riserva", "return 42.0" not in corpo)
# La prova sopra guardava una formula sola, scritta com'era in
# `_get_cpu_temp`. La stessa bugia era rimasta in
# `get_detailed_diagnostics` con un altro numero (37.0) e un altro nome di
# variabile, ed e' passata indisturbata: qui si cerca la FORMA, non il
# testo esatto.
# I commenti no: raccontano la formula tolta, ed e' giusto che la nominino.
codice = "\n".join(r for r in corpo.splitlines() if not r.lstrip().startswith("#"))
check("nessuna temperatura stimata dal carico, comunque scritta",
      re.search(r"3[0-9]\.0\s*\+\s*\(?\s*\w+\s*\*\s*0\.3", codice) is None)
check("quando manca, la diagnostica lo dice",
      "non disponibile" in corpo and "DATI DI SISTEMA REALI" in corpo)
# Il tetto di 180 s messo in main.py copre `subprocess.run` e
# `check_output`, non `Popen`: un `Popen(...).communicate()` senza timeout
# qui dentro terrebbe fermo un thread del pool degli strumenti per sempre.
check("nessun comando senza tetto di tempo",
      "Popen" not in codice and ".communicate(" not in codice)
check("i comandi di sistema passano da _powershell",
      "subprocess.run(" in codice and "timeout=secondi" in codice)
check("la temperatura può essere None",
      "def _get_cpu_temp() -> float | None:" in corpo)
check("anche quella della GPU",
      "def gradi_gpu() -> float | None:" in corpo)
check("la GPU si legge dalla stessa handle NVML",
      "nvmlDeviceGetTemperature" in corpo
      and "nvmlDeviceGetHandleByIndex" in corpo)

print("--- 2. i sensori su questo computer ---")
temp_cpu = SM._get_cpu_temp()
temp_gpu = SM.gradi_gpu()
check("la temperatura CPU è un numero o None",
      temp_cpu is None or isinstance(temp_cpu, float), repr(temp_cpu))
check("la temperatura GPU è un numero o None",
      temp_gpu is None or isinstance(temp_gpu, float), repr(temp_gpu))
for nome, valore in (("CPU", temp_cpu), ("GPU", temp_gpu)):
    if valore is not None:
        check(f"la temperatura {nome} è plausibile", 5.0 < valore < 120.0,
              f"({valore}°)")

print("--- 3. lo scatto per il pannello ---")
SM.get_metrics_snapshot()                     # la prima misura la CPU a vuoto
t0 = time.time()
misure = SM.get_metrics_snapshot()
durata = time.time() - t0
check("ha tutte e cinque le misure",
      set(misure) == {"cpu_percent", "ram_percent", "gpu_percent",
                      "cpu_temp_c", "gpu_temp_c"}, str(sorted(misure)))
check("non fa aspettare il pannello", durata < 0.30, f"({durata * 1000:.0f} ms)")
check("le percentuali stanno fra 0 e 100",
      all(0 <= misure[k] <= 100 for k in ("cpu_percent", "ram_percent")))
check("la RAM è un numero vero", misure["ram_percent"] > 0)
check("quello che non si sa vale None",
      all(misure[k] is None or isinstance(misure[k], float)
          for k in ("gpu_percent", "cpu_temp_c", "gpu_temp_c")))

print("--- 4. gli allarmi reggono il sensore assente ---")
mon = SM.AllarmiSistema()
vero = SM._get_cpu_temp
SM._get_cpu_temp = lambda: None               # type: ignore[assignment]
try:
    esito = mon.controlla()
    partito = True
except Exception as e:
    esito, partito = str(e), False
check("con la temperatura assente non esplode", partito, str(esito)[:60])

SM._get_cpu_temp = lambda: 60.0               # type: ignore[assignment]
mon2 = SM.AllarmiSistema()
check("a 60 gradi non allarma nessuno",
      "gradi" not in (mon2.controlla() or ""))
SM._get_cpu_temp = lambda: 95.0               # type: ignore[assignment]
mon3 = SM.AllarmiSistema()
check("a 95 gradi avvisa", "95 gradi" in (mon3.controlla() or ""))
SM._get_cpu_temp = vero                       # type: ignore[assignment]

check("il tool riporta anche la temperatura della GPU",
      "gpu_temp_c" in SM.get_system_status())


# ── 5. la barra ──────────────────────────────────────────────────────────

print("--- 5. una misura assente si vede assente ---")
barra = U.MetricBar("CPU")
check("nasce senza sapere niente", barra._noto is False)
check("e lo dice", barra._testo == "N/A")

barra.set_value(None)
check("None resta N/A", barra._testo == "N/A" and barra._noto is False)
check("e la barra resta vuota", barra._bersaglio == 0.0)

barra.set_value(64.0)
check("il numero resta nudo: l'unita' sta nell'etichetta",
      barra._testo == "64", barra._testo)
check("ed è noto", barra._noto is True)

barra.set_value(150.0)
check("sopra il fondo scala si ferma a 100", barra._bersaglio == 100.0)
barra.set_value(-20.0)
check("sotto lo zero si ferma a zero", barra._bersaglio == 0.0)
barra.set_value(41.0, "41 gradi")
check("il testo si può imporre", barra._testo == "41 gradi")

print("--- 6. la barra insegue, non salta ---")
b = U.MetricBar("GPU")
b.set_value(0.0)
for _ in range(80):
    b._avanza()
b.set_value(90.0)
check("subito dopo non è già arrivata", b._mostrato < 20.0,
      f"({b._mostrato:.1f})")
b._avanza()
primo = b._mostrato
check("al primo passo si è mossa", 0.0 < primo < 90.0, f"({primo:.1f})")
b._avanza()
check("al secondo si è mossa ancora", b._mostrato > primo, f"({b._mostrato:.1f})")
check("l'animazione è in corso", b._timer.isActive())

for _ in range(200):
    b._avanza()
check("alla fine ci arriva", abs(b._mostrato - 90.0) < 0.2, f"({b._mostrato:.2f})")
check("e si ferma da sola", not b._timer.isActive())

b.set_value(None)
for _ in range(200):
    b._avanza()
check("N/A riporta la barra a zero", b._mostrato == 0.0)


# ── 7. il pannello ───────────────────────────────────────────────────────

print("--- 7. cinque barre, e niente NET ---")
win = U.MainWindow()
win.resize(1180, 800)
barre = [win._bar_cpu, win._bar_gpu, win._bar_cpu_temp,
         win._bar_gpu_temp, win._bar_ram]
check("sono cinque", len(barre) == 5)
etichette = [b.etichetta for b in barre]
check("nell'ordine giusto",
      etichette == ["CPU %", "GPU %", "CPU °C", "GPU °C", "RAM %"],
      str(etichette))
check("ogni etichetta porta la sua unità",
      all("%" in e or "°C" in e for e in etichette))
check("NET non c'è più", "NET" not in etichette)
sorgente_ui = Path("ui.py").read_text(encoding="utf-8")
check("nemmeno nel codice", 'MetricBar("NET"' not in sorgente_ui)

print("--- 8. niente bordi, niente colori ---")
sorgente_ui = Path("ui.py").read_text(encoding="utf-8")
# La classe intera, non i primi caratteri: paintEvent sta in fondo.
classe = sorgente_ui.split("class MetricBar", 1)[1].split("\nclass ", 1)[0]
# E la DEFINIZIONE del pannello, non la riga che lo costruisce.
pannello = sorgente_ui.split("def _build_left_panel", 1)[1].split(
    "def set_metrics", 1)[0]

check("la barra non disegna contorni", "NoPen" in classe)
check("il riempimento è bianco", "C.white(" in classe)
check("non ci sono colori inventati",
      "QColor(255, 0" not in classe and "#ff" not in classe.lower())
check("il pannello non ha né sfondo né cornice",
      "border" not in pannello and "background" not in pannello)
check("nemmeno un foglio di stile sulle barre",
      "setStyleSheet" not in classe)

print("--- 9. le misure arrivano alle barre giuste ---")
win.set_metrics({"cpu_percent": 31.0, "gpu_percent": 82.0, "ram_percent": 55.0,
                 "cpu_temp_c": 65.0, "gpu_temp_c": 44.0})
check("CPU", win._bar_cpu._bersaglio == 31.0 and win._bar_cpu._testo == "31")
check("GPU", win._bar_gpu._bersaglio == 82.0)
check("RAM", win._bar_ram._bersaglio == 55.0 and win._bar_ram._testo == "55")
check("temperatura CPU", win._bar_cpu_temp._testo == "65")
check("temperatura GPU", win._bar_gpu_temp._testo == "44")
check("i gradi riempiono in proporzione",
      win._bar_cpu_temp._bersaglio > win._bar_gpu_temp._bersaglio,
      f"({win._bar_cpu_temp._bersaglio:.0f} vs {win._bar_gpu_temp._bersaglio:.0f})")

win.set_metrics({"cpu_percent": 12.0})
check("le misure che mancano diventano N/A",
      all(b._testo == "N/A" for b in (win._bar_gpu, win._bar_ram,
                                      win._bar_cpu_temp, win._bar_gpu_temp)))
check("e quella presente no", win._bar_cpu._testo == "12")

win.set_metrics({})
check("uno scatto vuoto non fa danni",
      all(b._testo == "N/A" for b in barre))

print("--- 10. il pannello è agganciato a V.O.I.D. ---")
sorgente_main = Path("main.py").read_text(encoding="utf-8")
compatto = " ".join(sorgente_main.split())
check("main sa leggere le misure", "get_metrics_snapshot" in compatto)
check("c'è l'attività che le manda", "_run_metrics_panel" in compatto)
import main as _M  # noqa: E402

_v_lavori = _M.VoidLive.__new__(_M.VoidLive)
_v_lavori._salutato = True
_lavori = _M.VoidLive._lavori_della_connessione(_v_lavori, None)
_nomi_lavori = [c.cr_code.co_name for c in _lavori]
for _c in _lavori:
    _c.close()
check("e viene avviata a ogni connessione", "_run_metrics_panel" in _nomi_lavori, str(_nomi_lavori))
check("la lettura non blocca il loop",
      "await asyncio.to_thread(get_metrics_snapshot)" in compatto)
check("il passaggio alla UI è thread-safe",
      "_metrics_sig" in sorgente_ui and "def set_metrics" in sorgente_ui)

print("--- 11. NVIDIA e AMD, tutte e due ---")
check("la strada NVIDIA c'è", "pynvml" in corpo and "nvml.dll" in corpo)
check("la strada AMD c'è", "atiadlxx.dll" in corpo)
check("l'utilizzo prova NVIDIA e poi AMD",
      "_adl_recenti()" in corpo.split("def uso_gpu", 1)[1][:900])
check("la temperatura prova NVIDIA e poi AMD",
      "_adl_recenti()" in corpo.split("def gradi_gpu", 1)[1][:900])
check("legge i sensori giusti del registro AMD",
      "_ADL_TEMPERATURE_EDGE = 8" in corpo and "_ADL_ACTIVITY_GFX = 19" in corpo)
check("apre il driver una volta sola", "_adl_ok is not None" in corpo)
check("se non c'è nessuna delle due, resta None",
      "return gradi" in corpo)

uso, gradi = SM._adl_sensori()
if uso is None and gradi is None:
    print("  --   nessuna Radeon su questo computer (o driver non disponibile)")
else:
    check("l'utilizzo della Radeon è una percentuale",
          uso is not None and 0 <= uso <= 100, str(uso))
    check("la temperatura della Radeon è plausibile",
          gradi is not None and 5 < gradi < 120, str(gradi))

print("--- 12. tutto cresce insieme ---")
b = U.MetricBar("CPU %")
alta_1 = b.height()
b.riscala(2.0)
check("la barra raddoppia in altezza", b.height() == alta_1 * 2,
      f"({alta_1} -> {b.height()})")
b.riscala(1.0)
check("e torna com'era", b.height() == alta_1)

grande = U.MainWindow()
grande.show()                      # senza, la disposizione non avviene mai
grande.resize(1180, 820)
_app.processEvents()
k_base = grande._k
piccolo_prompt = grande._prompt.height()
pannello_base = grande._left_panel.height()

grande.resize(2000, 1400)
_app.processEvents()
check("la scala cresce con la finestra", grande._k > k_base,
      f"({k_base:.2f} -> {grande._k:.2f})")
check("il prompt cresce", grande._prompt.height() > piccolo_prompt)
check("il pannello cresce", grande._left_panel.height() > pannello_base)
check("le barre crescono con lui",
      all(b._k == grande._k for b in grande._barre))

grande.resize(600, 420)
_app.processEvents()
check("rimpicciolendo non sparisce", grande._k >= 0.80, f"({grande._k:.2f})")
check("e nemmeno diventa un cartellone",
      U.MainWindow.LARGA_BASE > 0 and grande._k <= 2.20)

print("--- 13. dove sta il pannello ---")
finestra = U.MainWindow()
finestra.show()
finestra.resize(1180, 820)
_app.processEvents()
centrale = finestra.centralWidget()
assert centrale is not None
larga, alta = centrale.width(), centrale.height()
p_geo = finestra._left_panel.geometry()
centro_pannello = p_geo.y() + p_geo.height() / 2
check("è a sinistra", p_geo.x() < larga * 0.15, f"(x={p_geo.x()} su {larga})")
check("è centrato in verticale",
      abs(centro_pannello - alta / 2) < 12,
      f"(centro {centro_pannello:.0f} su {alta / 2:.0f})")
check("sta sotto l'orologio",
      p_geo.y() > finestra._clock.geometry().bottom(), f"(y={p_geo.y()})")
check("non tocca l'anteprima della camera",
      p_geo.bottom() < finestra._cam.geometry().top(),
      f"({p_geo.bottom()} vs {finestra._cam.geometry().top()})")
check("non arriva sotto al prompt",
      p_geo.right() < larga * 0.5)

print("--- 14. la temperatura della CPU, e da dove arriva ---")
# Su Windows la temperatura del processore non e' esposta a nessuno senza
# un driver in kernel: si chiede a un programma che ce l'ha gia'.
check("chiede a LibreHardwareMonitor", "data.json" in corpo)
# Il namespace WMI compare ancora, ma solo in un commento che spiega
# perche' era la strada sbagliata: quello che conta e' che non ci sia
# piu' una query.
check("via server web, non via WMI",
      "127.0.0.1" in corpo and "Get-CimInstance -Namespace root/Libre" not in corpo)
check("l'ACPI resta come ripiego", "MsAcpi_ThermalZoneTemperature" in corpo)
check("e ritenta se il programma viene aperto dopo",
      "_TEMP_RIPROVA_S" in corpo)
check("la porta si puo' cambiare", "lhm_port" in corpo)

# La lettura del numero: il separatore decimale dipende dalla lingua di
# Windows, e "45,3 °C" non e' un float.
check("legge la virgola decimale", SM._gradi_da_testo("45,3 °C") == 45.3)
check("e anche il punto", SM._gradi_da_testo("45.3 °C") == 45.3)
check("e un intero", SM._gradi_da_testo("70 °C") == 70.0)
check("un valore assurdo viene scartato", SM._gradi_da_testo("900 °C") is None)
check("il vuoto non diventa zero", SM._gradi_da_testo(None) is None)
check("nemmeno il testo", SM._gradi_da_testo("boh") is None)

# Il punto piu' delicato: scegliere il sensore GIUSTO. Nell'albero ci
# sono anche la scheda madre, la scheda video e l'SSD — e quest'ultimo
# espone una "Warning Temperature" di 82 gradi che, presa per buona,
# farebbe credere a una CPU che sta per fondere.
FINTO = {
    "Text": "Sensor", "Children": [
        {"Text": "PC", "Children": [
            {"Text": "MSI B550", "Children": [
                {"Text": "Temperatures", "Children": [
                    {"Text": "CPU", "Value": "68,0 °C"},
                    {"Text": "CPU Socket", "Value": "56,5 °C"},
                ]},
            ]},
            {"Text": "AMD Ryzen 5 5600", "Children": [
                {"Text": "Temperatures", "Children": [
                    {"Text": "Core (Tctl/Tdie)", "Value": "62,4 °C"},
                    {"Text": "CCD1 (Tdie)", "Value": "61,0 °C"},
                ]},
            ]},
            {"Text": "AMD Radeon RX 7700 XT", "Children": [
                {"Text": "Temperatures", "Children": [
                    {"Text": "GPU Core", "Value": "46,0 °C"},
                ]},
            ]},
            {"Text": "TEAM TM8FPK001T", "Children": [
                {"Text": "Temperatures", "Children": [
                    {"Text": "Warning Temperature", "Value": "82,0 °C"},
                    {"Text": "Critical Temperature", "Value": "84,0 °C"},
                ]},
            ]},
        ]},
    ],
}

trovate: list = []
SM._raccogli_temperature(FINTO, "", trovate)
# Sette: due sulla scheda madre, due sul processore, una sulla scheda
# video, due sull'SSD.
check("trova tutte le temperature dell'albero", len(trovate) == 7,
      str(len(trovate)))

della_cpu = [(n, g) for perc, n, g in trovate
             if any(i in perc for i in SM._INDIZI_CPU)]
nomi_cpu = sorted(n for n, _ in della_cpu)
check("riconosce solo quelle del processore",
      nomi_cpu == ["CCD1 (Tdie)", "Core (Tctl/Tdie)"], str(nomi_cpu))
check("NON prende la scheda video",
      all("GPU" not in n for n, _ in della_cpu))
check("NON prende l'allarme dell'SSD",
      all("Warning" not in n and "Critical" not in n for n, _ in della_cpu))
check("NON prende il sensore della scheda madre",
      all(n not in ("CPU", "CPU Socket") for n, _ in della_cpu))

# E fra quelle del processore sceglie il valore d'insieme, non un core.
per_nome = dict(della_cpu)
scelto = next((n for n in SM._LHM_NOMI_CPU if n in per_nome), None)
check("preferisce il sensore d'insieme", scelto == "Core (Tctl/Tdie)", str(scelto))
check("che per un Ryzen e' quello giusto",
      per_nome[scelto] == 62.4 if scelto else False)

print("--- 15. sul computer vero ---")
vera = SM._temp_da_monitor()
if vera is None:
    print("  --   LibreHardwareMonitor non risponde (server web spento)")
    check("senza monitor la temperatura resta None, non finta",
          SM._get_cpu_temp() is None or isinstance(SM._get_cpu_temp(), float))
else:
    check("la temperatura arriva davvero", 20.0 < vera < 110.0, f"({vera}°)")
    check("e la dichiara come tale",
          SM.sorgente_temperatura() == "LibreHardwareMonitor")
    misure = SM.get_metrics_snapshot()
    check("finisce nello scatto per il pannello",
          misure["cpu_temp_c"] is not None, str(misure["cpu_temp_c"]))

print("--- 16. le letture non sprecano lavoro ---")
# Il modulo NVIDIA veniva cercato su disco a OGNI chiamata: se non c'e',
# ogni lettura pagava un ImportError. Due volte per scatto, cioe' piu'
# della meta' del costo dello scatto intero.
_vera_nvidia, _cercate = SM._Nvidia, []
SM._Nvidia = lambda: _cercate.append(1) or _vera_nvidia()      # type: ignore[assignment,misc]
SM._nvidia = None
for _ in range(3):
    SM.uso_gpu()
    SM.gradi_gpu()
check("il driver NVIDIA si cerca una volta sola", len(_cercate) == 1, f"({len(_cercate)} volte)")
SM._Nvidia = _vera_nvidia                                       # type: ignore[misc]

# I sensori AMD arrivano tutti insieme: chiederli due volte nello stesso
# scatto e' la stessa query fatta due volte.
check("le due letture AMD condividono il risultato",
      "_adl_recenti" in corpo and "_ADL_VALIDA_S" in corpo)

chiamate = []
_vero_adl = SM._adl_sensori
SM._adl_sensori = lambda: chiamate.append(1) or (10.0, 40.0)   # type: ignore[assignment]
SM._adl_ultima = (0.0, (None, None))
SM.get_metrics_snapshot()
check("uno scatto interroga il driver una volta sola", len(chiamate) == 1,
      f"({len(chiamate)} volte)")
SM._adl_sensori = _vero_adl                                    # type: ignore[assignment]
SM._adl_ultima = (0.0, (None, None))

import time as _t  # noqa: E402

SM.get_metrics_snapshot()
_t0 = _t.perf_counter()
for _ in range(20):
    SM.get_metrics_snapshot()
medio = (_t.perf_counter() - _t0) / 20 * 1000
check("uno scatto costa pochissimo", medio < 1.5, f"({medio:.2f} ms, era 3.26)")

print("--- 17. la CPU da un campione condiviso, senza fermarsi ---")
# system_status si fermava 0,2 s a ogni chiamata (interval=0.2), e il
# campione di psutil e' per thread: da un thread nuovo del pool usciva 0.0.
import collections as _col  # noqa: E402
import threading as _th  # noqa: E402

_Tempi = _col.namedtuple("_Tempi", "user system idle")
check("il conto e' quello di psutil: tutto meno il riposo",
      SM._occupata(_Tempi(10, 5, 85), _Tempi(20, 10, 110)) == 37.5)
check("fra due campioni uguali non inventa un carico",
      SM._occupata(_Tempi(1, 1, 1), _Tempi(1, 1, 1)) == 0.0)

SM.get_system_status()                         # sensori e campione, come il pannello
_t.sleep(0.5)                                  # il pannello gira ogni 2 s
_t0 = _t.perf_counter()
SM.get_system_status()
_ms = (_t.perf_counter() - _t0) * 1000
check("system_status con un campione fresco non aspetta", _ms < 50, f"({_ms:.1f} ms, erano 200)")

_t.sleep(SM.CAMPIONE_MIN_S + 0.05)            # abbastanza per un campione nuovo
_campione_prima = SM._campione_cpu
_esiti: list[float] = []
_filo = _th.Thread(target=lambda: _esiti.append(SM.cpu_adesso()))
_filo.start()
_filo.join()
check("un thread nuovo legge dal campione di tutti", bool(_esiti) and SM._campione_cpu is not _campione_prima,
      str(_esiti))
_t0 = _t.perf_counter()
_a, _b = SM.cpu_adesso(), SM.cpu_adesso()
_ms = (_t.perf_counter() - _t0) * 1000
check("due letture di fila non si aspettano", _ms < 20 and _a == _b, f"({_ms:.1f} ms)")

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
