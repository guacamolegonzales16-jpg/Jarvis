"""
discord_bot/cog_testo.py
-------------------------
I messaggi scritti: chi puo' scrivere, cosa se ne fa, cosa torna.

UN SOLO MITTENTE
Il bot risponde soltanto al proprietario, e solo in privato o quando
viene menzionato. Tutto il resto viene ignorato in silenzio: nessuna
risposta, nessun errore visibile a chi ha scritto. Un bot che risponde
"non sei autorizzato" dice a un estraneo che esiste e che ascolta; uno
che tace non dice niente. Nel registro invece finisce tutto, accettato o
rifiutato, con mittente e orario: quello serve a te, non a loro.

LA RISPOSTA ARRIVA DALLA VOCE
V.O.I.D. non ha una funzione che risponde per iscritto: pensa e parla, e
il testo esiste solo come trascrizione di quello che ha detto. Il canale
testuale di VoidLive (chiedi_per_testo) fa da ponte: manda la domanda
nella sessione Live e restituisce la trascrizione di quel turno. Vale
anche per Discord quello che vale per la dashboard: la risposta la
pronuncia, e qui si legge.

Quindi, scrivendo da Discord, V.O.I.D. parla anche in casa. Non e' un
difetto da nascondere: e' come e' fatto, e chi scrive da fuori deve
saperlo.
"""

from __future__ import annotations

import asyncio
from datetime import datetime

import discord
from discord.ext import commands

# Discord taglia i messaggi a 2000 caratteri: si spezza prima, con un
# margine per non farsi rifiutare l'invio per qualche carattere.
_LIMITE_MESSAGGIO = 1900

# Quanto si aspetta una risposta di V.O.I.D. prima di dire che non e'
# arrivata. Un turno normale dura secondi; novanta coprono anche una
# ricerca sul web o una diagnosi del computer.
_ATTESA_RISPOSTA_S = 90.0


def _a_pezzi(testo: str, limite: int = _LIMITE_MESSAGGIO) -> list[str]:
    """Spezza sui capoversi, non a meta' di una parola."""
    if len(testo) <= limite:
        return [testo]
    pezzi: list[str] = []
    resto = testo
    while len(resto) > limite:
        taglio = resto.rfind("\n", 0, limite)
        if taglio <= 0:
            taglio = resto.rfind(" ", 0, limite)
        if taglio <= 0:
            taglio = limite
        pezzi.append(resto[:taglio])
        resto = resto[taglio:].lstrip()
    if resto:
        pezzi.append(resto)
    return pezzi


class CogTesto(commands.Cog):
    """I messaggi di testo, da Discord a V.O.I.D. e ritorno."""

    def __init__(self, bot, void) -> None:
        self.bot = bot
        self.void = void

    # ── registro ──────────────────────────────────────────────────────

    def _registra(self, message, esito: str, dettaglio: str = "") -> None:
        quando = datetime.now().isoformat(timespec="seconds")
        autore = getattr(message.author, "name", "?")
        dove = "privato" if isinstance(message.channel, discord.DMChannel) else "canale"
        print(f"[discord] {quando}  {autore} ({message.author.id})  {dove}  "
              f"{esito}" + (f"  {dettaglio}" if dettaglio else ""))

    # ── chi puo' scrivere ─────────────────────────────────────────────

    def _perche_no(self, message) -> str:
        """Vuoto se il messaggio va accettato, altrimenti il motivo.

        Il motivo serve al registro: "non sei il proprietario" e "ti ho
        letto ma non mi hai chiamato" sono due cose diverse, e prima
        finivano scritte allo stesso modo.
        """
        if message.author.id != self.void_proprietario():
            return "mittente non autorizzato"
        if isinstance(message.channel, discord.DMChannel):
            return ""

        # In un canale serve un richiamo esplicito, cosi' il bot non
        # legge conversazioni che non lo riguardano: una menzione, o una
        # risposta a un suo messaggio.
        #
        # Il confronto e' sugli id e non sugli oggetti: in un server le
        # menzioni sono Member, mentre bot.user e' ClientUser, e fidarsi
        # dell' uguaglianza fra due classi diverse e' il genere di
        # dettaglio che funziona finche' non funziona piu'.
        mio = self.bot.user.id if self.bot.user is not None else 0
        if any(getattr(u, "id", 0) == mio for u in getattr(message, "mentions", [])):
            return ""
        riferimento = getattr(message, "reference", None)
        risposto = getattr(riferimento, "resolved", None)
        autore = getattr(risposto, "author", None)
        if getattr(autore, "id", 0) == mio:
            return ""
        return "in un canale serve una menzione o una risposta"

    @staticmethod
    def void_proprietario() -> int:
        from .bot import proprietario
        return proprietario()

    def _testo_pulito(self, message) -> str:
        """Il messaggio senza la menzione del bot davanti."""
        testo = message.content or ""
        if self.bot.user is not None:
            for forma in (f"<@{self.bot.user.id}>", f"<@!{self.bot.user.id}>"):
                testo = testo.replace(forma, " ")
        return " ".join(testo.split())

    # ── eventi ────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        utente = getattr(self.bot, "user", None)
        print(f"[discord] connesso come {utente} — ascolto solo "
              f"{self.void_proprietario()}")

    @commands.Cog.listener()
    async def on_message(self, message) -> None:
        if self.bot.user is not None and message.author.id == self.bot.user.id:
            return                                  # le proprie risposte
        if getattr(message.author, "bot", False):
            return

        motivo = self._perche_no(message)
        if motivo:
            self._registra(message, "rifiutato", motivo)
            return

        domanda = self._testo_pulito(message)
        if not domanda:
            self._registra(message, "rifiutato", "messaggio vuoto")
            return

        self._registra(message, "accettato", repr(domanda[:60]))
        try:
            self.void.ui.write_log(f"[Discord]: {domanda[:60]}")
        except Exception:
            pass

        try:
            async with message.channel.typing():
                risposta = await self.void.chiedi_per_testo(
                    domanda, timeout=_ATTESA_RISPOSTA_S)
        except asyncio.TimeoutError:
            risposta = ("V.O.I.D. non ha risposto in tempo. La richiesta "
                        "potrebbe essere ancora in corso.")
        except Exception as e:
            risposta = f"Qualcosa e' andato storto: {type(e).__name__}: {e}"
            self._registra(message, "errore", str(e)[:80])

        if not risposta:
            risposta = "V.O.I.D. non ha detto niente."

        try:
            for pezzo in _a_pezzi(risposta):
                await message.reply(pezzo, mention_author=False)
        except discord.Forbidden:
            # Senza questo il permesso mancante diventava un traceback
            # in console e silenzio su Discord: il sintomo peggiore.
            self._registra(message, "errore",
                           "manca il permesso di scrivere in questo canale")
