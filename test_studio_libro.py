"""
test_studio_libro.py
---------------------
Lo studio dal libro senza libro e senza modello: le pagine sono byte finti,
le risposte del modello sono scritte qui, il file Word si scrive davvero in
una cartella temporanea.

Le consegne sono quelle vere del registro, compresa la trappola: sotto la
materia di italiano il professore scrive anche i compiti di latino.

Uso:
    python test_studio_libro.py
"""

from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import actions.lettore_libri as L
import actions.studio_libro as S
from core.console import assicura_utf8

assicura_utf8()

# Le copertine imparate vanno in una cartella usa e getta: senza questo i
# test scrivevano ritagli finti in .cache/copertine, e a una richiesta vera
# V.O.I.D. avrebbe provato a "riconoscerli" sulla libreria dell'utente.
L.copertine.CARTELLA = Path(tempfile.mkdtemp(prefix="void_test_copertine_"))

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


# ══════════════════════════════════════════════════════════════════════
print("--- 1. quali pagine ---")
casi = [
    ("Italiano: studiare da pag3 a pag5  ( vedi whatsapp)", [3, 4, 5]),
    ("Italiano: studiare da pag 9 a pag 12. La nascita della borghesia mercantile", [9, 10, 11, 12]),
    ("pagg. 180-185", [180, 181, 182, 183, 184, 185]),
    ("pag 180, 182 e 184", [180, 182, 184]),
    ("dalla pagina 40 alla 43", [40, 41, 42, 43]),
    ("leggere p. 7 e ripassare pp. 20/21", [7, 20, 21]),
    ("Ripetere il moto uniforme", []),
]
for testo, attese in casi:
    check(f"«{testo[:45]}»", S.pagine_da_studiare(testo) == attese, f"({S.pagine_da_studiare(testo)})")
check("un intervallo assurdo non diventa cento pagine", S.pagine_da_studiare("pag 1-900") == [])
check("latino sotto italiano: scartato", not S.della_materia("Latino: ripetere tutti i tempi", "italiano"))
check("italiano: tenuto", S.della_materia("Italiano: studiare da pag 9 a pag 12", "letteratura"))
check("senza etichetta: tenuto", S.della_materia("studiare da pag 9 a pag 12", "italiano"))
check("letteratura su myBSmart", L.app_per_materia("Letteratura italiana") is L.BSMART
      and L.app_per_materia("italiano") is L.BSMART)
check("matematica su laZ Ebook", L.app_per_materia("matematica") is L.LAZ)


# ══════════════════════════════════════════════════════════════════════
print("--- 2. prepara ---")
registro = ["Italiano: studiare da pag3 a pag5  ( vedi whatsapp)", "Latino: ripetere tutti i tempi ed i modi verbali",
            "Italiano: studiare da pag 9 a pag 12. La nascita della borghesia mercantile"]
S.consegne_dal_registro = lambda materia, giorno: list(registro)  # type: ignore[assignment]
p = S.prepara({"materia": "italiano"})
check("senza modello non comincia: chiede quale", isinstance(p, str) and "studiare le pagine" in p
      and "studio_libro" in p and "compiti_libro" not in p, f"({p})")
p = S.prepara({"materia": "italiano", "modello": "gemini"})
check("dal registro: le pagine di italiano, non il latino", isinstance(p, S.Preparato)
      and p.pagine == [3, 4, 5, 9, 10, 11, 12] and "Latino" not in p.consegna, f"({p})")
p = S.prepara({"materia": "italiano", "modello": "gemini", "pagine": "180-183", "domanda": "chi era Beatrice?"})
check("pagine dette a voce, anche solo numeri", isinstance(p, S.Preparato) and p.pagine == [180, 181, 182, 183]
      and p.domanda == "chi era Beatrice?" and p.consegna == "")
p = S.prepara({"materia": "italiano", "modello": "gemini", "pagine": "1-60"})
check("troppe pagine: chiede quali", isinstance(p, str) and "troppe" in p)
registro[:] = ["Latino: ripetere tutti i tempi"]
p = S.prepara({"materia": "italiano", "modello": "gemini"})
check("solo latino nel registro: nessuna pagina di italiano", isinstance(p, str) and "non ci sono pagine" in p, f"({p})")


