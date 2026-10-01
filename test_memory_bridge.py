"""
test_memory_bridge.py
----------------------
Smoke test del bridge fra il server MCP di memoria e la sessione Gemini Live.

Verifica, senza toccare la rete e senza aprire una sessione Live vera:
  1. che il config della sessione si costruisca sia con che senza bridge;
  2. che il client MCP si apra da solo all'avvio, nel suo thread, e resti
     lo stesso attraverso le riconnessioni;
  3. che i 4 tool MCP finiscano nelle function declaration del config
     accanto a quelli nativi, senza duplicati e senza perderne, e che il
     prompt dica quando salvare e quando cercare;
  4. che gli schema passati all'API non contengano chiavi non supportate;
  5. che _execute_tool() instradi davvero le tool_call al server MCP;
  6. che gli errori (argomenti mancanti, argomenti storti, timeout) tornino
     come {"error": ...} e non come eccezione, e che dopo un timeout la
     memoria funzioni ancora;
  7. che con il server che non parte V.O.I.D. si avvii lo stesso, senza
     memoria.

Uso:
    python test_memory_bridge.py

I dati di prova stanno nella categoria "smoke_test" e vengono cancellati
dal test stesso: i ricordi reali non vengono toccati.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import re
import sys
import threading
import time
import types as _pytypes
from typing import Any

# ── LA MEMORIA DI QUESTA PROVA E' USA E GETTA ─────────────────────────
# Senza questo dirottamento la prova scrive nel database dei ricordi VERI
# (abyss_vii_memory.db): il ponte avvia il server MCP, che chiama
# `get_shared_db()`, che apre il percorso di produzione. Qui i ricordi si
# scrivono e si cancellano, quindi in condizioni normali non resta niente —
# ma una prova interrotta a meta' lascia un fatto inventato dentro la
# memoria dell'utente, e V.O.I.D. lo rileggerebbe come vero. Va messo PRIMA
# di importare il ponte.
import tempfile as _tempfile  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(
    _Path(_tempfile.mkdtemp(prefix="void_test_memoria_")) / "memoria.db")

import main as M  # noqa: E402
import memory_bridge as B  # noqa: E402
from core import errori_tool  # noqa: E402
from core.console import assicura_utf8  # noqa: E402

# Prima di qualunque print: i messaggi hanno emoji.
assicura_utf8()

MCP_TOOLS = {"memory_set", "memory_get", "memory_search", "memory_delete"}
TEST_CATEGORY = "smoke_test"

# Parole di JSON Schema che la documentazione dell'API ammette in
# parameters_json_schema; con `parameters` (types.Schema) sono ancora meno.
ALLOWED_SCHEMA_KEYS = {
    "$id", "$defs", "$ref", "$anchor", "type", "format", "title", "description",
    "enum", "items", "prefixItems", "minItems", "maxItems", "minimum", "maximum",
    "anyOf", "oneOf", "properties", "additionalProperties", "required", "nullable",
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


def _risposta(response: Any) -> dict[str, Any]:
    """Il dizionario dentro una FunctionResponse."""
    return dict(response.response or {})


def _result(response: Any) -> str:
    """Il testo dentro una FunctionResponse andata a buon fine."""
    return str(_risposta(response).get("result", ""))


def _schema_keywords(node: Any, found: set[str] | None = None) -> set[str]:
    """Chiavi *strutturali* di uno schema (i nomi dei parametri non contano)."""
    found = found if found is not None else set()
    if isinstance(node, dict):
        for key, value in node.items():
            found.add(key)
            if key in ("properties", "$defs") and isinstance(value, dict):
                for sub in value.values():
                    _schema_keywords(sub, found)
            else:
                _schema_keywords(value, found)
    elif isinstance(node, list):
        for item in node:
            _schema_keywords(item, found)
    return found


def _nuovo_live(ponte: Any) -> Any:
    live: Any = M.VoidLive.__new__(M.VoidLive)
    live.ui = _FakeUI()
    live._memory_bridge = ponte
    # Vocabolario gia' pronto: il test non deve chiamare la rete.
    live._vocab_cache = ""
    live._autonomous_context = False
    live._auto_step_count = 0
    return live


async def _aspetta(condizione: Any, entro: float = 10.0) -> bool:
    fine = time.monotonic() + entro
    while time.monotonic() < fine:
        if condizione():
            return True
        await asyncio.sleep(0.02)
    return bool(condizione())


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

    ponte = B.MemoryMCPBridge()
    live = _nuovo_live(ponte)

    def call_tool(name: str, args: Any):
        fc = _pytypes.SimpleNamespace(id="fc-test", name=name, args=args)
        return M.VoidLive._execute_tool(live, fc)

    async def sconosciuto(name: str, args: Any) -> bool:
        # Un nome che il dispatcher non conosce solleva ToolInesistente, che
        # _tool_al_sicuro trasforma in {"error": True, "type": "unknown_tool"}
        # (lo prova test_errori_tool.py).
        try:
            await call_tool(name, args)
        except errori_tool.ToolInesistente:
            return True
        return False

    print("--- 1. config senza bridge ---")
    cfg_before = M.VoidLive._configurazione_live(live)
    native = _names(cfg_before)
    check("il config si costruisce anche senza bridge", len(native) > 0, f"({len(native)} tool)")
    check("nessun tool MCP presente", not (native & MCP_TOOLS))
    check("prompt senza sezione memoria", "[MEMORIA PERSISTENTE]" not in _prompt(cfg_before))

    print("--- 2. avvio del bridge ---")
    check("start() riuscito", await ponte.start() is True)
    check("i 4 tool sono stati recuperati", ponte.tool_names == MCP_TOOLS, str(sorted(ponte.tool_names)))
    check("il client si apre da solo, senza aspettare una chiamata",
          await _aspetta(lambda: ponte._vita is not None and ponte._vita.client is not None))
    vita = ponte._vita
    assert vita is not None
    check("e vive in un thread suo, non in quello della voce",
          vita.thread.name == "memoria-mcp" and vita.thread is not threading.current_thread())
    client_iniziale = vita.client

    print("--- 3. config con bridge ---")
    cfg = M.VoidLive._configurazione_live(live)
    decls = _declarations(cfg)
    names = _names(cfg)
    check("i tool MCP sono nel config", names >= MCP_TOOLS)
    check("i tool nativi non sono andati persi", native <= names, f"({len(native)} -> {len(names)})")
    check("nessun nome duplicato", len(names) == len(decls))
    prompt = _prompt(cfg)
    check("il prompt annuncia la memoria", "[MEMORIA PERSISTENTE]" in prompt)
    check("e dice di salvare i fatti stabili", "fatti stabili" in prompt)
    check("di non salvare le chiacchiere passeggere", "chiacchiere passeggere" in prompt)
    check("e di cercare prima di dire 'non lo so'", "non lo so" in prompt and "memory_search" in prompt)
    # "Ricordati che..." e' un ordine: gemini-3.8-live rispondeva "me lo
    # segno" e salvava 3 volte su 6 (2026-09-24). La regola sta in tre posti
    # — qui, prompt.txt e la descrizione di save_memory — e si misura con
    # bench/conversazione.py --serie memoria.
    check("'ricordati' vuole save_memory nello stesso turno",
          "chiama save_memory in quello stesso turno" in prompt)
    check("anche in prompt.txt, fra le regole e fra gli strumenti",
          "call save_memory in that" in prompt
          and "save_memory: every time the user asks you to remember something" in prompt)
    salva = next((d for d in decls if d.name == "save_memory"), None)
    check("e nella descrizione di save_memory",
          salva is not None and "chiamalo SEMPRE, nello stesso turno e prima di confermare" in (salva.description or ""))
    check("il config e' serializzabile", isinstance(cfg.model_dump(exclude_none=True, mode="json"), dict))

    print("--- 4. schema compatibili con l'API Live ---")
    offenders = []
    for decl in decls:
        if decl.name not in MCP_TOOLS:
            continue
        if decl.parameters_json_schema is not None:
            dumped = decl.parameters_json_schema
        elif decl.parameters is not None:
            dumped = decl.parameters.model_dump(exclude_none=True, mode="json")
        else:
            offenders.append((decl.name, "nessuno schema"))
            continue
        extra = _schema_keywords(dumped) - ALLOWED_SCHEMA_KEYS
        if extra:
            offenders.append((decl.name, sorted(extra)))
    check("nessuna keyword di schema non supportata", not offenders, str(offenders))
    check("schema come JSON Schema, se la libreria lo sa passare",
          not B._USA_JSON_SCHEMA or all(d.parameters_json_schema for d in decls if d.name in MCP_TOOLS))

    print("--- 5. instradamento delle tool_call ---")
    r = await call_tool("memory_set", {"key": "bridge_smoke", "value": "attivo", "category": TEST_CATEGORY})
    check("memory_set salva", "Salvato" in _result(r))
    check("id e nome conservati nella FunctionResponse", r.id == "fc-test" and r.name == "memory_set")

    r = await call_tool("memory_search", {"query": "attivo"})
    check("memory_search trova il dato", "bridge_smoke" in _result(r))

    r = await call_tool("memory_get", {"key": "bridge_smoke", "category": TEST_CATEGORY})
    check("memory_get legge la chiave", "attivo" in _result(r))

    r = await call_tool("memory_delete", {"key": "bridge_smoke", "category": TEST_CATEGORY})
    check("memory_delete cancella", "Cancellato 1" in _result(r))

    r = await call_tool("memory_get", {"key": "bridge_smoke", "category": TEST_CATEGORY})
    check("dopo delete il ricordo non c'e' piu", "Nessun ricordo" in _result(r))

    print("--- 6. robustezza ---")
    r = await call_tool("memory_set", {})
    check("argomenti mancanti -> {'error': ...}, non eccezione",
          "error" in _risposta(r) and "result" not in _risposta(r), str(_risposta(r))[:70])

    check("tool sconosciuto gestito", await sconosciuto("tool_inesistente_xyz", {}))

    live._auto_step_count = 0
    results = await asyncio.gather(*[call_tool("memory_search", {"query": f"q{i}"}) for i in range(6)])
    check("6 tool_call concorrenti", len(results) == 6 and all("result" in _risposta(x) for x in results))

    for args in (None, ["non", "un", "dizionario"], 42):
        r2 = await ponte.call("memory_search", args)
        check(f"call() con argomenti {type(args).__name__} non solleva", "error" in r2 or "result" in r2, str(r2)[:60])
    r2 = await ponte.call("memory_boh", {})
    check("nome di memoria che non esiste -> errore", "error" in r2, str(r2)[:60])

    uscita = io.StringIO()
    with contextlib.redirect_stdout(uscita):
        await ponte.call("memory_get", {"key": "bridge_smoke", "category": TEST_CATEGORY})
    riga = uscita.getvalue().strip()
    check("riga di log [MEMORY] nome | argomenti | durata | esito",
          re.fullmatch(r'\[MEMORY\] memory_get \| \{"key": "bridge_smoke", "category": "smoke_test"\} '
                       r'\| \d+ ms \| ok', riga) is not None, riga)

    import memory_mcp_server
    db = memory_mcp_server._magazzino()
    thread_del_tool: list[str] = []
    cerca_vero = db.search

    def cerca_spia(query: str, limit: int = 5) -> Any:
        thread_del_tool.append(threading.current_thread().name)
        return cerca_vero(query, limit)

    db.search = cerca_spia  # type: ignore[method-assign]
    await ponte.call("memory_search", {"query": "spia"})
    check("SQLite non lavora nel thread della voce",
          len(thread_del_tool) == 1 and thread_del_tool[0] != threading.current_thread().name,
          str(thread_del_tool))

    def cerca_lenta(query: str, limit: int = 5) -> Any:
        time.sleep(0.8)
        return cerca_vero(query, limit)

    limite_vero = B._CALL_TIMEOUT_S
    B._CALL_TIMEOUT_S = 0.3
    db.search = cerca_lenta  # type: ignore[method-assign]
    try:
        t0 = time.perf_counter()
        r2 = await ponte.call("memory_search", {"query": "lenta"})
        durata = time.perf_counter() - t0
    finally:
        B._CALL_TIMEOUT_S = limite_vero
        del db.search           # torna il metodo della classe
    check("timeout -> {'error': ...} dopo il limite, non un'attesa senza fine",
          "error" in r2 and durata < 0.6, f"({durata * 1000:.0f} ms) {r2}")
    await asyncio.sleep(0.7)    # la ricerca lenta finisce nel suo thread
    r2 = await ponte.call("memory_search", {"query": "dopo"})
    check("dopo un timeout la memoria risponde ancora", "result" in r2, str(r2)[:60])

    print("--- 7. riconnessioni ---")
    for _ in range(2):
        M.VoidLive._configurazione_live(live)
    r = await call_tool("memory_search", {"query": "attivo"})
    check("dopo due config nuovi il client e' lo stesso di prima",
          ponte._vita is vita and vita.client is client_iniziale and "result" in _risposta(r))

    print("--- 8. server che non parte ---")
    modulo_vero = sys.modules["memory_mcp_server"]
    cache_vera = B._leggi_cache
    sys.modules["memory_mcp_server"] = None  # type: ignore[assignment]  # import impossibile
    try:
        B._leggi_cache = lambda: ([], {})    # primo avvio: niente cache
        rotto = B.MemoryMCPBridge()
        uscita = io.StringIO()
        with contextlib.redirect_stdout(uscita):
            ok = await rotto.start()
        check("senza cache: start() dice False, non solleva", ok is False)
        check("con un avviso nel log", "memoria persistente disattivata" in uscita.getvalue())
        cfg_rotto = M.VoidLive._configurazione_live(_nuovo_live(rotto))
        check("e V.O.I.D. parte con i soli tool nativi", _names(cfg_rotto) == native)
        check("senza promettere la memoria nel prompt", "[MEMORIA PERSISTENTE]" not in _prompt(cfg_rotto))
        await rotto.stop()

        B._leggi_cache = cache_vera          # la cache c'e': start() si fida
        rotto = B.MemoryMCPBridge()
        with contextlib.redirect_stdout(io.StringIO()):
            ok = await rotto.start()
            guasto = await _aspetta(lambda: rotto._vita is not None and rotto._vita.guasto)
            r2 = await rotto.call("memory_search", {"query": "x"})
        check("con la cache: start() riesce, poi il client non si apre", ok is True and guasto)
        check("la chiamata risponde 'non disponibile' come errore", "non disponibile" in r2.get("error", ""), str(r2))
        check("e alla connessione dopo la memoria non si offre piu'", not rotto.declarations)
        await rotto.stop()
    finally:
        sys.modules["memory_mcp_server"] = modulo_vero
        B._leggi_cache = cache_vera

    print("--- 8b. il client si apre a voce connessa ---")
    # main.py passa un segnale: con la cache, l'import di fastmcp (~0,8 s di
    # CPU) aspetta che V.O.I.D. sia online invece di rubare la CPU alla
    # connessione con Gemini (misurato: da 633 a 264 ms la fase di
    # connessione, sommato agli altri due rinvii).
    via = threading.Event()
    rimandato = B.MemoryMCPBridge()
    with contextlib.redirect_stdout(io.StringIO()):
        ok = await rimandato.start(rimanda=via)
        await asyncio.sleep(0.4)
    vr = rimandato._vita
    assert vr is not None
    check("con la cache start() riesce subito", ok is True and bool(rimandato.declarations))
    check("e il client aspetta il segnale", vr.client is None and not vr.aperto.is_set())
    via.set()
    with contextlib.redirect_stdout(io.StringIO()):
        aperto = await _aspetta(lambda: vr.client is not None)
        r3 = await rimandato.call("memory_search", {"query": "x"})
    check("al segnale il client si apre", aperto)
    check("e la memoria risponde", "result" in r3, str(r3)[:60])
    await rimandato.stop()

    fermo = B.MemoryMCPBridge()
    with contextlib.redirect_stdout(io.StringIO()):
        await fermo.start(rimanda=threading.Event())      # il segnale non arrivera' mai
    vf = fermo._vita
    t0 = time.perf_counter()
    await fermo.stop()
    durata = time.perf_counter() - t0
    check("spegnersi durante l'attesa non aspetta il segnale",
          durata < 1.0 and vf is not None and not vf.thread.is_alive(), f"({durata * 1000:.0f} ms)")

    # Senza cache il segnale non conta: le dichiarazioni servono prima della
    # connessione. La cache vera non si riscrive (_scrivi_cache spento).
    scrivi_vera = B._scrivi_cache
    B._leggi_cache = lambda: ([], {})
    B._scrivi_cache = lambda *a, **k: None  # type: ignore[assignment]
    try:
        senza = B.MemoryMCPBridge()
        with contextlib.redirect_stdout(io.StringIO()):
            ok = await asyncio.wait_for(senza.start(rimanda=threading.Event()), timeout=10)
        check("senza cache il segnale non conta: si apre subito", ok is True and bool(senza.declarations))
        await senza.stop()
    finally:
        B._leggi_cache = cache_vera
        B._scrivi_cache = scrivi_vera

    print("--- 9. spegnimento ---")
    await ponte.stop()
    await ponte.stop()   # idempotente
    check("il thread della memoria e' finito", not vita.thread.is_alive())
    check("dopo stop() il tool non e' piu instradato", await sconosciuto("memory_set", {"key": "a", "value": "b"}))
    check("il config torna ai soli tool nativi",
          not (_names(M.VoidLive._configurazione_live(live)) & MCP_TOOLS))

    print(f"\n{passed} superati, {failed} falliti")
    if failed:
        return 1
    print("OK - bridge MCP memoria funzionante")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
