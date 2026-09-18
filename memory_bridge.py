"""
memory_bridge.py
-----------------
Collega il server MCP di memoria (memory_mcp_server.py) alla sessione
Gemini Live di main.py. E' il pezzo che mancava fra i due mondi:

  1. apre un client MCP in-process verso `mcp` (nessun sottoprocesso,
     nessuna porta di rete: stesso processo, stesso event loop);
  2. recupera i tool con `list_tools()` e li converte in
     `types.FunctionDeclaration` da mettere nel config della sessione Live;
  3. quando Gemini emette una tool_call per uno di quei nomi, la inoltra
     con `call_tool()` e restituisce il testo che main.py impacchetta in
     `send_tool_response()`.

Il bridge e' volutamente tollerante ai guasti: se fastmcp non e' installato
o il server non parte, `start()` restituisce False, `declarations` resta
vuota e V.O.I.D. continua a funzionare con i suoi tool normali.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
from pathlib import Path
from typing import Any

from google.genai import types

# Chiavi JSON Schema che l'API Live accetta. Gli schema generati da FastMCP
# contengono anche "additionalProperties", "$schema", "title", "default":
# innocue in locale, ma un campo non riconosciuto fa chiudere la sessione
# Live con un 1007, quindi si passa solo il sottoinsieme sicuro.
_ALLOWED_SCHEMA_KEYS = {
    "type", "description", "properties", "required",
    "items", "enum", "format", "nullable",
}

# Timeout per singola chiamata MCP: la memoria e' SQLite locale, se non
# risponde entro questo tempo qualcosa e' bloccato e non ha senso far
# aspettare la conversazione vocale.
_CALL_TIMEOUT_S = 10.0


def _sanitize_schema(schema: Any) -> dict:
    """Riduce uno JSON Schema MCP alle chiavi accettate dall'API Live."""
    if not isinstance(schema, dict):
        return {"type": "object"}

    clean: dict[str, Any] = {}
    for key, value in schema.items():
        if key not in _ALLOWED_SCHEMA_KEYS:
            continue
        if key == "properties" and isinstance(value, dict):
            clean[key] = {k: _sanitize_schema(v) for k, v in value.items()}
        elif key == "items":
            clean[key] = _sanitize_schema(value)
        else:
            clean[key] = value

    clean.setdefault("type", "object")
    return clean


def _first_line_block(text: str, limit: int = 600) -> str:
    """Descrizione compatta: gli schema MCP includono l'intera docstring."""
    return " ".join((text or "").split())[:limit]


# ── Le dichiarazioni, conservate fra un avvio e l'altro ────────────────
#
# Aprire il bridge costava 1,4 s a ogni avvio, tutti davanti alla
# connessione a Gemini: 1,0 s di import di fastmcp e 0,4 s per aprire il
# client e chiedere l'elenco dei tool (bench/avvio.py). Ma l'elenco e'
# sempre lo stesso finche' non cambiano il server o le librerie: lo si
# tiene su disco, e la connessione parte subito. Il client vero si apre
# alla prima chiamata di memoria (vedi call()).
#
# L'impronta e' fatta dai sorgenti del server e del bridge e dalle
# versioni delle librerie che generano gli schema: cambia una di queste,
# e la cache si rifa' da sola al primo avvio.
_RADICE = Path(__file__).resolve().parent
_CACHE = _RADICE / ".cache" / "memoria_mcp.json"


def _impronta() -> str:
    from importlib import metadata

    h = hashlib.sha256()
    for nome in ("memory_mcp_server.py", "memory_bridge.py"):
        try:
            h.update((_RADICE / nome).read_bytes())
        except OSError:
            h.update(nome.encode())
    for pacchetto in ("fastmcp", "mcp", "google-genai", "pydantic"):
        try:
            h.update(f"{pacchetto}={metadata.version(pacchetto)}".encode())
        except Exception:
            h.update(pacchetto.encode())
    return h.hexdigest()


def _leggi_cache() -> list[types.FunctionDeclaration]:
    """Le dichiarazioni conservate, se valgono ancora; altrimenti nessuna."""
    try:
        dati = json.loads(_CACHE.read_text(encoding="utf-8"))
        if dati.get("impronta") != _impronta():
            return []
        return [types.FunctionDeclaration.model_validate(d) for d in dati["dichiarazioni"]]
    except Exception:
        return []            # assente, rovinata o di un'altra versione: si rifa'


