"""Il Desktop: lo strumento `desktop_control`.

Lo sfondo (da un'immagine dell'utente o da un indirizzo web, e qual e'
quello di adesso), l'ordine dei file (per tipo o per mese, o tutti in una
cartella d'archivio), cosa c'e' e quanto pesa, cercare un file per nome,
copiarne uno, creare una cartella, lo spazio sul disco.

**Un elenco chiuso di azioni** (`AZIONI`), con i dati controllati qui: il
modello sceglie una voce e riempie i campi, e non scrive codice. Fino al
2026-09-20 un'azione di questo strumento faceva scrivere Python a Gemini e
lo eseguiva con exec in una "sandbox" che non isolava niente (getattr,
ctypes). Il modello legge pagine, schermate e messaggi altrui: bastava che
uno di quelli contenesse un'istruzione. Quello che non e' nell'elenco,
V.O.I.D. dice che non lo sa fare, e non propone di eseguire codice.

I file si toccano solo nelle cartelle personali (`e_personale` in
actions/apri_file.py); le operazioni vere sono quelle di
actions/gestione_file.py, le stesse di `file_controller`.
"""

from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from actions import gestione_file as G
from actions.apri_file import cartella_nota, e_personale

AZIONI = ("sfondo", "sfondo_url", "sfondo_attuale", "organizza", "pulisci", "elenca", "statistiche", "cerca",
          "copia", "crea_cartella", "spazio")

# I nomi inglesi di prima: il prompt li usa ancora, e una sessione aperta puo' averli imparati.
NOMI_INGLESI = {"wallpaper": "sfondo", "wallpaper_url": "sfondo_url", "current_wallpaper": "sfondo_attuale",
                "organize": "organizza", "clean": "pulisci", "list": "elenca", "stats": "statistiche",
                "search": "cerca", "copy": "copia", "new_folder": "crea_cartella", "disk": "spazio",
                "space": "spazio"}

# Una frase al posto dell'azione: le parole che la indicano senza dubbi.
FRASI = (
    ("sfondo_attuale", ("che sfondo", "quale sfondo", "sfondo attuale", "current wallpaper")),
    ("sfondo", ("metti come sfondo", "cambia sfondo", "cambia lo sfondo", "imposta sfondo", "set wallpaper")),
    ("organizza", ("organizza", "ordina", "sistema il desktop", "organize")),
    ("pulisci", ("pulisci", "libera il desktop", "archivia", "clean")),
    ("statistiche", ("quanti file", "statistiche", "stats")),
    ("spazio", ("spazio libero", "quanto spazio", "spazio sul disco", "disk space")),
    ("elenca", ("cosa c'è sul desktop", "cosa c'e' sul desktop", "elenca", "che file ci sono", "list")),
)

IMMAGINI = frozenset({".jpg", ".jpeg", ".png", ".bmp", ".webp"})
SFONDO_MAX_BYTE = 25 * 1024 * 1024
_NOME_CARTELLA = re.compile(r"^[\w \-().]{1,64}$")


class DesktopError(ValueError):
    """Dato non valido: il messaggio e' gia' quello da dire."""


def cartella_desktop() -> Path:
    return cartella_nota("desktop")


def percorso_utente(grezzo: Any, deve_esistere: bool = True) -> Path:
    """Il percorso vero (resolve scioglie .. e i collegamenti), solo se sta in una cartella personale."""
    testo = str(grezzo or "").strip().strip('"').strip("'")
    if not testo:
        raise DesktopError("non mi hai detto quale file")
    if "\x00" in testo or len(testo) > 400:
        raise DesktopError("quel percorso non è valido")
    try:
        percorso = Path(testo).expanduser().resolve()
    except (OSError, RuntimeError):
        raise DesktopError(f"non capisco il percorso «{testo[:60]}»") from None
    if not e_personale(percorso):
        raise DesktopError(f"«{percorso.name}» è fuori dalle tue cartelle (Desktop, Documenti, Download, Immagini, "
                           "Musica, Video): lì non tocco niente")
    if deve_esistere and not percorso.exists():
        raise DesktopError(f"non trovo {percorso.name}")
    return percorso


def nome_cartella(grezzo: Any) -> str:
    """Un nome di cartella semplice: lettere, numeri, spazi, - _ ( ) e punti, niente percorsi."""
    nome = str(grezzo or "").strip()
    if nome in (".", "..") or not _NOME_CARTELLA.match(nome):
        raise DesktopError("quel nome di cartella non va bene: usa lettere, numeri, spazi, - o _")
    return nome


def non_so_farlo(chiesto: Any) -> str:
    cosa = f" «{str(chiesto).strip()[:80]}»" if chiesto and str(chiesto).strip() else ""
    return (f"Non so fare{cosa} sul desktop: non è fra le cose che posso fare. Di' all'utente, in una frase, che "
            "sul desktop so cambiare lo sfondo (anche da un indirizzo web) e dire qual è, mettere in ordine i "
            "file per tipo o per mese, archiviarli, dire cosa c'è e quanto pesa, cercare un file, copiarne uno, "
            "creare una cartella e dire quanto spazio resta. Non proporre di scrivere o eseguire codice.")


