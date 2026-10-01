"""
test_apri_file.py
-----------------
V.O.I.D. apre i file: «apri il file dei compiti che hai appena fatto».

Il guasto, del 2026-09-27: finiti i compiti di latino, chiesto di aprire
il file, V.O.I.D. rispondeva «non riesco ad aprire direttamente il file».
Nessuno strumento sapeva farlo. Adesso c'è l'azione 'open' di
file_controller (actions/apri_file.py).

Qui si prova che:
- il file si trova dal percorso intero, da «Documenti\\V.O.I.D. Compiti\\…»,
  dal solo nome e da due parole («compiti latino»), e che fra più file
  vince il più recente;
- un Word senza programma apre il PDF accanto, e senza PDF non apre niente
  (mai la finestra «Scegli un'app»);
- si aprono solo documenti, immagini, suoni, video e cartelle: un .exe, un
  .lnk, un .bat no, nemmeno chiesti per nome;
- fuori dalle cartelle dell'utente non si apre niente, neanche con «..»;
- file_controller, compiti e studio passano tutti da qui;
- nel prompt e nelle dichiarazioni il modello sa che può aprire un file.

Niente si apre davvero: `_avvia` è sostituita, le cartelle sono usa e getta.

Uso:
    python test_apri_file.py
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import actions.apri_file as A
from core.console import assicura_utf8

assicura_utf8()

# ── Prima di tutto: niente di vero ──────────────────────────────────────
radice = Path(tempfile.mkdtemp(prefix="void_test_apri_"))
casa = radice / "casa"
fuori = radice / "fuori"
cartelle = {"casa": casa, "desktop": casa / "Desktop", "documenti": casa / "Documents",
            "download": casa / "Downloads", "immagini": casa / "Pictures",
            "musica": casa / "Music", "video": casa / "Videos"}
for c in cartelle.values():
    c.mkdir(parents=True, exist_ok=True)
fuori.mkdir()

aperti: list[Path] = []
programmi: dict[str, str | None] = {".pdf": "Google Chrome", ".docx": "Word", ".png": "Foto"}

A.cartella_nota = lambda nome: cartelle[nome]  # type: ignore[assignment]
A.cartelle_consentite = lambda: [casa]  # type: ignore[assignment]
A._avvia = lambda percorso: aperti.append(percorso)  # type: ignore[assignment]
A.programma = lambda estensione: programmi.get(estensione)  # type: ignore[assignment]

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def scrivi(percorso: Path, eta_s: float = 0.0) -> Path:
    """Un file finto, `eta_s` secondi più vecchio di adesso."""
    percorso.parent.mkdir(parents=True, exist_ok=True)
    percorso.write_bytes(b"x")
    quando = time.time() - eta_s
    os.utime(percorso, (quando, quando))
    return percorso


def apri(richiesta: str) -> tuple[str, Path | None]:
    """(frase, file aperto). La frase comincia con NON se non si è aperto."""
    aperti.clear()
    try:
        frase = A.apri(richiesta)
    except A.ApriError as e:
        frase = f"NON: {e}"
    return frase, (aperti[-1] if aperti else None)


compiti = cartelle["documenti"] / "V.O.I.D. Compiti"
latino_docx = scrivi(compiti / "2026-09-28 Latino.docx", eta_s=2)
latino_pdf = scrivi(compiti / "2026-09-28 Latino.pdf", eta_s=1)
vecchio = scrivi(compiti / "2026-09-21 Latino.pdf", eta_s=7 * 86400)
mate = scrivi(compiti / "2026-09-29 Matematica.pdf", eta_s=3600)
foto = scrivi(cartelle["desktop"] / "gita.png")

try:
    print("--- 1. trovare il file ---")
    frase, file = apri(str(latino_pdf))
    check("il percorso intero", file == latino_pdf.resolve(), frase)
    frase, file = apri("Documenti\\V.O.I.D. Compiti\\2026-09-28 Latino.pdf")
    check("«Documenti\\V.O.I.D. Compiti\\…», come lo dice il messaggio dei compiti",
          file == latino_pdf.resolve(), frase)
    frase, file = apri("documents/V.O.I.D. Compiti/2026-09-28 Latino.docx")
    check("«documents/…», la scorciatoia inglese", file == latino_docx.resolve(), frase)
    frase, file = apri("2026-09-28 Latino.pdf")
    check("il solo nome, cercato nelle cartelle di V.O.I.D.", file == latino_pdf.resolve(), frase)
    frase, file = apri("2026-09-28 Latino.docx")
    check("il solo nome con l'estensione: quella chiesta, non il PDF", file == latino_docx.resolve(), frase)
    frase, file = apri("il file dei compiti di latino")
    check("«il file dei compiti di latino»: il più recente", file == latino_pdf.resolve(), frase)
    frase, file = apri("compito latino")
    check("«compito» trova «Compiti»", file == latino_pdf.resolve(), frase)
    frase, file = apri("C:\\Users\\qualcuno\\Documents\\V.O.I.D. Compiti\\2026-09-29 Matematica.pdf")
    check("un percorso intero sbagliato: si cerca il nome", file == mate.resolve(), frase)
    frase, file = apri("gita")
    check("anche fuori dalle cartelle di V.O.I.D. (Desktop)", file == foto.resolve(), frase)
    frase, file = apri("Documenti/V.O.I.D. Compiti")
    check("una cartella si apre", file == compiti.resolve() and "cartella" in frase, frase)
    frase, file = apri("V.O.I.D. Compiti")
    check("una cartella di V.O.I.D. anche per nome", file == compiti.resolve(), frase)
    frase, file = apri("compiti di storia dell'arte")
    check("quello che non c'è: nessuna apertura, e lo dice", file is None and "non trovo" in frase, frase)
    frase, file = apri("")
    check("niente richiesta: nessuna apertura", file is None, frase)

    print("--- 2. mai «Scegli un'app» ---")
    programmi[".docx"] = None
    frase, file = apri(str(latino_docx))
    check("Word senza programma: si apre il PDF accanto", file == latino_pdf.resolve(), frase)
    check("e lo dice", "PDF" in frase and "Latino.pdf" in frase, frase)
    solo_word = scrivi(compiti / "2026-09-30 Chimica.docx")
    frase, file = apri(str(solo_word))
    check("Word senza programma e senza PDF: non si apre", file is None and "programma" in frase, frase)
    programmi[".pdf"] = None
    frase, file = apri(str(latino_docx))
    check("nemmeno per il PDF: non si apre", file is None, frase)
    programmi[".pdf"], programmi[".docx"] = "Google Chrome", "Word"

    print("--- 3. solo documenti, immagini, suoni, video ---")
    # Come su Windows vero: questi tipi un programma ce l'hanno (per .exe e'
    # "%1", cioe' se stesso). A fermarli dev'essere l'elenco, non il registro.
    for estensione in (".exe", ".lnk", ".bat", ".hta", ".cmd", ".url", ".docm", ".ps1"):
        programmi[estensione] = "Windows"
    for nome in ("installa.exe", "collegamento.lnk", "script.bat", "pagina.hta", "comando.cmd",
                 "sito.url", "macro.docm", "codice.ps1"):
        pericoloso = scrivi(cartelle["download"] / nome)
        frase, file = apri(str(pericoloso))
        check(f"«{nome}» per percorso: no", file is None, frase)
        frase, file = apri(nome)
        check(f"«{nome}» per nome: no", file is None, frase)
    print("--- 4. solo dentro le cartelle dell'utente ---")
    lontano = scrivi(fuori / "segreto.pdf")
    frase, file = apri(str(lontano))
    check("un file fuori: no", file is None and "fuori" in frase, frase)
    frase, file = apri("Documenti/../../fuori/segreto.pdf")
    check("«..» che porta fuori: no", file is None, frase)
    try:
        (casa / "Documents" / "scorciatoia").symlink_to(fuori, target_is_directory=True)
        frase, file = apri("Documenti/scorciatoia/segreto.pdf")
        check("un collegamento che porta fuori: no", file is None, frase)
    except OSError:
        print("  --   collegamento simbolico non creabile qui (serve la modalità sviluppatore): saltato")

    print("--- 5. chi passa da qui ---")
    import actions.gestione_file as F

    aperti.clear()
    frase = F.file_controller({"action": "open", "path": "2026-09-28 Latino.pdf"})
    check("file_controller action='open'", aperti[-1:] == [latino_pdf.resolve()], frase)
    aperti.clear()
    frase = F.file_controller({"action": "apri", "path": "documents", "name": "V.O.I.D. Compiti/2026-09-28 Latino.pdf"})
    check("anche 'apri', con path + name", aperti[-1:] == [latino_pdf.resolve()], frase)
    aperti.clear()
    frase = F.file_controller({"action": "open", "path": "installa.exe"})
    check("un rifiuto dice NON L'HO APERTO", frase.startswith("NON L'HO APERTO") and not aperti, frase)

    import actions.compiti_libro as C

    aperti.clear()
    check("compiti_libro.apri_file apre", C.apri_file(latino_pdf) is True and aperti == [latino_pdf.resolve()])
    programmi[".docx"] = None
    aperti.clear()
    check("…e senza programma non fa comparire niente", C.apri_file(solo_word) is False and not aperti)
    programmi[".docx"] = "Word"

    import actions.studio_libro as S

    sorgente_studio = Path(S.__file__).read_text(encoding="utf-8")
    check("studio_libro dice se l'ha aperto davvero",
          "aperto = apri_file(percorso)" in sorgente_studio and "NON l'ho aperto" in sorgente_studio)
    for modulo in (C, S, F):
        sorgente = Path(str(modulo.__file__))
        check(f"{sorgente.name}: niente os.startfile diretto",
              "os.startfile(" not in sorgente.read_text(encoding="utf-8"))

    print("--- 6. il modello sa che può ---")
    principale = Path("main.py").read_text(encoding="utf-8")
    prompt = Path("core/prompt.txt").read_text(encoding="utf-8")
    import ast as _ast

    elenco = next(n for n in _ast.parse(principale).body if isinstance(n, _ast.Assign)
                  and getattr(n.targets[0], "id", "") == "TOOL_DECLARATIONS")
    dichiarate = {d["name"]: d for d in _ast.literal_eval(elenco.value)}
    azione = dichiarate["file_controller"]["parameters"]["properties"]["action"]
    check("la dichiarazione di file_controller offre 'open'", "open" in azione.get("enum", azione.get("description", "")))
    check("open_app rimanda i file a file_controller",
          "file_controller con action='open'" in dichiarate["open_app"]["description"])
    check("file_controller in corsia 'schermo' (una finestra davanti al libro)",
          '"file_controller": "schermo"' in principale)
    check("nel prompt c'è la strada per aprire un file", "file_controller: \"apri il file dei compiti\"" in prompt)
    check("il prompt non dice più che i file non si aprono", "it does not open them:" not in prompt)

    print("--- 7. il programma vero, letto dal registro ---")
    import importlib

    vero = importlib.reload(A)
    if sys.platform == "win32":
        check("un tipo inventato non ha programma (sarebbe «Scegli un'app»)", vero.programma(".xyzvoid") is None)
        check("il testo semplice ne ha uno", vero.programma(".txt") is not None, f"({vero.programma('.txt')})")
    else:
        print("  --   non è Windows: saltato")
finally:
    shutil.rmtree(radice, ignore_errors=True)


print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
