"""
test_compiti_libro.py
----------------------
Verifica i compiti dal libro senza libro e senza Gemini: le pagine sono
immagini finte, le risposte del modello sono scritte qui, il calcolo e' lo
strumento matematica vero e il file Word si scrive davvero, in una
cartella temporanea.

Le cose che si provano qui sono quelle che contano per chi ricopia: che
dalla consegna vera escano gli esercizi giusti, che il risultato venga
dal calcolo e non dal modello, che un esercizio non calcolabile finisca
nel file come "non verificato", e che un esercizio che non c'e' non
venga inventato.

Uso:
    python test_compiti_libro.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import actions.compiti_libro as C
from core.console import assicura_utf8

assicura_utf8()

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
print("--- 1. dalla consegna agli esercizi ---")


def rif(testo: str) -> list[tuple[str, list[str]]]:
    return [(r.pagina, r.numeri) for r in C.riferimenti(testo)]


casi = [
    # La consegna vera, dal registro: il rimando fra parentesi nomina di
    # nuovo la stessa pagina.
    ("Disequazioni di grado superiore al secondo: pag 1118 n 286, n 292( sostituzione t=x^2 "
     "vedi fondamentali pag 1118 b), n 302,303,304,323",
     [("1118", ["286", "292", "302", "303", "304", "323"])]),
    ("pag. 40 n. 1-4", [("40", ["1", "2", "3", "4"])]),
    ("pag 12 es. 3, 5; pag 14 esercizi da 20 a 22", [("12", ["3", "5"]), ("14", ["20", "21", "22"])]),
    ("p. 88 nn. 4/7 e 9", [("88", ["4", "7", "9"])]),
    ("pag 1118 n 286-288 e pag 1119 n 301", [("1118", ["286", "287", "288"]), ("1119", ["301"])]),
    ("pag 30 n 12a, 12b", [("30", ["12a", "12b"])]),
    ("Italiano: studiare da pag3 a pag5 ( vedi appunti)", [("3", []), ("5", [])]),
    ("Ripetere moto uniforme e moto uniformemente accelerato", []),
]
for testo, atteso in casi:
    check(f"«{testo[:48]}»", rif(testo) == atteso, f"({rif(testo)})")
check("un intervallo assurdo non diventa mille esercizi", rif("pag 3 n 1-900") == [("3", [])])


# ══════════════════════════════════════════════════════════════════════
print("--- 2. la notazione del quaderno ---")
check("potenze e disuguaglianze", C.leggibile("x^4 - 5x^2 + 4 <= 0") == "x⁴ - 5x² + 4 ≤ 0")
check("esponenti negativi e fra parentesi", C.leggibile("x^(-2) + 2^(10)") == "x⁻² + 2¹⁰")
check("radici", C.leggibile("sqrt(x+1) >= 2") == "√(x+1) ≥ 2")
check("fra disuguaglianze 'oppure', non ∪",
      C.risultato_leggibile("x < -2 ∪ -1 < x < 1 ∪ x > 2") == "x < -2  oppure  -1 < x < 1  oppure  x > 2")
check("fra intervalli ∪ resta", C.risultato_leggibile("(-∞, -2) ∪ (2, +∞)") == "(-∞, -2) ∪ (2, +∞)")


# ══════════════════════════════════════════════════════════════════════
print("--- 3. il lavoro intero, con un Gemini finto ---")

# Cosa "c'e' scritto" sulle pagine finte: il modello finto lo trascrive.
PAGINE_TESTO = {
    b"pagina 1118": {"286": ("x^4-5x^2+4>0", "Risolvi le seguenti disequazioni.",
                             "x < -2 ∨ -1 < x < 1 ∨ x > 2"),
                     "302": ("Un rettangolo ha il perimetro di 20 cm: trova i lati se l'area e' 24", "")},
    # Qui il "libro" riporta una soluzione diversa dal calcolo: e' il caso
    # di un testo letto male, e il file lo deve gridare.
    b"pagina 1119": {"323": ("(x^2-9)/(x-1)>=0", "", "x ≥ 3")},
}
chiamate: list[str] = []
# Il risultato che il modello "vorrebbe" scrivere: sbagliato apposta. Se
# nel file finisce questo, il calcolo non e' stato ascoltato.
RISULTATO_DEL_MODELLO = "x > 7"


def conti_per(testo: str) -> list[dict[str, str]]:
    if "x^4-5x^2+4>0" in testo:
        return [{"azione": "disequazione", "espressione": "x^4-5x^2+4>0"}]
    if "(x^2-9)/(x-1)>=0" in testo:
        return [{"azione": "disequazione", "espressione": "(x^2-9)/(x-1)>=0"}]
    return []


def finto_genera(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    if isinstance(contenuto, list):
        chiamate.append("lettura")
        immagini = [c.inline_data.data for c in contenuto if hasattr(c, "inline_data")]
        istruzioni = contenuto[-1]
        chiesti = istruzioni.split("con questi numeri: ")[1].split(".")[0].split(", ")
        esercizi = []
        for indice, immagine in enumerate(immagini, 1):
            pagina = PAGINE_TESTO.get(immagine, {})
            esercizi += [{"numero": n, "testo": pagina[n][0], "consegna_gruppo": pagina[n][1], "completo": True,
                          "risultato_libro": pagina[n][2] if len(pagina[n]) > 2 else "",
                          "immagine": indice, "conti": conti_per(pagina[n][0])}
                         for n in chiesti if n in pagina]
        visti = {e["numero"] for e in esercizi}
        return json.dumps({"pagina_visibile": None, "esercizi": esercizi,
                           "non_trovati": [n for n in chiesti if n not in visti]})
    if "Decidi quali conti" in contenuto:
        chiamate.append("piano")
        # Solo la riga del testo: gli esempi delle istruzioni contengono
        # anche loro "x^4-5x^2+4>0".
        testo = [r for r in contenuto.splitlines() if r.startswith("Testo: ")][0]
        return json.dumps({"conti": conti_per(testo)})
    chiamate.append("soluzione")
    ultimo_prompt.append(contenuto)
    scritti = []
    for blocco in contenuto.split("=== Esercizio ")[1:]:
        numero = blocco.split(" ===")[0]
        if "Risultati ESATTI" in blocco:
            # Il modello qui DISUBBIDISCE e scrive un risultato suo,
            # sbagliato: nel file deve finire comunque quello del calcolo.
            scritti.append({"numero": numero, "svolgimento": ["Porto tutto a primo membro", "Studio il segno"],
                            "risultato": "x > 1000"})
        else:
            scritti.append({"numero": numero, "svolgimento": ["Imposto il problema"],
                            "risultato": RISULTATO_DEL_MODELLO})
    return json.dumps({"esercizi": scritti})


ultimo_prompt: list[str] = []
C.genera = finto_genera  # type: ignore[assignment]

# Le pagine sono etichette, non numeri: "1118", e per Biologia "B24".
pagine = {"1118": b"pagina 1118", "1119": b"pagina 1119"}
fotografate: list[str] = []


def fotografa(n: str) -> bytes | None:
    fotografate.append(n)
    return pagine.get(n)


cartella = Path(tempfile.mkdtemp(prefix="void_test_compiti_"))
consegna = "pag 1118 n 286, n 302 (metodo grafico), 323, 999"
percorso, riassunto = C.svolgi(consegna, "matematica", None, fotografa, cartella=cartella)

check("il file c'e', nella cartella scelta", percorso.exists() and percorso.parent == cartella, f"({percorso.name})")
check("la pagina accanto insieme, quella dopo la coppia solo per chi manca", fotografate == ["1118", "1119", "1120"],
      f"({fotografate})")
# La velocita' e' contare le richieste: due pagine affiancate si leggono in
# una, i conti arrivano con la lettura, gli svolgimenti vanno a gruppi (i
# verificati 286 e 323 insieme, il problema a parole da solo).
check("una lettura sola per le due pagine affiancate", chiamate.count("lettura") == 1, f"({chiamate})")
check("i conti arrivano con la lettura: nessun piano a parte", chiamate.count("piano") == 0, f"({chiamate})")
check("svolgimenti a gruppi: 2 richieste per 3 esercizi", chiamate.count("soluzione") == 2, f"({chiamate})")
check("riassunto: 3 su 4, 2 verificati e 1 da ricontrollare",
      "3 esercizi su 4" in riassunto and "2 con il risultato verificato" in riassunto
      and "1 da ricontrollare" in riassunto, f"({riassunto})")
check("l'esercizio che non c'e' lo dice, non lo inventa", "999: Non l'ho trovato" in riassunto)
check("le indicazioni del docente arrivano a chi scrive la soluzione",
      any("metodo grafico" in p for p in ultimo_prompt))

from docx import Document  # noqa: E402

testo_doc = "\n".join(p.text for p in Document(str(percorso)).paragraphs)
check("il testo dell'esercizio in notazione da quaderno", "x⁴-5x²+4>0" in testo_doc)
check("con la consegna del gruppo", "Risolvi le seguenti disequazioni." in testo_doc)
check("il risultato e' quello del calcolo, anche se il modello scrive altro",
      "Risultato: x < -2  oppure  -1 < x < 1  oppure  x > 2" in testo_doc and "x > 1000" not in testo_doc)
check("la fratta alla pagina dopo, con l'estremo escluso", "Risultato: -3 ≤ x < 1  oppure  x ≥ 3" in testo_doc)
check("verificati segnati come tali", testo_doc.count("✓ Risultato calcolato e verificato") == 2)
check("il problema a parole: non verificato, e detto", "⚠ Non verificato" in testo_doc
      and f"Risultato: {RISULTATO_DEL_MODELLO}" in testo_doc)
check("l'esercizio mancante nel file", "Esercizio 999" in testo_doc and "Non l'ho trovato" in testo_doc)

# Un secondo file lo stesso giorno non cancella il primo.
secondo, _ = C.svolgi("pag 1118 n 286", "matematica", None, fotografa, cartella=cartella)
check("un secondo file non sovrascrive il primo", secondo != percorso and percorso.exists(), f"({secondo.name})")


# ══════════════════════════════════════════════════════════════════════
check("la soluzione del libro che coincide: detta", "✓ Coincide anche con la soluzione stampata sul libro" in testo_doc)
check("quella che non coincide: avviso", "ATTENZIONE: il libro riporta x ≥ 3" in testo_doc)
check("e anche nel riassunto", "1 coincidono anche con la soluzione del libro" in riassunto
      and "per 323 il libro riporta un'altra soluzione" in riassunto, f"({riassunto})")


print("--- 3b. la pagina sbagliata ---")


def pagina_sbagliata(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    return json.dumps({"pagina_visibile": "1120", "esercizi": [
        {"numero": "286", "testo": "x>0", "completo": True}], "non_trovati": []})


C.genera = pagina_sbagliata  # type: ignore[assignment]
try:
    C.leggi_esercizi(b"png", "1118", ["286"])
    check("il numero stampato è un altro: ci si ferma", False)
except C.CompitiError as e:
    check("il numero stampato è un altro: ci si ferma", "pagina 1120, non 1118" in str(e), f"({e})")


def pagina_senza_numero(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    return json.dumps({"pagina_visibile": None, "esercizi": [
        {"numero": "286", "testo": "x>0", "completo": True}], "non_trovati": []})


C.genera = pagina_senza_numero  # type: ignore[assignment]
check("numero di pagina non leggibile: si va avanti", "286" in C.leggi_esercizi(b"png", "1118", ["286"]))


def accanto_sbagliata(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    return json.dumps({"pagina_visibile": "1118", "pagina_visibile_2": "1121", "esercizi": [], "non_trovati": []})


C.genera = accanto_sbagliata  # type: ignore[assignment]
try:
    C.leggi_esercizi(b"png", "1118", ["286"], accanto=("1119", b"png2"))
    check("anche la pagina accanto si controlla", False)
except C.CompitiError as e:
    check("anche la pagina accanto si controlla", "pagina 1121, non 1119" in str(e), f"({e})")
C.genera = finto_genera  # type: ignore[assignment]


print("--- 3c. le pagine affiancate del lettore ---")
import actions.lettore_libri as L  # noqa: E402

# Le copertine imparate vanno in una cartella usa e getta: senza questo i
# test scrivevano ritagli finti in .cache/copertine, e a una richiesta vera
# V.O.I.D. avrebbe provato a "riconoscerli" sulla libreria dell'utente.
L.copertine.CARTELLA = Path(tempfile.mkdtemp(prefix="void_test_copertine_"))
from PIL import Image  # noqa: E402

schermo = Image.new("RGB", (2560, 1440), "white")
# Le pagine sono etichette: "1118", e nei libri a sezioni "B24".
for chiesta, attese in (("1118", ("1118", "1119")), ("1119", ("1118", "1119")), ("1", ("0", "1")),
                        ("B25", ("B24", "B25")), ("B24", ("B24", "B25"))):
    fuori = L.pagine_affiancate(schermo, chiesta)
    check(f"chiesta {chiesta}: sinistra {attese[0]}, destra {attese[1]}", sorted(fuori) == sorted(attese),
          f"({sorted(fuori)})")
sinistra = Image.open(__import__("io").BytesIO(L.pagine_affiancate(schermo, "1118")["1118"]))
check("senza il menu laterale e la barra in alto, con un filo oltre la metà",
      sinistra.size == ((2560 - L.MARGINE_SINISTRO) // 2 + 20, 1440 - L.MARGINE_ALTO), f"({sinistra.size})")
check("a scala 150% i margini si allargano",
      Image.open(__import__("io").BytesIO(L.pagine_affiancate(schermo, "1118", 1.5)["1119"])).size[1]
      == 1440 - int(L.MARGINE_ALTO * 1.5))


print("--- 3c-ter. il lettore aspetta la pagina, non l'orologio ---")
import numpy as np  # noqa: E402

VECCHIA = np.zeros((40, 60, 3), dtype=np.int16)
NUOVA = np.full((40, 60, 3), 200, dtype=np.int16)
vero_ridotte = L._pagine_ridotte


def schermo_che(sequenza: list[Any]) -> None:
    """Lo schermo mostra in fila le immagini date, poi resta sull'ultima."""
    coda = list(sequenza)
    L._pagine_ridotte = lambda h, app=None: coda.pop(0) if len(coda) > 1 else coda[0]  # type: ignore[assignment]