# ══════════════════════════════════════════════════════════════════════
print("--- 2b. il libro lo sceglie libri.json, non il modello ---")
# Il guasto vero, del 2026-09-20: pagine 1132-1133 di matematica, e
# `studio_libro` apriva il Volume 1, che arriva a 740. Il modello
# rispondeva "il libro di matematica" e nella libreria di laZ ce ne sono
# due con quel nome.
p = S.prepara({"materia": "matematica", "modello": "gemini", "pagine": "1132-1133"})
check("pagine del Volume 2: apre il Volume 2", isinstance(p, S.Preparato)
      and p.libro is not None and p.libro.id == "matematica_blu_2",
      f"({getattr(p, 'libro', p)})")
# Pagine che stanno in tutti e due i volumi: non c'e' ambiguita' da
# sciogliere, perche' l'alias «matematica» in libri.json sta soltanto sul
# Volume 2 — quello dell'anno in corso — e la corrispondenza esatta viene
# prima della somiglianza. Il Volume 1 si chiede per nome.
p = S.prepara({"materia": "matematica", "modello": "gemini", "pagine": "100-101"})
check("pagine comuni ai due volumi: vale l'alias, cioè il Volume 2",
      isinstance(p, S.Preparato) and p.libro is not None and p.libro.id == "matematica_blu_2", f"({p})")
p = S.prepara({"materia": "matematica", "modello": "gemini", "pagine": "100-101", "libro": "matematica 1"})
check("e il Volume 1 si ottiene chiedendolo per nome",
      isinstance(p, S.Preparato) and p.libro is not None and p.libro.id == "matematica_blu_1", f"({p})")
p = S.prepara({"materia": "matematica", "modello": "gemini", "pagine": "1132-1133", "libro": "matematica 1"})
check("un volume chiesto che non ha quelle pagine: si ferma e lo dice",
      isinstance(p, str) and "non è in" in p and "740" in p, f"({p})")
# La materia che in libri.json non c'e' non deve spegnere studio_libro:
# oggi i libri elencati sono i quattro di laZ, e italiano sta su myBSmart.
registro[:] = ["Italiano: studiare da pag 9 a pag 12"]
p = S.prepara({"materia": "italiano", "modello": "gemini"})
check("materia senza libro in libri.json: va avanti come prima",
      isinstance(p, S.Preparato) and p.libro is None and p.pagine == [9, 10, 11, 12], f"({p})")

# E il libro scelto deve arrivare davvero al lettore, con gli avvisi.
visti: dict[str, Any] = {}
vero_lettore = L.Lettore


class LettoreSpia:
    def __init__(self, materia: str, motore: str = "gemini", **k: Any) -> None:
        visti.update(k)
        visti["materia"] = materia

    def pagina(self, n: Any) -> bytes:
        raise L.LettoreError("basta, e' una spia")


L.Lettore = LettoreSpia  # type: ignore[assignment]
try:
    prep = S.prepara({"materia": "matematica", "modello": "gemini", "pagine": "1132-1133"})
    assert isinstance(prep, S.Preparato)
    S.esegui(prep, avanzamento=lambda s: None)
finally:
    L.Lettore = vero_lettore  # type: ignore[assignment]
check("esegui passa il libro al lettore",
      visti.get("libro") is not None and getattr(visti.get("libro"), "id", "") == "matematica_blu_2",
      f"({visti.get('libro')})")
check("e gli passa anche dove dirlo", callable(visti.get("avvisa")))


# ══════════════════════════════════════════════════════════════════════
print("--- 2c. «riassunto delle pagine di matematica» va a studio_libro ---")
# Il guasto, provato a voce il 2026-09-21: chiesto «fammi riassunto delle
# pagine 1132-1133 di matematica», Gemini ha chiamato compiti_libro e ha
# risposto da solo «quelle pagine contengono solitamente esercizi» — senza
# guardare il libro. La colpa era della dichiarazione di studio_libro, che
# si presentava come il tool della «letteratura italiana» e rimandava a
# compiti_libro «per gli ESERCIZI»: per una materia come matematica la
# scelta era scritta li'.
import ast  # noqa: E402

_src = Path("main.py").read_text(encoding="utf-8")
_decl: Any = None
for _n in ast.parse(_src).body:
    if isinstance(_n, ast.Assign) and getattr(_n.targets[0], "id", "") == "TOOL_DECLARATIONS":
        _decl = ast.literal_eval(_n.value)
