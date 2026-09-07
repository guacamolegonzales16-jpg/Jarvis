# config/__init__.py
import json
import platform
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

def _platform_os() -> str:
    """Auto-detect OS when config file is absent."""
    return {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(
        platform.system(), "linux"
    )

# La configurazione viene chiesta di continuo — a ogni incolla, a ogni
# azione — e ogni volta significava aprire e analizzare il file. Si tiene
# in memoria e si rilegge solo se cambia davvero: la data di modifica
# costa una frazione di una lettura, e resta corretto anche se il file
# viene modificato mentre V.O.I.D. gira.
_cache: tuple[float, dict] | None = None


def get_config() -> dict:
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
    # Copia: chi legge non deve poter cambiare la configurazione di tutti.
    return dict(_cache[1])

def get_os() -> str:
    """Returns: 'windows' | 'mac' | 'linux'"""
    return get_config().get("os_system", _platform_os()).lower()

def is_windows() -> bool: return get_os() == "windows"
def is_mac()     -> bool: return get_os() == "mac"
def is_linux()   -> bool: return get_os() == "linux"
