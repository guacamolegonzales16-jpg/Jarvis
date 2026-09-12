"""
discord_bot/prova_collegamento.py
----------------------------------
Dice perche' il bot non risponde, invece di farlo indovinare.

Fra "ho incollato il token" e "il bot mi risponde" ci sono cinque passi,
e sbagliarne uno da' sempre lo stesso sintomo: silenzio. Qui si prova
ognuno e si dice quale manca: token, intent privilegiato, server in
comune, permessi nei canali, e se il proprietario e' fra quei membri.

    venv/Scripts/python.exe -m discord_bot.prova_collegamento

Non manda messaggi e non risponde a nessuno: si collega, guarda e chiude.
"""

from __future__ import annotations

import asyncio
import contextlib

from .bot import _carica_env, proprietario, token_bot

# Oltre questo, se Discord non ha ancora risposto, non risponde.
_ATTESA_S = 25.0

# I permessi minimi per l'invito: leggere i canali e scrivere.
_PERMESSI = 3072


async def _racconta(bot, padrone: int) -> None:
    """Cosa vede il bot: server, canali, permessi, e se ci sei anche tu."""
    print(f"  collegato come: {bot.user}")
    info = await bot.application_info()

    if not bot.guilds:
        print("  NESSUN SERVER IN COMUNE. A un bot non si puo' scrivere in")
        print("  privato se non condividete un server. Invitalo con questo link:")
        print(f"  https://discord.com/oauth2/authorize"
              f"?client_id={info.id}&scope=bot&permissions={_PERMESSI}")
        return

    dentro = False
    for g in bot.guilds:
        io = g.me
        legge, scrive = [], []
        for c in g.text_channels:
            permessi = c.permissions_for(io)
            if permessi.view_channel:
                legge.append(c.name)
                if permessi.send_messages:
                    scrive.append(c.name)
        print(f"  server {g.name}: legge in {len(legge)} canali, scrive in {len(scrive)}")
        if scrive:
            print("    scrive in: " + ", ".join(scrive[:8]))
        muti = [c for c in legge if c not in scrive]
        if muti:
            print("    LEGGE MA NON SCRIVE in: " + ", ".join(muti[:8]))
        if not legge:
            print("    NON VEDE NESSUN CANALE: senza il permesso di vedere, i")
            print("    messaggi non gli arrivano affatto.")
        try:
            await g.fetch_member(padrone)
            dentro = True
        except Exception:
            pass

    if dentro:
        print("  ci sei anche tu in un server del bot")
    else:
        print("  ATTENZIONE: in quei server non ci sei tu. Entra in uno di")
        print("  quelli, oppure invita il bot dove sei tu.")


async def _prova() -> None:
    import discord

    token = token_bot()
    padrone = proprietario()

    if not token:
        print("  MANCA IL TOKEN in .env, alla voce DISCORD_BOT_TOKEN")
        print("  Portale -> la tua app -> Bot -> Reset Token, e incollalo li'.")
        return
    print(f"  token: presente ({len(token)} caratteri)")
    if not padrone:
        print("  MANCA DISCORD_OWNER_ID in .env: il bot non ascolterebbe nessuno")
        return
    print(f"  proprietario: {padrone}")

    intents = discord.Intents.default()
    intents.message_content = True
    bot = discord.Bot(intents=intents)

    pronto = asyncio.Event()
    riuscito: list[str] = []

    @bot.listen()
    async def on_ready():
        try:
            await _racconta(bot, padrone)
            riuscito.append("ok")
        except Exception as e:
            print(f"  errore mentre guardavo: {type(e).__name__}: {e}")
        finally:
            # Non si chiude il bot da qui: start() e' ancora in corso, e
            # chiuderglielo sotto i piedi faceva stampare un
            # "Session is closed" che sembrava un guasto e non lo era.
            pronto.set()

    avvio = asyncio.create_task(bot.start(token))
    attesa = asyncio.create_task(pronto.wait())
    try:
        fatti, _ = await asyncio.wait(
            {avvio, attesa}, return_when=asyncio.FIRST_COMPLETED, timeout=_ATTESA_S)
        if not fatti:
            print(f"  nessuna risposta da Discord entro {_ATTESA_S:.0f}s: rete o firewall?")
        elif avvio in fatti:
            avvio.result()      # se l'accesso e' stato rifiutato, rilancia qui
    except discord.LoginFailure:
        print("  TOKEN RIFIUTATO da Discord: scaduto o revocato.")
        print("  Fai Reset Token sul portale e incolla quello nuovo in .env.")
    except discord.PrivilegedIntentsRequired:
        print("  MESSAGE CONTENT INTENT NON ATTIVO: il bot riceverebbe i messaggi")
        print("  senza il testo. Portale -> la tua app -> Bot -> Privileged")
        print("  Gateway Intents -> MESSAGE CONTENT INTENT.")
    except Exception as e:
        print(f"  errore inatteso: {type(e).__name__}: {e}")
    finally:
        attesa.cancel()
        if not bot.is_closed():
            await bot.close()
        avvio.cancel()
        with contextlib.suppress(BaseException):
            await avvio

    if riuscito:
        print()
        print("  Collegamento a posto. In privato scrivi e basta; in un canale")
        print("  devi menzionarlo (@nome) o rispondere a un suo messaggio.")
        print("  Poi riavvia V.O.I.D., perche' il bot parte con lui.")


def main() -> None:
    import importlib.util

    from core.console import assicura_utf8

    assicura_utf8()
    print("=" * 62)
    print("  COLLEGAMENTO DEL BOT DISCORD")
    print("=" * 62)
    _carica_env()
    if importlib.util.find_spec("discord") is None:
        print("  py-cord non installato: pip install py-cord")
        return
    asyncio.run(_prova())


if __name__ == "__main__":
    main()
