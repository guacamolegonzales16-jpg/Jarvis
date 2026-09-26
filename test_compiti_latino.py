"""
test_compiti_latino.py
-----------------------
I compiti di latino, senza app vere, senza registro vero e senza Gemini.

Da dove nasce: il 2026-09-26 V.O.I.D. e' stato collegato al libro di
latino (Il nuovo Codex - Esercizi 1, nell'app HUB Young), e il compito
per lunedi' 28 era scritto nel registro sotto "LINGUA E LETTERATURA
ITALIANA". Qui si prova che:
- il registro: una consegna di latino sotto Italiano si riconosce dal
  testo, si dice "Latino" a voce, si prende chiedendo latino e si lascia
  chiedendo italiano; una che non si capisce fa chiedere;
- la consegna: "esercizio 1 pag 337" (il numero prima della pagina) non
  si perde, e le consegne di matematica si leggono come prima;
- il lettore di HUB Young: una pagina sola sullo schermo non si taglia a
  meta', l'indice si chiude, il titolo della finestra si controlla, una
  pagina gia' vista non si confonde con la sua vicina, e l'ultima pagina
  del libro si raggiunge anche quando dopo non c'e' niente;
- il lavoro: un esercizio si cerca solo nella sua pagina, uno che
  continua si rilegge con la pagina dopo, le frasi senza risposta si
  richiedono una volta, e il file e il riassunto dicono che il latino non
  ha un controllo automatico;
- compiti_libro manda il latino qui e la matematica dove andava.

Uso:
    python test_compiti_latino.py
"""

from __future__ import annotations

import io
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

import actions.compiti_latino as CL
import actions.compiti_libro as C
import actions.lettore_libri as L
from actions import libri as B
from actions import materia_compito as MC
from core.console import assicura_utf8

# Niente scritture dove scrive la produzione: copertine imparate e
# fotografie di diagnosi in cartelle usa e getta, prima di tutto il resto.
L.copertine.CARTELLA = Path(tempfile.mkdtemp(prefix="void_test_copertine_"))
L.CARTELLA_DIAGNOSI = Path(tempfile.mkdtemp(prefix="void_test_diagnosi_"))
CARTELLA_FILE = Path(tempfile.mkdtemp(prefix="void_test_latino_"))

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


ITALIANO = "LINGUA E LETTERATURA ITALIANA"
# Le consegne vere del registro, settembre 2026.
LUNEDI_28 = ("Studiare il co giuntivo esortativo, esercizio 1 pag 337;  ripetere il complemento di fine o scopo a "
             "pag 340. Esercizi  numero 1 e 2 dall'italiano a pag 340. Imparare come rendere il complemento di "
             "fine in latino a pag 340/341")
MARTEDI_22 = "Studiare il congiuntivo presente ed imperfetto pag 334/335; 338/339."
CANTICO = "Francesco d'Assisi vita e Cantico delle creature da pag 65 a 66; da pag69 a 71"
SICILIANA = "La scuola siciliana da pag88 a pag 89. Rispondere alle domande sul Cantico delle creature"
LIBRO_LETTO = "Portare il libro letto durante le vacanze"

print("\n── Il registro: latino sotto Italiano ──")
check("lunedì 28 è latino", MC.classifica(LUNEDI_28) == MC.LATINO)
check("il congiuntivo del 22, senza la parola latino, è latino", MC.classifica(MARTEDI_22) == MC.LATINO)
check("il Cantico delle creature è italiano", MC.classifica(CANTICO) == MC.ITALIANO)
check("la scuola siciliana è italiano", MC.classifica(SICILIANA) == MC.ITALIANO)
check("il libro letto in vacanza è italiano", MC.classifica(LIBRO_LETTO) == MC.ITALIANO)
check("«dal latino al volgare» non è latino: resta incerto", MC.classifica("Dal latino al volgare pag 12-15") == "")
check("senza segni né dell'uno né dell'altro: incerto", MC.classifica("Esercizi pag 45 n 3") == "")
check("l'etichetta decide da sola", MC.pezzi("Latino: ripetere tutti i tempi") == [
    (MC.LATINO, "Latino: ripetere tutti i tempi")])
