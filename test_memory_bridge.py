"""
test_memory_bridge.py
----------------------
Smoke test del bridge fra il server MCP di memoria e la sessione Gemini Live.

Verifica, senza toccare la rete e senza aprire una sessione Live vera:
  1. che il config della sessione si costruisca sia con che senza bridge;
  2. che i 4 tool MCP finiscano nelle function declaration del config
     accanto a quelli nativi, senza duplicati e senza perderne;
  3. che gli schema passati all'API non contengano chiavi non supportate;
  4. che _execute_tool() instradi davvero le tool_call al server MCP;
  5. che gli errori (argomenti mancanti, tool sconosciuto, bridge spento)
     tornino come stringa e non come eccezione.

Uso:
    python test_memory_bridge.py

I dati di prova stanno nella categoria "smoke_test" e vengono cancellati
dal test stesso: i ricordi reali non vengono toccati.
"""

from __future__ import annotations

import asyncio
import sys
import types as _pytypes
from typing import Any

import main as M
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

MCP_TOOLS = {"memory_set", "memory_get", "memory_search", "memory_delete"}
TEST_CATEGORY = "smoke_test"

# Chiavi ammesse dall'API Live in uno schema di parametri.
ALLOWED_SCHEMA_KEYS = {
    "type", "description", "properties", "required",
    "items", "enum", "format", "nullable",
}


class _FakeUI:
    """UI minima: _execute_tool() tocca solo questi attributi."""

    muted = False

    def set_state(self, _state: str) -> None:
        pass

    def write_log(self, _line: str) -> None:
        pass


def _declarations(cfg: Any) -> list[Any]:
    """Tutte le function declaration di un LiveConnectConfig."""
    out: list[Any] = []
    for tool in (cfg.tools or []):
        out.extend(getattr(tool, "function_declarations", None) or [])
    return out


def _names(cfg: Any) -> set[str]:
    return {d.name for d in _declarations(cfg)}


def _prompt(cfg: Any) -> str:
    return str(cfg.system_instruction or "")


def _result(response: Any) -> str:
    """Il testo dentro una FunctionResponse."""
    return str((response.response or {}).get("result", ""))


def _schema_keywords(node: Any, found: set[str] | None = None) -> set[str]:
    """Chiavi *strutturali* di uno schema (i nomi dei parametri non contano)."""
    found = found if found is not None else set()
    if isinstance(node, dict):
        for key, value in node.items():
            found.add(key)
            if key == "properties" and isinstance(value, dict):
                for sub in value.values():
                    _schema_keywords(sub, found)
            else:
                _schema_keywords(value, found)
    elif isinstance(node, list):
        for item in node:
            _schema_keywords(item, found)
    return found


async def main() -> int:
    passed = failed = 0

    def check(label: str, condition: bool, extra: str = "") -> None:
        nonlocal passed, failed
        if condition:
            passed += 1
            print(f"  OK   {label} {extra}".rstrip())
        else:
            failed += 1
            print(f"  FAIL {label} {extra}".rstrip())

    live: Any = M.JarvisLive.__new__(M.JarvisLive)
    live.ui = _FakeUI()
    live._memory_bridge = M.MemoryMCPBridge()
    # Vocabolario gia' pronto: il test non deve chiamare la rete.
    live._vocab_cache = ""
    live._autonomous_context = False
    live._auto_step_count = 0

    def call_tool(name: str, args: dict):
        fc = _pytypes.SimpleNamespace(id="fc-test", name=name, args=args)
        return M.JarvisLive._execute_tool(live, fc)

    print("--- 1. config senza bridge ---")
    cfg_before = M.JarvisLive._build_config(live)
    native = _names(cfg_before)
    check("il config si costruisce anche senza bridge", len(native) > 0, f"({len(native)} tool)")
    check("nessun tool MCP presente", not (native & MCP_TOOLS))
    check("prompt senza sezione memoria", "[MEMORIA PERSISTENTE]" not in _prompt(cfg_before))

    print("--- 2. avvio del bridge ---")
    check("start() riuscito", await live._memory_bridge.start() is True)
    check("i 4 tool sono stati recuperati", live._memory_bridge.tool_names == MCP_TOOLS,
          str(sorted(live._memory_bridge.tool_names)))

    print("--- 3. config con bridge ---")
    cfg = M.JarvisLive._build_config(live)
    decls = _declarations(cfg)
    names = _names(cfg)
    check("i tool MCP sono nel config", names >= MCP_TOOLS)
    check("i tool nativi non sono andati persi", native <= names, f"({len(native)} -> {len(names)})")
    check("nessun nome duplicato", len(names) == len(decls))
    check("il prompt annuncia la memoria", "[MEMORIA PERSISTENTE]" in _prompt(cfg))
    check("il config e' serializzabile", isinstance(cfg.model_dump(exclude_none=True, mode="json"), dict))

    print("--- 4. schema compatibili con l'API Live ---")
    offenders = []
    for decl in decls:
        if decl.name not in MCP_TOOLS or decl.parameters is None:
            continue
        dumped = decl.parameters.model_dump(exclude_none=True, mode="json")
        extra = _schema_keywords(dumped) - ALLOWED_SCHEMA_KEYS
        if extra:
            offenders.append((decl.name, sorted(extra)))
    check("nessuna keyword di schema non supportata", not offenders, str(offenders))

    print("--- 5. instradamento delle tool_call ---")
    r = await call_tool("memory_set", {"key": "bridge_smoke", "value": "attivo", "category": TEST_CATEGORY})
    check("memory_set salva", "Salvato" in _result(r))
    check("id e nome conservati nella FunctionResponse", r.id == "fc-test" and r.name == "memory_set")

    r = await call_tool("memory_search", {"query": "attivo"})
    check("memory_search trova il dato", "bridge_smoke" in _result(r))

    r = await call_tool("memory_get", {"key": "bridge_smoke", "category": TEST_CATEGORY})
    check("memory_get legge la chiave", "attivo" in _result(r))

    r = await call_tool("memory_delete", {"key": "bridge_smoke", "category": TEST_CATEGORY})
    check("memory_delete cancella", "Cancellati 1" in _result(r))

    r = await call_tool("memory_get", {"key": "bridge_smoke", "category": TEST_CATEGORY})
    check("dopo delete il ricordo non c'e' piu", "Nessun ricordo" in _result(r))

    print("--- 6. robustezza ---")
    r = await call_tool("memory_set", {})
    check("argomenti mancanti -> stringa, non eccezione", "fallito" in _result(r))

    r = await call_tool("tool_inesistente_xyz", {})
    check("tool sconosciuto gestito", "Unknown tool" in _result(r))

    live._auto_step_count = 0
    results = await asyncio.gather(*[call_tool("memory_search", {"query": f"q{i}"}) for i in range(6)])
    check("6 tool_call concorrenti", len(results) == 6 and all(x.response for x in results))

    print("--- 7. spegnimento ---")
    await live._memory_bridge.stop()
    await live._memory_bridge.stop()   # idempotente
    r = await call_tool("memory_set", {"key": "a", "value": "b"})
    check("dopo stop() il tool non e' piu instradato", "Unknown tool" in _result(r))
    check("il config torna ai soli tool nativi",
          not (_names(M.JarvisLive._build_config(live)) & MCP_TOOLS))

    print(f"\n{passed} superati, {failed} falliti")
    if failed:
        return 1
    print("OK - bridge MCP memoria funzionante")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
