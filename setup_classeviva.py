"""
setup_classeviva.py
--------------------
Collega il registro elettronico ClasseViva a V.O.I.D. Da lanciare una
volta sola, in un terminale:

    python setup_classeviva.py

Chiede il codice utente (o l'email) e la password con cui entri nel
registro. La password si scrive "al buio": non compare mentre la digiti.
Prima prova davvero ad entrare, e SOLO se l'accesso riesce le salva:
l'utente in config/api_keys.json, la password in .env, dove sta anche la
chiave di Gemini. Tutti e due esclusi da git. Una password sbagliata non
viene salvata.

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

    La password non ci va: e' un segreto, e i segreti stanno in .env
    (vedi config.SEGRETI). Nel JSON resta l'utente.

    Si scrive su un file accanto e poi lo si sostituisce: se qualcosa va
    storto a meta', il file vero resta com'era — un file troncato
    spegnerebbe tutto V.O.I.D.
    """
    from config import SEGRETI, salva_segreto
    for chiave in [k for k in nuove if k in SEGRETI]:
        salva_segreto(chiave, nuove[chiave])
    nuove = {k: v for k, v in nuove.items() if k not in SEGRETI}
    if not nuove:
        return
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


# Quante volte si puo' riprovare prima di uscire: rilanciare lo script
# da capo a ogni errore di battitura e' la cosa piu' scomoda di tutte.
TENTATIVI = 3


def _chiedi_password(visibile: bool) -> tuple[str, int]:
    """La password ripulita, e quanti caratteri invisibili sono stati tolti.

    Nel campo nascosto di Windows Ctrl+V non incolla: arriva un carattere
    di controllo al posto del testo. E nei terminali che incollano "fra
    parentesi" (quello di PowerShell nell'app, per esempio) il testo arriva
    circondato da sequenze ESC[200~ ... ESC[201~. In tutti e due i casi il
    registro riceve una password che non e' quella scritta, e risponde
    "credenziali sbagliate" con la password giusta in mano.
    """
    if visibile:
        grezza = input("  Password (questa volta SI VEDE sullo schermo): ")
    else:
        grezza = getpass.getpass("  Password (non si vede mentre scrivi; per incollare usa il tasto destro): ")
    pulita = CV.ripulisci_digitato(grezza)
    return pulita, len(grezza) - len(pulita)


def _vuole_visibile() -> bool:
    r = input("  Vuoi scrivere la password in chiaro, così vedi cosa arriva? [s/N] ")
    return r.strip().lower() in ("s", "si", "sì", "y")


def _spiega_rifiuto(utente: str, tentativo: int) -> None:
    print("\n  ❌ ClasseViva ha rifiutato codice utente o password.\n")
    if "@" in utente:
        print("  • Hai usato l'email: prova col codice utente (tipo S1234567X),")
        print("    che è nelle credenziali date dalla scuola.")
    print("  • Se sul sito entri con SPID, CIE o Google, non hai una password")
    print("    ClasseViva: impostane una dal sito (profilo → cambio password).")
    print("  • Se il sito, entrando, ti chiede di cambiare la password")
    print("    scaduta, cambiala lì e poi riprova qui.")
    print("  • Se l'hai incollata: controlla che il numero di caratteri letti")
    print("    sia giusto. Al prossimo giro puoi scriverla in chiaro.")
    if tentativo < TENTATIVI:
        print(f"\n  Riproviamo ({tentativo + 1} di {TENTATIVI}). Invio lascia l'utente di prima.\n")


def _sono_giuste(utente: str, password: str) -> tuple[bool, str]:
    """Queste credenziali sono gia' entrate? E come dirlo.

    Il registro a volte respinge per qualche minuto credenziali giuste (vedi
    actions/classeviva_control.py). Prima qui si chiedeva di riscriverle,
    tre volte, e ogni tentativo respinto poteva allungare il blocco.
    """
    gia = CV.ultimo_accesso_con(utente, password)
    if gia is not None:
        return True, f"V.O.I.D. è entrato con queste stesse credenziali {CV.quando_detto(gia)}."
    if CV.is_linked() and (utente, password) == (CV.utente(), CV.password()):
        return True, "Sono quelle già salvate, che questo script aveva provato prima di salvarle."
    return False, ""


