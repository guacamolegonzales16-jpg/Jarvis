"""
memory/memory_manager.py
------------------------
La memoria a lungo termine di Mark-XLVIII, vista "a categorie".

Fino al 2026-09-08 questo modulo teneva i ricordi in un file JSON
(`memory/long_term.json`) mentre i tool MCP (`memory_set`, `memory_get`,
`memory_search`, `memory_delete`) scrivevano in un database SQLite
separato. Gemini vedeva tutti e due i set di strumenti e sceglieva a
caso: poteva salvare un fatto in un posto e cercarlo nell'altro, senza
trovarlo mai piu'.

Adesso il magazzino e' uno solo — il database SQLite di `memory_db.py`,
condiviso via `get_shared_db()`. Questo modulo resta come *vista*: espone
i ricordi nella forma annidata `{categoria: {chiave: {"value", "updated"}}}`
che il prompt di sistema e il resto di main.py si aspettano, e li
riscrive nel database. Le funzioni pubbliche non hanno cambiato firma.

Conseguenza pratica: qualunque strada usi Gemini per salvare — il tool
nativo `save_memory` o il tool MCP `memory_set` — il fatto finisce nello
stesso posto, ed entra nel prompt della connessione successiva.
"""

from __future__ import annotations

from datetime import datetime

from memory_db import MemoryEntry, get_shared_db

MAX_VALUE_LENGTH = 380

# Le categorie che il prompt di sistema sa presentare, nell'ordine in cui
# le mostra. Il database ne accetta di libere (i tool MCP hanno "general"
# come default): quelle finiscono in fondo, sotto "Other notes", cosi'
# nulla di salvato resta invisibile al modello.
BASE_CATEGORIES = (
    "identity",
    "preferences",
    "projects",
    "relationships",
    "wishes",
    "notes",
)


def _empty_memory() -> dict:
    return {name: {} for name in BASE_CATEGORIES}


def _entry_to_view(entry: MemoryEntry) -> dict:
    # Il database tiene un timestamp ISO completo in UTC; la vista storica
    # espone solo la data, che e' quanto il prompt mostrava da sempre.
    return {"value": entry.value, "updated": (entry.updated_at or "")[:10]}


def load_memory() -> dict:
    """Tutti i ricordi, raggruppati per categoria.

    Non solleva mai: se il database e' irraggiungibile V.O.I.D. deve partire
    lo stesso, semplicemente senza ricordarsi nulla.
    """
    memory = _empty_memory()
    try:
        for entry in get_shared_db().all():
            memory.setdefault(entry.category, {})[entry.key] = _entry_to_view(entry)
    except Exception as e:
        print(f"[Memory] ⚠️ Load error: {e}")
        return _empty_memory()
    return memory


def _truncate_value(val: str) -> str:
    if isinstance(val, str) and len(val) > MAX_VALUE_LENGTH:
        return val[:MAX_VALUE_LENGTH].rstrip() + "…"
    return val


def _flatten(updates: dict, prefix: str = "") -> list[tuple[str, str]]:
    """Appiattisce le chiavi di una categoria in coppie (chiave, valore).

    Accetta sia `{"citta": "Bacoli"}` sia la forma con involucro
    `{"citta": {"value": "Bacoli"}}`, e un eventuale annidamento piu'
    profondo, che diventa una chiave puntata (`casa.citta`). Prima
    l'annidamento profondo creava sotto-dizionari che il prompt non
    sapeva leggere: erano ricordi scritti e mai piu' mostrati.
    """
    pairs: list[tuple[str, str]] = []
    for key, value in updates.items():
        if value is None:
            continue
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            if "value" in value:
                raw = value["value"]
            else:
                pairs.extend(_flatten(value, prefix=f"{name}."))
                continue
        else:
            raw = value
        text = _truncate_value(str(raw)).strip()
        if text:
            pairs.append((name, text))
    return pairs


def update_memory(memory_update: dict) -> dict:
    """Salva o aggiorna i ricordi passati e restituisce la memoria completa.

    Forma attesa: `{categoria: {chiave: valore}}`. Le voci gia' presenti
    con lo stesso valore non vengono riscritte, cosi' `updated` continua a
    dire *quando l'informazione e' cambiata*, non quando e' stata ripetuta.
    """
    if not isinstance(memory_update, dict) or not memory_update:
        return load_memory()

    db = get_shared_db()
    salvate: list[str] = []
    for category, items in memory_update.items():
        if not isinstance(items, dict):
            continue
        cat = str(category).strip() or "notes"
        for key, value in _flatten(items):
            try:
                esistente = db.get(key, category=cat)
                if esistente is not None and esistente.value == value:
                    continue
                db.set(key, value, category=cat)
                salvate.append(f"{cat}/{key}")
            except Exception as e:
                print(f"[Memory] ⚠️ Save error su {cat}/{key}: {e}")

    if salvate:
        print(f"[Memory] \U0001f4be Saved: {salvate}")
    return load_memory()


