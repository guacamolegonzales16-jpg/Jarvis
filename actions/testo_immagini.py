"""Il testo dentro le immagini: screenshot, foto di una lavagna, scansioni.

Il bisogno, chiesto dall'utente il 2026-09-30: «lo screenshot dove c'era
il codice di Steam». L'indice di Windows Search legge dentro PDF e Word, ma
di un'immagine conosce solo il nome e la data: trova_file non la trovava.

Come: l'OCR di Windows (Windows.Media.Ocr, attraverso pywinrt), in
italiano. Gira sul PC: niente quota Gemini, e nessuna immagine esce dal
computer — le schermate contengono chat, codici, mail. Misurato il
2026-09-30 su questo PC: 122 ms per uno screenshot 1920x1080, 18 ms per
un'icona 300x300; nelle cartelle note c'erano ~1300 immagini da 20 KB in
su, cioe' un paio di minuti di lettura la prima volta.

Il testo letto si ricorda in `.cache/testo_immagini.db` (percorso, data,
peso, testo, esito), cosi' ogni immagine si legge una volta sola, e di
nuovo solo se cambia. **Sono dati personali** (il testo delle schermate):
.cache e' fuori da git, il file e' in `_PRODUZIONE` di run_tests.py, e le
righe delle immagini che non ci sono piu' si cancellano (`dimentica_sparite`).

Chi legge (actions/trova_file.py):
- in sottofondo, dopo la prima connessione, le immagini nuove o cambiate,
  dalla piu' recente, con una pausa fra una e l'altra;
- durante una ricerca, quelle del perimetro non ancora lette, per pochi
  secondi: il resto lo finisce il sottofondo, e la risposta lo dice.

Le HEIC del telefono Windows le decodifica solo con l'estensione HEIF, che
qui non c'e': si segnano illeggibili e non si riprovano finche' il file non
cambia. Qui si legge e si ricorda e basta: quali immagini guardare e come
cercare nel testo lo decide trova_file.
"""
from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from pathlib import Path

ESTENSIONI = frozenset({".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff", ".heic"})
# Sotto, icone e miniature: di testo quasi mai. Fra le ~4500 immagini di
# Download, 3800 erano piu' piccole (le interfacce di Steam e dei progetti).
PESO_MINIMO = 20_000
LINGUA = "it-IT"

DB_PATH = Path(__file__).resolve().parent.parent / ".cache" / "testo_immagini.db"

LETTO = "letto"
ILLEGGIBILE = "illeggibile"
TOLLERANZA_DATA_S = 2.0

# Un candidato: il percorso vero, la data di modifica e il peso.
Candidato = tuple[Path, float, int]


class OcrAssente(RuntimeError):
    """L'OCR di Windows non c'e' (manca pywinrt, o la lingua)."""


# ══════════════════════════════════════════════════════════════════════
#  Il magazzino del testo letto
# ══════════════════════════════════════════════════════════════════════

class Magazzino:
    """Il testo delle immagini, per percorso. Si usa da piu' thread."""

    def __init__(self, percorso: Path) -> None:
        self.percorso = percorso
        self._lucchetto = threading.Lock()
        self._conn: sqlite3.Connection | None = None

    def _c(self) -> sqlite3.Connection:
        if self._conn is None:
            self.percorso.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.percorso), check_same_thread=False, timeout=10)
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS testi (percorso TEXT PRIMARY KEY, mtime REAL, peso INTEGER, "
                "testo TEXT, esito TEXT, letto REAL)")
            self._conn.commit()
        return self._conn

    def da_leggere(self, candidati: list[Candidato]) -> list[Candidato]:
        """Quelli mai letti, o cambiati da quando si sono letti. Nell'ordine dato."""
        with self._lucchetto:
            visti = {p: (m, s) for p, m, s in self._c().execute("SELECT percorso, mtime, peso FROM testi")}
        restano: list[Candidato] = []
        for percorso, mtime, peso in candidati:
            gia = visti.get(str(percorso))
            # La data dell'indice e' al secondo, quella del disco no: con la
            # tolleranza la stessa immagine non si rilegge cambiando fonte.
            if gia is None or abs(gia[0] - mtime) > TOLLERANZA_DATA_S or gia[1] != peso:
                restano.append((percorso, mtime, peso))
        return restano

    def metti(self, percorso: Path, mtime: float, peso: int, testo: str, esito: str) -> None:
        with self._lucchetto:
            self._c().execute("INSERT OR REPLACE INTO testi VALUES (?, ?, ?, ?, ?, ?)",
                              (str(percorso), mtime, peso, testo, esito, time.time()))
            self._c().commit()

    def testi(self, percorsi: set[str]) -> dict[str, str]:
        """Il testo delle immagini lette che ne hanno, fra quelle chieste."""
        with self._lucchetto:
            righe = self._c().execute("SELECT percorso, testo FROM testi WHERE esito = ? AND testo != ''",
                                      (LETTO,)).fetchall()
        return {p: t for p, t in righe if p in percorsi}

    def dimentica_sparite(self) -> int:
        """Cancella il testo delle immagini che sul disco non ci sono piu'.

        Si guarda il disco e non l'elenco dei candidati: un elenco venuto a
        meta' (l'indice che si ricostruisce, la ricerca per nomi fermata dal
        tetto di tempo) farebbe dimenticare, e poi rileggere, mezze immagini.
        """
        with self._lucchetto:
            tutti = [p for (p,) in self._c().execute("SELECT percorso FROM testi")]
            sparite = [p for p in tutti if not Path(p).exists()]
            self._c().executemany("DELETE FROM testi WHERE percorso = ?", [(p,) for p in sparite])
            self._c().commit()
        return len(sparite)

    def quante(self) -> int:
        with self._lucchetto:
            return int(self._c().execute("SELECT COUNT(*) FROM testi").fetchone()[0])

    def chiudi(self) -> None:
        with self._lucchetto:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


