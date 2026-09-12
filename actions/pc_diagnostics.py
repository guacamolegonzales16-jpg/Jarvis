"""
actions/pc_diagnostics.py
--------------------------
Perché il PC è lento, detto in chiaro.

system_status legge i numeri; questo li interpreta. "Il computer va
piano" può voler dire cose molto diverse, e ognuna ha un rimedio suo: la
RAM finita (Windows sposta su disco quello che non ci sta, ed è lì che
tutto comincia a scattare), un programma che si mangia la CPU, il disco
C: quasi pieno, il file di paging usato a fondo. Qui si guarda tutto
insieme, si cercano i colpevoli e si chiude con un verdetto.

LA CPU DI UN PROCESSO
Si misura solo fra due istanti: la prima lettura di psutil vale sempre
zero. Si fa una passata su tutti i processi, si aspetta un secondo, e si
legge la seconda. psutil la dà in percentuale di UN core — un processo
che ne occupa quattro vale 400% — quindi la si divide per il numero di
core, e diventa confrontabile con il carico totale.

PER PROGRAMMA, NON PER PROCESSO
Chrome, Edge, Discord girano come decine di processi piccoli. Contati uno
per uno riempirebbero la classifica di "chrome.exe 0,4%" senza mai dire
che, tutti insieme, pesano due gigabyte. Si sommano per nome, e si dice
quanti sono.
"""

from __future__ import annotations

import time

import psutil

# Oltre queste soglie il verdetto nomina la risorsa come colpevole.
SOGLIA_CPU = 85.0            # carico totale, %
SOGLIA_RAM = 85.0            # memoria occupata, %
SOGLIA_SWAP = 60.0           # file di paging occupato, %
SOGLIA_DISCO = 90.0          # spazio occupato su C:, %
SOGLIA_PROGRAMMA_CPU = 40.0  # un solo programma, % di TUTTA la CPU

QUANTI = 5

# Fra le due letture della CPU serve un intervallo. Non serve
# aspettarlo fermi: le due passate sui processi durano circa un
# secondo ciascuna (misurato: cpu_percent costa 3 ms per processo,
# per trecentoquaranta processi), e sono loro la finestra di
# campionamento. Scorrendoli nello stesso ordine, ognuno ottiene lo
# stesso intervallo. Questa pausa e- solo una garanzia, per il caso
# di una macchina con pochi processi e molto svelta.
_PAUSA_S = 0.3
_DISCO = "C:\\"

# Non sono programmi: "System Idle Process" e' il tempo in cui la CPU non
# fa niente, e in classifica risulterebbe sempre il piu' affamato.
_DA_SALTARE = {0}


def _n(valore: float, cifre: int = 1) -> str:
    """Con la virgola, come si scrive in italiano."""
    return f"{valore:.{cifre}f}".replace(".", ",")


def _gb(byte: float) -> float:
    return byte / 1024 ** 3


def _io_disco() -> tuple[int, int] | None:
    try:
        c = psutil.disk_io_counters()
    except Exception:
        return None
    return (c.read_bytes, c.write_bytes) if c else None


def _misura() -> dict:
    """Tutto quello che serve alla diagnosi, misurato sulla stessa finestra."""
    core = psutil.cpu_count() or 1

    io_prima = _io_disco()
    psutil.cpu_percent(None)
    inizio = time.monotonic()

    # Prima passata: solo far partire il cronometro di ogni processo. Qui
    # non si chiede il nome, che costa e non serve ancora: scorrere la
    # lista a nudo costa 3 ms, chiedere i nomi duecento.
    processi = []
    for p in psutil.process_iter():
        if p.pid in _DA_SALTARE:
            continue
        try:
            p.cpu_percent(None)
            processi.append(p)
        except psutil.Error:
            pass

    time.sleep(_PAUSA_S)

    # Seconda passata: il nome, la CPU consumata nell-intervallo e la
    # memoria, tutti dentro un oneshot, che li prende in una volta sola.
    # Somma per programma: {nome: [cpu %, byte di RAM, quanti processi]}
    programmi: dict[str, list[float]] = {}
    for p in processi:
        try:
            with p.oneshot():
                c = p.cpu_percent(None) / core
                m = p.memory_info().rss
                nome = p.name() or f"pid {p.pid}"
        except psutil.Error:
            continue                        # finito nel frattempo, o protetto
        voce = programmi.setdefault(nome, [0.0, 0.0, 0])
        voce[0] += c
        voce[1] += m
        voce[2] += 1

    cpu = psutil.cpu_percent(None)
    durata = time.monotonic() - inizio
    io_dopo = _io_disco()

    mb_s = None
    if io_prima and io_dopo and durata > 0:
        mb_s = (sum(io_dopo) - sum(io_prima)) / durata / 1024 ** 2

    return {
        "core": core,
        "cpu": cpu,
        "ram": psutil.virtual_memory(),
        "swap": psutil.swap_memory(),
        "disco": psutil.disk_usage(_DISCO),
        "disco_mb_s": mb_s,
        "programmi": programmi,
    }


