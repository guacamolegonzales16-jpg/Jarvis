# config/__init__.py
import json
import os
import platform
import shutil
import tempfile
import threading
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
    # Con la chiave di itch.io si legge il profilo e si cambiano le raccolte
    # (vedi actions/itch_control.py e setup_itch.py).
    "itch_api_key": "ITCH_API_KEY",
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


# ── Scrivere api_keys.json senza poterlo rompere ──────────────────────
#
# `write_text` su un file che esiste lo TRONCA e poi ci scrive dentro. Fra
# quei due momenti il file e' vuoto, e la finestra non e' teorica: dentro
# ci stanno un arresto anomalo, un calo di corrente, un antivirus che
# tiene il file aperto, un secondo processo che legge. Chi ci capitava in
# mezzo trovava api_keys.json vuoto o tagliato a meta' — e quel file tiene
# la configurazione di tutto (sistema operativo, fuso, telecamera,
# identificativi). Con `_leggi_json` che su JSON illeggibile restituisce
# {} senza lamentarsi, il guasto non si sarebbe nemmeno visto: V.O.I.D.
# sarebbe ripartito coi valori di default, come appena installato.
#
# Quindi si scrive accanto, in un file temporaneo, si forza sul disco
# (`fsync`) e poi si rimpiazza con `os.replace`, che su Windows come su
# Linux e' atomico: chi legge vede il file vecchio o quello nuovo, mai
# niente in mezzo.
#
# Il lucchetto e' RIENTRANTE perche' `salva_impostazioni` chiama
# `salva_segreto`, che scrive anche lui: con un Lock semplice il secondo
# aspetterebbe il primo per sempre. E copre tutta la sequenza
# leggi-unisci-scrivi, non solo la scrittura: due thread che salvano
# insieme leggevano lo stesso JSON di partenza, e le modifiche di chi
# scriveva prima sparivano. Misurato togliendolo, con dieci thread che
# salvano un'impostazione ciascuno: nove impostazioni su dieci perse.
#
# E su Windows il lucchetto non serve solo a non perdere righe: serve
# perche' `os.replace` FUNZIONI. Windows rifiuta di rimpiazzare un file
# che qualcuno tiene aperto senza FILE_SHARE_DELETE, e `_leggi_json` lo
# apre in lettura — nella stessa prova, cinque thread su dieci sono morti
# con "WinError 5: Accesso negato". Su Linux non sarebbe successo, e il
# guasto si sarebbe visto solo qui.
_LUCCHETTO = threading.RLock()


def _scrivi_json(dati: dict) -> None:
    """Rimpiazza api_keys.json con `dati`, tutto in una volta o niente."""
    scrivi_json_atomico(_CONFIG_PATH, dati)


def scrivi_json_atomico(percorso: Path, dati: object) -> None:
    """Rimpiazza il file JSON `percorso` con `dati`, tutto in una volta o niente.

    Chi scrive da piu' thread tiene il suo lucchetto: qui c'e' solo la
    scrittura (la usano anche le schede delle verifiche simulate).
    """
    percorso.parent.mkdir(parents=True, exist_ok=True)
    testo = json.dumps(dati, indent=4, ensure_ascii=False)
    # Il temporaneo nella STESSA cartella: os.replace non attraversa i
    # dischi, e con la cartella temporanea di sistema su un altro volume
    # fallirebbe.
    fd, provvisorio = tempfile.mkstemp(dir=str(percorso.parent),
                                       prefix=percorso.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(testo)
            f.flush()
            os.fsync(f.fileno())
        os.replace(provvisorio, percorso)
    except BaseException:
        # Un temporaneo lasciato in giro non fa danni, ma non serve a
        # nessuno; il file vero, comunque, non e' stato toccato.
        try:
            os.unlink(provvisorio)
        except OSError:
            pass
        raise


def salva_impostazioni(nuove: dict) -> None:
    """Aggiunge o cambia impostazioni in api_keys.json, senza toccare le altre.

    I segreti non ci finiscono: vanno a salva_segreto(). Prima alcuni
    scrivevano il file da capo (la schermata della prima chiave ci lasciava
    solo chiave e sistema operativo); qui si legge, si unisce, si riscrive.
    """
    with _LUCCHETTO:
        for chiave, valore in nuove.items():
            if chiave in SEGRETI:
                salva_segreto(chiave, str(valore))
        resto = {k: v for k, v in nuove.items() if k not in SEGRETI}
        if not resto:
            return
        attuale = _leggi_json()
        attuale.update(resto)
        _scrivi_json(attuale)
        _dimentica_cache()


def salva_segreto(chiave: str, valore: str) -> None:
    """Scrive un segreto in .env (e lo toglie dal JSON, se c'era)."""
    from dotenv import set_key

    with _LUCCHETTO:
        variabile = SEGRETI[chiave]
        percorso = _percorso_env()
        if not percorso.exists():
            percorso.write_text("", encoding="utf-8")
        set_key(str(percorso), variabile, valore, quote_mode="always")
        attuale = _leggi_json()
        if chiave in attuale:
            del attuale[chiave]
            _scrivi_json(attuale)
        _dimentica_cache()


def migra_segreti() -> list[str]:
    """Sposta in .env i segreti rimasti in api_keys.json. Restituisce quali.

    Una volta sola, e prima si fa una copia del JSON com'era
    (api_keys.json.prima-del-env, esclusa da git come l'originale): se
    qualcosa va storto non si perde niente.
    """
    with _LUCCHETTO:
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
        _scrivi_json(rimasto)
        _dimentica_cache()
        return da_spostare


def get_os() -> str:
    """Returns: 'windows' | 'mac' | 'linux'"""
    return get_config().get("os_system", _platform_os()).lower()

def is_windows() -> bool: return get_os() == "windows"
def is_mac()     -> bool: return get_os() == "mac"
def is_linux()   -> bool: return get_os() == "linux"
