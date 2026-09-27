"""Le frazioni come sul quaderno: il numeratore sopra la linea, il denominatore sotto.

Fino al 2026-09-27 nei compiti e nelle verifiche simulate le formule erano
scritte in riga, come le scrive il calcolatore: "(x²-3x-1)/(x-2) ≥ 0",
"x ≤ 4/3". A scuola una disequazione fratta si scrive con la linea di
frazione, e chi ricopia dal file deve rifare ogni frazione a mente.
L'utente l'ha chiesto con la foto del quaderno.

Due parti:

- **Trovare le frazioni** (`in_pezzi`) in una riga scritta come la scrive
  `formula_leggibile`. Il numeratore e' quello che sta subito a sinistra
  della barra e si moltiplica («3x/2», «(x-1)(x+2)/(x-3)»: sul calcolatore
  a/b·c vuol dire (a/b)·c e a·b/c vuol dire (a·b)/c); il denominatore e'
  UN pezzo solo a destra (un numero, una lettera, una parentesi, un
  valore assoluto): «1/2x», che viene da «1/2*x», e' un mezzo per x, non
  uno su 2x. Le parentesi che servivano solo a fare da numeratore o da
  denominatore spariscono, come sul quaderno.
  Nel testo normale (le spiegazioni, il testo dell'esercizio) la barra
  diventa frazione solo se accanto c'e' matematica — un numero, una
  parentesi, un esponente —: «km/h» e «e/o» restano come sono, e una data
  «29/09/2026» non diventa niente.
- **Disegnarle**: nel Word con le equazioni di Office (OMML: m:f), nel
  PDF a mano con fpdf2 (`RigaPdf`), che non sa fare matematica.

Le righe (tipo, testo) dei documenti restano testo in riga: la frazione si
costruisce solo al momento di scrivere il file. Cosi' il Word e il PDF
vengono ancora dallo stesso elenco di righe, e tutto quello che legge le
righe (il riassunto a voce, le prove) non cambia.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import escape


@dataclass
class Frazione:
    sopra: list[Pezzo]
    sotto: list[Pezzo]


Pezzo = str | Frazione

_APICI = "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺"
# Quello che puo' stare in un numeratore senza parentesi: numeri, lettere
# (con le funzioni: "sin(x)/x" ha "sin(x)" come numeratore), esponenti,
# radici, il puntino del per.
_DENTRO = re.compile(r"[0-9A-Za-zà-ÿπ" + _APICI + r"√·'!]")
# Una data non e' una frazione: «29/09/2026».
_DATA = re.compile(r"\d{1,2}/\d{1,2}/\d{2,4}")


def _chiusa(s: str, i: int) -> int:
    """La ")" che chiude la "(" in i; -1 se non c'e'."""
    livello = 0
    for j in range(i, len(s)):
        if s[j] == "(":
            livello += 1
        elif s[j] == ")":
            livello -= 1
            if livello == 0:
                return j
    return -1


def _aperta(s: str, i: int) -> int:
    """La "(" che apre la ")" in i; -1 se non c'e'."""
    livello = 0
    for j in range(i, -1, -1):
        if s[j] == ")":
            livello += 1
        elif s[j] == "(":
            livello -= 1
            if livello == 0:
                return j
    return -1


def _inizio_numeratore(s: str, fine: int) -> int:
    """Dove comincia il numeratore che finisce in `fine` (escluso)."""
    j = fine - 1
    while j >= 0:
        c = s[j]
        if c == ")":
            k = _aperta(s, j)
            if k < 0:
                break
            j = k - 1
        elif c == "|":
            k = s.rfind("|", 0, j)
            if k < 0:
                break
            j = k - 1
        elif c == "." and 0 < j < len(s) - 1 and s[j - 1].isdigit() and s[j + 1].isdigit():
            j -= 1
        elif c == "^" or _DENTRO.match(c):
            j -= 1
        else:
            break
    inizio = j + 1
    # Un puntino del per in testa non e' del numeratore.
    while inizio < fine and s[inizio] == "·":
        inizio += 1
    return inizio


def _dopo_esponente(s: str, j: int) -> int:
    """Gli esponenti attaccati a un pezzo: "²", "^2", "^(n+1)", "!"."""
    while j < len(s):
        if s[j] in _APICI or s[j] == "!":
            j += 1
        elif s[j] == "^" and j + 1 < len(s):
            if s[j + 1] == "(":
                k = _chiusa(s, j + 1)
                if k < 0:
                    return j
                j = k + 1
            else:
                k = j + 1
                while k < len(s) and s[k].isalnum():
                    k += 1
                j = k
        else:
            break
    return j


def _fine_denominatore(s: str, inizio: int) -> int:
    """Dove finisce (escluso) il denominatore che comincia in `inizio`; -1 se non ce n'e' uno."""
    if inizio >= len(s):
        return -1
    c = s[inizio]
    if c == "(":
        k = _chiusa(s, inizio)
        return -1 if k < 0 else _dopo_esponente(s, k + 1)
    if c == "|":
        k = s.find("|", inizio + 1)
        return -1 if k < 0 else _dopo_esponente(s, k + 1)
    if c == "√":
        if inizio + 1 < len(s) and s[inizio + 1] == "(":
            k = _chiusa(s, inizio + 1)
            return -1 if k < 0 else _dopo_esponente(s, k + 1)
        j = inizio + 1
        while j < len(s) and (s[j].isalnum()):
            j += 1
        return j if j > inizio + 1 else -1
    if c.isdigit():
        j = inizio
        while j < len(s) and (s[j].isdigit() or (s[j] == "." and j + 1 < len(s) and s[j + 1].isdigit())):
            j += 1
        return _dopo_esponente(s, j)
    if c.isalpha() or c == "π":
        j = inizio
        while j < len(s) and (s[j].isalpha() or s[j] == "π"):
            j += 1
        if j < len(s) and s[j] == "(" and j - inizio > 1:
            # Una funzione col suo argomento: "1/sin(x)".
            k = _chiusa(s, j)
            if k > 0:
                j = k + 1
        return _dopo_esponente(s, j)
    return -1


def _senza_parentesi(t: str) -> str:
    """"(x-2)" → "x-2", ma "(x-1)(x+2)" resta com'e'."""
    t = t.strip()
    if t.startswith("(") and _chiusa(t, 0) == len(t) - 1:
        return t[1:-1].strip()
    return t


def _e_matematica(sopra: str, sotto: str) -> bool:
    """Nel testo normale: c'e' abbastanza matematica per dire che e' una frazione?"""
    tutto = sopra + sotto
    return bool(re.search(r"[\d()|√" + _APICI + "^]", tutto))


