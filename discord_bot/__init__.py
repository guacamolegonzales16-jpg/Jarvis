"""
discord_bot
------------
Il trasporto Discord verso V.O.I.D.: per ora solo testo.

Sta in un pacchetto suo, e non dentro actions/, perche' non e' uno
strumento che Gemini puo' chiamare: e' una porta d'ingresso, come la
dashboard. Le azioni le decide chi parla; questo modulo porta le parole
dentro e le risposte fuori.

I pezzi sono separati per il futuro: bot.py tiene in piedi la
connessione, cog_testo.py gestisce i messaggi scritti. Quando arrivera'
la voce in un canale vocale — l'unica ragione per cui qui si usa Pycord
e non discord.py — bastera' aggiungere cog_voce.py accanto, senza
toccare quello che c'e' adesso.
"""

from .bot import avvia_bot

__all__ = ["avvia_bot"]
