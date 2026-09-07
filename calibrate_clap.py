"""
calibrate_clap.py
------------------
Taratura del riconoscimento del battito di mani sul TUO microfono e nella
TUA stanza. Le soglie predefinite in core/clap_detector.py sono un punto
di partenza ragionevole, ma dipendono dal microfono: questo strumento
misura cosa succede davvero e dice quali valori scrivere.

Uso:
    python calibrate_clap.py

Poi segui le istruzioni a schermo: prima resta in silenzio, poi batti le
mani qualche volta, poi parla normalmente. Alla fine stampa un riepilogo.
"""

from __future__ import annotations

import sys
import time

import numpy as np
import sounddevice as sd

from core.clap_detector import ClapDetector

SR = 16000
BLOCK = 1024          # 64 ms, come main.py


def _misura(det: ClapDetector, secondi: float, etichetta: str) -> list[tuple]:
    """Registra per N secondi e restituisce le misure di ogni blocco."""
    raccolte: list[tuple] = []
    riconosciuti = 0

    def cb(indata, frames, time_info, status):
        nonlocal riconosciuti
        data = indata.tobytes()
        colpo = det.feed(data)
        if colpo:
            riconosciuti += 1
            print(f"    👏 RICONOSCIUTO  picco={det.last_peak:.3f}  "
                  f"acuti={det.last_hf_ratio:.2f}")
        raccolte.append((det.last_peak, det.last_rms, det.last_hf_ratio, colpo))

    with sd.InputStream(samplerate=SR, channels=1, dtype="int16",
                        blocksize=BLOCK, callback=cb):
        fine = time.monotonic() + secondi
        while time.monotonic() < fine:
            time.sleep(0.05)

    print(f"    → {riconosciuti} riconoscimenti in {secondi:.0f}s")
    return raccolte


def _riassumi(nome: str, dati: list[tuple]) -> dict:
    if not dati:
        return {}
    picchi = np.array([d[0] for d in dati])
    acuti = np.array([d[2] for d in dati])
    colpi = sum(1 for d in dati if d[3])
    r = {
        "picco_medio": float(picchi.mean()),
        "picco_max": float(picchi.max()),
        "picco_p95": float(np.percentile(picchi, 95)),
        "acuti_medio": float(acuti.mean()),
        "acuti_max": float(acuti.max()),
        "acuti_p95": float(np.percentile(acuti, 95)),
        "colpi": colpi,
    }
    print(f"\n  {nome}")
    print(f"    picco   media {r['picco_medio']:.3f}   95° perc {r['picco_p95']:.3f}"
          f"   max {r['picco_max']:.3f}")
    print(f"    acuti   media {r['acuti_medio']:.2f}   95° perc {r['acuti_p95']:.2f}"
          f"   max {r['acuti_max']:.2f}")
    return r


def main() -> int:
    print("=" * 64)
    print("  TARATURA DEL BATTITO DI MANI")
    print("=" * 64)
    try:
        sd.check_input_settings(samplerate=SR, channels=1, dtype="int16")
    except Exception as e:
        print(f"\n  Microfono non disponibile: {e}")
        return 1

    det = ClapDetector(SR)

    print("\n[1/3] SILENZIO — non fare nulla per 4 secondi.")
    input("      Invio per iniziare... ")
    silenzio = _misura(det, 4.0, "silenzio")
    r_sil = _riassumi("Fondo della stanza", silenzio)

    print("\n[2/3] BATTITI — batti le mani 5 volte in 8 secondi, lasciando")
    print("      UN SECONDO buono fra un battito e l'altro: colpi troppo")
    print("      ravvicinati vengono presi per rumore ripetuto, non per")
    print("      richiamo, ed è voluto.")
    input("      Invio per iniziare... ")
    battiti = _misura(det, 8.0, "battiti")
    r_bat = _riassumi("Battiti", battiti)

    print("\n[3/3] VOCE — parla normalmente per 8 secondi, senza battere.")
    input("      Invio per iniziare... ")
    parlato = _misura(det, 8.0, "voce")
    r_voc = _riassumi("Voce", parlato)

    print("\n" + "=" * 64)
    print("  ESITO")
    print("=" * 64)

    riconosciuti = r_bat.get("colpi", 0)
    falsi = r_voc.get("colpi", 0) + r_sil.get("colpi", 0)

    print(f"\n  Battiti riconosciuti : {riconosciuti}  (te ne aspettavi ~5)")
    print(f"  Falsi positivi       : {falsi}  (dovrebbero essere 0)")

    if riconosciuti >= 4 and falsi == 0:
        print("\n  ✅ Le soglie attuali vanno bene. Non toccare niente.")
        return 0

    print("\n  Da correggere in core/clap_detector.py:\n")

    if riconosciuti < 4:
        # I battiti non passano: si abbassano le soglie fin sotto ai valori
        # misurati sui battiti veri, restando sopra a quelli della voce.
        picco = max(0.04, r_bat.get("picco_p95", 0.3) * 0.55)
        acuti = max(0.15, min(r_bat.get("acuti_medio", 0.6) * 0.55,
                              r_voc.get("acuti_p95", 0.3) * 1.4))
        print(f"    MIN_PEAK      = {picco:.2f}    # era 0.12 — troppo alta per il tuo microfono")
        print(f"    MIN_HF_RATIO  = {acuti:.2f}    # era 0.30")
        if r_bat.get("picco_max", 1.0) < 0.15:
            print("\n    Attenzione: i battiti risultano molto deboli. Prova ad")
            print("    alzare il volume d'ingresso del microfono in Windows,")
            print("    oppure batti le mani più vicino.")

    if falsi:
        acuti = max(r_voc.get("acuti_p95", 0.3) * 1.3, 0.35)
        picco = max(r_voc.get("picco_p95", 0.2) * 1.3, 0.15)
        print(f"    MIN_HF_RATIO  = {acuti:.2f}    # era 0.30 — alzala: la voce passava")
        print(f"    MIN_PEAK      = {picco:.2f}    # era 0.12")
        print("\n    Se i falsi positivi restano, in main.py metti:")
        print("    CLAPS_REQUIRED = 2   (doppio battito, molto più selettivo)")
        print("\n    Oppure in core/clap_detector.py abbassa BURST_MAX a 1:")
        print("    basta un secondo colpo ravvicinato perché scarti tutto.")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n  Interrotto.")
        sys.exit(1)
