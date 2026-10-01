"""
dashboard/server.py
-------------------
La dashboard del telefono: una pagina web servita da V.O.I.D. (FastAPI e
uvicorn, porta 8000) da cui si scrivono comandi, si mandano e si
riprendono file e si accende il microfono del telefono.
Da fuori casa ci si arriva con Tailscale (dashboard/tailscale.py).

Chi entra:
- **la chiave di sei caratteri** che V.O.I.D. mostra sul PC (o il QR che la
  contiene): vale dieci minuti e una volta sola, e chi ne sbaglia troppe
  resta fuori per un po';
- dopo, **un gettone di accesso** che vale una giornata (DURATA_SESSIONE_S);
- col QR il telefono riceve anche **un gettone suo**, che lo fa rientrare da
  solo per un mese (DURATA_DISPOSITIVO_S), finche' V.O.I.D. resta acceso.

I comandi viaggiano cifrati: AES-256-CBC con una chiave ricavata dalla
chiave di sei caratteri (SHA-256 della chiave piu' un sale), come li cifra
app.html con CryptoJS. In casa la pagina va in http, e cosi' un comando non
passa in chiaro sulla rete.

Tutto gira nel ciclo asyncio della voce: il disco si tocca solo nei thread.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.background import in_sottofondo

# FastAPI e uvicorn sono facoltativi per V.O.I.D.: senza, questo import
# fallisce e main.py parte senza dashboard. python-multipart serve solo a
# ricevere i file.
import uvicorn
from fastapi import FastAPI, File, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

try:
    import python_multipart  # noqa: F401  # pyright: ignore[reportMissingImports]
    CARICAMENTI_OK = True
except ImportError:
    CARICAMENTI_OK = False

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
CERTIFICATI = BASE_DIR / "config" / "certs"
PORT = 8000
MAX_UPLOAD_MB = 500
# Quanto si scrive per volta. Ogni pezzo costa un salto di thread, e fra un
# pezzo e l'altro il ciclo asyncio torna libero: piccolo vuol dire migliaia
# di salti per mezzo giga, grande vuol dire che il thread resta occupato a
# lungo su un disco lento. Un mega e' una scrittura da pochi millisecondi.
PEZZO_UPLOAD = 1048576

# ── La chiave di sei caratteri ────────────────────────────────────────────────
# Senza O, I, L, 0 e 1, che letti dallo schermo si confondono: 31 segni,
# 887 milioni di chiavi. Tante per chi prova a mano, poche per un programma
# che ne prova migliaia al secondo: un indirizzo che sbaglia TENTATIVI_MAX
# volte in FINESTRA_TENTATIVI_S resta fuori finche' i tentativi vecchi non
# escono dalla finestra, anche con la chiave giusta.
LETTERE_CHIAVE = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
DURATA_CHIAVE_S = 600
TENTATIVI_MAX = 5
FINESTRA_TENTATIVI_S = 600.0

# ── Quanto vale un accesso ────────────────────────────────────────────────────
# Un gettone copiato (in casa viaggia in http) non deve aprire la dashboard
# per giorni: quello di sessione vale una giornata d'uso, quello del
# telefono abbinato col QR un mese, poi si rifa' il QR.
DURATA_SESSIONE_S = 12 * 3600
DURATA_DISPOSITIVO_S = 30 * 24 * 3600

# ── Microfono del telefono ────────────────────────────────────────────────────
# Il formato che la sessione Live si aspetta: PCM 16 bit little-endian, mono,
# 16 kHz, come lo manda app.html. Nella coda vanno solo i byte: il pacchetto
# per Gemini lo fa main.py, come per il microfono del PC. Prima lo faceva
# anche questo file, e l'audio del telefono arrivava a Gemini impacchettato
# due volte.


# Le due pagine di passaggio del QR (collegamento e link scaduto).
_STILE_PAGINA_LAMPO = (
    "body{background:#000;color:#fff;margin:0;padding-top:35vh;text-align:center;font-family:sans-serif}"
    ".m{opacity:.4;margin-bottom:20px}h2{font-weight:400}"
)


def _impronta(dev_tok: str) -> str:
    """Del gettone del telefono si tiene solo l'impronta: per riconoscerlo basta confrontarla."""
    return hashlib.sha256(dev_tok.encode("utf-8")).hexdigest()


