"""
memory_bridge.py
-----------------
Collega il server MCP di memoria (memory_mcp_server.py) alla sessione
Gemini Live di main.py:

  1. apre UNA volta, all'avvio, un client MCP in-process verso `mcp`
     (nessun sottoprocesso, nessuna porta di rete) e lo tiene aperto per
     tutta la vita di V.O.I.D.: le riconnessioni della sessione Live, che
     arrivano ogni dieci minuti, non lo toccano;
  2. converte i tool di `list_tools()` in `types.FunctionDeclaration` da
     unire a quelle native nel config della sessione;
  3. quando Gemini chiama uno di quei nomi, `call()` lo inoltra con
     `call_tool()` e restituisce il dizionario da mettere nella
     FunctionResponse: {"result": ...} se e' andata, {"error": ...} se no.
     Non solleva mai.

Il client vive in un thread suo, con un ciclo asyncio suo. Nel ciclo della
voce fermava tutto: aprirlo lo bloccava per 68 ms e la prima chiamata per
77 ms (misurati), abbastanza per un buco nella voce — ed era il motivo per
cui prima si apriva solo alla prima chiamata di memoria, quando Gemini sta
comunque zitto ad aspettare. Nel suo thread si apre subito all'avvio, e la
prima chiamata ferma la voce per ~12 ms (la contesa sul GIL) invece di 77.
SQLite invece non e' mai stato un problema: FastMCP esegue i tool sincroni
in un thread di AnyIO.

Il bridge e' volutamente tollerante ai guasti: se fastmcp non c'e' o il
server non parte, lo dice nel log, `declarations` resta vuota e V.O.I.D.
parte lo stesso con i suoi tool normali, senza memoria persistente.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any

from google.genai import types

# Tempo massimo di una chiamata di memoria, apertura del client compresa se
# e' ancora in corso. La memoria e' SQLite locale e risponde in pochi
# millisecondi: se non ce la fa in 5 secondi qualcosa e' bloccato, e Gemini
# riceve un errore invece di tenere in sospeso la conversazione.
_CALL_TIMEOUT_S = 5.0

# Senza cache (primo avvio, o server o librerie cambiati) start() aspetta il
# client prima della prima connessione: import di fastmcp ~1,4 s, apertura
# meno di 0,1 s. Oltre questo si parte senza memoria.
_AVVIO_S = 20.0
# Quanto al massimo l'apertura del client aspetta il segnale di start(rimanda=...):
# senza connessione a Gemini la memoria si apre lo stesso.
_RINVIO_MASSIMO_S = 15.0

# I nomi che Gemini vede. I tool del server lo hanno gia'; uno aggiunto
# domani senza prefisso potrebbe chiamarsi come un tool nativo
# ("search", "delete") e Gemini non saprebbe piu' quale dei due chiama.
PREFISSO = "memory_"

# Con `parameters_json_schema` (google-genai recenti) lo schema MCP passa
# quasi com'e': il JSON Schema e' la sua lingua. Tenute solo le parole che
# la documentazione dell'API elenca come supportate; FastMCP aggiunge per
# esempio "default", e una parola non riconosciuta puo' far chiudere la
# sessione Live con un 1007.
_USA_JSON_SCHEMA = "parameters_json_schema" in types.FunctionDeclaration.model_fields
_CHIAVI_JSON_SCHEMA = {
    "$id", "$defs", "$ref", "$anchor", "type", "format", "title", "description",
    "enum", "items", "prefixItems", "minItems", "maxItems", "minimum", "maximum",
    "anyOf", "oneOf", "properties", "additionalProperties", "required",
}

# Senza, si converte in `types.Schema`, che accetta ancora meno.
_ALLOWED_SCHEMA_KEYS = {
    "type", "description", "properties", "required",
    "items", "enum", "format", "nullable",
}


def _sanitize_schema(schema: Any) -> dict:
    """Riduce uno JSON Schema MCP alle chiavi accettate da `types.Schema`."""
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


def _schema_json(schema: Any, radice: bool = True) -> Any:
    """Lo schema MCP ridotto alle parole di JSON Schema che l'API accetta."""
    if not isinstance(schema, dict):
        return {"type": "object"} if radice else schema

    pulito: dict[str, Any] = {}
    for chiave, valore in schema.items():
        if chiave not in _CHIAVI_JSON_SCHEMA:
            continue
        if chiave in ("properties", "$defs") and isinstance(valore, dict):
            # Qui le chiavi sono nomi di parametri, non parole dello schema.
            pulito[chiave] = {k: _schema_json(v, False) for k, v in valore.items()}
        elif chiave in ("items", "additionalProperties"):
            pulito[chiave] = _schema_json(valore, False)
        elif chiave in ("anyOf", "oneOf", "prefixItems") and isinstance(valore, list):
            pulito[chiave] = [_schema_json(v, False) for v in valore]
        else:
            pulito[chiave] = valore
    if radice:
        pulito.setdefault("type", "object")
    return pulito


