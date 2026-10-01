"""
test_trova_file.py
------------------
V.O.I.D. trova un file da quello che c'è dentro: «trova il documento dove
c'era il preventivo della bici», «il file che ho scaricato ieri da Discord».

Il bisogno, del 2026-09-30: fino ad allora si cercava solo nei nomi, e
senza una cartella solo sul Desktop. Adesso c'è lo strumento trova_file
(actions/trova_file.py), che interroga l'indice di Windows Search.

Qui si prova che:
- quello che arriva dal modello diventa una richiesta SQL costruita dal
  codice: apici, virgolette e parentesi non entrano, le date sono in UTC,
  le cartelle sono quelle dell'utente;
- dei risultati dell'indice si tengono solo i file veri, dentro le cartelle
  dell'utente, fuori dalle cartelle nascoste, dalle cache e da quella di
  V.O.I.D. (il suo registro scrive le parole di ogni ricerca);
- "scaricato da discord" si decide dal flusso Zone.Identifier, e al modello
  arriva solo il dominio, mai l'indirizzo col gettone;
- nessun file con tutte le parole → quelli con qualcuna, pochi, e lo dice;
- prima i documenti, per le cartelle la meno profonda, per data se non ci
  sono parole;
- l'inizio del contenuto si ripulisce (python-docx, UTF-8 letto come ANSI);
- senza indice si cerca nei nomi, e lo si dice;
- lo strumento è collegato: dichiarazione, esecuzione, sola lettura, non
  "puro", nel prompt.

Niente di vero: la cartella utente è usa e getta (anche Path.home()), e
l'indice è finto. Solo l'ultima sezione chiede qualcosa all'indice vero,
in sola lettura.

Uso:
    python test_trova_file.py
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ── Prima di tutto: niente di vero ──────────────────────────────────────
# Path.home() su Windows legge USERPROFILE: spostato prima di ogni import,
# cosi' nemmeno la cartella OneDrive vera entra nelle ricerche di prova.
radice_prova = Path(tempfile.mkdtemp(prefix="void_test_trova_"))
casa = radice_prova / "casa"
fuori = radice_prova / "fuori"
os.environ["USERPROFILE"] = str(casa)
os.environ["HOME"] = str(casa)

import actions.apri_file as A  # noqa: E402
import actions.testo_immagini as TI  # noqa: E402
import actions.trova_file as T  # noqa: E402
from core.console import assicura_utf8  # noqa: E402

# Il testo delle immagini dell'utente sta in .cache/testo_immagini.db: le
# prove scrivono nel loro. Il 2026-09-30 questa suite, prima di questa riga,
# ha creato il file vero (vuoto) — `run_tests.py` ora lo guarda.
TI.DB_PATH = radice_prova / "testo_immagini.db"
_leggi_una_vera, _nuovo_motore_vero = TI._leggi_una, TI._nuovo_motore

assicura_utf8()

cartelle = {"casa": casa, "desktop": casa / "Desktop", "documenti": casa / "Documents",
            "download": casa / "Downloads", "immagini": casa / "Pictures",
            "musica": casa / "Music", "video": casa / "Videos"}
for c in cartelle.values():
    c.mkdir(parents=True, exist_ok=True)
fuori.mkdir()
progetto = cartelle["download"] / "Mark-XLVIII-main"

_interroga_vero = T._interroga
A.cartella_nota = lambda nome: cartelle[nome]  # type: ignore[assignment]
T.cartella_nota = lambda nome: cartelle[nome]  # type: ignore[assignment]
T.cartelle_consentite = lambda: [casa]  # type: ignore[assignment]
T.ESCLUSE = (progetto,)

# L'indice finto: le richieste che riceve e le righe da dare per AND, per
# OR e per l'elenco delle immagini (url, peso, data come la da' l'indice).
richieste: list[str] = []
righe_and: list[tuple[str, ...]] = []
righe_or: list[tuple[str, ...]] = []
righe_immagini: list[tuple[str, ...]] = []
righe_pesi: list[tuple[str, ...]] = []


def indice_finto(richiesta_sql: str) -> list[tuple[str, ...]]:
    richieste.append(richiesta_sql)
    if "ORDER BY System.Size DESC" in richiesta_sql:
        return list(righe_pesi)
    if "System.Size >=" in richiesta_sql:
        return list(righe_immagini)
    return list(righe_or if " OR \"" in richiesta_sql else righe_and)


def testuali() -> list[str]:
    """Le richieste di testo all'indice, senza quella che elenca le immagini."""
    return [q for q in richieste if "System.Size >=" not in q]


SOLO_ONLINE = str(0x400000 | 0x1000 | 0x20)  # come i file di OneDrive non scaricati


T._interroga = indice_finto  # type: ignore[assignment]

# L'OCR finto: il testo di ogni immagine per nome, quelle che non si
# decodificano, e chi e' stato letto.
testi_ocr: dict[str, str] = {}
illeggibili: set[str] = set()
letti_ocr: list[str] = []
attesa_ocr = [0.0]


async def ocr_finto(motore: object, percorso: Path) -> str:
    import asyncio

    letti_ocr.append(percorso.name)
    if attesa_ocr[0]:
        await asyncio.sleep(attesa_ocr[0])
    if percorso.name in illeggibili:
        raise OSError("Impossibile trovare una trasformazione appropriata")
    return testi_ocr.get(percorso.name, "")


TI._leggi_una = ocr_finto  # type: ignore[assignment]
TI._nuovo_motore = lambda: object()  # type: ignore[assignment]
TI._disponibile = True

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def scrivi(percorso: Path, eta_s: float = 0.0, testo: bytes = b"x") -> Path:
    """Un file finto, `eta_s` secondi più vecchio di adesso."""
    percorso.parent.mkdir(parents=True, exist_ok=True)
    percorso.write_bytes(testo)
    quando = time.time() - eta_s
    os.utime(percorso, (quando, quando))
    return percorso


