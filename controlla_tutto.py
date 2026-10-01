"""
controlla_tutto.py
-------------------
Prova sul campo tutte le funzioni di V.O.I.D., su QUESTO computer.

Le suite di test verificano che il codice faccia quello che deve. Questo
verifica un'altra cosa: che qui e adesso funzioni davvero — che il
microfono ci sia, che il modello vocale sia scaricato, che i sensori
rispondano, che Spotify e Gmail siano collegati, che la matematica torni.

È la differenza fra "il codice è giusto" e "sul tuo computer va".
Nessuna azione viene eseguita: si guarda e si riferisce.

Uso:
    python controlla_tutto.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from core.console import assicura_utf8

assicura_utf8()

BENE, MALE, ATTENZIONE = "  ✓", "  ✗", "  !"
esiti: list[tuple[str, str]] = []


def riporta(stato: str, cosa: str, dettaglio: str = "") -> None:
    esiti.append((stato, cosa))
    print(f"{stato} {cosa}" + (f" — {dettaglio}" if dettaglio else ""))


def titolo(t: str) -> None:
    print(f"\n── {t} " + "─" * max(0, 58 - len(t)))


# ══════════════════════════════════════════════════════════════════════

titolo("Richiamo vocale")
try:
    from core.wake_word import (
        WAKE_PHRASES,
        WakeWordDetector,
        describe_model,
        model_present,
    )
    if model_present():
        riporta(BENE, "modello vocale installato", describe_model())
        WakeWordDetector(16000)
        riporta(BENE, "riconoscitore avviabile",
                f"{len(WAKE_PHRASES)} coppie accettate")
    else:
        riporta(MALE, "modello vocale ASSENTE",
                "lancia: python setup_wakeword.py")
except Exception as e:
    riporta(MALE, "richiamo vocale", f"{type(e).__name__}: {e}")

try:
    import sounddevice as sd
    ingressi = [d for d in sd.query_devices() if d["max_input_channels"] > 0]
    if ingressi:
        riporta(BENE, "microfono", f"{len(ingressi)} ingressi, "
                f"predefinito: {sd.query_devices(kind='input')['name'][:40]}")
    else:
        riporta(MALE, "nessun microfono trovato")
except Exception as e:
    riporta(MALE, "microfono", f"{type(e).__name__}")


titolo("Monitor di sistema")
try:
    from actions.system_monitor import get_metrics_snapshot, sorgente_temperatura
    t0 = time.perf_counter()
    m = get_metrics_snapshot()
    durata = (time.perf_counter() - t0) * 1000
    presenti = [k for k, v in m.items() if v is not None]
    assenti = [k for k, v in m.items() if v is None]
    riporta(BENE if len(presenti) >= 4 else ATTENZIONE,
            f"misure disponibili: {len(presenti)}/5",
            ", ".join(f"{k}={m[k]}" for k in presenti))
    if assenti:
        riporta(ATTENZIONE, "misure non disponibili", ", ".join(assenti))
    riporta(BENE if durata < 50 else ATTENZIONE,
            "costo di una lettura", f"{durata:.1f} ms")
    riporta(BENE if m.get("cpu_temp_c") is not None else ATTENZIONE,
            "temperatura CPU", f"fonte: {sorgente_temperatura()}")
except Exception as e:
    riporta(MALE, "monitor di sistema", f"{type(e).__name__}: {e}")


titolo("Matematica")
try:
    from actions.matematica import matematica
    prove = [
        ("derivata", {"action": "deriva", "expression": "x^2 sen(x)"},
         "regola del prodotto"),
        ("integrale verificato", {"action": "integra", "expression": "x e^x"},
         "Verificato"),
        ("equazione", {"action": "risolvi", "expression": "x^2-5x+6=0"},
         "x = 2"),
        ("limite", {"action": "limite", "expression": "sen(x)/x",
                    "from": "0"}, "1"),
        ("matrice", {"action": "determinante",
                     "expression": "[[1,2],[3,4]]"}, "-2"),
        ("differenziale", {"action": "differenziale",
                           "expression": "y'' + y = 0"}, "sin(x)"),
    ]
    for nome, args, atteso in prove:
        r = matematica(args)
        riporta(BENE if atteso in r else MALE, nome,
                "" if atteso in r else r.splitlines()[0][:60])
except Exception as e:
    riporta(MALE, "matematica", f"{type(e).__name__}: {e}")


titolo("Memoria delle conversazioni")
try:
    from core.diario import diario
    d = diario()
    quante = d.quante()
    riporta(BENE, "archivio raggiungibile", f"{quante} battute registrate")
    riporta(BENE if d.ricerca_piena else ATTENZIONE,
            "ricerca a parole",
            "attiva" if d.ricerca_piena else "assente, si cerca con LIKE")
    if quante:
        ultima = d.recenti(1)[0]
        riporta(BENE, "ultima battuta", ultima["quando"][:16].replace("T", " "))
    else:
        riporta(ATTENZIONE, "archivio vuoto",
                "si riempie parlando con V.O.I.D.")
except Exception as e:
    riporta(MALE, "diario", f"{type(e).__name__}: {e}")


titolo("Spotify")
try:
    import actions.spotify_control as SP
    if not SP.client_id():
        riporta(MALE, "Client ID assente",
                "va messo in config/api_keys.json")
    elif not SP.is_linked():
        riporta(ATTENZIONE, "Client ID presente ma non autorizzato",
                "lancia: python setup_spotify.py")
    else:
        conto = SP.tipo_account()
        riporta(BENE, "collegato", f"account {conto or 'sconosciuto'}")
        if conto != "premium":
            riporta(ATTENZIONE, "account gratuito",
                    "le canzoni partono via applicazione, non via API")
        nomi = SP.known_names(5)
        riporta(BENE, "vocabolario dei nomi",
                f"{len(nomi)} artisti noti" if nomi else "vuoto")
except Exception as e:
    riporta(MALE, "spotify", f"{type(e).__name__}: {e}")


titolo("Gmail")
try:
    from actions.gmail_control import indirizzo, is_linked, stato
    if not is_linked():
        # Due casi diversi, e vanno detti diversi: "non l'hai collegata"
        # e "l'hai collegata a metà" si risolvono in modi diversi.
        riporta(ATTENZIONE, "non collegata",
                "lancia: python setup_gmail.py")
    else:
        esito = stato()
        if not esito.get("imap"):
            riporta(MALE, "collegata ma non risponde",
                    str(esito.get("errore", ""))[:80])
        else:
            riporta(BENE, "collegata", indirizzo())
            non_letti = esito.get("non_letti") or 0
            riporta(BENE if not non_letti else ATTENZIONE, "posta in arrivo",
                    f"{non_letti} non lette su {esito.get('in_arrivo')} "
                    f"in arrivo")
            riporta(BENE, "cartella «Tutti i messaggi»",
                    str(esito.get("cartella_tutti", "?")))
            riporta(BENE if esito.get("smtp") else MALE, "invio",
                    "collegato" if esito.get("smtp")
                    else str(esito.get("errore", ""))[:80])
except Exception as e:
    riporta(MALE, "gmail", f"{type(e).__name__}: {e}")


titolo("Google Calendar")
try:
    from actions.calendar_control import is_linked, stato, usa_ponte
    if not is_linked():
        # Due casi diversi, come per Gmail: "non l'hai collegato" e
        # "l'hai collegato a metà" si risolvono in modi diversi. Qui si
        # indica la strada che non passa da Google Cloud, che è la più
        # semplice: l'altra resta scritta in CLAUDE.md per chi la vuole.
        riporta(ATTENZIONE, "non collegato",
                "lancia: python setup_calendar_bridge.py")
    else:
        # Sapere da quale delle due strade passa è la prima cosa da
        # controllare quando qualcosa non torna: si risolvono in modi
        # diversi, e i messaggi d'errore parlano di cose diverse.
        riporta(BENE, "strada in uso",
                "ponte Apps Script" if usa_ponte() else "API di Google")
        esito = stato()
        if esito.get("errore"):
            riporta(MALE, "collegato ma non risponde",
                    str(esito["errore"])[:80])
        else:
            riporta(BENE, "collegato",
                    f"agenda «{esito.get('calendario') or '?'}»")
            prossimo = esito.get("prossimo")
            riporta(BENE, "prossimo impegno" if prossimo else "agenda vuota",
                    str(prossimo or "niente in programma"))
except Exception as e:
    riporta(MALE, "google calendar", f"{type(e).__name__}: {e}")


titolo("Registro ClasseViva")
try:
    from actions.classeviva_control import is_linked, stato
    if not is_linked():
        riporta(ATTENZIONE, "non collegato",
                "lancia: python setup_classeviva.py")
    else:
        # Si entra davvero e si legge: e' l'unico modo di sapere che
        # l'API dell'app, che non e' pubblica, risponde ancora uguale.
        esito = stato()
        if not esito.get("accesso"):
            riporta(MALE, "collegato ma non entra",
                    str(esito.get("errore", ""))[:80])
        else:
            riporta(BENE, "collegato", f"profilo di {esito.get('nome')}")
            riporta(BENE, "voti letti", str(esito.get("voti")))
            riporta(BENE, "compiti dei prossimi 7 giorni", str(esito.get("compiti")))
except Exception as e:
    riporta(MALE, "classeviva", f"{type(e).__name__}: {e}")


titolo("Regolazioni del computer")
try:
    from actions.pc_tweaks import TWEAKS, siamo_amministratori
    da_fare = a_posto = 0
    for t in TWEAKS:
        try:
            if t.stato()[0] == "da_fare":
                da_fare += 1
            elif t.stato()[0] == "a_posto":
                a_posto += 1
        except Exception:
            pass
    riporta(BENE, f"{len(TWEAKS)} regolazioni conosciute",
            f"{a_posto} già a posto, {da_fare} da fare")
    riporta(ATTENZIONE if not siamo_amministratori() else BENE,
            "permessi",
            "amministratore" if siamo_amministratori()
            else "utente normale: alcune restano fuori")
    from actions.pc_tweaks import DIARIO as DIARIO_TWEAK
    riporta(BENE, "diario delle modifiche",
            "presente" if DIARIO_TWEAK.exists() else "vuoto (niente da annullare)")
except Exception as e:
    riporta(MALE, "pc_tweaks", f"{type(e).__name__}: {e}")


titolo("Messaggistica")
try:
    import actions.messaggi as SM
    from core.finestre import visibili
    riporta(BENE, "lettura delle finestre", f"{len(visibili())} aperte")
    for app in ("WhatsApp", "Telegram", "Discord"):
        if SM.finestra_di(app) is not None:
            riporta(BENE, f"{app} è aperto", "non verrà riaperto")
    riporta(BENE, "instradamento", "signal→Signal, ig→Instagram"
            if (SM.piattaforma("signal"), SM.piattaforma("ig")) == ("signal", "instagram")
            else "ROTTO")
except Exception as e:
    riporta(MALE, "messaggistica", f"{type(e).__name__}: {e}")


titolo("Interfaccia")
try:
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    import ui as U
    app = QApplication.instance() or QApplication([])
    win = U.MainWindow()
    win.resize(1180, 820)
    win.show()
    app.processEvents()
    riporta(BENE, "finestra costruita", f"scala {win._k:.2f}")
    riporta(BENE, "pannello di sistema",
            f"{len(win._barre)} barre: "
            + ", ".join(b.etichetta for b in win._barre))
    riporta(BENE, "stato dormiente", U.MainWindow.STATES["DORMANT"][0])
    riporta(BENE, "cadenza della massa",
            f"{U.FlowMesh.FRAME_MS} ms attiva, "
            f"{U.FlowMesh.FRAME_MS_CALMO} ms a riposo")
    win.close()
except Exception as e:
    riporta(MALE, "interfaccia", f"{type(e).__name__}: {e}")


titolo("Latenza")
try:
    import sounddevice as sd2

    import main as M2
    def _ms(latenza) -> float:
        """sounddevice restituisce un numero, o una coppia sui flussi
        doppi: qui i flussi sono a senso unico, ma il tipo resta largo."""
        if isinstance(latenza, (tuple, list)):
            latenza = latenza[0]
        return float(latenza) * 1000

    blocco = 1000 * M2.CHUNK_SIZE / M2.SEND_SAMPLE_RATE
    riporta(BENE if blocco <= 32 else ATTENZIONE,
            "blocco del microfono", f"{blocco:.0f} ms")

    u = sd2.RawOutputStream(samplerate=M2.RECEIVE_SAMPLE_RATE, channels=1,
                            dtype="int16", blocksize=M2.CHUNK_SIZE,
                            latency=M2.LATENZA_USCITA_S)
    u.start()
    lat_u = _ms(u.latency)
    u.stop()
    u.close()
    riporta(BENE if lat_u <= 100 else ATTENZIONE,
            "buffer d'uscita", f"{lat_u:.0f} ms (senza chiederlo erano 213)")

    i = sd2.InputStream(samplerate=M2.SEND_SAMPLE_RATE, channels=1,
                        dtype="int16", blocksize=M2.CHUNK_SIZE, latency="low")
    i.start()
    lat_i = _ms(i.latency)
    i.stop()
    i.close()
    riporta(BENE if lat_i <= 50 else ATTENZIONE,
            "buffer d'ingresso", f"{lat_i:.0f} ms")

    riporta(BENE if M2.SILENZIO_FINE_TURNO_MS <= 600 else ATTENZIONE,
            "silenzio di fine turno",
            f"{M2.SILENZIO_FINE_TURNO_MS} ms (erano 700)")

    totale = lat_i + lat_u + M2.SILENZIO_FINE_TURNO_MS
    riporta(BENE, "attesa introdotta dal computer",
            f"~{totale:.0f} ms in tutto (il resto lo mette la rete)")
except Exception as e:
    riporta(MALE, "latenza", f"{type(e).__name__}: {e}")


titolo("Configurazione e chiavi")
try:
    from config import get_config
    cfg = get_config()
    riporta(BENE if cfg.get("gemini_api_key") else MALE,
            "chiave Gemini", "presente" if cfg.get("gemini_api_key") else "ASSENTE")
    for nome, chiave in (("Spotify", "spotify_client_id"),
                         ("Google (client id)", "google_client_id"),
                         ("Google (ponte)", "calendar_bridge_url"),
                         ("Gmail", "gmail_address"),
                         ("Gmail (password per le app)", "gmail_app_password"),
                         ("ClasseViva", "classeviva_user")):
        riporta(BENE if cfg.get(chiave) else ATTENZIONE, f"chiave {nome}",
                "presente" if cfg.get(chiave) else "assente")
    for f in (".env", "config/api_keys.json", "config/spotify_token.json",
              "config/calendar_token.json",
              "memory/conversazioni.db", "config/tweaks_journal.json"):
        if Path(f).exists():
            riporta(BENE, f"{f}", "escluso da git" if f in
                    Path(".gitignore").read_text(encoding="utf-8") else "⚠ VERSIONATO")
except Exception as e:
    riporta(MALE, "configurazione", f"{type(e).__name__}: {e}")


titolo("Protezioni")
try:
    import subprocess

    import main as M
    riporta(BENE if subprocess.run.__name__ == "_run_con_limite" else MALE,
            "limite di tempo sui comandi",
            f"{getattr(M, 'TIMEOUT_COMANDI_S', '?')} s")
    from core.background import quante_vive
    riporta(BENE, "attività in sottofondo tracciate", f"{quante_vive()} in corso")
    from memory.memory_manager import format_memory_for_prompt, load_memory
    testo = format_memory_for_prompt(load_memory())
    nomi_visibili = [r for r in testo.splitlines()
                     if r.lower().startswith(("name:", "user name:", "nome:"))]
    riporta(BENE if not nomi_visibili else MALE,
            "nessun nome proprio nel prompt",
            "" if not nomi_visibili else str(nomi_visibili))
except Exception as e:
    riporta(MALE, "protezioni", f"{type(e).__name__}: {e}")


# ══════════════════════════════════════════════════════════════════════

buoni = sum(1 for s, _ in esiti if s == BENE)
avvisi = sum(1 for s, _ in esiti if s == ATTENZIONE)
rotti = sum(1 for s, _ in esiti if s == MALE)

print(f"\n{'═' * 62}")
print(f"  {buoni} a posto, {avvisi} da sapere, {rotti} da sistemare")
if rotti:
    print("\n  Da sistemare:")
    for s, cosa in esiti:
        if s == MALE:
            print(f"    · {cosa}")
if avvisi:
    print("\n  Da sapere:")
    for s, cosa in esiti:
        if s == ATTENZIONE:
            print(f"    · {cosa}")
print()
sys.exit(1 if rotti else 0)
