# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Cos'è questo progetto

**V.O.I.D. ("Mark XLVIII")** — assistente vocale personale in tempo reale, in italiano, per questo computer (Windows 11). Si appoggia al Gemini Live API (streaming audio nativo) con un HUD PyQt6. È un fork locale di `FatihMakes/Mark-XLVIII`; il remote è `guacamolegonzales16-jpg/Jarvis`, branch `main`.

- La UI e i log di rete ereditati dall'upstream sono in inglese/turco; **i commenti e le docstring scritti qui sono in italiano e spiegano il perché**, non solo il cosa — mantieni questo stile.
- L'identità del modello è **V.O.I.D.** (`ASSISTANT_NAME` in `config/__init__.py`): il vecchio nome dell'upstream non si usa più, in nessuna stringa rivolta all'utente.
- Con l'utente si parla in italiano.
- I comandi qui sotto si eseguono dalla radice del repo (`C:\Users\Alber\Desktop\jarvis\Jarvis`).

## Comandi

Tutto passa dal venv di progetto `.venv` (Python **3.14.7**; il readme che cita 3.11/3.12 è obsoleto):

| Cosa | Comando |
|---|---|
| Avvio app | `.venv\Scripts\python.exe main.py` |
| Verifica ambiente reale (microfono, sensori, modello vocale, Spotify — **non esegue azioni**) | `.venv\Scripts\python.exe controlla_tutto.py` |
| Tutti i test | `.venv\Scripts\python.exe run_tests.py` |
| Solo alcune suite (filtro sul nome) | `.venv\Scripts\python.exe run_tests.py wake` |
| Una singola suite | `.venv\Scripts\python.exe test_identity.py` |
| Lint | `.venv\Scripts\python.exe -m ruff check .` |
| Type check | `.venv\Scripts\python.exe -m pyright` |
| Misure (avvio, latenza, HUD, RAM/CPU, perdite) | vedi `bench/LEGGIMI.md` — es. `.venv\Scripts\python.exe bench\avvio_reale.py` |

- **Test**: non c'è pytest. Le suite `test_*.py` sono script standalone (assert + stampa `OK`/`FAIL`, exit code ≠ 0 se falliscono); `run_tests.py` le lancia in sottoprocesso e riassume (aggiungi `-v` per vedere anche l'uscita di chi passa). Alcune sintetizzano voce vera e durano minuti.
- **Standard del progetto: zero errori pyright e ruff pulito** prima di un commit. Ruff è configurato da `ruff.toml` (line-length 120, `target-version = "py312"`), pyright da `pyrightconfig.json` (modalità standard); entrambi escludono `.venv` e i file `*.bak*.py`.
- Configurazione iniziale (rara): `python setup.py` installa dipendenze, browser Playwright e modello wake-word; `setup_wakeword.py` scarica da solo il modello offline (~41 MB, va in `models/`, gitignored) — senza, V.O.I.D. resta sempre in ascolto invece di aspettare "ok void". `setup_spotify.py` collega Spotify; `setup_gmail.py` verifica la posta (IMAP/SMTP con password per le app, che sta in `.env`). `setup_classeviva.py` chiede in un terminale credenziali del registro (password al buio), entra davvero e le salva solo se l'accesso riesce (utente in `config/api_keys.json`, password in `.env`).

Google Calendar ha **due strade**, e `calendar_control.py` sceglie da sé guardando cosa trova configurato:

- **`setup_calendar_bridge.py`** (consigliata) — installa `calendar_bridge.gs` come web app dentro l'account Google dell'utente e ne salva l'indirizzo in `.env` (`CALENDAR_BRIDGE_URL`). Non passa da Google Cloud: niente progetto, niente carta di credito, niente schermata di consenso da pubblicare, niente token che scade dopo 7 giorni. L'indirizzo vale come una password (chi lo ha può leggere e cancellare il calendario), quindi vive solo in `.env`, con gli altri segreti.
- **`setup_calendar.py`** — OAuth 2.0 con un progetto su Google Cloud. È **gratuito** (Google: *"all standard use of the Google Calendar API is available at no additional cost"*), ma la console di Google Cloud propone la fatturazione e da lì si esce convinti che costi: è la ragione per cui esiste il ponte. Se si sceglie questa, la schermata di consenso va **pubblicata** ("In produzione"), altrimenti Google fa scadere il token di rinnovo ogni 7 giorni.

