"""
bench_azioni.py
----------------
Misura i tempi delle azioni di V.O.I.D.: non quanto ci mette Gemini a
rispondere (lo decide l'API), ma quanto ci mette V.O.I.D. a fare la sua
parte fra la richiesta del modello e la risposta che gli torna indietro.

Il 2026-09-17 sono state fatte tre cose per accorciare quella parte:

  1. i tool chiesti nello stesso turno non aspettano piu' l'uno il turno
     dell'altro: partono insieme, tranne quelli che toccano la stessa
     risorsa (schermo, appunti, audio), che restano in fila perche'
     altrimenti si pesterebbero i piedi;
  2. le quattro ricerche di `deep_investigation` partono insieme invece
     che una dopo l'altra;
  3. il client di Gemini e quello di ClasseViva sono uno solo, riusato,
     invece di essere costruiti da capo a ogni chiamata (dentro c'e' un
     pool di connessioni: rifarlo vuol dire rifare l'handshake TLS).

Questo banco tiene ferme quelle tre cose. Non usa la rete e non spende
quota: i tool sono finti e le attese sono `asyncio.sleep`, quindi quello
che si misura e' l'impalcatura — che e' esattamente la parte che il
progetto controlla.

Attenzione a leggerlo: i numeri assoluti dipendono dalla macchina. Quello
che conta sono i rapporti — "insieme" deve costare circa la meta' (o un
quarto) di "in fila", non 0,52 s invece di 1,04 s.

Uso:
    python bench_azioni.py
"""

from __future__ import annotations

import ast
import asyncio
import builtins
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import main as M
from core.console import assicura_utf8

# Prima di qualunque print: i messaggi hanno emoji e simboli.
assicura_utf8()

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def esito(t: float) -> str:
    return f"({t * 1000:.0f} ms)"


@contextmanager
def zitto() -> Iterator[None]:
    """Mette a tacere il finto V.O.I.D. mentre lavora.

    I metodi verdi delle corsie stampano come quelli veri — "[VOID] 📞 ..."
    a ogni chiamata, e il traceback quando un tool fallisce. Qui i tool
    sono finti e i guai sono apposta: quel chiasso non e' un sintomo, e
    in mezzo ai numeri si legge male.
    """
    vero_print, vero_traceback = builtins.print, M.traceback.print_exc
    builtins.print = lambda *a, **k: None
    M.traceback.print_exc = lambda *a, **k: None
    try:
        yield
    finally:
        builtins.print = vero_print
        M.traceback.print_exc = vero_traceback


# ══════════════════════════════════════════════════════════════════════
#  Un finto V.O.I.D., con i metodi veri delle corsie
# ══════════════════════════════════════════════════════════════════════
#
# Non si costruisce un VoidLive vero — vorrebbe UI, sessione e memoria.
# Si prendono i metodi di produzione e li si presta a questo oggetto:
# `_corsia`, `_tool_in_corsia` e `_tool_al_sicuro` sono quelli veri, non
# copie, quindi quello che si misura e' il codice che gira davvero.
# L'unica cosa finta e' `_execute_tool`, che aspetta e prende nota.


class Finto:
    _RISORSE_TOOL = M.VoidLive._RISORSE_TOOL
    _corsia = M.VoidLive._corsia
    _tool_in_corsia = M.VoidLive._tool_in_corsia
    _tool_al_sicuro = M.VoidLive._tool_al_sicuro

    def __init__(self, durata: float, guaio: bool = False):
        self._corsie: dict[str, asyncio.Lock] = {}
        self.durata = durata
        self.guaio = guaio
        self.tracce: list[tuple[str, float, float]] = []

    async def _execute_tool(self, fc: Any) -> Any:
        inizio = time.perf_counter()
        await asyncio.sleep(self.durata)
        self.tracce.append((fc.name, inizio, time.perf_counter()))
        if self.guaio:
            raise RuntimeError("apposta")
        return M.types.FunctionResponse(id=fc.id, name=fc.name, response={"result": "ok"})


def chiamata(nome: str, indice: int = 0) -> Any:
    return M.types.FunctionCall(id=f"{nome}-{indice}", name=nome, args={})


async def turno(finto: Finto, nomi: list[str]) -> tuple[float, list[Any]]:
    """Un turno come lo esegue il ciclo di ricezione: `gather`, non un `for`."""
    inizio = time.perf_counter()
    risposte = await asyncio.gather(
        *(finto._tool_in_corsia(chiamata(n, i)) for i, n in enumerate(nomi))
    )
    return time.perf_counter() - inizio, list(risposte)


async def insieme(nomi: list[str], durata: float, guaio: bool = False) -> tuple[float, list[Any]]:
    """Un turno di tool, in silenzio."""
    with zitto():
        return await turno(Finto(durata, guaio), nomi)


async def in_fila(nomi: list[str], durata: float) -> float:
    """Gli stessi tool, ma uno dopo l'altro come si faceva prima."""
    with zitto():
        finto = Finto(durata)
        inizio = time.perf_counter()
        for i, n in enumerate(nomi):
            await finto._tool_in_corsia(chiamata(n, i))
        return time.perf_counter() - inizio


