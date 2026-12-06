# V.O.I.D.

Un assistente vocale personale per Windows, in italiano e in tempo reale. Si chiama con **«ok void»**, risponde a voce, guarda lo schermo quando glielo si chiede e fa le cose sul computer: apre programmi, cerca sul web e fra i file, legge la posta e l'agenda, segue il registro di scuola, fa i compiti di matematica e di latino dal libro aperto, ricorda quello che gli si dice.

La voce passa dalla Live API di Google Gemini (audio in streaming, nessuna sintesi vocale in mezzo); tutto il resto — il riconoscimento di «ok void», la memoria, il diario delle conversazioni, l'indice dei file, il testo letto nelle immagini — resta sul computer.

---

## Cosa sa fare

| | |
|---|---|
| **Parlare** | Dopo «ok void» ascolta, risponde e resta in ascolto per la domanda dopo, senza doverlo richiamare. Esc lo interrompe a metà frase. |
| **Il computer** | Apre programmi e siti, regola volume e luminosità, scrive testo (accenti compresi), clicca, scorre, gestisce finestre, sfondo e file sul desktop; alleggerisce Windows con modifiche che si possono annullare. |
| **Vedere** | Guarda lo schermo o la webcam quando glielo si chiede, e la stessa voce descrive quello che vede. |
| **Cercare** | Sul web (notizie, prezzi, confronti, ricerche approfondite) e fra i file: dal contenuto, dal nome, dalla data, dal sito da cui sono stati scaricati, anche dal testo scritto negli screenshot; trova i file più pesanti e i doppioni. |
| **Ricordare** | Salva i fatti che gli si dicono («ricordati che…») e le correzioni sul suo modo di fare, e li usa nelle conversazioni dopo. |
| **Posta e agenda** | Legge e cerca la posta di Gmail, la manda; legge, crea, sposta e cancella gli impegni di Google Calendar. |
| **Scuola** | Voti, medie, compiti e verifiche dal registro ClasseViva, e «quanto devo prendere per avere 7»; dice da sé i voti nuovi. Fa i compiti di matematica e di latino dal libro aperto nel lettore (laZ Ebook, HUB Young), con ogni passaggio controllato, e prepara verifiche simulate con le soluzioni. |
| **Altro** | Spotify, YouTube, meteo, voli, promemoria, timer, traduzioni, riassunti di video e pagine, messaggi, aggiornamento dei giochi di Steam ed Epic, le vendite su itch.io, un controllo remoto dal telefono e una porta su Discord. |

**Quello che non si disfa chiede un sì a voce**: mandare una mail o un messaggio, cancellare un impegno, chiudere un programma, spegnere il computer, eseguire un programma. Il sì lo deve dire l'utente al microfono (o scriverlo nella casella del telefono): il modello non può darselo da solo.

---

## Cosa serve

| | |
|---|---|
| **Sistema** | Windows 10 o 11 |
| **Python** | 3.12 o più recente |
| **Microfono** | sì, e cuffie o casse |
| **Chiave** | una chiave API di Google Gemini (gratuita su Google AI Studio) |

---

## Installazione

```bash
python -m venv venv
venv\Scripts\python.exe setup.py
venv\Scripts\python.exe main.py
```

`setup.py` installa le librerie di `requirements.txt`, i browser che V.O.I.D. pilota (Playwright) e il modello offline che riconosce «ok void» (~41 MB); senza quel modello V.O.I.D. funziona lo stesso, ma resta sempre in ascolto. Al primo avvio chiede la chiave di Gemini e la salva in `.env`.

Il tasto in basso a destra dell'HUD crea il collegamento sul desktop, con l'icona di V.O.I.D. e senza finestra di console (il registro finisce in `logs/void.log`).

### Collegamenti facoltativi

Ognuno ha il suo programma, da lanciare una volta. I segreti vanno in `.env`, le impostazioni in `config/api_keys.json`: tutti e due restano sul computer e fuori da git.

| | |
|---|---|
| Spotify | `setup_spotify.py` |
| Gmail | `setup_gmail.py` (con una password per le app) |
| Google Calendar | `setup_calendar_bridge.py` (consigliato, senza Google Cloud) oppure `setup_calendar.py` |
| ClasseViva | `setup_classeviva.py` |
| itch.io | `setup_itch.py` |
| Discord | il token del bot in `.env` (vedi `.env.example`) |

---

## Uso

- **«ok void»**, poi la domanda. Finita la risposta, per qualche secondo si può continuare senza richiamarlo.
- **Esc** lo interrompe; **F4** spegne il microfono; **F3** accende la modalità umana (il volto al posto della sfera, ascolto sempre aperto); **F2** mostra il QR del controllo remoto; **F11** schermo intero.
- Nella casella in basso si può anche scrivere. Comandi: `/remote`, `/mute`, `/clear`, `/umano`.
- I file trascinati sulla finestra (PDF, immagini, Word, audio, video…) li legge e poi risponde alle domande su di loro.
- L'ingranaggio in alto a destra toglie e rimette le parti dell'HUD.

---

## Per chi lo modifica

| | |
|---|---|
| Tutte le prove | `venv\Scripts\python.exe run_tests.py` |
| Solo alcune | `venv\Scripts\python.exe run_tests.py nome` |
| Lint | `venv\Scripts\python.exe -m ruff check .` |
| Tipi | `venv\Scripts\python.exe -m pyright` |
| Ambiente reale (microfono, sensori, voce) | `venv\Scripts\python.exe controlla_tutto.py` |

Le prove non usano la rete e non scrivono mai nei file veri del programma: `run_tests.py` lo controlla. Le regole del progetto sono in `CLAUDE.md`; le decisioni prese, con il perché, in `docs/`.

```
main.py           la sessione con Gemini Live: audio, strumenti, connessioni
ui.py             l'HUD (PySide6)
actions/          uno strumento per capacità, quelli che Gemini chiama
core/             i pezzi condivisi: prompt, «ok void», microfono, conferme, diario, lezioni
memory_db.py      la memoria, su SQLite
dashboard/        il controllo remoto dal telefono
discord_bot/      la porta su Discord
bench/            le misure di avvio, latenza, CPU e memoria
```

---

## I dati

Restano sul computer, fuori da git: la memoria (`abyss_vii_memory.db`), il diario delle conversazioni (`memory/conversazioni.db`), il registro (`logs/`), il testo letto nelle immagini (`.cache/testo_immagini.db`), le chiavi (`.env`). A Gemini va quello che serve alla conversazione: la voce dopo «ok void», le immagini chieste, i risultati degli strumenti, i ricordi nel prompt.

---

Licenza: MIT (vedi il file LICENSE)