def _first_line_block(text: str, limit: int = 600) -> str:
    """Descrizione compatta: gli schema MCP includono l'intera docstring."""
    return " ".join((text or "").split())[:limit]


def _dichiarazioni(tools: list[Any]) -> tuple[list[types.FunctionDeclaration], dict[str, str]]:
    """I tool MCP come FunctionDeclaration, e da che nome MCP viene ognuno."""
    dichiarazioni: list[types.FunctionDeclaration] = []
    nomi: dict[str, str] = {}
    for tool in tools:
        nome = tool.name if tool.name.startswith(PREFISSO) else PREFISSO + tool.name
        if nome in nomi:
            _di(f"[Memory MCP] ⚠️  '{tool.name}' e '{nomi[nome]}' diventerebbero entrambi '{nome}': tengo il primo")
            continue
        schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
        descrizione = _first_line_block(tool.description or tool.name)
        if _USA_JSON_SCHEMA:
            dichiarazione = types.FunctionDeclaration(
                name=nome, description=descrizione, parameters_json_schema=_schema_json(schema),
            )
        else:
            dichiarazione = types.FunctionDeclaration(
                name=nome, description=descrizione, parameters=types.Schema(**_sanitize_schema(schema)),
            )
        dichiarazioni.append(dichiarazione)
        nomi[nome] = tool.name
    return dichiarazioni, nomi


# ── Le dichiarazioni, conservate fra un avvio e l'altro ────────────────
#
# Senza, la prima connessione a Gemini aspetterebbe l'import di fastmcp
# (1,0-1,4 s) per sapere quali tool offrire. Ma l'elenco e' sempre lo
# stesso finche' non cambiano il server o le librerie: lo si tiene su
# disco, la connessione parte subito, e il client si apre intanto nel suo
# thread.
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


def _leggi_cache() -> tuple[list[types.FunctionDeclaration], dict[str, str]]:
    """Le dichiarazioni conservate e i loro nomi MCP, se valgono ancora."""
    try:
        dati = json.loads(_CACHE.read_text(encoding="utf-8"))
        if dati.get("impronta") != _impronta():
            return [], {}
        dichiarazioni = [types.FunctionDeclaration.model_validate(d) for d in dati["dichiarazioni"]]
        nomi = {str(k): str(v) for k, v in dati["nomi"].items()}
        if {d.name for d in dichiarazioni} != set(nomi):
            return [], {}
        return dichiarazioni, nomi
    except Exception:
        return [], {}            # assente, rovinata o di un'altra versione: si rifa'


def _in_json(dichiarazioni: list[types.FunctionDeclaration]) -> list[dict]:
    return [d.model_dump(mode="json", exclude_none=True) for d in dichiarazioni]