# ══════════════════════════════════════════════════════════════════════


async def prova_parallelo() -> None:
    print("\n--- 1. Due tool indipendenti nello stesso turno (0,5 s ciascuno) ---")
    nomi = ["web_search", "conversazioni"]

    fila = await in_fila(nomi, 0.5)
    parallelo, _ = await insieme(nomi, 0.5)
    print(f"  in fila {fila * 1000:>6.0f} ms   insieme {parallelo * 1000:>6.0f} ms")

    check("partono insieme, non in fila", parallelo < fila * 0.7,
          f"(risparmiati {(fila - parallelo) * 1000:.0f} ms su {fila * 1000:.0f})")
    check("insieme costano quanto il piu' lento, non la somma",
          parallelo < 0.65, esito(parallelo))


async def prova_corsie() -> None:
    print("\n--- 2. Le corsie tengono in fila chi tocca la stessa risorsa ---")

    schermo = ["computer_control", "muovi_e_clicca"]
    fila = await in_fila(schermo, 0.3)
    in_corsia, _ = await insieme(schermo, 0.3)
    check("due tool dello schermo restano in fila (se no si pestano i piedi)",
          in_corsia >= fila * 0.9,
          f"(insieme {in_corsia * 1000:.0f} ms, in fila {fila * 1000:.0f} ms)")

    misto, _ = await insieme(["computer_control", "web_search"], 0.3)
    check("schermo e non-schermo invece insieme", misto < 0.5, esito(misto))

    appunti, _ = await insieme(["leggi_appunti", "scrivi_appunti"], 0.3)
    check("gli appunti sono una risorsa a parte, e fra loro si aspettano",
          appunti >= 0.55, esito(appunti))

    condivisa, _ = await insieme(["scrivi_appunti", "web_search"], 0.3)
    check("gli appunti non bloccano una ricerca", condivisa < 0.5, esito(condivisa))

    audio, _ = await insieme(["spotify", "youtube_video"], 0.3)
    check("chi suona non sovrappone due riproduzioni", audio >= 0.55, esito(audio))


def prova_mappa() -> None:
    print("\n--- 3. La mappa delle corsie e' completa e senza refusi ---")

    veri = {t["name"] for t in M.TOOL_DECLARATIONS}
    mappa = M.VoidLive._RISORSE_TOOL

    sconosciuti = sorted(n for n in mappa if n not in veri)
    check("nessuna corsia assegnata a un tool che non esiste", not sconosciuti, f"({sconosciuti})")

    corsie = sorted(set(mappa.values()))
    print(f"  {len(mappa)} tool in {len(corsie)} corsie: {', '.join(corsie)}")

    # I tool che guidano lo schermo sono quelli che, restando fuori dalla
    # mappa, farebbero danni veri. Questo e' il controllo che conta: se
    # se ne aggiunge uno e ci si dimentica di dichiararlo, si vede qui.
    deve_esserci = {
        "open_app", "digita_testo", "muovi_e_clicca", "scorri_pagina",
        "computer_control", "computer_settings", "desktop_control",
        "screen_process", "homework_help", "compiti_libro", "studio_libro",
        "browser_control", "tiktok_control",
        "leggi_appunti", "scrivi_appunti",
        "spotify", "controlla_musica", "regola_volume", "youtube_video",
    }
    mancanti = sorted(deve_esserci - set(mappa))
    check("tutti i tool che toccano qualcosa di condiviso sono dichiarati",
          not mancanti, f"(mancano: {mancanti})")


async def prova_ordine() -> None:
    print("\n--- 4. Le risposte tornano nell'ordine in cui sono state chieste ---")

    _, risposte = await insieme(["web_search", "conversazioni", "matematica"], 0.01)
    ids = [r.id for r in risposte]
    check("l'ordine e' quello delle chiamate, non quello in cui finiscono",
          ids == ["web_search-0", "conversazioni-1", "matematica-2"], f"({ids})")


async def prova_errore() -> None:
    print("\n--- 5. Un tool che fallisce non porta con se' gli altri ---")

    _, risposte = await insieme(["web_search", "conversazioni"], 0.1, guaio=True)
    check("tutte e due rispondono lo stesso", len(risposte) == 2, f"({len(risposte)})")
    check("e l'errore arriva a Gemini come risultato, non come eccezione",
          all("failed" in r.response["result"] for r in risposte),
          f"({risposte[0].response['result']!r})")


