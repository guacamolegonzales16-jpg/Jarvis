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

import re
import sys
import tempfile
from pathlib import Path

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

def nuovo() -> tuple[S.Dashboard, TestClient]:
    srv = S.Dashboard()
    return srv, TestClient(srv.app)


def token_dispositivo(pagina: str) -> str:
    """Il token del telefono da dove lo prende il telefono: la pagina del QR.

    Nel dizionario del server ormai c'e' solo la sua impronta, e da quella
    non si torna indietro — come dev'essere.
    """
    trovato = re.search(r"void_device_token','([^']+)'", pagina)
    assert trovato is not None, "la pagina del QR non contiene il token del dispositivo"
    return trovato.group(1)


# ══════════════════════════════════════════════════════════════════════
print("\nAccesso con la chiave di sei caratteri")
# ══════════════════════════════════════════════════════════════════════
srv, web = nuovo()
chiave = srv.nuova_chiave()
r = web.post("/login", json={"pin": chiave})
check("la chiave giusta entra", r.status_code == 200 and r.json().get("ok") is True)
tok = r.json().get("token", "")
check("e il token apre le API", web.get("/api/files", headers={"Authorization": f"Bearer {tok}"}).status_code == 200)
r = web.post("/login", json={"pin": chiave})
check("la chiave vale una volta sola", r.status_code == 401)
vecchia = srv.nuova_chiave()
srv._chiavi[vecchia] = S.time.time() - 1
check("una chiave scaduta non entra", web.post("/login", json={"pin": vecchia}).status_code == 401)


# ══════════════════════════════════════════════════════════════════════
print("\nChi insiste resta fuori")
# ══════════════════════════════════════════════════════════════════════
srv, web = nuovo()
giusta = srv.nuova_chiave()
codici = [web.post("/login", json={"pin": "ZZZZZZ"}).status_code for _ in range(S.TENTATIVI_MAX)]
check(f"{S.TENTATIVI_MAX} chiavi sbagliate: rifiutate", codici == [401] * S.TENTATIVI_MAX, str(codici))
r = web.post("/login", json={"pin": "ZZZZZZ"})
check("alla successiva: troppi tentativi", r.status_code == 429 and "Troppi" in r.json().get("error", ""))
r = web.post("/login", json={"pin": giusta})
check("e fuori resta anche con la chiave giusta", r.status_code == 429)
check("anche dal QR", "LINK SCADUTO" in web.get(f"/auto-login?key={giusta}").text)
check("anche col token del dispositivo",
      web.post("/api/device-login", json={"device_token": "x"}).status_code == 429)

# Passata la finestra, i tentativi vecchi non contano piu'.
for ip in srv._errori:
    srv._errori[ip] = [t - S.FINESTRA_TENTATIVI_S - 1 for t in srv._errori[ip]]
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
chiave = srv.nuova_chiave()
r = web.get(f"/auto-login?key={chiave}")
check("il QR fa entrare", "COLLEGAMENTO A V.O.I.D." in r.text)
tok = next(iter(srv._accessi))
dev = token_dispositivo(r.text)
check("del token del telefono si tiene solo l'impronta",
      dev not in srv._telefoni and S._impronta(dev) in srv._telefoni)
testa = {"Authorization": f"Bearer {tok}"}
check("il token appena dato vale", web.get("/api/files", headers=testa).status_code == 200)
check("e dura una giornata d'uso",
      abs(srv._accessi[tok][0] - (S.time.time() + S.DURATA_SESSIONE_S)) < 5)

srv._accessi[tok] = (S.time.time() - 1, srv._accessi[tok][1])   # scaduto
check("un token scaduto non apre piu' le API", web.get("/api/files", headers=testa).status_code == 401)
check("e se ne va", tok not in srv._accessi)
try:
    with web.websocket_connect(f"/ws?token={tok}") as ws:
        ws.receive_json()
    check("un token scaduto non apre il WebSocket", False)
except Exception:
    check("un token scaduto non apre il WebSocket", True)

srv2, web2 = nuovo()
r = web2.get(f"/auto-login?key={srv2.nuova_chiave().lower()}")
check("il link del QR vale anche scritto a mano, in minuscolo", "COLLEGAMENTO A V.O.I.D." in r.text)