assert _decl is not None, "TOOL_DECLARATIONS non trovata in main.py"
_studio = [d for d in _decl if d["name"] == "studio_libro"][0]
_compiti = [d for d in _decl if d["name"] == "compiti_libro"][0]
check("studio_libro non è più solo di letteratura",
      "QUALUNQUE materia" in _studio["description"] and "matematica" in _studio["description"])
check("e la materia dichiarata non elenca solo italiano",
      "matematica" in _studio["parameters"]["properties"]["materia"]["description"])
check("dice che decide la richiesta, non la materia",
      "HA CHIESTO" in _studio["description"] and "riassunto" in _studio["description"])
check("e di non indovinare cosa c'è su una pagina non vista",
      "Non indovinare" in _studio["description"])
check("compiti_libro rimanda a studio_libro per i riassunti",
      "studio_libro" in _compiti["description"] and "RIASSUNTO" in _compiti["description"])
_prompt = Path("core/prompt.txt").read_text(encoding="utf-8")
check("e la regola sta anche in prompt.txt",
      "WHAT DECIDES between studio_libro and compiti_libro" in _prompt
      and "maths included" in _prompt)

# Provato a voce il 2026-09-21: mentre studio_libro leggeva davvero le
# pagine 1132-1133, V.O.I.D. ha raccontato che parlavano dell'area di una
# superficie curva con gli integrali definiti. Parlavano di sistemi di
# disequazioni — il file Word, scritto sessantasei secondi DOPO, lo dice.
# Se l'era inventato, e l'utente non aveva modo di accorgersene. Per
# compiti_libro il divieto c'era («Never invent a solution while it
# works»), per studio_libro no.
check("il modello non deve raccontare pagine che non ha ancora visto",
      "you have NOT seen those pages" in _prompt
      and "Anything you say about them before [STUDIO] is invented" in _prompt)
check("e il divieto sta anche nella dichiarazione del tool",
      "NON le hai viste" in _studio["description"])


# ══════════════════════════════════════════════════════════════════════
print("--- 3. gli appunti ---")
richieste: list[tuple[list[Any], str]] = []
in_volo = {"ora": 0, "massimo": 0}
blocco = threading.Lock()


def finto_chiedi(motore: str, parti: list[Any], schema: Any, forma: str, temperatura: float, veloce: bool,
                 alta_risoluzione: bool = False) -> dict[str, Any]:
    with blocco:
        richieste.append((parti, motore))
        in_volo["ora"] += 1
        in_volo["massimo"] = max(in_volo["massimo"], in_volo["ora"])
    time.sleep(0.2)
    with blocco:
        in_volo["ora"] -= 1
    immagini = [p for p in parti if isinstance(p, bytes)]
    lette = [p.decode().split()[-1] for p in immagini]
    sezioni = [{"titolo": f"Paragrafo {n}", "pagine": n, "riassunto": f"Riassunto della pagina {n}.",
                "concetti": [f"concetto {n}"]} for n in lette]
    return {"pagine_lette": lette, "titolo": "L'età comunale", "riassunto": "Il riassunto di tutto.",
            "sezioni": sezioni, "spiegazione": "Il quadro generale.\n\nPerché conta.",
            "approfondimenti": [{"argomento": "Il podestà", "paragrafi": ["Chi era.", "Perché nasce."]}],
            "parole": [{"parola": "podestà", "significato": "magistrato forestiero"}],
            "domande": [{"domanda": "Che cos'è il Comune?", "risposta": "Una città che si governa da sé."}]}


S.chiedi_json = finto_chiedi  # type: ignore[assignment]
immagini = {n: f"pagina {n}".encode() for n in (9, 10, 11, 12)}
ap = S.scrivi_appunti(immagini, "italiano", "claude_sonnet", "studiare da pag 9 a pag 12")
check("quattro pagine: tre richieste insieme", len(richieste) == 3 and in_volo["massimo"] == 3
      and bool(ap.domande) and bool(ap.spiegazione) and len(ap.sezioni) == 4,
      f"({len(richieste)} richieste, {in_volo['massimo']} insieme)")
testi_richieste = [r[0][-1] for r in richieste]
check("appunti, ripasso e spiegazioni: ognuna solo la sua parte",
      sorted(("'sezioni'" in x, "'domande'" in x, "'approfondimenti'" in x) for x in testi_richieste)
      == [(False, False, True), (False, True, False), (True, False, False)])