# ══════════════════════════════════════════════════════════════════════
#  La cifratura dei comandi
# ══════════════════════════════════════════════════════════════════════

SALE = b"VOID-DASHBOARD-v1"       # lo stesso di app.html: cambiato qui, va cambiato anche li'


def chiave_aes(chiave_sessione: str) -> bytes:
    """I 32 byte dell'AES: SHA-256 della chiave di sei caratteri piu' il sale, come fa app.html."""
    return hashlib.sha256(chiave_sessione.encode("utf-8") + SALE).digest()


def decifra(chiave: bytes, cifrato_b64: str) -> str:
    """base64(IV di 16 byte ‖ cifrato) in AES-256-CBC con riempimento PKCS7 -> il testo. Solleva se non torna."""
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    grezzo = base64.b64decode(cifrato_b64, validate=True)
    iv, corpo = grezzo[:16], grezzo[16:]
    decifratore = Cipher(algorithms.AES(chiave), modes.CBC(iv)).decryptor()
    togli_riempimento = padding.PKCS7(128).unpadder()
    chiaro = togli_riempimento.update(decifratore.update(corpo) + decifratore.finalize()) + togli_riempimento.finalize()
    return chiaro.decode("utf-8")


# CryptoJS (licenza MIT) sta in static/ e si serve da qui: niente CDN
# esterno a ogni apertura. Se manca, lo si scarica una volta all'avvio.
CRYPTOJS = STATIC_DIR / "crypto-js.min.js"
CRYPTOJS_CDN = "https://cdnjs.cloudflare.com/ajax/libs/crypto-js/4.2.0/crypto-js.min.js"


def _scarica_cryptojs() -> None:
    if CRYPTOJS.exists():
        return
    try:
        import urllib.request

        urllib.request.urlretrieve(CRYPTOJS_CDN, str(CRYPTOJS))
        print("[Dashboard] CryptoJS scaricato: da ora si serve da qui.")
    except Exception as e:  # noqa: BLE001 — la pagina lo prendera' dal CDN
        print(f"[Dashboard] CryptoJS non scaricato ({e}): il telefono lo prendera' dal CDN.")


# ══════════════════════════════════════════════════════════════════════
#  La rete del computer
# ══════════════════════════════════════════════════════════════════════

def comandi_firewall(porta: int, programma: str) -> list[list[str]]:
    """Le due regole del firewall di Windows che fanno arrivare il telefono: la porta e il programma.

    Valgono per ogni profilo di rete. La rete non si cambia da Pubblica a
    Privata: "Privata" vuol dire anche condivisione dei file e PC visibile
    a tutti, e sul Wi-Fi della scuola o di un bar e' il contrario di quello
    che si vuole. Quella scelta resta a chi usa il computer.
    """
    regola = ["netsh", "advfirewall", "firewall", "add", "rule"]
    return [[*regola, f"name=V.O.I.D. Dashboard Port {porta}", "protocol=TCP", "dir=in", f"localport={porta}",
             "action=allow"],
            [*regola, "name=V.O.I.D. Dashboard Python", "dir=in", "action=allow", f"program={programma}",
             "enable=yes"]]


def _regola_presente(comando: list[str]) -> bool:
    nome = next(p for p in comando if p.startswith("name="))
    try:
        esito = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", nome],
                               capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return esito.returncode == 0 and "No rules match" not in esito.stdout and "Nessuna regola" not in esito.stdout


def _per_il_batch(parte: str) -> str:
    return f'"{parte}"' if " " in parte else parte