def _unisci(pezzi: list[Pezzo]) -> list[Pezzo]:
    fuori: list[Pezzo] = []
    for p in pezzi:
        if isinstance(p, str):
            if not p:
                continue
            if fuori and isinstance(fuori[-1], str):
                fuori[-1] = fuori[-1] + p
                continue
        fuori.append(p)
    return fuori


def in_pezzi(testo: str, solo_matematica: bool = False) -> list[Pezzo]:
    """Il testo diviso in pezzi di testo e frazioni.

    `solo_matematica`: tutta la riga e' una formula (la riga sotto un
    passaggio, il risultato), e anche «x/y» e' una frazione. Altrimenti e'
    testo con dentro della matematica, e serve un numero, una parentesi o
    un esponente accanto alla barra.
    """
    s = str(testo or "")
    date = [(m.start(), m.end()) for m in _DATA.finditer(s)]
    livello = 0
    for i, c in enumerate(s):
        if c == "(":
            livello += 1
        elif c == ")":
            livello = max(0, livello - 1)
        elif c == "/" and livello == 0 and not any(a <= i < b for a, b in date):
            a_fine = i
            while a_fine > 0 and s[a_fine - 1] == " ":
                a_fine -= 1
            b_inizio = i + 1
            while b_inizio < len(s) and s[b_inizio] == " ":
                b_inizio += 1
            inizio = _inizio_numeratore(s, a_fine)
            fine = _fine_denominatore(s, b_inizio)
            if inizio >= a_fine or fine < 0:
                continue
            sopra, sotto = s[inizio:a_fine], s[b_inizio:fine]
            if not solo_matematica and not _e_matematica(sopra, sotto):
                continue
            return _unisci(in_pezzi(s[:inizio], solo_matematica)
                           + [Frazione(in_pezzi(_senza_parentesi(sopra), True),
                                       in_pezzi(_senza_parentesi(sotto), True))]
                           + in_pezzi(s[fine:], solo_matematica))
    # Nessuna frazione qui: forse dentro una parentesi, "(1/2 + x)·3".
    pezzi: list[Pezzo] = []
    i = 0
    while i < len(s):
        k = s.find("(", i)
        if k < 0:
            pezzi.append(s[i:])
            break
        chiusa = _chiusa(s, k)
        if chiusa < 0:
            pezzi.append(s[i:])
            break
        dentro = s[k + 1:chiusa]
        pezzi.append(s[i:k + 1])
        pezzi.extend(in_pezzi(dentro, solo_matematica) if "/" in dentro else [dentro])
        pezzi.append(")")
        i = chiusa + 1
    return _unisci(pezzi)