schermo_che([VECCHIA, VECCHIA, NUOVA])
inizio = time.monotonic()
cambiata = L._attendi_calma(1, VECCHIA, L.ATTESA_PAGINA_S)
durata = time.monotonic() - inizio
check("pagina pronta subito: si va avanti dopo la calma, non dopo il tetto",
      cambiata and durata < L.CALMA_S + 1.0, f"({durata:.2f}s, tetto {L.ATTESA_PAGINA_S}s)")
schermo_che([VECCHIA])
inizio = time.monotonic()
cambiata = L._attendi_calma(1, VECCHIA, 1.0)
check("pagina che non cambia: si dice, dopo il tetto", not cambiata and 0.9 < time.monotonic() - inizio < 1.6)
# Un'animazione di caricamento: cambia a ogni sguardo per un po'.
animazione = [np.full((40, 60, 3), 40 + 20 * i, dtype=np.int16) for i in range(8)]
schermo_che([VECCHIA, *animazione, NUOVA])
inizio = time.monotonic()
L._attendi_calma(1, VECCHIA, L.ATTESA_PAGINA_S)
check("finché lo schermo si muove si aspetta", time.monotonic() - inizio > 8 * L.PASSO_S + L.CALMA_S - 0.1,
      f"({time.monotonic() - inizio:.2f}s)")