divisa = MC.pezzi("Latino: es 3 pag 40. Italiano: studiare pag 88")
check("due etichette: due pezzi", [m for m, _ in divisa] == [MC.LATINO, MC.ITALIANO]
      and divisa[0][1].startswith("Latino: es 3") and divisa[1][1] == "Italiano: studiare pag 88", f"({divisa})")
check("chiesto latino: i pezzi di latino", MC.della_richiesta("latino", ITALIANO, LUNEDI_28) == ([LUNEDI_28], []))
check("chiesto italiano: il latino si lascia", MC.della_richiesta("italiano", ITALIANO, LUNEDI_28) == ([], []))
check("chiesto letteratura: l'italiano resta", MC.della_richiesta("letteratura", ITALIANO, CANTICO) == ([CANTICO], []))
check("chiesto latino, incerto: da chiedere", MC.della_richiesta("latino", ITALIANO, "Esercizi pag 45 n 3")
      == ([], ["Esercizi pag 45 n 3"]))
check("chiesto italiano, incerto: resta, come prima", MC.della_richiesta("italiano", ITALIANO, "Esercizi pag 45 n 3")
      == (["Esercizi pag 45 n 3"], []))
check("un'altra materia non passa di qui", MC.della_richiesta("latino", "MATEMATICA", LUNEDI_28) == ([], []))
check("una materia LATINO vera non è 'condivisa'", not MC.materia_condivisa("LINGUA E CULTURA LATINA"))
check("detto Latino solo se è tutto latino", MC.di_latino(ITALIANO, LUNEDI_28)
      and not MC.di_latino(ITALIANO, CANTICO) and not MC.di_latino("MATEMATICA", LUNEDI_28)
      and not MC.di_latino(ITALIANO, "Latino: es 3 pag 40. Italiano: studiare pag 88"))

# Il registro finto: lo stesso formato di ClasseViva.
import actions.classeviva_control as CV  # noqa: E402


def evento(giorno: str, materia: str, testo: str) -> dict[str, Any]:
    return {"evtCode": CV.CODICE_COMPITI, "evtDatetimeBegin": f"{giorno}T08:00:00+02:00", "subjectDesc": materia,
            "notes": testo}


REGISTRO = [evento("2026-09-28", ITALIANO, LUNEDI_28), evento("2026-09-28", "FISICA", "Esercizi n 97,98,104"),
            evento("2026-09-29", ITALIANO, SICILIANA), evento("2026-09-29", "MATEMATICA", "Esercizi pag 1193 n 540")]
veri_cv = {n: getattr(CV, n) for n in ("is_linked", "agenda_e_compiti")}
registro_ora = {"eventi": REGISTRO}
CV.is_linked = lambda: True  # type: ignore[assignment]
CV.agenda_e_compiti = lambda inizio, fine: (list(registro_ora["eventi"]), "")  # type: ignore[assignment]
import actions.riassunto as R  # noqa: E402

