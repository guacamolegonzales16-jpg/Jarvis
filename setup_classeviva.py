"""
setup_classeviva.py
--------------------
Collega il registro elettronico ClasseViva a V.O.I.D. Da lanciare una
volta sola, in un terminale:

    python setup_classeviva.py

Chiede il codice utente (o l'email) e la password con cui entri nel
registro. La password si scrive "al buio": non compare mentre la digiti.
Prima prova davvero ad entrare, e SOLO se l'accesso riesce le salva in
config/api_keys.json — il file escluso da git dove sta anche la chiave di
Gemini. Una password sbagliata non viene salvata.

Se l'account ha più profili (un genitore con più figli) lo script li
elenca e fa scegliere quale usare.

Questo script legge soltanto: non tocca niente sul registro.
"""

from __future__ import annotations

import getpass
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

import httpx

import actions.classeviva_control as CV
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

API_KEYS = Path(__file__).parent / "config" / "api_keys.json"


def _salva(nuove: dict[str, str]) -> None:
    """Aggiunge le voci a api_keys.json senza toccare le altre.

    Si scrive su un file accanto e poi lo si sostituisce: se qualcosa va
    storto a meta', il file vero resta com'era — dentro c'e' anche la
    chiave di Gemini, e un file troncato spegnerebbe tutto V.O.I.D.
    """
    attuale: dict[str, Any] = {}
    if API_KEYS.exists():
        attuale = json.loads(API_KEYS.read_text(encoding="utf-8"))
    attuale.update(nuove)
    API_KEYS.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=API_KEYS.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(attuale, f, indent=2, ensure_ascii=False)
        os.replace(tmp, API_KEYS)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _prova(utente: str, password: str, ident: str | None) -> dict[str, Any]:
    """Un login con queste credenziali, senza toccare la configurazione."""
    corpo = {"ident": ident, "pass": password, "uid": utente}
    with httpx.Client(base_url=CV.BASE, headers=CV.INTESTAZIONI,
                      timeout=CV.TIMEOUT) as c:
        r = c.post("/auth/login", json=corpo)
    try:
        dati = r.json()
    except ValueError:
        dati = {}
    dati["_status"] = r.status_code
    dati["_testo"] = r.text[:200]
    return dati


def main() -> int:
    print("=" * 64)
    print("  COLLEGAMENTO DI CLASSEVIVA A V.O.I.D.")
    print("=" * 64)

    if CV.is_linked():
        print(f"\n  Il registro è già collegato ({CV.utente()}).")
        risposta = input("  Vuoi rimettere le credenziali? [s/N] ").strip().lower()
        if risposta not in ("s", "si", "sì", "y"):
            return _verifica()

    print("\n  Servono le stesse credenziali con cui entri nel registro")
    print("  (sito o app ClasseViva).\n")
    utente = input("  Codice utente o email: ").strip()
    password = getpass.getpass("  Password (non si vede mentre scrivi): ")
    if not utente or not password:
        print("\n  Serve sia il codice utente sia la password. Annullato.\n")
        return 1

    print("\n  Provo ad entrare...")
    try:
        dati = _prova(utente, password, None)
    except httpx.HTTPError as e:
        print(f"\n  ❌ ClasseViva non risponde ({type(e).__name__}). Controlla la")
        print("     connessione, o riprova più tardi: di notte il registro va")
        print("     spesso in manutenzione. Non ho salvato niente.\n")
        return 1

    if dati["_status"] == 422 or "WrongCredentials" in dati["_testo"]:
        print("\n  ❌ ClasseViva ha rifiutato codice utente o password.")
        print("     Non ho salvato niente. Prova ad entrare dal sito per")
        print("     controllare, poi rilancia questo script.\n")
        return 1
    if dati["_status"] >= 400:
        print(f"\n  ❌ Il registro ha risposto con un errore {dati['_status']}:")
        print(f"     {dati['_testo']}\n     Non ho salvato niente.\n")
        return 1

    ident = ""
    if not dati.get("token") and dati.get("choices"):
        scelte = list(dati["choices"])
        print("\n  L'account ha più profili:")
        for i, s in enumerate(scelte, 1):
            print(f"    {i}. {s.get('name', '')}  {s.get('school', '')}  ({s.get('ident', '')})")
        proposto = CV.scegli_profilo(scelte)
        predefinito = scelte.index(proposto) + 1 if proposto in scelte else 1
        scelta = input(f"  Quale uso? [{predefinito}] ").strip()
        try:
            indice = int(scelta) if scelta else predefinito
            ident = str(scelte[indice - 1]["ident"])
        except (ValueError, IndexError, KeyError):
            print("\n  Scelta non valida. Annullato, non ho salvato niente.\n")
            return 1
        dati = _prova(utente, password, ident)
        if not dati.get("token"):
            print(f"\n  ❌ Con quel profilo non riesco ad entrare: {dati['_testo']}\n")
            return 1

    if not dati.get("token"):
        print(f"\n  ❌ Risposta inattesa dal registro: {dati['_testo']}\n")
        return 1

    nuove = {"classeviva_user": utente, "classeviva_password": password}
    if ident:
        nuove["classeviva_ident"] = ident
    _salva(nuove)
    print("\n  ✅ Accesso riuscito. Credenziali salvate in config/api_keys.json")
    print("     (escluso da git: resta solo su questo computer).")
    return _verifica()


def _verifica() -> int:
    print("\n  Leggo il registro...")
    CV._dimentica_sessione()
    esito = CV.stato()
    if not esito["accesso"]:
        print(f"\n  ❌ {esito['errore']}\n")
        return 1
    print(f"\n  ✅ Profilo: {esito['nome']}")
    print(f"  ✅ Voti nel registro quest'anno: {esito['voti']}")
    print(f"  ✅ Compiti nei prossimi {CV.GIORNI_PREDEFINITI} giorni: {esito['compiti']}")

    print("\n  Ora puoi dire a V.O.I.D. cose come:")
    print('    "che compiti ho per domani?"      "che voti ho preso?"')
    print('    "com\'è la mia media in matematica?"')
    print('    "ho verifiche questa settimana?"')
    print("\n  Per scollegarlo: togli le voci classeviva_* da")
    print("  config/api_keys.json. Se cambi la password del registro,")
    print("  rilancia questo script.\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n  Annullato.")
        sys.exit(1)
