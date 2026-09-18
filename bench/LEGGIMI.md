# Banco di prova di V.O.I.D.

Questi script misurano il programma **senza cambiarne una riga**: si agganciano
da fuori a V.O.I.D. mentre gira. I risultati finiscono in `bench/risultati/`
(fuori da git) come file JSON: ogni prova ne scrive uno con data e ora nel
nome, più una copia `<nome>-ultimo.json` da confrontare con la volta dopo.

Memoria e diario vengono **copiati** in una cartella temporanea prima di
partire: le domande del banco non finiscono nelle tue conversazioni.

## Come si lanciano

Apri un terminale nella cartella del progetto (`Desktop\jarvis\Jarvis`) e
scrivi una riga alla volta. Chiudi prima V.O.I.D. se è acceso: il banco usa
la stessa porta della dashboard.

| Cosa misura | Comando | Quanto dura | Costa quota Gemini? |
|---|---|---|---|
| Avvio, fase per fase | `.venv\Scripts\python.exe bench\avvio.py` | 1 min | no |
| Avvio con la connessione Live | `.venv\Scripts\python.exe bench\avvio.py --rete` | 1 min | pochissimo (apre e chiude) |
| Ritardo della scheda audio (fa dei fischi!) | `.venv\Scripts\python.exe bench\audio.py` | 30 s | no |
| Fluidità dell'HUD (apre la finestra) | `.venv\Scripts\python.exe bench\hud.py` | 1 min | no |
| Costo dei percorsi che girano sempre | `.venv\Scripts\python.exe bench\profilo.py` | 1 min | no |
| Latenza di 8 domande vere | `.venv\Scripts\python.exe bench\conversazione.py` | 2 min | sì, 8 turni |
| Interruzioni (Esc e a voce) | `.venv\Scripts\python.exe bench\conversazione.py --turni 0 --interruzioni` | 1 min | sì, 2 turni |
| 5 minuti di conversazione | `.venv\Scripts\python.exe bench\conversazione.py --minuti 5 --senza-ricerca` | 6 min | sì, ~35 turni |
| A riposo col microfono vero | `.venv\Scripts\python.exe bench\conversazione.py --riposo 120 --mic-vero` | 2 min | quasi niente |
| Perdite di memoria (sessione finta) | `.venv\Scripts\python.exe bench\perdite.py --minuti 6` | 7 min | no |

Alla fine ogni script stampa una tabella e il percorso del file JSON.

## Come si leggono i numeri principali

- **percepita_stimata_ms**: da quando hai finito di parlare a quando senti la
  prima sillaba. Dentro ci sono i 500 ms di silenzio che Gemini aspetta per
  capire che hai finito (`silenzio_fine_turno_ms` in `config/api_keys.json`).
- **locale_ricezione_a_scheda_ms**: la parte che dipende solo da V.O.I.D.,
  fra l'audio arrivato dalla rete e la scheda audio.
- **ritardo_loop_asyncio_ms**: se il `max` supera 50-100 ms, in quel momento
  la voce si è fermata.
- **callback_asyncio_oltre_20ms**: *chi* ha bloccato il ciclo, per nome.
- **rss_pendenza_mb_min** (in `perdite`): se resta sopra zero ora dopo ora,
  la memoria cresce.

## Cose da sapere

- `--senza-ricerca` finge che la ricerca web risponda "non disponibile": va
  usato solo quando la ricerca si pianta, e il JSON lo dichiara
  (`web_search_finta: true`).
- La voce del microfono finto è quella italiana di Windows (Microsoft Elsa):
  più pulita di una vera, quindi i numeri sulle interruzioni a voce sono
  indicativi.
- Il ritardo della scheda audio non si misura in `conversazione.py` (lì
  l'altoparlante è finto e muto): si misura a parte con `audio.py`.
- I numeri assoluti dipendono dal computer e dalla rete del momento:
  confronta sempre due prove fatte nelle stesse condizioni, meglio se una
  dopo l'altra.
