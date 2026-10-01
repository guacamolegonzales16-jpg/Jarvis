"""
memory/memory_manager.py
------------------------
I ricordi visti per gruppi: la forma che usano il prompt di sistema e
lo strumento save_memory di main.py.

Il magazzino e' uno solo, il database di memory_db.py (dal 2026-09-08:
prima questo modulo teneva un file JSON a parte, e Gemini salvava in un
posto e cercava nell'altro). Qui si legge e si scrive quel database, in
questa forma:

    {gruppo: {chiave: {"value": testo, "updated": "AAAA-MM-GG"}}}

con i sei gruppi di base sempre presenti, anche vuoti. Per lo stesso
motivo un fatto salvato con save_memory o con memory_set finisce nello
stesso posto, ed entra nel prompt della connessione dopo.

Nel prompt non entrano mai i nomi di persona (vedi `_SA_DI_NOME`).
"""

from __future__ import annotations

from typing import Any

from memory_db import MemoryEntry, get_shared_db

# I gruppi che il prompt presenta per primi, in quest'ordine. Gli altri
# (memory_set ha "general" come predefinito) vanno fra le altre note.
BASE_CATEGORIES = ("identity", "preferences", "projects", "relationships", "wishes", "notes")
# Un valore piu' lungo si taglia: il prompt si ricarica a ogni turno.
MAX_VALUE_LENGTH = 380
# Il blocco intero nel prompt, al massimo.
MASSIMO_PROMPT = 2000

# Quanti ricordi per gruppo entrano nel prompt, e con che titolo.
_BLOCCHI = (("preferences", "Gusti e abitudini:", 15),
            ("projects", "Progetti e obiettivi:", 8),
            ("relationships", "Persone della sua vita:", 10),
            ("wishes", "Desideri e piani:", 8))
_NOTE_PER_GRUPPO = 8
_NOTE_IN_TUTTO = 16
# I dati d'identita' che vengono prima degli altri, in quest'ordine.
_PRIMA = ("age", "birthday", "city", "job", "language", "school", "nationality")

# Le parole che in una chiave dicono "qui c'e' un nome". V.O.I.D. chiama
# l'utente "signore" e basta: un nome nel prompt e' solo un modo di
# sbagliarlo (e' successo), e quello che il modello non vede non lo dice.
# Si guarda parola per parola: le chiavi inventate dai tool sono composte
# ("creator_simone"), e un elenco di chiavi esatte non le prendeva.
_SA_DI_NOME = frozenset({
    "name", "names", "username", "user", "nome", "nomi", "utente", "nickname", "soprannome", "cognome",
    "surname", "firstname", "lastname", "fullname", "creator", "creatore", "appellativo",
})


def _vuota() -> dict[str, dict[str, Any]]:
    return {gruppo: {} for gruppo in BASE_CATEGORIES}


def load_memory() -> dict[str, dict[str, Any]]:
    """Tutti i ricordi, per gruppo. Non solleva mai: senza database V.O.I.D. parte lo stesso, senza ricordi."""
    memoria = _vuota()
    try:
        ricordi: list[MemoryEntry] = get_shared_db().all()
    except Exception as e:  # noqa: BLE001
        print(f"[Memoria] ⚠️ Non riesco a leggere i ricordi: {e}")
        return memoria
    for r in ricordi:
        memoria.setdefault(r.category, {})[r.key] = {"value": r.value, "updated": (r.updated_at or "")[:10]}
    return memoria


def _taglia(testo: str) -> str:
    return testo if len(testo) <= MAX_VALUE_LENGTH else testo[:MAX_VALUE_LENGTH].rstrip() + "…"


def _coppie(voci: dict[str, Any], prima: str = "") -> list[tuple[str, str]]:
    """{chiave: valore} -> [(chiave, testo)].

    Il valore puo' arrivare com'e' («Bacoli»), nell'involucro della vista
    ({"value": "Bacoli"}) o annidato ({"casa": {"citta": "Bacoli"}}): in
    quel caso la chiave diventa «casa.citta». Un sotto-dizionario salvato
    cosi' com'era il prompt non lo sapeva leggere.
    """
    trovate: list[tuple[str, str]] = []
    for chiave, valore in voci.items():
        nome = f"{prima}{chiave}"
        if isinstance(valore, dict) and "value" not in valore:
            trovate += _coppie(valore, nome + ".")
            continue
        grezzo = valore.get("value") if isinstance(valore, dict) else valore
        testo = _taglia(str(grezzo)).strip() if grezzo is not None else ""
        if testo:
            trovate.append((nome, testo))
    return trovate


