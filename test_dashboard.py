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
print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
