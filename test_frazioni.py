"""
test_frazioni.py
----------------
Nei compiti e nelle verifiche le frazioni si scrivono come sul quaderno:
numeratore sopra la linea, denominatore sotto (actions/formule.py).

Fino al 2026-09-27 erano in riga, «(x²-3x-1)/(x-2) ≥ 0», e l'utente ha
chiesto di scriverle come nella foto del suo quaderno.

Qui si prova che:
- le frazioni si trovano giuste: il numeratore e' il prodotto a sinistra
  («3x/2», «(x-1)(x+2)/(x-3)»), il denominatore un pezzo solo («1/2x» e'
  un mezzo per x), le parentesi di troppo spariscono, le annidate restano;
- nel testo normale una barra senza matematica accanto resta una barra:
  «km/h», «e/o», le date;
- nel Word ci sono le equazioni vere (m:f), e le righe corte sono
  equazioni intere (frazioni a grandezza piena); le righe senza frazioni
  e il titolo con la data non cambiano;
- nel PDF la linea di frazione e' disegnata, il testo parte dove parte
  quello delle altre righe, e tante righe alte vanno a pagina nuova da sole.

Niente si scrive fuori da una cartella usa e getta.

Uso:
    python test_frazioni.py
"""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

import actions.compiti_libro as C
import actions.formule as F
from core.console import assicura_utf8

assicura_utf8()

cartella = Path(tempfile.mkdtemp(prefix="void_test_frazioni_"))
ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def forma(pezzi: list[F.Pezzo]) -> str:
    """[sopra|sotto] per ogni frazione, il resto com'e'."""
    return "".join(p if isinstance(p, str) else f"[{forma(p.sopra)}|{forma(p.sotto)}]" for p in pezzi)