def ha_frazioni(pezzi: list[Pezzo]) -> bool:
    return any(isinstance(p, Frazione) for p in pezzi)


def in_riga(pezzi: list[Pezzo]) -> str:
    """Di nuovo in riga, con le parentesi dove servono: per le prove e i log."""
    def lato(p: list[Pezzo]) -> str:
        t = in_riga(p)
        return t if re.fullmatch(r"[\w²³.]+", t) else f"({t})"
    return "".join(p if isinstance(p, str) else f"{lato(p.sopra)}/{lato(p.sotto)}" for p in pezzi)


# ══════════════════════════════════════════════════════════════════════
#  Un pezzo di riga con il suo aspetto
# ══════════════════════════════════════════════════════════════════════

@dataclass
class Tratto:
    """Un pezzo di riga con il suo aspetto: "Risultato: " in neretto, poi la formula."""
    pezzi: list[Pezzo]
    stile: str = ""                            # "", "B", "I", "BI"
    dimensione: float = 11.0                   # punti
    colore: tuple[int, int, int] = (0, 0, 0)
    extra: dict[str, Any] = field(default_factory=dict)


# ══════════════════════════════════════════════════════════════════════
#  Word: le equazioni di Office
# ══════════════════════════════════════════════════════════════════════

_M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _proprieta_w(t: Tratto) -> str:
    colore = "{:02X}{:02X}{:02X}".format(*t.colore)
    return ("<w:rPr>" + ("<w:b/>" if "B" in t.stile else "") + ("<w:i/>" if "I" in t.stile else "")
            + f'<w:color w:val="{colore}"/><w:sz w:val="{int(t.dimensione * 2)}"/></w:rPr>')


def _omml(pezzi: list[Pezzo], t: Tratto) -> str:
    """I pezzi come OMML. Il testo e' "testo normale" (m:nor): stesso carattere
    del resto della riga, niente corsivo matematico sulle lettere."""
    fuori = []
    for p in pezzi:
        if isinstance(p, str):
            fuori.append(f'<m:r><m:rPr><m:nor/></m:rPr>{_proprieta_w(t)}'
                         f'<m:t xml:space="preserve">{escape(p)}</m:t></m:r>')
        else:
            fuori.append(f"<m:f><m:num>{_omml(p.sopra, t)}</m:num><m:den>{_omml(p.sotto, t)}</m:den></m:f>")
    return "".join(fuori)


# Fin qui una riga si scrive come un'equazione intera (vedi paragrafo_word).
# Word va a capo in un'equazione solo sui segni (+, =, <), mai negli spazi
# del testo. Misurato il 2026-09-27 con Word, 11 punti e il rientro dei
# passaggi: 90 caratteri stanno su una riga; a 95 Word toglie il rientro; da
# 100 va a capo sull'"=" e la frase si spezza a meta'. Oltre, la riga resta
# testo con le frazioni "in linea", piu' piccole ma al loro posto.
EQUAZIONE_FINO_A = 85