# ══════════════════════════════════════════════════════════════════════
#  Lo sfondo
# ══════════════════════════════════════════════════════════════════════

def _sfondi() -> Path:
    """Dove restano le immagini degli sfondi scaricati o convertiti: Windows li rilegge da li'."""
    cartella = cartella_nota("immagini") / "V.O.I.D. Sfondi"
    cartella.mkdir(parents=True, exist_ok=True)
    return cartella


def imposta_sfondo_windows(percorso: Path) -> bool:
    """SystemParametersInfoW(SPI_SETDESKWALLPAPER), salvato e annunciato. Le prove la sostituiscono."""
    import ctypes

    spi_setdeskwallpaper, salva_e_annuncia = 0x14, 0x01 | 0x02
    return bool(ctypes.windll.user32.SystemParametersInfoW(spi_setdeskwallpaper, 0, str(percorso), salva_e_annuncia))


def metti_sfondo(grezzo: Any) -> str:
    immagine = percorso_utente(grezzo)
    if immagine.suffix.lower() not in IMMAGINI:
        raise DesktopError(f"«{immagine.suffix or immagine.name}» non è un formato da sfondo: servono jpg, png, bmp o webp")
    if immagine.suffix.lower() == ".webp":
        # Windows non sa mettere un webp come sfondo: si converte, e la copia resta.
        from PIL import Image

        convertita = _sfondi() / f"{immagine.stem}.jpg"
        Image.open(immagine).convert("RGB").save(convertita, "JPEG", quality=92)
        immagine = convertita
    if not imposta_sfondo_windows(immagine):
        return "Windows non ha accettato lo sfondo."
    return f"Ho messo come sfondo {immagine.name}."


def scarica(url: str) -> tuple[bytes, str]:
    """(contenuto, tipo) dell'indirizzo, al massimo SFONDO_MAX_BYTE. Le prove la sostituiscono."""
    import httpx

    with httpx.stream("GET", url, follow_redirects=True, timeout=20.0) as risposta:
        risposta.raise_for_status()
        dati = bytearray()
        for pezzo in risposta.iter_bytes():
            dati += pezzo
            if len(dati) > SFONDO_MAX_BYTE:
                raise DesktopError("l'immagine è troppo grande per uno sfondo")
        return bytes(dati), risposta.headers.get("content-type", "")


def sfondo_da_indirizzo(grezzo: Any) -> str:
    url = str(grezzo or "").strip()
    if not url.lower().startswith(("http://", "https://")) or len(url) > 2000:
        raise DesktopError("lo sfondo lo scarico solo da un indirizzo http o https")
    try:
        dati, tipo = scarica(url)
    except DesktopError:
        raise
    except Exception as e:  # noqa: BLE001 — rete, 404, certificato: si dice
        print(f"[Desktop] sfondo da {url}: {type(e).__name__}: {e}")
        raise DesktopError("non sono riuscito a scaricare l'immagine") from None
    import io

    from PIL import Image, UnidentifiedImageError

    try:
        immagine = Image.open(io.BytesIO(dati))
        immagine.load()
    except (UnidentifiedImageError, OSError):
        raise DesktopError(f"all'indirizzo non c'è un'immagine ({tipo or 'tipo sconosciuto'})") from None
    destinazione = _sfondi() / f"sfondo {datetime.now():%Y-%m-%d %H.%M.%S}.jpg"
    immagine.convert("RGB").save(destinazione, "JPEG", quality=92)
    if not imposta_sfondo_windows(destinazione):
        return "Windows non ha accettato lo sfondo."
    return f"Ho messo come sfondo l'immagine scaricata; è salvata in Immagini\\V.O.I.D. Sfondi\\{destinazione.name}."


def sfondo_di_adesso() -> str:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as chiave:
        valore = str(winreg.QueryValueEx(chiave, "WallPaper")[0] or "")
    return f"Lo sfondo di adesso è {valore}." if valore else "Adesso non c'è un'immagine come sfondo (è un colore)."


# ══════════════════════════════════════════════════════════════════════
#  I file del Desktop
# ══════════════════════════════════════════════════════════════════════

def _sciolti(desktop: Path) -> list[Path]:
    return [v for v in desktop.iterdir() if v.is_file() and not v.name.startswith(".")
            and v.suffix.lower() not in G.COLLEGAMENTI and v.name.lower() != "desktop.ini"]