def _spiega_blocco(perche: str, respinte: dict[str, Any] | None) -> None:
    riprova = CV._istante((respinte or {}).get("riprova_dopo"))
    print("\n  ⏳ ClasseViva ha respinto l'accesso, ma la password non è sbagliata.")
    print(f"     {perche}")
    print("     È un rifiuto temporaneo del registro: di solito passa in qualche minuto.")
    if riprova is not None:
        print(f"     V.O.I.D. riprova da solo {CV.quando_detto(riprova)}.")
    print("     Non insistere adesso: ogni tentativo respinto può allungare il blocco.")
    print("     Non ho cambiato niente.\n")


def main() -> int:
    print("=" * 64)
    print("  COLLEGAMENTO DI CLASSEVIVA A V.O.I.D.")
    print("=" * 64)

    if CV.is_linked():
        respinte = CV.in_pausa(CV.utente(), CV.password())
        if respinte is not None:
            alle = CV._istante(respinte.get("respinto_alle"))
            print(f"\n  ⏳ Il registro ha respinto le credenziali salvate"
                  f"{' ' + CV.quando_detto(alle) if alle else ''}: di solito è un rifiuto")
            print("     temporaneo, e rimetterle adesso verrebbe respinto allo stesso modo.")
        print(f"\n  Il registro è già collegato ({CV.utente()}).")
        risposta = input("  Vuoi rimettere le credenziali? [s/N] ").strip().lower()
        if risposta not in ("s", "si", "sì", "y"):
            return _verifica()

    print("\n  Servono le stesse credenziali con cui entri nel registro")
    print("  (sito o app ClasseViva). Il codice utente è quello tipo")
    print("  S1234567X; l'email funziona solo se è collegata all'account.\n")

    utente = ""
    dati: dict[str, Any] = {}
    password = ""
    for tentativo in range(1, TENTATIVI + 1):
        scritto = input(f"  Codice utente o email{f' [{utente}]' if utente else ''}: ")
        utente = CV.normalizza_utente(scritto) or utente
        password, tolti = _chiedi_password(visibile=tentativo > 1 and _vuole_visibile())
        tolti += len(scritto) - len(CV.ripulisci_digitato(scritto))
        if not utente or not password:
            print("\n  Serve sia il codice utente sia la password.\n")
            continue

        # Cosa e' arrivato davvero, senza mostrare la password: quando
        # l'accesso fallisce, la lunghezza e' il modo di accorgersi che
        # l'incolla non ha incollato niente, o ha incollato troppo.
        print(f"\n  Letti: utente «{utente}», password di {len(password)} caratteri.")
        if tolti:
            print(f"  (Tolti {tolti} caratteri invisibili arrivati con l'incolla.)")

        giuste, perche = _sono_giuste(utente, password)
        respinte = CV.in_pausa(utente, password)
        if giuste and respinte is not None:
            # Respinte da poco: un tentativo in piu' non le fa passare.
            _spiega_blocco(perche, respinte)
            return 1

        print("  Provo ad entrare...")
        try:
            dati = _prova(utente, password, None)
        except httpx.HTTPError as e:
            print(f"\n  ❌ ClasseViva non risponde ({type(e).__name__}). Controlla la")
            print("     connessione, o riprova più tardi: di notte il registro va")
            print("     spesso in manutenzione. Non ho salvato niente.\n")
            return 1

        if dati["_status"] in (422, 429) or "WrongCredentials" in dati["_testo"]:
            respinte = CV.segna_rifiuto(utente, password, dati["_status"], dati["_testo"])
            if giuste:
                _spiega_blocco(perche, respinte)
                return 1
            _spiega_rifiuto(utente, tentativo)
            continue
        break
    else:
        print("  Non ho salvato niente.\n")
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
    # Sono entrate: via la pausa di un rifiuto di prima, e V.O.I.D. sa che vanno.
    CV.segna_accesso_riuscito(utente, password)
    print("\n  ✅ Accesso riuscito. Utente salvato in config/api_keys.json,")
    print("     password in .env (esclusi da git: restano solo su questo computer).")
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
    print("  config/api_keys.json e CLASSEVIVA_PASSWORD da .env. Se cambi la password del registro,")
    print("  rilancia questo script.\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n  Annullato.")
        sys.exit(1)