def apri_il_firewall(porta: int) -> None:
    """Mette le regole che mancano. Da un thread: puo' aspettare la finestra di Windows.

    Prima si prova senza permessi (riesce se V.O.I.D. gira come
    amministratore); altrimenti un file .bat temporaneo si lancia con
    "runas", e Windows chiede il permesso una volta sola.
    """
    if sys.platform != "win32":
        return
    try:
        rete = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                               "(Get-NetConnectionProfile).NetworkCategory"], capture_output=True, text=True,
                              timeout=6).stdout
        if "Public" in rete:
            print("[Dashboard] La rete e' Pubblica: se il telefono non arriva, e ti fidi di questa rete, "
                  "impostala come Privata da Impostazioni → Rete.")
    except (OSError, subprocess.TimeoutExpired):
        pass
    mancanti = [c for c in comandi_firewall(porta, sys.executable) if not _regola_presente(c)]
    if not mancanti:
        return
    if all(subprocess.run(c, capture_output=True, timeout=10).returncode == 0 for c in mancanti):
        print(f"[Dashboard] Firewall aperto per la porta {porta}.")
        return
    descrittore, percorso = tempfile.mkstemp(suffix=".bat", prefix="void_firewall_")
    with os.fdopen(descrittore, "w", encoding="mbcs") as f:      # cmd.exe legge il batch nella codifica ANSI
        f.write("@echo off\r\n" + "".join(" ".join(_per_il_batch(p) for p in c) + "\r\n" for c in mancanti))
    print("[Dashboard] Per far arrivare il telefono serve un permesso: rispondi Si' alla finestra di Windows.")
    import ctypes

    esito = ctypes.windll.shell32.ShellExecuteW(None, "runas", percorso, None, None, 0)  # 0: senza finestra
    if int(esito) <= 32:
        print("[Dashboard] Permesso non dato: il telefono potrebbe non arrivare.")
    threading.Timer(10.0, lambda: Path(percorso).unlink(missing_ok=True)).start()


