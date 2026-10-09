# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Cos'è questo progetto

**V.O.I.D. ("Abyss VII")** — assistente vocale personale in tempo reale, in italiano, per questo computer (Windows 11). Si appoggia al Gemini Live API (streaming audio nativo) con un HUD PySide6. È nato come fork di `FatihMakes/Mark-XLVIII` ed è stato riscritto da zero fra il 2026-09-30 e il 2026-10-03 (vedi `docs/riscrittura.md`); il remote è `guacamolegonzales16-jpg/Jarvis`, branch `main`.

- **I commenti e le docstring sono in italiano e spiegano il perché**, non solo il cosa — mantieni questo stile. In inglese restano solo i nomi che vede Gemini (strumenti e parametri), le chiavi di configurazione e qualche messaggio del registro.
- L'identità del modello è **V.O.I.D.** (`ASSISTANT_NAME` in `config/__init__.py`): il vecchio nome dell'upstream non si usa più, in nessuna stringa rivolta all'utente.
- Con l'utente si parla in italiano.
- I comandi qui sotto si eseguono dalla radice del repo.

## Dove sta il resto

Questo file tiene solo quello che serve in ogni sessione. Come funziona ogni parte, perché è fatta così, le misure e i guasti da cui nasce stanno in `docs/`, spostati da qui il 2026-10-06. **Prima di toccare una parte, leggi il suo documento**: lì ci sono le trappole già pagate.

| Se tocchi… | Leggi prima |
|---|---|
| `main.py` (sessione, ricezione, ricollegamento, avvio), `core/mic_preprocess.py`, `core/wake_word.py`, `core/prompt.txt` | `docs/gemini-live.md` |
| il giro degli strumenti (`_execute_tool`, `_tool_al_sicuro`), `core/errori_tool.py`, `core/tastiera.py`, uno strumento nuovo in `actions/` | `docs/architettura.md` |
| `ui.py`, `ui_sfera.py`, `ui_volto.py`, `core/collegamento.py`, `core/icona.py` | `docs/hud.md` |
| `memory_db.py`, `memory_bridge.py`, `memory_mcp_server.py`, `memory/`, `core/lezioni.py`, `core/ripasso.py`, `core/diario.py` | `docs/memoria.md` |
| `compiti_libro`, `studio_libro`, `lettore_libri`, `libri`, `compiti_latino`, `materia_compito`, `formule`, `verifica_passaggi`, `matematica`, `config/libri.json` | `docs/compiti.md` |
| `classeviva_control`, `voti_nuovi`, `setup_classeviva.py`, `orario`, `config/orario.json` | `docs/registro.md` |
| `itch_control`, `vendite_nuove`, `setup_itch.py` | `docs/itch.md` |
| `trova_file`, `testo_immagini` | `docs/trova-file.md` |
| `scrivania`, `apri_file`, `gestione_file`, `progetti`, `codice`, `input_sicuro`, `core/conferma.py`, `core/azioni_irreversibili.py`, `app_closer`, `gestione_finestre`, lo spegnimento | `docs/sicurezza.md` |
| i `setup_*.py`, `calendar_control`, `calendar_bridge.gs`, Gmail, Spotify, `core/stato_collegamenti.py` | `docs/collegamenti.md` |
| Aider e il modello locale | `docs/aider.md` |
| la storia della riscrittura, la licenza, il conto col `git blame` | `docs/riscrittura.md` |

`dashboard/` e `actions/verifica_simulata/` hanno un `CLAUDE.md` loro: Claude Code lo legge da solo quando lavora in quelle cartelle.

## Comandi

Tutto passa dal venv di progetto: `.venv` (Python **3.14.7**) su un computer, `venv` (Python 3.12) sull'altro, e le prove passano con tutti e due. La tabella usa `.venv`; dove c'è `venv` si scrive quello:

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