def paragrafo_word(paragrafo: Any, tratti: list[Tratto], a_parte: bool = False) -> None:
    """Scrive i tratti in un paragrafo di python-docx, con le frazioni vere.

    `a_parte`: tutta la riga diventa un'equazione "da sola" (m:oMathPara),
    allineata a sinistra, con il testo come testo normale dentro: cosi' le
    frazioni hanno la grandezza piena. Un'equazione in mezzo al testo Word
    la disegna "in linea", con le frazioni rimpicciolite: nella prima prova
    il risultato, cioe' la riga che conta, aveva numeratore e denominatore
    a meno di due terzi del resto.
    """
    from docx.oxml import parse_xml

    if a_parte:
        interno = "".join(_omml(t.pezzi, t) for t in tratti)
        xml = (f'<m:oMathPara xmlns:m="{_M}" xmlns:w="{_W}"><m:oMathParaPr><m:jc m:val="left"/>'
               f"</m:oMathParaPr><m:oMath>{interno}</m:oMath></m:oMathPara>")
        paragrafo._p.append(parse_xml(xml))
        return
    from docx.shared import Pt, RGBColor

    for t in tratti:
        for p in t.pezzi:
            if isinstance(p, str):
                run = paragrafo.add_run(p)
                run.bold = "B" in t.stile or None
                run.italic = "I" in t.stile or None
                run.font.size = Pt(t.dimensione)
                run.font.color.rgb = RGBColor(*t.colore)
            else:
                xml = f'<m:oMath xmlns:m="{_M}" xmlns:w="{_W}">{_omml([p], t)}</m:oMath>'
                paragrafo._p.append(parse_xml(xml))


# ══════════════════════════════════════════════════════════════════════
#  PDF: a mano
# ══════════════════════════════════════════════════════════════════════

_PT = 0.3528          # un punto tipografico in mm
_SALITA = 0.78        # quanto sale il testo sopra la linea di base, per corpo
_DISCESA = 0.25       # quanto scende sotto
_ASSE = 0.28          # l'asse delle frazioni (l'altezza del meno) sopra la base
_STACCO = 0.9         # mm fra la linea di frazione e numeratore o denominatore
_MARGINE = 0.7        # mm in piu' della linea, a destra e a sinistra
_INTERLINEA = 1.6     # mm fra una riga e la dopo


@dataclass
class _Scatola:
    largo: float
    sale: float        # sopra la linea di base
    scende: float      # sotto la linea di base
    disegna: Any       # (pdf, x, base) -> None


