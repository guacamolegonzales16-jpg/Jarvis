# config/__init__.py
import json
import os
import platform
import shutil
from pathlib import Path

# ── Identità dell'assistente ──────────────────────────────────────────
# Il nome che il modello usa per sé stesso, nei prompt di sistema.
ASSISTANT_NAME = "V.O.I.D."

# Voce delle sessioni Live (principale e vision: vanno tenute uguali,
# altrimenti V.O.I.D. cambia timbro quando descrive un'immagine).
# "Algenib" e' descritta da Google come "Gravelly": la piu' profonda e
# corposa delle trenta. Alternative gia' pronte, stessa famiglia:
#   "Gacrux"      (Mature)        posata, meno ruvida
#   "Alnilam"     (Firm)          asciutta e decisa
#   "Schedar"     (Even)          uniforme e piatta
#   "Sadaltager"  (Knowledgeable) cattedratica
#   "Charon"      (Informative)   la voce originale del progetto
VOICE_NAME = "Algenib"

_CONFIG_PATH = Path(__file__).parent / "api_keys.json"

# ── I segreti stanno in .env, le impostazioni in api_keys.json ────────
#
# Una chiave che apre qualcosa (l'API di Gemini, la posta, il registro,
# il calendario) sta in .env, nella radice del progetto: e' il posto dove
# ci si aspetta di trovarla, e dove gli strumenti la cercano per non
# pubblicarla. api_keys.json tiene il resto: sistema operativo, fuso,
# telecamera, identificativi. Tutti e due sono esclusi da git.
#
# Chi legge non se ne accorge: get_config() restituisce un dizionario
# solo, con gli stessi nomi di prima. Se un segreto sta ancora nel JSON
# (una configurazione vecchia) vale lo stesso; migra_segreti() lo sposta.
# Una variabile d'ambiente vera vince su tutti e due.
SEGRETI = {
    "gemini_api_key": "GEMINI_API_KEY",
    "gmail_app_password": "GMAIL_APP_PASSWORD",
    "classeviva_password": "CLASSEVIVA_PASSWORD",
    # Chi ha l'indirizzo del ponte legge e cancella il calendario: vale
    # come una password (vedi setup_calendar_bridge.py).
    "calendar_bridge_url": "CALENDAR_BRIDGE_URL",
    "google_client_secret": "GOOGLE_CLIENT_SECRET",
}


def _percorso_env() -> Path:
    """.env nella radice del progetto, accanto alla cartella config/.

    Calcolato da _CONFIG_PATH e non fissato una volta: chi sposta la
    configurazione altrove (le prove) si porta dietro anche i segreti, e
    non legge per sbaglio quelli veri.
    """
    return _CONFIG_PATH.parent.parent / ".env"