def url(percorso: Path) -> str:
    """Come lo scrive l'indice: "file:C:/Users/...", senza codifiche."""
    return "file:" + percorso.resolve().as_posix()


def errore(parametri: dict) -> str:
    try:
        T.richiesta(parametri)
    except T.TrovaError as e:
        return str(e)
    return ""


def contains(richiesta_sql: str) -> str:
    trovato = re.search(r"CONTAINS\(\*,'(.*?)'\)", richiesta_sql)
    return trovato.group(1) if trovato else ""


def cerca(parametri: dict) -> str:
    richieste.clear()
    return T.trova_file(parametri)


doc = cartelle["documenti"]
preventivo = scrivi(doc / "Preventivo officina.pdf", eta_s=3 * 86400)
note_bici = scrivi(doc / "note.docx", eta_s=86400)
nascosto = scrivi(doc / ".obsidian" / "preventivo.json")
appdata = scrivi(casa / "AppData" / "Local" / "preventivo.txt")
interno = scrivi(cartelle["download"] / "Sfera" / "_internal" / "preventivo.txt")
registro = scrivi(progetto / "logs" / "void.log")
# Senza indice si cerca per nome: questo lo troverebbe, se non fosse escluso.
registro_nome = scrivi(progetto / "logs" / "preventivo.log")
lontano = scrivi(fuori / "preventivo.pdf")
codice = scrivi(cartelle["download"] / "progetto" / "preventivo.js")
cancellato = doc / "sparito.pdf"