vera_quota = R.quota_finita_per_oggi
R.quota_finita_per_oggi = lambda: None  # type: ignore[assignment]
try:
    lunedi = date(2026, 9, 28)
    elenco = CV.elenco_agenda(REGISTRO, lunedi, lunedi, "compiti")
    check("a voce: «Latino», e da dove viene", "- Latino (nel registro è sotto «Lingua e letteratura italiana») — "
          "Studiare il co giuntivo" in elenco and "- Fisica —" in elenco, f"({elenco[:160]})")
    settimana = CV.elenco_agenda(REGISTRO, date(2026, 9, 26), date(2026, 10, 2), "compiti", "latino")
    check("compiti di latino: c'è lunedì, non la scuola siciliana", "co giuntivo" in settimana
          and "siciliana" not in settimana, f"({settimana[:200]})")
    di_italiano = CV.elenco_agenda(REGISTRO, date(2026, 9, 26), date(2026, 10, 2), "compiti", "italiano")
    check("compiti di italiano: la scuola siciliana, non il latino", "siciliana" in di_italiano
          and "giuntivo" not in di_italiano, f"({di_italiano[:200]})")
    check("consegne di latino dal registro", C.consegne_dal_registro("latino", lunedi) == [LUNEDI_28])
    check("consegne di italiano: il latino no", C.consegne_dal_registro("italiano", lunedi) == [])
    check("la matematica come prima", C.consegne_dal_registro("matematica", date(2026, 9, 29))
          == ["Esercizi pag 1193 n 540"])

    prep = C.prepara({"materia": "latino", "giorno": "2026-09-28", "modello": "gemini"})
    check("prepara: latino di lunedì, dal Codex, tre esercizi", isinstance(prep, C.Preparato)
          and prep.libro is not None and prep.libro.id == "codex_esercizi_1" and prep.esercizi == 3
          and prep.consegna == LUNEDI_28, f"({prep if isinstance(prep, str) else prep.esercizi})")

    registro_ora["eventi"] = [evento("2026-09-28", ITALIANO, "Esercizi pag 45 n 3")]
    domanda = C.prepara({"materia": "latino", "giorno": "2026-09-28", "modello": "gemini"})
    check("un compito incerto: prima si chiede, con il testo", isinstance(domanda, str)
          and domanda.startswith("NON HO ANCORA COMINCIATO") and "Esercizi pag 45 n 3" in domanda
          and "'consegna'" in domanda and "compiti_libro" in domanda, f"({domanda})")
    import actions.studio_libro as S  # noqa: E402

    domanda = S.prepara({"materia": "latino", "giorno": "2026-09-28", "modello": "gemini"})
    check("anche per studiare, con il campo 'pagine'", isinstance(domanda, str)
          and "'pagine'" in domanda and "studio_libro" in domanda, f"({domanda})")
    registro_ora["eventi"] = [evento("2026-09-28", ITALIANO, "Esercizi pag 45 n 3"),
                              evento("2026-09-28", ITALIANO, LUNEDI_28)]
    check("se c'è anche qualcosa di sicuro, si usa quello", C.consegne_dal_registro("latino", lunedi) == [LUNEDI_28])
finally:
    for n, v in veri_cv.items():
        setattr(CV, n, v)
    R.quota_finita_per_oggi = vera_quota  # type: ignore[assignment]

print("\n── La consegna ──")


def rif(testo: str) -> list[tuple[str, list[str]]]:
    return [(r.pagina, r.numeri) for r in C.riferimenti(testo)]


check("lunedì 28: pag 337 n 1, pag 340 n 1 e 2", rif(LUNEDI_28) == [("337", ["1"]), ("340", ["1", "2"])],
      f"({rif(LUNEDI_28)})")
check("prima della pagina, dopo una virgola: della pagina dopo",
      rif("Studiare pag 335, esercizio 1 pag 337") == [("335", []), ("337", ["1"])])
check("«pag 40 n 3 pag 41»: della 40", rif("pag 40 n 3 pag 41") == [("40", ["3"]), ("41", [])])
check("numeri senza pagina vicina, in testa: si lasciano", rif("Esercizi 5 e 6 del libro; pag 40 n 3")
      == [("40", ["3"])])
check("matematica come prima", rif("Esercizi pag 1182 n 340, pag 1184 n 369 pag 1185 n 393 pag 1186 n 410")
      == [("1182", ["340"]), ("1184", ["369"]), ("1185", ["393"]), ("1186", ["410"])])
check("e il rimando fra parentesi come prima",
      rif("pag 1118 n 286, n 292 (sostituzione t=x^2 vedi fondamentali pag 1118 b), n 302, 303")
      == [("1118", ["286", "292", "302", "303"])])
check("chimica come prima", rif("studiare cap 14 (definizione pag 369 + molarità pag 373) + esercizi pag 394 "
                                "n. 87, 98,") == [("369", []), ("373", []), ("394", ["87", "98"])])

