"""
setup_calendar.py
------------------
Collega Google Calendar a V.O.I.D. Da lanciare una volta sola.

    python setup_calendar.py

Serve un progetto su Google Cloud, gratuito. I passi sono cinque, e il
secondo è quello che di solito si salta — salta anche il primo, e capirai
perché.

  1. vai su https://console.cloud.google.com e crea un progetto
     (nome a piacere, "V.O.I.D." va benissimo)

  2. ⚠️  PERCHÉ QUESTO COLLEGAMENTO NON SI SCOLLEGHI DA SOLO
     Vai su "API e servizi" → "Schermata di consenso OAuth". Compila quel
     che chiede, scegli tipo "Esterno", e fra gli ambiti aggiungi:
         .../auth/calendar.events
         .../auth/calendar.readonly
     Poi, su quella stessa schermata, premi **PUBBLICA APP** e conferma:
     lo stato deve passare da "Testing" a "In produzione".
     Se salti questo passaggio Google fa scadere il token di rinnovo dopo
     SETTE GIORNI e V.O.I.D. si scollega da solo una volta a settimana,
     per sempre. Pubblicando, la scadenza smette. Non serve la verifica
     di Google: sei sotto i cento utenti, e l'avviso "app non verificata"
     che compare al primo accesso si supera una volta sola con
     "Avanzate" → "Vai a V.O.I.D. (non sicuro)".

  3. "API e servizi" → "Libreria" → cerca "Google Calendar API" → Abilita

  4. "API e servizi" → "Credenziali" → "Crea credenziali" →
     "ID client OAuth" → tipo applicazione: **Applicazione desktop** →
     Crea → "Scarica JSON"

  5. metti quel file scaricato in questa cartella e chiamalo
     config/calendar_client.json

Poi rilancia questo script: legge le credenziali da quel file, apre il
browser, e finisce lì. Il token viene salvato in
config/calendar_token.json, che è escluso da git.

Questo script non crea, non sposta e non cancella nessun evento: legge
soltanto il prossimo impegno, per verificare che il collegamento funzioni
davvero.
"""

from __future__ import annotations

import http.server
import json
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import requests

from actions.calendar_control import (
    AUTH_URL,
    CONFIG_DIR,
    REDIRECT_URI,
    SCOPES,
    TOKEN_FILE,
    TOKEN_URL,
    client_id,
    client_secret,
    is_linked,
    save_tokens,
    stato,
)
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

PORT = 8888
API_KEYS = CONFIG_DIR / "api_keys.json"

# Dove si cerca il file scaricato da Google Cloud. Google lo chiama
# "client_secret_<numero>.apps.googleusercontent.com.json": si accettano
# anche quei nomi, per non obbligare a rinominarlo a mano — che è il
# passaggio in cui si sbaglia cartella.
NOMI_ACCETTATI = ("calendar_client.json", "client_secret*.json")