# Il guasto vero: aprendo il libro, uno schermo bianco fermo per un secondo
# sembrava la pagina pronta. Con pagine=True si aspettano le pagine vere.
rng = np.random.default_rng(1)
TESTO_A = rng.integers(0, 255, (40, 60, 3)).astype(np.int16)
TESTO_B = rng.integers(0, 255, (40, 60, 3)).astype(np.int16)
BIANCO = np.full((40, 60, 3), 255, dtype=np.int16)
check("uno schermo tutto bianco è vuoto, delle pagine no", L.vuota(BIANCO) and not L.vuota(TESTO_A))
schermo_che([TESTO_A, *([BIANCO] * 12), TESTO_B])
inizio = time.monotonic()
L._attendi_calma(1, TESTO_A, L.ATTESA_PAGINA_S)
check("senza pagine=True il bianco fermo sembra pronto", time.monotonic() - inizio < 1.5)
schermo_che([TESTO_A, *([BIANCO] * 12), TESTO_B])
inizio = time.monotonic()
pronta = L._attendi_calma(1, TESTO_A, L.ATTESA_PAGINA_S, pagine=True)
check("con pagine=True si aspetta che il libro compaia", pronta and time.monotonic() - inizio > 12 * L.PASSO_S,
      f"({time.monotonic() - inizio:.2f}s)")