print("\n── Il libro ──")
CODEX = B.per_id("codex_esercizi_1")
check("il Codex è in libri.json, su HUB Young, pagine 1-464", CODEX is not None and CODEX.app == "hub"
      and CODEX.pagine == (("1", "464"),))
assert CODEX is not None
check("«latino» sceglie il Codex", B.scegli("", "latino", ["337"]).libro is CODEX or
      getattr(B.scegli("", "latino", ["337"]).libro, "id", "") == "codex_esercizi_1")
check("pagina 500: si ferma prima di aprire", "non è in «Il nuovo Codex" in B.scegli("", "latino", ["500"]).errore)
check("«italiano» non sceglie il Codex", getattr(B.scegli("", "italiano").libro, "id", "") != "codex_esercizi_1")
check("il latino è su HUB Young", L.app_per_materia("latino") is L.HUB and L.APP_PER_NOME["hub"] is L.HUB)
check("la matematica resta su laZ, la letteratura su myBSmart", L.app_per_materia("matematica") is L.LAZ
      and L.app_per_materia("italiano") is L.BSMART)
check("nella libreria, il titolo letto è il Codex", B.titolo_coincide("Il nuovo Codex - Esercizi 1", CODEX) == 1.0
      and B.titolo_coincide("Il nuovo Codex Esercizi 2", CODEX) == 0.0)

print("\n── Il lettore di HUB Young ──")
SFONDO = (220, 225, 223)


def schermo_hub(doppia: bool, seme: int = 1) -> Image.Image:
    """Una finestra di HUB Young come quella vera (2560x1440): barre, sfondo, carta."""
    a = np.zeros((1440, 2560, 3), dtype=np.uint8)
    a[:, :] = SFONDO
    a[:96], a[1344:] = 245, 255
    x0, x1 = (372, 2190) if doppia else (826, 1736)
    a[115:1330, x0:x1] = 255
    rng = np.random.default_rng(seme)
    for y in range(160, 1300, 24):
        a[y:y + 6, x0 + 60:x1 - 60] = rng.integers(0, 80, (6, x1 - x0 - 120, 1)).astype(np.uint8)
    a[700:740, 40:70] = 90                  # la freccia per sfogliare, sullo sfondo
    return Image.fromarray(a)


una = L.pagine_affiancate(schermo_hub(False), "337", 1.0, L.HUB)
check("una pagina sola sullo schermo: resta intera, ed è quella chiesta", list(una) == ["337"]
      and Image.open(io.BytesIO(una["337"])).size[0] < 1000, f"({ {k: Image.open(io.BytesIO(v)).size for k, v in una.items()} })")
due = L.pagine_affiancate(schermo_hub(True), "337", 1.0, L.HUB)
check("con «Doppia»: la pari a sinistra, la dispari a destra", list(due) == ["336", "337"])
lazz = L.pagine_affiancate(Image.new("RGB", (1000, 600), "white"), "1119", 1.0, L.LAZ)
check("laZ Ebook non cambia: sempre due", list(lazz) == ["1118", "1119"])

import pyautogui  # noqa: E402
import win32gui  # noqa: E402

FINTA = 4242
tasti: list[str] = []
clic: list[tuple[int, int]] = []
scritte: list[str] = []
titolo = {"ora": "HUB Young - Il nuovo Codex - Esercizi 1"}
schermo = {"img": schermo_hub(False)}
nomi = ("avvia", "prepara_finestra", "_attendi_calma", "fotografa", "guarda", "_clic_schermo", "_pagine_ridotte",
        "finestre", "punto_sullo_schermo", "PAUSA_CARICAMENTO_S")