def update_memory(memory_update: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Salva {gruppo: {chiave: valore}} e restituisce tutta la memoria.

    Un valore uguale a quello che c'e' gia' non si riscrive: "updated" dice
    quando un fatto e' cambiato, non quando e' stato ripetuto.
    """
    if not isinstance(memory_update, dict) or not memory_update:
        return load_memory()
    magazzino = get_shared_db()
    salvati: list[str] = []
    for gruppo, voci in memory_update.items():
        if not isinstance(voci, dict):
            continue
        gruppo = str(gruppo).strip() or "notes"
        for chiave, testo in _coppie(voci):
            try:
                c_era = magazzino.get(chiave, category=gruppo)
                if c_era is None or c_era.value != testo:
                    magazzino.set(chiave, testo, category=gruppo)
                    salvati.append(f"{gruppo}/{chiave}")
            except Exception as e:  # noqa: BLE001 — un ricordo che non si salva non ferma gli altri
                print(f"[Memoria] ⚠️ {gruppo}/{chiave} non salvato: {e}")
    if salvati:
        print(f"[Memoria] 💾 Salvati: {salvati}")
    return load_memory()


def forget(key: str, category: str = "notes") -> str:
    """Toglie un ricordo (senza gruppo: tutti quelli con quella chiave)."""
    try:
        tolti = get_shared_db().delete(key, category=category or None)
    except Exception as e:  # noqa: BLE001
        return f"Non sono riuscito a togliere {category}/{key}: {e}"
    return f"Tolto: {category}/{key}" if tolti else f"Non c'era: {category}/{key}"


# ══════════════════════════════════════════════════════════════════════
#  Nel prompt
# ══════════════════════════════════════════════════════════════════════

def _sa_di_nome(chiave: str) -> bool:
    parole = chiave.lower().replace(".", " ").replace("_", " ").replace("-", " ").replace("/", " ").split()
    return any(p in _SA_DI_NOME for p in parole)


def _testo(voce: Any) -> str:
    return str((voce.get("value") if isinstance(voce, dict) else voce) or "")


def _leggibile(chiave: str) -> str:
    return chiave.replace("_", " ").capitalize()


def format_memory_for_prompt(memory: dict[str, Any] | None) -> str:
    """Il blocco dei ricordi per il prompt di sistema, o "" se non c'e' niente da dire."""
    if not memory:
        return ""
    righe: list[str] = []

    identita = memory.get("identity") or {}
    if isinstance(identita, dict):
        ordine = [k for k in _PRIMA if k in identita] + [k for k in identita if k not in _PRIMA]
        for chiave in ordine:
            if not _sa_di_nome(chiave) and (testo := _testo(identita[chiave])):
                righe.append(f"{_leggibile(chiave)}: {testo}")

    for gruppo, titolo, quanti in _BLOCCHI:
        voci = memory.get(gruppo)
        if not isinstance(voci, dict):
            continue
        dentro = [f"  - {_leggibile(k)}: {t}" for k, v in list(voci.items())[:quanti]
                  if not _sa_di_nome(k) and (t := _testo(v))]
        if dentro:
            righe += ["", titolo, *dentro]

    # "notes" e i gruppi liberi dei tool MCP: prima non arrivavano mai al
    # prompt, e V.O.I.D. salvava un fatto per poi non saperlo. Le lezioni
    # no: hanno un blocco loro, con i loro controlli (core/lezioni.py).
    note: list[str] = []
    for gruppo in ["notes", *sorted(g for g in memory if g not in BASE_CATEGORIES and g != "lezioni")]:
        voci = memory.get(gruppo)
        if isinstance(voci, dict):
            note += [f"  - {k}: {t}" for k, v in list(voci.items())[:_NOTE_PER_GRUPPO]
                     if not _sa_di_nome(k) and (t := _testo(v))]
    if note:
        righe += ["", "Altre cose che sai:", *note[:_NOTE_IN_TUTTO]]

    if not righe:
        return ""
    blocco = "[COSA SAI DI QUESTA PERSONA — usalo quando serve, con naturalezza; non elencarlo]\n" + "\n".join(righe)
    if len(blocco) > MASSIMO_PROMPT:
        blocco = blocco[:MASSIMO_PROMPT - 1] + "…"
    return blocco + "\n"
