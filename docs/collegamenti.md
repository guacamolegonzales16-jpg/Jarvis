# Configurazione iniziale e collegamenti

> Spostato da `CLAUDE.md` il 2026-10-06. Le regole che valgono sempre sono rimaste lì; qui c'è il resto: come funziona, perché è fatta così, le misure e i guasti da cui nasce.

- Configurazione iniziale (rara): `python setup.py` installa dipendenze, browser Playwright e modello wake-word; `setup_wakeword.py` scarica da solo il modello offline (~41 MB, va in `models/`, gitignored) — senza, V.O.I.D. resta sempre in ascolto invece di aspettare "ok void". `setup_spotify.py` collega Spotify; `setup_gmail.py` verifica la posta (IMAP/SMTP con password per le app, che sta in `.env`). `setup_classeviva.py` chiede in un terminale credenziali del registro (password al buio), entra davvero e le salva solo se l'accesso riesce (utente in `config/api_keys.json`, password in `.env`). `setup_itch.py` fa lo stesso con la chiave API di itch.io (al buio, provata, in `.env` come `ITCH_API_KEY`).

Google Calendar ha **due strade**, e `calendar_control.py` sceglie da sé guardando cosa trova configurato:

- **`setup_calendar_bridge.py`** (consigliata) — installa `calendar_bridge.gs` come web app dentro l'account Google dell'utente e ne salva l'indirizzo in `.env` (`CALENDAR_BRIDGE_URL`). Non passa da Google Cloud: niente progetto, niente carta di credito, niente schermata di consenso da pubblicare, niente token che scade dopo 7 giorni. L'indirizzo vale come una password (chi lo ha può leggere e cancellare il calendario), quindi vive solo in `.env`, con gli altri segreti.

- **`setup_calendar.py`** — OAuth 2.0 con un progetto su Google Cloud. È **gratuito** (Google: *"all standard use of the Google Calendar API is available at no additional cost"*), ma la console di Google Cloud propone la fatturazione e da lì si esce convinti che costi: è la ragione per cui esiste il ponte. Se si sceglie questa, la schermata di consenso va **pubblicata** ("In produzione"), altrimenti Google fa scadere il token di rinnovo ogni 7 giorni.

Le due finiscono nello stesso posto: `_api()` smista, e il ponte risponde con lo **stesso JSON dell'API ufficiale**, così date, elenchi, ricerca e messaggi d'errore non sanno quale delle due sia in uso.

⚠️ **Se si modifica `calendar_bridge.gs`, salvare non basta.** Il file nel repo è solo la copia sorgente: quella che risponde è l'implementazione installata dentro l'account Google dell'utente, ed è **congelata alla versione con cui è nata**. Dopo ogni modifica va reincollata (`setup_calendar_bridge.py` rimette il codice negli appunti) e poi pubblicata una **Nuova versione** dell'implementazione esistente — non una "Nuova implementazione", che cambierebbe l'indirizzo. Senza questo passaggio il repo dice una cosa e V.O.I.D. ne esegue un'altra, e il sintomo è un errore che parla d'altro: `Funzione script non trovata: doGet` quando il codice non è mai arrivato, `405` quando è il rimando ad essere seguito male.