try:
    print("--- 1. dove sono le frazioni ---")
    casi = {
        "(x²-3x-1)/(x-2)≥0": "[x²-3x-1|x-2]≥0",
        "{ x≥-2 ; x≤4/3 }": "{ x≥-2 ; x≤[4|3] }",
        "1/2x+3": "[1|2]x+3",
        "3x/2-1": "[3x|2]-1",
        "(x-1)(x+2)/(x-3)>0": "[(x-1)(x+2)|x-3]>0",
        "-(x-1)/(x+2)<0": "-[x-1|x+2]<0",
        "(1/2+x)·3": "([1|2]+x)·3",
        "(x+1)/(x-1/2)": "[x+1|x-[1|2]]",
        "x²/4+y²/9=1": "[x²|4]+[y²|9]=1",
        "√(2)/2": "[√(2)|2]",
        "|x-1|/(x+2)≥0": "[|x-1||x+2]≥0",
        "e^(2x)/2": "[e^(2x)|2]",
        "1/(x+1)²": "[1|(x+1)²]",
        "sin(x)/x": "[sin(x)|x]",
        "(x-1) / (x+2) ≥ 0": "[x-1|x+2] ≥ 0",
        "x/y": "[x|y]",
        "]-∞, 4/3]": "]-∞, [4|3]]",
    }
    for testo, atteso in casi.items():
        trovato = forma(F.in_pezzi(testo, solo_matematica=True))
        check(f"«{testo}»", trovato == atteso, f"→ {trovato}" if trovato != atteso else "")

    print("--- 2. nel testo normale, solo se accanto c'è matematica ---")
    prosa = {
        "Semplifichiamo 6/4.": "Semplifichiamo [6|4].",
        "Risolvi le seguenti disequazioni. (x²-3x-1)/(x-2) ≥ 0": "Risolvi le seguenti disequazioni. [x²-3x-1|x-2] ≥ 0",
        "fra -2 e 4/3, estremi inclusi": "fra -2 e [4|3], estremi inclusi",
        "la velocità è 60 km/h": "la velocità è 60 km/h",
        "scegli e/o scrivi": "scegli e/o scrivi",
        "entro il 29/09/2026": "entro il 29/09/2026",
        "a/b": "a/b",
        "nessuna barra": "nessuna barra",
    }
    for testo, atteso in prosa.items():
        trovato = forma(F.in_pezzi(testo))
        check(f"«{testo}»", trovato == atteso, f"→ {trovato}" if trovato != atteso else "")
    check("e tornando in riga si rilegge uguale",
          F.in_riga(F.in_pezzi("(x-1)/(x+2)≥0", True)) == "(x-1)/(x+2)≥0")

    print("--- 3. quali righe cambiano ---")
    check("la formula di un passaggio, col suo segno",
          (t := C.tratti_con_frazioni("formula_ok", "(x-1)/(x+2)≥0")) is not None
          and t[-1].pezzi == [C._SEGNO_PASSO["passo_ok"][0]])
    check("il risultato: l'etichetta in neretto a parte",
          (t := C.tratti_con_frazioni("risultato", "Risultato: x ≤ 4/3")) is not None
          and t[0].pezzi == ["Risultato: "] and t[0].stile == "B" and F.ha_frazioni(t[1].pezzi))
    check("una riga senza frazioni si scrive come prima", C.tratti_con_frazioni("formula_ok", "x<-7 ∨ x>0") is None)
    check("il titolo con la data non si tocca",
          C.tratti_con_frazioni("titolo", "Compiti di matematica — per 29/09/2026") is None)
    check("la consegna nemmeno", C.tratti_con_frazioni("campo", "Consegna: pag 12 n 1/2") is None)
    check("né le righe del latino", C.tratti_con_frazioni("voce", "Frase 1/2") is None)

    righe: list[C.Riga] = [
        ("titolo", "Compiti di Matematica — per 29/09/2026"),
        ("testo", "Risolvi le seguenti disequazioni. (x²-3x-1)/(x-2) ≥ 0"),
        ("passo", "1. Porto tutto a primo membro."),
        ("formula_ok", "(x²-3x-1)/(x-2)≥0"),
        ("passo_ok", "2. Semplifichiamo 6/4 e otteniamo 3/2, poi confrontiamo le due radici del numeratore "
                     "con lo zero del denominatore, e disegniamo il grafico dei segni."),
        ("risultato", "Risultato: (3-√(13))/2 ≤ x < 2  oppure  x ≥ (3+√(13))/2"),
        ("formula_ok", "x<-7 ∨ x>0"),
    ]

    print("--- 4. il Word ---")
    docx = cartella / "prova.docx"
    C._scrivi_docx(righe, docx)
    xml = zipfile.ZipFile(docx).read("word/document.xml").decode("utf-8")
    paragrafi = re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)
    frazioni = xml.count("<m:f>")
    # testo 1, formula 1, spiegazione 2 (6/4 e 3/2), risultato 2
    check("le frazioni sono equazioni di Word (m:f)", frazioni == 6, f"({frazioni})")
    check("con numeratore e denominatore", "<m:num>" in xml and "<m:den>" in xml)
    check("il titolo con la data resta testo", "29/09/2026" in paragrafi[0] and "<m:" not in paragrafi[0])
    riga = {n: p for n, p in enumerate(paragrafi)}
    check("il testo dell'esercizio, corto, è un'equazione intera", "<m:oMathPara" in riga[1])
    check("la formula del passaggio è un'equazione intera", "<m:oMathPara" in riga[3])
    check("il risultato è un'equazione intera (frazioni a grandezza piena)", "<m:oMathPara" in riga[5])
    check("la spiegazione lunga resta testo, con le frazioni in linea",
          "<m:oMathPara" not in riga[4] and "<m:oMath>" in riga[4] and "<w:t" in riga[4])
    check("la formula senza frazioni resta com'era", "<m:" not in riga[6] and "x&lt;-7" in riga[6])
    check("il testo nelle equazioni è testo normale, non corsivo matematico", "<m:nor/>" in xml)
    check("il neretto del risultato arriva dentro l'equazione", "<w:b/>" in riga[5])

    print("--- 5. il PDF ---")
    pdf = C.scrivi_pdf(righe, cartella / "prova.pdf")
    check("il PDF si scrive", pdf is not None and pdf.exists())
    assert pdf is not None
    flussi = b"".join(zlib.decompress(m.group(1)) for m in
                      re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf.read_bytes(), re.S)
                      if m.group(1)[:2] in (b"x\x9c", b"x\xda", b"x^"))
    linee = len(re.findall(rb"\bl S\b", flussi))
    check("le linee di frazione sono disegnate, una per frazione", linee == 6, f"({linee})")

    # Dove comincia il testo: come nelle altre righe, dopo il margine interno.
    from fpdf import FPDF

    carta = FPDF()
    carta.add_page()
    carta.add_font("Segoe UI", "", r"C:\Windows\Fonts\segoeui.ttf")
    margine_prima = carta.c_margin
    posizioni: list[float] = []
    vero_set_xy = carta.set_xy
    carta.set_xy = lambda x, y: (posizioni.append(x), vero_set_xy(x, y))[1]  # type: ignore[method-assign]
    F.RigaPdf(carta, "Segoe UI").scrivi([F.Tratto(F.in_pezzi("Allora 1/2 e basta"))], carta.l_margin, 180)
    check("il testo parte dopo il margine interno, come nelle altre righe",
          abs(posizioni[0] - (carta.l_margin + carta.c_margin)) < 0.01, f"({posizioni[0]:.2f})")
    check("e il margine interno torna com'era", carta.c_margin == margine_prima > 0)

    tante = [("formula_ok", f"(x-{n})/(x+{n})≥{n}/(x-1)") for n in range(60)]
    lungo = C.scrivi_pdf(tante, cartella / "lungo.pdf")
    assert lungo is not None
    pagine = len(re.findall(rb"/Type\s*/Page\b", lungo.read_bytes()))
    check("sessanta righe alte vanno su più pagine", pagine >= 3, f"({pagine} pagine)")
finally:
    shutil.rmtree(cartella, ignore_errors=True)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