def _classifica(programmi: dict[str, list[float]], indice: int) -> list[tuple[str, list[float]]]:
    return sorted(programmi.items(), key=lambda kv: kv[1][indice], reverse=True)[:QUANTI]


def _etichetta(nome: str, quanti: float) -> str:
    return f"{nome} (×{int(quanti)})" if quanti > 1 else nome


def _verdetto(m: dict) -> list[str]:
    """Le cause, dalla piu' grave. Vuoto vuol dire: niente di evidente."""
    ram, swap, disco = m["ram"], m["swap"], m["disco"]
    per_cpu = _classifica(m["programmi"], 0)
    per_ram = _classifica(m["programmi"], 1)
    cause: list[str] = []

    if ram.percent >= SOGLIA_RAM:
        nome, v = per_ram[0]
        cause.append(
            f"RAM piena: occupata al {_n(ram.percent, 0)}%, liberi solo "
            f"{_n(_gb(ram.available))} GB. Windows sposta su disco quello che "
            f"non ci sta, ed è la causa più comune di un PC che scatta. "
            f"Il più pesante è {_etichetta(nome, v[2])} con {_n(_gb(v[1]))} GB.")

    if m["cpu"] >= SOGLIA_CPU:
        nome, v = per_cpu[0]
        cause.append(
            f"CPU al limite: {_n(m['cpu'], 0)}% su {m['core']} core. "
            f"La sta usando soprattutto {_etichetta(nome, v[2])} ({_n(v[0], 0)}%).")
    elif per_cpu and per_cpu[0][1][0] >= SOGLIA_PROGRAMMA_CPU:
        # La CPU nel complesso regge, ma un programma da solo ne prende una
        # fetta enorme: e' lui che rende tutto il resto piu' lento.
        nome, v = per_cpu[0]
        cause.append(
            f"{_etichetta(nome, v[2])} da solo usa il {_n(v[0], 0)}% della CPU.")

    if swap.total and swap.percent >= SOGLIA_SWAP:
        cause.append(
            f"File di paging usato a fondo: {_n(swap.percent, 0)}% "
            f"({_n(_gb(swap.used))} GB). La RAM non basta da tempo, non solo adesso.")

    if disco.percent >= SOGLIA_DISCO:
        cause.append(
            f"Disco C: quasi pieno: liberi solo {_n(_gb(disco.free))} GB "
            f"({_n(100 - disco.percent, 0)}%). Con poco spazio Windows fatica ad "
            f"aggiornarsi e a gestire la memoria virtuale.")

    return cause


def _testo(m: dict, cause: list[str]) -> str:
    ram, swap, disco = m["ram"], m["swap"], m["disco"]
    righe = [
        f"CPU:      {_n(m['cpu'], 0)}% ({m['core']} core)",
        f"RAM:      {_n(ram.percent, 0)}% — {_n(_gb(ram.used))} GB su "
        f"{_n(_gb(ram.total))} (liberi {_n(_gb(ram.available))})",
    ]
    if swap.total:
        righe.append(f"Paging:   {_n(swap.percent, 0)}% — {_n(_gb(swap.used))} GB su "
                     f"{_n(_gb(swap.total))}")
    attivita = (f" · attività {_n(m['disco_mb_s'])} MB/s"
                if m["disco_mb_s"] is not None else "")
    righe.append(f"Disco C:  {_n(disco.percent, 0)}% occupato — liberi "
                 f"{_n(_gb(disco.free), 0)} GB{attivita}")

    righe += ["", "Più pesanti per CPU:"]
    for i, (nome, v) in enumerate(_classifica(m["programmi"], 0), 1):
        righe.append(f"  {i}. {_etichetta(nome, v[2])} — {_n(v[0])}%")
    righe += ["", "Più pesanti per RAM:"]
    for i, (nome, v) in enumerate(_classifica(m["programmi"], 1), 1):
        righe.append(f"  {i}. {_etichetta(nome, v[2])} — {_n(_gb(v[1]), 2)} GB")

    righe.append("")
    if cause:
        righe.append("VERDETTO:")
        righe += [f"  • {c}" for c in cause]
    else:
        righe.append(
            "VERDETTO: nessun collo di bottiglia evidente adesso. CPU, RAM e "
            "disco hanno margine. Se il PC era lento poco fa, può essere stato "
            "un picco già passato: richiedimelo mentre rallenta.")
    return "\n".join(righe)


def diagnose_slowdown(parameters=None, response=None, player=None) -> str:
    """Misura, cerca i colpevoli e restituisce la diagnosi in chiaro."""
    print("[diagnosi] misuro CPU, RAM, paging, disco e processi...")
    if player:
        try:
            player.write_log("[diagnosi] PC lento: analisi in corso")
        except Exception:
            pass

    try:
        misure = _misura()
    except Exception as e:
        print(f"[diagnosi] fallita: {type(e).__name__}: {e}")
        return f"Non sono riuscito a fare la diagnosi: {e}"

    cause = _verdetto(misure)
    print(f"[diagnosi] {len(cause)} cause trovate")
    return _testo(misure, cause)
