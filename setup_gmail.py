"""
setup_gmail.py
---------------
Collega Gmail a V.O.I.D. Da lanciare una volta sola.

    python setup_gmail.py

Non serve creare niente su Google Cloud. Serve una password per le app,
che è una password diversa da quella normale dell'account e che Google
genera solo a chi ha attivato la verifica in due passaggi:

  1. vai su https://myaccount.google.com/security
  2. se "Verifica in due passaggi" è disattivata, attivala (serve il
     telefono): senza, Google non mostra proprio la voce del passo 3
  3. cerca "Password per le app" e creane una, chiamandola "V.O.I.D."
  4. Google mostra sedici lettere in quattro gruppi di quattro
  5. metti l'indirizzo in config/api_keys.json:

       "gmail_address": "tuo.indirizzo@gmail.com"

     e le sedici lettere in .env, nella cartella del progetto (i segreti
     stanno li', esclusi da git):

       GMAIL_APP_PASSWORD="abcd efgh ijkl mnop"

Poi lancia questo script: verifica davvero che la posta si apra e che
l'invio funzioni, e ti dice com'è andata.

Questo script non manda nessuna mail e non cambia niente nella casella.
"""

from __future__ import annotations

import sys

from actions.gmail_control import indirizzo, password, stato
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()


def _manca_qualcosa() -> int:
    print("\n  Manca ancora qualcosa.\n")
    print("  In config/api_keys.json l'indirizzo (le virgole contano):\n")
    print('    "gmail_address": "tuo.indirizzo@gmail.com",\n')
    print("  In .env, nella cartella del progetto, la password per le app:\n")
    print('    GMAIL_APP_PASSWORD="abcd efgh ijkl mnop"\n')
    print("  La password NON è quella con cui accedi a Gmail. È una")
    print("  password per le app, da sedici lettere, e si genera qui:\n")
    print("    https://myaccount.google.com/security")
    print("      → Verifica in due passaggi: deve essere ATTIVA")
    print("      → Password per le app → nome \"V.O.I.D.\"\n")
    print("  Senza la verifica in due passaggi quella voce non compare.")
    print("  Poi rilancia questo script.\n")
    return 1


def main() -> int:
    print("=" * 64)
    print("  COLLEGAMENTO DI GMAIL A V.O.I.D.")
    print("=" * 64)

    if not indirizzo() or not password():
        return _manca_qualcosa()

    print(f"\n  Indirizzo: {indirizzo()}")
    print(f"  Password per le app: {len(password())} caratteri", end="")
    if len(password()) != 16:
        print("  ← di solito sono 16: controlla di aver copiato tutto")
    else:
        print()

    print("\n  Provo ad aprire la posta e a collegarmi per l'invio...")
    esito = stato()

    if not esito.get("imap"):
        print(f"\n  ❌ La posta non si apre.\n\n  {esito.get('errore', '')}\n")
        print("  Se dice che l'accesso è stato rifiutato, quasi sempre è")
        print("  una password normale al posto di una password per le app:")
        print("  sono due cose diverse, e solo la seconda funziona qui.\n")
        return 1

    non_letti = esito.get("non_letti") or 0
    in_arrivo = esito.get("in_arrivo") or 0
    print(f"\n  ✅ Posta collegata: {in_arrivo} mail in arrivo, "
          f"{non_letti} non lette.")

    cartella = esito.get("cartella_tutti") or "?"
    print(f"  ✅ Cartella «Tutti i messaggi»: {cartella}")

    if esito.get("smtp"):
        print("  ✅ Invio collegato.")
    else:
        print(f"  ⚠️  L'invio non funziona: {esito.get('errore', '')}")
        print("      Si può leggere e cercare, ma non mandare mail.")

    print("\n  (Non ho mandato nessuna mail di prova: ne arriverebbe una")
    print("   vera. Il collegamento per l'invio l'ho verificato aprendo")
    print("   una connessione e autenticandomi, senza spedire niente.)")

    print("\n  Ora puoi dire a V.O.I.D. cose come:")
    print('    "che mail ho?"                  "leggimi la seconda"')
    print('    "ci sono mail non lette?"       "cerca le mail di Amazon"')
    print('    "mandale una mail a Mario"      "archivia questa"')
    print()
    print("  V.O.I.D. non manda mai una mail senza che tu gliela")
    print("  dettata: prima te la rilegge e aspetta il tuo sì.\n")
    print("  Per revocare l'accesso: myaccount.google.com → Sicurezza →")
    print("  Password per le app → elimina quella di V.O.I.D.\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n  Annullato.")
        sys.exit(1)