veri_l = {n: getattr(L, n) for n in nomi}
veri_w = (win32gui.GetWindowRect, win32gui.GetForegroundWindow, win32gui.GetWindowText, pyautogui.press)
FERMA = np.zeros((40, 60, 3), dtype=np.int16)
L.avvia = lambda app=None: FINTA  # type: ignore[assignment]
L.prepara_finestra = lambda h, app=None: None  # type: ignore[assignment]
L._attendi_calma = lambda h, prima, massimo, app=None, pagine=False: True  # type: ignore[assignment]
L.fotografa = lambda h, app=None: (schermo["img"], (0, 0))  # type: ignore[assignment]
L._clic_schermo = lambda h, x, y, app=None: clic.append((x, y))  # type: ignore[assignment]
L._pagine_ridotte = lambda h, app=None: FERMA  # type: ignore[assignment]
L.finestre = lambda app=None: [FINTA]  # type: ignore[assignment]
L.punto_sullo_schermo = lambda h, punto: (55, 58)  # type: ignore[assignment]
L.PAUSA_CARICAMENTO_S = 0.0
L.guarda = lambda img, materia, motore="gemini", app=None, libro=None: {  # type: ignore[assignment]
    "schermata": "libreria", "descrizione": "i libri", "centro": (0.78, 0.65),
    "titolo_scelto": "Il nuovo Codex - Esercizi 1", "titoli": ["Il nuovo Codex - Esercizi 1"]}
win32gui.GetWindowRect = lambda h: (0, 0, 2560, 1440)  # type: ignore[assignment]
win32gui.GetForegroundWindow = lambda: FINTA  # type: ignore[assignment]
win32gui.GetWindowText = lambda h: titolo["ora"]  # type: ignore[assignment]
pyautogui.press = lambda tasto, *a, **k: tasti.append(tasto)  # type: ignore[assignment]


def lettore() -> L.Lettore:
    let = L.Lettore("latino", libro=CODEX)
    let._scrivi_pagina = lambda h, n: scritte.append(str(n)) or "cambiata"  # type: ignore[method-assign]
    return let


try:
    L.dimentica()
    png = lettore().pagina("337")
    check("aperto dalla libreria con HUB Young, e l'indice chiuso con Esc", png is not None and bool(clic)
          and tasti == ["esc"], f"({clic}, {tasti})")
    check("e la pagina è la 337, intera", png is not None and Image.open(io.BytesIO(png)).size[0] < 1000)
    scritte.clear()
    lettore().pagina("337")
    check("stessa pagina, schermo non toccato: niente da sfogliare", scritte == [], f"({scritte})")
    lettore().pagina("336")
    check("la 336 non è sullo schermo solo perché c'è la 337: si sfoglia", scritte == ["336"], f"({scritte})")

    L.dimentica()
    titolo["ora"] = "HUB Young - Come noi"
    try:
        lettore().pagina("337")
        check("titolo della finestra sbagliato: si ferma", False)
    except L.LettoreError as e:
        check("titolo della finestra sbagliato: si ferma e lo dice", "«Come noi» invece di «Il nuovo Codex" in str(e)
              and L._RICORDO == {}, f"({e})")
    titolo["ora"] = "HUB Young"
    check("titolo non ancora aggiornato: non ferma niente", lettore().pagina("337") is not None)
    titolo["ora"] = "HUB Young - Il nuovo Codex - Esercizi 1"

    # L'ultima pagina: il lettore e' gia' li', e dopo non c'e' niente.
    esiti = {"464": ["ferma", "cambiata"], "466": ["ferma"], "462": ["cambiata"]}
    fatte: list[str] = []
    fondo = L.Lettore("latino", libro=CODEX)
    fondo._scrivi = lambda h, n: fatte.append(str(n)) or (esiti[str(n)].pop(0) if len(esiti[str(n)]) > 1  # type: ignore[method-assign]
                                                           else esiti[str(n)][0])
    try:
        arrivata = fondo._vai(FINTA, "464")
    except L.LettoreError as e:
        arrivata = str(e)
    check("l'ultima pagina si raggiunge anche senza una pagina dopo", arrivata == "cambiata"
          and fatte == ["464", "466", "462", "464"], f"({arrivata}, {fatte})")
    esiti = {"470": ["ferma"], "472": ["ferma"], "468": ["cambiata"]}
    fatte.clear()
    try:
        fondo._vai(FINTA, "470")
        check("una pagina che non c'è: errore", False)
    except L.LettoreError as e:
        check("una pagina che non c'è resta un errore", "non va a pagina 470" in str(e), f"({fatte})")