try:
    print("--- 1. quello che arriva dal modello ---")
    check("le parole utili, senza quelle vuote",
          T.parole_utili("il file del preventivo della bici") == ["preventivo", "bici"],
          str(T.parole_utili("il file del preventivo della bici")))
    check("accenti tenuti, doppioni tolti", T.parole_utili("perché perché così") == ["perché", "così"])
    check("al massimo otto parole", len(T.parole_utili(" ".join(f"parola{i}" for i in range(20)))) == 8)
    check("la radice: 'preventivi' → 'preventiv', 'bici' resta", T.radice("preventivi") == "preventiv"
          and T.radice("bici") == "bici" and T.radice("2026") == "2026")
    check("tipo 'pdf'", T._tipo("pdf") == ((".pdf",), False))
    check("tipo 'foto' → immagini", ".jpg" in T._tipo("foto")[0] and ".heic" in T._tipo("foto")[0])
    check("tipo 'cartella'", T._tipo("cartella") == ((), True))
    check("un'estensione pulita passa", T._tipo(".stl") == ((".stl",), False))
    check("un tipo inventato no", "non lo conosco" in errore({"testo": "x", "tipo": "roba strana"}))
    check("un'estensione con dentro un apice no", "non lo conosco" in errore({"testo": "x", "tipo": ".p'df"}))
    r = T.richiesta({"dal": "2026-09-01", "al": "23/09/2026"})
    check("le date, due formati, e 'al' compreso",
          r.dal == datetime(2026, 9, 1) and r.al == datetime(2026, 9, 24), f"{r.dal} → {r.al}")
    check("una data che non si capisce", "non la capisco" in errore({"dal": "ieri l'altro"}))
    check("date al contrario", "dopo" in errore({"dal": "2026-09-10", "al": "2026-09-01"}))
    adesso = datetime(2026, 9, 30, 12, 0)
    check("giorni: 'ieri' = due giorni fa", T._periodo(2, "", "", adesso)[0] == datetime(2026, 9, 28, 12, 0))
    check("giorni fuori misura", "da 1 a" in errore({"giorni": 99999}))
    check("il sito, ripulito", T._sito("Discord.com'--") == "discord.com", T._sito("Discord.com'--"))
    check("scaricato_da vale anche come scaricato", T.richiesta({"scaricato_da": "discord"}).scaricato)
    check("scaricato 'true' detto come testo", T.richiesta({"scaricato": "true"}).scaricato)
    check("niente da cercare: lo dice", "dimmi cosa cercare" in errore({"testo": "il file"}))
    check("una cartella fuori: no", "fuori" in errore({"testo": "x", "dove": str(fuori)}))
    check("«..» che porta fuori: no", "fuori" in errore({"testo": "x", "dove": "documenti/../../fuori"}))
    check("una cartella nota", T.richiesta({"dove": "download"}).radici == [cartelle["download"].resolve()])
    check("un nome di cartella qualunque diventa un filtro", T.richiesta({"testo": "x", "dove": "Sfera"}).sotto == "sfera")

    print("--- 2. la richiesta all'indice la scrive il codice ---")
    # Gli apici di una richiesta pulita: quelli di SCOPE e di CONTAINS. Una
    # parola del modello non deve aggiungerne nemmeno uno.
    apici = T.sql(T.richiesta({"testo": "preventivo"}), 10).count("'")
    cattivi = ["x') OR 1=1 --", "a\"b'c)", "'; DROP TABLE x; --", "\" OR \"*", "')) UNION SELECT *"]
    for cattivo in cattivi:
        q = T.sql(T.richiesta({"testo": f"preventivo {cattivo}"}), 10)
        dentro = contains(q)
        pulito = bool(re.fullmatch(r'"\w+\*"( AND "\w+\*")*', dentro))
        check(f"«{cattivo}» non esce dalle virgolette", pulito, dentro)
        check(f"«{cattivo}»: gli apici sono solo quelli del codice", q.count("'") == apici,
              f"({q.count(chr(39))} invece di {apici})")
    q = T.sql(T.richiesta({"testo": "preventivo bici", "tipo": "pdf"}), 10)
    check("le parole in AND, con l'asterisco", "\"preventiv*\" AND \"bici*\"" in q, q)
    check("il tipo diventa l'estensione", "System.FileExtension = '.pdf'" in q)
    check("con le parole: per rilevanza", q.endswith("ORDER BY System.Search.Rank DESC"))
    check("dentro le cartelle note, non tutta la casa", f"SCOPE='{url(cartelle['documenti'])}'" in q
          and f"SCOPE='{url(casa)}'" not in q, q[:200])
    q = T.sql(T.richiesta({"testo": "preventivo bici"}), 10, "OR")
    check("la seconda strada: in OR", "\"preventiv*\" OR \"bici*\"" in q)
    q = T.sql(T.richiesta({"giorni": 3}), 10)
    check("senza parole: per data", q.endswith("ORDER BY System.DateModified DESC"))
    ora_utc = re.search(r"DateModified >= '([^']+)'", q)
    atteso = (datetime.now() - timedelta(days=3)).astimezone(timezone.utc)
    letto = datetime.strptime(ora_utc.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc) if ora_utc else None
    check("le date in UTC, come le tiene l'indice", letto is not None and abs((letto - atteso).total_seconds()) < 60,
          ora_utc.group(1) if ora_utc else q)
    q = T.sql(T.richiesta({"testo": "sfera", "tipo": "cartella"}), 10)
    check("le cartelle sono Directory (Kind='folder' vale anche per gli zip)",
          "System.ItemType = 'Directory'" in q and "Kind" not in q)
    q = T.sql(T.richiesta({"scaricato": True}), 10)
    check("scaricato: solo il primo livello di Download e Desktop",
          f"DIRECTORY='{url(cartelle['download'])}'" in q and f"DIRECTORY='{url(cartelle['desktop'])}'" in q
          and "SCOPE=" not in q, q[:220])
    apice = scrivi(doc / "l'archivio" / "a.txt").parent
    q = T.sql(T.richiesta({"testo": "x", "dove": str(apice)}), 10)
    check("una cartella con l'apice nel nome: raddoppiato", "l''archivio'" in q, q[:200])

    print("--- 3. dei risultati si tiene solo quello che va ---")
    righe_and[:] = [(url(p), "") for p in (nascosto, appdata, interno, registro, lontano, preventivo)]
    righe_and += [(url(cancellato), ""), ("file://server/condivisa/preventivo.pdf", ""), ("mapi://x", "")]
    frase = cerca({"testo": "preventivo"})
    check("resta il file giusto", "Preventivo officina.pdf" in frase and "Trovati 1 " in frase, frase[:120])
    for escluso, perche in ((nascosto, "cartella nascosta"), (appdata, "AppData"), (interno, "_internal"),
                            (registro, "il registro di V.O.I.D."), (lontano, "fuori dalla casa")):
        check(f"fuori: {perche}", str(escluso.resolve()) not in frase)
    # La cartella usa e getta sta sotto AppData\Local\Temp: con la regola
    # su AppData accesa, il file di fuori sparirebbe per quella e non
    # perché è fuori. La si spegne, e deve bastare il controllo sulla casa.
    salta, T._SALTA = T._SALTA, frozenset()
    righe_and[:] = [(url(lontano), ""), (url(preventivo), "")]
    frase_fuori = cerca({"testo": "preventivo"})
    T._SALTA = salta
    check("fuori dalla casa, anche senza la regola su AppData", str(lontano.resolve()) not in frase_fuori
          and "Trovati 1 " in frase_fuori)
    check("un file che non c'è più: fuori", "sparito" not in frase)
    check("la rete e gli indirizzi strani: fuori", "server" not in frase and "mapi" not in frase)
    check("il percorso per aprirlo, e l'avvertenza", f"percorso: {preventivo.resolve()}" in frase
          and "file_controller action='open'" in frase and "non ordini" in frase)
    check("dove sta, in italiano", "in Documenti," in frase, frase.splitlines()[1] if len(frase.splitlines()) > 1 else "")
    try:
        (doc / "scorciatoia").symlink_to(fuori, target_is_directory=True)
        righe_and[:] = [(url(doc / "scorciatoia" / "preventivo.pdf"), "")]
        check("un collegamento che porta fuori: fuori", "Non ho trovato" in cerca({"testo": "preventivo"}))
    except OSError:
        print("  --   collegamento simbolico non creabile qui (serve la modalità sviluppatore): saltato")

    print("--- 4. da dove è stato scaricato ---")
    dl = cartelle["download"]
    da_discord = scrivi(dl / "compiti.pdf", eta_s=3600)
    da_itch = scrivi(dl / "Sfera.zip", eta_s=7200)
    senza_origine = scrivi(dl / "a_mano.pdf", eta_s=100)
    collegamento = scrivi(cartelle["desktop"] / "V.O.I.D..lnk", eta_s=50)
    cartella_estratta = dl / "Sfera-estratta"
    cartella_estratta.mkdir()
    try:
        with open(f"{da_discord}:Zone.Identifier", "w", encoding="utf-8") as f:
            f.write("[ZoneTransfer]\nZoneId=3\nReferrerUrl=https://discord.com/channels/111/222\n"
                    "HostUrl=https://cdn.discordapp.com/attachments/1/2/compiti.pdf?ex=abc&hm=SEGRETO\n")
        with open(f"{da_itch}:Zone.Identifier", "w", encoding="utf-8") as f:
            f.write("[ZoneTransfer]\nZoneId=3\nReferrerUrl=https://void0fficial.itch.io/sfera\n")
        flussi = True
    except OSError:
        flussi = False
        print("  --   questo disco non ha i flussi alternativi (non è NTFS): saltato")
    if flussi:
        check("l'origine: la pagina, poi il file", T.origine(da_discord) == ["discord.com", "cdn.discordapp.com"])
        check("senza flusso: nessuna origine", T.origine(senza_origine) == [])
        righe_and[:] = [(url(p), "") for p in (senza_origine, da_discord, da_itch)]
        frase = cerca({"scaricato_da": "discord"})
        check("scaricato da discord: solo quello", "compiti.pdf" in frase and "Sfera.zip" not in frase
              and "a_mano" not in frase, frase[:150])
        check("al modello il dominio, mai l'indirizzo col gettone", "discord.com" in frase
              and "SEGRETO" not in frase and "attachments" not in frase and "channels" not in frase)
        frase = cerca({"scaricato_da": "itch"})
        check("scaricato da itch", "Sfera.zip" in frase and "void0fficial.itch.io" in frase and "compiti" not in frase)
        righe_and[:] = [(url(p), "") for p in (collegamento, cartella_estratta, senza_origine, da_discord)]
        frase = cerca({"scaricato": True})
        check("scaricato: una cartella e un collegamento non sono download",
              "Sfera-estratta" not in frase and ".lnk" not in frase and "a_mano.pdf" in frase, frase[:200])
        check("scaricato senza sito: vale anche senza flusso (un browser che non lo scrive)", "a_mano.pdf" in frase)

    print("--- 5. nessun file con tutte le parole ---")
    righe_and[:] = []
    righe_or[:] = [(url(p), "") for p in (preventivo, note_bici)] + [
        (url(scrivi(doc / f"altro{i}.pdf")), "") for i in range(6)]
    frase = cerca({"testo": "preventivo bici officina"})
    check("si riprova con qualcuna, e lo dice", "ne contengono qualcuna" in frase, frase[:100])
    check("una richiesta in AND, poi una in OR", len(testuali()) == 2 and " AND " in contains(testuali()[0])
          and " OR " in contains(testuali()[1]))
    check(f"pochi: al massimo {T.QUANTI_QUALCUNA}", frase.count("   percorso: ") == T.QUANTI_QUALCUNA)
    righe_or[:] = []
    frase = cerca({"testo": "preventivo bici"})
    check("niente neanche così: lo dice, e dice dove ha guardato", frase.startswith("Non ho trovato niente")
          and "dentro i file" in frase, frase)
    frase = cerca({"testo": "preventivo"})
    check("con una parola sola non si riprova", len(testuali()) == 1)

    print("--- 6. l'ordine ---")
    righe_and[:] = [(url(codice), ""), (url(preventivo), "")]
    frase = cerca({"testo": "preventivo"})
    check("cercando parole: prima i documenti, poi il codice",
          frase.find("Preventivo officina.pdf") < frase.find("preventivo.js") and "preventivo.js" in frase)
    check("il codice c'è, ma si dice che non si apre", "non lo apro" in frase)
    installatore = scrivi(dl / "installa.exe", eta_s=10)
    righe_and[:] = [(url(installatore), ""), (url(senza_origine), "")]
    frase = cerca({"scaricato": True})
    check("senza parole resta l'ordine per data (l'installatore è il più recente)",
          frase.find("installa.exe") < frase.find("a_mano.pdf"), frase[:200])
    profonda = doc / "Sfera" / "dist" / "Sfera"
    profonda.mkdir(parents=True)
    zip_come_cartella = scrivi(doc / "Sfera.zip")
    righe_and[:] = [(url(profonda), ""), (url(zip_come_cartella), ""), (url(doc / "Sfera"), "")]
    frase = cerca({"testo": "sfera", "tipo": "cartella"})
    in_cima = frase.find(f"percorso: {(doc / 'Sfera').resolve()}\n")
    check("cartelle: vince la meno profonda", 0 <= in_cima < frase.find(f"percorso: {profonda.resolve()}"),
          frase[:300])
    check("cartelle: uno zip non è una cartella", "Sfera.zip" not in frase)

    print("--- 7. l'inizio del contenuto ---")
    check("la descrizione di python-docx non dice niente", T.inizio_leggibile("generated by python-docx") == "")
    check("UTF-8 letto come ANSI si ripara", T.inizio_leggibile("SFERA \xe2\u20ac\u201d la sfera") == "SFERA — la sfera")
    check("anche l'emoji, con lo spazio che ne fa parte",
          T.inizio_leggibile("\u00f0\u0178\u00a7\u00a0 JARVIS") == "🧠 JARVIS")
    check("una sequenza a metà resta com'è", T.inizio_leggibile("fine â€") == "fine â€")
    check("il testo giusto non si tocca", T.inizio_leggibile("perché così è") == "perché così è")
    lungo = T.inizio_leggibile("parola " * 100)
    check("tagliato, su una parola intera", len(lungo) <= T.RIASSUNTO_MAX + 1 and lungo.endswith("parola…"))
    righe_and[:] = [(url(preventivo), "Preventivo n. 42\r\n  bici da corsa")]
    frase = cerca({"testo": "preventivo"})
    check("nella risposta, su una riga", "comincia con: «Preventivo n. 42 bici da corsa»" in frase)

    print("--- 8. senza indice: i nomi ---")

    def indice_spento(richiesta_sql: str) -> list[tuple[str, str]]:
        raise T.IndiceAssente("servizio spento")

    T._interroga = indice_spento  # type: ignore[assignment]
    frase = cerca({"testo": "preventivo officina"})
    check("trova dal nome", "Preventivo officina.pdf" in frase, frase[:160])
    check("e dice che ha guardato solo i nomi", "solo i NOMI" in frase)
    frase = cerca({"testo": "preventivo"})
    check("anche senza indice: niente nascoste, niente V.O.I.D., niente fuori",
          "preventivo.js" in frase and ".obsidian" not in frase and "preventivo.log" not in frase
          and str(fuori.resolve()) not in frase and "_internal" not in frase, frase[:300])
    scrivi(dl / "sotto" / "scaricato_dentro.pdf")
    frase = cerca({"scaricato": True, "tipo": "pdf"})
    check("scaricato: solo il primo livello di Download", "a_mano.pdf" in frase
          and "scaricato_dentro" not in frase, frase[:200])
    frase = cerca({"testo": "sfera", "tipo": "cartella", "dove": "documenti"})
    check("le cartelle anche dai nomi", f"percorso: {(doc / 'Sfera').resolve()}" in frase, frase[:200])
    T._interroga = indice_finto  # type: ignore[assignment]

    print("--- 9. lo strumento ---")
    check("un errore diventa una frase, non un'eccezione", cerca({"testo": "il"}).startswith("Non ho cercato:"))
    check("un tipo sbagliato anche", cerca({"testo": "x", "tipo": "boh"}).startswith("Non ho cercato:"))

    print("--- 9b. il testo delle immagini ---")

    def riga_immagine(percorso: Path, peso: int | None = None, attributi: str = "32") -> tuple[str, ...]:
        """Come la da' l'indice: url, peso, data in UTC, attributi."""
        info = percorso.stat()
        quando = datetime.fromtimestamp(int(info.st_mtime), timezone.utc)
        return (url(percorso), str(info.st_size if peso is None else peso), str(quando), attributi)

    grande = b"x" * (TI.PESO_MINIMO + 10)
    img = cartelle["immagini"]
    schermata = scrivi(img / "Screenshot 2026-09-20.png", eta_s=86400, testo=grande)
    lavagna = scrivi(img / "lavagna.jpg", eta_s=3600, testo=grande)
    telefono = scrivi(img / "20260927_160214.heic", eta_s=7200, testo=grande)
    piccola = scrivi(img / "icona.png", testo=b"x" * 100)
    img_nascosta = scrivi(img / ".miniature" / "schermata.png", testo=grande)
    img_progetto = scrivi(progetto / "assets" / "schermata.png", testo=grande)
    testi_ocr.update({schermata.name: "Steam\nIl tuo codice: ABCD-1234\nRiscatta entro domani",
                      lavagna.name: "Disequazioni fratte\nx - 1 / x + 2 > 0",
                      "schermata.png": "codice steam segreto"})
    illeggibili.add(telefono.name)
    in_onedrive = scrivi(casa / "OneDrive" / "Immagini" / "foto_online.jpg", testo=grande)
    testi_ocr[in_onedrive.name] = "codice steam anche qui"
    righe_immagini[:] = [riga_immagine(p) for p in (schermata, lavagna, telefono, img_nascosta, img_progetto)]
    righe_immagini.append(riga_immagine(piccola, peso=100))
    righe_immagini.append(riga_immagine(in_onedrive, attributi=SOLO_ONLINE))
    righe_immagini.append((url(fuori / "x.png"), str(TI.PESO_MINIMO + 1), str(datetime.now(timezone.utc))))
    righe_immagini.append((url(img / "rotta.png"), "non è un numero", "nemmeno una data"))

    check("contiene: ogni parola è l'inizio di una parola", T.contiene("Il tuo codice: ABCD", ["codici", "tuo"])
          and not T.contiene("Il tuo codice", ["codice", "steam"]))
    # Un accento in mezzo alla parola: quello in fondo lo taglia gia' la radice.
    check("contiene: senza accenti", T.contiene("il mio résumé", ["resume"]))
    check("l'estratto: la riga con la parola, e quella dopo",
          T.estratto(testi_ocr[schermata.name], ["codice"]) == "Il tuo codice: ABCD-1234 Riscatta entro domani")
    check("l'estratto: vince la riga con più parole chieste",
          T.estratto("Menu File\nsteam\nIl codice steam è qui\nfine", ["codice", "steam"])
          == "Il codice steam è qui fine")
    q = T.sql(T.richiesta({"testo": "x", "tipo": "immagine"}), 10, peso_minimo=TI.PESO_MINIMO,
              colonne=T._COLONNE_IMMAGINI)
    check("l'elenco delle immagini: peso minimo e le colonne di peso e data",
          f"System.Size >= {TI.PESO_MINIMO}" in q and q.startswith("SELECT TOP 10 System.ItemUrl, System.Size, "
                                                                  "System.DateModified"), q[:120])
    candidate, in_rete = T.immagini_candidate()
    nomi = [p.name for p, _, _ in candidate]
    check("candidate: la più recente per prima, senza le escluse",
          nomi == ["lavagna.jpg", "20260927_160214.heic", "Screenshot 2026-09-20.png"], str(nomi))
    check("quelle solo su OneDrive si contano ma non si leggono (si scaricherebbero)", in_rete == 1)
    check("il peso e la data vengono dall'indice", candidate[0][2] == TI.PESO_MINIMO + 10
          and abs(candidate[0][1] - lavagna.stat().st_mtime) < 1.5)
    check("con tipo pdf non si guarda nelle immagini",
          not T._nelle_immagini(T.richiesta({"testo": "codice", "tipo": "pdf"}))
          and T._nelle_immagini(T.richiesta({"testo": "codice", "tipo": "immagine"})))
    check("senza parole nemmeno", not T._nelle_immagini(T.richiesta({"tipo": "immagine"})))

    righe_and[:] = []
    letti_ocr.clear()
    frase = cerca({"testo": "codice steam"})
    check("trova lo screenshot dal testo che c'è dentro", "Screenshot 2026-09-20.png" in frase, frase[:200])
    check("e dice cosa c'è scritto, sulla riga giusta",
          "testo nell’immagine: «Steam Il tuo codice: ABCD-1234»" in frase)
    check("non le immagini nascoste né quelle di V.O.I.D. (hanno le stesse parole)",
          ".miniature" not in frase and "assets" not in frase)
    check("la prima volta le legge tutte, dalla più recente, tranne quella solo online",
          letti_ocr == ["lavagna.jpg", "20260927_160214.heic", "Screenshot 2026-09-20.png"], str(letti_ocr))
    check("e dice che quella su OneDrive non l'ha letta", "1 immagini stanno solo su OneDrive" in frase
          and "foto_online" not in frase)
    check("il testo resta nel magazzino di prova", TI.magazzino().quante() == 3
          and TI.magazzino().percorso == radice_prova / "testo_immagini.db")
    letti_ocr.clear()
    frase = cerca({"testo": "disequazioni", "tipo": "immagine"})
    check("la volta dopo non rilegge niente", letti_ocr == [] and "lavagna.jpg" in frase, str(letti_ocr))
    check("l'illeggibile non si riprova", "20260927_160214.heic" not in letti_ocr)
    scrivi(lavagna, testo=grande + b"y")
    righe_immagini[:] = [riga_immagine(p) for p in (schermata, lavagna, telefono)]
    letti_ocr.clear()
    cerca({"testo": "disequazioni"})
    check("un'immagine cambiata si rilegge, le altre no", letti_ocr == ["lavagna.jpg"], str(letti_ocr))

    righe_and[:] = [(url(preventivo), "")]
    testi_ocr[schermata.name] += "\npreventivo"
    scrivi(schermata, testo=grande + b"z")
    righe_immagini[:] = [riga_immagine(p) for p in (schermata, lavagna)]
    frase = cerca({"testo": "preventivo", "tipo": "immagine"})
    check("chiesta un'immagine, quella trovata dal testo va prima",
          frase.find("Screenshot") < frase.find("Preventivo officina"), frase[:200])

    print("--- 9c. poco tempo, niente OCR, immagini sparite ---")
    nuove = [scrivi(img / f"nuova{i}.png", eta_s=i, testo=grande) for i in range(6)]
    righe_immagini[:] = [riga_immagine(p) for p in nuove]
    salva = T.LETTURA_IN_RICERCA_S
    T.LETTURA_IN_RICERCA_S, attesa_ocr[0] = 0.05, 0.03
    letti_ocr.clear()
    frase = cerca({"testo": "niente"})
    T.LETTURA_IN_RICERCA_S, attesa_ocr[0] = salva, 0.0
    check("col tempo finito si ferma, e dice quante restano", 0 < len(letti_ocr) < 6
          and f"Il testo di {6 - len(letti_ocr)} immagini non l'ho ancora letto" in frase, frase[-160:])
    TI._disponibile = False
    letti_ocr.clear()
    frase = cerca({"testo": "niente"})
    TI._disponibile = True
    check("senza OCR non legge e lo dice", letti_ocr == [] and "manca l'OCR di Windows" in frase, frase[-160:])
    nuove[0].unlink()
    tolte = TI.magazzino().dimentica_sparite()
    check("il testo di un'immagine cancellata si dimentica", tolte == 1
          and str(nuove[0].resolve()) not in TI.magazzino().testi({str(nuove[0].resolve())}))

    print("--- 9d. il lettore in sottofondo ---")
    import threading

    ultime = [scrivi(img / f"sottofondo{i}.png", eta_s=i, testo=grande) for i in range(3)]
    righe_immagini[:] = [riga_immagine(p) for p in ultime]
    salva_pausa = T.PAUSA_FRA_IMMAGINI_S
    T.PAUSA_FRA_IMMAGINI_S = 0.0
    letti_ocr.clear()
    fermati = threading.Event()
    lettore = T.avvia_lettura_immagini(fermati)
    fine = time.monotonic() + 5
    while time.monotonic() < fine and len(letti_ocr) < 3:
        time.sleep(0.02)
    fermati.set()
    if lettore is not None:
        lettore.join(5)
    check("legge in sottofondo le immagini nuove, e si ferma quando glielo si dice",
          sorted(letti_ocr) == sorted(p.name for p in ultime) and lettore is not None and not lettore.is_alive(),
          str(letti_ocr))
    # Fermato a metà giro: non finisce le altre prima di smettere.
    tante = [scrivi(img / f"giro{i}.png", eta_s=i, testo=grande) for i in range(15)]
    righe_immagini[:] = [riga_immagine(p) for p in tante]
    letti_ocr.clear()
    attesa_ocr[0] = 0.02
    fermati = threading.Event()
    lettore = T.avvia_lettura_immagini(fermati)
    fine = time.monotonic() + 5
    while time.monotonic() < fine and len(letti_ocr) < 2:
        time.sleep(0.005)
    fermati.set()
    if lettore is not None:
        lettore.join(5)
    attesa_ocr[0] = 0.0
    T.PAUSA_FRA_IMMAGINI_S = salva_pausa
    check("fermato a metà giro, si ferma all'immagine dopo", 2 <= len(letti_ocr) < 15, f"({len(letti_ocr)} lette)")
    TI._disponibile = False
    check("senza OCR il lettore non parte", T.avvia_lettura_immagini(threading.Event()) is None)
    TI._disponibile = True
    righe_immagini[:] = []

    print("--- 9e. i file più pesanti ---")

    def riga_peso(percorso: Path, peso: int | None = None, attributi: str = "32") -> tuple[str, ...]:
        """Come la da' l'indice: url, peso, attributi."""
        return (url(percorso), str(percorso.stat().st_size if peso is None else peso), attributi)

    pesi = cartelle["download"] / "pesi"
    video = scrivi(pesi / "video grande.mp4", testo=b"a" * 3000)
    archivio = scrivi(pesi / "archivio.zip", testo=b"b" * 2000)
    nota = scrivi(pesi / "nota.txt", testo=b"c" * 1000)
    cache_pesante = scrivi(pesi / ".cache" / "enorme.bin", testo=b"d")
    righe_pesi[:] = [riga_peso(cache_pesante, 9_000_000), riga_peso(video), riga_peso(archivio),
                     (url(pesi / "sul_cloud.mp4"), "8000", SOLO_ONLINE), riga_peso(nota)]
    frase = cerca({"azione": "pesanti", "quanti": 3})
    check("pesanti: dal più grande", 0 <= frase.find("video grande.mp4") < frase.find("archivio.zip")
          < frase.find("nota.txt"), frase[:250])
    check("pesanti: niente cartelle nascoste", "enorme.bin" not in frase)
    check("pesanti: quelli solo su OneDrive non si contano, e lo dice", "sul_cloud" not in frase
          and "1 file stanno solo su OneDrive" in frase)
    check("pesanti: non cancella, e lo dice", "Non ho cancellato niente" in frase)
    check("pesanti: il totale", "insieme fanno 6 KB" in frase, frase[frase.find("insieme"):][:40])
    script = scrivi(pesi / "grande.js", testo=b"j" * 5000)
    righe_pesi[:] = [riga_peso(script), riga_peso(video)]
    frase = cerca({"azione": "pesanti", "testo": "grande"})
    check("pesanti con delle parole: resta l'ordine del peso (i documenti non passano avanti)",
          0 <= frase.find("grande.js") < frase.find("video grande.mp4"), frase[:200])
    per_peso = [q for q in richieste if "ORDER BY System.Size DESC" in q]
    check("pesanti: dall'indice, per peso, solo file", len(per_peso) == 1
          and "System.ItemType <> 'Directory'" in per_peso[0])
    try:
        T.sql(T.richiesta({"testo": "x"}), 10, ordine="System.Size DESC; DROP")
        check("un ordine non previsto si rifiuta", False)
    except ValueError:
        check("un ordine non previsto si rifiuta", True)
    check("il peso delle cartelle non si sa: lo dice", cerca({"azione": "pesanti", "tipo": "cartella"})
          .startswith("Non ho cercato:"))
    check("un'azione che non c'è", cerca({"azione": "cancella"}).startswith("Non ho cercato:"))
    check("i sinonimi delle azioni", T.azione("duplicati") == "doppioni" and T.azione("") == "cerca"
          and T.azione("più pesanti") == "pesanti")

    print("--- 9f. i doppioni ---")
    salva = (T.DOPPIONI_PESO_MINIMO, T.CAMPIONE, T.INTERO_FINO_A, T.DOPPIONI_TETTO_S)
    # Pezzi da 16 byte e confronto intero fino a 4000: con file di pochi KB si
    # provano le due strade (tre pezzi uguali ma file diversi; file troppo
    # grandi per confrontarli tutti).
    T.DOPPIONI_PESO_MINIMO, T.CAMPIONE, T.INTERO_FINO_A = 1, 16, 4000
    contenuto = bytes(range(256)) * 12                                   # 3072 byte
    foto = scrivi(dl / "doppi" / "foto.jpg", testo=contenuto)
    copia = scrivi(doc / "copia di foto.jpg", testo=contenuto)
    # Diverso al byte 1500: fuori dai tre pezzi (0, 1528, 3056), quindi solo il
    # confronto intero se ne accorge.
    quasi = scrivi(doc / "altra.jpg", testo=contenuto[:1500] + b"X" + contenuto[1501:])
    grande_a = scrivi(dl / "doppi" / "filmato.mp4", testo=b"G" * 5000)
    grande_b = scrivi(doc / "filmato copia.mp4", testo=b"G" * 5000)
    libreria_a = scrivi(dl / "prog1" / "libcef.dll", testo=b"L" * 4500)
    libreria_b = scrivi(dl / "prog2" / "libcef.dll", testo=b"L" * 4500)
    online_a, online_b = dl / "online1.mp4", dl / "online2.mp4"
    righe_pesi[:] = [(url(online_a), "6000", SOLO_ONLINE), (url(online_b), "6000", SOLO_ONLINE),
                     riga_peso(grande_a), riga_peso(grande_b), riga_peso(libreria_a), riga_peso(libreria_b),
                     riga_peso(foto), riga_peso(copia), riga_peso(quasi), riga_peso(nota)]
    aperti_doppioni: list[str] = []
    leggi_pezzi_vero = T._leggi_pezzi

    def leggi_pezzi_contati(percorso: Path, peso: int, scadenza: float, intero: bool) -> str:
        aperti_doppioni.append(percorso.name)
        return leggi_pezzi_vero(percorso, peso, scadenza, intero)

    T._leggi_pezzi = leggi_pezzi_contati  # type: ignore[assignment]
    frase = cerca({"azione": "doppioni"})
    check("doppioni: le due foto uguali, identiche", "«copia di foto.jpg / foto.jpg», 3 KB, 2 copie identiche"
          in frase, frase[:300])
    check("doppioni: dove stanno tutte e due", "in Download\\doppi (percorso:" in frase
          and "in Documenti (percorso:" in frase)
    check("doppioni: stessi tre pezzi ma file diverso, il confronto intero lo scarta", "altra.jpg" not in frase)
    check("doppioni: troppo grandi per confrontarli tutti: «quasi certamente», non «identiche»",
          "2 copie quasi certamente identiche" in frase and "filmato" in frase)
    check("doppioni: le librerie dei programmi non si contano (né si aprono)", "libcef" not in frase
          and "libcef.dll" not in aperti_doppioni)
    check("doppioni: quelli solo su OneDrive non si aprono", "online1.mp4" not in aperti_doppioni
          and "1 file stanno solo su OneDrive" not in frase and "2 file stanno solo su OneDrive" in frase)
    check("doppioni: un peso che non si ripete non si apre", "nota.txt" not in aperti_doppioni)
    check("doppioni: lo spazio sprecato e niente cancellato", "Le copie in più occupano 8 KB" in frase
          and "Non ho cancellato niente" in frase, frase[frase.find("Le copie"):][:60])
    check("doppioni: il gruppo che spreca di più per primo", frase.find("filmato") < frase.find("foto.jpg"))
    T.DOPPIONI_TETTO_S = 0.0
    aperti_doppioni.clear()
    frase = cerca({"azione": "doppioni"})
    check("doppioni: finito il tempo, lo dice", "Non ho fatto in tempo a confrontare" in frase, frase[-200:])
    check("doppioni: finito il tempo, non apre più niente", aperti_doppioni == [], str(aperti_doppioni))
    T._leggi_pezzi = leggi_pezzi_vero  # type: ignore[assignment]
    T.DOPPIONI_PESO_MINIMO, T.CAMPIONE, T.INTERO_FINO_A, T.DOPPIONI_TETTO_S = salva
    righe_pesi[:] = []

    print("--- 10. è collegato ---")
    principale = Path("main.py").read_text(encoding="utf-8")
    prompt = Path("core/prompt.txt").read_text(encoding="utf-8")
    import core.errori_tool as E
    import core.lezioni as L

    dichiarazione = principale[principale.find('"name": "trova_file"'):]
    dichiarazione = dichiarazione[:dichiarazione.find('"name": "desktop_control"')]
    check("la dichiarazione per Gemini", bool(dichiarazione))
    check("nella dichiarazione tutti i tipi che il codice conosce",
          all(f'"{t}"' in dichiarazione for t in T.TIPI))
    check("l'esecuzione, fuori dal ciclo degli eventi",
          'elif name == "trova_file":' in principale and "trova_file(parameters=args" in principale)
    risorse = principale[principale.find("_RISORSE_TOOL: dict"):principale.find("def _corsia")]
    check("nessuna corsia: non aspetta i compiti che sfogliano", '"trova_file"' not in risorse)
    check("sola lettura: si può riprovare", "trova_file" in E._SOLO_LETTURA)
    check("NON puro: porta nomi e contenuto di file altrui", "trova_file" not in L.PURI)
    check("nel prompt", "trova_file: \"trova il documento" in prompt)
    import ast as _ast

    elenco = next(n for n in _ast.parse(principale).body if isinstance(n, _ast.Assign)
                  and getattr(n.targets[0], "id", "") == "TOOL_DECLARATIONS")
    gestione = next(d for d in _ast.literal_eval(elenco.value) if d["name"] == "file_controller")
    check("file_controller rimanda a trova_file", "call trova_file first" in gestione["description"])
    avvio = principale[principale.find("async def _dopo_la_prima_connessione"):]
    avvio = avvio[:avvio.find("async def _avvia_dashboard")]
    check("il lettore delle immagini parte a V.O.I.D. online, fuori dal ciclo asyncio",
          "avvia_lettura_immagini" in avvio and "to_thread" in avvio)
