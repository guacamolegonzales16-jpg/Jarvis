"""
test_allarmi_sistema.py
-----------------------
Le parti di actions/system_monitor.py che non leggono i sensori veri:
gli avvisi in sottofondo (AllarmiSistema), la GPU (NVIDIA e poi AMD), lo
strumento system_status e la diagnostica. Misure, driver e orologio sono
finti; i sensori veri li prova test_sysmon.py.

Uso:
    python test_allarmi_sistema.py
"""

from __future__ import annotations

import sys
import types
from typing import Any

import actions.system_monitor as SM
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


uso_vero, gradi_vero = SM.uso_gpu, SM.gradi_gpu
misure: dict[str, Any] = {"cpu": 10.0, "ram": 40.0, "gradi": 50.0, "gpu": 20.0}
orologio = [1000.0]
SM.cpu_adesso = lambda: misure["cpu"]  # type: ignore[assignment]
SM.psutil = types.SimpleNamespace(  # type: ignore[assignment]
    virtual_memory=lambda: types.SimpleNamespace(percent=misure["ram"], used=6 * 1024 ** 3, total=16 * 1024 ** 3),
    boot_time=lambda: 1000.0, pids=lambda: list(range(321)))
SM._get_cpu_temp = lambda: misure["gradi"]  # type: ignore[assignment]
SM.uso_gpu = lambda: misure["gpu"]  # type: ignore[assignment]
SM.time = types.SimpleNamespace(monotonic=lambda: orologio[0], time=lambda: 1000.0 + 2 * 3600 + 5 * 60 + 59)  # type: ignore[assignment]

print("--- 1. gli avvisi ---")
a = SM.AllarmiSistema()
check("tutto normale: niente", a.controlla() is None)
misure["cpu"] = 97.0
check("CPU alta una volta: ancora niente", a.controlla() is None)
check("due volte: niente", a.controlla() is None)
r = a.controlla()
check("tre volte di fila: avvisa", r is not None and r.startswith("[ALLARME] ") and "97%" in r, str(r))
misure["cpu"] = 99.0
for _ in range(3):
    r = a.controlla()
check("e poi tace per cinque minuti", r is None, str(r))
orologio[0] += SM.PAUSA_FRA_AVVISI_S + 1
risposte = [a.controlla() for _ in range(3)]
check("passati cinque minuti, di nuovo dopo tre letture di fila", risposte[:2] == [None, None]
      and risposte[2] is not None and "99%" in risposte[2], str(risposte))
misure["cpu"] = 10.0
b = SM.AllarmiSistema()
misure["cpu"] = 97.0
b.controlla()
b.controlla()
misure["cpu"] = 10.0
b.controlla()
misure["cpu"] = 97.0
check("un calo in mezzo azzera la fila", b.controlla() is None and b.controlla() is None)
misure["cpu"] = 10.0

misure["ram"] = 95.0
c = SM.AllarmiSistema()
r = c.controlla()
check("RAM piena: subito", r is not None and "RAM" in r and "95%" in r, str(r))
check("e poi tace", c.controlla() is None)
misure["gradi"] = 92.0
r = c.controlla()
check("ma la temperatura ha la sua pausa", r is not None and "92 gradi" in r and "RAM" not in r, str(r))
misure.update(ram=40.0, gradi=None)
d = SM.AllarmiSistema()
check("temperatura che non si legge: niente avviso, niente errore", d.controlla() is None)
misure["gradi"] = 84.0
check("sotto la soglia: niente", d.controlla() is None)
misure.update(gradi=50.0, gpu=None)
check("GPU che non si legge: niente", d.controlla() is None)
misure["gpu"] = 99.0
r = d.controlla()
check("GPU al limite", r is not None and "GPU" in r and "99%" in r, str(r))
misure["gpu"] = 20.0
e = SM.AllarmiSistema({"ram": 50.0})
misure["ram"] = 60.0
check("soglie su misura", (e.controlla() or "").count("RAM") == 1)
misure["ram"] = 95.0
misure["gradi"] = 95.0
f = SM.AllarmiSistema()
r = f.controlla() or ""
check("due avvisi insieme, un messaggio solo", r.count("[ALLARME]") == 1 and "RAM" in r and "95 gradi" in r, r)
misure.update(ram=40.0, gradi=50.0)
vera_cpu = SM.cpu_adesso