def _scrivi_cache(dichiarazioni: list[types.FunctionDeclaration], nomi: dict[str, str]) -> None:
    try:
        _CACHE.parent.mkdir(parents=True, exist_ok=True)
        _CACHE.write_text(json.dumps({
            "impronta": _impronta(),
            "dichiarazioni": _in_json(dichiarazioni),
            "nomi": nomi,
        }, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        _di(f"[Memory MCP] ⚠️  Dichiarazioni non salvate ({e}): al prossimo avvio si rifanno")


def _di(messaggio: str) -> None:
    # Un log che non si puo' scrivere (console senza UTF-8 per le emoji,
    # uscita chiusa) non deve spegnere la memoria: nel thread del client
    # un'eccezione qui lo chiuderebbe.
    try:
        print(messaggio)
    except Exception:
        pass


def _risolvi(futuro: concurrent.futures.Future, valore: bool) -> None:
    # Chi aspettava puo' aver gia' smesso (start() fuori tempo): il futuro
    # e' annullato, e il thread non deve morire per questo.
    try:
        futuro.set_result(valore)
    except concurrent.futures.InvalidStateError:
        pass


class _Vita:
    """Un client MCP aperto: il suo thread, il suo ciclo, il suo stato.

    Una per ogni start(): se il bridge viene fermato e riavviato (succede
    nei test), il thread di prima scrive solo nella sua, e non puo'
    guastare quella nuova.
    """

    def __init__(self) -> None:
        self.ciclo = asyncio.new_event_loop()
        # Gli Event e il Lock si legano al ciclo che li usa per primo, e li
        # usa solo questo: creati qui vanno bene.
        self.aperto = asyncio.Event()     # client pronto, o non lo sara' mai
        self.fine = asyncio.Event()       # stop(): chiudi il client ed esci
        self.turno = asyncio.Lock()
        self.pronto: concurrent.futures.Future[bool] = concurrent.futures.Future()
        self.client: Any = None
        self.errore: str | None = None
        self.guasto = False
        self.dichiarazioni: list[types.FunctionDeclaration] = []
        self.nomi: dict[str, str] = {}    # nome per Gemini -> nome del tool MCP
        # Chi affida una chiamata al ciclo e chi lo chiude passano di qui:
        # una chiamata affidata a un ciclo gia' chiuso non partirebbe mai, e
        # chi la aspetta resterebbe appeso fino al timeout.
        self.porta = threading.Lock()
        self.chiusa = False
        # Se c'e', il client si apre solo quando questo segnale scatta (o
        # dopo _RINVIO_MASSIMO_S): vedi start(rimanda=...).
        self.rimanda: threading.Event | None = None
        self.thread = threading.Thread(target=self._gira, name="memoria-mcp", daemon=True)

    def _gira(self) -> None:
        asyncio.set_event_loop(self.ciclo)
        try:
            self.ciclo.run_until_complete(self._vivi())
        finally:
            with self.porta:
                self.chiusa = True
            try:
                # Le chiamate affidate prima della chiusura finiscono (con
                # "memoria non disponibile": il client non c'e' piu').
                self.ciclo.run_until_complete(self._svuota())
                self.ciclo.run_until_complete(self.ciclo.shutdown_asyncgens())
            finally:
                self.ciclo.close()

    @staticmethod
    async def _svuota() -> None:
        await asyncio.sleep(0)            # quelle appena affidate diventano compiti
        altri = asyncio.all_tasks() - {asyncio.current_task()}
        if altri:
            await asyncio.wait(altri, timeout=1.0)

    def affida(self, nome_mcp: str, args: dict[str, Any]) -> concurrent.futures.Future[dict[str, Any]] | None:
        """Manda la chiamata al ciclo della memoria; None se e' gia' chiuso."""
        with self.porta:
            if self.chiusa:
                return None
            return asyncio.run_coroutine_threadsafe(self.chiama(nome_mcp, args), self.ciclo)

    async def _vivi(self) -> None:
        try:
            if self.rimanda is not None:
                # Le dichiarazioni vengono dalla cache, quindi a Gemini non
                # manca niente: l'import aspetta che la voce sia connessa,
                # invece di contenderle la CPU proprio mentre si connette.
                # Guardando anche `fine`: uno stop() in questo momento non
                # deve aspettare il segnale (lo spegnimento ha un tetto).
                scadenza = time.monotonic() + _RINVIO_MASSIMO_S
                while not (self.rimanda.is_set() or self.fine.is_set()) and time.monotonic() < scadenza:
                    await asyncio.sleep(0.05)
                if self.fine.is_set():
                    return                # fermato mentre si aspettava
            inizio = time.perf_counter()
            # Importati qui, nel thread della memoria: sono ~1 s di CPU che
            # nel ciclo della voce lo fermerebbero per tutto quel tempo.
            from fastmcp import Client

            from memory_mcp_server import mcp

            if self.fine.is_set():
                return                    # fermato mentre si importava
            async with Client(mcp) as client:
                dichiarazioni, nomi = _dichiarazioni(await client.list_tools())
                if not dichiarazioni:
                    raise RuntimeError("il server non espone nessun tool")
                if _in_json(dichiarazioni) != _in_json(self.dichiarazioni) or nomi != self.nomi:
                    _scrivi_cache(dichiarazioni, nomi)
                self.dichiarazioni, self.nomi = dichiarazioni, nomi
                self.client = client
                self.aperto.set()
                _risolvi(self.pronto, True)
                _di(f"[Memory MCP] ✅ Client aperto in {(time.perf_counter() - inizio) * 1000:.0f} ms, "
                    f"{len(dichiarazioni)} tool: {', '.join(sorted(nomi))}")
                # Resta aperto fino alla chiusura di V.O.I.D., o a stop().
                await self.fine.wait()
        except Exception as e:
            self.errore = f"{type(e).__name__}: {e}"
            self.guasto = True
            _di(f"[Memory MCP] ⚠️  Bridge non disponibile ({self.errore}) — memoria persistente disattivata")
        finally:
            self.client = None
            # Chi aspettava il client riceve "non disponibile", non resta appeso.
            self.aperto.set()
            _risolvi(self.pronto, False)

    async def chiama(self, nome_mcp: str, args: dict[str, Any]) -> dict[str, Any]:
        """Gira nel ciclo della memoria."""
        await self.aperto.wait()
        client = self.client
        if client is None:
            return {"error": f"Memoria non disponibile ({self.errore or 'client MCP chiuso'})."}
        # Una alla volta sulla stessa connessione: Gemini puo' chiedere piu'
        # tool di memoria nello stesso turno.
        async with self.turno:
            esito = await client.call_tool(nome_mcp, args, raise_on_error=False)
        testo = _result_text(esito)
        if getattr(esito, "is_error", False):
            return {"error": testo}
        return {"result": testo}


class MemoryMCPBridge:
    """Espone i tool del server MCP di memoria alla sessione Gemini Live."""

    def __init__(self) -> None:
        self._vita: _Vita | None = None

    # ------------------------------------------------------------------ ciclo di vita

    async def start(self, rimanda: threading.Event | None = None) -> bool:
        """Apre il client MCP nel suo thread e prepara le FunctionDeclaration.

        Restituisce True se ci sono tool di memoria da offrire a Gemini.
        Non solleva mai: un fallimento qui non deve impedire l'avvio di V.O.I.D..

        Con la cache valida torna subito, con le dichiarazioni dal disco, e
        il client si apre intanto nel suo thread. Senza, aspetta il client
        (al massimo _AVVIO_S) e scrive la cache.

        `rimanda`: con la cache valida, il client si apre solo quando questo
        segnale scatta (main.py lo fa a voce connessa). Senza cache non conta:
        le dichiarazioni servono prima della connessione.
        """
        if self._vita is not None:
            return bool(self.declarations)
        try:
            vita = _Vita()
            vita.dichiarazioni, vita.nomi = _leggi_cache()
            if vita.dichiarazioni:
                vita.rimanda = rimanda
            self._vita = vita
            vita.thread.start()
            if vita.dichiarazioni:
                _di(f"[Memory MCP] ✅ {len(vita.dichiarazioni)} tool dalla cache, client in apertura: "
                    f"{', '.join(sorted(vita.nomi))}")
                return True
            return await asyncio.wait_for(asyncio.wrap_future(vita.pronto), timeout=_AVVIO_S)
        except TimeoutError:
            # Il thread continua: se il client si apre piu' tardi, la
            # memoria arriva con la connessione successiva.
            _di(f"[Memory MCP] ⚠️  Client non aperto in {_AVVIO_S:.0f} s — V.O.I.D. parte senza memoria persistente")
            return False
        except Exception as e:
            vita = self._vita
            if vita is not None and not vita.thread.is_alive():
                self._vita = None
            _di(f"[Memory MCP] ⚠️  Bridge non avviato ({type(e).__name__}: {e}) — memoria persistente disattivata")
            return False

    async def stop(self) -> None:
        """Chiude il client MCP e il suo thread. Idempotente."""
        vita, self._vita = self._vita, None
        if vita is None:
            return
        try:
            vita.ciclo.call_soon_threadsafe(vita.fine.set)
        except RuntimeError:
            pass                        # il ciclo e' gia' finito da solo
        if vita.thread.is_alive():
            await asyncio.to_thread(vita.thread.join, 5.0)

    # ------------------------------------------------------------------ uso

    @property
    def declarations(self) -> list[types.FunctionDeclaration]:
        """Le FunctionDeclaration da unire a quelle native nel config Live.

        Vuota se il client non si e' potuto aprire: alla connessione dopo
        Gemini non si sente offrire una memoria che non risponde.
        """
        vita = self._vita
        if vita is None or vita.guasto:
            return []
        return list(vita.dichiarazioni)

    @property
    def tool_names(self) -> set[str]:
        return {d.name for d in self.declarations if d.name}

    @property
    def last_error(self) -> str | None:
        return self._vita.errore if self._vita is not None else None

    def handles(self, name: str) -> bool:
        """True se la tool_call va instradata al server MCP.

        Resta vero anche a client guasto, per i nomi gia' offerti a Gemini
        dalla cache: rispondono "memoria non disponibile" invece di finire
        fra i tool sconosciuti.
        """
        vita = self._vita
        return vita is not None and name in vita.nomi

    async def call(self, name: str, args: Any) -> dict[str, Any]:
        """Inoltra una tool_call al server MCP: {"result": testo} o {"error": motivo}.

        Non solleva mai (l'annullamento del compito si', come deve), e non
        aspetta piu' di _CALL_TIMEOUT_S. Ogni chiamata lascia una riga
        [MEMORY] nel log.
        """
        inizio = time.perf_counter()
        try:
            risposta = await asyncio.wait_for(self._inoltra(name, dict(args or {})), timeout=_CALL_TIMEOUT_S)
        except TimeoutError:
            risposta = {"error": f"La memoria non ha risposto entro {_CALL_TIMEOUT_S:g} secondi."}
        except Exception as e:
            risposta = {"error": f"{type(e).__name__}: {e}"}
        _registra(name, args, inizio, risposta)
        return risposta

    async def _inoltra(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        vita = self._vita
        if vita is None or name not in vita.nomi:
            return {"error": f"'{name}' non e' uno strumento di memoria attivo."}
        futuro = vita.affida(vita.nomi[name], args)
        if futuro is None:
            return {"error": f"Memoria non disponibile ({vita.errore or 'il client MCP e chiuso'})."}
        return await asyncio.wrap_future(futuro)


def _registra(nome: str, args: Any, inizio: float, risposta: dict[str, Any]) -> None:
    """[MEMORY] nome tool | argomenti | durata ms | ok/errore"""
    ms = (time.perf_counter() - inizio) * 1000
    try:
        argomenti = json.dumps(args, ensure_ascii=False, default=str)
    except Exception:
        argomenti = repr(args)
    if len(argomenti) > 160:
        argomenti = argomenti[:157] + "..."
    # Su una riga sola: gli errori di validazione di pydantic ne hanno dieci.
    esito = "ok" if "error" not in risposta else " ".join(f"errore: {risposta['error']}".split())[:200]
    _di(f"[MEMORY] {nome} | {argomenti} | {ms:.0f} ms | {esito}")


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
