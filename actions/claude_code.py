"""
actions/claude_code.py
-----------------------
Claude come secondo modello per i compiti, attraverso Claude Code
installato sul computer e collegato all'abbonamento Pro dell'utente.

PERCHE' CLAUDE CODE E NON L'API
L'API di Anthropic si paga a parte, anche per chi ha Claude Pro. Claude
Code invece e' compreso nell'abbonamento, e si puo' lanciare senza
finestra: `claude -p`. Qui lo si lancia cosi', una richiesta per volta, e
si consumano i limiti del Pro come quando l'utente scrive a Claude. Uso
personale, sul computer dell'utente, con il suo account.

COME SI PARLA CON LUI
- Le fotografie delle pagine vanno nel messaggio come immagini, in formato
  stream-json: niente file da far leggere, niente strumenti, un giro solo.
- Nessuno strumento, nessun server MCP, un prompt di sistema corto e una
  cartella di lavoro vuota: Claude Code qui fa da modello, non da agente,
  e tutto il resto sarebbe tempo di avvio e limiti consumati.
- ANTHROPIC_API_KEY si toglie dall'ambiente: se ci fosse, Claude Code la
  userebbe e la richiesta finirebbe sul conto a consumo invece che sul Pro.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from actions.riassunto import ModelliOccupati, QuotaFinita, RiassuntoError

TIMEOUT_S = 300

# MISURATO il 2026-09-15 con Claude Code 2.1.272, accesso claude.ai:
# l'avvio costa 3-4 secondi a richiesta (una domanda banale torna in 5,6 s);
# le due pagine affiancate del libro lette con Sonnet, 11 s, tutti e sei
# gli esercizi trascritti giusti e coincidenti con le soluzioni stampate;
# tre svolgimenti in una richiesta, 22 s; il pulsante LEGGI EBOOK trovato
# al primo colpo. Le opzioni qui sotto sono quelle accettate da quella
# versione: --tools "" per non avere strumenti, --bare NO (salta le
# credenziali salvate, quindi l'abbonamento).

_SISTEMA = ("Sei un assistente che legge pagine di libri di scuola e scrive svolgimenti di esercizi. "
            "Rispondi sempre e solo con l'oggetto JSON richiesto, senza testo prima o dopo e senza "
            "blocchi di codice.")


class ClaudeNonDisponibile(RiassuntoError):
    """Claude Code non c'e', o non ha fatto l'accesso."""


class LimiteClaude(QuotaFinita):
    """Limiti dell'abbonamento esauriti: riprovare subito non serve."""


_eseguibile: str | None = None
_eseguibile_cercato = False


def _cerca() -> str | None:
    trovato = shutil.which("claude")
    if trovato:
        return trovato
    for candidato in (Path.home() / ".local" / "bin" / "claude.exe", Path.home() / ".local" / "bin" / "claude"):
        if candidato.exists():
            return str(candidato)
    return None


def eseguibile(rifa: bool = False) -> str | None:
    """Dove sta `claude`, anche se il PATH di chi ha avviato V.O.I.D. e' vecchio.

    Il risultato si ricorda: `chiedi` lo chiede per ogni esercizio di un
    compito, e girare per il PATH ogni volta e' lavoro che non cambia mai
    esito. Con `rifa=True` si guarda di nuovo — lo fa `installato()`, cosi'
    chi installa Claude Code a V.O.I.D. acceso non deve riavviarlo.
    """
    global _eseguibile, _eseguibile_cercato
    if not _eseguibile_cercato or rifa:
        _eseguibile = _cerca()
        _eseguibile_cercato = True
    return _eseguibile


def installato() -> bool:
    return eseguibile(rifa=True) is not None


def _ambiente() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None)
    # Lanciato da dentro un'altra sessione di Claude Code (le prove), si
    # rifiuterebbe di partire.
    env.pop("CLAUDECODE", None)
    return env