def cpu_rotta() -> float:
    raise RuntimeError("psutil")


SM.cpu_adesso = cpu_rotta  # type: ignore[assignment]
check("misure che non si leggono: niente, senza eccezioni", SM.AllarmiSistema().controlla() is None)
SM.cpu_adesso = vera_cpu

print("--- 2. la GPU ---")

class NvidiaFinta:
    def __init__(self, uso: float | None, gradi: float | None) -> None:
        self._uso, self._gradi = uso, gradi

    def uso(self) -> float | None:
        return self._uso

    def gradi(self) -> float | None:
        return self._gradi


SM._adl_recenti = lambda: (33.0, 61.0)  # type: ignore[assignment]
SM._nvidia = NvidiaFinta(70.0, 55.0)  # type: ignore[assignment]
check("NVIDIA prima", uso_vero() == 70.0 and gradi_vero() == 55.0)
SM._nvidia = NvidiaFinta(None, None)  # type: ignore[assignment]
check("senza NVIDIA, AMD", uso_vero() == 33.0 and gradi_vero() == 61.0)
SM._adl_recenti = lambda: (None, None)  # type: ignore[assignment]
check("senza nessuna delle due: None", uso_vero() is None and gradi_vero() is None)


class ModuloFinto:
    """pynvml finto."""

    def __init__(self) -> None:
        self.avviato = False

    def nvmlInit(self) -> None:  # noqa: N802
        self.avviato = True

    def nvmlDeviceGetHandleByIndex(self, i: int) -> str:  # noqa: N802
        return f"scheda{i}"

    def nvmlDeviceGetUtilizationRates(self, scheda: str) -> Any:  # noqa: N802
        return types.SimpleNamespace(gpu=42, memory=10)

    def nvmlDeviceGetTemperature(self, scheda: str, sensore: int) -> int:  # noqa: N802
        return 67 if scheda == "scheda0" and sensore == 0 else -1


finto = ModuloFinto()
sys.modules["pynvml"] = finto  # type: ignore[assignment]
try:
    n = SM._Nvidia()
    check("con pynvml: la prima scheda", finto.avviato and n.scheda == "scheda0")
    check("uso e gradi da pynvml", n.uso() == 42.0 and n.gradi() == 67.0)
    finto.nvmlDeviceGetUtilizationRates = lambda s: (_ for _ in ()).throw(RuntimeError("driver"))  # type: ignore[method-assign]
    check("un driver che smette di rispondere: None", n.uso() is None)
finally:
    del sys.modules["pynvml"]
vuota = SM._Nvidia.__new__(SM._Nvidia)
vuota.modulo = vuota.dll = vuota.scheda = None
check("senza driver: None, senza errori", vuota.uso() is None and vuota.gradi() is None)

print("--- 3. system_status e diagnostica ---")
SM.uso_gpu = lambda: None  # type: ignore[assignment]
SM.gradi_gpu = lambda: None  # type: ignore[assignment]
s = SM.get_system_status()
check("le chiavi di sempre", set(s) == {"cpu_percent", "ram_percent", "gpu_percent", "cpu_temp_c", "gpu_temp_c",
                                       "ram_used_gb", "ram_total_gb", "uptime", "process_count"}, str(sorted(s)))
check("acceso da", s["uptime"] == "2h 5m", s["uptime"])
check("RAM in GB e processi", s["ram_used_gb"] == 6.0 and s["ram_total_gb"] == 16.0 and s["process_count"] == 321)
check("quello che non si sa resta None", s["gpu_percent"] is None and s["gpu_temp_c"] is None)
SM.uso_gpu = lambda: 12.345  # type: ignore[assignment]
check("la GPU arrotondata", SM.get_metrics_snapshot()["gpu_percent"] == 12.3)
d = SM.get_detailed_diagnostics()
check("diagnostica con la temperatura", "Temperatura CPU: 50.0°C" in d and "Carico CPU: 10.0%" in d
      and "Utilizzo RAM: 40.0%" in d, d)
misure["gradi"] = None
SM.sorgente_temperatura = lambda: "nessun sensore"  # type: ignore[assignment]
d = SM.get_detailed_diagnostics()
check("senza temperatura lo dice, col perche'", "Temperatura CPU: non disponibile (nessun sensore)" in d, d)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
