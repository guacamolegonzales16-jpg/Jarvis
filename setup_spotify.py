"""
setup_spotify.py
-----------------
Collega Spotify a V.O.I.D. Da lanciare una volta sola.

    python setup_spotify.py

Serve un Client ID gratuito:
  1. vai su https://developer.spotify.com/dashboard e accedi
  2. "Create app": nome e descrizione a piacere
  3. come Redirect URI metti ESATTAMENTE   http://127.0.0.1:8888/callback
  4. spunta "Web API", salva, e copia il Client ID

Poi lancia questo script: chiede il Client ID (lo salva in
config/api_keys.json come "spotify_client_id"), apre il browser, autorizzi,
e finisce lì. Il token viene salvato in config/spotify_token.json, che è
escluso da git.

Dal 2026 l'app creata così (in "modalità sviluppo") funziona solo se chi
l'ha creata ha Spotify Premium, e va autorizzata con lo stesso account.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import re
import secrets
import sys
import threading
import time
import urllib.parse
import webbrowser

import requests

from actions.spotify_control import (
    AUTH_URL,
    REDIRECT_URI,
    SCOPES,
    TOKEN_FILE,
    TOKEN_URL,
    client_id,
    save_tokens,
)
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

PORT = 8888


def _pkce() -> tuple[str, str]:
    """Coppia verifier/challenge per PKCE.

    PKCE evita di dover mettere un client secret dentro un programma che
    gira sul PC dell'utente, dove segreto non sarebbe comunque.
    """
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).decode().rstrip("=")
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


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


def _chiedi_client_id() -> str:
    """Il Client ID incollato, o "" se non sembra uno: 32 cifre esadecimali."""
    try:
        testo = input("  Client ID: ").strip()
    except EOFError:
        return ""
    return testo if re.fullmatch(r"[0-9a-fA-F]{32}", testo) else ""


def main() -> int:
    print("=" * 64)
    print("  COLLEGAMENTO DI SPOTIFY A V.O.I.D.")
    print("=" * 64)

    cid = client_id()
    if not cid:
        print("\n  Manca il Client ID.\n")
        print("  1. https://developer.spotify.com/dashboard  ->  Create app")
        print(f"  2. Redirect URI, esattamente:  {REDIRECT_URI}")
        print("  3. spunta 'Web API' e salva")
        print("  4. copia il Client ID e incollalo qui sotto\n")
        cid = _chiedi_client_id()
        if not cid:
            print("  Nessun Client ID valido: rilancia lo script quando ce l'hai.")
            return 1
        # Non e' un segreto (con PKCE il segreto non serve): sta fra le
        # impostazioni, scritto come tutte le altre (config.salva_impostazioni).
        from config import salva_impostazioni
        salva_impostazioni({"spotify_client_id": cid})
        print("  Salvato in config/api_keys.json.")

    verifier, challenge = _pkce()
    stato = secrets.token_urlsafe(16)
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": cid,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
        "state": stato,
    })

    server = http.server.HTTPServer(("127.0.0.1", PORT), _Callback)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    print(f"\n  Apro il browser. Se non si apre, incolla questo indirizzo:\n\n  {url}\n")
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
        "client_id": cid,
        "code_verifier": verifier,
    }, timeout=20)

    if r.status_code != 200:
        print(f"\n  Spotify ha rifiutato lo scambio del codice ({r.status_code}).")
        print(f"  {r.text[:300]}")
        print(f"\n  Controlla che il Redirect URI dell'app sia esattamente:\n  {REDIRECT_URI}")
        return 1

    tok = r.json()
    tok["expires_at"] = time.time() + int(tok.get("expires_in", 3600)) - 60
    save_tokens(tok)

    # Prova sul campo: si chiede il profilo, così l'esito è certo.
    try:
        me = requests.get(
            "https://api.spotify.com/v1/me",
            headers={"Authorization": f"Bearer {tok['access_token']}"},
            timeout=15,
        ).json()
        nome = me.get("display_name") or me.get("id", "?")
        # Dal 2026 Spotify non dice piu' il tipo di account alle app in
        # modalita' sviluppo: se il profilo risponde, chi ha creato l'app ha
        # Premium (vedi spotify_control.tipo_account).
        prodotto = me.get("product") or "premium"
        print(f"\n  ✅ Collegato come {nome} (account {prodotto}).")
        if prodotto != "premium":
            print("\n  Attenzione: senza Premium, Spotify non consente di")
            print("  controllare la riproduzione via API. Ricerca e lettura di")
            print("  cosa sta suonando funzionano lo stesso.")
    except Exception:
        print("\n  ✅ Token salvato.")

    print(f"\n  Salvato in {TOKEN_FILE.relative_to(TOKEN_FILE.parent.parent)}")
    print("  (escluso da git: la tua autorizzazione resta sul tuo PC)")
    print("\n  Ora puoi dire a V.O.I.D. cose come:")
    print('    "metti i Pink Floyd"        "alza il volume al 40"')
    print('    "cosa sta suonando?"        "salva questa canzone"')
    print('    "prossima traccia"          "metti in coda Comfortably Numb"')
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n  Annullato.")
        sys.exit(1)