finally:
    for n, v in veri_l.items():
        setattr(L, n, v)
    win32gui.GetWindowRect, win32gui.GetForegroundWindow, win32gui.GetWindowText, pyautogui.press = veri_w  # type: ignore[assignment]
    L.dimentica()

print("\n── Il lavoro: leggere, svolgere, scrivere ──")
voce = {"numero": "1", "testo": "Bona praecepta magister discipulis **det**!",
        "risposta": "Il maestro **dia** agli scolari buoni precetti!",
        "spiegazione": "det è congiuntivo presente di do, dare: qui esortativo."}
richieste: list[dict[str, Any]] = []


def finto_chiedi(motore: str, parti: list[Any], schema: Any, forma: str, temperatura: float, veloce: bool,
                 alta_risoluzione: bool = False, paziente: bool = True, lungo: bool = False) -> dict[str, Any]:
    immagini = [p for p in parti if isinstance(p, bytes)]
    testo = parti[-1]
    richieste.append({"immagini": immagini, "testo": testo, "veloce": veloce, "lungo": lungo})
    if testo.startswith("Svolgi"):
        return {"esercizi": [{"numero": "1", "metodo": "Il congiuntivo esortativo.",
                              "voci": [voce, {**voce, "numero": "2", "testo": "Ex urbe mali cives **expellantur**!",
                                              "risposta": "Siano **cacciati** dalla città i cittadini disonesti!"}]}]}
    pagina = immagini[0].decode()
    if pagina == "pag-337":
        return {"pagina_visibile": "337", "non_trovati": ["9"], "esercizi": [
            {"numero": "1", "consegna": "Completa le seguenti frasi, traducendo i verbi evidenziati.",
             "metodo": "Allena il congiuntivo esortativo.", "completo": True, "dubbi": "",
             "voci": [voce, {"numero": "2", "testo": "Ex urbe mali cives **expellantur**!", "risposta": ""}]}]}
    if pagina == "pag-340" and len(immagini) == 1:
        return {"pagina_visibile": "340", "non_trovati": [], "esercizi": [
            {"numero": "1", "consegna": "Traduci in latino.", "metodo": "Il complemento di fine.", "completo": True,
             "voci": [{"numero": "1", "testo": "Vengo per imparare.", "risposta": "Venio **ut discam**.",
                       "spiegazione": "Finale con ut e il congiuntivo."}]},
            {"numero": "2", "consegna": "Traduci in latino.", "completo": False, "dubbi": "l'ultima riga è tagliata",
             "voci": [{"numero": "1", "testo": "I soldati vengono…", "risposta": "Milites veniunt…"}]}]}
    if pagina == "pag-340":
        return {"pagina_visibile": "340", "non_trovati": [], "esercizi": [
            {"numero": "2", "consegna": "Traduci in latino.", "completo": True, "dubbi": "",
             "voci": [{"numero": "1", "testo": "I soldati vengono in aiuto.",
                       "risposta": "Milites **auxilio** veniunt.", "spiegazione": "Dativo di fine."}]}]}
    raise AssertionError(f"pagina inattesa {pagina}")


vera_chiedi = CL.chiedi_json
CL.chiedi_json = finto_chiedi  # type: ignore[assignment]
fotografate: list[str] = []


def fotografo(pagina: str) -> bytes | None:
    fotografate.append(pagina)
    if pagina == "465":
        raise L.LettoreError("non va a pagina 465")
    return f"pag-{pagina}".encode()