Le due finiscono nello stesso posto: `_api()` smista, e il ponte risponde con lo **stesso JSON dell'API ufficiale**, così date, elenchi, ricerca e messaggi d'errore non sanno quale delle due sia in uso.

⚠️ **Se si modifica `calendar_bridge.gs`, salvare non basta.** Il file nel repo è solo la copia sorgente: quella che risponde è l'implementazione installata dentro l'account Google dell'utente, ed è **congelata alla versione con cui è nata**. Dopo ogni modifica va reincollata (`setup_calendar_bridge.py` rimette il codice negli appunti) e poi pubblicata una **Nuova versione** dell'implementazione esistente — non una "Nuova implementazione", che cambierebbe l'indirizzo. Senza questo passaggio il repo dice una cosa e V.O.I.D. ne esegue un'altra, e il sintomo è un errore che parla d'altro: `Funzione script non trovata: doGet` quando il codice non è mai arrivato, `405` quando è il rimando ad essere seguito male.

## Architettura

Una sola sessione Gemini Live al centro, dentro `main.py` (il monolite: sessione, audio I/O, dispatch dei tool, riconnessione con backoff esponenziale, briefing di avvio).

- **All'import del modulo**, prima di qualunque altro codice, due monkey-patch globali su Windows: ogni `Popen` riceve `CREATE_NO_WINDOW` (zero finestre terminale) e ogni `subprocess.run`/`check_output` ha di default `timeout=180s` (`TIMEOUT_COMANDI_S`) — nessun comando di sistema può restare appeso e bloccare il pool di thread degli strumenti.
- `main()` crea la UI PyQt6 (`ui.py`, classe `VoidUI`) sul thread principale e avvia `VoidLive` in un thread daemon con `asyncio.run(...)`. L'audio è spezzato in chunk di ~50 ms perché l'interrupt (ESC o pulsante) sia quasi immediato; ESC arriva da Qt ma `interrupt()` lo esegue il ciclo asyncio (`call_soon_threadsafe`), e la voce va alla scheda da un thread tutto suo (`_uscita_audio`), non dal pool dei tool.
- **Il ciclo asyncio non si blocca mai.** Tutto gira lì (microfono verso Gemini, ricezione, riproduzione, dashboard, Discord): niente I/O sincrono né import pesanti dentro le coroutine — vanno in `run_in_executor`/`asyncio.to_thread`, import compresi. I tool girano **fuori** dal ciclo di ricezione (`_avvia_tool` → `_rispondi_ai_tool`): mentre lavorano V.O.I.D. continua a leggere trascrizioni, interruzioni e `tool_call_cancellation`; con il ciclo fermo sul tool il websocket smetteva di rispondere ai ping e cadeva ("1011 keepalive ping timeout"). Ogni tool ha un limite (`ATTESA_TOOL_S` = 60 s, `ATTESA_TOOL_LUNGO_S` = 300 s per `_TOOL_LUNGHI`); le chiamate REST a Gemini nei tool devono avere un timeout (in `web_search` è per richiesta: `GenerateContentConfig(http_options=HttpOptions(timeout=...))`, non nel client, che `client_genai` terrebbe uno per valore).
- **Sessione Live**: la Live API chiude ogni connessione dopo ~10 minuti. `_receive_audio` tiene l'ultimo `session_resumption_update` riprendibile e la connessione nuova riprende la stessa conversazione; dopo una fine normale (connessione durata ≥ 10 s, o `go_away`) si riconnette subito, l'attesa crescente resta per i guasti che si ripetono (`_attesa_prima_di_riconnettersi`). La compressione del contesto è stata provata e lasciata fuori (vedi il commit della ripresa).
- **Avvio**: modello del richiamo, nomi di Spotify e dashboard si preparano in parallelo alla connessione; finché il richiamo si carica V.O.I.D. è dormiente, non "sempre in ascolto". Il riconoscitore vosk si tocca solo dal thread del microfono: `reset()` chiede, `feed()` azzera.
- Gemini chiama come *tool* le funzioni di `actions/*.py`, una per capacità: `open_app`, `web_search` (Grounded + DDG in parallelo), `screen_processor` (visione schermo/webcam), `system_monitor` (CPU/RAM/GPU/temperature), `computer_settings`, `computer_control`, `pc_control` (tastiera/mouse/appunti), `pc_tweaks` (reversibili, con journal su `config/`), `spotify_control`, `youtube_video`, `browser_control`, `desktop`, `reminder` (programmazione OS nativa), `file_controller`/`file_processor`, `code_helper`, `dev_agent`, `game_updater`, `flight_finder`, `send_message`, `gmail_control` (posta: lettura, ricerca in sintassi Gmail, invio, archivia, cestina), `calendar_control` (agenda Google Calendar: legge, cerca, crea, sposta, cancella), `classeviva_control` (registro elettronico: voti, medie, compiti, verifiche — solo lettura, via l'API non pubblica dell'app ClasseViva), `riassunto` (riassume il video YouTube o la pagina aperta nel browser: legge l'indirizzo con UI Automation, i video li guarda Gemini dal link, il testo arriva a V.O.I.D. in sottofondo come messaggio `[RIASSUNTO]`), `compiti_libro` ("fammi i compiti di matematica per venerdì": consegna dal registro, esercizi letti dal libro Zanichelli aperto in laZ Ebook — guidata da `lettore_libri.py` guardando lo schermo, perché l'app Flutter non espone UI Automation e crasha con ShowWindow(SW_MAXIMIZE) —, risultato calcolato da `matematica` e confrontato con quello stampato sul libro, soluzioni in un Word in Documenti\V.O.I.D. Compiti; il libro non si scarica né si estrae. Il modello lo sceglie l'utente prima di cominciare: Gemini, oppure Claude Sonnet/Opus attraverso `claude_code.py`, che lancia Claude Code senza finestra sull'abbonamento Pro — niente API a consumo), `studio_libro` ("fammi il riassunto delle pagine di italiano per domani": pagine dal registro — scartando i "Latino: ..." scritti sotto la stessa materia —, fotografate da myBSmart con lo stesso `lettore_libri.py`, che ha un profilo `App` per lettore; appunti del modello scelto dall'utente in un Word in Documenti\V.O.I.D. Studio e a voce come messaggio `[STUDIO]`), `proactive`, `matematica` (calcolo con SymPy, verificato, disequazioni comprese), `conversazioni` (rileggere il passato). Le nuove capacità si aggiungono qui, come funzione esposta a Gemini.
- `core/` sono i pezzi condivisi: `prompt.txt` (personalità e regole di routing del modello), `wake_word.py` (vosk offline, "ok void"), `mic_preprocess.py` (PreRoll + autogain + `inizio_comando`, che decide da dove l'audio va a Gemini dopo il richiamo: da `ANTICIPO_RICHIAMO_S` prima, o da dopo la pausa se c'e'; si misura con `bench_trascrizione.py --richiamo`), `background.py` (`in_sottofondo`, tiene vivi i task fire-and-forget), `console.py` (`assicura_utf8`, da chiamare prima di qualunque print con emoji), `diario.py` (registro delle conversazioni). `dashboard/` è un dashboard HTTP locale opzionale (FastAPI/uvicorn, porta 8000). Da fuori casa il telefono la raggiunge con Tailscale Serve (`https://<pc>.ts.net` → 127.0.0.1:8000), ma **Tailscale resta spento finché non si collega il controllo remoto**: il tasto in basso a destra lo accende (e il QR punta all'indirizzo `.ts.net`), lo stesso tasto — che allora dice SCOLLEGA REMOTO — lo spegne, e si spegne anche all'avvio e alla chiusura di V.O.I.D. (`dashboard/tailscale.py`, riga di comando `tailscale up`/`down`, niente amministratore). `test_tailscale.py` usa un Tailscale finto: un test non deve mai accendere o spegnere quello vero, staccherebbe il telefono. `discord_bot/` è la porta Discord (py-cord, token in `.env`): il proprietario scrive al V.O.I.D. vero attraverso `chiedi_per_testo`; gli amici nel server scritto in `.env` parlano con la **modalità ospite** (`ospiti.py`), una richiesta Gemini di solo testo **senza strumenti e senza memoria**, con limiti di messaggi al giorno — un messaggio di un ospite non deve mai arrivare alla sessione Live.

## Memoria: una sola, su SQLite (decisione chiusa)

Dal 2026-09-09 il magazzino dei fatti è **unico**: il database SQLite `mark_xlviii_memory.db` (radice del repo, gitignored), gestito da `memory_db.py`.

- `MemoryDB` mappa `(category, key) → value` con timestamp, indice **FTS5** (fallback LIKE automatico se FTS5 non è compilato), WAL, thread-safe. **Una sola istanza per processo** via `get_shared_db()`; il percorso è assoluto (`default_db_path()`), mai relativo — un percorso relativo creava il file nella working directory e "faceva sparire" i ricordi.
- `memory/memory_manager.py` è rimasto come **vista a categorie** per il prompt di sistema (`identity, preferences, projects, relationships, wishes, notes` + "Other notes"); stessa forma annidata e stesse firme pubbliche di prima, ma legge e scrive nel DB. I valori sono troncati a 380 caratteri.
- I tool MCP `memory_set/get/search/delete` sono definiti in `memory_mcp_server.py` (FastMCP) e collegati in-process alla sessione Live da `memory_bridge.py` (`MemoryMCPBridge`, usato in main.py): stesso processo, stesso event loop, nessuna porta. Le loro dichiarazioni si tengono in `.cache/memoria_mcp.json` (impronta: sorgenti di server e bridge + versioni di fastmcp/mcp/google-genai/pydantic): dalla cache l'avvio non importa fastmcp, e il client MCP si apre alla prima chiamata di memoria.

Non reintrodurre il vecchio file JSON `memory/long_term.json` (archiviato come `.migrato`): la scelta "quale memoria tenere" è già stata fatta. Il diario delle conversazioni (`core/diario.py`, dati in `memory/conversazioni.db`) è **separato** dai fatti: è il registro di ciò che è stato detto, non una memoria di conclusioni.

## Configurazione

I **segreti** (chiave Gemini, password per le app di Gmail, password ClasseViva, indirizzo del ponte Calendar, segreto OAuth di Google: `config.SEGRETI`) stanno in `.env` nella radice del repo; le **impostazioni** (sistema operativo, fuso, telecamera, indirizzi, client id) in `config/api_keys.json`. Tutti e due gitignored. Si legge solo tramite `config.get_config()`, che restituisce un dizionario solo con gli stessi nomi di sempre (JSON + `.env` sovrapposto; una variabile d'ambiente vera vince), in cache e riletto se cambia l'mtime. Si scrive solo con `config.salva_segreto()` e `config.salva_impostazioni()` (che unisce, non riscrive): mai `json.dump` diretto su `api_keys.json`. All'avvio `migra_segreti()` sposta in `.env` i segreti rimasti nel JSON, dopo una copia in `config/api_keys.json.prima-del-env`. Il modello è `.env.example`. `config/__init__.py` espone `VOICE_NAME`, `ASSISTANT_NAME` e `is_windows()/is_mac()/is_linux()`. La voce va scelta tra le 30 ammesse dall'API e tenuta **identica** tra sessione Live e sessione vision (altrimenti V.O.I.D. cambia timbro quando descrive un'immagine).

## File `*.bak*.py`

Versioni archiviate di vecchie UI: **esclusi da ruff e pyright**. Non trattarli come codice attivo e non lintarli.

## Dati personali

I database di memoria e conversazioni contengono dati veri dell'utente: sono gitignored e non vanno mai committati. I documenti in `.claude/handoff/` (passaggi di consegna tra sessioni, generati dalla skill `/handoff`) invece si versionano apposta: raccontano come si è arrivati a una soluzione.