class RigaPdf:
    """Una riga di testo con frazioni, scritta con fpdf2 a partire da x, y.

    Va a capo da sola dove ci sono spazi (mai in mezzo a una frazione), e
    ogni riga e' alta quanto le serve: una frazione la fa piu' alta.
    """

    def __init__(self, pdf: Any, carattere: str) -> None:
        self.pdf = pdf
        self.carattere = carattere

    def _font(self, t: Tratto) -> None:
        self.pdf.set_font(self.carattere, t.stile, t.dimensione)
        # Vedi scrivi_pdf: dopo un segno preso dal carattere di riserva
        # fpdf crede di avere ancora il carattere giusto.
        self.pdf.current_font_is_set_on_page = False

    def _testo(self, testo: str, t: Tratto) -> _Scatola:
        self._font(t)
        corpo = t.dimensione * _PT
        largo = self.pdf.get_string_width(testo)

        def disegna(pdf: Any, x: float, base: float) -> None:
            self._font(t)
            pdf.set_text_color(*t.colore)
            alto = corpo * 1.2
            pdf.set_xy(x, base - 0.5 * alto - 0.3 * corpo)
            pdf.cell(largo + 0.01, alto, testo)
        return _Scatola(largo, _SALITA * corpo, _DISCESA * corpo, disegna)

    def _fila(self, pezzi: list[Pezzo], t: Tratto) -> _Scatola:
        scatole = [self._testo(p, t) if isinstance(p, str) else self._frazione(p, t) for p in pezzi if p != ""]
        if not scatole:
            corpo = t.dimensione * _PT
            return _Scatola(0.0, _SALITA * corpo, _DISCESA * corpo, lambda pdf, x, base: None)

        def disegna(pdf: Any, x: float, base: float) -> None:
            for s in scatole:
                s.disegna(pdf, x, base)
                x += s.largo
        return _Scatola(sum(s.largo for s in scatole), max(s.sale for s in scatole),
                        max(s.scende for s in scatole), disegna)

    def _frazione(self, f: Frazione, t: Tratto) -> _Scatola:
        sopra, sotto = self._fila(f.sopra, t), self._fila(f.sotto, t)
        corpo = t.dimensione * _PT
        asse = _ASSE * corpo
        largo = max(sopra.largo, sotto.largo) + 2 * _MARGINE

        def disegna(pdf: Any, x: float, base: float) -> None:
            y = base - asse
            pdf.set_draw_color(*t.colore)
            pdf.set_line_width(0.22 if t.dimensione < 12 else 0.3)
            pdf.line(x + 0.2, y, x + largo - 0.2, y)
            sopra.disegna(pdf, x + (largo - sopra.largo) / 2, y - _STACCO - sopra.scende)
            sotto.disegna(pdf, x + (largo - sotto.largo) / 2, y + _STACCO + sotto.sale)
        return _Scatola(largo, asse + _STACCO + sopra.scende + sopra.sale,
                        _STACCO + sotto.sale + sotto.scende - asse, disegna)

    def _unita(self, tratti: list[Tratto]) -> list[list[_Scatola]]:
        """Le parti fra cui si puo' andare a capo: si spezza solo sugli spazi."""
        unita: list[list[_Scatola]] = [[]]
        for t in tratti:
            for p in t.pezzi:
                if isinstance(p, Frazione):
                    unita[-1].append(self._frazione(p, t))
                    continue
                for parola in re.findall(r"\S+\s*|\s+", p):
                    unita[-1].append(self._testo(parola, t))
                    if parola[-1].isspace():
                        unita.append([])
        return [u for u in unita if u]

    def scrivi(self, tratti: list[Tratto], x: float, largo: float) -> None:
        """Scrive i tratti da (x, pdf.y), dentro `largo` mm; alla fine pdf.y e' sotto l'ultima riga."""
        pdf = self.pdf
        righe: list[list[_Scatola]] = [[]]
        occupato = 0.0
        largo -= 2 * pdf.c_margin
        for u in self._unita(tratti):
            w = sum(s.largo for s in u)
            if righe[-1] and occupato + w > largo:
                righe.append([])
                occupato = 0.0
            righe[-1].extend(u)
            occupato += w
        corpo = max(t.dimensione for t in tratti) * _PT
        # Il salto pagina lo decide la riga intera, prima di disegnarla: fatto
        # da fpdf a meta', il denominatore finirebbe sulla pagina dopo. E il
        # margine interno delle celle (1 mm a sinistra) a zero: ogni pezzo sta
        # esattamente dove lo mette il conto delle larghezze.
        salto, fondo, margine = pdf.auto_page_break, pdf.b_margin, pdf.c_margin
        pdf.set_auto_page_break(False)
        pdf.c_margin = 0
        # Le altre righe (multi_cell, write) cominciano dopo quel margine: qui
        # lo si aggiunge a mano, o queste partirebbero 1 mm piu' a sinistra.
        x += margine
        try:
            for riga in righe:
                sale = max([s.sale for s in riga] + [_SALITA * corpo])
                scende = max([s.scende for s in riga] + [_DISCESA * corpo])
                if pdf.y + sale + scende + 1 > pdf.h - fondo:
                    pdf.add_page()
                base = pdf.y + sale + 0.5
                cx = x
                for s in riga:
                    s.disegna(pdf, cx, base)
                    cx += s.largo
                pdf.set_xy(pdf.l_margin, base + scende + _INTERLINEA)
        finally:
            pdf.c_margin = margine
            pdf.set_auto_page_break(salto, fondo)
