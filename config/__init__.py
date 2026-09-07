# config/__init__.py
import json
import platform
from pathlib import Path

# ── Identità dell'assistente ──────────────────────────────────────────
# Il nome che il modello usa per sé stesso, nei prompt di sistema.
ASSISTANT_NAME = "V.O.I.D."

# Voce delle sessioni Live (principale e vision: vanno tenute uguali,
# altrimenti V.O.I.D. cambia timbro quando descrive un'immagine).
# "Gacrux" e' descritta da Google come "Mature": bassa, posata, umana.
# Alternative se non convince, stessa famiglia:
#   "Algenib"     (Gravelly)      piu' profonda e ruvida
#   "Alnilam"     (Firm)          piu' asciutta e decisa
#   "Schedar"     (Even)          piu' uniforme e piatta
#   "Sadaltager"  (Knowledgeable) piu' cattedratica
#   "Charon"      (Informative)   la voce precedente
VOICE_NAME = "Gacrux"

# ── Voce esterna (ElevenLabs) ─────────────────────────────────────────
# Se in config/api_keys.json c'e' "elevenlabs_api_key", V.O.I.D. usa questa
# voce al posto di quelle di Google: Gemini produce testo e la voce la
# sintetizza ElevenLabs. Senza chiave si torna in automatico a VOICE_NAME.
ELEVENLABS_VOICE_ID = "iZ2VMzuXOaJUrGnt4pbr"

_CONFIG_PATH = Path(__file__).parent / "api_keys.json"

def _platform_os() -> str:
    """Auto-detect OS when config file is absent."""
    return {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(
        platform.system(), "linux"
    )

def get_config() -> dict:
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def get_os() -> str:
    """Returns: 'windows' | 'mac' | 'linux'"""
    return get_config().get("os_system", _platform_os()).lower()

def is_windows() -> bool: return get_os() == "windows"
def is_mac()     -> bool: return get_os() == "mac"
def is_linux()   -> bool: return get_os() == "linux"