def _platform_os() -> str:
    """Auto-detect OS when config file is absent."""
    return {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(
        platform.system(), "linux"
    )


# La configurazione viene chiesta di continuo — a ogni incolla, a ogni
# azione — e ogni volta significava aprire e analizzare il file. Si tiene
# in memoria e si rilegge solo se cambia davvero: la data di modifica
# costa una frazione di una lettura, e resta corretto anche se il file
# viene modificato mentre V.O.I.D. gira. Lo stesso per .env.
_cache: tuple[float, dict] | None = None
_cache_env: tuple[str, float, dict] | None = None


def _leggi_json() -> dict:
    global _cache
    try:
        modificato = _CONFIG_PATH.stat().st_mtime
    except OSError:
        return {}
    if _cache is None or _cache[0] != modificato:
        try:
            with open(_CONFIG_PATH, encoding="utf-8") as f:
                _cache = (modificato, json.load(f))
        except Exception:
            return {}
    return dict(_cache[1])


def _leggi_env() -> dict:
    """I valori scritti in .env (senza toccare os.environ)."""
    global _cache_env
    percorso = _percorso_env()
    try:
        modificato = percorso.stat().st_mtime
    except OSError:
        return {}
    if _cache_env is None or _cache_env[0] != str(percorso) or _cache_env[1] != modificato:
        try:
            from dotenv import dotenv_values
            valori = {k: v for k, v in dotenv_values(percorso).items() if v}
        except Exception:
            return {}
        _cache_env = (str(percorso), modificato, valori)
    return dict(_cache_env[2])


def get_config() -> dict:
    # Copia: chi legge non deve poter cambiare la configurazione di tutti.
    cfg = _leggi_json()
    env = _leggi_env()
    for chiave, variabile in SEGRETI.items():
        valore = os.environ.get(variabile) or env.get(variabile)
        if valore:
            cfg[chiave] = valore
    return cfg


def _dimentica_cache() -> None:
    global _cache, _cache_env
    _cache = None
    _cache_env = None


def salva_impostazioni(nuove: dict) -> None:
    """Aggiunge o cambia impostazioni in api_keys.json, senza toccare le altre.

    I segreti non ci finiscono: vanno a salva_segreto(). Prima alcuni
    scrivevano il file da capo (la schermata della prima chiave ci lasciava
    solo chiave e sistema operativo); qui si legge, si unisce, si riscrive.
    """
    for chiave, valore in nuove.items():
        if chiave in SEGRETI:
            salva_segreto(chiave, str(valore))
    resto = {k: v for k, v in nuove.items() if k not in SEGRETI}
    if not resto:
        return
    attuale = _leggi_json()
    attuale.update(resto)
    _CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    _CONFIG_PATH.write_text(json.dumps(attuale, indent=4, ensure_ascii=False), encoding="utf-8")
    _dimentica_cache()


def salva_segreto(chiave: str, valore: str) -> None:
    """Scrive un segreto in .env (e lo toglie dal JSON, se c'era)."""
    from dotenv import set_key

    variabile = SEGRETI[chiave]
    percorso = _percorso_env()
    if not percorso.exists():
        percorso.write_text("", encoding="utf-8")
    set_key(str(percorso), variabile, valore, quote_mode="always")
    attuale = _leggi_json()
    if chiave in attuale:
        del attuale[chiave]
        _CONFIG_PATH.write_text(json.dumps(attuale, indent=4, ensure_ascii=False), encoding="utf-8")
    _dimentica_cache()


def migra_segreti() -> list[str]:
    """Sposta in .env i segreti rimasti in api_keys.json. Restituisce quali.

    Una volta sola, e prima si fa una copia del JSON com'era
    (api_keys.json.prima-del-env, esclusa da git come l'originale): se
    qualcosa va storto non si perde niente.
    """
    attuale = _leggi_json()
    da_spostare = [k for k in SEGRETI if attuale.get(k)]
    if not da_spostare:
        return []
    copia = _CONFIG_PATH.with_name(_CONFIG_PATH.name + ".prima-del-env")
    if not copia.exists():
        shutil.copy2(_CONFIG_PATH, copia)
    gia_in_env = _leggi_env()
    for chiave in da_spostare:
        if not gia_in_env.get(SEGRETI[chiave]):
            salva_segreto(chiave, str(attuale[chiave]))
    # Tolti dal JSON anche quelli che .env aveva gia': il segreto vive in
    # un posto solo.
    rimasto = {k: v for k, v in _leggi_json().items() if k not in SEGRETI}
    _CONFIG_PATH.write_text(json.dumps(rimasto, indent=4, ensure_ascii=False), encoding="utf-8")
    _dimentica_cache()
    return da_spostare


def get_os() -> str:
    """Returns: 'windows' | 'mac' | 'linux'"""
    return get_config().get("os_system", _platform_os()).lower()

def is_windows() -> bool: return get_os() == "windows"
def is_mac()     -> bool: return get_os() == "mac"
def is_linux()   -> bool: return get_os() == "linux"