r = web.post("/api/device-login", json={"device_token": dev})
check("il telefono associato rientra da solo", r.status_code == 200 and r.json().get("ok") is True)
srv._telefoni[S._impronta(dev)]["scade"] = S.time.time() - 1
r = web.post("/api/device-login", json={"device_token": dev})
check("dopo un mese no: si rifa' il QR",
      r.status_code == 401 and S._impronta(dev) not in srv._telefoni)


# ══════════════════════════════════════════════════════════════════════
print("\nIl microfono del telefono")
# ══════════════════════════════════════════════════════════════════════
srv, web = nuovo()
tok = srv.nuovo_accesso("CHIAVE")
try:
    with web.websocket_connect("/ws/phone-audio?token=inventato") as ws:
        ws.send_bytes(b"\x00\x00")
    check("senza un gettone vero il microfono non si apre", False)
except Exception:
    check("senza un gettone vero il microfono non si apre", srv.audio_telefono.qsize() == 0)

PCM_TEL = b"\x01\x00" * 1024
with web.websocket_connect(f"/ws/phone-audio?token={tok}") as ws:
    ws.send_bytes(PCM_TEL)
    ws.send_bytes(PCM_TEL[::-1])
    for _ in range(200):
        if srv.audio_telefono.qsize() >= 2:
            break
        S.time.sleep(0.01)
in_coda = [srv.audio_telefono.get_nowait() for _ in range(srv.audio_telefono.qsize())]
check("in coda vanno i byte, non un pacchetto: il pacchetto lo fa main.py",
      all(isinstance(b, bytes) for b in in_coda), str([type(b).__name__ for b in in_coda]))
check("arrivano tutti, in ordine", in_coda == [PCM_TEL, PCM_TEL[::-1]], f"({len(in_coda)} in coda)")


# ══════════════════════════════════════════════════════════════════════
print("\nLa rete del computer non si tocca")
# ══════════════════════════════════════════════════════════════════════
import inspect  # noqa: E402

sorgente = inspect.getsource(S.apri_il_firewall) + inspect.getsource(S.comandi_firewall)
check("nessun cambio da rete Pubblica a Privata", "Set-NetConnectionProfile" not in sorgente)
regole = S.comandi_firewall(8000, r"C:\V\pythonw.exe")
check("una regola per la porta e una per il programma",
      [c[:5] for c in regole] == [["netsh", "advfirewall", "firewall", "add", "rule"]] * 2
      and "localport=8000" in regole[0] and "program=C:\\V\\pythonw.exe" in regole[1], str(regole))
check("in entrata e permesse", all("dir=in" in c and "action=allow" in c for c in regole))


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

try:
    import httpx
    _HTTPX = hasattr(httpx, "ASGITransport")
except Exception:  # noqa: BLE001
    _HTTPX = False

if not _HTTPX:
    print("  (httpx senza ASGITransport: prova del ciclo saltata)")
elif not S.CARICAMENTI_OK:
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
        srv = S.Dashboard()
        srv.cartella_caricamenti = cartella
        chiave = srv.nuova_chiave()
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
        # scrittura intera: 50 ms. Nei thread no. La soglia e' all'80%: il
        # timer di Windows va a scatti di ~16 ms, e un battito in ritardo di
        # due scatti non e' una scrittura.
        check("il ciclo non aspetta il disco",
              pausa_ms < SCRITTURA_LENTA_S * 1000 * 0.8,
              f"(pausa piu' lunga {pausa_ms:.1f} ms, una scrittura ne dura "
              f"{SCRITTURA_LENTA_S * 1000:.0f})")
    finally:
        shutil.rmtree(cartella, ignore_errors=True)


# ══════════════════════════════════════════════════════════════════════
print("\nI comandi dal telefono")
# ══════════════════════════════════════════════════════════════════════
import base64  # noqa: E402
import hashlib  # noqa: E402
import os  # noqa: E402

from cryptography.hazmat.primitives import padding as _riempimento  # noqa: E402
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes  # noqa: E402


