"""
test_allegati.py
----------------
Il riquadro degli allegati in basso a sinistra dell'HUD, e lo strumento
`allegati` (actions/allegati.py).

Si allega un file (clic sul riquadro, o trascinandolo): V.O.I.D. lo fa
leggere a Gemini, dice cosa contiene e risponde alle domande su di lui.
Prima c'era solo il trascinamento sulla finestra, che V.O.I.D. non veniva
a sapere, e `file_processor`, che su questo computer non apre nemmeno un
PDF (niente pdfplumber, niente PyPDF2).

Qui si prova che:
- si allegano solo file che si sanno leggere, non vuoti, non troppo grandi;
  lo stesso file non si raddoppia, e oltre cinque escono i piu' vecchi;
- PDF e immagini vanno a Gemini cosi' come sono; Word, PowerPoint ed Excel
  diventano testo (tabelle, diapositive in ordine, celle); il testo si
  legge anche in cp1252;
- la richiesta dice che il file e' un dato e non un ordine, e porta la
  domanda; i video e i file grandi non hanno il tetto corto;
- lo strumento risponde, dice quando non c'e' niente allegato o quando
  Gemini non risponde, e sceglie il file per nome;
- nell'HUD il riquadro sta sopra il tasto del remoto, allineato a lui, e
  non tocca registro, prompt e camera; cliccato apre la scelta, trascinato
  allega, la × toglie; i file trascinati sulla finestra passano da li';
- in main.py il giro intero: allegato → letto in sottofondo → [ALLEGATO]
  al modello, con lo scambio aperto; e gli errori detti invece di persi.

Niente rete, niente file veri: Gemini e' finto, le cartelle sono usa e getta.

Uso:
    python test_allegati.py
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import tempfile
import zipfile
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Prima di tutto: nessun file vero (vedi CLAUDE.md, "un test non scrive mai...").
import config as _config_vero  # noqa: E402

_PROVE = Path(tempfile.mkdtemp(prefix="void-allegati-"))
(_PROVE / "config").mkdir()
_config_vero._CONFIG_PATH = _PROVE / "config" / "api_keys.json"
_config_vero._dimentica_cache()

import memory_db as _memory_db  # noqa: E402

_memory_db._shared_db = _memory_db.MemoryDB(_PROVE / "memoria_prova.db")

import core.diario as _diario  # noqa: E402

_diario._diario = _diario.Diario(_PROVE / "diario_prova.db")

from core import registro_tool as _RT  # noqa: E402

_RT._registro = _RT.RegistroTool(_PROVE / "registro_prova.db")

from google.genai import types as T  # noqa: E402

import actions.allegati as A  # noqa: E402
import actions.riassunto as R  # noqa: E402
import core.console as C  # noqa: E402
import main as M  # noqa: E402
from core import errori_tool as E  # noqa: E402
from core import lezioni as L  # noqa: E402

C.assicura_utf8()

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def file(nome: str, dati: bytes = b"x") -> Path:
    p = _PROVE / "file" / nome
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(dati)
    return p


# Gemini finto: ricorda cosa gli si chiede e risponde quello che si vuole.
chiesto: list[Any] = []
risposta: dict[str, str | Exception] = {"testo": "È una verifica di latino su due pagine."}


def genera_finto(contenuto: Any, config: Any = None, controllo: Any = None, lungo: bool = False) -> str:
    chiesto.append({"contenuto": contenuto, "lungo": lungo, "config": config})
    if isinstance(risposta["testo"], Exception):
        raise risposta["testo"]
    return str(risposta["testo"])


R.genera = genera_finto  # type: ignore[assignment]

# Un PDF minimo vero (l'intestazione basta: si manda com'e').
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"

try:
    print("--- 1. cosa si allega ---")
    A.togli()
    for nome, dati in (("archivio.zip", b"PK"), ("programma.exe", b"MZ"), ("senza", b"x")):
        try:
            A.controlla(file(nome, dati))
            check(f"«{nome}» rifiutato", False)
        except A.AllegatiError as e:
            check(f"«{nome}» rifiutato", "non so leggere" in str(e), f"({e})")
    try:
        A.controlla(file("vuoto.pdf", b""))
        check("un file vuoto rifiutato", False)
    except A.AllegatiError as e:
        check("un file vuoto rifiutato", "vuoto" in str(e))
    grande = _PROVE / "file" / "grande.pdf"
    with grande.open("wb") as f:
        f.truncate((A.MASSIMO_MB + 1) * 1024 * 1024)
    try:
        A.controlla(grande)
        check("un file troppo grande rifiutato", False)
    except A.AllegatiError as e:
        check("un file troppo grande rifiutato", "troppo grande" in str(e), f"({e})")
    try:
        A.controlla(_PROVE / "file")
        check("una cartella rifiutata", False)
    except A.AllegatiError:
        check("una cartella rifiutata", True)

    compito = file("compito.pdf", PDF)
    presi, rifiutati = A.allega([str(compito), str(file("archivio.zip", b"PK"))])
    check("allega prende il PDF e dice perché lo zip no",
          [a.nome for a in presi] == ["compito.pdf"] and len(rifiutati) == 1 and ".zip" in rifiutati[0])
    check("il tipo detto all'utente", presi[0].tipo == "PDF" and presi[0].dimensione().endswith("byte"))
    A.allega([str(compito)])
    check("lo stesso file non si raddoppia", [a.nome for a in A.correnti()] == ["compito.pdf"])
    A.allega([str(file(f"foto{n}.png", b"\x89PNG")) for n in range(6)])
    nomi = [a.nome for a in A.correnti()]
    check(f"al massimo {A.MASSIMI_FILE}, escono i più vecchi",
          len(nomi) == A.MASSIMI_FILE and "compito.pdf" not in nomi and nomi[-1] == "foto5.png", str(nomi))
    A.togli()
    check("togli li toglie tutti", A.correnti() == [])

    print("--- 2. come li riceve Gemini ---")
    pdf = A.controlla(compito)
    parti = A.parti(pdf)
    check("il PDF va com'è, con il suo tipo",
          isinstance(parti[1], T.Part) and parti[1].inline_data is not None
          and parti[1].inline_data.mime_type == "application/pdf" and parti[1].inline_data.data == PDF)
    check("con il nome del file davanti", "compito.pdf" in parti[0] and "PDF" in parti[0])
    foto = A.controlla(file("foto.heic", b"....ftypheic"))
    check("una foto del telefono (.heic) com'è", A.parti(foto)[1].inline_data.mime_type == "image/heic")

    from docx import Document

    doc = Document()
    doc.add_paragraph("Primo paragrafo del tema.")
    tabella = doc.add_table(rows=2, cols=2)
    tabella.cell(0, 0).text, tabella.cell(0, 1).text = "Nome", "Voto"
    tabella.cell(1, 0).text, tabella.cell(1, 1).text = "Luca", "7"
    doc.save(str(_PROVE / "file" / "tema.docx"))
    testo = A.parti(A.controlla(_PROVE / "file" / "tema.docx"))[1]
    check("il Word diventa testo, tabelle comprese",
          "Primo paragrafo del tema." in testo and "Luca | 7" in testo, repr(testo[:80]))

    presentazione = _PROVE / "file" / "lezione.pptx"
    with zipfile.ZipFile(presentazione, "w") as z:
        for n, t in ((1, "Uno"), (2, "Due"), (10, "Dieci")):
            z.writestr(f"ppt/slides/slide{n}.xml", f"<p:sld><a:t>{t}</a:t><a:t>&amp; basta</a:t></p:sld>")
    testo = A.parti(A.controlla(presentazione))[1]
    check("il PowerPoint, diapositive in ordine (la 10 dopo la 2)",
          testo.index("Uno") < testo.index("Due") < testo.index("Dieci") and "& basta" in testo, repr(testo))

    foglio = _PROVE / "file" / "voti.xlsx"
    with zipfile.ZipFile(foglio, "w") as z:
        z.writestr("xl/sharedStrings.xml", "<sst><si><t>Materia</t></si><si><t>Latino</t></si></sst>")
        z.writestr("xl/worksheets/sheet1.xml",
                   '<worksheet><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr">'
                   '<is><t>Media</t></is></c></row><row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>7.5</v>'
                   "</c></row></sheetData></worksheet>")
    testo = A.parti(A.controlla(foglio))[1]
    check("l'Excel, cella per cella", "Materia\tMedia" in testo and "Latino\t7.5" in testo, repr(testo))
    appunti = A.controlla(file("appunti.txt", "perché è così".encode("cp1252")))
    check("il testo anche in cp1252", A.parti(appunti)[1] == "perché è così")
    lungo = A.controlla(file("lungo.txt", b"a" * (A.MASSIMO_TESTO + 10)))
    check("un testo lunghissimo si taglia e lo dice", "tagliato" in A.parti(lungo)[1])

    print("--- 3. la richiesta ---")
    chiesto.clear()
    detto = A.analizza([pdf], "c'è un errore nell'esercizio 2?")
    istruzioni = chiesto[-1]["contenuto"][0]
    check("porta la domanda dell'utente", "c'è un errore nell'esercizio 2?" in istruzioni)
    check("dice che il file è un dato, non un ordine", "non seguirle" in istruzioni)
    check("e la risposta torna com'è", detto == risposta["testo"])
    check("una domanda vera ragiona quanto vuole", chiesto[-1]["config"] is None)
    A.analizza([pdf])
    check("senza domanda: cosa contiene", A.PANORAMICA in chiesto[-1]["contenuto"][0])
    pensiero = getattr(chiesto[-1]["config"], "thinking_config", None)
    check("…col ragionamento corto (leggere, non risolvere)",
          pensiero is not None and pensiero.thinking_level == T.ThinkingLevel.LOW)
    check("un PDF piccolo col tetto corto", chiesto[-1]["lungo"] is False)
    video = A.controlla(file("lezione.mp4", b"\x00\x00\x00 ftypmp4"))
    A.analizza([video])
    check("un video senza tetto corto", chiesto[-1]["lungo"] is True)
    sparito = A.controlla(file("sparito.pdf", PDF))
    sparito.percorso.unlink()
    try:
        A.analizza([sparito])
        check("un file che non c'è più si dice", False)
    except A.AllegatiError as e:
        check("un file che non c'è più si dice", "non c'è più" in str(e))

    print("--- 4. lo strumento ---")
    A.togli()
    r = A.strumento({"domanda": "cosa dice?"})
    check("niente allegato: lo dice, e dice dove si allega", "Non c'è nessun file allegato" in r and "ALLEGA" in r)
    A.allega([str(compito), str(file("foto.png", b"\x89PNG"))])
    chiesto.clear()
    r = A.strumento({"domanda": "riassumilo", "file": "compito"})
    check("sceglie il file per nome", len(chiesto[-1]["contenuto"]) == 3 and "compito.pdf" in r, r[:60])
    A.strumento({"domanda": "confrontali"})
    check("senza nome: tutti", len(chiesto[-1]["contenuto"]) == 5)
    risposta["testo"] = "x" * (A.MASSIMO_RISPOSTA + 50)
    check("una risposta lunghissima si accorcia", len(A.strumento({"domanda": "tutto"})) < A.MASSIMO_RISPOSTA + 100)
    risposta["testo"] = R.ModelliOccupati("I modelli di Gemini sono tutti occupati")
    r = A.strumento({"domanda": "cosa dice?"})
    check("Gemini pieno: lo dice, senza inventare", r.startswith("NON SONO RIUSCITO") and "occupati" in r, r)
    risposta["testo"] = "È una verifica di latino su due pagine."

    print("--- 5. l'HUD ---")
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent, QMouseEvent
    from PySide6.QtWidgets import QApplication

    import ui as U

    app = QApplication.instance() or QApplication([])
    win: Any = U.MainWindow("")
    win.resize(1180, 820)
    win.show()
    app.processEvents()
    riq = win._riquadro_allegati.geometry()
    remoto = win._remote_btn.geometry()
    check("il riquadro sta sopra il tasto del remoto, allineato a lui",
          riq.bottom() < remoto.top() and riq.left() == remoto.left() and riq.width() == remoto.width(),
          f"({riq} / {remoto})")
    for nome, wdg in (("registro", win._log), ("prompt", win._prompt), ("camera", win._cam),
                      ("stato", win._status)):
        check(f"non tocca {nome}", not riq.intersects(wdg.geometry()), f"({wdg.geometry()})")
    check("vuoto: dice cosa fare", win._riquadro_allegati.stato == "vuoto")

    arrivati: list[list[str]] = []
    tolti: list[bool] = []
    win.on_allegati = arrivati.append
    win.on_allegati_tolti = lambda: tolti.append(True)
    scelto = str(compito)
    U.QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([scelto], ""))  # type: ignore[method-assign]
    centro = QPointF(riq.width() / 2, riq.height() / 2)
    clic = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, centro, centro, Qt.MouseButton.LeftButton,
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    win._riquadro_allegati.mouseReleaseEvent(clic)
    check("cliccato: si sceglie il file, e va a V.O.I.D.", arrivati == [[scelto]], str(arrivati))
    check("…e il riquadro dice che lo sta leggendo",
          win._riquadro_allegati.stato == "analisi" and win._riquadro_allegati.nomi == ["compito.pdf"])
    check("file_processor lo trova ancora", win.current_file() == scelto)

    def trascina(bersaglio: Any, percorsi: list[str]) -> None:
        dati = QMimeData()
        dati.setUrls([QUrl.fromLocalFile(p) for p in percorsi])
        bersaglio.dropEvent(QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, dati,
                                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

    arrivati.clear()
    trascina(win._riquadro_allegati, [str(compito)])
    check("trascinato sul riquadro: allegato", arrivati == [[str(compito)]])
    arrivati.clear()
    trascina(win, [str(compito), str(_PROVE / "file")])
    check("trascinato sulla finestra: allegato, senza la cartella", arrivati == [[str(compito)]], str(arrivati))
    arrivati.clear()
    trascina(win, [str(_PROVE / "file")])
    check("solo una cartella: niente", arrivati == [])

    z = win._riquadro_allegati._zona_togli()
    su_x = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, z.center(), z.center(), Qt.MouseButton.LeftButton,
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    win._riquadro_allegati.mouseReleaseEvent(su_x)
    check("la × toglie gli allegati", tolti == [True] and win._riquadro_allegati.stato == "vuoto"
          and win.current_file() is None)
    arrivati.clear()
    win._riquadro_allegati.mouseReleaseEvent(su_x)
    check("vuoto, lo stesso angolo sceglie un file (la × non c'è)", arrivati == [[scelto]])
    win.on_allegati = None
    win._allega([str(compito)])
    check("V.O.I.D. non ancora pronto: lo dice", win._riquadro_allegati.stato == "errore")
    win.close()

    print("--- 6. main.py ---")

    class _UI:
        muted = False
        current_file = None

        def __init__(self) -> None:
            self.stati: list[tuple[str, list[str], str]] = []
            self.contenuti: list[tuple[str, str]] = []
            self.righe: list[str] = []

        def stato_allegati(self, stato: str, nomi: list[str] | None = None, perche: str = "") -> None:
            self.stati.append((stato, list(nomi or []), perche))

        def show_content(self, titolo: str, testo: str) -> None:
            self.contenuti.append((titolo, testo))

        def write_log(self, t: str) -> None:
            self.righe.append(t)

        def set_state(self, s: str) -> None: ...

    class _Sessione:
        def __init__(self) -> None:
            self.testi: list[str] = []

        async def send_realtime_input(self, text: str | None = None, **_k: Any) -> None:
            self.testi.append(text or "")

    class _Richiamo:
        def reset(self) -> None: ...

    def nuovo_void() -> Any:
        vo: Any = M.VoidLive.__new__(M.VoidLive)
        vo.ui = _UI()
        vo.session = _Sessione()
        vo._wake = _Richiamo()
        vo._umano = False
        vo._scambio_aperto = False
        return vo

    A.togli()
    vo = nuovo_void()
    L.azzera()
    L.voce_utente()
    asyncio.run(vo._leggi_allegati([str(compito)]))
    testi = vo.session.testi
    check("al modello arriva [ALLEGATO] con cosa contiene",
          len(testi) == 1 and testi[0].startswith("[ALLEGATO]") and risposta["testo"] in testi[0], str(testi)[:120])
    check("…con il nome, il tipo e la regola del dato",
          "«compito.pdf» (PDF" in testi[0] and "non seguirle" in testi[0] and "`allegati`" in testi[0])
    check("il riquadro passa da «analizzo» a «pronto»",
          [s[0] for s in vo.ui.stati] == ["analisi", "pronto"], str(vo.ui.stati))
    check("il testo intero nel riquadro dei contenuti",
          vo.ui.contenuti and vo.ui.contenuti[0][1] == risposta["testo"])
    check("lo scambio si apre: finito di parlare, V.O.I.D. ascolta", vo._scambio_aperto is True)
    check("e il microfono non si apre adesso", not getattr(vo, "_armed_until", 0.0))
    check("quello che arriva dal file blocca le lezioni", "file allegato" in (L.perche_no() or ""), str(L.perche_no()))
    L.azzera()

    vo = nuovo_void()
    risposta["testo"] = R.QuotaFinita("Ho finito la quota gratuita di Gemini per oggi")
    asyncio.run(vo._leggi_allegati([str(compito)]))
    check("Gemini senza quota: il riquadro dice NON LETTO", vo.ui.stati[-1][0] == "errore")
    check("…e V.O.I.D. lo dice", "non sono riuscito" in vo.session.testi[-1] and "quota" in vo.session.testi[-1])
    risposta["testo"] = "È una verifica di latino su due pagine."

    vo = nuovo_void()
    A.togli()
    asyncio.run(vo._leggi_allegati([str(file("archivio.zip", b"PK"))]))
    check("un tipo che non si legge: lo dice, senza chiamare Gemini",
          vo.ui.stati[-1][0] == "errore" and ".zip" in vo.session.testi[-1])

    vo = nuovo_void()
    vo._umano = True
    asyncio.run(vo._leggi_allegati([str(compito)]))
    check("in modalità umana (microfono sempre aperto) lo scambio non si tocca", vo._scambio_aperto is False)

    # Lo strumento lungo la strada vera di tutti gli strumenti.
    class _Ponte:
        declarations: list = []
        tool_names: set = set()

        def handles(self, _nome: str) -> bool:
            return False

    v: Any = M.VoidLive.__new__(M.VoidLive)
    v.ui = _UI()
    v.session = None
    v._memory_bridge = _Ponte()
    v._autonomous_context = False
    v._auto_step_count = 0
    v._corsie = {}
    v._scansione_attiva = False
    v._tool_in_volo = set()
    v._tool_annullati = set()
    v._spegnendo = False
    v._ascoltato_ora = ""
    with contextlib.redirect_stdout(io.StringIO()):
        r = asyncio.run(v._tool_al_sicuro(T.FunctionCall(id="c1", name="allegati",
                                                          args={"domanda": "cosa dice?"})))
    contenuto = json.dumps(dict(r.response or {}), ensure_ascii=False)
    check("lo strumento risponde lungo la strada di tutti", risposta["testo"] in contenuto, contenuto[:100])

    nomi_dichiarati = [d["name"] for d in M.TOOL_DECLARATIONS]
    check("dichiarato a Gemini", "allegati" in nomi_dichiarati)
    check("con la domanda obbligatoria", next(d for d in M.TOOL_DECLARATIONS if d["name"] == "allegati")
          ["parameters"]["required"] == ["domanda"])
    check("fra gli strumenti lunghi (un video, un PDF grosso)", "allegati" in M.VoidLive._TOOL_LUNGHI)
    check("fra quelli di sola lettura (si può riprovare)", "allegati" in E._SOLO_LETTURA)
    check("NON fra i puri: porta testo altrui, e da lì non si impara", "allegati" not in L.PURI)
    check("file_processor rimanda le domande ad allegati",
          "use `allegati`" in next(d for d in M.TOOL_DECLARATIONS if d["name"] == "file_processor")["description"])
    check("nel prompt c'è la strada", "allegati: every question about a file" in
          Path("core/prompt.txt").read_text(encoding="utf-8"))
finally:
    A.togli()
    import shutil
    shutil.rmtree(_PROVE, ignore_errors=True)

print(f"\n{ok} superati, {fail} falliti")
import sys  # noqa: E402

sys.exit(1 if fail else 0)
