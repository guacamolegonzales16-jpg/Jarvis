"""
setup_calendar_bridge.py
-------------------------
Collega Google Calendar a V.O.I.D. senza passare da Google Cloud.

    python setup_calendar_bridge.py

PERCHÉ QUESTA STRADA INVECE DELL'ALTRA
L'API ufficiale di Google Calendar è gratuita — Google lo scrive nero su
bianco: "all standard use of the Google Calendar API is available at no
additional cost". Ma per arrivarci bisogna creare un progetto sulla
console di Google Cloud, che è la pagina dove Google propone la
fatturazione e da cui si esce convinti che costi qualcosa.

Questo script prende l'altra strada: installa un piccolo script (vedi
calendar_bridge.gs) dentro l'account Google dell'utente, e V.O.I.D. lo
chiama via HTTPS. Nessun progetto, nessuna carta di credito, nessuna
schermata di consenso da pubblicare, e niente che scada dopo sette
giorni. Legge, crea, sposta e cancella esattamente come l'API ufficiale.

COSA FA QUESTO SCRIPT
  1. mette il codice del ponte negli appunti, così devi solo incollarlo
  2. ti dice i quattro clic da fare su script.google.com
  3. prende l'indirizzo che ne esce e lo PROVA davvero, sul tuo account
  4. solo se la prova riesce, lo salva in config/api_keys.json

Quel file è escluso da git: l'indirizzo del ponte non finisce in un
repository, ed è bene così — vale come una password.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from actions.calendar_control import (
    CHIAVE_PONTE,
    CONFIG_DIR,
    chiama_ponte,
    is_linked,
    stato,
    usa_ponte,
)
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

API_KEYS = CONFIG_DIR / "api_keys.json"
PONTE = Path(__file__).resolve().parent / "calendar_bridge.gs"


# ══════════════════════════════════════════════════════════════════════
#  Il codice da incollare
# ══════════════════════════════════════════════════════════════════════

def _negli_appunti(testo: str) -> bool:
    """Prova a mettere il codice negli appunti; non è grave se non riesce."""
    try:
        import pyperclip
        pyperclip.copy(testo)
        return True
    except Exception:
        # Su un computer senza appunti condivisi (o senza pyperclip) si
        # tira avanti lo stesso: il file è lì e si può aprire a mano.
        return False


def _dagli_appunti() -> str:
    """Cosa c'è negli appunti adesso, o stringa vuota se non si legge."""
    try:
        import pyperclip
        return (pyperclip.paste() or "").strip()
    except Exception:
        # Come sopra: senza appunti si va avanti a mano.
        return ""


def _passi() -> None:
    print("  I passi sono questi, e si fanno una volta sola:\n")
    print("    1. vai su   https://script.google.com   →   «Nuovo progetto»")
    print("    2. nel file «Codice.gs» seleziona tutto e incolla quello che")
    print("       ho appena messo negli appunti (Ctrl+V)")
    print("    3. salva con Ctrl+S")
    print("    4. «Implementa» → «Nuova implementazione»")
    print("    5. accanto a «Seleziona tipo» premi l'ingranaggio → «App web»")
    print("    6. compila così:")
    print("         Descrizione    : V.O.I.D.")
    print("         Esegui come    : Me (il tuo indirizzo)")
    print("         Chi ha accesso : Chiunque")
    print("       e premi «Implementa»")
    print("    7. Google chiede l'autorizzazione: «Autorizza accesso» → il tuo")
    print("       account → «Avanzate» → «Vai a ... (non sicuro)» → «Consenti».")
    print("       Quell'avviso c'è perché lo script è tuo e non è pubblicato:")
    print("       è normale, ed è la stessa cosa per qualunque app personale.")
    print("    8. copia l'indirizzo che finisce con  /exec\n")


def _scorcia(url: str) -> str:
    """L'indirizzo accorciato, solo per farlo riconoscere a chi legge.

    Serve perché l'indirizzo va bene quanto una password: mostrarlo
    intero sullo schermo non aggiunge niente (chi lo legge dallo schermo
    è già davanti al computer), ma finisce nel copia-incolla di chi
    chiede aiuto — ed è così che è già uscito una volta. Le prime e le
    ultime lettere bastano a riconoscerlo.
    """
    if len(url) <= 48:
        return url
    return f"{url[:38]}…{url[-6:]}"