def cifra_come_il_telefono(chiave_sessione: str, testo: str) -> str:
    """Quello che fa app.html con CryptoJS: AES-256-CBC, chiave SHA-256(chiave + sale), base64(IV ‖ cifrato)."""
    chiave = hashlib.sha256((chiave_sessione + "VOID-DASHBOARD-v1").encode()).digest()
    iv = os.urandom(16)
    imbottito = _riempimento.PKCS7(128).padder()
    dati = imbottito.update(testo.encode()) + imbottito.finalize()
    cifratore = Cipher(algorithms.AES(chiave), modes.CBC(iv)).encryptor()
    return base64.b64encode(iv + cifratore.update(dati) + cifratore.finalize()).decode()


def comandi_in_coda(srv: object) -> list[str]:
    coda = srv.comandi  # type: ignore[attr-defined]
    return [coda.get_nowait() for _ in range(coda.qsize())]


srv, web = nuovo()
collegati: list[int] = []
srv.quando_si_collega(lambda: collegati.append(1))
chiave = srv.nuova_chiave()
check("la chiave: sei caratteri senza quelli che si confondono",
      len(chiave) == 6 and not set(chiave) & set("OIL01") and chiave.isupper() or chiave.isdigit())
r = web.post("/login", json={"pin": chiave.lower()})
check("la chiave scritta in minuscolo entra", r.status_code == 200 and collegati == [1])
check("e la pagina riceve la chiave vera, per cifrare i comandi", r.json().get("key") == chiave)
tok = r.json()["token"]
testa = {"Authorization": f"Bearer {tok}"}
check("un comando in chiaro", web.post("/api/command", json={"text": "  che ore sono  "}, headers=testa).json()
      == {"ok": True} and comandi_in_coda(srv) == ["che ore sono"])
web.post("/api/command", json={"enc": cifra_come_il_telefono(chiave, "apri Spotify è già")}, headers=testa)
check("un comando cifrato come lo cifra il telefono", comandi_in_coda(srv) == ["apri Spotify è già"])
r = web.post("/api/command", json={"enc": cifra_come_il_telefono("ALTRA1", "spegni tutto")}, headers=testa)
check("cifrato con un'altra chiave: rifiutato", r.status_code == 400 and comandi_in_coda(srv) == [])
r = web.post("/api/command", json={"enc": "non base64 !!"}, headers=testa)
check("cifrato rotto: rifiutato", r.status_code == 400 and comandi_in_coda(srv) == [])
web.post("/api/command", json={"text": "   "}, headers=testa)
check("vuoto: niente in coda", comandi_in_coda(srv) == [])
check("senza token: no", web.post("/api/command", json={"text": "x"}).status_code == 401 and comandi_in_coda(srv) == [])
check("con un token inventato: no", web.post("/api/command", json={"text": "x"},
                                            headers={"Authorization": "Bearer inventato"}).status_code == 401)
svegliato: list[int] = []
srv.quando_sveglia(lambda: svegliato.append(1))
check("svegliare: con il token si'", web.post("/api/wake", headers=testa).status_code == 200 and svegliato == [1])
web.post("/api/command", json={"text": "ciao"}, headers=testa)
comandi_in_coda(srv)
check("un comando scritto non apre il microfono del PC", svegliato == [1])
check("senza no", web.post("/api/wake").status_code == 401)
check("revocare i telefoni senza token: no", web.post("/api/revoke-devices").status_code == 401)
r = web.get(f"/auto-login?key={srv.nuova_chiave()}")
check("il QR avvisa che il telefono si e' collegato", collegati == [1, 1])

print("\nIl canale in tempo reale")
srv.storia.clear()
asyncio.run(srv.annuncia({"type": "sys", "text": "prima"}))
with web.websocket_connect(f"/ws?token={tok}") as ws:
    check("chi si collega riceve quello che e' successo prima", ws.receive_json() == {"type": "sys", "text": "prima"})
    ws.send_json({"type": "command", "text": " ciao "})
    ws.send_json({"type": "command", "enc": cifra_come_il_telefono(chiave, "cifrato dal canale")})
    ws.send_json({"type": "altro", "text": "ignorato"})
    ws.portal.call(srv.annuncia, {"type": "status", "state": "active"})
    check("e quello che succede adesso", ws.receive_json() == {"type": "status", "state": "active"})
