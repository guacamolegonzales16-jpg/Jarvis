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


class MemoryMCPBridge:
    """Espone i tool del server MCP di memoria alla sessione Gemini Live."""

    def __init__(self) -> None:
        self._client: Any = None
        self._stack: Any = None
        self._declarations: list[types.FunctionDeclaration] = []
        self._names: set[str] = set()
        self._lock = asyncio.Lock()
        self.last_error: str | None = None

    # ------------------------------------------------------------------ ciclo di vita

    async def start(self) -> bool:
        """Apre il client MCP e costruisce le FunctionDeclaration.

        Restituisce True se almeno un tool e' stato registrato.
        Non solleva mai: un fallimento qui non deve impedire l'avvio di V.O.I.D..
        """
        if self._client is not None:
            return bool(self._declarations)

        try:
            from contextlib import AsyncExitStack

            from fastmcp import Client

            from memory_mcp_server import mcp

            stack = AsyncExitStack()
            client = await stack.enter_async_context(Client(mcp))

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

            self._stack = stack
            self._client = client
            self._declarations = declarations
            self._names = {d.name for d in declarations if d.name}
            self.last_error = None
            print(f"[Memory MCP] ✅ {len(declarations)} tool collegati: {', '.join(sorted(self._names))}")
            return bool(declarations)

        except Exception as e:
            self.last_error = f"{type(e).__name__}: {e}"
            self._client = None
            self._stack = None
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