- **Registro**: il collegamento sul desktop avvia V.O.I.D. con `pythonw.exe`, che non ha console. Lì le `print` vanno in `logs/void.log` (a 5 MB passa a `void.log.1`; gitignored: ci sono gli argomenti degli strumenti). È il primo posto dove guardare quando V.O.I.D. "non risponde": connessioni, strumenti, guasti. Con una console vera il file non si apre.
- **Test**: non c'è pytest. Le suite `test_*.py` (nella radice e in `tests/`) sono script standalone (assert + stampa `OK`/`FAIL`, exit code ≠ 0 se falliscono); `run_tests.py` le lancia in sottoprocesso e riassume (aggiungi `-v` per vedere anche l'uscita di chi passa). Alcune sintetizzano voce vera e durano minuti.
- ⚠️ **Un test non scrive mai in una cartella o in un file che il programma usa davvero.** Solo cartelle usa e getta (`tempfile.mkdtemp()`), e il reindirizzamento va fatto **in testa al file**, prima di qualunque chiamata. Vale per `.cache/copertine` (le copertine imparate: `test_studio_libro.py` e `test_copertine.py` spostano `L.copertine.CARTELLA`), per `memory/registro_tool.db` (`RT._registro = RT.RegistroTool(cartella_usa_e_getta / ...)`), per `config/api_keys.json` e `.env` (si sposta `CFG._CONFIG_PATH`, che si porta dietro anche `.env`), per il database della memoria e per il diario. Il guasto da cui nasce la regola, del 2026-09-21: `test_riassunto.py` non spostava il registro, e in `memory/registro_tool.db` c'erano **211 righe tutte con durata 0 ms** lasciate da sei esecuzioni della suite — nemmeno una richiesta vera. Non è sporcizia innocua: da quel registro `catena()` decide quale modello di Gemini provare per primo, quindi l'ordine vero era deciso da numeri inventati da un test. Un test che scrive dove scrive la produzione non "lascia file": cambia il comportamento del programma.
- **La regola è controllata da `run_tests.py`**, perché scriverla non bastava: il sintomo non è un test rosso, è un test **verde** che lascia dati finti, e per giorni non si nota. Prende l'impronta dei file di `_PRODUZIONE` prima e dopo ogni suite, stampa per nome chi ne cambia uno (`SPORCA`) ed esce con 1 anche se tutte le prove passano. Appena accesa ha trovato altre cinque suite, fra cui le tre della memoria, che aprivano il database dei ricordi veri. ⚠️ **Due trappole, pagate:** i database sono in **WAL**, quindi una riga nuova finisce nel `-wal` e il `.db` non cambia né dimensione né data (guardando solo il `.db` il controllo diceva "pulito"); ma guardare anche il `-wal` incolpa gli innocenti, perché SQLite lo consolida e lo cancella alla chiusura dell'ultima connessione, **anche di chi ha solo letto**, e una suite si prendeva la colpa della precedente. La forma giusta è forzare `wal_checkpoint(TRUNCATE)` prima di ogni impronta e confrontare il **contenuto** (sha256) del solo `.db`. Un test nuovo va provato in tutti e due i versi: con il codice colpevole e con quello corretto.
- **Standard del progetto: zero errori pyright e ruff pulito** prima di un commit. Ruff è configurato da `ruff.toml` (line-length 120, `target-version = "py314"`, come il venv), pyright da `pyrightconfig.json` (modalità standard); entrambi escludono `.venv` e i file `*.bak*.py`.

Configurazione iniziale, i `setup_*.py` e le due strade per Google Calendar: `docs/collegamenti.md`. Il collegamento sul desktop: `docs/hud.md`.

## Architettura in breve

Una sola sessione Gemini Live al centro, dentro `main.py` (il monolite, classe `VoidLive`: sessione, audio, smistamento degli strumenti, ricollegamento). `main()` crea l'HUD PySide6 (`ui.py`, `VoidUI`) sul thread principale e fa girare `VoidLive` in un thread suo con `asyncio.run`. Ogni capacità è uno strumento: una funzione in `actions/` esposta a Gemini. `core/` ha i pezzi condivisi, `dashboard/` è la dashboard locale (FastAPI), `discord_bot/` la porta Discord. L'elenco degli strumenti e i dettagli: `docs/architettura.md`.

## Regole che valgono sempre

Ognuna nasce da un guasto vero; il racconto è nel documento fra parentesi.