def _scrivi_cache(dichiarazioni: list[types.FunctionDeclaration]) -> None:
    try:
        _CACHE.parent.mkdir(parents=True, exist_ok=True)
        _CACHE.write_text(json.dumps({
            "impronta": _impronta(),
            "dichiarazioni": [d.model_dump(mode="json", exclude_none=True) for d in dichiarazioni],
        }, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print(f"[Memory MCP] ⚠️  Dichiarazioni non salvate ({e}): al prossimo avvio si rifanno")


class MemoryMCPBridge:
    """Espone i tool del server MCP di memoria alla sessione Gemini Live."""

    def __init__(self) -> None:
        self._client: Any = None
        self._stack: Any = None
        self._declarations: list[types.FunctionDeclaration] = []
        self._names: set[str] = set()
        self._lock = asyncio.Lock()
        self.last_error: str | None = None
        # Partendo dalla cache: l'import di fastmcp avviato in un thread da
        # start(), e il lucchetto che apre il client una volta sola.
        self._import: asyncio.Task[None] | None = None
        self._apertura = asyncio.Lock()

    # ------------------------------------------------------------------ ciclo di vita

    async def start(self) -> bool:
        """Prepara le FunctionDeclaration dei tool di memoria.

        Restituisce True se almeno un tool e' stato registrato.
        Non solleva mai: un fallimento qui non deve impedire l'avvio di V.O.I.D..

        Con la cache valida torna subito: le dichiarazioni vengono dal
        disco, fastmcp si importa in un thread, e il client si apre alla
        prima chiamata. Senza, fa tutto adesso e scrive la cache.
        """
        if self._client is not None or self._declarations:
            return bool(self._declarations)

        dalla_cache = _leggi_cache()
        if dalla_cache:
            self._declarations = dalla_cache
            self._names = {d.name for d in dalla_cache if d.name}
            self._import = asyncio.get_running_loop().create_task(self._importa())
            print(f"[Memory MCP] ✅ {len(dalla_cache)} tool (dichiarazioni in cache, client al primo uso): "
                  f"{', '.join(sorted(self._names))}")
            return True
        return await self._apri(elenca=True)

    @staticmethod
    async def _importa() -> None:
        """fastmcp e il server, importati in un thread: sono ~0,9 s di CPU.

        Nel ciclo asyncio lo fermerebbero per tutto quel tempo; in un
        thread lo rallentano al massimo di qualche decina di ms (misurato:
        37 ms).
        """
        await asyncio.to_thread(importlib.import_module, "fastmcp")
        await asyncio.to_thread(importlib.import_module, "memory_mcp_server")

    async def _apri(self, elenca: bool) -> bool:
        """Apre il client MCP; con `elenca` chiede anche i tool e scrive la cache."""
        try:
            from contextlib import AsyncExitStack

            if self._import is not None:
                await self._import

            from fastmcp import Client

            from memory_mcp_server import mcp

            stack = AsyncExitStack()
            client = await stack.enter_async_context(Client(mcp))

            if elenca:
                declarations: list[types.FunctionDeclaration] = []
                for tool in await client.list_tools():
                    schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
                    declarations.append(
                        types.FunctionDeclaration(
                            name=tool.name,
                            description=_first_line_block(tool.description or tool.name),
                            parameters=types.Schema(**_sanitize_schema(schema)),
                        )
                    )
                self._declarations = declarations
                self._names = {d.name for d in declarations if d.name}
                _scrivi_cache(declarations)

            self._stack = stack
            self._client = client
            self.last_error = None
            print(f"[Memory MCP] ✅ {len(self._declarations)} tool collegati: {', '.join(sorted(self._names))}")
            return bool(self._declarations)

        except Exception as e:
            self.last_error = f"{type(e).__name__}: {e}"
            self._client = None
            self._stack = None
            if elenca:
                # Senza elenco non ci sono tool da offrire a Gemini. Partendo
                # dalla cache invece i nomi restano: le chiamate rispondono
                # "memoria non disponibile" invece di "tool sconosciuto".
                self._declarations = []
                self._names = set()
            print(f"[Memory MCP] ⚠️  Bridge non disponibile ({self.last_error}) — memoria persistente disattivata")
            return False

    async def stop(self) -> None:
        """Chiude il client MCP. Idempotente."""
        stack, self._stack = self._stack, None
        self._client = None
        self._declarations = []
        self._names = set()
        importazione, self._import = self._import, None
        if importazione is not None and not importazione.done():
            importazione.cancel()
        if stack is not None:
            try:
                await stack.aclose()
            except Exception as e:
                print(f"[Memory MCP] ⚠️  Chiusura non pulita: {e}")

    # ------------------------------------------------------------------ uso

    @property
    def declarations(self) -> list[types.FunctionDeclaration]:
        """Le FunctionDeclaration da unire a quelle native nel config Live."""
        return list(self._declarations)

    @property
    def tool_names(self) -> set[str]:
        return set(self._names)

    def handles(self, name: str) -> bool:
        """True se la tool_call va instradata al server MCP."""
        return name in self._names

    async def call(self, name: str, args: dict) -> str:
        """Inoltra una tool_call al server MCP e restituisce il testo del risultato."""
        if self._client is None and self._names:
            # Partiti dalla cache: il client si apre adesso, una volta sola
            # anche se arrivano piu' chiamate insieme. Costa ~0,3 s, e li'
            # Gemini sta gia' aspettando il tool; aperto in sottofondo a un
            # istante qualsiasi avrebbe fermato la voce.
            async with self._apertura:
                if self._client is None:
                    await self._apri(elenca=False)
        if self._client is None:
            return f"Memoria non disponibile (bridge MCP non attivo: {self.last_error or 'non avviato'})."

        try:
            # Il client MCP non e' pensato per chiamate concorrenti sulla
            # stessa connessione: le catene multi-step di Gemini possono
            # emettere piu tool_call nello stesso turno.
            async with self._lock:
                result = await asyncio.wait_for(
                    self._client.call_tool(name, args or {}),
                    timeout=_CALL_TIMEOUT_S,
                )
        except asyncio.TimeoutError:
            return f"Il tool di memoria '{name}' non ha risposto entro {_CALL_TIMEOUT_S:.0f}s."
        except Exception as e:
            return f"Tool di memoria '{name}' fallito: {type(e).__name__}: {e}"

        text = _result_text(result)
        if getattr(result, "is_error", False):
            return f"Tool di memoria '{name}' ha segnalato un errore: {text}"
        return text


def _result_text(result: Any) -> str:
    """Estrae il testo da un CallToolResult senza assumerne la forma."""
    data = getattr(result, "data", None)
    if isinstance(data, str) and data:
        return data

    chunks = []
    for block in (getattr(result, "content", None) or []):
        piece = getattr(block, "text", None)
        if piece:
            chunks.append(piece)
    if chunks:
        return "\n".join(chunks)

    if data is not None:
        return str(data)
    return "Nessun risultato."