schermo_che([TESTO_A, BIANCO])
check("e se resta bianco, non è cambiata", not L._attendi_calma(1, TESTO_A, 1.0, pagine=True))
L._pagine_ridotte = vero_ridotte  # type: ignore[assignment]


print("--- 3c-bis. mai clic o tasti in un'altra finestra ---")
# Il guasto vero: laZ Ebook stava dietro un gioco a schermo intero, e i
# clic per "portarla davanti" e per tornare alla libreria sono finiti nel
# gioco. Qui la finestra, il mouse e la tastiera sono finti.
if sys.platform == "win32":
    import pyautogui  # noqa: E402
    import win32gui  # noqa: E402

    LAZ, LAZ2, GIOCO = 111, 112, 222
    clic_fatti: list[tuple[int, int]] = []
    tasti: list[str] = []
    stato_finto = {"davanti": GIOCO, "sotto": GIOCO}
    veri = (win32gui.GetForegroundWindow, win32gui.GetWindowRect, L.finestra_sotto, L._scala,
            pyautogui.click, pyautogui.typewrite, pyautogui.press, L._porta_davanti, L._processo)
    # Chi sta davanti: il gioco non e' laZ Ebook, la seconda finestra di laZ si'.
    L._processo = lambda h: "laz_ebook.exe" if h in (LAZ, LAZ2) else "gioco.exe"  # type: ignore[assignment]
    win32gui.GetForegroundWindow = lambda: stato_finto["davanti"]  # type: ignore[assignment]
    win32gui.GetWindowRect = lambda h: (0, 0, 2560, 1440)  # type: ignore[assignment]
    L.finestra_sotto = lambda x, y: stato_finto["sotto"]  # type: ignore[assignment]
    L._scala = lambda h: 1.0  # type: ignore[assignment]
    pyautogui.click = lambda x, y: clic_fatti.append((x, y))  # type: ignore[assignment]
    pyautogui.typewrite = lambda t, interval=0.0: tasti.append(t)  # type: ignore[assignment]
    pyautogui.press = lambda t: tasti.append(t)  # type: ignore[assignment]
    L._porta_davanti = lambda h, app=None: None  # type: ignore[assignment]   # Windows che rifiuta
    try:
        try:
            L._clic(LAZ, *L.CAMPO_PAGINA)
            check("coperta da un'altra finestra: nessun clic", False)
        except L.LettoreError:
            check("coperta da un'altra finestra: nessun clic", clic_fatti == [])
        try:
            L.fotografa(LAZ)
            check("e nessuna fotografia dell'altra finestra", False)
        except L.LettoreError:
            check("e nessuna fotografia dell'altra finestra", True)
        stato_finto["davanti"] = LAZ    # in primo piano, ma un'altra finestra sopra quel punto
        try:
            L._clic(LAZ, *L.CAMPO_PAGINA)
            check("davanti ma coperta in quel punto: nessun clic", False)
        except L.LettoreError:
            check("davanti ma coperta in quel punto: nessun clic", clic_fatti == [])
        stato_finto["sotto"] = LAZ
        L._clic(LAZ, *L.CAMPO_PAGINA)
        check("libera: il clic parte, nel punto giusto", clic_fatti == [L.CAMPO_PAGINA], f"({clic_fatti})")
        vero_clic = pyautogui.click

        def mouse_in_angolo(x: int, y: int) -> None:
            raise pyautogui.FailSafeException("angolo")

        pyautogui.click = mouse_in_angolo  # type: ignore[assignment]
        try:
            L._clic(LAZ, *L.CAMPO_PAGINA)
            check("mouse nell'angolo: si ferma con una frase", False)
        except L.LettoreError as e:
            check("mouse nell'angolo: si ferma con una frase", "angolo dello schermo" in str(e), f"({e})")
        pyautogui.click = vero_clic  # type: ignore[assignment]
        stato_finto["davanti"] = LAZ2      # il libro aperto in un'altra finestra dell'app
        check("un'altra finestra di laZ Ebook davanti: va bene, e' sempre lei", L.nostra(LAZ))
        stato_finto["sotto"] = LAZ2
        L._clic(LAZ, *L.CAMPO_PAGINA)
        check("e il clic parte", len(clic_fatti) == 2)
        stato_finto["davanti"] = stato_finto["sotto"] = GIOCO
        check("il gioco davanti invece no", not L.nostra(LAZ))
        import win32con  # noqa: E402
        vero_posto = win32gui.GetWindowPlacement
        win32gui.GetWindowPlacement = lambda h: (0, win32con.SW_SHOWMAXIMIZED, 0, 0, 0)  # type: ignore[assignment]
        try:
            L.prepara_finestra(LAZ)
            check("se Windows non la porta davanti: si ferma", False)
        except L.LettoreError as e:
            check("se Windows non la porta davanti: si ferma, e dice perché, e dice chi c'è",
                  "gioco.exe" in str(e) and "schermo intero" in str(e)
                  and len(clic_fatti) == 2 and tasti == [])
        finally:
            win32gui.GetWindowPlacement = vero_posto  # type: ignore[assignment]
    finally:
        (win32gui.GetForegroundWindow, win32gui.GetWindowRect, L.finestra_sotto, L._scala,  # type: ignore[assignment]
         pyautogui.click, pyautogui.typewrite, pyautogui.press, L._porta_davanti, L._processo) = veri