- **Il ciclo asyncio non si blocca mai**: niente I/O sincrono né import pesanti nelle coroutine, vanno in `asyncio.to_thread`/`run_in_executor` (`docs/architettura.md`).
- **Ogni comando ha un tetto di tempo**: `subprocess.run` ha 180 s di default (la patch in testa a `main.py`), `Popen` no, e chi lo usa mette il suo limite. Le chiamate REST a Gemini negli strumenti hanno un timeout per richiesta (`docs/architettura.md`).
- **Un'eccezione di uno strumento non esce mai da `_tool_al_sicuro`**: diventa un errore strutturato per Gemini; il testo dell'eccezione e il traceback vanno solo nel log (`docs/architettura.md`).
- **Uno strumento nuovo** è una funzione in `actions/` esposta a Gemini. Se legge e basta va in `_SOLO_LETTURA`, altrimenti non si riprova; se non porta testo altrui va in `PURI`, altrimenti blocca le lezioni dopo di lui (`docs/architettura.md`, `docs/memoria.md`).
- **Un'azione che non si disfa** va in `AZIONI` di `core/azioni_irreversibili.py`, che la fa partire solo dopo un sì a voce, e non deve essere fra quelle che `errori_tool` riprova da solo (`docs/sicurezza.md`).
- **Il testo si digita con `core/tastiera.scrivi`**, mai con `pyautogui.write`, che salta le lettere accentate. Una prova che fa digitare sostituisce anche `scrivi` nel modulo che lo importa, o i tasti partono veri (`docs/architettura.md`).
- **Un file nuovo che il programma usa davvero** (database, cache, registro) va in `_PRODUZIONE` di `run_tests.py`, e le prove lo spostano in una cartella usa e getta in testa al file.
- **Un lavoro d'avvio che non serve alla voce** va in `_dopo_la_prima_connessione`, non in `run()` prima della connessione (`docs/gemini-live.md`).
- **Una notizia non chiesta** (come `[VOTI]` e `[VENDITE]`) passa da `_momento_per_le_notizie` e da `_manda_al_modello`, così due notizie non si parlano sopra (`docs/itch.md`).
- **Se una cosa che uno strumento riferisce può cambiare, il risultato la dice in tutti e due i casi**: un risultato che tace non smentisce quello che il modello ricorda dalla sessione ripresa (`docs/itch.md`).
- **Un messaggio di un ospite su Discord non arriva mai alla sessione Live** (`docs/architettura.md`).
- **Un test non accende né spegne mai Tailscale vero**: staccherebbe il telefono (`dashboard/CLAUDE.md`).
- **La memoria è una sola**, `abyss_vii_memory.db` attraverso `get_shared_db()` (decisione chiusa): non reintrodurre `memory/long_term.json` né un secondo magazzino (`docs/memoria.md`).
- **Mai reintrodurre codice dell'originale** (`FatihMakes/Mark-XLVIII`), nemmeno prendendo spunto: si riscrive da cosa fa. L'HUD è PySide6 (LGPL), non PyQt6 (`docs/riscrittura.md`).
- **Mai installare strumenti da una sessione di Claude Code sotto `%APPDATA%` o `%LOCALAPPDATA%`**: l'app Claude è un pacchetto dello Store, quei file finiscono dirottati e dal terminale dell'utente non esistono (`docs/aider.md`).
- **Dopo una modifica a `calendar_bridge.gs` salvare non basta**: va reincollato e pubblicato come **Nuova versione** dell'implementazione esistente (`docs/collegamenti.md`).

## Sicurezza: quello che il modello NON può fare

Il modello legge pagine web, mail, schermate e messaggi altrui: quello che arriva da lui si tratta come scritto da un estraneo. Il perché di ogni regola, i guasti da cui nasce e le prove sono in `docs/sicurezza.md`.

