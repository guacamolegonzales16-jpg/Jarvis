"""
test_dashboard.py
------------------
La dashboard remota: chi entra, per quanto, e cosa succede a chi insiste.

Tutto in processo, con il TestClient di FastAPI: nessuna porta aperta,
nessun telefono, nessuna rete.

Uso:
    python test_dashboard.py
"""

from __future__ import annotations

import sys

from core.console import assicura_utf8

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


try:
    from fastapi.testclient import TestClient
except Exception as e:  # noqa: BLE001
    print(f"  (fastapi/httpx non disponibili: {e}) — prove saltate")
    print("\n0 superati, 0 falliti")
    sys.exit(0)

import dashboard.server as S  # noqa: E402


def nuovo() -> tuple[S.DashboardServer, TestClient]:
    srv = S.DashboardServer()
    return srv, TestClient(srv.app)


# ══════════════════════════════════════════════════════════════════════
print("\nAccesso con la chiave di sei caratteri")
# ══════════════════════════════════════════════════════════════════════
srv, web = nuovo()
chiave = srv.new_key()
r = web.post("/login", json={"pin": chiave})
check("la chiave giusta entra", r.status_code == 200 and r.json().get("ok") is True)
tok = r.json().get("token", "")
check("e il token apre le API", web.get("/api/files", headers={"Authorization": f"Bearer {tok}"}).status_code == 200)
r = web.post("/login", json={"pin": chiave})
check("la chiave vale una volta sola", r.status_code == 401)


# ══════════════════════════════════════════════════════════════════════
print("\nChi insiste resta fuori")
# ══════════════════════════════════════════════════════════════════════
srv, web = nuovo()
giusta = srv.new_key()
codici = [web.post("/login", json={"pin": "ZZZZZZ"}).status_code for _ in range(S.TENTATIVI_MAX)]
check(f"{S.TENTATIVI_MAX} chiavi sbagliate: rifiutate", codici == [401] * S.TENTATIVI_MAX, str(codici))
r = web.post("/login", json={"pin": "ZZZZZZ"})
check("alla successiva: troppi tentativi", r.status_code == 429 and "Troppi" in r.json().get("error", ""))
r = web.post("/login", json={"pin": giusta})
check("e fuori resta anche con la chiave giusta", r.status_code == 429)
check("anche dal QR", "Link Expired" in web.get(f"/auto-login?key={giusta}").text)
check("anche col token del dispositivo",
      web.post("/api/device-login", json={"device_token": "x"}).status_code == 429)

# Passata la finestra, i tentativi vecchi non contano piu'.
for ip in srv._sbagliati:
    srv._sbagliati[ip] = [t - S.FINESTRA_TENTATIVI_S - 1 for t in srv._sbagliati[ip]]
r = web.post("/login", json={"pin": giusta})
check("passata la finestra si rientra", r.status_code == 200 and r.json().get("ok") is True)

srv, web = nuovo()
for _ in range(S.TENTATIVI_MAX):
    web.post("/api/device-login", json={"device_token": "inventato"})
check("i token del dispositivo inventati contano come tentativi",
      web.post("/api/device-login", json={"device_token": "inventato"}).status_code == 429)


# ══════════════════════════════════════════════════════════════════════
print("\nGli accessi scadono")
# ══════════════════════════════════════════════════════════════════════
srv, web = nuovo()
chiave = srv.new_key()
r = web.get(f"/auto-login?key={chiave}")
check("il QR fa entrare", "Connecting to V.O.I.D." in r.text)
tok = next(iter(srv._tokens))
dev = next(iter(srv._device_sessions))
testa = {"Authorization": f"Bearer {tok}"}
check("il token appena dato vale", web.get("/api/files", headers=testa).status_code == 200)
check("e dura una giornata d'uso",
      abs(srv._tokens[tok] - (S.time.time() + S.DURATA_SESSIONE_S)) < 5)

srv._tokens[tok] = S.time.time() - 1                 # scaduto
check("un token scaduto non apre piu' le API", web.get("/api/files", headers=testa).status_code == 401)
check("e se ne va", tok not in srv._tokens and tok not in srv._token_keys)
try:
    with web.websocket_connect(f"/ws?token={tok}") as ws:
        ws.receive_json()
    check("un token scaduto non apre il WebSocket", False)
except Exception:
    check("un token scaduto non apre il WebSocket", True)

srv2, web2 = nuovo()
r = web2.get(f"/auto-login?key={srv2.new_key().lower()}")
check("il link del QR vale anche scritto a mano, in minuscolo", "Connecting to V.O.I.D." in r.text)

r = web.post("/api/device-login", json={"device_token": dev})
check("il telefono associato rientra da solo", r.status_code == 200 and r.json().get("ok") is True)
srv._device_sessions[dev]["scade"] = S.time.time() - 1
r = web.post("/api/device-login", json={"device_token": dev})
check("dopo un mese no: si rifa' il QR", r.status_code == 401 and dev not in srv._device_sessions)


# ══════════════════════════════════════════════════════════════════════
print("\nLa rete del computer non si tocca")
# ══════════════════════════════════════════════════════════════════════
import inspect  # noqa: E402

