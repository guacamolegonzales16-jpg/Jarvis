"""
actions/materia_compito.py
---------------------------
Di quale materia e' davvero un compito del registro: latino o italiano.

IL PROBLEMA
Nel registro di questa classe il latino non ha una materia sua: la stessa
insegnante scrive i compiti di latino sotto "LINGUA E LETTERATURA
ITALIANA". A volte con l'etichetta ("Latino: ripetere tutti i tempi"),
spesso senza: il 2026-09-22 "Studiare il congiuntivo presente ed
imperfetto pag 334/335; 338/339", il 2026-09-28 "Studiare il congiuntivo
esortativo, esercizio 1 pag 337; ... Esercizi numero 1 e 2 dall'italiano
a pag 340". Chiesti "i compiti di latino", V.O.I.D. rispondeva che non ce
n'erano; chiesto il riassunto di italiano, avrebbe aperto il libro di
italiano a pagina 337.

COME SI DECIDE
Dal testo, perche' e' l'unica cosa che c'e'. Le due materie, qui, parlano
lingue diverse: il latino di questa classe e' grammatica (congiuntivo,
complementi, declinazioni, traduzioni "dall'italiano"), l'italiano e'
letteratura (il Cantico delle creature, la scuola siciliana, il libro
letto in vacanza). Si contano i segni dell'una e dell'altra:
- un'etichetta in testa ("Latino:", "Italiano:") decide da sola, e una
  consegna con due etichette si divide in due pezzi;
- altrimenti vince chi ha piu' segni; la parola "latino" vale doppio;
- pari, o nessun segno: INCERTO. Per l'italiano un pezzo incerto resta
  (e' come si faceva prima); per il latino non si indovina: si chiede.
  Un esercizio di italiano svolto sul libro di latino sarebbe un compito
  sbagliato che nessuno nota fino alla consegna.
"Dal latino al volgare" (il primo capitolo di letteratura del triennio)
ha "latino" e "volgare": finisce pari, e quindi incerto, non latino.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

LATINO = "latino"
ITALIANO = "italiano"
INCERTO = ""

# I segni del latino: grammatica e traduzione. Ognuno conta una volta.
_SEGNI_LATINO = tuple(re.compile(r) for r in (
    r"\bcongiuntiv", r"\bindicativ", r"\bimperativ", r"\bparticipi", r"\bgerundi", r"\bsupin",
    r"\bdeponent", r"\bperifrastic", r"\bdeclinazion", r"\bconiugazion", r"\bparadigm",
    r"\b(?:nominativ|genitiv|dativ|accusativ|vocativ|ablativ)", r"\bcomplement[oi] d",
    r"\bproposizion\w* (?:final|consecutiv|causal|temporal|concessiv|infinitiv|interrogativ)",
    r"\bversion[ei]\b", r"\btradu(?:rre|ci|cete|zion)", r"\bdall ?italiano\b", r"\blectio\b",
    r"\bcum (?:narrativo|causale|temporale)", r"\bpronom", r"\bsostantiv", r"\baggettiv",
))
# I segni dell'italiano: letteratura.
_SEGNI_ITALIANO = tuple(re.compile(r) for r in (
    r"\bletteratur", r"\bpoe(?:sia|sie|ta|ti|tic|m)", r"\bcantic", r"\bcant[oi]\b", r"\bsonett",
    r"\bromanz", r"\bnovell", r"\bantologi", r"\bstil ?nov", r"\bdolce stil", r"\bscuola siciliana",
    r"\bdante\b", r"\bpetrarc", r"\bboccacc", r"\bcommedia\b", r"\binferno\b", r"\bpurgatorio\b",
    r"\bparadiso\b", r"\bparafras", r"\banalisi del testo\b", r"\btema\b", r"\blibro letto\b",
    r"\bnarrativ", r"\bvolgar", r"\btrovator", r"\bprovenzal", r"\bautor[ei]\b", r"\bfrancesco d ?assisi",
    r"\bmedioev", r"\bumanesim", r"\brinasciment", r"\bgenere letterari", r"\bepica\b",
))
_PAROLA_LATINO = re.compile(r"\blatin[oaie]\b")
_VOLGARE = re.compile(r"\bvolgar")
# Le etichette che una consegna puo' avere in testa: "Latino: ...".
_ETICHETTA = re.compile(r"\b(latino|italiano|letteratura(?: italiana)?|grammatica|antologia)\s*:", re.IGNORECASE)


def _piano(testo: Any) -> str:
    """Minuscolo, senza accenti, apostrofi come spazi: "dall'italiano" → "dall italiano"."""
    t = unicodedata.normalize("NFKD", str(testo or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"['`’]", " ", t)


def classifica(testo: Any) -> str:
    """LATINO, ITALIANO o INCERTO, dal testo di una consegna (senza etichetta)."""
    t = _piano(testo)
    latino = sum(bool(s.search(t)) for s in _SEGNI_LATINO) + 2 * bool(_PAROLA_LATINO.search(t))
    # "volgare" pesa quanto "latino": e' la parola che dice letteratura
    # delle origini anche quando nella frase c'e' "latino".
    italiano = sum(bool(s.search(t)) for s in _SEGNI_ITALIANO) + bool(_VOLGARE.search(t))
    if latino > italiano:
        return LATINO
    if italiano > latino:
        return ITALIANO
    return INCERTO


def pezzi(testo: Any) -> list[tuple[str, str]]:
    """La consegna divisa per materia: [(LATINO/ITALIANO/INCERTO, testo)].

    Un'etichetta ("Latino:", "Italiano:") vale per tutto il testo che la
    segue, fino all'etichetta dopo; il testo senza etichetta si giudica
    da quello che dice.
    """
    t = str(testo or "").strip()
    if not t:
        return []
    etichette = list(_ETICHETTA.finditer(t))
    if not etichette:
        return [(classifica(t), t)]
    fuori: list[tuple[str, str]] = []
    if (testa := t[:etichette[0].start()].strip(" ;.,-")):
        fuori.append((classifica(testa), testa))
    for i, m in enumerate(etichette):
        fine = etichette[i + 1].start() if i + 1 < len(etichette) else len(t)
        pezzo = t[m.start():fine].strip(" ;,-")
        fuori.append((LATINO if m.group(1).lower() == "latino" else ITALIANO, pezzo))
    return fuori


def chiede_latino(richiesta: Any) -> bool:
    return "latin" in _piano(richiesta)


def chiede_italiano(richiesta: Any) -> bool:
    """"italiano", "letteratura", "lettere": la materia sotto cui sta anche il latino."""
    return any(p in _piano(richiesta) for p in ("italian", "letter"))


def materia_condivisa(desc: Any) -> bool:
    """Vero per la materia del registro sotto cui finisce anche il latino."""
    d = _piano(desc)
    return "italian" in d and "latin" not in d


def della_richiesta(richiesta: str, desc: Any, testo: Any) -> tuple[list[str], list[str]]:
    """Quello che di un compito del registro vale per la materia chiesta.

    (pezzi sicuri, pezzi incerti). Serve solo quando c'entra la materia
    condivisa; negli altri casi decide materia_corrisponde come sempre, e
    chi chiama non passa di qui.
    - latino: i pezzi LATINO sono sicuri, gli INCERTO si chiedono;
    - italiano: tutto tranne i pezzi LATINO, come prima di questo modulo.
    """
    if not materia_condivisa(desc):
        return [], []
    divisi = pezzi(testo)
    if chiede_latino(richiesta):
        return ([p for m, p in divisi if m == LATINO], [p for m, p in divisi if m == INCERTO])
    if chiede_italiano(richiesta):
        return [p for m, p in divisi if m != LATINO], []
    return [], []


def di_latino(desc: Any, testo: Any) -> bool:
    """Vero se un compito sotto Italiano e' tutto di latino: allora si dice "Latino"."""
    divisi = pezzi(testo) if materia_condivisa(desc) else []
    return bool(divisi) and all(m == LATINO for m, _ in divisi)
