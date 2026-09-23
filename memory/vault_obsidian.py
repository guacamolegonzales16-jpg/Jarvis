"""
memory/vault_obsidian.py
------------------------
Una fotografia leggibile della memoria di V.O.I.D. dentro il vault Obsidian.

Il magazzino dei ricordi resta UNO: il database SQLite di `memory_db.py`
(decisione chiusa, vedi CLAUDE.md). Questo modulo non ne crea un secondo:
ogni volta che il database cambia riscrive una nota Markdown nel vault —
di serie `Documenti\\Appunti_Claude\\VOID\\Memoria (NOME-PC).md` — e basta.
La nota va in una sola direzione: correggerla in Obsidian non cambia cio'
che V.O.I.D. ricorda, e al primo ricordo nuovo viene riscritta.

Perche' in una sola direzione: il vault e' sincronizzato con il server e
condiviso con un'altra persona (Self-hosted LiveSync). Se V.O.I.D. leggesse
la nota, chiunque possa scrivere nel vault deciderebbe cosa V.O.I.D. crede
dell'utente — i ricordi finiscono nel prompt di sistema a ogni connessione.

Scelte che contano:
- La scrittura parte da un `threading.Timer`, mai dal thread di chi salva:
  `memory_set` gira nel ciclo asyncio della sessione Live, che non deve
  aspettare il disco. Il ritardo (`RITARDO_S`) accorpa anche i salvataggi a
  raffica (Gemini a volte ne fa tre di fila) in una scrittura sola.
- Si scrive solo se il testo e' cambiato, e il testo non contiene l'ora
  dell'esportazione: ogni scrittura diventa una revisione che LiveSync
  spedisce al server e all'altro PC, e una nota riscritta identica a ogni
  avvio sarebbe solo rumore.
- Si scrive accanto e poi `os.replace`, come per api_keys.json: Obsidian
  vede la nota vecchia o quella nuova, mai una a meta'.
- Un errore qui non deve mai rompere la memoria: si registra e si va avanti.
- Una nota PER COMPUTER, col nome del PC nel titolo. Il vault e' condiviso
  con un amico che ha il suo V.O.I.D.: con un nome solo, i due V.O.I.D.
  riscrivevano la stessa nota, e attraverso il server ognuno cancellava i
  ricordi dell'altro.

Il vault si sceglie con l'impostazione `obsidian_vault` in
config/api_keys.json (stringa vuota = esportazione spenta). Senza
impostazione si usa `Documenti\\Appunti_Claude`, se esiste.
"""

from __future__ import annotations

import os
import socket
import tempfile
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from memory_db import MemoryDB, MemoryEntry

RITARDO_S = 1.5
CARTELLA_NOTA = "VOID"
# Il nome di prima, uguale per tutti i PC: si toglie se e' ancora una nota
# generata da V.O.I.D. (vedi _togli_nota_vecchia).
NOME_NOTA_VECCHIO = "Memoria.md"
# Come comincia ogni nota generata: serve a riconoscerle.
INTESTAZIONE = "\n".join(["---", "generata_da: V.O.I.D.", ""])
# I caratteri che Windows non ammette nei nomi dei file (piu' quelli di
# controllo, che isprintable() scarta).
_VIETATI_NEI_NOMI = set('<>:"/\\|?*')

# Stesso ordine della vista a categorie del prompt (memory_manager), con un
# titolo in italiano: la nota la leggono persone, non il modello.
TITOLI = {
    "identity": "Chi è",
    "preferences": "Preferenze",
    "projects": "Progetti",
    "relationships": "Persone",
    "people": "Persone (dagli strumenti)",
    "wishes": "Desideri e piani",
    "notes": "Note",
    "lezioni": "Lezioni imparate",
}


def nome_computer() -> str:
    """Il nome del PC, ripulito per stare nel nome di un file."""
    try:
        nome = socket.gethostname()
    except OSError:
        nome = ""
    nome = nome or os.environ.get("COMPUTERNAME", "")
    nome = "".join(c for c in nome if c.isprintable() and c not in _VIETATI_NEI_NOMI).strip(" .")
    return nome or "questo PC"


def nome_nota() -> str:
    return f"Memoria ({nome_computer()}).md"


def cartella_vault() -> Path | None:
    """Il vault in cui scrivere, o None se l'esportazione e' spenta."""
    try:
        from config import get_config
        scelto = get_config().get("obsidian_vault")
    except Exception:
        scelto = None
    if scelto is not None:
        scelto = str(scelto).strip()
        return Path(scelto).expanduser() if scelto else None
    predefinito = Path.home() / "Documents" / "Appunti_Claude"
    return predefinito if predefinito.is_dir() else None


def _una_riga(testo: str) -> str:
    # Un ricordo con un a capo romperebbe l'elenco puntato.
    return " ".join(str(testo).split())