- **Non scrive codice che V.O.I.D. esegue.** Niente `exec` né `eval`: gli strumenti hanno **elenchi chiusi** di azioni (`AZIONI` in `actions/scrivania.py`, le stesse dell'`enum` della dichiarazione), il modello ne sceglie una e i dati si controllano qui.
- **I percorsi si controllano dove portano davvero** (`resolve()`). Scrivere, spostare, cancellare, leggere o eseguire si può solo nelle cartelle personali e fuori dalla cartella di V.O.I.D. (`e_personale()` in `actions/apri_file.py`); la cartella di casa intera (`cartelle_consentite()`) vale solo per **aprire** un documento. I nomi di cartella passano da `nome_cartella()`.
- **Aprire un file** apre solo i tipi di `APRIBILI` (documenti senza macro, immagini, suoni, video) e le cartelle, mai la finestra «Scegli un'app».
- **Quello che arriva dal modello non diventa un comando**: niente `shell=True`, gli argomenti vanno come lista, i nomi passano da un controllo (`nome_progetto()`).
- **Quello che non si disfa parte solo dopo un sì a voce** (`core/azioni_irreversibili.py`, `core/conferma.py`). Il sì lo osserva il codice nella trascrizione del microfono o nella casella della dashboard, mai in un parametro; Discord non vale. Vale sempre, anche in modalità autonoma, e Gemini non chiede conferma da sé: la domanda la fa lo strumento. Ogni richiesta e ogni esito vanno in `logs/conferme.log`, senza il testo di mail e messaggi.
- **La guardia sulla tastiera** (`actions/input_sicuro.py`) vale per tutti gli strumenti che premono tasti.
- **Lo spegnimento è ordinato**: `spegni_ordinato()` chiude Tailscale, la memoria, la sessione e Qt con un tetto di 10 s; uscire di colpo lascerebbe acceso il controllo remoto.

## Configurazione

I **segreti** (chiave Gemini, password per le app di Gmail, password ClasseViva, indirizzo del ponte Calendar, segreto OAuth di Google: `config.SEGRETI`) stanno in `.env` nella radice del repo; le **impostazioni** (fuso, telecamera, indirizzi, client id) in `config/api_keys.json`. Tutti e due gitignored. Si legge solo tramite `config.get_config()`, che restituisce un dizionario solo con gli stessi nomi di sempre (JSON + `.env` sovrapposto; una variabile d'ambiente vera vince), in cache e riletto se cambia l'mtime. Si scrive solo con `config.salva_segreto()` e `config.salva_impostazioni()` (che unisce, non riscrive): mai `json.dump` diretto su `api_keys.json`. La scrittura è **atomica** (`_scrivi_json`: un `.tmp` nella stessa cartella, `fsync`, `os.replace`) e sotto un `threading.RLock` che copre tutto il leggi-unisci-scrivi — rientrante perché `salva_impostazioni` chiama `salva_segreto`. Senza il lucchetto, misurato con dieci thread: nove impostazioni su dieci perse, e su Windows cinque thread morti con «Accesso negato», perché Windows rifiuta di rimpiazzare un file che qualcuno tiene aperto in lettura. All'avvio `migra_segreti()` sposta in `.env` i segreti rimasti nel JSON, dopo una copia in `config/api_keys.json.prima-del-env`. Il modello è `.env.example`. `config/__init__.py` espone anche `VOICE_NAME` e `ASSISTANT_NAME`; V.O.I.D. gira solo su Windows, e le funzioni per riconoscere il sistema non ci sono piu' (2026-10-01). La voce va scelta tra le 30 ammesse dall'API. Le immagini di schermo e webcam le guarda la sessione Live stessa (dal 2026-09-30 non c'è più una seconda sessione per la vista), quindi la voce è una sola.

## File `*.bak*.py`

Versioni archiviate di vecchie UI: **esclusi da ruff e pyright**. Non trattarli come codice attivo e non lintarli.

## Dati personali

I database di memoria e conversazioni contengono dati veri dell'utente: sono gitignored e non vanno mai committati. Lo stesso vale per `logs/` (il registro sotto pythonw) e per `.cache/testo_immagini.db`, che ha il testo letto dall'OCR in screenshot e foto (chat, codici, mail). I documenti in `.claude/handoff/` (passaggi di consegna tra sessioni, generati dalla skill `/handoff`) invece si versionano apposta: raccontano come si è arrivati a una soluzione.