print("--- 3d. prepara: dal registro alla consegna ---")
registro: dict[str, list[str]] = {"matematica": [
    "Disequazioni di grado superiore al secondo: pag 1118 n 286, n 292( sostituzione t=x^2 "
    "vedi fondamentali pag 1118 b), n 302,303,304,323"],
    "fisica": ["Ripetere moto uniforme e moto uniformemente accelerato"]}
vero_registro = C.consegne_dal_registro
C.consegne_dal_registro = lambda materia, giorno: registro.get(materia, [])  # type: ignore[assignment]
p = C.prepara({"materia": "matematica", "giorno": "2026-09-18"})
check("senza modello non comincia: chiede quale", isinstance(p, str) and "NON HO ANCORA COMINCIATO" in p
      and "Gemini" in p and "Claude Sonnet" in p and "Claude Opus" in p, f"({p})")
p = C.prepara({"materia": "matematica", "giorno": "2026-09-18", "modello": "gemini"})
check("la consegna vera diventa 6 esercizi", isinstance(p, C.Preparato) and p.esercizi == 6, f"({p})")
p = C.prepara({"materia": "fisica", "modello": "gemini"})
check("compiti senza esercizi: lo dice, con il testo", isinstance(p, str) and "Ripetere moto" in p)
p = C.prepara({"materia": "storia", "modello": "gemini"})
check("nessun compito: lo dice", isinstance(p, str) and "non ci sono compiti di storia" in p)
p = C.prepara({"materia": "matematica", "consegna": "pag 40 n 1-3", "modello": "gemini"})
check("consegna dettata: il registro non serve", isinstance(p, C.Preparato) and p.esercizi == 3)
for detto, atteso in (("claude", "claude_sonnet"), ("Claude Opus", "claude_opus"), ("sonnet", "claude_sonnet"),
                      ("Gemini", "gemini"), ("", None), ("boh", None)):
    check(f"modello detto «{detto}» → {atteso}", C.motore_detto(detto) == atteso)
import actions.claude_code as CC  # noqa: E402

vero_installato = CC.installato
CC.installato = lambda: False  # type: ignore[assignment]
p = C.prepara({"materia": "matematica", "consegna": "pag 40 n 1-3", "modello": "claude_sonnet"})
check("Claude scelto ma non installato: lo dice, e come si installa", isinstance(p, str)
      and "non è installato" in p and "install.ps1" in p, f"({p})")
CC.installato = lambda: True  # type: ignore[assignment]
p = C.prepara({"materia": "matematica", "consegna": "pag 40 n 1-3", "modello": "claude_opus"})
check("Claude installato: si parte con quello scelto", isinstance(p, C.Preparato) and p.motore == "claude_opus")
CC.installato = vero_installato  # type: ignore[assignment]
check("senza materia: la chiede", C.prepara({}) == "Di quale materia sono i compiti?")
C._in_corso.acquire()
check("un compito alla volta", "Sto già facendo" in str(C.prepara({"materia": "matematica"})))
C._in_corso.release()
import actions.riassunto as R  # noqa: E402