avvisi: list[str] = []
schermo_libero: list[bool] = []
try:
    percorso, riassunto = CL.svolgi(LUNEDI_28.replace("esercizio 1 pag 337", "esercizio 1, 9 pag 337"), "latino",
                                    date(2026, 9, 28), fotografo, cartella=CARTELLA_FILE, a_voce=avvisi.append,
                                    libro="Il nuovo Codex - Esercizi 1",
                                    fine_schermo=lambda: schermo_libero.append(True))
    check("fotografate le pagine della consegna e le seguenti, una volta", fotografate == ["337", "340", "338", "341"],
          f"({fotografate})")
    check("lo schermo si libera prima di aspettare il modello, e lo si dice", schermo_libero == [True]
          and any("puoi usare di nuovo il computer" in a for a in avvisi), f"({avvisi})")
    prime = [r for r in richieste if not r["testo"].startswith("Svolgi")]
    check("ogni pagina si legge da sola, e con il ragionamento lungo", len(prime[0]["immagini"]) == 1
          and not prime[0]["veloce"] and "prendi SOLO quelli della pagina 337" in prime[0]["testo"]
          and "dall'italiano" in prime[0]["testo"])
    # Il primo giro vero: il tetto di 30 s tagliava il modello migliore, e
    # la pagina 340 l'ha svolta flash-lite con due errori.
    check("e senza il tetto corto sui primi modelli, anche per finire le frasi",
          all(r["lungo"] for r in richieste), f"({[r['lungo'] for r in richieste]})")
    # "dall'italiano" a pag 340 era la sezione "Ripasso della sintassi
    # italiana", non una traduzione in latino: la richiesta non lo deve
    # dare per scontato.
    richiesta = " ".join(prime[0]["testo"].split())
    check("«dall'italiano» indica una sezione, non per forza una traduzione", "vuol dire tradurre" not in richiesta
          and "Ripasso della sintassi italiana" in richiesta)
    seconde = [r for r in prime if len(r["immagini"]) == 2]
    check("l'esercizio che continua si rilegge con la pagina dopo", len(seconde) == 1
          and seconde[0]["immagini"][1] == b"pag-341" and "serve SOLO a finire" in seconde[0]["testo"])
    # Nel Codex la numerazione ricomincia a ogni pagina: l'esercizio 2
    # della 341 e' un altro compito, e il modello deve saperlo.
    check("e non prende gli esercizi che cominciano lì", " ".join(seconde[0]["testo"].split()).count(
        "Non prendere esercizi che cominciano nella pagina 341") == 1)
    svolte = [r for r in richieste if r["testo"].startswith("Svolgi")]
    check("la frase senza risposta si richiede, una volta", len(svolte) == 1 and "Esercizio 1 (pagina 337)"
          in svolte[0]["testo"] and "expellantur" in svolte[0]["testo"])
    check("il 9 non c'era a pag 337: non trovato, e non cercato nella 338", "9: Non l'ho trovato a pagina 337"
          in riassunto and not any(r["immagini"][0] == b"pag-338" for r in prime), f"({riassunto[:300]})")
    check("il riassunto dice quanti, e che il latino va riletto", riassunto.startswith(
        "Ho svolto 3 esercizi di latino su 4") and "non c'è un controllo automatico" in riassunto)
    check("e che c'è anche da studiare, con le pagine", "anche da studiare (pagine 337, 340, 341)" in riassunto)
    check("e in coda come spiegarli, il neretto fra virgolette", "Per spiegarli, se l'utente lo chiede:" in riassunto
          and "Esercizio 1 (pagina 337): Il congiuntivo esortativo. Risposte: 1. Il maestro «dia» agli scolari"
          in riassunto and "**" not in riassunto.split("Per spiegarli")[1], f"({riassunto[-400:]})")
    check("i file: Word e PDF accanto", percorso.exists() and percorso.name == "2026-09-28 Latino.docx"
          and percorso.with_suffix(".pdf").exists() and percorso.with_suffix(".pdf").stat().st_size > 2000)
    from docx import Document

    doc = Document(str(percorso))
    testi = [p.text for p in doc.paragraphs]
    neretti = [r.text for p in doc.paragraphs for r in p.runs if r.bold]
    check("nel Word: la frase, la risposta sotto, la spiegazione", "1. Bona praecepta magister discipulis det!" in testi
          and "→ Il maestro dia agli scolari buoni precetti!" in testi
          and "det è congiuntivo presente di do, dare: qui esortativo." in testi)
    check("le parole evidenziate in neretto, come sul libro", "det" in neretti and "dia" in neretti
          and "ut discam" in neretti, f"({neretti[:8]})")
    check("il Word dice che non c'è controllo automatico, e il come si ragiona", any(
        t.startswith("Traduzioni e analisi scritte da Gemini") for t in testi)
        and "Come si ragiona: Il complemento di fine." in testi)
    check("l'esercizio non trovato è nel file, con il perché", any("in questo libro ogni pagina ricomincia" in t
                                                                    for t in testi))

    # La pagina sbagliata si ferma, come per la matematica.
    richieste.clear()
    try:
        CL.svolgi("esercizio 1 pag 336", "latino", None, lambda p: b"pag-337", cartella=CARTELLA_FILE)
        check("la fotografia di un'altra pagina: si ferma", False)
    except C.CompitiError as e:
        check("la fotografia di un'altra pagina: si ferma", "mostra pagina 337, non 336" in str(e), f"({e})")
