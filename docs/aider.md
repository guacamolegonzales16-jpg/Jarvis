# Aider e il modello locale

> Spostato da `CLAUDE.md` il 2026-10-06. Le regole che valgono sempre sono rimaste lì; qui c'è il resto: come funziona, perché è fatta così, le misure e i guasti da cui nasce.

## Modificare V.O.I.D. con un modello locale (Aider + Ollama)

Oltre a Claude, il progetto si può modificare con **qwen2.5-coder:14b** che gira su questa macchina, tramite **Aider**. Serve quando i token di Claude finiscono o si vuole lavorare senza mandare codice fuori dal computer. Si avvia con `avvia_aider.bat` dalla radice del repo.

- La configurazione sta in `.aider.conf.yml` (modello, formato `diff`, lingua italiana, commit automatici, ruff dopo ogni modifica) e in `.aider.model.settings.yml` (`num_ctx: 32768`). **Quel `num_ctx` non è un dettaglio**: senza, Ollama taglia in silenzio la parte più vecchia della conversazione e il modello "dimentica" il file appena ricevuto, senza che nessun errore lo segnali.
- **`main.py` (oltre 5000 righe dal 2026-10-03; a 4098 righe erano già ~50 000 token) non entra nel contesto**, a nessuna delle dimensioni possibili su questa GPU. I file in `actions/` e `core/` invece ci stanno comodi. Per il monolite serve Claude.
- Aider committa a ogni modifica accettata: si annulla con `/undo` da dentro, o con `git revert`. Con un modello da 14B è la rete di sicurezza, non un vezzo.
- Perché Aider e non un agente con gli strumenti: un ciclo agentico in stile Claude Code descrive decine di tool in JSON e pretende schemi perfetti: il prompt di sistema da solo supera il contesto disponibile, e un 14B sbaglia le chiamate. Aider chiede blocchi `CERCA/SOSTITUISCI`, cioè testo, che è ciò su cui qwen2.5-coder è addestrato.

**Prestazioni misurate il 2026-09-20** (RX 7700 XT 12 GB, Ryzen 5 5600, 32 GB): `qwen2.5-coder:14b` fa ~36 tok/s a 16k di contesto e ~28 a 32k, stando tutto in VRAM. Per confronto `qwen2.5:32b` si ferma a **3-4 tok/s**, perché i suoi 18,8 GB di pesi non entrano nei 12 GB della scheda e metà degli strati finisce sulla CPU: nessuna configurazione lo salva, e per programmare il 14B addestrato sul codice è anche più bravo.

La messa a punto sta in variabili d'ambiente **Utente**: `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_CONTEXT_LENGTH=16384`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`. Le prime due sul contesto lungo valgono molto (a 32k portano da 12,6 a 23,9 tok/s).

⚠️ **Installare strumenti da una sessione di Claude Code: mai sotto `%APPDATA%`.** L'app Claude su questo computer è un pacchetto Windows Store, e tutto ciò che i suoi processi scrivono sotto `%APPDATA%` (e `%LOCALAPPDATA%`) viene dirottato in `AppData\Local\Packages\Claude_pzs8sxrjxfjjc\LocalCache\…`. Dentro la sessione quei file esistono e i comandi funzionano; da un terminale normale dell'utente lo stesso percorso è vuoto, e lo strumento "non risulta installato". Il sintomo è sconcertante perché il controllo fatto dalla sessione dice sempre che va tutto bene. Si smaschera con `(Get-Item <percorso> -Force).Target`: se restituisce un percorso dentro `Packages\Claude_…`, è dirottato. `C:\Users\Alber\…` invece è reale. Per questo Aider vive in `C:\Users\Alber\aider\` e non in `%APPDATA%\uv\`.

⚠️ **Se il modello locale diventa di colpo lentissimo**, il sospetto numero uno è un `llama-server.exe` **orfano** che tiene occupata la VRAM: fermare `ollama serve` non uccide il processo figlio. Il sintomo inganna, perché Ollama continua a riportare "100% GPU" mentre il driver AMD sversa in silenzio nella RAM di sistema. Si controlla con `Get-CimInstance Win32_Process -Filter "Name='llama-server.exe'"` e si guarda se il genitore è ancora vivo.