def ip_di_casa() -> str:
    """L'indirizzo del PC sulla rete di casa.

    Un socket UDP "collegato" a un indirizzo di documentazione non manda
    niente, ma fa scegliere a Windows l'interfaccia d'uscita: e' quella.
    """
    for prova in ("192.0.2.1", "10.255.255.255"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((prova, 9))
                ip = s.getsockname()[0]
            if not ip.startswith(("127.", "0.")):
                return ip
        except OSError:
            continue
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def pagina(nome: str) -> str:
    return (STATIC_DIR / nome).read_text(encoding="utf-8")


def nome_sicuro(grezzo: str) -> str:
    """Il nome di un file caricato, senza cartelle e senza i caratteri che Windows vieta."""
    nome = re.split(r"[\\/]", grezzo or "")[-1]
    nome = re.sub(r'[<>:"|?*\x00-\x1f]', "_", nome).strip(". ")
    return nome or "upload"


def nome_libero(cartella: Path, nome: str) -> Path:
    """«nota.txt», o «nota_1.txt» se c'e' gia', e cosi' via. Tocca il disco: da un thread."""
    p = Path(nome)
    candidato, n = cartella / nome, 1
    while candidato.exists():
        candidato, n = cartella / f"{p.stem}_{n}{p.suffix}", n + 1
    return candidato


def cartella_caricamenti() -> Path:
    """Dove finiscono i file mandati dal telefono: Download\\V.O.I.D. Uploads."""
    from actions.apri_file import cartella_nota

    for cartella in (cartella_nota("download") / "V.O.I.D. Uploads", BASE_DIR / "uploads"):
        try:
            cartella.mkdir(parents=True, exist_ok=True)
            return cartella
        except OSError:
            continue
    return BASE_DIR / "uploads"


# ══════════════════════════════════════════════════════════════════════
#  La dashboard
# ══════════════════════════════════════════════════════════════════════

class Dashboard:
    def __init__(self) -> None:
        self._ip = ip_di_casa()
        self._chiavi: dict[str, float] = {}                # chiave di sei caratteri -> quando scade
        self._accessi: dict[str, tuple[float, str]] = {}   # gettone -> (quando scade, la sua chiave)
        self._aes: dict[str, bytes] = {}                   # chiave -> AES, ricavato una volta
        self._errori: dict[str, list[float]] = {}          # indirizzo -> tentativi sbagliati
        self._telefoni: dict[str, dict] = {}               # impronta -> {session_key, scade}, solo in memoria
        self._collegati: set[WebSocket] = set()
        self.storia: list[dict] = []                       # quello che si e' detto, per chi arriva dopo
        self.comandi: asyncio.Queue[str] = asyncio.Queue()
        self.audio_telefono: asyncio.Queue[bytes] = asyncio.Queue(maxsize=200)
        self._si_collega: Callable[[], None] | None = None
        self._sveglia: Callable[[], None] | None = None
        self.cartella_caricamenti = cartella_caricamenti()
        self._pagina_accesso = pagina("login.html")
        self._pagina_app = pagina("app.html")
        self.app = self._costruisci()

    # ── chiavi, accessi, tentativi ────────────────────────────────────

    def nuova_chiave(self) -> str:
        """La chiave di sei caratteri da mostrare sul PC (e nel QR): dieci minuti, una volta sola."""
        adesso = time.time()
        self._chiavi = {k: scade for k, scade in self._chiavi.items() if scade > adesso}
        chiave = "".join(secrets.choice(LETTERE_CHIAVE) for _ in range(6))
        self._chiavi[chiave] = adesso + DURATA_CHIAVE_S
        return chiave

    def _usa_chiave(self, detta: str) -> str | None:
        """La chiave, se e' buona (e da adesso non vale piu'); altrimenti None."""
        chiave = (detta or "").strip().upper()
        if self._chiavi.get(chiave, 0.0) > time.time():
            del self._chiavi[chiave]
            return chiave
        return None

    def nuovo_accesso(self, chiave: str) -> str:
        """Un gettone di sessione per chi e' appena entrato con quella chiave."""
        adesso = time.time()
        for scaduto in [g for g, (scade, _) in self._accessi.items() if scade <= adesso]:
            del self._accessi[scaduto]
        gettone = secrets.token_urlsafe(32)
        self._accessi[gettone] = (adesso + DURATA_SESSIONE_S, chiave)
        return gettone

    def _chiave_di(self, gettone: str) -> str | None:
        """La chiave legata al gettone, se il gettone vale; un gettone scaduto se ne va."""
        accesso = self._accessi.get(gettone) if gettone else None
        if accesso is None:
            return None
        if accesso[0] <= time.time():
            del self._accessi[gettone]
            return None
        return accesso[1]

    def _decifra(self, gettone: str, cifrato: str) -> str | None:
        chiave = self._chiave_di(gettone)
        if chiave is None:
            return None
        if chiave not in self._aes:
            self._aes[chiave] = chiave_aes(chiave)
        try:
            return decifra(self._aes[chiave], cifrato)
        except Exception:  # noqa: BLE001 — base64, riempimento o UTF-8 sbagliati: un comando che non vale
            return None

    def _bloccato(self, ip: str) -> bool:
        """Vero se `ip` ha sbagliato TENTATIVI_MAX volte nella finestra."""
        adesso = time.time()
        recenti = [t for t in self._errori.get(ip, []) if adesso - t < FINESTRA_TENTATIVI_S]
        if recenti:
            self._errori[ip] = recenti
        else:
            self._errori.pop(ip, None)
        return len(recenti) >= TENTATIVI_MAX

    def _sbagliato(self, ip: str) -> None:
        if len(self._errori) > 1000:          # un elenco che non deve crescere senza fine
            self._errori.clear()
        self._errori.setdefault(ip, []).append(time.time())
        print(f"[Dashboard] Accesso rifiutato da {ip} "
              f"({len(self._errori[ip])}/{TENTATIVI_MAX} in {FINESTRA_TENTATIVI_S / 60:.0f} min)")

    # ── chi ascolta ───────────────────────────────────────────────────

    def quando_si_collega(self, funzione: Callable[[], None]) -> None:
        self._si_collega = funzione

    def quando_sveglia(self, funzione: Callable[[], None]) -> None:
        """Il tasto SVEGLIA del telefono: V.O.I.D. si mette in ascolto come dopo «ok void»."""
        self._sveglia = funzione

    def _collegato(self, come: str) -> None:
        if self._si_collega is not None:
            self._si_collega()
        in_sottofondo(self.annuncia({"type": "sys", "text": come}))

    async def _comando(self, testo: str) -> None:
        await self.comandi.put(testo)       # main.py lo manda a Gemini cosi' com'e', anche da dormiente

    # ── indirizzi ─────────────────────────────────────────────────────

    @staticmethod
    def _con_certificato() -> bool:
        return (CERTIFICATI / "void.key").exists() and (CERTIFICATI / "void.crt").exists()

    def indirizzo(self) -> str:
        """Quello del QR."""
        return f"{'https' if self._con_certificato() else 'http'}://{self._ip}:{PORT}"

    def indirizzo_a_mano(self) -> str:
        """Quello da scrivere nel browser. Con il certificato e' la porta accanto (vedi _servi_accanto)."""
        return f"{self._ip}:{PORT + 1 if self._con_certificato() else PORT}"

    # ── a tutti i telefoni collegati ──────────────────────────────────

    async def annuncia(self, messaggio: dict) -> None:
        """Manda `messaggio` a tutte le pagine aperte, e lo tiene per chi arriva dopo (gli ultimi 300)."""
        self.storia = [*self.storia[-299:], messaggio]
        caduti = set()
        for ws in list(self._collegati):
            try:
                await ws.send_json(messaggio)
            except Exception:  # noqa: BLE001 — una pagina chiusa male: si toglie
                caduti.add(ws)
        self._collegati -= caduti

    # ══════════════════════════════════════════════════════════════
    #  Le strade
    # ══════════════════════════════════════════════════════════════

    def _costruisci(self) -> FastAPI:
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        def gettone_di(req: Request) -> str:
            return req.headers.get("authorization", "").removeprefix("Bearer ").strip()

        def entrato(req: Request) -> bool:
            return self._chiave_di(gettone_di(req)) is not None

        def fuori() -> JSONResponse:
            return JSONResponse({"error": "Accesso scaduto: rientra"}, status_code=401)

        def ip(req: Request) -> str:
            return req.client.host if req.client else "?"

        @app.get("/static/crypto.js")
        async def cryptojs() -> Any:
            if CRYPTOJS.exists():
                return FileResponse(CRYPTOJS, media_type="application/javascript")
            return RedirectResponse(CRYPTOJS_CDN)

        @app.get("/login", response_class=HTMLResponse)
        async def pagina_accesso() -> HTMLResponse:
            return HTMLResponse(self._pagina_accesso)

        @app.get("/", response_class=HTMLResponse)
        async def pagina_app() -> HTMLResponse:
            # Chi e' entrato lo sa la pagina (il gettone sta nel suo
            # sessionStorage): una navigazione del browser non porta
            # intestazioni, quindi qui non si puo' controllare.
            return HTMLResponse(self._pagina_app)

        # ── entrare ───────────────────────────────────────────────────

        @app.post("/login")
        async def accedi(req: Request) -> JSONResponse:
            if self._bloccato(ip(req)):
                return JSONResponse({"ok": False, "error": "Troppi tentativi: riprova fra qualche minuto"},
                                    status_code=429)
            try:
                corpo = await req.json()
            except ValueError:
                corpo = {}
            chiave = self._usa_chiave(str(corpo.get("pin", "")) if isinstance(corpo, dict) else "")
            if chiave is None:
                self._sbagliato(ip(req))
                return JSONResponse({"ok": False, "error": "Chiave sbagliata o scaduta"}, status_code=401)
            gettone = self.nuovo_accesso(chiave)
            self._collegato("Telefono collegato con la chiave.")
            # La chiave com'e' davvero (maiuscola): la pagina ne ricava l'AES dei comandi.
            return JSONResponse({"ok": True, "token": gettone, "key": chiave})

        @app.get("/auto-login")
        async def dal_qr(req: Request, key: str = "") -> HTMLResponse:
            """Dove porta il QR. La chiave vale anche scritta a mano, in minuscolo."""
            bloccato = self._bloccato(ip(req))
            chiave = None if bloccato else self._usa_chiave(key)
            if chiave is None:
                if not bloccato:
                    self._sbagliato(ip(req))
                return HTMLResponse(_lampo('<h2>LINK SCADUTO</h2><p>Premi CONTROLLO REMOTO su V.O.I.D.<br>'
                                           'per avere un QR nuovo.</p>'))
            gettone = self.nuovo_accesso(chiave)
            del_telefono = secrets.token_urlsafe(32)
            self._telefoni[_impronta(del_telefono)] = {"session_key": chiave,
                                                       "scade": time.time() + DURATA_DISPOSITIVO_S}
            self._collegato("Telefono collegato col QR.")
            # Il gettone e la chiave servono a questa scheda; il gettone del
            # telefono resta nel telefono, per rientrare da solo.
            return HTMLResponse(_lampo(
                "<p>COLLEGAMENTO A V.O.I.D.…</p>",
                f"sessionStorage.setItem('void_token','{gettone}');"
                f"sessionStorage.setItem('void_key','{chiave}');"
                f"localStorage.setItem('void_device_token','{del_telefono}');"
                "setTimeout(function(){location.replace('/')},400);"))

        @app.post("/api/device-login")
        async def rientra(req: Request) -> JSONResponse:
            """Il telefono abbinato col QR chiede un gettone nuovo con il suo."""
            if self._bloccato(ip(req)):
                return JSONResponse({"ok": False}, status_code=429)
            try:
                corpo = await req.json()
            except ValueError:
                return JSONResponse({"ok": False}, status_code=400)
            del_telefono = str(corpo.get("device_token") or "").strip() if isinstance(corpo, dict) else ""
            impronta = _impronta(del_telefono) if del_telefono else ""
            abbinato = self._telefoni.get(impronta)
            if abbinato is None:
                self._sbagliato(ip(req))
                return JSONResponse({"ok": False}, status_code=401)
            if float(abbinato.get("scade") or 0.0) <= time.time():
                # Passato il mese: il telefono torna alla pagina d'accesso e si rifa' il QR.
                del self._telefoni[impronta]
                return JSONResponse({"ok": False}, status_code=401)
            chiave = abbinato["session_key"]
            gettone = self.nuovo_accesso(chiave)
            self._collegato("Telefono riconosciuto: rientrato da solo.")
            return JSONResponse({"ok": True, "token": gettone, "key": chiave})

        @app.post("/api/revoke-devices")
        async def dimentica_telefoni(req: Request) -> JSONResponse:
            """Nessun telefono rientra piu' da solo: tutti di nuovo col QR."""
            if not entrato(req):
                return fuori()
            quanti = len(self._telefoni)
            self._telefoni.clear()
            return JSONResponse({"ok": True, "revoked": quanti})

        # ── comandi ───────────────────────────────────────────────────

        def testo_del_comando(gettone: str, dati: dict) -> str | None:
            """Il testo di un comando, cifrato ("enc") o in chiaro ("text"); None se il cifrato non torna."""
            if dati.get("enc"):
                return self._decifra(gettone, str(dati["enc"]))
            return str(dati.get("text") or "").strip()

        @app.post("/api/command")
        async def comando(req: Request) -> JSONResponse:
            if not entrato(req):
                return fuori()
            try:
                corpo = await req.json()
            except ValueError:
                corpo = {}
            testo = testo_del_comando(gettone_di(req), corpo if isinstance(corpo, dict) else {})
            if testo is None:
                return JSONResponse({"error": "Comando non leggibile: ricarica la pagina"}, status_code=400)
            if testo:
                await self._comando(testo)
            return JSONResponse({"ok": True})

        @app.post("/api/wake")
        async def sveglia(req: Request) -> JSONResponse:
            if not entrato(req):
                return fuori()
            if self._sveglia is not None:
                self._sveglia()
            return JSONResponse({"ok": True})

        # ── il microfono del telefono ─────────────────────────────────

        @app.websocket("/ws/phone-audio")
        async def microfono(websocket: WebSocket, token: str = "") -> None:
            if self._chiave_di(token.strip()) is None:
                await websocket.close(code=4001)
                return
            await websocket.accept()
            in_sottofondo(self.annuncia({"type": "sys", "text": "Microfono del telefono acceso."}))
            try:
                while True:
                    dati = await websocket.receive_bytes()
                    try:
                        self.audio_telefono.put_nowait(dati)
                    except asyncio.QueueFull:
                        pass      # meglio perdere un pezzo che fermare chi arriva dopo
            except WebSocketDisconnect:
                pass
            finally:
                in_sottofondo(self.annuncia({"type": "sys", "text": "Microfono del telefono spento."}))

        # ── i file ────────────────────────────────────────────────────

        if CARICAMENTI_OK:
            @app.post("/api/upload")
            async def ricevi(req: Request, file: UploadFile = File(...)) -> JSONResponse:  # noqa: B008 — e' il modo di FastAPI
                if not entrato(req):
                    return fuori()
                # IL DISCO NON SI TOCCA DAL CICLO ASYNCIO: e' lo stesso della
                # voce. Mezzo giga scritto da qui fermava la voce per tutta la
                # scrittura, e col ciclo fermo il websocket di Gemini smette
                # di rispondere ai ping ("1011 keepalive ping timeout"). Ogni
                # pezzo va in un thread, e fra un pezzo e l'altro il ciclo respira.
                dove = await asyncio.to_thread(nome_libero, self.cartella_caricamenti, nome_sicuro(file.filename or ""))
                peso, massimo = 0, MAX_UPLOAD_MB * 1024 * 1024
                try:
                    uscita = await asyncio.to_thread(open, dove, "wb")
                    try:
                        while pezzo := await file.read(PEZZO_UPLOAD):
                            peso += len(pezzo)
                            if peso > massimo:
                                break
                            await asyncio.to_thread(uscita.write, pezzo)
                    finally:
                        await asyncio.to_thread(uscita.close)
                except OSError as e:
                    await asyncio.to_thread(dove.unlink, missing_ok=True)
                    return JSONResponse({"error": f"non riesco a salvarlo: {e}"}, status_code=500)
                if peso > massimo:
                    await asyncio.to_thread(dove.unlink, missing_ok=True)
                    return JSONResponse({"error": f"troppo grande (al massimo {MAX_UPLOAD_MB} MB)"}, status_code=413)
                in_sottofondo(self.annuncia({"type": "file_received", "name": dove.name, "size": peso,
                                             "saved_to": str(self.cartella_caricamenti)}))
                return JSONResponse({"ok": True, "name": dove.name, "size": peso})
        else:
            @app.post("/api/upload")
            async def senza_caricamenti() -> JSONResponse:
                return JSONResponse({"error": "per ricevere file serve: pip install python-multipart"},
                                    status_code=503)

        def elenco() -> list[dict]:
            file = [p for p in self.cartella_caricamenti.iterdir() if p.is_file()]
            file.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            return [{"name": p.name, "size": p.stat().st_size} for p in file]

        @app.get("/api/files")
        async def file_ricevuti(req: Request) -> JSONResponse:
            if not entrato(req):
                return fuori()
            try:
                trovati = await asyncio.to_thread(elenco)
            except OSError:
                trovati = []
            return JSONResponse({"files": trovati})

        @app.get("/uploads/{nome}")
        async def riscarica(nome: str, token: str = "") -> Any:
            # Il gettone sta nell'indirizzo: un <a download> non porta intestazioni.
            if self._chiave_di(token.strip()) is None:
                return fuori()
            cartella = self.cartella_caricamenti.resolve()
            percorso = (cartella / nome_sicuro(nome)).resolve()
            if percorso.parent != cartella or not percorso.is_file():
                return JSONResponse({"error": "File non trovato"}, status_code=404)
            return FileResponse(percorso, filename=percorso.name)

        # ── il canale in tempo reale ──────────────────────────────────

        @app.websocket("/ws")
        async def canale(websocket: WebSocket, token: str = "") -> None:
            gettone = token.strip()
            if self._chiave_di(gettone) is None:
                await websocket.close(code=4001)
                return
            await websocket.accept()
            self._collegati.add(websocket)
            try:
                for passato in self.storia[-50:]:
                    await websocket.send_json(passato)
                while True:
                    dati = await websocket.receive_json()
                    if isinstance(dati, dict) and dati.get("type") == "command":
                        testo = testo_del_comando(gettone, dati)
                        if testo:
                            await self._comando(testo)
            except (WebSocketDisconnect, RuntimeError):
                pass
            finally:
                self._collegati.discard(websocket)

        return app

    # ── in servizio ───────────────────────────────────────────────────

    async def _servi_accanto(self) -> None:
        """Una seconda porta (PORT + 1), in https, per chi scrive l'indirizzo a mano.

        Chrome trasforma in https un indirizzo IP:porta scritto a mano: con
        il certificato anche questa porta deve parlare TLS, e il primo
        avviso sul certificato si accetta una volta.
        """
        asyncio.get_running_loop().run_in_executor(None, apri_il_firewall, PORT + 1)
        print(f"[Dashboard] A mano: {self.indirizzo_a_mano()} (accetta il certificato la prima volta)")
        await uvicorn.Server(uvicorn.Config(self.app, host="0.0.0.0", port=PORT + 1, log_level="warning",
                                            ssl_keyfile=str(CERTIFICATI / "void.key"),
                                            ssl_certfile=str(CERTIFICATI / "void.crt"))).serve()

    async def servi(self) -> None:
        ciclo = asyncio.get_running_loop()
        # Firewall e CryptoJS nei thread: uvicorn parte subito, senza aspettare la finestra di Windows.
        ciclo.run_in_executor(None, apri_il_firewall, PORT)
        ciclo.run_in_executor(None, _scarica_cryptojs)
        certificato = self._con_certificato()
        if certificato:
            in_sottofondo(self._servi_accanto(), "dashboard-accanto")
        print(f"[Dashboard] {self.indirizzo()} — CONTROLLO REMOTO sull'HUD per il QR.")
        await uvicorn.Server(uvicorn.Config(
            self.app, host="0.0.0.0", port=PORT, log_level="warning",
            ssl_keyfile=str(CERTIFICATI / "void.key") if certificato else None,
            ssl_certfile=str(CERTIFICATI / "void.crt") if certificato else None)).serve()


def _lampo(corpo: str, script: str = "") -> str:
    """Le pagine di passaggio del QR: nere, col nome al centro."""
    codice = f"<script>{script}</script>" if script else ""
    return ('<!DOCTYPE html><html lang="it"><head><meta charset="UTF-8">'
            '<meta name="viewport" content="width=device-width"><meta name="theme-color" content="#000000">'
            f"<style>{_STILE_PAGINA_LAMPO}</style></head><body>{codice}"
            f'<div><div class="m">V.O.I.D.</div>{corpo}</div></body></html>')