async def prova_investigazione() -> None:
    print("\n--- 6. Le quattro ricerche dell'indagine partono insieme (0,25 s finte) ---")
    import actions.web_search as W

    partenze: list[float] = []

    def finta_ricerca(query: str, giudizio: str | None = None) -> str:
        partenze.append(time.perf_counter())
        time.sleep(0.25)
        return "materiale"

    class ClientFinto:
        """Regge il posto del client vero: la sintesi finale non e' quello
        che si sta misurando, e senza rete fallirebbe. Si fa fallire
        subito e apposta, cosi' `_investigate` restituisce il materiale
        grezzo senza uscire."""

        def __init__(self) -> None:
            self.models = self

        def generate_content(self, **_kw: Any) -> Any:
            raise RuntimeError("sintesi non provata")

    vera_ricerca, vero_client = W._gemini_search, W.client_genai
    W._gemini_search = finta_ricerca  # type: ignore[assignment]
    W.client_genai = lambda *a, **k: ClientFinto()  # type: ignore[assignment]
    try:
        with zitto():
            inizio = time.perf_counter()
            W._investigate("argomento di prova")
            durata = time.perf_counter() - inizio
    finally:
        W._gemini_search = vera_ricerca  # type: ignore[assignment]
        W.client_genai = vero_client  # type: ignore[assignment]

    check("sono quattro", len(partenze) == 4, f"({len(partenze)})")
    if len(partenze) == 4:
        apertura = max(partenze) - min(partenze)
        check("partono tutte entro pochi ms l'una dall'altra", apertura < 0.05, esito(apertura))
        check("il giro dura quanto una ricerca, non quanto quattro",
              durata < 0.25 * 2.5, esito(durata))


def prova_client() -> None:
    print("\n--- 7. Il client di Gemini e quello di ClasseViva si costruiscono una volta sola ---")
    from core import client_ia

    client_ia.dimentica()
    inizio = time.perf_counter()
    a = client_ia.client_genai()
    prima = time.perf_counter() - inizio
    b = client_ia.client_genai()
    check("due chiamate danno lo stesso oggetto", a is b)

    inizio = time.perf_counter()
    for _ in range(100):
        client_ia.client_genai()
    cento = time.perf_counter() - inizio
    check("e chiederlo di nuovo non costa niente", cento < prima,
          f"(prima {prima * 1000:.0f} ms, cento poi {cento * 1000:.1f} ms)")

    check("un timeout diverso e' un client diverso",
          client_ia.client_genai(150_000) is not a)

    # ClasseViva: stesso discorso, con httpx.
    import actions.classeviva_control as CV

    CV._trasporto = None
    x = CV._client()
    check("ClasseViva riusa lo stesso client", x is CV._client())

    CV._trasporto = CV.httpx.MockTransport(lambda r: CV.httpx.Response(200, json={}))
    check("ma lo rifa' quando cambia il trasporto (i test ne hanno bisogno)",
          CV._client() is not x)
    CV._trasporto = None


def prova_claude_code() -> None:
    print("\n--- 8. La ricerca di `claude` si fa una volta sola ---")
    import actions.claude_code as C

    vera = C._cerca
    chiamate = {"n": 0}

    def contata() -> str | None:
        chiamate["n"] += 1
        return "C:/finto/claude.exe"

    C._cerca = contata  # type: ignore[assignment]
    C._eseguibile, C._eseguibile_cercato = None, False
    try:
        for _ in range(5):
            C.eseguibile()
        check("cinque `chiedi` = una ricerca sul disco", chiamate["n"] == 1, f"({chiamate['n']})")

        C.installato()
        check("ma `installato()` guarda di nuovo, per chi l'ha appena messo",
              chiamate["n"] == 2, f"({chiamate['n']})")
    finally:
        C._cerca = vera  # type: ignore[assignment]
        C._eseguibile, C._eseguibile_cercato = None, False


def prova_peso_tool() -> None:
    print("\n--- 9. Quanto pesano le dichiarazioni dei tool ---")
    # Riferimento misurato il 2026-09-17, prima della potatura. Le
    # dichiarazioni si mandano una volta per connessione, non a ogni
    # turno: e' il motivo per cui questo numero conta meno di quanto
    # sembri, e la potatura si e' fermata dove era sicura.
    prima = 47_397

    sorgente = Path(M.__file__).read_text(encoding="utf-8")
    dichiarazioni: list[dict[str, Any]] = []
    for nodo in ast.parse(sorgente).body:
        if isinstance(nodo, ast.Assign) and any(
                getattr(t, "id", "") == "TOOL_DECLARATIONS" for t in nodo.targets):
            dichiarazioni = ast.literal_eval(nodo.value)
            break

    if not dichiarazioni:
        check("TOOL_DECLARATIONS trovato in main.py", False)
        return

    adesso = len(json.dumps(dichiarazioni))
    print(f"  {len(dichiarazioni)} tool: {adesso:,} byte (prima {prima:,})")
    check("nessun tool perso per strada", len(dichiarazioni) == 49, f"({len(dichiarazioni)})")
    check("e nessuno e' cresciuto", adesso <= prima,
          f"({(adesso - prima) / prima * 100:+.1f}%)")


async def main_async() -> None:
    await prova_parallelo()
    await prova_corsie()
    prova_mappa()
    await prova_ordine()
    await prova_errore()
    await prova_investigazione()
    prova_client()
    prova_claude_code()
    prova_peso_tool()


def main() -> int:
    asyncio.run(main_async())
    print(f"\n{ok} superati, {fail} falliti")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
