"""
bench/compiti_tempi.py
-----------------------
Un giro vero dei compiti, senza la voce: dal libro al file, fase per fase.

"Ci mette troppo" si sistema solo sapendo dove va il tempo. Questo fa
quello che fa V.O.I.D. quando gli si chiede "fammi i compiti" — apre il
lettore, cerca il libro, sfoglia, legge, risolve, scrive il Word — ma
senza sessione Live: la consegna si passa a riga di comando, e alla fine
stampa la tabella dei tempi di ogni fase.

⚠️ E' un giro VERO: prende mouse e tastiera per circa un minuto (non
toccarli), apre laZ Ebook (o myBSmart) e consuma qualche richiesta della
quota Gemini. Il file Word NON finisce in Documenti: resta in
bench/risultati/compiti, e non si apre.

Le fotografie della libreria e del lettore restano in
bench/risultati/compiti/schermate: servono a controllare quali libri ci
sono e che il titolo del libro aperto si legga.

Uso:
    .venv\\Scripts\\python.exe bench\\compiti_tempi.py
    .venv\\Scripts\\python.exe bench\\compiti_tempi.py --materia matematica --consegna "pag 1118 n 286, 287"
    .venv\\Scripts\\python.exe bench\\compiti_tempi.py --modello claude_sonnet
    .venv\\Scripts\\python.exe bench\\compiti_tempi.py --giri 2     (il secondo giro riusa il libro aperto)
"""

from __future__ import annotations

import argparse
import time
from typing import Any

from _comune import RISULTATI, salva

from core.console import assicura_utf8


def main() -> int:
    assicura_utf8()
    parser = argparse.ArgumentParser()
    parser.add_argument("--materia", default="matematica")
    parser.add_argument("--consegna", default="pag 1118 n 286, 287")
    parser.add_argument("--libro", default="")
    parser.add_argument("--modello", default="gemini")
    # Due giri di fila nello stesso processo misurano il caso "stesso libro,
    # gia' aperto": il secondo lo riusa invece di ripassare dalla libreria.
    parser.add_argument("--giri", type=int, default=1)
    args = parser.parse_args()
    import actions.compiti_libro as C
    import actions.lettore_libri as L

    # Il file resta qui, e non si apre davanti all'utente.
    C.cartella_documenti = lambda: CARTELLA  # type: ignore[assignment]
    C.apri_file = lambda percorso: None  # type: ignore[assignment]
    SCHERMATE.mkdir(parents=True, exist_ok=True)

    # Ogni schermata che il modello guarda si tiene, con cosa ne ha detto.
    vero_guarda = L.guarda

    def guarda_e_tieni(img: Any, *a: Any, **k: Any) -> dict[str, Any]:
        stato = vero_guarda(img, *a, **k)
        nome = SCHERMATE / f"{time.strftime('%H%M%S')}_{stato.get('schermata')}"
        img.save(nome.with_suffix(".png"))
        nome.with_suffix(".txt").write_text(repr(stato), encoding="utf-8")
        print(f"  [banco] schermata {stato.get('schermata')}: titoli {stato.get('titoli')}")
        return stato

    L.guarda = guarda_e_tieni  # type: ignore[assignment]

    esito = 0
    for giro in range(1, args.giri + 1):
        if args.giri > 1:
            print(f"\n== giro {giro} di {args.giri} ==")
        esito |= un_giro(args)
    return esito


CARTELLA = RISULTATI / "compiti"
SCHERMATE = CARTELLA / "schermate"


def un_giro(args: argparse.Namespace) -> int:
    import actions.compiti_libro as C
    import actions.lettore_libri as L

    schermate = SCHERMATE
    parametri = {"materia": args.materia, "consegna": args.consegna, "modello": args.modello}
    if args.libro:
        parametri["libro"] = args.libro
    inizio = time.perf_counter()
    prep = C.prepara(parametri)
    prepara_ms = (time.perf_counter() - inizio) * 1000
    if isinstance(prep, str):
        print(f"prepara non parte: {prep}")
        return 1
    print(f"[COMPITI] preparazione (registro, scelta libro) | {prepara_ms:.0f} ms")
    testo = C.esegui(prep, avanzamento=lambda s: print(f"  [avanzamento] {s}"))
    print(f"\nRisposta: {testo}")

    # Il lettore com'e' rimasto, barre comprese: il titolo del libro si legge?
    app = L.app_per_materia(args.materia)
    h = L.finestra(app)
    if h is not None:
        try:
            img, _ = L.fotografa(h, app)
            img.save(schermate / f"{time.strftime('%H%M%S')}_lettore_finale.png")
        except L.LettoreError as e:
            print(f"  [banco] fotografia finale non riuscita: {e}")

    tempi = C.ultimi_tempi
    if tempi is not None:
        print("\nTempi per fase\n" + "─" * 60 + f"\n{'preparazione':<34}   1x {prepara_ms:>9.0f} ms\n"
              + tempi.tabella())
        percorso = salva("compiti_tempi", {"consegna": args.consegna, "materia": args.materia,
                                           "modello": args.modello, "preparazione_ms": round(prepara_ms),
                                           "totale_ms": round(tempi.totale_ms()),
                                           "fasi": [[n, round(ms)] for n, ms in tempi.righe],
                                           "risposta": testo})
        print(f"\nRisultati: {percorso}")
    return 0 if not testo.startswith("Non sono riuscito") else 1


if __name__ == "__main__":
    raise SystemExit(main())
