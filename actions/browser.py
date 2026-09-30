"""Un browser pilotato da V.O.I.D.: lo strumento `browser_control`.

Aprire un sito, cercare, cliccare, scrivere nei campi, scorrere, leggere
il testo della pagina, fotografarla, schede avanti e indietro. Si pilota
con Playwright un browser vero e visibile — Chrome, Edge, Brave, Vivaldi,
Opera, Firefox — e se ne possono tenere aperti piu' d'uno.

Come e' fatto:
- **Ogni browser ha un thread suo** (`Sessione`), che possiede Playwright
  (l'API sincrona vuole un thread solo) e prende i lavori da una coda. Chi
  chiama aspetta il risultato al massimo `ATTESA_S`: una pagina appesa non
  ferma il pool dei tool.
- **Il profilo e' di V.O.I.D.**, uno per browser, in `~/.void_profiles`:
  i siti su cui l'utente entra da li' se li ricordano. Il profilo vero
  dell'utente non si usa: Chrome e Edge (dalla versione 136) non si lasciano
  pilotare sul profilo di tutti i giorni, e un browser gia' aperto lo tiene
  bloccato.
- **Si apre solo http e https**: un indirizzo `file://` farebbe leggere al
  modello i file del disco attraverso la pagina.
- **Le fotografie** vanno sul Desktop, o in un'altra cartella dell'utente
  se il percorso ce lo porta davvero; mai fuori.
"""

from __future__ import annotations

import os
import queue
import re
import shutil
import threading
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import TimeoutError as TempoScaduto
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

ATTESA_S = 60.0
ATTESA_PAGINA_MS = 30_000
ATTESA_ELEMENTO_MS = 8_000
TESTO_MAX = 4_000
PROFILI = Path.home() / ".void_profiles"
# Visibile: l'utente guarda quello che succede. Le prove lo spengono.
VISIBILE = True

MOTORI_DI_RICERCA = {
    "google": "https://www.google.com/search?q=",
    "bing": "https://www.bing.com/search?q=",
    "duckduckgo": "https://duckduckgo.com/?q=",
    "yandex": "https://yandex.com/search/?text=",
}

SINONIMI_BROWSER = {
    "google chrome": "chrome", "google-chrome": "chrome", "microsoft edge": "edge", "msedge": "edge",
    "ms edge": "edge", "mozilla firefox": "firefox", "opera gx": "operagx", "opera_gx": "operagx",
}


class BrowserError(RuntimeError):
    pass


# "javascript:x", "data:…": uno schema senza "//". "localhost:8000" no: dopo i due punti c'e' una porta.
_SCHEMA_SENZA_BARRE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?!\d)")


# ══════════════════════════════════════════════════════════════════════
#  Quale browser, e dove sta
# ══════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class Motore:
    """Come lo lancia Playwright: `tipo` chromium o firefox, e un canale o un eseguibile."""
    tipo: str
    canale: str | None = None
    eseguibile: str | None = None