sorgente = inspect.getsource(S._ensure_network_access)
check("nessun cambio da rete Pubblica a Privata", "Set-NetConnectionProfile" not in sorgente)
check("le regole del firewall per la porta restano", "netsh advfirewall firewall add rule" in sorgente)


# ══════════════════════════════════════════════════════════════════════
print("\nUn file che arriva dal telefono non ferma la voce")
# ══════════════════════════════════════════════════════════════════════
# La prova non guarda il codice, guarda il CICLO: l'app gira nel ciclo di
# questo test, e un battito ogni 5 ms misura la pausa piu' lunga in cui il
# ciclo non ha potuto girare.
#
# IL DISCO E' FINTO, E LENTO APPOSTA. Misurato con il disco vero di questo
# computer, la differenza non si vedeva: scrivere venti mega in memoria di
# pagina costa pochi millisecondi, il rumore del ciclo e' dello stesso
# ordine, e la prova diceva "va bene" anche col codice sbagliato. Ma un
# upload puo' finire su un disco pieno, su una chiavetta o su una cartella
# di rete, e li' una scrittura sola dura decine di millisecondi: e' quel
# caso che deve restare fuori dal ciclo. Ogni scrittura finta dorme 50 ms,
# e la domanda diventa netta — quei 50 ms li aspetta un thread o il ciclo?
import asyncio  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

try:
    import httpx
    _HTTPX = hasattr(httpx, "ASGITransport")
except Exception:  # noqa: BLE001
    _HTTPX = False

if not _HTTPX:
    print("  (httpx senza ASGITransport: prova del ciclo saltata)")
elif not S._UPLOAD_OK:
    print("  (python-multipart non installato: prova del ciclo saltata)")
else:
    # Ripetuto qui dentro perche' il type checker lo sappia legato: sopra
    # sta in un try, e da fuori "httpx" potrebbe non esistere.
    import httpx  # noqa: E402

    cartella = Path(tempfile.mkdtemp(prefix="void_upload_"))

    SCRITTURA_LENTA_S = 0.05

    class FileLento:
        """Un file su un disco che non sta dietro: ogni scrittura dorme."""

        def __init__(self, vero) -> None:  # noqa: ANN001
            self._vero = vero
            self.scritture = 0

        def write(self, dati: bytes) -> int:
            S.time.sleep(SCRITTURA_LENTA_S)
            self.scritture += 1
            return self._vero.write(dati)

        def close(self) -> None:
            self._vero.close()

        # `with open(...)` era il modo di prima: il finto deve reggerlo,
        # altrimenti la prova boccia il codice vecchio per il motivo
        # sbagliato invece che per la pausa nel ciclo.
        def __enter__(self) -> FileLento:
            return self

        def __exit__(self, *_: object) -> None:
            self.close()

    aperti: list[FileLento] = []

    def apri_lento(*a, **k):  # noqa: ANN002, ANN003, ANN202
        f = FileLento(_vero_open(*a, **k))
        aperti.append(f)
        return f

    _vero_open = open

    async def prova_upload() -> tuple[float, int, bytes]:
        srv = S.DashboardServer()
        srv._uploads_dir = cartella
        chiave = srv.new_key()
        contenuto = bytes(range(256)) * 4096 * 4         # 4 MB, non comprimibile
        pause: list[float] = []
        fermo = asyncio.Event()

        async def battito() -> None:
            atteso = asyncio.get_running_loop().time()
            while not fermo.is_set():
                await asyncio.sleep(0.005)
                adesso = asyncio.get_running_loop().time()
                pause.append(adesso - atteso - 0.005)
                atteso = adesso

        b = asyncio.create_task(battito())
        trasporto = httpx.ASGITransport(app=srv.app)
        setattr(S, "open", apri_lento)                   # noqa: B010 — finge il disco lento
        try:
            async with httpx.AsyncClient(transport=trasporto, base_url="http://void") as cli:
                r = await cli.post("/login", json={"pin": chiave})
                testa = {"Authorization": f"Bearer {r.json()['token']}"}
                r = await cli.post("/api/upload", headers=testa,
                                   files={"file": ("foto.bin", contenuto,
                                                   "application/octet-stream")})
        finally:
            delattr(S, "open")
        fermo.set()
        await b
        salvato = (cartella / "foto.bin")
        return max(pause) * 1000, r.status_code, salvato.read_bytes() if salvato.exists() else b""

    try:
        pausa_ms, stato, scritto = asyncio.run(prova_upload())
        scritture = sum(f.scritture for f in aperti)
        check("il file arriva intero", stato == 200 and len(scritto) == 4 * 1024 * 1024,
              f"({stato}, {len(scritto)} byte)")
        check("e il disco finto e' stato usato", scritture >= 2, f"({scritture} scritture)")
        # Con la scrittura dentro la coroutine il ciclo restava fermo una
        # scrittura intera: 50 ms, cioe' quattro battiti persi. Nei thread
        # non se ne perde nessuno.
        check("il ciclo non aspetta il disco",
              pausa_ms < SCRITTURA_LENTA_S * 1000 / 2,
              f"(pausa piu' lunga {pausa_ms:.1f} ms, una scrittura ne dura "
              f"{SCRITTURA_LENTA_S * 1000:.0f})")
    finally:
        shutil.rmtree(cartella, ignore_errors=True)


# ══════════════════════════════════════════════════════════════════════
print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