_magazzino: Magazzino | None = None
_lucchetto_magazzino = threading.Lock()


def magazzino() -> Magazzino:
    """Il magazzino di DB_PATH (le prove lo spostano cambiando DB_PATH, in testa al file)."""
    global _magazzino
    with _lucchetto_magazzino:
        if _magazzino is None or _magazzino.percorso != DB_PATH:
            if _magazzino is not None:
                _magazzino.chiudi()
            _magazzino = Magazzino(DB_PATH)
        return _magazzino


# ══════════════════════════════════════════════════════════════════════
#  L'OCR di Windows
# ══════════════════════════════════════════════════════════════════════

_disponibile: bool | None = None


def disponibile() -> bool:
    """C'e' l'OCR di Windows in italiano? Si guarda una volta sola."""
    global _disponibile
    if _disponibile is None:
        try:
            _nuovo_motore()
            _disponibile = True
        except OcrAssente as e:
            print(f"[TestoImmagini] ⚠️ niente OCR: {e}")
            _disponibile = False
    return _disponibile


def _nuovo_motore():
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine
    except ImportError as e:
        raise OcrAssente(f"manca pywinrt ({e.name}): pip install -r requirements.txt") from None
    try:
        motore = OcrEngine.try_create_from_language(Language(LINGUA))
        if motore is None:
            motore = OcrEngine.try_create_from_user_profile_languages()
    except OSError as e:
        raise OcrAssente(f"OCR di Windows non disponibile: {e}") from None
    if motore is None:
        raise OcrAssente("nessuna lingua dell'OCR installata in Windows")
    return motore


async def _leggi_una(motore, percorso: Path) -> str:
    """Il testo di un'immagine, una riga per riga letta. Le prove la sostituiscono."""
    from winrt.windows.graphics.imaging import BitmapDecoder, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage import FileAccessMode, StorageFile

    file = await StorageFile.get_file_from_path_async(str(percorso))
    flusso = await file.open_async(FileAccessMode.READ)
    try:
        decoder = await BitmapDecoder.create_async(flusso)
        massimo = OcrEngine.max_image_dimension
        if decoder.pixel_width > massimo or decoder.pixel_height > massimo:
            raise OSError(f"più grande di {massimo} pixel")
        bitmap = await decoder.get_software_bitmap_async()
        # L'OCR vuole BGRA8 (o grigi): un PNG a 16 bit o una scansione in
        # altri formati si convertono prima.
        if bitmap.bitmap_pixel_format != BitmapPixelFormat.BGRA8:
            bitmap = SoftwareBitmap.convert(bitmap, BitmapPixelFormat.BGRA8)
        risultato = await motore.recognize_async(bitmap)
    finally:
        flusso.close()
    # Una riga per riga letta: l'estratto per la risposta si prende da li'.
    return "\n".join(riga.text for riga in risultato.lines)


async def _giro(candidati: list[Candidato], scadenza: float | None, pausa_s: float,
                fermati: threading.Event | None) -> int:
    mag = magazzino()
    motore = _nuovo_motore()
    letti = 0
    for percorso, mtime, peso in candidati:
        if (fermati is not None and fermati.is_set()) or (scadenza is not None and time.monotonic() > scadenza):
            break
        try:
            testo, esito = await _leggi_una(motore, percorso), LETTO
        except Exception as e:
            # Un formato che Windows non sa decodificare (HEIC senza
            # l'estensione HEIF), un file troncato, bloccato o sparito.
            print(f"[TestoImmagini] {percorso.name}: non leggibile ({type(e).__name__})")
            testo, esito = "", ILLEGGIBILE
        mag.metti(percorso, mtime, peso, testo.strip(), esito)
        letti += 1
        if pausa_s:
            await asyncio.sleep(pausa_s)
    return letti


def leggi_e_ricorda(candidati: list[Candidato], entro_s: float | None = None, pausa_s: float = 0.0,
                    fermati: threading.Event | None = None) -> int:
    """Legge le immagini dell'elenco, nell'ordine, e ne ricorda il testo. Quante ne ha lette.

    Si ferma a `entro_s` secondi (fra un'immagine e l'altra) o quando
    `fermati` si alza. Solleva OcrAssente se l'OCR non c'e'.
    """
    if not candidati:
        return 0
    scadenza = time.monotonic() + entro_s if entro_s is not None else None
    return asyncio.run(_giro(candidati, scadenza, pausa_s, fermati))


def leggi_per_un_po(candidati: list[Candidato], entro_s: float) -> int:
    """Come leggi_e_ricorda, ma in un thread suo, e non si aspetta oltre `entro_s`.

    Serve alla ricerca: un'immagine enorme non deve tenere ferma la
    risposta. Se il thread e' ancora a meta' di un'immagine, la finisce
    per conto suo e la ricorda: non si butta niente.
    """
    esito: dict[str, int] = {}

    def corpo() -> None:
        try:
            esito["letti"] = leggi_e_ricorda(candidati, entro_s=entro_s)
        except OcrAssente as e:
            print(f"[TestoImmagini] ⚠️ {e}")
        except Exception as e:
            print(f"[TestoImmagini] ⚠️ lettura fallita: {type(e).__name__}: {e}")

    lettore = threading.Thread(target=corpo, name="testo-immagini-ricerca", daemon=True)
    lettore.start()
    lettore.join(entro_s + 2.0)
    return esito.get("letti", 0)