def _salva_ponte(url: str) -> bool:
    """Lo mette in config/api_keys.json, dove il resto del progetto legge."""
    try:
        attuale = json.loads(API_KEYS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"\n  Manca {API_KEYS}.\n"
              "  È lì che V.O.I.D. tiene la chiave Gemini: se l'hai "
              "spostato, rimettilo a posto e rilancia.")
        return False
    except Exception as e:
        # Stesso riguardo di setup_calendar.py: non si sovrascrive un file
        # che non si è riusciti a leggere.
        print(f"\n  {API_KEYS.name} non è leggibile ({e}).")
        print("  Non lo tocco: sistemalo a mano e rilancia.")
        return False

    if not isinstance(attuale, dict):
        print(f"\n  {API_KEYS.name} non contiene un oggetto JSON.")
        return False

    attuale[CHIAVE_PONTE] = url
    API_KEYS.write_text(json.dumps(attuale, indent=2), encoding="utf-8")
    return True


# ══════════════════════════════════════════════════════════════════════
#  La prova
# ══════════════════════════════════════════════════════════════════════

def _prova(url: str) -> tuple[bool, str]:
    """Una chiamata vera, la più piccola che c'è: l'elenco dei calendari.

    Si prova PRIMA di salvare. Un indirizzo sbagliato salvato nella
    configurazione farebbe sembrare collegato quello che non lo è, e
    l'errore salterebbe fuori molto più tardi, davanti a una domanda
    sull'agenda — cioè nel momento peggiore.
    """
    try:
        r = chiama_ponte(url, {
            "method": "GET", "path": "/users/me/calendarList",
            "params": {}, "body": {},
        })
    except Exception as e:
        return False, f"Non riesco a raggiungere quell'indirizzo ({type(e).__name__})."

    if r.status_code != 200:
        return False, f"Ha risposto {r.status_code}."

    try:
        risposta = r.json()
    except ValueError:
        return False, ("Ha risposto una pagina e non dei dati: quasi sempre è "
                       "l'indirizzo sbagliato. Deve finire con /exec.")

    if not risposta.get("ok"):
        return False, f"lo script ha risposto: {risposta.get('errore') or 'errore'}"

    voci = (risposta.get("dati") or {}).get("items") or []
    if not voci:
        return False, ("lo script risponde ma non vede nessun calendario su "
                       "quell'account: al momento dell'autorizzazione hai "
                       "scelto un account diverso da quello che usi?")
    return True, f"vede {len(voci)} calendari"


def _manca_il_ponte() -> int:
    print(f"\n  Non trovo il file {PONTE.name} accanto a questo script.\n")
    print("  È il codice che va incollato su script.google.com: senza,")
    print("  non c'è niente da installare. Recuperalo e rilancia.\n")
    return 1


# ══════════════════════════════════════════════════════════════════════