def componi_nota(voci: list[MemoryEntry]) -> str:
    """Il testo della nota. Dipende solo dai ricordi, non dall'ora."""
    per_categoria: dict[str, list[MemoryEntry]] = {}
    for voce in voci:
        per_categoria.setdefault(voce.category, []).append(voce)

    ordine = [c for c in TITOLI if c in per_categoria]
    ordine += sorted(c for c in per_categoria if c not in TITOLI)

    ultimo = max((v.updated_at or "" for v in voci), default="")[:10]
    righe = [
        "---",
        "generata_da: V.O.I.D.",
        f"computer: {nome_computer()}",
        f"ricordi: {len(voci)}",
        f"ultimo_aggiornamento: {ultimo or '-'}",
        "---",
        "",
        f"# Memoria di V.O.I.D. su {nome_computer()}",
        "",
        "> [!info] Nota generata automaticamente",
        "> È una copia di ciò che ricorda il V.O.I.D. di questo computer: la memoria vera sta nel suo database.",
        "> Modificarla qui **non** cambia nulla e viene riscritta al prossimo ricordo:",
        "> per correggere un ricordo, dillo a V.O.I.D. a voce.",
    ]
    if not voci:
        righe += ["", "_V.O.I.D. non ricorda ancora nulla._"]
    for categoria in ordine:
        righe += ["", f"## {TITOLI.get(categoria, categoria.replace('_', ' ').capitalize())}", ""]
        for voce in sorted(per_categoria[categoria], key=lambda v: v.key.lower()):
            chiave = _una_riga(voce.key.replace("_", " "))
            data = (voce.updated_at or "")[:10]
            coda = f" _({data})_" if data else ""
            righe.append(f"- **{chiave}**: {_una_riga(voce.value)}{coda}")
    return "\n".join(righe) + "\n"


def _scrivi_se_cambiata(percorso: Path, testo: str) -> bool:
    """Scrive la nota solo se diversa da quella che c'e'. True se ha scritto."""
    try:
        if percorso.read_text(encoding="utf-8") == testo:
            return False
    except (OSError, UnicodeDecodeError):
        pass
    percorso.parent.mkdir(parents=True, exist_ok=True)
    fd, provvisorio = tempfile.mkstemp(dir=str(percorso.parent), prefix=".memoria.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(testo)
        # Su Windows os.replace fallisce se in quell'istante qualcuno (Obsidian,
        # LiveSync, l'antivirus) tiene la nota aperta: si riprova un attimo dopo.
        for tentativo in range(5):
            try:
                os.replace(provvisorio, percorso)
                return True
            except PermissionError:
                if tentativo == 4:
                    raise
                time.sleep(0.2)
    except BaseException:
        try:
            os.unlink(provvisorio)
        except OSError:
            pass
        raise
    return True


def _togli_nota_vecchia(percorso: Path) -> None:
    """Cancella la nota col nome di prima, uguale per tutti i PC.

    Solo se e' ancora una nota generata da V.O.I.D.: un file con quel nome
    scritto a mano da qualcuno resta dov'e'.
    """
    try:
        if percorso.read_text(encoding="utf-8").startswith(INTESTAZIONE):
            percorso.unlink()
    except (OSError, UnicodeDecodeError):
        pass


class EsportatoreVault:
    """Tiene la nota del vault allineata al database, con un ritardo.

    `avvisa()` si chiama dopo ogni modifica al database e ritorna subito;
    la scrittura avviene su un thread del Timer, `RITARDO_S` dopo l'ultima
    modifica.
    """

    def __init__(self, db: MemoryDB, vault: Path, ritardo_s: float = RITARDO_S):
        self.db = db
        self.percorso = vault / CARTELLA_NOTA / nome_nota()
        self._vecchia = vault / CARTELLA_NOTA / NOME_NOTA_VECCHIO
        self.ritardo_s = ritardo_s
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None

    def avvisa(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.ritardo_s, self.esporta)
            self._timer.daemon = True
            self._timer.start()

    def esporta(self) -> bool:
        """Riscrive subito la nota. True se il file e' cambiato."""
        try:
            scritta = _scrivi_se_cambiata(self.percorso, componi_nota(self.db.all(limit=10_000)))
            _togli_nota_vecchia(self._vecchia)
            return scritta
        except Exception as e:
            print(f"[Memoria] ⚠️ Nota nel vault Obsidian non aggiornata: {e}")
            return False


def collega(db: MemoryDB) -> EsportatoreVault | None:
    """Aggancia l'esportazione al database e prepara la prima fotografia.

    Si chiama una volta sola, da `get_shared_db()`: i test che si creano un
    MemoryDB di prova non passano di qui, e non toccano il vault vero.
    """
    vault = cartella_vault()
    if vault is None or not vault.is_dir():
        return None
    esportatore = EsportatoreVault(db, vault)
    db.aggiungi_osservatore(esportatore.avvisa)
    esportatore.avvisa()
    return esportatore