finally:
    CL.chiedi_json = vera_chiedi  # type: ignore[assignment]

# chiedi_json passa "lungo" a genera solo quando serve: le prove che
# sostituiscono genera con una funzione senza quel parametro restano buone.
chiamate_genera: list[dict[str, Any]] = []
vera_genera = C.genera
C.genera = lambda contenuto, config=None, **altro: chiamate_genera.append(altro) or "{}"  # type: ignore[assignment]
try:
    C.chiedi_json("gemini", ["x"], CL._schema_soluzioni, "", 0.0, veloce=True, lungo=True)
    C.chiedi_json("gemini", ["x"], CL._schema_soluzioni, "", 0.0, veloce=True)
    check("chiedi_json: lungo arriva a genera, e senza non passa niente", chiamate_genera == [{"lungo": True}, {}],
          f"({chiamate_genera})")
finally:
    C.genera = vera_genera  # type: ignore[assignment]

check("il neretto: coppie di asterischi, e quelli spaiati si tolgono", C.con_neretto("a **b** c") == [
    ("a ", False), ("b", True), (" c", False)] and C.con_neretto("a **b c") == [("a b c", False)])

print("\n── compiti_libro manda il latino qui ──")
chiamate: list[str] = []
vero_cl, vero_c, vera_pre, vero_lettore = CL.svolgi, C.svolgi, C._precarica, L.Lettore
precaricati: list[Any] = []


class LettoreFinto:
    def __init__(self, *a: Any, **k: Any) -> None:
        pass

    def pagina(self, numero: Any) -> bytes | None:
        return None


CL.svolgi = lambda *a, **k: chiamate.append("latino") or (CARTELLA_FILE / "x.docx", "fatto latino")  # type: ignore[assignment]
C.svolgi = lambda *a, **k: chiamate.append("matematica") or (CARTELLA_FILE / "y.docx", "fatto mate")  # type: ignore[assignment]
C._precarica = lambda *moduli: precaricati.append(moduli)  # type: ignore[assignment]
L.Lettore = LettoreFinto  # type: ignore[assignment,misc]
try:
    fatto = C.esegui(C.Preparato("latino", LUNEDI_28, date(2026, 9, 28), 3, "gemini", CODEX))
    check("latino: il lavoro del latino, senza caricare SymPy", fatto == "fatto latino" and chiamate == ["latino"]
          and precaricati == [(("docx", "fpdf"),)], f"({chiamate}, {precaricati})")
    chiamate.clear()
    precaricati.clear()
    fatto = C.esegui(C.Preparato("matematica", "pag 1193 n 540", None, 1, "gemini", B.per_id("matematica_blu_2")))
    check("matematica: come prima", fatto == "fatto mate" and chiamate == ["matematica"] and precaricati == [()])
finally:
    CL.svolgi, C.svolgi, C._precarica, L.Lettore = vero_cl, vero_c, vera_pre, vero_lettore  # type: ignore[assignment,misc]

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