def archivia(desktop: Path) -> str:
    """Tutti i file sciolti del Desktop in "Archivio del Desktop <data>". Cartelle e collegamenti restano."""
    archivio = desktop / f"Archivio del Desktop {datetime.now():%Y-%m-%d}"
    spostati = saltati = 0
    for voce in _sciolti(desktop):
        arrivo = archivio / voce.name
        if arrivo.exists():
            saltati += 1
            continue
        archivio.mkdir(exist_ok=True)
        shutil.move(str(voce), str(arrivo))
        spostati += 1
    if not spostati:
        return "Sul Desktop non c'erano file da archiviare." + (f" ({saltati} erano già nell'archivio di oggi.)"
                                                                 if saltati else "")
    return f"Ho archiviato {spostati} file in «{archivio.name}»." + (
        f" {saltati} lasciati dov'erano: nell'archivio c'era già un file con lo stesso nome." if saltati else "")


def statistiche(desktop: Path) -> str:
    voci = [v for v in desktop.iterdir() if not v.name.startswith(".") and v.name.lower() != "desktop.ini"]
    file = [v for v in voci if v.is_file()]
    cartelle = [v for v in voci if v.is_dir()]
    peso = sum(f.stat().st_size for f in file)
    return (f"Sul Desktop ci sono {len(file)} file e {len(cartelle)} cartelle; i file pesano {G.misura(peso)} "
            f"in tutto.")


def cerca(nome: Any, dove: Any, quanti: Any) -> str:
    parola = str(nome or "").strip().lower()
    if len(parola) < 2:
        raise DesktopError("dimmi almeno due lettere del nome da cercare")
    radice = percorso_utente(dove) if dove else cartella_desktop()
    try:
        massimo = max(1, min(100, int(quanti or 20)))
    except (TypeError, ValueError):
        massimo = 20
    trovati = []
    for f in G.file_sotto([radice]):
        if parola in f.name.lower():
            trovati.append(f"📄 {f.relative_to(radice)}")
            if len(trovati) >= massimo:
                break
    if not trovati:
        return f"Non ho trovato niente che si chiami «{parola}» in {radice.name}."
    return f"In {radice.name} ho trovato {len(trovati)} file:\n" + "\n".join(trovati)


def copia(sorgente: Any, dove: Any) -> str:
    da = percorso_utente(sorgente)
    a = percorso_utente(dove, deve_esistere=False) if dove else cartella_desktop()
    try:
        return G.copia(da, a)
    except G.FileError as e:
        raise DesktopError(str(e)) from None


def crea_cartella(nome: Any, dove: Any) -> str:
    pulito = nome_cartella(nome)
    radice = percorso_utente(dove) if dove else cartella_desktop()
    nuova = radice / pulito
    if nuova.exists():
        return f"La cartella {pulito} c'è già in {radice.name}."
    nuova.mkdir()
    return f"Ho creato la cartella {pulito} in {radice.name}."


# ══════════════════════════════════════════════════════════════════════
#  Lo strumento
# ══════════════════════════════════════════════════════════════════════

def azione_da(p: dict[str, Any]) -> str:
    detta = str(p.get("action") or "").strip().lower()
    detta = NOMI_INGLESI.get(detta, detta)
    if detta in AZIONI:
        return detta
    frase = f"{detta} {p.get('task') or p.get('description') or ''}".lower()
    return next((azione for azione, parole in FRASI if any(x in frase for x in parole)), "")


def desktop_control(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    p = parameters or {}
    azione = azione_da(p)
    if player is not None:
        player.write_log(f"[desktop] {azione or str(p.get('task') or '')[:40]}")
    if not azione:
        return non_so_farlo(p.get("action") or p.get("task") or p.get("description"))
    desktop = cartella_desktop()
    try:
        if azione == "sfondo":
            return metti_sfondo(p.get("path") or p.get("nome"))
        if azione == "sfondo_url":
            return sfondo_da_indirizzo(p.get("url"))
        if azione == "sfondo_attuale":
            return sfondo_di_adesso()
        if azione == "organizza":
            modo = str(p.get("mode") or "by_type").strip().lower()
            if modo not in ("by_type", "by_date"):
                raise DesktopError("so ordinare per tipo (by_type) o per data (by_date)")
            return G.ordina_desktop("mese" if modo == "by_date" else "tipo", desktop)
        if azione == "pulisci":
            return archivia(desktop)
        if azione == "elenca":
            return G.elenca(desktop)
        if azione == "statistiche":
            return statistiche(desktop)
        if azione == "cerca":
            return cerca(p.get("nome") or p.get("name") or p.get("task"), p.get("dove"), p.get("quanti"))
        if azione == "copia":
            return copia(p.get("path") or p.get("sorgente"), p.get("dove") or p.get("destinazione"))
        if azione == "crea_cartella":
            return crea_cartella(p.get("nome") or p.get("name"), p.get("dove"))
        if azione == "spazio":
            return G.spazio(desktop)
    except (DesktopError, G.FileError) as e:
        return f"Non posso: {e}."
    except (OSError, shutil.Error) as e:
        print(f"[Desktop] {azione}: {type(e).__name__}: {e}")
        return f"Non è riuscito: {e}."
    return non_so_farlo(azione)