class _Callback(http.server.BaseHTTPRequestHandler):
    code: str | None = None
    error: str | None = None

    def do_GET(self):  # noqa: N802 - nome imposto da BaseHTTPRequestHandler
        parsed = urllib.parse.urlparse(self.path)
        if not parsed.path.startswith("/callback"):
            self.send_response(404)
            self.end_headers()
            return
        params = urllib.parse.parse_qs(parsed.query)
        _Callback.code = (params.get("code") or [None])[0]
        _Callback.error = (params.get("error") or [None])[0]

        esito = ("Autorizzazione completata. Puoi chiudere questa scheda."
                 if _Callback.code else
                 f"Autorizzazione negata: {_Callback.error}")
        pagina = (
            "<!doctype html><meta charset='utf-8'>"
            "<body style='background:#000;color:#fff;font:15px monospace;"
            "display:flex;align-items:center;justify-content:center;height:100vh'>"
            f"<p>{esito}</p></body>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(pagina.encode("utf-8"))

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass          # niente rumore nel terminale


# ══════════════════════════════════════════════════════════════════════
#  Credenziali dell'applicazione
# ══════════════════════════════════════════════════════════════════════

def _file_scaricato() -> Path | None:
    """Il JSON delle credenziali, dove Google l'ha lasciato."""
    for schema in NOMI_ACCETTATI:
        for cartella in (CONFIG_DIR, Path(__file__).resolve().parent):
            trovati = sorted(cartella.glob(schema))
            if trovati:
                return trovati[0]
    return None


def _leggi_credenziali(percorso: Path) -> tuple[str, str] | None:
    """Estrae client_id e client_secret dal file di Google.

    Il file contiene una voce "installed" per i client desktop e "web"
    per quelli web: si accettano entrambe, ma la seconda non ha un
    redirect su 127.0.0.1 e il collegamento non funzionerebbe. Meglio
    dirlo qui che far fallire il browser dopo.
    """
    try:
        dati = json.loads(percorso.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"\n  Non riesco a leggere {percorso.name}: {e}")
        return None

    voce = dati.get("installed") or dati.get("web") or {}
    cid = str(voce.get("client_id") or "").strip()
    segreto = str(voce.get("client_secret") or "").strip()
    if not cid or not segreto:
        print(f"\n  In {percorso.name} non trovo client_id e client_secret.")
        return None
    if "installed" not in dati:
        print("\n  ⚠️  Questo è un client di tipo «Web», non «Desktop».")
        print("     Il collegamento non funzionerebbe: il redirect su")
        print("     127.0.0.1 non è previsto per quel tipo.")
        print("     Rifai il passo 4 scegliendo «Applicazione desktop».")
        return None
    return cid, segreto


def _salva_credenziali(cid: str, segreto: str) -> bool:
    """Le mette in config/api_keys.json, dove il resto del progetto le legge."""
    try:
        attuale = json.loads(API_KEYS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"\n  Manca {API_KEYS}.\n"
              "  È lì che V.O.I.D. tiene la chiave Gemini: se l'hai "
              "spostato, rimettilo a posto e rilancia.")
        return False
    except Exception as e:
        # Non si sovrascrive un file che non si è riusciti a leggere:
        # perdere la chiave Gemini e la password di Gmail per un errore
        # di battitura in fondo al file sarebbe un pessimo scambio.
        print(f"\n  {API_KEYS.name} non è leggibile ({e}).")
        print("  Non lo tocco: sistemalo a mano e rilancia.")
        return False

    if not isinstance(attuale, dict):
        print(f"\n  {API_KEYS.name} non contiene un oggetto JSON.")
        return False

    # Il client_id nel JSON, il segreto in .env (vedi config.SEGRETI).
    attuale["google_client_id"] = cid
    attuale.pop("google_client_secret", None)
    API_KEYS.write_text(json.dumps(attuale, indent=2), encoding="utf-8")
    from config import salva_segreto
    salva_segreto("google_client_secret", segreto)
    return True


def _manca_qualcosa() -> int:
    print("\n  Manca ancora qualcosa, e non è una cosa da poco.\n")
    print("  Serve un progetto su Google Cloud con la Google Calendar API")
    print("  attiva, e un client OAuth di tipo «Applicazione desktop».")
    print("  I passi completi sono in cima a questo file; in breve:\n")
    print("    1. https://console.cloud.google.com → nuovo progetto")
    print("    2. Schermata di consenso OAuth → ambiti calendar.events e")
    print("       calendar.readonly → poi PREMI «PUBBLICA APP»")
    print("       (senza, il collegamento scade ogni 7 giorni)")
    print("    3. Libreria → abilita «Google Calendar API»")
    print("    4. Credenziali → ID client OAuth → Applicazione desktop")
    print("       → Scarica JSON")
    print(f"    5. metti il file scaricato in  {CONFIG_DIR.name}/calendar_client.json\n")
    print("  Poi rilancia:  python setup_calendar.py\n")
    return 1


# ══════════════════════════════════════════════════════════════════════

def main() -> int:
    print("=" * 64)
    print("  COLLEGAMENTO DI GOOGLE CALENDAR A V.O.I.D.")
    print("=" * 64)

    if not client_id() or not client_secret():
        scaricato = _file_scaricato()
        if scaricato is None:
            return _manca_qualcosa()
        print(f"\n  Uso le credenziali da: {scaricato.name}")
        lette = _leggi_credenziali(scaricato)
        if lette is None:
            return 1
        cid, segreto = lette
        if not _salva_credenziali(cid, segreto):
            return 1
        print(f"  ✅ Salvate in {API_KEYS.name} "
              f"(client …{cid[-24:]})")
        print(f"     Puoi anche cancellare {scaricato.name}: non serve più.")

    parametri = {
        "client_id": client_id(),
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        # Senza access_type=offline Google non manda il token di rinnovo,
        # e V.O.I.D. resterebbe collegato un'ora esatta. Senza
        # prompt=consent non lo rimanda alla seconda autorizzazione,
        # quindi un rilancio dello script sembrerebbe riuscito senza
        # esserlo.
        "access_type": "offline",
        "prompt": "consent",
    }
    url = AUTH_URL + "?" + urllib.parse.urlencode(parametri)

    server = http.server.HTTPServer(("127.0.0.1", PORT), _Callback)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    print(f"\n  Apro il browser. Se non si apre, incolla questo indirizzo:\n\n  {url}\n")
    print("  Se compare «Google non ha verificato questa app», è normale:")
    print("  è la tua, non è pubblica.  Avanzate → Vai a V.O.I.D. (non sicuro).\n")
    webbrowser.open(url)

    print("  In attesa dell'autorizzazione...")
    scadenza = time.time() + 180
    while _Callback.code is None and _Callback.error is None:
        if time.time() > scadenza:
            server.shutdown()
            print("\n  Tempo scaduto. Rilancia lo script.")
            return 1
        time.sleep(0.2)
    server.shutdown()

    if _Callback.error:
        print(f"\n  Autorizzazione negata: {_Callback.error}")
        return 1

    r = requests.post(TOKEN_URL, data={
        "grant_type": "authorization_code",
        "code": _Callback.code,
        "redirect_uri": REDIRECT_URI,
        "client_id": client_id(),
        "client_secret": client_secret(),
    }, timeout=20)

    if r.status_code != 200:
        print(f"\n  Google ha rifiutato lo scambio del codice ({r.status_code}).")
        print(f"  {r.text[:300]}")
        print("\n  Quasi sempre è una delle due:")
        print("  · il client è di tipo «Web» invece di «Applicazione desktop»")
        print("  · la Google Calendar API non è abilitata su quel progetto")
        return 1

    tok = r.json()
    tok["expires_at"] = time.time() + int(tok.get("expires_in", 3600)) - 60
    save_tokens(tok)

    if not tok.get("refresh_token"):
        # Non è un fallimento rumoroso ma è un problema serio: senza
        # rinnovo V.O.I.D. funziona un'ora e poi si scollega.
        print("\n  ⚠️  Google non ha mandato il token di rinnovo.")
        print("     V.O.I.D. funzionerà per un'ora e poi si scollegherà.")
        print("     Su Google Cloud, nella schermata di consenso, premi")
        print("     «Pubblica app», poi rimuovi V.O.I.D. da")
        print("     myaccount.google.com → Sicurezza → App di terze parti")
        print("     e rilancia questo script.")

    if not is_linked():
        print("\n  Il token non risulta salvato in config/calendar_token.json.")
        return 1

    # Prova sul campo: si legge davvero dal calendario, così l'esito è
    # certo. Non si scrive niente.
    print("\n  Provo a leggere il calendario...")
    esito = stato()

    if esito.get("errore"):
        print(f"\n  ⚠️  Autorizzato, ma la lettura non riesce:\n\n  {esito['errore']}\n")
        return 1

    print(f"\n  ✅ Collegato all'agenda «{esito.get('calendario') or '?'}».")
    if esito.get("prossimo"):
        print(f"     Prossimo impegno: {esito['prossimo']}")
    else:
        print("     Non c'è nessun impegno in programma: sembra vuota.")

    print("\n  Ora puoi dire a V.O.I.D. cose come:")
    print('    "che impegni ho domani?"        "segnami dentista giovedì alle 15"')
    print('    "cosa ho la settimana prossima?" "sposta la riunione alle 16"')
    print('    "quando era la visita?"          "cancella la cena di sabato"')
    print()
    print("  V.O.I.D. non cancella niente senza prima rileggerti l'impegno")
    print("  e aspettare che tu dica sì.\n")
    print("  Per revocare l'accesso: myaccount.google.com → Sicurezza →")
    print("  App di terze parti → V.O.I.D. → Rimuovi accesso.")
    print("  (Se lo fai, e lo rifarai, prima cancella")
    print(f"  {TOKEN_FILE.relative_to(TOKEN_FILE.parent.parent)})\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n  Annullato.")
        sys.exit(1)