check("le immagini in ordine, ognuna col suo numero", [p for p in richieste[0][0] if isinstance(p, str)][:2]
      == ["Immagine 1: pagina 9.", "Immagine 2: pagina 10."])
check("il modello scelto arriva", all(r[1] == "claude_sonnet" for r in richieste))
check("regole sul copiare", all("non ricopiare il libro" in x for x in testi_richieste))
check("chiede spiegazioni dettagliate, con approfondimenti", all("DETTAGLIATO" in x for x in testi_richieste)
      and any("errore tipico" in x for x in testi_richieste))
check("gli approfondimenti arrivano negli appunti", ap.approfondimenti == [
    {"argomento": "Il podestà", "spiegazione": "Chi era.\n\nPerché nasce."}])

richieste.clear()
in_volo["massimo"] = 0
molte = {n: f"pagina {n}".encode() for n in range(100, 114)}
ap = S.scrivi_appunti(molte, "italiano", "gemini")
check("quattordici pagine: tre gruppi in parallelo, poi la sintesi", len(richieste) == 4
      and in_volo["massimo"] == 3 and len(ap.sezioni) == 14, f"({len(richieste)} richieste, {in_volo['massimo']} insieme)")
check("la sintesi riceve gli appunti, non le immagini", not any(isinstance(p, bytes) for p in richieste[-1][0])
      and "Riassunto della pagina 113" in richieste[-1][0][-1])
check("e anche la sintesi chiede gli approfondimenti", "'approfondimenti'" in richieste[-1][0][-1]
      and bool(ap.approfondimenti))


def pagina_sbagliata(motore: str, parti: list[Any], *a: Any, **k: Any) -> dict[str, Any]:
    return {"pagine_lette": ["9", "14"], "riassunto": "x", "sezioni": []}


S.chiedi_json = pagina_sbagliata  # type: ignore[assignment]
try:
    S.scrivi_appunti({9: b"a", 10: b"b"}, "italiano", "gemini")
    check("la fotografia mostra un'altra pagina: ci si ferma", False)
except S.StudioError as e:
    check("la fotografia mostra un'altra pagina: ci si ferma", "pagina 14, non 10" in str(e), f"({e})")
S.chiedi_json = finto_chiedi  # type: ignore[assignment]


# ══════════════════════════════════════════════════════════════════════
print("--- 4. dal libro al file ---")
cartella = Path(tempfile.mkdtemp(prefix="void_test_studio_"))
fotografate: list[int] = []


def fotografa(n: int) -> bytes | None:
    fotografate.append(n)
    return None if n == 12 else f"pagina {n}".encode()


percorso, ap = S.studia([9, 10, 11, 12], "italiano", "gemini", fotografa, consegna="studiare da pag 9 a pag 12",
                        domanda="cos'è il podestà?", cartella=cartella)
from docx import Document  # noqa: E402

testo = "\n".join(p.text for p in Document(str(percorso)).paragraphs)
check("il file c'è, col nome delle pagine", percorso.exists() and "pag 9-12" in percorso.name, f"({percorso.name})")
check("la pagina che non si vede è detta", ap.mancanti == [12] and "pagine 12: studiale dal libro" in testo)
check("le sezioni, le parole e le domande", "Paragrafo 9" in testo and "podestà: magistrato" in testo
      and "Che cos'è il Comune?" in testo)
check("la domanda dell'utente ha il suo titolo", "La tua domanda: cos'è il podestà?" in testo)
paragrafi = [x.text for x in Document(str(percorso)).paragraphs]
check("approfondimenti nel file, un paragrafo alla volta", "Approfondimenti" in paragrafi
      and "Il podestà" in paragrafi and "Chi era." in paragrafi and "Perché nasce." in paragrafi)
voce = S.testo_per_la_voce(ap, percorso)
check("per la voce: riassunto, risposta, pagine mancanti, file", "RIASSUNTO: Il riassunto di tutto." in voce
      and "RISPOSTA ALLA DOMANDA" in voce and "Pagine non lette: 12" in voce and percorso.name in voce
      and "APPROFONDIMENTO — Il podestà" in voce)
secondo, _ = S.studia([9], "italiano", "gemini", fotografa, cartella=cartella)
check("un secondo file non sovrascrive", secondo != percorso and percorso.exists())
try:
    S.studia([1, 2], "italiano", "gemini", lambda n: None, cartella=cartella)
    check("nessuna pagina visibile: errore chiaro", False)
