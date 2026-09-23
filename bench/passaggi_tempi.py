"""
bench/passaggi_tempi.py
-----------------------
Quanto costa, per esercizio, avere i passaggi strutturati e verificati.

Fa davvero le due richieste dei compiti che cambiano con la verifica dei
passaggi, su esercizi del tipo di pag 1118-1119 (disequazioni intere e
fratte), e le cronometra:
  - la LETTURA, su una pagina finta disegnata qui (il testo degli esercizi
    in un'immagine): il modello trascrive e propone lo svolgimento;
  - la SCRITTURA dello svolgimento a partire dal risultato esatto
    (scrivi_e_verifica, o scrivi_soluzioni col codice di prima), con la
    verifica e l'eventuale seconda stesura.
Per confrontare, lo si lancia una volta col codice di adesso e una con
quello di prima (git stash di actions/compiti_libro.py): lo stesso script
funziona con tutti e due.

COSTA QUOTA: ogni giro sono due richieste a Gemini (tre se una catena va
rifatta). Il registro dei modelli e' in una cartella usa e getta.

    venv\\Scripts\\python.exe bench\\passaggi_tempi.py --giri 2
"""

from __future__ import annotations

import argparse
import io
import sys
import tempfile
import time
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE))

from core import registro_tool as _RT  # noqa: E402

_RT._registro = _RT.RegistroTool(Path(tempfile.mkdtemp(prefix="void-bench-passaggi-")) / "registro.db")

import actions.compiti_libro as C  # noqa: E402
from core.console import assicura_utf8  # noqa: E402

assicura_utf8()

ESERCIZI = [
    ("286", "x^4-5x^2+4>0"),
    ("287", "(x^2-9)/(x-1)>=0"),
    ("288", "x^3-8<=0"),
]


def pagina_finta() -> bytes:
    """Una pagina con i tre esercizi scritti, come la fotografia di un libro."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1400, 700), "white")
    disegno = ImageDraw.Draw(img)
    try:
        carattere = ImageFont.truetype("C:\\Windows\\Fonts\\segoeui.ttf", 40)
    except OSError:
        carattere = ImageFont.load_default()
    disegno.text((60, 40), "1118", fill="black", font=carattere)
    disegno.text((60, 120), "Risolvi le seguenti disequazioni.", fill="black", font=carattere)
    for i, (numero, testo) in enumerate(ESERCIZI):
        leggibile = testo.replace("x^4", "x⁴").replace("x^3", "x³").replace("x^2", "x²").replace(">=", "≥") \
                         .replace("<=", "≤")
        disegno.text((60, 220 + i * 110), f"{numero}   {leggibile}", fill="black", font=carattere)
    uscita = io.BytesIO()
    img.save(uscita, format="PNG")
    return uscita.getvalue()


def esercizi() -> list[C.Esercizio]:
    fuori = []
    for numero, testo in ESERCIZI:
        es = C.Esercizio("1118", numero, testo, "Risolvi le seguenti disequazioni.", trovato=True,
                         conti=[{"punto": "", "azione": "disequazione", "espressione": testo}])
        fuori.append(C.calcola_esercizio(es))
    return fuori


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--giri", type=int, default=2)
    args = ap.parse_args()
    nuovo = hasattr(C, "scrivi_e_verifica")
    print(f"codice: {'NUOVO (passaggi strutturati e verificati)' if nuovo else 'DI PRIMA (passaggi a testo libero)'}")

    richieste = [0]
    vero = C.chiedi_json

    def conta(*a, **k):  # type: ignore[no-untyped-def]
        richieste[0] += 1
        return vero(*a, **k)
    C.chiedi_json = conta  # type: ignore[assignment]

    # Quanto e' lunga ogni risposta del modello: il tempo di Gemini varia di
    # dieci volte da un minuto all'altro (misurato: la stessa richiesta da 5
    # a 84 s), la lunghezza della risposta no. E il tempo per generarla ci
    # e' proporzionale: e' il costo vero dei passaggi strutturati.
    lunghezze: list[tuple[int, float]] = []
    genera_vera = C.genera

    def misura_genera(*a, **k):  # type: ignore[no-untyped-def]
        t0 = time.perf_counter()
        testo = genera_vera(*a, **k)
        lunghezze.append((len(testo or ""), time.perf_counter() - t0))
        return testo
    C.genera = misura_genera  # type: ignore[assignment]

    # Il tempo passato ad aspettare Gemini pieno (le pause di _paziente) non
    # e' costo della verifica: si conta a parte, per toglierlo.
    attese = [0.0]
    dormi = time.sleep

    def conta_attese(secondi: float) -> None:
        attese[0] += secondi
        dormi(secondi)
    C.time.sleep = conta_attese  # type: ignore[assignment]

    png = pagina_finta()
    letture, scritture, passaggi = [], [], []
    for giro in range(1, args.giri + 1):
        prima = richieste[0]
        attese[0] = 0.0
        t0 = time.perf_counter()
        letti = C.leggi_esercizi(png, "1118", [n for n, _ in ESERCIZI])
        letture.append(time.perf_counter() - t0 - attese[0])
        proposti = sum(len(e.proposta) for e in letti.values())

        gruppo = esercizi()
        attese[0] = 0.0
        t0 = time.perf_counter()
        if nuovo:
            C.scrivi_e_verifica(gruppo, "matematica")
        else:
            C.scrivi_soluzioni(gruppo, "matematica")
        scritture.append(time.perf_counter() - t0 - attese[0])
        stati = [getattr(p, "stato", "") for e in gruppo for p in e.svolgimento]
        passaggi.append(stati)
        print(f"  giro {giro}: lettura {letture[-1]:5.1f} s ({len(letti)} esercizi, {proposti} passaggi proposti) · "
              f"scrittura{' + verifica' if nuovo else ''} {scritture[-1]:5.1f} s · richieste {richieste[0] - prima}"
              + (f" · attese per Gemini pieno tolte: {attese[0]:.0f} s" if attese[0] else "")
              + (f" · passaggi: {stati.count('verificato')} verificati, {stati.count('non_verificato')} non "
                 f"verificati, {stati.count('non_verificabile')} non verificabili" if nuovo else ""))
        if nuovo:
            for e in gruppo:
                for n, p in enumerate(e.svolgimento, 1):
                    if getattr(p, "stato", "") == "non_verificato":
                        print(f"      es. {e.numero} passaggio {n} «{p.espressione}»: {p.perche}")
    n = len(ESERCIZI)
    print(f"\nmedia per esercizio: lettura {sum(letture) / len(letture) / n:.2f} s, "
          f"scrittura {sum(scritture) / len(scritture) / n:.2f} s "
          f"(i tre esercizi si leggono e si scrivono in una richiesta sola)")
    for caratteri, secondi in lunghezze:
        print(f"  risposta: {caratteri} caratteri in {secondi:.1f} s")
    if nuovo:
        C.verificatore().chiudi()
    return 0


if __name__ == "__main__":
    sys.exit(main())