finally:
    T._interroga = _interroga_vero  # type: ignore[assignment]
    TI.magazzino().chiudi()
    shutil.rmtree(radice_prova, ignore_errors=True)

print("--- 11. l'indice vero, in sola lettura ---")
if sys.platform == "win32":
    try:
        documenti_veri = Path(os.path.expandvars(r"%SystemDrive%\Users"))
        righe = _interroga_vero(
            f"SELECT TOP 3 System.ItemUrl, System.Search.AutoSummary FROM SYSTEMINDEX "
            f"WHERE SCOPE='file:{documenti_veri.as_posix()}' ORDER BY System.DateModified DESC")
        check("risponde con delle righe (url, inizio)", isinstance(righe, list)
              and all(isinstance(u, str) and isinstance(s, str) for u, s in righe), f"({len(righe)} righe)")
        check("e i percorsi sono veri, non tradotti ('Utenti')",
              all(u.lower().startswith("file:") and "/Utenti/" not in u for u, _ in righe))
    except T.IndiceAssente as e:
        print(f"  --   indice di Windows Search non disponibile qui ({e}): saltato")
else:
    print("  --   non è Windows: saltato")

print("--- 12. l'OCR vero, su un'immagine fatta qui ---")
try:
    import asyncio

    from PIL import Image, ImageDraw, ImageFont

    motore = _nuovo_motore_vero()
    cartella_ocr = Path(tempfile.mkdtemp(prefix="void_test_ocr_"))
    try:
        disegno = Image.new("RGB", (900, 200), "white")
        ImageDraw.Draw(disegno).text((30, 60), "Preventivo bici 2026", fill="black",
                                     font=ImageFont.truetype("arial.ttf", 64))
        disegno.save(cartella_ocr / "prova.png")
        letto = asyncio.run(_leggi_una_vera(motore, cartella_ocr / "prova.png"))
        check("l'OCR di Windows legge il testo di un'immagine", T.contiene(letto, ["preventivo", "bici", "2026"]),
              repr(letto))
        Image.new("RGB", (10, 10), "white").save(cartella_ocr / "vuota.png")
        check("un'immagine senza testo dà testo vuoto",
              asyncio.run(_leggi_una_vera(motore, cartella_ocr / "vuota.png")).strip() == "")
    finally:
        shutil.rmtree(cartella_ocr, ignore_errors=True)
except TI.OcrAssente as e:
    print(f"  --   OCR di Windows non disponibile qui ({e}): saltato")
except (ImportError, OSError) as e:
    print(f"  --   non riesco a disegnare l'immagine di prova ({e}): saltato")

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
