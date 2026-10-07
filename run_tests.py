"""
run_tests.py
-------------
Lancia tutte le suite di verifica di V.O.I.D. e riassume com'è andata.

    python run_tests.py           tutte
    python run_tests.py wake      solo quelle il cui nome contiene "wake"
    python run_tests.py -v        mostra anche l'uscita di quelle che passano

Le suite si trovano da sole: ogni file test_*.py di questa cartella e di tests/.
Chi passa non stampa nulla, chi fallisce stampa tutto — così un guasto si
vede subito senza dover scorrere quattrocento righe di righe verdi.

Alcune suite sintetizzano voce vera e ci mettono qualche minuto: il tempo
di ognuna viene riportato, così si sa dove se ne va.
"""

from __future__ import annotations

import glob
import subprocess
import sys
import time
from pathlib import Path

from core.console import assicura_utf8

assicura_utf8()


# ── I FILE DELLA PRODUZIONE, CHE UNA PROVA NON DEVE TOCCARE ───────────
#
# La regola sta in CLAUDE.md: un test scrive solo in cartelle usa e getta.
# Scritta la regola, restava il problema di accorgersi quando qualcuno la
# viola, perche' il sintomo non e' un test rosso — e' un test VERDE che
# lascia dati finti dove il programma li rilegge come veri. Due volte gia'
# successo: test_riassunto.py aveva messo 211 righe con durata 0 ms nel
# registro dei modelli, da cui `catena()` decide quale modello provare per
# primo; e test_ottimizzazioni.py ne lasciava due nel registro delle
# chiamate, da cui si decide quali capacita' servono davvero. Nessuna delle
# due si e' vista per giorni.
#
# Quindi qui si guarda, e basta guardare: dimensione e data di modifica di
# ogni file, prima e dopo ogni suite. Chi cambia qualcosa viene nominato.
# Non e' un controllo perfetto (una prova potrebbe scrivere e rimettere
# tutto a posto), ma prende il caso vero, che e' la dimenticanza.
_PRODUZIONE = (
    "abyss_vii_memory.db",              # i fatti che V.O.I.D. ricorda
    "memory/conversazioni.db",          # il diario di cosa e' stato detto
    "memory/registro_tool.db",          # quali strumenti partono e come finiscono
    "config/api_keys.json",             # le impostazioni
    ".env",                             # i segreti
    ".cache/copertine",                 # le copertine dei libri imparate
    "config/libri.json",                # i libri della libreria
    "config/orario.json",               # l'orario delle lezioni
    "memory/studenti",                  # le schede degli studenti delle verifiche simulate
    "logs/conferme.log",                # le conferme chieste davvero all'utente
    ".cache/ripasso.json",              # fin dove V.O.I.D. ha riletto il diario
    ".cache/nomi_spotify.json",         # i nomi di Spotify per il prossimo avvio
    ".cache/voti_visti.json",           # i voti del registro gia' visti, e quelli da dire
    ".cache/vendite_viste.json",        # le vendite su itch.io gia' viste, e quelle da dire
    ".cache/classeviva_accesso.json",   # l'ultimo accesso al registro riuscito e l'ultimo respinto
    ".cache/testo_immagini.db",         # il testo letto dall'OCR nelle immagini dell'utente
    "logs/classeviva.log",              # le risposte del registro agli accessi respinti
)


def _produzione() -> list[str]:
    """_PRODUZIONE piu' la nota della memoria nel vault Obsidian.

    Quella sta fuori dal repo (Documenti/Appunti_Claude, o dove dice
    `obsidian_vault`) ed e' sincronizzata sul server e sul PC di un'altra
    persona: un test che la riscrivesse spedirebbe ricordi finti a tutti.
    """
    nomi: list[str] = list(_PRODUZIONE)
    try:
        from memory.vault_obsidian import CARTELLA_NOTA, cartella_vault, nome_nota
        vault = cartella_vault()
        if vault is not None:
            nomi.append(str(vault / CARTELLA_NOTA / nome_nota()))
    except Exception:
        pass
    # Il collegamento sul desktop (core/collegamento.py): fuori dal repo, ed
    # e' quello con cui l'utente avvia V.O.I.D. — un test che lo rifacesse
    # lo farebbe puntare a quello che vuole lui.
    try:
        from core.collegamento import cartella_desktop, percorso
        nomi.append(str(percorso(cartella_desktop())))
    except Exception:
        pass
    return nomi


# I DATABASE SONO IN WAL, E QUESTO COMPLICA IL CONFRONTO.
# Una riga nuova finisce nel file `-wal`, e il `.db` non cambia ne'
# dimensione ne' data: guardando solo il `.db` il controllo diceva "pulito"
# mentre le righe finte arrivavano (provato il 2026-09-21 rimettendo a posto
# il test colpevole: non se n'e' accorto). Ma guardare anche il `-wal` porta
# il problema opposto: SQLite lo consolida nel `.db` e lo cancella quando
# l'ultima connessione si chiude, anche di chi ha solo LETTO — e cosi' una
# suite si prendeva la colpa di quello che aveva scritto la precedente.
#
# La via d'uscita e' guardare il contenuto in una forma sola: prima di
# ogni impronta si forza il consolidamento (`wal_checkpoint(TRUNCATE)`), e
# dopo quello tutto il contenuto sta nel `.db`. Un consolidamento non cambia
# i dati, quindi due impronte di fila sono identiche; se invece cambiano,
# nel mezzo qualcuno ha scritto.
_BYTE_MASSIMI_IMPRONTA = 64 * 1024 * 1024