def save_memory(memory: dict) -> None:
    """Scrive in blocco una memoria nella forma annidata.

    Attenzione: aggiunge e aggiorna, **non** cancella le chiavi assenti
    dal dizionario passato. Per togliere un ricordo si usa `forget()`.
    """
    if not isinstance(memory, dict):
        return
    update_memory(memory)


# Chiavi che contengono un nome di persona. Non vengono mostrate al
# modello: il prompt gli dice di rivolgersi all'utente sempre e solo con
# "signore", e un nome nella memoria e' solo un modo per sbagliarlo.
#
# Dirgli "c'e' scritto Simone ma ignoralo" e' una difesa fragile — e'
# gia' successo che saltasse fuori un nome preso da li' e usato come
# appellativo. Quello che non si vede non si puo' dire.
# Il controllo e' per *parola*, non sulla chiave intera: i tool di
# memoria inventano chiavi composte, e "creator_simone" e' pericoloso
# quanto "name" — solo che un elenco di chiavi esatte non lo prendeva.
_PAROLE_DA_NON_MOSTRARE = {
    "name", "names", "username", "user", "nome", "nomi", "utente",
    "nickname", "soprannome", "cognome", "surname", "firstname",
    "lastname", "fullname", "creator", "creatore", "appellativo",
}

_SEPARATORI = str.maketrans("._- /", "     ")


def _e_un_nome(chiave: str) -> bool:
    parole = chiave.strip().lower().translate(_SEPARATORI).split()
    return any(parola in _PAROLE_DA_NON_MOSTRARE for parola in parole)


def _valore(entry: object) -> str:
    if isinstance(entry, dict):
        return str(entry.get("value") or "")
    return str(entry or "")


def format_memory_for_prompt(memory: dict | None) -> str:
    if not memory:
        return ""

    lines = []

    identity = memory.get("identity", {})
    id_fields = ["age", "birthday", "city", "job", "language", "school", "nationality"]
    for field in id_fields:
        entry = identity.get(field)
        if entry:
            val = _valore(entry)
            if val:
                lines.append(f"{field.title()}: {val}")
    for key, entry in identity.items():
        if key in id_fields or _e_un_nome(key):
            continue
        val = _valore(entry)
        if val:
            lines.append(f"{key.replace('_', ' ').title()}: {val}")

    def _blocco(categoria: str, titolo: str, quante: int) -> None:
        voci = memory.get(categoria, {})
        if not isinstance(voci, dict) or not voci:
            return
        righe = []
        for key, entry in list(voci.items())[:quante]:
            if _e_un_nome(key):
                continue
            val = _valore(entry)
            if val:
                righe.append(f"  - {key.replace('_', ' ').title()}: {val}")
        if righe:
            lines.append("")
            lines.append(titolo)
            lines.extend(righe)

    _blocco("preferences", "Preferences:", 15)
    _blocco("projects", "Active Projects / Goals:", 8)
    _blocco("relationships", "People in their life:", 10)
    _blocco("wishes", "Wishes / Plans / Wants:", 8)

    # "notes" piu' tutte le categorie libere create dai tool MCP (che hanno
    # "general" come default): prima finivano nel database e non arrivavano
    # mai al prompt, quindi V.O.I.D. salvava e poi non sapeva.
    # Le lezioni no: hanno il loro blocco, con i loro controlli (core/lezioni.py).
    altre = [c for c in memory if c not in BASE_CATEGORIES and c != "lezioni"]
    note_righe = []
    for categoria in ["notes", *sorted(altre)]:
        voci = memory.get(categoria, {})
        if not isinstance(voci, dict):
            continue
        for key, entry in list(voci.items())[:8]:
            if _e_un_nome(key):
                continue
            val = _valore(entry)
            if val:
                note_righe.append(f"  - {key}: {val}")
    if note_righe:
        lines.append("")
        lines.append("Other notes:")
        lines.extend(note_righe[:16])

    if not lines:
        return ""

    header = "[WHAT YOU KNOW ABOUT THIS PERSON — use naturally, never recite like a list]\n"
    result = header + "\n".join(lines)
    if len(result) > 2000:
        result = result[:1997] + "…"

    return result + "\n"


def remember(key: str, value: str, category: str = "notes") -> str:
    if category not in set(BASE_CATEGORIES):
        category = "notes"
    update_memory({category: {key: value}})
    return f"Remembered: {category}/{key} = {value}"


def forget(key: str, category: str = "notes") -> str:
    try:
        cancellati = get_shared_db().delete(key, category=category or None)
    except Exception as e:
        return f"Errore cancellando {category}/{key}: {e}"
    if cancellati:
        return f"Forgotten: {category}/{key}"
    return f"Not found: {category}/{key}"


forget_memory = forget


def oggi() -> str:
    """La data di oggi nel formato usato dal campo `updated`."""
    return datetime.now().strftime("%Y-%m-%d")
