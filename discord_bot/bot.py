"""
discord_bot/bot.py
-------------------
Tiene in piedi il bot Discord, e niente altro.

Qui dentro non c'e' logica di conversazione: solo il token, i permessi,
i Cog e la riconnessione. Chi risponde ai messaggi e' cog_testo.py; chi
pensa e' V.O.I.D., attraverso il suo canale testuale.

PERCHE' NELLO STESSO PROCESSO
La risposta a un messaggio deve passare dalla sessione Gemini Live, che
vive dentro l'oggetto VoidLive. Un processo separato dovrebbe parlarci
via rete o via file, cioe' costruire un ponte per raggiungere un oggetto
che qui e' a portata di mano. Quindi il bot e' un task asyncio avviato
con in_sottofondo() accanto alla dashboard, fuori dal TaskGroup della
sessione: cosi' sopravvive alle riconnessioni della Live API, che si
riaprono in continuazione.

PERCHE' PYCORD, E PERCHE' CONTA
py-cord e discord.py installano entrambi un pacchetto chiamato
"discord": insieme non possono stare, e chi vince dipende dall'ordine di
installazione. Si e' scelto py-cord perche' e' l'unico dei due che
riceve audio da un canale vocale, e la voce e' il passo successivo. Il
controllo all'avvio distingue i due: solo py-cord espone discord.Bot.

IL TOKEN
Da .env, mai nel codice. .env e' nel .gitignore, e nessun token deve
finire in un commit — neanche per sbaglio, neanche per un attimo, perche'
la cronologia di git non dimentica.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

_RADICE = Path(__file__).resolve().parent.parent

# Fra un tentativo di connessione e il successivo, se Discord non
# risponde: come per la sessione Live, si allunga invece di martellare.
_ATTESA_INIZIALE_S = 5.0
_ATTESA_MASSIMA_S = 300.0

# Il bot di adesso, se ce n'e' uno acceso: lo guarda il menu dei
# collegamenti dell'HUD (core/stato_collegamenti.py), da un altro thread e
# solo per leggere.
_bot_attuale: Any = None


def _carica_env() -> None:
    """Legge .env, se python-dotenv c'e'. Senza, restano le variabili di sistema."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        print("[discord] python-dotenv non installato: leggo solo l'ambiente")
        return
    load_dotenv(_RADICE / ".env")


def token_bot() -> str:
    return (os.environ.get("DISCORD_BOT_TOKEN") or "").strip()


def proprietario() -> int:
    """L'unico utente che il bot ascolta. Zero vuol dire: nessuno."""
    grezzo = (os.environ.get("DISCORD_OWNER_ID") or "").strip()
    try:
        return int(grezzo)
    except ValueError:
        return 0


def _libreria_pronta() -> bool:
    """Vero se c'e' py-cord. Non restituisce il modulo: annotarlo
    come object farebbe perdere a pyright i tipi di discord.Bot."""
    try:
        import discord
    except ImportError:
        print("[discord] py-cord non installato: pip install py-cord")
        return False

    # discord.py mette Bot in discord.ext.commands; py-cord anche in
    # cima al pacchetto. E' il modo piu' diretto di sapere chi ha vinto.
    if not hasattr(discord, "Bot"):
        print("[discord] nel venv c'e' discord.py, non py-cord: i due "
              "installano lo stesso pacchetto e non convivono. "
              "pip uninstall discord.py && pip install py-cord")
        return False
    return True


def collegato() -> bool:
    """Vero se il bot e' entrato in Discord e la connessione e' aperta adesso.

    is_ready() da solo non basta: resta vero anche dopo la chiusura, e fra
    una caduta e il tentativo dopo il bot vecchio e' chiuso ma pronto.
    """
    bot = _bot_attuale
    if bot is None:
        return False
    try:
        return bool(bot.is_ready()) and not bot.is_closed()
    except Exception:  # noqa: BLE001 — un bot a meta' costruzione o a meta' chiusura: non e' collegato
        return False


async def avvia_bot(void) -> None:
    """
    Avvia il bot e lo tiene connesso finche' V.O.I.D. vive.

    `void` e' l'oggetto VoidLive: serve solo per due cose, il canale
    testuale (chiedi_per_testo) e il log sulla HUD. Il bot non conosce
    altro del resto del sistema, ed e' voluto.
    """
    global _bot_attuale
    _carica_env()

    token = token_bot()
    if not token:
        print("[discord] DISCORD_BOT_TOKEN assente in .env: bot non avviato")
        return
    if not proprietario():
        # Senza proprietario il bot non risponderebbe a nessuno: meglio
        # dirlo che restare in ascolto per niente.
        print("[discord] DISCORD_OWNER_ID assente in .env: non ci sarebbe "
              "nessun mittente autorizzato, bot non avviato")
        return

    if not _libreria_pronta():
        return
    import discord

    from .cog_testo import CogTesto

    attesa = _ATTESA_INIZIALE_S
    while True:
        # Un bot nuovo a ogni giro: dopo una disconnessione l'oggetto non
        # si puo' riusare, e riavviarlo e' piu' semplice che ripulirlo.
        intents = discord.Intents.default()
        intents.message_content = True      # privilegiato: da attivare nel portale
        intents.dm_messages = True
        bot = discord.Bot(intents=intents)

        # In py-cord add_cog e' sincrono; in discord.py 2.x e' una
        # coroutine. Qui non serve coprire i due casi: il controllo
        # sopra ha gia' stabilito che la libreria e' py-cord.
        bot.add_cog(CogTesto(bot, void))
        # Resta anche quando cade: chiuso, collegato() dice di no.
        _bot_attuale = bot

        try:
            print("[discord] connessione...")
            await bot.start(token)
        except asyncio.CancelledError:
            await bot.close()
            raise                           # V.O.I.D. sta chiudendo: si esce
        except Exception as e:
            print(f"[discord] connessione caduta ({type(e).__name__}: {e}); "
                  f"riprovo fra {attesa:.0f}s")
            try:
                await bot.close()
            except Exception:
                pass
            await asyncio.sleep(attesa)
            attesa = min(attesa * 2, _ATTESA_MASSIMA_S)
        else:
            # start() e' tornato senza errori: il bot e' stato chiuso.
            print("[discord] bot chiuso")
            return