except S.StudioError as e:
    check("nessuna pagina visibile: errore chiaro", "non riesco a vedere" in str(e))


# ══════════════════════════════════════════════════════════════════════
print("--- 5. dove clicca in myBSmart ---")
if sys.platform == "win32":
    import win32gui  # noqa: E402

    veri = (win32gui.ClientToScreen, win32gui.GetClientRect, win32gui.GetWindowRect, L._scala)
    # Le misure vere del 2026-09-16, finestra a schermo intero.
    win32gui.ClientToScreen = lambda h, p: (0 + p[0], 23 + p[1])  # type: ignore[assignment]
    win32gui.GetClientRect = lambda h: (0, 0, 2560, 1417)  # type: ignore[assignment]
    win32gui.GetWindowRect = lambda h: (-8, -8, 2568, 1448)  # type: ignore[assignment]
    L._scala = lambda h: 1.0  # type: ignore[assignment]
    try:
        campo = L.punto_sullo_schermo(1, L.BSMART.campo_pagina)
        check("il riquadro della pagina: in fondo a sinistra, dove l'ho cliccato", campo == (102, 1416), f"({campo})")
        freccia = L.punto_sullo_schermo(1, L.BSMART.torna_alla_libreria)
        check("la freccia della libreria: in alto a sinistra", freccia == (30, 54), f"({freccia})")
        check("laZ Ebook resta com'era", L.punto_sullo_schermo(1, L.LAZ.campo_pagina) == (497, 104))
    finally:
        win32gui.ClientToScreen, win32gui.GetClientRect, win32gui.GetWindowRect, L._scala = veri  # type: ignore[assignment]


# ══════════════════════════════════════════════════════════════════════
print("--- 6. dall'app aperta alla libreria ---")
# Il guasto vero del 2026-09-16: "ogni volta che void apre l'app non trova
# il libro e dice che devo ancora fare l'accesso". Prima si guardava una
# volta sola, e tutto cio' che non era libreria o lettore era "accesso".
check("stati detti a parole diverse", [L.normalizza_schermata(x) for x in
      ("Libreria", "la libreria dei libri", "LETTORE", "schermata di login", "Caricamento...", "boh")]
      == ["libreria", "libreria", "lettore", "accesso", "caricamento", "altro"])
check("chiudere un avviso: si", all(L.uscita_sicura(x) for x in ("Chiudi", "X", "OK", "Ho capito", "Indietro")))
check("ma mai uscire, eliminare o comprare", not any(L.uscita_sicura(x) for x in
      ("Esci", "Logout", "Elimina libro", "Acquista", "Aggiorna ora", "", None)))