def _dal_registro(nome_exe: str) -> str | None:
    """Il percorso che Windows registra in App Paths per `nome_exe`."""
    try:
        import winreg
    except ImportError:
        return None
    for radice in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(radice, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{nome_exe}") as k:
                valore = str(winreg.QueryValue(k, None)).strip().strip('"')
        except OSError:
            continue
        if valore and Path(valore).exists():
            return valore
    return None


def _cerca_eseguibile(nome_exe: str, *possibili: Path) -> str | None:
    for p in possibili:
        if p.exists():
            return str(p)
    return _dal_registro(nome_exe) or shutil.which(nome_exe)


def motore_per(nome: str) -> Motore | None:
    """Il motore di un browser per nome, o None se qui non si pilota."""
    locale = Path(os.environ.get("LOCALAPPDATA", ""))
    programmi = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
    if nome == "chrome":
        return Motore("chromium", canale="chrome")
    if nome == "edge":
        return Motore("chromium", canale="msedge")
    if nome == "firefox":
        return Motore("firefox")          # quello di Playwright: il Firefox di tutti i giorni non si pilota
    eseguibili = {
        "brave": ("brave.exe", programmi / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"),
        "vivaldi": ("vivaldi.exe", locale / "Vivaldi" / "Application" / "vivaldi.exe"),
        "opera": ("opera.exe", locale / "Programs" / "Opera" / "opera.exe"),
        "operagx": ("opera.exe", locale / "Programs" / "Opera GX" / "opera.exe"),
    }
    if nome not in eseguibili:
        return None
    nome_exe, predefinito = eseguibili[nome]
    trovato = _cerca_eseguibile(nome_exe, predefinito)
    return Motore("chromium", eseguibile=trovato) if trovato else None


def browser_predefinito() -> str:
    """Il browser che Windows apre per i link, fra quelli che si pilotano; chrome se non si capisce."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\Shell\Associations"
                            r"\UrlAssociations\https\UserChoice") as k:
            prog_id = str(winreg.QueryValueEx(k, "ProgId")[0]).lower()
    except (ImportError, OSError):
        return "chrome"
    for parola, nome in (("msedge", "edge"), ("edge", "edge"), ("firefox", "firefox"), ("brave", "brave"),
                         ("vivaldi", "vivaldi"), ("opera", "opera"), ("chrome", "chrome")):
        if parola in prog_id:
            return nome
    return "chrome"


def nome_browser(testo: str) -> str:
    semplice = " ".join(str(testo or "").lower().split())
    return SINONIMI_BROWSER.get(semplice, semplice)


# ══════════════════════════════════════════════════════════════════════
#  Indirizzi e percorsi
# ══════════════════════════════════════════════════════════════════════

def indirizzo(testo: str) -> str:
    """"instagram" -> https://instagram.com, "it.wikipedia.org/x" -> https://…; solo http e https."""
    t = str(testo or "").strip()
    if not t:
        raise BrowserError("non mi hai detto quale sito aprire")
    if "://" not in t and _SCHEMA_SENZA_BARRE.match(t):
        raise BrowserError("apro solo indirizzi web (http o https)")   # javascript:, mailto:, data:
    if "://" not in t:
        if " " in t:
            raise BrowserError(f"«{t}» non è un indirizzo: per cercarlo usa la ricerca")
        host, barra, resto = t.partition("/")
        nome_host, due_punti, porta = host.partition(":")
        if "." not in nome_host and nome_host != "localhost":
            nome_host += ".com"                              # "instagram" -> instagram.com
        t = "https://" + nome_host + due_punti + porta + barra + resto
    parti = urlparse(t)
    if parti.scheme not in ("http", "https") or not parti.hostname:
        raise BrowserError("apro solo indirizzi web (http o https)")
    return t


def dove_fotografare(grezzo: str | None) -> Path:
    """La fotografia: sul Desktop, o dove dice il percorso se sta in una cartella dell'utente."""
    from actions.apri_file import cartella_nota, cartelle_consentite

    if not grezzo:
        return cartella_nota("desktop") / "void_screenshot.png"
    percorso = Path(str(grezzo).strip().strip('"')).expanduser()
    if not percorso.is_absolute():
        percorso = cartella_nota("desktop") / percorso
    percorso = percorso.resolve()
    if percorso.suffix.lower() != ".png":
        percorso = percorso.with_suffix(".png")
    if not any(percorso.is_relative_to(c) for c in cartelle_consentite()):
        raise BrowserError("la fotografia la salvo solo nelle tue cartelle (Desktop, Documenti, Immagini…)")
    return percorso


# ══════════════════════════════════════════════════════════════════════
#  Una sessione: un browser, un thread
# ══════════════════════════════════════════════════════════════════════

class Sessione:
    """Un browser aperto, con Playwright tutto nel suo thread."""

    def __init__(self, nome: str, motore: Motore) -> None:
        self.nome = nome
        self.motore = motore
        self._coda: queue.Queue[tuple[Callable[[], Any], Future[Any]] | None] = queue.Queue()
        self._contesto: Any = None
        self._pagina: Any = None
        self._thread = threading.Thread(target=self._lavora, name=f"browser-{nome}", daemon=True)
        self._thread.start()

    def _lavora(self) -> None:
        # Playwright parte col primo lavoro, non col thread: una sessione
        # chiusa senza averla usata (uno "switch" e basta) non lo avvia, e
        # fermarlo mentre si sta ancora avviando lascia errori nel log.
        lavoro = self._coda.get()
        if lavoro is None:
            return
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            self._pw = pw
            while lavoro is not None:
                fai, futuro = lavoro
                if futuro.set_running_or_notify_cancel():
                    try:
                        futuro.set_result(fai())
                    except BaseException as e:  # noqa: BLE001 — torna a chi aspetta
                        futuro.set_exception(e)
                lavoro = self._coda.get()
            self._chiudi_contesto()

    def fai(self, lavoro: Callable[[], Any], attesa_s: float = ATTESA_S) -> Any:
        """Esegue `lavoro` nel thread del browser e ne restituisce il risultato."""
        if not self._thread.is_alive():
            raise BrowserError(f"{self.nome} non è più attivo")
        futuro: Future[Any] = Future()
        self._coda.put((lavoro, futuro))
        return futuro.result(timeout=attesa_s)

    def chiudi(self) -> None:
        self._coda.put(None)
        self._thread.join(15)

    # ── dentro il thread ──

    def _chiudi_contesto(self) -> None:
        if self._contesto is not None:
            try:
                self._contesto.close()
            except Exception as e:  # noqa: BLE001 — il browser chiuso a mano dall'utente
                print(f"[Browser] {self.nome}: chiusura: {e}")
        self._contesto = self._pagina = None

    def pagina(self) -> Any:
        """La scheda in uso; apre il browser se non c'e', e una scheda se sono chiuse tutte."""
        if self._contesto is None:
            profilo = PROFILI / self.nome
            profilo.mkdir(parents=True, exist_ok=True)
            opzioni: dict[str, Any] = {"headless": not VISIBILE, "no_viewport": True}
            if self.motore.tipo == "chromium":
                opzioni["args"] = ["--start-maximized", "--no-first-run", "--no-default-browser-check"]
            if self.motore.canale:
                opzioni["channel"] = self.motore.canale
            if self.motore.eseguibile:
                opzioni["executable_path"] = self.motore.eseguibile
            tipo = getattr(self._pw, self.motore.tipo)
            self._contesto = tipo.launch_persistent_context(str(profilo), **opzioni)
            self._pagina = self._contesto.pages[0] if self._contesto.pages else None
            print(f"[Browser] {self.nome} aperto, profilo {profilo}")
        if self._pagina is None or self._pagina.is_closed():
            aperte = [p for p in self._contesto.pages if not p.is_closed()]
            self._pagina = aperte[-1] if aperte else self._contesto.new_page()
        return self._pagina

    def nuova_scheda(self) -> Any:
        self.pagina()
        self._pagina = self._contesto.new_page()
        return self._pagina

    def chiudi_scheda(self) -> bool:
        if self._pagina is None or self._pagina.is_closed():
            return False
        self._pagina.close()
        aperte = [p for p in self._contesto.pages if not p.is_closed()]
        self._pagina = aperte[-1] if aperte else None
        return True


class Sessioni:
    """I browser aperti, e quale e' in uso."""

    def __init__(self) -> None:
        self._aperte: dict[str, Sessione] = {}
        self.attivo = ""
        self._lucchetto = threading.Lock()

    def prendi(self, nome: str | None) -> Sessione:
        scelto = nome_browser(nome or "") or self.attivo or browser_predefinito()
        with self._lucchetto:
            if scelto not in self._aperte:
                motore = motore_per(scelto)
                if motore is None:
                    raise BrowserError(f"non so pilotare «{scelto}» su questo computer")
                self._aperte[scelto] = Sessione(scelto, motore)
            self.attivo = scelto
            return self._aperte[scelto]

    def chiudi(self, nome: str) -> bool:
        with self._lucchetto:
            sessione = self._aperte.pop(nome, None)
            if self.attivo == nome:
                self.attivo = ""
        if sessione is None:
            return False
        sessione.chiudi()
        return True

    def chiudi_tutte(self) -> list[str]:
        with self._lucchetto:
            nomi, sessioni = list(self._aperte), list(self._aperte.values())
            self._aperte.clear()
            self.attivo = ""
        for s in sessioni:
            s.chiudi()
        return nomi

    def elenco(self) -> list[str]:
        with self._lucchetto:
            return list(self._aperte)


SESSIONI = Sessioni()


# ══════════════════════════════════════════════════════════════════════
#  Le azioni, eseguite nel thread del browser
# ══════════════════════════════════════════════════════════════════════

def _vai(s: Sessione, url: str) -> str:
    from playwright.sync_api import Error as ErrorePlaywright

    pagina = s.pagina()
    try:
        pagina.goto(url, wait_until="domcontentloaded", timeout=ATTESA_PAGINA_MS)
    except ErrorePlaywright as e:
        # Un tempo scaduto su una pagina lenta la lascia spesso a meta' ma
        # usabile: conta dove si e' arrivati, non l'eccezione.
        print(f"[Browser] {url}: {type(e).__name__}: {str(e)[:120]}")
    arrivato = pagina.url
    if not arrivato or arrivato == "about:blank":
        return f"Non sono riuscito ad aprire {url}."
    return f"Aperto: {arrivato}"


def _clic(s: Sessione, selettore: str, testo: str) -> str:
    pagina = s.pagina()
    if testo:
        pagina.get_by_text(testo, exact=False).first.click(timeout=ATTESA_ELEMENTO_MS)
        return f"Ho cliccato «{testo}»."
    if selettore:
        pagina.locator(selettore).first.click(timeout=ATTESA_ELEMENTO_MS)
        return f"Ho cliccato {selettore}."
    return "Non mi hai detto su cosa cliccare."


def _scrivi(s: Sessione, selettore: str, testo: str, svuota: bool) -> str:
    pagina = s.pagina()
    campo = pagina.locator(selettore).first if selettore else pagina.locator(":focus")
    if svuota:
        campo.fill("")
    campo.press_sequentially(testo, delay=30)
    return "Ho scritto il testo."


def _clic_da_descrizione(s: Sessione, descrizione: str) -> str:
    """Un pulsante, un link o un campo detto a parole: ruolo, poi testo, poi attributi."""
    pagina = s.pagina()
    for ruolo in ("button", "link", "tab", "menuitem", "searchbox", "textbox"):
        trovati = pagina.get_by_role(ruolo, name=descrizione)
        if trovati.count():
            trovati.first.click(timeout=ATTESA_ELEMENTO_MS)
            return f"Ho cliccato «{descrizione}»."
    tra_virgolette = descrizione.replace("\\", "\\\\").replace('"', '\\"')
    for trovati in (pagina.get_by_text(descrizione, exact=False), pagina.get_by_placeholder(descrizione),
                    pagina.locator(f'[aria-label*="{tra_virgolette}" i], [title*="{tra_virgolette}" i], '
                                   f'[alt*="{tra_virgolette}" i]')):
        if trovati.count():
            trovati.first.click(timeout=ATTESA_ELEMENTO_MS)
            return f"Ho cliccato «{descrizione}»."
    return f"Non trovo «{descrizione}» nella pagina."


def _scrivi_da_descrizione(s: Sessione, descrizione: str, testo: str) -> str:
    pagina = s.pagina()
    for trovati in (pagina.get_by_placeholder(descrizione), pagina.get_by_label(descrizione),
                    pagina.get_by_role("textbox", name=descrizione),
                    pagina.get_by_role("combobox", name=descrizione), pagina.get_by_role("searchbox")):
        if trovati.count():
            campo = trovati.first
            campo.fill("")
            campo.press_sequentially(testo, delay=30)
            return f"Ho scritto in «{descrizione}»."
    return f"Non trovo il campo «{descrizione}»."


def _modulo(s: Sessione, campi: dict[str, Any]) -> str:
    pagina = s.pagina()
    fatti, mancati = [], []
    for selettore, valore in campi.items():
        try:
            pagina.locator(str(selettore)).first.fill(str(valore), timeout=ATTESA_ELEMENTO_MS)
            fatti.append(str(selettore))
        except Exception as e:  # noqa: BLE001 — un campo che manca non ferma gli altri
            mancati.append(f"{selettore} ({type(e).__name__})")
    return (f"Compilati {len(fatti)} campi su {len(campi)}."
            + (f" Non trovati: {', '.join(mancati)}." if mancati else ""))


def _testo(s: Sessione) -> str:
    testo = s.pagina().inner_text("body")
    testo = re.sub(r"\n\s*\n+", "\n", testo).strip()
    return testo[:TESTO_MAX] if testo else "La pagina non ha testo."


def _fotografa(s: Sessione, dove: Path) -> str:
    dove.parent.mkdir(parents=True, exist_ok=True)
    s.pagina().screenshot(path=str(dove))
    return f"Fotografia della pagina salvata: {dove}"


def _storia(s: Sessione, verso: str) -> str:
    pagina = s.pagina()
    {"back": pagina.go_back, "forward": pagina.go_forward, "reload": pagina.reload}[verso](timeout=15_000)
    return {"back": "Tornato indietro", "forward": "Andato avanti", "reload": "Ricaricata"}[verso] + f": {pagina.url}"


def leggi_pagina(url: str, pronta: Callable[[str], bool], entro_s: float = 20.0,
                 biscotti: list[dict[str, str]] | None = None, browser: str | None = None) -> tuple[str, str]:
    """Apre `url` nel browser in uso e ne da' (indirizzo raggiunto, testo della pagina).

    Per le pagine che si riempiono dopo il caricamento (Google Voli): il
    testo si rilegge ogni mezzo secondo finche' `pronta(testo)` dice di si',
    o fino a `entro_s`, e si restituisce com'e' in quel momento. I
    `biscotti` si mettono prima di aprire (quello del consenso di Google).
    """
    indirizzo_buono = indirizzo(url)
    s = SESSIONI.prendi(browser)

    def lavoro() -> tuple[str, str]:
        pagina = s.pagina()
        if biscotti:
            s._contesto.add_cookies(biscotti)
        _vai(s, indirizzo_buono)
        testo = ""
        for _ in range(max(1, int(entro_s * 2))):
            testo = pagina.inner_text("body")
            if pronta(testo):
                break
            pagina.wait_for_timeout(500)
        return pagina.url, testo

    return s.fai(lavoro, attesa_s=entro_s + ATTESA_PAGINA_MS / 1000 + 10)


# ══════════════════════════════════════════════════════════════════════
#  Lo strumento
# ══════════════════════════════════════════════════════════════════════

AZIONI = ("go_to", "search", "click", "type", "scroll", "fill_form", "smart_click", "smart_type", "get_text",
          "get_url", "press", "new_tab", "close_tab", "screenshot", "back", "forward", "reload", "switch",
          "list_browsers", "close", "close_all")


def _una_azione(azione: str, p: dict[str, Any]) -> str:
    if azione == "list_browsers":
        aperti = SESSIONI.elenco()
        if not aperti:
            return "Non ho nessun browser aperto."
        return "Browser aperti: " + ", ".join(n + (" (in uso)" if n == SESSIONI.attivo else "") for n in aperti)
    if azione == "close_all":
        chiusi = SESSIONI.chiudi_tutte()
        return "Ho chiuso " + ", ".join(chiusi) + "." if chiusi else "Non c'era nessun browser aperto."
    if azione == "close":
        nome = nome_browser(p.get("browser") or "") or SESSIONI.attivo
        return f"Ho chiuso {nome}." if nome and SESSIONI.chiudi(nome) else "Non ho quel browser aperto."

    if azione == "switch":
        chiesto = p.get("browser") or p.get("target")
        if not chiesto:
            return "Non mi hai detto quale browser usare."
        return f"Adesso uso {SESSIONI.prendi(chiesto).nome}."
    # Prima si controlla quello che arriva dal modello, poi si apre il
    # browser: un indirizzo rifiutato non deve far partire niente.
    url = indirizzo(p.get("url", "")) if azione == "go_to" or (azione == "new_tab" and p.get("url")) else ""
    dove = dove_fotografare(p.get("path")) if azione == "screenshot" else None
    s = SESSIONI.prendi(p.get("browser"))
    if azione == "go_to":
        return s.fai(lambda: _vai(s, url))
    if azione == "search":
        cosa = str(p.get("query") or "").strip()
        if not cosa:
            return "Non mi hai detto cosa cercare."
        base = MOTORI_DI_RICERCA.get(str(p.get("engine") or "google").lower(), MOTORI_DI_RICERCA["google"])
        return s.fai(lambda: _vai(s, base + quote_plus(cosa)))
    if azione == "new_tab":
        return s.fai(lambda: (s.nuova_scheda(), _vai(s, url) if url else "Ho aperto una scheda nuova.")[1])
    if azione == "close_tab":
        return s.fai(lambda: "Ho chiuso la scheda." if s.chiudi_scheda() else "Non c'è una scheda aperta da chiudere.")
    if azione == "click":
        return s.fai(lambda: _clic(s, str(p.get("selector") or ""), str(p.get("text") or "")))
    if azione == "type":
        return s.fai(lambda: _scrivi(s, str(p.get("selector") or ""), str(p.get("text") or ""),
                                     p.get("clear_first", True) is not False))
    if azione == "smart_click":
        return s.fai(lambda: _clic_da_descrizione(s, str(p.get("description") or "")))
    if azione == "smart_type":
        return s.fai(lambda: _scrivi_da_descrizione(s, str(p.get("description") or ""), str(p.get("text") or "")))
    if azione == "fill_form":
        campi = p.get("fields") or {}
        if not isinstance(campi, dict) or not campi:
            return "Non mi hai detto quali campi compilare."
        return s.fai(lambda: _modulo(s, campi))
    if azione == "scroll":
        passo = max(50, min(5000, int(p.get("amount") or 500)))
        verso = -1 if str(p.get("direction") or "down").lower() == "up" else 1
        return s.fai(lambda: (s.pagina().mouse.wheel(0, verso * passo), "Ho fatto scorrere la pagina.")[1])
    if azione == "press":
        tasto = str(p.get("key") or "Enter")
        return s.fai(lambda: (s.pagina().keyboard.press(tasto), f"Ho premuto {tasto}.")[1])
    if azione == "get_text":
        return s.fai(lambda: _testo(s))
    if azione == "get_url":
        return s.fai(lambda: s.pagina().url)
    if azione == "screenshot" and dove is not None:
        return s.fai(lambda: _fotografa(s, dove))
    if azione in ("back", "forward", "reload"):
        return s.fai(lambda: _storia(s, azione))
    return f"Col browser non so fare «{azione}»."


def browser_control(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    p = parameters or {}
    azione = str(p.get("action") or "").strip().lower()
    try:
        risultato = _una_azione(azione, p)
    except BrowserError as e:
        risultato = f"Non l'ho fatto: {e}."
    except TempoScaduto:
        risultato = f"Il browser non ha finito «{azione}» in {ATTESA_S:.0f} secondi."
    except Exception as e:  # noqa: BLE001 — gli errori di Playwright non hanno una radice importabile qui
        print(f"[Browser] {azione}: {type(e).__name__}: {e}")
        risultato = f"Col browser «{azione}» non è riuscito: {str(e).splitlines()[0][:160]}"
    print(f"[Browser] {azione}: {risultato[:100]}")
    if player is not None:
        player.write_log(f"[browser] {risultato[:60]}")
    return risultato