def _consolida(p: Path) -> None:
    """Porta il WAL dentro il .db, cosi' il contenuto sta in un posto solo."""
    import sqlite3

    try:
        conn = sqlite3.connect(str(p), timeout=2.0)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
    except Exception:
        pass          # non e' un database, o e' occupato: si guarda com'e'


def _una(p: Path) -> str:
    """L'impronta di un file: il contenuto, o misura e data se e' enorme."""
    import hashlib

    try:
        s = p.stat()
        if s.st_size <= _BYTE_MASSIMI_IMPRONTA:
            return hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        return f"{s.st_size}:{s.st_mtime_ns}"
    except OSError:
        return "?"


def _impronta() -> dict[str, str]:
    """L'impronta di ogni file di produzione che esiste.

    Una cartella si riassume nei suoi file: `.cache/copertine` e' una
    cartella, e quello che conta e' se ci e' comparso o cambiato qualcosa.
    """
    fuori: dict[str, str] = {}
    for nome in _produzione():
        p = Path(nome)
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file():
                    fuori[str(f)] = _una(f)
            continue
        if not p.is_file():
            continue
        if p.suffix == ".db":
            _consolida(p)
        fuori[nome] = _una(p)
    return fuori


def _toccati(prima: dict[str, str], dopo: dict[str, str]) -> list[str]:
    cambiati = [k for k in dopo if prima.get(k) != dopo[k]]
    spariti = [k for k in prima if k not in dopo]
    return sorted(cambiati + [f"{k} (sparito)" for k in spariti])


def suite() -> list[str]:
    # Anche quelle in tests/: stesse regole, lanciate da qui come le altre.
    return sorted(glob.glob("test_*.py")) + sorted(glob.glob("tests/test_*.py"))


def main() -> int:
    argomenti = [a for a in sys.argv[1:] if not a.startswith("-")]
    prolisso = "-v" in sys.argv or "--verbose" in sys.argv

    da_fare = [f for f in suite()
               if not argomenti or any(a.lower() in f.lower() for a in argomenti)]
    if not da_fare:
        print(f"Nessuna suite corrisponde a {argomenti}. Ce ne sono "
              f"{len(suite())}: {', '.join(suite())}")
        return 1

    print(f"\n{len(da_fare)} suite da eseguire\n")
    esiti: list[tuple[str, bool, float, str]] = []

    sporcati: list[tuple[str, list[str]]] = []

    for nome in da_fare:
        print(f"  {nome:<24} ", end="", flush=True)
        prima = _impronta()
        t0 = time.time()
        esito = subprocess.run([sys.executable, nome],
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
        durata = time.time() - t0
        toccati = _toccati(prima, _impronta())
        uscita = (esito.stdout or "") + (esito.stderr or "")
        riepilogo = next(
            (r for r in reversed(uscita.strip().splitlines()) if r.strip()), "")
        passata = esito.returncode == 0
        segno = "ok  " if passata else "FALLITA"
        if toccati:
            segno = "SPORCA" if passata else "FALLITA+SPORCA"
            sporcati.append((nome, toccati))
        print(f"{segno} {durata:5.1f}s  {riepilogo[:44]}")
        esiti.append((nome, passata, durata, uscita))

    fallite = [e for e in esiti if not e[1]]
    for nome, _, _, uscita in fallite:
        print(f"\n{'─' * 70}\n{nome}\n{'─' * 70}\n{uscita.rstrip()}")
    if prolisso:
        for nome, passata, _, uscita in esiti:
            if passata:
                print(f"\n{'─' * 70}\n{nome}\n{'─' * 70}\n{uscita.rstrip()}")

    totale = sum(e[2] for e in esiti)
    print(f"\n{len(esiti) - len(fallite)}/{len(esiti)} suite superate "
          f"in {totale:.0f}s")
    if fallite:
        print("Fallite: " + ", ".join(e[0] for e in fallite))
    if sporcati:
        print("\n⚠️  Hanno scritto in file che il programma usa davvero.")
        print("   Una prova scrive solo in cartelle usa e getta (vedi CLAUDE.md):")
        print("   dati finti in questi file V.O.I.D. li rilegge come veri.")
        for nome, quali in sporcati:
            print(f"   {nome}: {', '.join(quali)}")
    # Sporcare la produzione fa fallire l'esecuzione anche se tutte le prove
    # sono verdi: e' esattamente il caso che altrimenti non si nota.
    return 1 if (fallite or sporcati) else 0


if __name__ == "__main__":
    sys.exit(main())