if sys.platform == "win32":
    import win32gui  # noqa: E402
    from PIL import Image  # noqa: E402

    clic: list[tuple[int, int]] = []
    schermate: list[dict[str, Any]] = []
    FINTA = 777
    veri_l = {n: getattr(L, n) for n in ("avvia", "prepara_finestra", "_attendi_calma", "fotografa", "guarda",
                                         "_clic_schermo", "_pagine_ridotte", "finestre", "PAUSA_CARICAMENTO_S",
                                         "CARTELLA_DIAGNOSI", "punto_sullo_schermo")}
    vero_rect, vero_davanti = win32gui.GetWindowRect, win32gui.GetForegroundWindow
    L.avvia = lambda app=None: FINTA  # type: ignore[assignment]
    L.prepara_finestra = lambda h, app=None: None  # type: ignore[assignment]
    L._attendi_calma = lambda h, prima, massimo, app=None, pagine=False: True  # type: ignore[assignment]
    L.fotografa = lambda h, app=None: (Image.new("RGB", (1000, 500)), (0, 0))  # type: ignore[assignment]
    L._clic_schermo = lambda h, x, y, app=None: clic.append((x, y))  # type: ignore[assignment]
    L._pagine_ridotte = lambda h, app=None: None  # type: ignore[assignment]
    L.finestre = lambda app=None: [FINTA]  # type: ignore[assignment]
    L.punto_sullo_schermo = lambda h, punto: (30, 54)  # type: ignore[assignment]
    L.PAUSA_CARICAMENTO_S = 0.0
    L.CARTELLA_DIAGNOSI = Path(tempfile.mkdtemp(prefix="void_test_diagnosi_"))
    win32gui.GetWindowRect = lambda h: (0, 0, 1000, 500)  # type: ignore[assignment]
    win32gui.GetForegroundWindow = lambda: FINTA  # type: ignore[assignment]

    def in_fila(*stati: dict[str, Any]) -> None:
        schermate[:] = list(stati)
        clic.clear()
        L.guarda = lambda img, materia, motore="gemini", app=None: schermate.pop(0) if len(schermate) > 1 \
            else schermate[0]  # type: ignore[assignment]

    LIBRERIA = {"schermata": "libreria", "descrizione": "i libri", "centro": (0.5, 0.2), "titoli": ["Noi e la letteratura"]}
    try:
        in_fila({"schermata": "caricamento", "descrizione": "logo"}, LIBRERIA)
        L.Lettore("letteratura", "claude_sonnet")._apri_libro()
        check("app ancora in caricamento: aspetta, poi apre il libro", clic == [(500, 100)], f"({clic})")

        in_fila({"schermata": "lettore", "descrizione": "un libro aperto"}, LIBRERIA)
        L.Lettore("letteratura", "claude_sonnet")._apri_libro()
        check("un libro già aperto: torna alla libreria e apre quello giusto", clic == [(30, 54), (500, 100)],
              f"({clic})")

        in_fila({"schermata": "altro", "descrizione": "avviso novità", "centro_uscita": (0.9, 0.1),
                 "etichetta": "Chiudi"}, LIBRERIA)
        L.Lettore("letteratura", "claude_sonnet")._apri_libro()
        check("un avviso davanti: lo chiude e va avanti", clic == [(900, 50), (500, 100)], f"({clic})")

        in_fila({"schermata": "altro", "descrizione": "profilo utente", "centro_uscita": (0.9, 0.1),
                 "etichetta": "Esci"}, LIBRERIA)
        L.Lettore("letteratura", "claude_sonnet")._apri_libro()
        check("un pulsante Esci proposto: non lo clicca, riguarda", clic == [(500, 100)], f"({clic})")

        # L'app gia' aperta, su un altro libro: prima si passa dalla
        # libreria, poi si scrive la pagina.
        in_fila({"schermata": "lettore", "descrizione": "un altro libro"}, LIBRERIA)
        gia_aperta = L.Lettore("letteratura", "claude_sonnet")
        gia_aperta._scrivi_pagina = lambda h, n: True  # type: ignore[method-assign]
        png = gia_aperta.pagina(9)
        check("app già aperta: passa dalla libreria prima di cercare la pagina", clic == [(30, 54), (500, 100)]
              and png is not None, f"({clic})")
        clic.clear()
        gia_aperta.pagina(11)
        check("e per la pagina dopo non ci ritorna", clic == [], f"({clic})")

        in_fila({"schermata": "accesso", "descrizione": "email e password"})
        try:
            L.Lettore("letteratura", "claude_sonnet")._apri_libro()
            check("il modulo di accesso vero: lo dice", False)
        except L.LettoreError as e:
            check("il modulo di accesso vero: lo dice", "chiede di fare l'accesso" in str(e) and clic == [], f"({e})")

        in_fila({"schermata": "altro", "descrizione": "una pagina di impostazioni"})
        try:
            L.Lettore("letteratura", "claude_sonnet")._apri_libro()
            check("schermata mai vista: si arrende dicendo cosa vede", False)
        except L.LettoreError as e:
            check("schermata mai vista: si arrende dicendo cosa vede, e non parla di accesso",
                  "vedo: una pagina di impostazioni" in str(e) and "accesso" not in str(e), f"({e})")
            check("e lascia la fotografia per capire", len(list(L.CARTELLA_DIAGNOSI.glob("*.png"))) == 1
                  and len(list(L.CARTELLA_DIAGNOSI.glob("*.json"))) == 1)

        in_fila({"schermata": "libreria", "descrizione": "i libri", "centro": None, "titoli": ["Chimica più"]})
        try:
            L.Lettore("letteratura", "claude_sonnet")._apri_libro()
            check("libreria senza il libro della materia: lo dice", False)
        except L.LettoreError as e:
            check("libreria senza il libro della materia: lo dice", "non vedo un libro di letteratura" in str(e)
                  and "Chimica più" in str(e))
    finally:
        for nome, valore in veri_l.items():
            setattr(L, nome, valore)
        win32gui.GetWindowRect, win32gui.GetForegroundWindow = vero_rect, vero_davanti  # type: ignore[assignment]

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