R._FINITI_OGGI.update({m: time.monotonic() + 600 for m in R.MODELLI})
p = C.prepara({"materia": "matematica", "consegna": "pag 40 n 1-3", "modello": "gemini"})
check("quota del giorno gia' finita: lo dice subito, senza sfogliare il libro",
      isinstance(p, str) and "quota gratuita di Gemini per oggi" in p and "torna" in p, f"({p})")
R._FINITI_OGGI.clear()
C.consegne_dal_registro = vero_registro  # type: ignore[assignment]


print("--- 3e. Gemini pieno a metà lavoro ---")
# Il guasto vero: al quinto esercizio su sei tutti i modelli pieni, e
# l'errore buttava via anche i cinque gia' risolti. Nessun file.
C.PAUSA_PRIMA_DEI_RIMANDATI_S = 0.0
C.ATTESE_MODELLI_OCCUPATI_S = ()
C.ESERCIZI_PER_RICHIESTA = 1     # ognuno nella sua richiesta: il pieno ne colpisce uno solo
pieni = {"323": 99}          # quante volte ancora il 323 trova Gemini pieno


def genera_a_tratti(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    if not isinstance(contenuto, list) and "(x^2-9)/(x-1)>=0" in contenuto and pieni["323"] > 0:
        pieni["323"] -= 1
        raise C.ModelliOccupati("I modelli di Gemini sono tutti occupati")
    return finto_genera(contenuto, config, controllo)


C.genera = genera_a_tratti  # type: ignore[assignment]
percorso_pieno, riassunto_pieno = C.svolgi("pag 1118 n 286, 323", "matematica", None, fotografa, cartella=cartella)
testo_pieno = "\n".join(p.text for p in Document(str(percorso_pieno)).paragraphs)
check("il file si scrive lo stesso", percorso_pieno.exists())
check("con l'esercizio riuscito", "Risultato: x < -2  oppure  -1 < x < 1  oppure  x > 2" in testo_pieno)
check("e quello rimasto indietro detto chiaro", "rilancia i compiti più tardi" in testo_pieno
      and "323: Gemini era troppo occupato" in riassunto_pieno, f"({riassunto_pieno})")

pieni["323"] = 1             # pieno una volta sola: al secondo giro passa
percorso_ripreso, riassunto_ripreso = C.svolgi("pag 1118 n 286, 323", "matematica", None, fotografa,
                                               cartella=cartella)
check("se al secondo giro Gemini risponde, l'esercizio si fa", "2 esercizi su 2" in riassunto_ripreso,
      f"({riassunto_ripreso})")


print("--- 3f. la quota del giorno finita: nessuna attesa ---")
# Il guasto vero: con la quota di oggi finita su tutti i modelli, i compiti
# aspettavano 20, 30, 45, 60 secondi a richiesta per sentirsi dire di nuovo
# di no. Dieci minuti, e nessun esercizio in piu'.
C.ATTESE_MODELLI_OCCUPATI_S = (30.0, 30.0)
C.PAUSA_PRIMA_DEI_RIMANDATI_S = 30.0


def quota_finita(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    if not isinstance(contenuto, list) and "(x^2-9)/(x-1)>=0" in contenuto:
        raise C.QuotaFinita("Ho finito la quota gratuita di Gemini per oggi")
    return finto_genera(contenuto, config, controllo)


C.genera = quota_finita  # type: ignore[assignment]
inizio = time.monotonic()
_, riassunto_quota = C.svolgi("pag 1118 n 286, 323", "matematica", None, fotografa, cartella=cartella)
check("si ferma subito invece di aspettare", time.monotonic() - inizio < 5.0, f"({time.monotonic() - inizio:.1f}s)")
check("il file dice cosa manca e perché", "323: Gemini ha finito la quota gratuita di oggi" in riassunto_quota
      and "1 esercizi su 2" in riassunto_quota, f"({riassunto_quota})")
C.ATTESE_MODELLI_OCCUPATI_S = ()
C.PAUSA_PRIMA_DEI_RIMANDATI_S = 0.0


print("--- 3g. gli svolgimenti partono insieme ---")
C.ESERCIZI_PER_RICHIESTA = 1
C.LAVORI_IN_PARALLELO = 3
in_volo = {"ora": 0, "massimo": 0, "primo": 0.0, "ultimo": 0.0}
blocco_volo = threading.Lock()


def genera_lento(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    if isinstance(contenuto, list) or "Decidi quali conti" in contenuto:
        return finto_genera(contenuto, config, controllo)
    with blocco_volo:
        in_volo["ora"] += 1
        in_volo["massimo"] = max(in_volo["massimo"], in_volo["ora"])
        in_volo["primo"] = in_volo["primo"] or time.monotonic()
    time.sleep(0.4)
    with blocco_volo:
        in_volo["ora"] -= 1
        in_volo["ultimo"] = time.monotonic()
    return finto_genera(contenuto, config, controllo)


C.genera = genera_lento  # type: ignore[assignment]
_, riassunto_insieme = C.svolgi("pag 1118 n 286, 302, 323", "matematica", None, fotografa, cartella=cartella)
durata = in_volo["ultimo"] - in_volo["primo"]      # solo gli svolgimenti: i conti veri hanno i loro tempi
check("tre richieste da 0,4 s in parallelo, non in fila", in_volo["massimo"] == 3 and durata < 1.0,
      f"(insieme {in_volo['massimo']}, {durata:.2f}s)")
check("e il lavoro e' tutto", "3 esercizi su 3" in riassunto_insieme, f"({riassunto_insieme})")
C.ESERCIZI_PER_RICHIESTA = 3
C.genera = finto_genera  # type: ignore[assignment]


print("--- 3h. con Claude al posto di Gemini ---")
# Claude Code non ha lo schema JSON: riceve la forma della risposta in fondo
# al messaggio, e le immagini come byte nel messaggio stesso.
richieste_claude: list[tuple[list[Any], str]] = []


def finto_claude(parti: list[Any], modello: str = "sonnet", timeout: float = 0) -> str:
    richieste_claude.append((parti, modello))
    immagini = [p for p in parti if isinstance(p, bytes)]
    testo = parti[-1]
    if immagini:
        # Si traduce nella forma che il Gemini finto sa gia' leggere.
        from google.genai import types as gt
        risposta = finto_genera([*(gt.Part.from_bytes(data=i, mime_type="image/png") for i in immagini),
                                 testo.split("\n\nRispondi SOLO")[0]])
    else:
        risposta = finto_genera(testo)
    return "```json\n" + risposta + "\n```"          # con il blocco di codice, come a volte fa


vero_chiedi = CC.chiedi
CC.chiedi = finto_claude  # type: ignore[assignment]
C.genera = lambda *a, **k: (_ for _ in ()).throw(AssertionError("Gemini non va usato"))  # type: ignore[assignment]
fotografate.clear()
chiamate.clear()
percorso_c, riassunto_c = C.svolgi("pag 1118 n 286, 302 (metodo grafico), 323", "matematica", None, fotografa,
                                   cartella=cartella, motore="claude_opus")
testo_c = "\n".join(p.text for p in Document(str(percorso_c)).paragraphs)
check("con Claude: tutto il lavoro, e nessuna richiesta a Gemini", "3 esercizi su 3" in riassunto_c,
      f"({riassunto_c})")
check("il modello scelto arriva a Claude Code", bool(richieste_claude) and all(m == "opus" for _, m in richieste_claude))
check("le due pagine come immagini nel messaggio", sum(isinstance(p, bytes) for p in richieste_claude[0][0]) == 2)
check("e la forma della risposta scritta in fondo", "Rispondi SOLO con un oggetto JSON" in richieste_claude[0][0][-1])
check("anche con Claude il risultato e' quello del calcolo",
      "Risultato: x < -2  oppure  -1 < x < 1  oppure  x > 2" in testo_c and "x > 1000" not in testo_c)


def claude_al_limite(parti: list[Any], modello: str = "sonnet", timeout: float = 0) -> str:
    if not any(isinstance(p, bytes) for p in parti):
        raise CC.LimiteClaude("hai raggiunto il limite di utilizzo di Claude Pro")
    return finto_claude(parti, modello)


CC.chiedi = claude_al_limite  # type: ignore[assignment]
C.ATTESE_MODELLI_OCCUPATI_S = (30.0,)
inizio = time.monotonic()
_, riassunto_limite = C.svolgi("pag 1118 n 286", "matematica", None, fotografa, cartella=cartella,
                               motore="claude_sonnet")
check("limite del Pro: nessuna attesa, e detto con l'alternativa", time.monotonic() - inizio < 5.0
      and "limite di utilizzo di Claude Pro" in riassunto_limite and "con Gemini" in riassunto_limite,
      f"({riassunto_limite})")
C.ATTESE_MODELLI_OCCUPATI_S = ()
CC.chiedi = vero_chiedi  # type: ignore[assignment]
C.genera = finto_genera  # type: ignore[assignment]

check("a capo veri dentro un testo: si legge lo stesso", CC.json_da('{"a": "uno\ndue"}') == {"a": "uno\ndue"})
risposte_rotte = ['{"a": ["x"]', '{"a": 1}']


def claude_che_sbaglia(parti: list[Any], modello: str = "sonnet", timeout: float = 0) -> str:
    return risposte_rotte.pop(0)


vero_chiedi_2 = CC.chiedi
CC.chiedi = claude_che_sbaglia  # type: ignore[assignment]
check("JSON rotto una volta: si richiede, e va", C.chiedi_json("claude_sonnet", ["x"], lambda gt: None, "{}", 0.0, True)
      == {"a": 1} and risposte_rotte == [])
CC.chiedi = vero_chiedi_2  # type: ignore[assignment]
check("json dentro un blocco di codice", CC.json_da('Ecco:\n```json\n{"a": [1]}\n```') == {"a": [1]})
riga = json.loads(CC.messaggio([b"\x89PNG", "leggi"]))
check("il messaggio stream-json: immagine in base64, poi il testo",
      riga["type"] == "user" and riga["message"]["content"][0]["type"] == "image"
      and riga["message"]["content"][0]["source"]["media_type"] == "image/png"
      and riga["message"]["content"][1] == {"type": "text", "text": "leggi"})
check("limite del Pro riconosciuto", isinstance(CC._spiega("Claude AI usage limit reached|1726500000"),
                                                CC.LimiteClaude))
check("accesso mancante riconosciuto", isinstance(CC._spiega("Invalid API key · Please run /login"),
                                                  CC.ClaudeNonDisponibile))
env_prima = dict(__import__("os").environ)
__import__("os").environ["ANTHROPIC_API_KEY"] = "sk-finta"
check("la chiave API a consumo non passa a Claude Code", "ANTHROPIC_API_KEY" not in CC._ambiente())
__import__("os").environ.clear()
__import__("os").environ.update(env_prima)

# Il pulsante del libro: Claude da' un punto in pixel, e diventa una frazione.
vero_chiedi_json = C.chiedi_json
C.chiedi_json = lambda motore, parti, *a, **k: {"schermata": "libreria", "punto": [392, 245]}  # type: ignore[assignment]
stato = L.guarda(Image.new("RGB", (3136, 1960)), "matematica", "claude_sonnet")
check("il punto di Claude sull'immagine rimpicciolita diventa il centro giusto",
      stato.get("centro") == (0.25, 0.25), f"({stato.get('centro')})")
C.chiedi_json = lambda motore, parti, *a, **k: {"schermata": "libreria", "pulsante": [200, 100, 300, 300]}  # type: ignore[assignment]
check("e il riquadro di Gemini pure", L.guarda(Image.new("RGB", (800, 600)), "matematica").get("centro") == (0.2, 0.25))
C.chiedi_json = vero_chiedi_json  # type: ignore[assignment]


print("--- 4. quando il risultato del calcolo non passa ---")
es = C.Esercizio("1", "1", "x^2+1<0", trovato=True)


def piano_rotto(contenuto: Any, config: Any = None, controllo: Any = None) -> str:
    if "Decidi quali conti" in contenuto:
        return json.dumps({"conti": [{"azione": "disequazione", "espressione": "x^^2 << 0"}]})
    ultimo_prompt.append(contenuto)
    return json.dumps({"esercizi": [{"numero": "1", "svolgimento": ["..."], "risultato": "?"}]})


C.genera = piano_rotto  # type: ignore[assignment]
C.risolvi_esercizio(es, "matematica")
check("espressione illeggibile: non verificato", not es.verificato)
check("e il modello lo sa", "Nessun risultato verificato" in ultimo_prompt[-1])


def fotografa_niente(n: str) -> bytes | None:
    return None


try:
    C.svolgi("pag 5 n 1", "matematica", None, fotografa_niente, cartella=cartella)
    check("pagina che non si vede: errore chiaro", False)
except C.CompitiError as e:
    check("pagina che non si vede: errore chiaro", "pagina 5" in str(e), f"({e})")
try:
    C.svolgi("studiare pag 5", "italiano", None, fotografa, cartella=cartella)
    check("niente da svolgere: detto", False)
except C.CompitiError as e:
    check("niente da svolgere: detto", "non ci sono esercizi" in str(e))
try:
    C.svolgi("pag 5 n 1-40", "matematica", None, fotografa, cartella=cartella)
    check("troppi esercizi: chiede quali", False)
except C.CompitiError as e:
    check("troppi esercizi: chiede quali", "troppi" in str(e))

print("--- il calcolo e i file si caricano mentre il libro si apre ---")
# SymPy, python-docx e fpdf2 costavano ~1,2 s al primo compito, dentro il
# lavoro: si caricano in sottofondo appena comincia, prima del lettore.
import importlib as _il  # noqa: E402

import actions.lettore_libri as _LL  # noqa: E402

ordine: list[str] = []
_precarica_vera, _lettore_vero = C._precarica, _LL.Lettore


class _LettoreChePartePiano:
    def __init__(self, *a: Any, **k: Any) -> None:
        ordine.append("lettore")
        raise _LL.LettoreError("prova: il libro non si apre")


C._precarica = lambda: ordine.append("precarica")  # type: ignore[assignment]
_LL.Lettore = _LettoreChePartePiano  # type: ignore[assignment,misc]
try:
    risposta = C.esegui(C.Preparato(materia="matematica", consegna="pag 5 n 1", giorno=None, esercizi=1))
finally:
    C._precarica, _LL.Lettore = _precarica_vera, _lettore_vero  # type: ignore[assignment,misc]
check("il precaricamento parte prima del lettore", ordine == ["precarica", "lettore"], str(ordine))
check("e un guasto del lettore resta un messaggio", "il libro non si apre" in risposta, risposta[:80])

importati: list[str] = []
_importa_vero = _il.import_module
_il.import_module = lambda nome, *a, **k: importati.append(nome)  # type: ignore[assignment]
try:
    filo = C._precarica()
    filo.join(5)
finally:
    _il.import_module = _importa_vero  # type: ignore[assignment]
check("carica calcolo, Word e PDF, in un thread", importati == ["actions.matematica", "docx", "fpdf"]
      and filo.daemon, str(importati))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
