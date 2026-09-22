"""
test_vault_obsidian.py
----------------------
Verifica la fotografia della memoria di V.O.I.D. nel vault Obsidian
(memory/vault_obsidian.py).

Cosa deve valere:
- ogni set/delete sul database finisce nella nota, entro il ritardo;
- piu' salvataggi a raffica diventano UNA scrittura;
- una nota gia' uguale non viene riscritta (ogni scrittura e' una revisione
  che LiveSync spedisce al server e all'altro PC);
- la direzione e' una sola: modificare la nota non cambia il database;
- un vault irraggiungibile non fa fallire il salvataggio del ricordo;
- `obsidian_vault` vuoto spegne l'esportazione.

Tutto gira su cartelle temporanee: non si tocca ne' il database vero ne'
il vault vero.

Uso:
    python test_vault_obsidian.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

from core.console import assicura_utf8

assicura_utf8()

import memory.vault_obsidian as vo  # noqa: E402
from memory_db import MemoryDB  # noqa: E402

CARTELLA = Path(tempfile.mkdtemp(prefix="vault_obsidian_"))
VAULT = CARTELLA / "vault"
VAULT.mkdir()
RITARDO = 0.2

falliti: list[str] = []


def controlla(nome: str, condizione: bool, dettaglio: str = "") -> None:
    if condizione:
        print(f"  ok   {nome}")
    else:
        print(f"  NO   {nome}" + (f"  → {dettaglio}" if dettaglio else ""))
        falliti.append(nome)


def aspetta(condizione, entro_s: float = 3.0) -> bool:
    fine = time.monotonic() + entro_s
    while time.monotonic() < fine:
        if condizione():
            return True
        time.sleep(0.02)
    return condizione()


db = MemoryDB(CARTELLA / "prova.db")
nota = VAULT / vo.CARTELLA_NOTA / vo.nome_nota()

# Una nota col nome di PRIMA, uguale per tutti i PC, come la lasciava la
# prima versione: deve sparire alla prima esportazione.
vecchia = VAULT / vo.CARTELLA_NOTA / vo.NOME_NOTA_VECCHIO
vecchia.parent.mkdir(parents=True)
vecchia.write_text(vo.INTESTAZIONE + "ricordi: 1\n---\n", encoding="utf-8")


def testo() -> str:
    try:
        return nota.read_text(encoding="utf-8")
    except OSError:
        return ""


# ── 1. Collegamento e prima fotografia ───────────────────────────────────────
print("1. collega() scrive subito la prima fotografia")

with mock.patch.object(vo, "cartella_vault", return_value=VAULT):
    esportatore = vo.collega(db)
controlla("collega restituisce l'esportatore", esportatore is not None)
assert esportatore is not None
esportatore.ritardo_s = RITARDO
controlla("la nota nasce anche con la memoria vuota", aspetta(lambda: "non ricorda ancora nulla" in testo()))
controlla("col nome del computer nel titolo", nota.name == f"Memoria ({vo.nome_computer()}).md", nota.name)
controlla("la nota vecchia, uguale per tutti i PC, sparisce", aspetta(lambda: not vecchia.exists()))

# ── 2. Un ricordo nuovo arriva nella nota ────────────────────────────────────
print("\n2. set() e delete() arrivano nella nota")

db.set("citta", "Napoli", category="identity")
controlla("il ricordo compare", aspetta(lambda: "**citta**: Napoli" in testo()), testo()[-300:])
controlla("sotto il titolo italiano della categoria", "## Chi è" in testo())

db.set("citta", "Roma", category="identity")
controlla("l'aggiornamento sostituisce il valore", aspetta(lambda: "**citta**: Roma" in testo() and "Napoli" not in testo()))

db.delete("citta", category="identity")
controlla("la cancellazione lo toglie", aspetta(lambda: "citta" not in testo()))

# ── 3. Raffica di salvataggi = una scrittura ─────────────────────────────────
print("\n3. i salvataggi a raffica diventano una scrittura sola")

scritture: list[bool] = []
originale = vo._scrivi_se_cambiata


def contata(percorso: Path, t: str) -> bool:
    esito = originale(percorso, t)
    scritture.append(esito)
    return esito


with mock.patch.object(vo, "_scrivi_se_cambiata", contata):
    for i in range(5):
        db.set(f"gusto_{i}", f"valore {i}", category="preferences")
    aspetta(lambda: "gusto 4" in testo())
    time.sleep(RITARDO * 3)
controlla("cinque set → una scrittura", len(scritture) == 1, f"{len(scritture)} scritture")
controlla("con dentro tutti e cinque", all(f"**gusto {i}**: valore {i}" in testo() for i in range(5)))

# ── 4. Niente scritture inutili ──────────────────────────────────────────────
print("\n4. una nota gia' uguale non si riscrive")

mtime = nota.stat().st_mtime_ns
controlla("esporta() senza cambiamenti non scrive", esportatore.esporta() is False)
controlla("il file non e' stato toccato", nota.stat().st_mtime_ns == mtime)
controlla("nel testo non c'e' l'ora dell'esportazione", time.strftime("%H:%M") not in testo().split("---")[1])

# ── 5. Una direzione sola ────────────────────────────────────────────────────
print("\n5. modificare la nota non cambia la memoria")

nota.write_text(testo().replace("valore 0", "SCRITTO A MANO"), encoding="utf-8")
voce = db.get("gusto_0", category="preferences")
controlla("il database non legge la nota", voce is not None and voce.value == "valore 0")
db.set("gusto_5", "valore 5", category="preferences")
controlla(
    "al ricordo successivo la nota torna fedele al database",
    aspetta(lambda: "valore 5" in testo() and "SCRITTO A MANO" not in testo()),
)

# ── 6. I valori non rompono il Markdown ──────────────────────────────────────
print("\n6. un ricordo su piu' righe resta una voce sola")

db.set("indirizzo", "via Roma 1\nsecondo piano", category="notes")
controlla("gli a capo diventano spazi", aspetta(lambda: "**indirizzo**: via Roma 1 secondo piano" in testo()))
db.set("colore", "blu", category="categoria_libera")
controlla("le categorie libere hanno un titolo", aspetta(lambda: "## Categoria libera" in testo()))

# ── 7. Un vault che non si puo' scrivere non rompe la memoria ────────────────
print("\n7. vault irraggiungibile: il ricordo si salva lo stesso")

with mock.patch.object(vo, "_scrivi_se_cambiata", side_effect=OSError("disco pieno")):
    try:
        db.set("resistente", "si'", category="notes")
        salvato = db.get("resistente", category="notes") is not None
    except Exception as e:
        salvato = False
        print(f"       eccezione: {e}")
    time.sleep(RITARDO * 3)
    try:
        esito = esportatore.esporta()
    except Exception as e:
        esito = e
controlla("set non solleva e il ricordo c'e'", salvato)
controlla("esporta() restituisce False invece di sollevare", esito is False, repr(esito))

# ── 8. L'impostazione ─────────────────────────────────────────────────────────
print("\n8. obsidian_vault in api_keys.json")

with mock.patch("config.get_config", return_value={"obsidian_vault": ""}):
    controlla("stringa vuota = spento", vo.cartella_vault() is None)
with mock.patch("config.get_config", return_value={"obsidian_vault": str(VAULT)}):
    controlla("un percorso = quel percorso", vo.cartella_vault() == VAULT)
with mock.patch.object(vo, "cartella_vault", return_value=None):
    controlla("spento: collega non aggancia niente", vo.collega(MemoryDB(CARTELLA / "altro.db")) is None)

# ── 9. Due PC nello stesso vault ─────────────────────────────────────────────
print("\n9. due V.O.I.D. nello stesso vault non si sovrascrivono")

db_amico = MemoryDB(CARTELLA / "amico.db")
db_amico.set("citta", "Milano", category="identity")
with mock.patch.object(vo, "nome_computer", return_value="PC-AMICO"):
    amico = vo.EsportatoreVault(db_amico, VAULT, ritardo_s=RITARDO)
    amico.esporta()
nota_amico = VAULT / vo.CARTELLA_NOTA / "Memoria (PC-AMICO).md"
controlla("l'amico ha la sua nota", "**citta**: Milano" in nota_amico.read_text(encoding="utf-8"))
controlla("la mia nota resta la mia", "citta" not in testo() and "gusto 0" in testo())
db.set("nuovo", "dopo l'amico", category="notes")
controlla(
    "un mio ricordo nuovo non tocca la nota dell'amico",
    aspetta(lambda: "dopo l'amico" in testo()) and "dopo l'amico" not in nota_amico.read_text(encoding="utf-8"),
)
db_amico.close()

print("\n10. nomi di computer strani")
with mock.patch.object(vo.socket, "gethostname", return_value='PC:strano/con*caratteri?.'):
    controlla("i caratteri vietati da Windows spariscono", vo.nome_computer() == "PCstranoconcaratteri")
with mock.patch.object(vo.socket, "gethostname", return_value=""), mock.patch.dict("os.environ", {"COMPUTERNAME": ""}):
    controlla("senza nome resta un nome valido", vo.nome_computer() == "questo PC")

print("\n11. un Memoria.md scritto a mano non si cancella")
vecchia.write_text("# i miei appunti\n", encoding="utf-8")
esportatore.esporta()
controlla("resta dov'e'", vecchia.exists())

# ── Pulizia ──────────────────────────────────────────────────────────────────
time.sleep(RITARDO * 2)
db.close()
shutil.rmtree(CARTELLA, ignore_errors=True)

print()
if falliti:
    print(f"{len(falliti)} prove fallite: {', '.join(falliti)}")
    sys.exit(1)
print("Vault Obsidian: tutte le prove superate")
sys.exit(0)