def main() -> int:
    print("=" * 64)
    print("  GOOGLE CALENDAR IN V.O.I.D. — SENZA GOOGLE CLOUD")
    print("=" * 64)
    print()
    print("  Questa strada non tocca la console di Google Cloud: niente")
    print("  progetto, niente carta di credito, niente da pagare mai.")
    print("  Si installa un ponte dentro il tuo account Google e V.O.I.D.")
    print("  lo chiama. Legge, crea, sposta e cancella gli impegni.")

    if not PONTE.exists():
        return _manca_il_ponte()

    if usa_ponte():
        print("\n  ⚠️  Un ponte risulta già configurato.")
        print("     Se continui, il nuovo indirizzo prende il posto del vecchio.")

    if is_linked() and not usa_ponte():
        print("\n  Nota: risulta configurata anche l'altra strada (API ufficiale")
        print("  con Google Cloud). Il ponte ha la precedenza, quindi da adesso")
        print("  V.O.I.D. userà questo.")

    # Cosa c'è negli appunti decide tutto, e va letto PRIMA di copiarci
    # sopra il codice: se lì c'è già l'indirizzo di un'implementazione,
    # quello serve adesso e copiargli sopra il codice lo cancellerebbe.
    # Ed è anche il motivo per cui l'indirizzo non si chiede più a mano:
    # si copia dal browser, e la finestra nera non è il posto giusto per
    # incollarlo. In questo progetto è già successo che l'indirizzo
    # finisse negli appunti al posto del codice, e che il codice finisse
    # nell'editor al posto dell'indirizzo: il progetto è rimasto senza
    # nemmeno una funzione dentro, e Google rispondeva «funzione non
    # trovata». Meno copia-incolla a mano si fanno, meglio è.
    dagli_appunti = _dagli_appunti()
    collegamento_pronto = dagli_appunti.startswith("https://script.google.com/")

    if collegamento_pronto:
        print()
        print(f"  ✅ Negli appunti c'è un indirizzo: {_scorcia(dagli_appunti)}")
        print("     Do per fatto che il ponte sia già installato, quindi salto")
        print("     l'installazione e vado dritto al collegamento.")
    else:
        codice = PONTE.read_text(encoding="utf-8")
        print()
        if _negli_appunti(codice):
            print("  ✅ Il codice del ponte è negli APPUNTI: al passo 2 ti basta")
            print("     incollarlo, non serve aprire nessun file.")
        else:
            print("  ⚠️  Non sono riuscito a usare gli appunti. Apri questo file")
            print(f"     e copiane il contenuto: {PONTE}")
        print()
        print("  ─" * 32)
        _passi()
        print("  ─" * 32)

    print("  ⚠️  Quell'indirizzo vale come una PASSWORD: chi lo ha può")
    print("     leggere e cancellare il tuo calendario. Non incollarlo in")
    print("     chat o in un repository. Se esce, archivia")
    print("     l'implementazione e fanne una nuova.")

    print()
    if collegamento_pronto:
        url = dagli_appunti
    else:
        try:
            url = input("  Incolla qui l'indirizzo (Invio per annullare): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n  Annullato.")
            return 1

    if not url:
        print("\n  Annullato.")
        return 1

    if not url.startswith("https://script.google.com/"):
        print("\n  Quello non sembra un indirizzo di Apps Script.")
        print("  Devono cominciare con  https://script.google.com/")
        return 1

    if url.endswith("/dev"):
        # /dev funziona solo per chi ha i permessi di modifica sullo
        # script: dal browser va, da V.O.I.D. no. È l'errore più facile
        # da fare, perché i due indirizzi si assomigliano.
        print("\n  Questo è l'indirizzo di PROVA: finisce con /dev e funziona")
        print("  solo per te dal browser. Serve quello dell'implementazione,")
        print("  che finisce con /exec. Su script.google.com:")
        print("  «Implementa» → «Gestisci implementazioni» → copia l'URL.")
        return 1

    print("\n  Provo a parlare col ponte...")
    bene, dettaglio = _prova(url)

    if not bene:
        print(f"\n  ✗ Il ponte non risponde come deve: {dettaglio}\n")
        print("  Le cause sono quasi sempre una di queste:")
        print("  · al passo 6 non hai scelto «Chi ha accesso: Chiunque»")
        print("  · hai copiato l'indirizzo /dev invece di quello /exec")
        print("  · l'implementazione non è ancora stata autorizzata (passo 7)")
        print("  · manca il pezzo finale dell'indirizzo, o ce n'è uno in più")
        print("\n  Rifai i passi e rilancia questo script.\n")
        return 1

    if not _salva_ponte(url):
        return 1
    print(f"  ✅ {dettaglio}")

    # Prova sul campo, come setup_calendar.py: si legge davvero, così
    # l'esito è certo. Non si scrive niente.
    print("\n  Provo a leggere l'agenda...")
    esito = stato()

    if esito.get("errore"):
        print(f"\n  ⚠️  Il ponte risponde, ma la lettura non riesce:\n\n  {esito['errore']}\n")
        return 1

    print(f"\n  ✅ Collegato all'agenda «{esito.get('calendario') or '?'}».")
    if esito.get("prossimo"):
        print(f"     Prossimo impegno: {esito['prossimo']}")
    else:
        print("     Non c'è nessun impegno in programma: sembra vuota.")

    print("\n  Ora puoi dire a V.O.I.D. cose come:")
    print('    "che impegni ho domani?"         "segnami dentista giovedì alle 15"')
    print('    "cosa ho la settimana prossima?" "sposta la riunione alle 16"')
    print('    "quando era la visita?"          "cancella la cena di sabato"')
    print()
    print("  V.O.I.D. non cancella niente senza prima rileggerti l'impegno")
    print("  e aspettare che tu dica sì.\n")
    print("  Per revocare l'accesso: script.google.com → il progetto →")
    print("  «Implementa» → «Gestisci implementazioni» → archivia quella.")
    print("  Da quel momento l'indirizzo smette di funzionare, per tutti.\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n  Annullato.")
        sys.exit(1)
