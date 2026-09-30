"""Il meteo di una citta': lo strumento `weather_report`.

Non c'e' un servizio di previsioni dietro, e non serve: si apre nel browser
predefinito la ricerca «meteo <citta'> <quando>», e Google in cima alla
pagina mostra il riquadro delle previsioni. Niente chiave, niente quota,
e l'utente vede ore, pioggia e vento meglio di come glieli leggerebbe una
voce.

Non si riprova da solo (non e' in `_SOLO_LETTURA` di core/errori_tool):
un tentativo ripetuto aprirebbe una scheda in piu'.
"""

from __future__ import annotations

import webbrowser
from typing import Any
from urllib.parse import urlencode

CERCA = "https://www.google.com/search?"


def indirizzo(citta: str, quando: str = "") -> str:
    """La pagina della ricerca, con le parole codificate nell'indirizzo."""
    parole = " ".join(p for p in ("meteo", citta.strip(), quando.strip()) if p)
    return CERCA + urlencode({"q": parole})


def meteo(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    """Apre il meteo di `city` (e, se c'e', di `time`: "domani", "sabato")."""
    richiesta = parameters or {}
    citta = str(richiesta.get("city") or "").strip()
    quando = str(richiesta.get("time") or "").strip()
    if not citta:
        return "Non ho aperto niente: manca la città di cui guardare il meteo."
    try:
        aperto = webbrowser.open(indirizzo(citta, quando))
    except webbrowser.Error as e:
        print(f"[Meteo] browser non disponibile: {e}")
        aperto = False
    if not aperto:
        return f"Non sono riuscito ad aprire il browser per il meteo di {citta}."
    detto = f"{citta}, {quando}" if quando else citta
    if player is not None:
        player.write_log(f"SYS: meteo di {detto} aperto nel browser.")
    return f"Ho aperto nel browser le previsioni del meteo di {detto}: sono sullo schermo."