check("i comandi dal canale vanno in coda, in chiaro e cifrati", comandi_in_coda(srv) == ["ciao", "cifrato dal canale"])
for i in range(320):
    asyncio.run(srv.annuncia({"type": "sys", "text": str(i)}))
check("la storia tiene gli ultimi 300", len(srv.storia) == 300 and srv.storia[-1]["text"] == "319")
with web.websocket_connect(f"/ws?token={tok}") as ws:
    arrivati = [ws.receive_json() for _ in range(50)]
    ws.portal.call(srv.annuncia, {"type": "sys", "text": "fine"})
    dopo = ws.receive_json()
check("e a chi arriva ne manda 50", arrivati[0]["text"] == "270" and arrivati[-1]["text"] == "319"
      and dopo["text"] == "fine", str(arrivati[0]))

print("\nI file")
cartella_file = Path(tempfile.mkdtemp(prefix="void_file_dashboard_"))
srv.cartella_caricamenti = cartella_file
r = web.post("/api/upload", headers=testa, files={"file": ("../../segreti/nota.txt", b"ciao", "text/plain")})
check("il nome perde le cartelle", r.status_code == 200 and r.json() == {"ok": True, "name": "nota.txt", "size": 4}
      and (cartella_file / "nota.txt").read_bytes() == b"ciao", r.text)
r = web.post("/api/upload", headers=testa, files={"file": ("nota.txt", b"altro", "text/plain")})
check("un nome preso: non si sovrascrive", r.json().get("name") == "nota_1.txt"
      and (cartella_file / "nota.txt").read_bytes() == b"ciao")
r = web.post("/api/upload", headers=testa, files={"file": ('a<b>:c?.txt', b"x", "text/plain")})
check("i caratteri vietati da Windows diventano _", r.json().get("name") == "a_b__c_.txt", r.text)
check("caricare senza token: no", web.post("/api/upload", files={"file": ("x.txt", b"x")}).status_code == 401)
vero_massimo = S.MAX_UPLOAD_MB
S.MAX_UPLOAD_MB = 1
try:
    r = web.post("/api/upload", headers=testa, files={"file": ("grande.bin", b"\x00" * (1024 * 1024 + 10))})
    check("troppo grande: rifiutato e non lasciato a meta'", r.status_code == 413 and not (cartella_file / "grande.bin").exists())
finally:
    S.MAX_UPLOAD_MB = vero_massimo
S.time.sleep(0.05)
(cartella_file / "ultimo.txt").write_bytes(b"12345")
elenco = web.get("/api/files", headers=testa).json()["files"]
check("l'elenco, dal piu' recente, coi pesi", elenco[0] == {"name": "ultimo.txt", "size": 5}
      and {f["name"] for f in elenco} == {"nota.txt", "nota_1.txt", "a_b__c_.txt", "ultimo.txt"}, str(elenco))
check("elenco senza token: no", web.get("/api/files").status_code == 401)
r = web.get(f"/uploads/nota.txt?token={tok}")
check("riscaricare col token nell'indirizzo", r.status_code == 200 and r.content == b"ciao")
check("senza token no", web.get("/uploads/nota.txt").status_code == 401)
check("un file che non c'e'", web.get(f"/uploads/sparito.txt?token={tok}").status_code == 404)
(cartella_file.parent / "fuori_dashboard.txt").write_bytes(b"segreto")
r = web.get(f"/uploads/..%5Cfuori_dashboard.txt?token={tok}")
check("niente uscite dalla cartella", r.status_code == 404, str(r.status_code))
(cartella_file.parent / "fuori_dashboard.txt").unlink()

print("\nPagine e indirizzi")
check("la pagina dell'accesso", web.get("/login").status_code == 200 and "<html" in web.get("/login").text.lower())
check("la dashboard", web.get("/").text == S.pagina("app.html"))
check("CryptoJS servito da qui", web.get("/static/crypto.js").status_code in (200, 307))
check("l'indirizzo: http e la porta", srv.indirizzo() == f"http://{srv._ip}:{S.PORT}" or srv.indirizzo().startswith("https://"))


# ══════════════════════════════════════════════════════════════════════
print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
