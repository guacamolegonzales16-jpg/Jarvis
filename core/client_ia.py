"""
core/client_ia.py
------------------
Un solo client verso Gemini, riusato da tutto il programma.

IL CONTO
Costruire `genai.Client` costa 73 ms la prima volta e 28 ogni volta
dopo (misurato il 2026-09-17). Ma il costo che si sente non e' quello:
dentro il client c'e' un pool di connessioni HTTP, e un client nuovo
vuole una connessione nuova — quindi un handshake TLS da rifare da capo,
che e' la parte lenta. Chi chiama Gemini da un tool lo faceva ricreando
il client a ogni richiesta: dodici punti diversi del progetto, ognuno
col suo `genai.Client(api_key=...)`, ognuno con la sua stretta di mano.

E' lo stesso errore che faceva `config.get_config()` prima della cache
su mtime: chiedere ogni volta qualcosa che non cambia. Si costruisce una
volta e si tiene.

PERCHE' NON UNO SOLO E BASTA
`timeout` non e' lo stesso per tutti: chi riassume un video lungo vuole
aspettare due minuti e mezzo, chi legge una pagina web no. Il timeout
sta dentro il client, quindi si tiene un client per ogni timeout chiesto
— che nella pratica sono due o tre, non uno per chiamata.

E SE CAMBIA LA CHIAVE
`config.get_config()` rilegge il file quando cambia, quindi la chiave
puo' cambiare mentre V.O.I.D. gira. Il client si ricostruisce quando la
chiave non e' piu' quella con cui era nato: senza, si continuerebbe a
bussare con le credenziali vecchie fino al riavvio.
"""

from __future__ import annotations

import threading
from typing import Any

from config import get_config

# (chiave api, timeout) → client. La chiave fa parte dell'indice apposta:
# vedi "E SE CAMBIA LA CHIAVE" qui sopra.
_client: dict[tuple[str, int | None], Any] = {}

# Si arriva qui da piu' thread insieme — i tool girano nel pool di
# esecuzione, e adesso anche in parallelo fra loro. Senza lucchetto due
# thread che chiedono il primo client insieme ne costruirebbero due, che
# e' esattamente lo spreco che questo modulo esiste per togliere.
_lucchetto = threading.Lock()


def chiave_api() -> str:
    """La chiave di Gemini, letta dalla configurazione (che ha gia' la sua cache)."""
    return str(get_config().get("gemini_api_key", "") or "")


def client_genai(timeout_ms: int | None = None) -> Any:
    """Il client condiviso verso Gemini; `timeout_ms` come quello di prima.

    Senza timeout si prende quello della libreria. Con, se ne tiene uno
    per valore: e' il motivo per cui la cache e' un dizionario e non una
    variabile sola.
    """
    indice = (chiave_api(), timeout_ms)
    with _lucchetto:
        cliente = _client.get(indice)
        if cliente is None:
            from google import genai
            from google.genai import types as gt

            opzioni = gt.HttpOptions(timeout=timeout_ms) if timeout_ms else None
            cliente = genai.Client(api_key=indice[0], http_options=opzioni)
            _client[indice] = cliente
        return cliente


def dimentica() -> None:
    """Butta i client tenuti da parte. Serve alle prove, non all'uso."""
    with _lucchetto:
        _client.clear()