def messaggio(parti: list[str | bytes]) -> str:
    """La riga stream-json con testo e immagini nell'ordine dato."""
    contenuto: list[dict[str, Any]] = []
    for parte in parti:
        if isinstance(parte, bytes):
            contenuto.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/png", "data": base64.b64encode(parte).decode("ascii")}})
        else:
            contenuto.append({"type": "text", "text": parte})
    return json.dumps({"type": "user", "message": {"role": "user", "content": contenuto}})


def _spiega(testo: str) -> RiassuntoError:
    basso = testo.lower()
    if "limit" in basso and ("usage" in basso or "reached" in basso or "reset" in basso):
        quando = re.search(r"resets?\s+(?:at\s+)?([^\n|·.]+)", testo, re.IGNORECASE)
        return LimiteClaude("hai raggiunto il limite di utilizzo di Claude Pro"
                            + (f" (si rinnova: {quando.group(1).strip()})" if quando else ""))
    if "login" in basso or "log in" in basso or "invalid api key" in basso or "authenticat" in basso:
        return ClaudeNonDisponibile("Claude Code non ha fatto l'accesso: apri un terminale, scrivi claude e "
                                    "accedi con il tuo account")
    if "overloaded" in basso or "529" in basso or "503" in basso:
        return ModelliOccupati("Claude è sovraccarico in questo momento")
    return RiassuntoError(f"Claude non ha risposto bene ({testo.strip().splitlines()[0][:120] if testo.strip() else 'nessun testo'})")


def chiedi(parti: list[str | bytes], modello: str = "sonnet", timeout: float = TIMEOUT_S) -> str:
    """Il testo della risposta di Claude."""
    claude = eseguibile()
    if claude is None:
        raise ClaudeNonDisponibile("Claude Code non è installato su questo computer")
    comando = [claude, "-p", "--model", modello,
               "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--system-prompt", _SISTEMA, "--tools", "", "--strict-mcp-config",
               "--disable-slash-commands", "--no-session-persistence"]
    # Non --bare, che pure avvierebbe prima: salta la lettura delle
    # credenziali salvate, e quindi l'accesso con l'abbonamento Pro.
    # ignore_cleanup_errors: Claude Code puo' tenere aperto qualcosa dentro
    # la cartella per un attimo dopo essere uscito, e su Windows cancellarla
    # alza PermissionError [WinError 32]. Visto il 2026-09-20: la risposta
    # era gia' arrivata, ma l'errore della pulizia buttava via tutto il
    # lavoro. La cartella vuota la ripulisce Windows.
    with tempfile.TemporaryDirectory(prefix="void_claude_", ignore_cleanup_errors=True) as vuota:
        try:
            uscita = subprocess.run(comando, input=messaggio(parti) + "\n", capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=timeout, cwd=vuota,
                                    env=_ambiente())
        except subprocess.TimeoutExpired:
            raise ModelliOccupati("Claude non ha risposto in tempo") from None
        except OSError as e:
            raise ClaudeNonDisponibile(f"non riesco ad avviare Claude Code ({e})") from None
    risultato = None
    for riga in uscita.stdout.splitlines():
        try:
            evento = json.loads(riga)
        except ValueError:
            continue
        if isinstance(evento, dict) and evento.get("type") == "result":
            risultato = evento
    if risultato is None:
        raise _spiega(uscita.stderr or uscita.stdout)
    testo = str(risultato.get("result") or "")
    if risultato.get("is_error") or risultato.get("subtype") != "success":
        raise _spiega(testo or uscita.stderr)
    if not testo.strip():
        raise RiassuntoError("Claude ha risposto senza dire niente")
    return testo


def json_da(testo: str) -> dict[str, Any]:
    """L'oggetto JSON di una risposta, anche se ha intorno un blocco di codice."""
    t = testo.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    inizio, fine = t.find("{"), t.rfind("}")
    if inizio < 0 or fine < inizio:
        raise RiassuntoError("Claude non ha risposto con i dati richiesti")
    try:
        # strict=False: gli a capo veri dentro un testo lungo sono l'errore
        # piu' comune, e innocuo.
        dati = json.loads(t[inizio:fine + 1], strict=False)
    except ValueError:
        raise RiassuntoError("Claude ha risposto con dati che non si leggono") from None
    return dati if isinstance(dati, dict) else {}
