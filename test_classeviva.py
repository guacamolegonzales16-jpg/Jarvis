"""
test_classeviva.py
-------------------
Verifica il registro ClasseViva senza entrare in nessun registro vero: il
server e' finto (httpx.MockTransport), ma le chiamate passano dallo stesso
percorso reale — intestazioni dell'app, login, token, rinnovo, errori.

Le cose che si provano qui sono quelle che a occhio non si vedono: che un
voto blu non entri nella media, che "italiano" trovi "LINGUA E LETTERATURA
ITALIANA", che un token scaduto si rinnovi da solo invece di far dire a
V.O.I.D. "password sbagliata", e che la password non finisca mai in un
messaggio letto ad alta voce.

Uso:
    python test_classeviva.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

import actions.classeviva_control as CV
from core.console import assicura_utf8

# Prima di qualunque chiamata: gli accessi finti non finiscono nello stato
# vero degli accessi, ne' nel registro dei rifiuti (vedi CLAUDE.md, "un test
# non scrive mai...").
_PROVE = Path(tempfile.mkdtemp(prefix="void-classeviva-"))
CV.ACCESSI = _PROVE / "classeviva_accesso.json"
CV.REGISTRO_RIFIUTI = _PROVE / "classeviva.log"

# Prima di qualunque print: i messaggi hanno emoji.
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


def titolo(t: str) -> None:
    print(f"\n── {t} " + "─" * max(0, 56 - len(t)))


PASSWORD = "Segretissima!42"
OGGI = date.today()


def g(n: int) -> str:
    return (OGGI + timedelta(days=n)).isoformat()


VOTI = [
    {"evtId": 1, "subjectDesc": "MATEMATICA", "evtDate": g(-10), "decimalValue": 5.0,
     "displayValue": "5", "color": "red", "canceled": False, "periodPos": 1,
     "componentDesc": "Scritto", "weightFactor": 1, "notesForFamily": ""},
    {"evtId": 2, "subjectDesc": "MATEMATICA", "evtDate": g(-3), "decimalValue": 8.25,
     "displayValue": "8+", "color": "green", "canceled": False, "periodPos": 1,
     "componentDesc": "Orale", "weightFactor": 1,
     "notesForFamily": "<b>Ottima</b> interrogazione &amp; esposizione"},
    # Blu: il docente l'ha segnato come non conteggiato.
    {"evtId": 3, "subjectDesc": "MATEMATICA", "evtDate": g(-1), "decimalValue": 2.0,
     "displayValue": "2", "color": "blue", "canceled": False, "periodPos": 1,
     "componentDesc": "Pratico", "weightFactor": 1},
    # Annullato: non deve comparire da nessuna parte.
    {"evtId": 4, "subjectDesc": "MATEMATICA", "evtDate": g(-2), "decimalValue": 1.0,
     "displayValue": "1", "color": "red", "canceled": True, "periodPos": 1,
     "componentDesc": "Scritto", "weightFactor": 1},
    {"evtId": 5, "subjectDesc": "LINGUA E LETTERATURA ITALIANA", "evtDate": g(-5),
     "decimalValue": 6.0, "displayValue": "6", "color": "green", "canceled": False,
     "periodPos": 1, "componentDesc": "Scritto", "weightFactor": 2},
    {"evtId": 6, "subjectDesc": "LINGUA E LETTERATURA ITALIANA", "evtDate": g(-4),
     "decimalValue": 9.0, "displayValue": "9", "color": "green", "canceled": False,
     "periodPos": 2, "componentDesc": "Orale", "weightFactor": 1},
    {"evtId": 7, "subjectDesc": "SCIENZE MOTORIE E SPORTIVE", "evtDate": g(-6),
     "decimalValue": None, "displayValue": "ottimo", "color": "blue", "canceled": False,
     "periodPos": 1, "componentDesc": "", "weightFactor": 1},
]

AGENDA = [
    {"evtId": 10, "evtCode": "AGHW", "evtDatetimeBegin": f"{g(1)}T08:00:00+02:00",
     "subjectDesc": "MATEMATICA", "notes": "Esercizi 4-12 pag. 88", "authorName": "ROSSI MARIO"},
    {"evtId": 11, "evtCode": "AGNT", "evtDatetimeBegin": f"{g(3)}T09:00:00+02:00",
     "subjectDesc": "LINGUA INGLESE", "notes": "Verifica scritta unità 3", "authorName": "BIANCHI ANNA"},
    {"evtId": 12, "evtCode": "AGHW", "evtDatetimeBegin": f"{g(3)}T10:00:00+02:00",
     "subjectDesc": "STORIA", "notes": "Studiare cap. 5", "authorName": "VERDI LUCA"},
    {"evtId": 13, "evtCode": "AGNT", "evtDatetimeBegin": f"{g(2)}T08:00:00+02:00",
     "subjectDesc": None, "notes": "Uscita didattica al museo", "authorName": "PRESIDENZA"},
    # Fuori dall'intervallo chiesto: il server finto la manda lo stesso,
    # come a volte fa quello vero con gli eventi a cavallo.
    {"evtId": 14, "evtCode": "AGHW", "evtDatetimeBegin": f"{g(40)}T08:00:00+02:00",
     "subjectDesc": "FISICA", "notes": "Relazione laboratorio", "authorName": "NERI"},
    # Come li scrivono i docenti che usano Didattica: nell'agenda solo il
    # rimando, il testo vero sta in /homeworks (visto sul registro vero).
    {"evtId": 15, "evtCode": "AGHW", "evtDatetimeBegin": f"{g(2)}T08:00:00+02:00",
     "subjectDesc": "LINGUA E LETTERATURA ITALIANA", "homeworkId": 555,
     "notes": "MANGANO GABRIELLA - Compiti inseriti in Didattica", "authorName": "MANGANO GABRIELLA"},
    {"evtId": 16, "evtCode": "AGHW", "evtDatetimeBegin": f"{g(4)}T08:00:00+02:00",
     "subjectDesc": "FISICA", "homeworkId": 556,
     "notes": "COPPOLA SILVANA - Compiti inseriti in Didattica", "authorName": "COPPOLA SILVANA"},
]

COMPITI = [
    {"evtId": 555, "evtCode": "NEWDC", "homeworkDesc": "Leggere il canto V dell'Inferno e fare la parafrasi",
     "homeworkDone": False, "assignmentDate": g(0), "expiryDate": g(2), "subjectDesc": "ITALIANO",
     "teacherFiles": [], "teacherLinks": []},
    {"evtId": 556, "evtCode": "NEWDC", "homeworkDesc": "Prepararsi alla verifica sui vettori: pag. 40 n. 1-9",
     "homeworkDone": True, "assignmentDate": g(0), "expiryDate": g(4), "subjectDesc": "FISICA",
     "teacherFiles": [{"id": 1}, {"id": 2}], "teacherLinks": [{"url": "x"}]},
    # Un compito che non e' nell'agenda chiesta: non deve comparire.
    {"evtId": 999, "evtCode": "NEWDC", "homeworkDesc": "Compito di un altro periodo",
     "homeworkDone": False, "assignmentDate": g(-30), "expiryDate": g(-25), "subjectDesc": "STORIA",
     "teacherFiles": [], "teacherLinks": []},
    # Solo nella sezione Compiti, niente in agenda: e' cosi' che li scrivono
    # quasi tutti i docenti (registro vero, 2026-09-24: agenda della
    # settimana vuota, compiti tutti qui). Stesse chiavi del registro vero.
    {"evtId": 777, "evtCode": "NEWDC", "teacherId": 111, "teacherName": "ROSSI MARIO",
     "homeworkDesc": "Esercizi pag 1182 n 340, pag 1184 n 369", "homeworkDone": False,
     "assignmentDate": g(-2), "assignmentTime": None, "expiryDate": g(1), "expiryTime": None,
     "subjectId": 222, "subjectDesc": "MATEMATICA", "teacherFiles": [], "teacherLinks": [],
     "studentFiles": [], "correctedFiles": []},
    # Scritto uguale anche in agenda (evento 12), senza collegamento: non
    # si deve sentire due volte.
    {"evtId": 778, "evtCode": "NEWDC", "homeworkDesc": "Studiare  cap. 5", "homeworkDone": False,
     "assignmentDate": g(0), "expiryDate": g(3), "subjectDesc": "STORIA",
     "teacherFiles": [], "teacherLinks": []},
]


class Registro:
    """Il server finto. Conta le chiamate per poter dire cosa è successo."""

    def __init__(self) -> None:
        self.login = 0
        self.richieste: list[httpx.Request] = []
        self.token_valido = "tok-1"
        self.scadenza = datetime.now().astimezone() + timedelta(hours=2)
        self.rifiuta_token_una_volta = False
        self.errore_server = False
        self.caduto = False
        self.choices = False
        self.compiti_rotti = False
        self.agenda_vuota = False
        # Il registro vero, a volte: la password giusta respinta per qualche
        # minuto con la stessa risposta di una sbagliata.
        self.respingi = False
        self.troppe = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.richieste.append(req)
        if self.caduto:
            raise httpx.ConnectError("rete giù", request=req)
        if req.headers.get("Z-Dev-Apikey") != CV.INTESTAZIONI["Z-Dev-Apikey"]:
            return httpx.Response(400, json={"error": "202:CvvRestApi/apikey.2: Z-Dev-Apikey"})
        if self.errore_server:
            return httpx.Response(503, text="Service Unavailable")
        percorso = req.url.path
        if percorso.endswith("/auth/login"):
            corpo = json.loads(req.content)
            if self.troppe:
                return httpx.Response(429, json={"statusCode": 429, "error": "Too Many Requests"})
            if corpo["pass"] != PASSWORD or self.respingi:
                return httpx.Response(422, json={"statusCode": 422,
                                                 "error": "251:CvvRestApi/authentication failed",
                                                 "info": "WrongCredentials:r"})
            if self.choices and not corpo["ident"]:
                return httpx.Response(200, json={"requestedAction": "C", "choices": [
                    {"cid": "a", "ident": "G7654321Y", "name": "Genitore", "school": "Liceo"},
                    {"cid": "b", "ident": "S1234567X", "name": "Studente", "school": "Liceo"}]})
            self.login += 1
            self.token_valido = f"tok-{self.login}"
            return httpx.Response(200, json={
                "ident": corpo["ident"] or "S1234567X", "firstName": "MARIO",
                "lastName": "ROSSI", "token": self.token_valido,
                "expire": self.scadenza.isoformat()})
        if req.headers.get("Z-Auth-Token") != self.token_valido:
            return httpx.Response(401, json={"error": "auth token expired"})
        if self.rifiuta_token_una_volta:
            self.rifiuta_token_una_volta = False
            self.token_valido = "revocato"
            return httpx.Response(401, json={"error": "auth token expired"})
        if not percorso.startswith("/rest/v1/students/1234567/"):
            return httpx.Response(404, json={"error": "studente sbagliato"})
        if percorso.endswith("/grades"):
            return httpx.Response(200, json={"grades": VOTI})
        if "/agenda/all/" in percorso:
            return httpx.Response(200, json={"agenda": [] if self.agenda_vuota else AGENDA})
        if percorso.endswith("/homeworks"):
            if self.compiti_rotti:
                return httpx.Response(500, text="errore")
            return httpx.Response(200, json={"items": COMPITI})
        return httpx.Response(404)


cfg: dict[str, Any] = {"classeviva_user": "S1234567X", "classeviva_password": PASSWORD}
CV.get_config = lambda: dict(cfg)  # type: ignore[assignment]


def nuovo_registro() -> Registro:
    r = Registro()
    CV._trasporto = httpx.MockTransport(r)
    CV._dimentica_sessione()
    return r


def tool(**args: Any) -> str:
    return CV.classeviva_control(parameters=args)


uscite: list[str] = []


def detto(**args: Any) -> str:
    """Come tool(), ma tiene tutto quello che V.O.I.D. potrebbe leggere."""
    testo = tool(**args)
    uscite.append(testo)
    return testo


# ══════════════════════════════════════════════════════════════════════
titolo("1. Materie dette a voce")
casi = [("matematica", "MATEMATICA", True), ("mate", "MATEMATICA", True),
        ("italiano", "LINGUA E LETTERATURA ITALIANA", True),
        ("inglese", "LINGUA INGLESE", True),
        ("ginnastica", "SCIENZE MOTORIE E SPORTIVE", True),
        ("educazione fisica", "SCIENZE MOTORIE E SPORTIVE", True),
        ("religione", "RELIGIONE CATTOLICA", True),
        ("storia", "STORIA DELL'ARTE", True),
        ("storia", "MATEMATICA", False),
        ("fisica", "MATEMATICA", False),
        ("italiano", "LINGUA INGLESE", False),
        ("scienze", "SCIENZE NATURALI", True)]
for richiesta, registro, atteso in casi:
    check(f"«{richiesta}» {'trova' if atteso else 'non trova'} {registro}",
          CV.materia_corrisponde(richiesta, registro) is atteso)
check("materia vuota = tutte", CV.materia_corrisponde("", "QUALSIASI"))
check("le maiuscole diventano leggibili",
      CV.nome_materia("LINGUA E LETTERATURA ITALIANA") == "Lingua e letteratura italiana")


# ══════════════════════════════════════════════════════════════════════
titolo("2. Medie")
m = CV.media([v for v in VOTI if v["subjectDesc"] == "MATEMATICA"])
check("matematica: 5 e 8,25 — il blu e l'annullato fuori", m is not None and abs(m - 6.625) < 1e-9,
      f"({m})")
m = CV.media([v for v in VOTI if "ITALIANA" in v["subjectDesc"]])
check("italiano: il 6 con peso 2 conta due volte", m is not None and abs(m - 7.0) < 1e-9, f"({m})")
check("un giudizio senza numero non fa media",
      CV.media([VOTI[6]]) is None)
check("numeri all'italiana", CV._numero(6.625) == "6,63" and CV._numero(7.0) == "7")


# ══════════════════════════════════════════════════════════════════════
titolo("3. Date")
check("oggi e domani a parole", CV.giorno_detto(OGGI) == "oggi"
      and CV.giorno_detto(OGGI + timedelta(days=1)) == "domani")
check("una data lontana col giorno della settimana",
      CV.giorno_detto(date(2026, 9, 21), oggi=date(2026, 9, 14)) == "lunedì 21 settembre")
check("'domani' passato dal modello", CV.data_richiesta("domani") == OGGI + timedelta(days=1))
i, f = CV._intervallo("", "", "")
check("senza date: i prossimi 7 giorni", i == OGGI and f == OGGI + timedelta(days=7))
i, f = CV._intervallo(g(1), g(1), "")
check("dal=al: un giorno solo", i == f == OGGI + timedelta(days=1))
i, f = CV._intervallo("", "", 1000)
check("intervallo troppo lungo: tagliato", (f - i).days == CV.GIORNI_MASSIMI)


# ══════════════════════════════════════════════════════════════════════
titolo("4. Login e sessione")
reg = nuovo_registro()
out = detto(action="voti")
login_req = reg.richieste[0]
check("il login porta le intestazioni dell'app",
      login_req.headers.get("User-Agent", "").startswith("CVVS/")
      and login_req.headers.get("Z-Dev-Apikey") == CV.INTESTAZIONI["Z-Dev-Apikey"])
check("negli indirizzi va il numero dell'ident, senza lettere",
      any("/students/1234567/grades" in r.url.path for r in reg.richieste))
detto(action="medie")
detto(action="compiti")
check("tre richieste, un login solo: il token si riusa", reg.login == 1, f"(login {reg.login})")

reg.rifiuta_token_una_volta = True
out = detto(action="voti")
check("token revocato: si rientra da soli", "Matematica" in out and reg.login == 2,
      f"(login {reg.login})")

reg = nuovo_registro()
reg.scadenza = datetime.now().astimezone() + timedelta(minutes=2)
detto(action="voti")
detto(action="voti")
check("token in scadenza: rinnovato prima di usarlo", reg.login == 2, f"(login {reg.login})")

reg = nuovo_registro()
reg.choices = True
out = detto(action="voti")
check("account con più profili: prende lo studente", "Matematica" in out and reg.login == 1)
login_scelto = [json.loads(r.content) for r in reg.richieste if r.url.path.endswith("/auth/login")]
check("e rifà il login con quell'ident", login_scelto[-1]["ident"] == "S1234567X")
check("il profilo preferito vince",
      CV.scegli_profilo([{"ident": "S1"}, {"ident": "S2"}], "s2") == {"ident": "S2"})


# ══════════════════════════════════════════════════════════════════════
titolo("5. Voti")
reg = nuovo_registro()
out = detto(action="voti")
righe = [r for r in out.splitlines() if r.startswith("- ")]
check("il più recente per primo", "ieri" in righe[0] and "Matematica" in righe[0], f"({righe[0]})")
check("l'annullato non compare", "1 (" not in out and ": 1" not in out)
check("il blu compare, ma detto che non fa media", "2 (pratico, non fa media)" in out)
check("l'insufficienza è segnata", "5 (scritto, insufficiente)" in out)
check("la nota del docente senza HTML",
      "Ottima interrogazione & esposizione" in out and "<b>" not in out)
out = detto(action="voti", materia="italiano")
check("filtro per materia", "Lingua e letteratura italiana" in out and "Matematica" not in out)
out = detto(action="voti", materia="italiano", periodo="primo quadrimestre")
check("filtro per periodo", out.count("\n- ") == 1 and ": 6 " in out, f"({out!r})")
out = detto(action="voti", materia="latino")
check("materia senza voti: dice quali ci sono", "latino" in out and "Matematica" in out)
out = detto(action="voti", quanti=2)
check("quanti=2: due righe, e dice quanti erano", out.count("\n- ") == 2 and "2 su 6" in out, f"({out.splitlines()[0]})")


# ══════════════════════════════════════════════════════════════════════
titolo("6. Medie dal tool")
out = detto(action="medie")
check("media di matematica", "Matematica: 6,63 (insufficiente)" not in out
      and "Matematica: 6,63, su 2 voti" in out, f"({out!r})")
check("media di italiano pesata", "Lingua e letteratura italiana: 7, su 2 voti" in out)
check("la materia senza voti numerici lo dice", "Scienze motorie e sportive: nessun voto che faccia media" in out)
check("media generale", "Media generale (media delle medie): 6,81" in out)
check("avverte che è calcolata", "possono differire" in out)


# ══════════════════════════════════════════════════════════════════════
titolo("7. Compiti, verifiche, agenda")
reg = nuovo_registro()
out = detto(action="compiti")
check("compiti della settimana", "Esercizi 4-12 pag. 88" in out and "Studiare cap. 5" in out)
check("le annotazioni non sono compiti", "Verifica scritta" not in out and "museo" not in out)
check("fuori intervallo: scartato", "Relazione laboratorio" not in out)
check("raggruppati per giorno", "Domani:" in out)
agenda_req = [r for r in reg.richieste if "/agenda/all/" in r.url.path][-1]
atteso = f"/agenda/all/{OGGI:%Y%m%d}/{OGGI + timedelta(days=7):%Y%m%d}"
check("date nell'indirizzo in AAAAMMGG", agenda_req.url.path.endswith(atteso), f"({agenda_req.url.path})")

out = detto(action="compiti", dal="domani", al="domani")
check("per domani: solo quelli di domani",
      "Matematica" in out and "Storia" not in out and "per domani" in out)
out = detto(action="compiti", materia="storia")
check("compiti per materia", "Studiare cap. 5" in out and "Esercizi" not in out)
out = detto(action="compiti", dal=g(20), al=g(25))
check("nessun compito: detto chiaro", out.startswith("Nel registro non ci sono compiti"), f"({out})")
out = detto(action="verifiche")
check("verifiche: trovate nel testo delle annotazioni",
      "Verifica scritta unità 3" in out and "Esercizi" not in out and "museo" not in out)
out = detto(action="agenda")
check("agenda: tutto, con l'etichetta",
      "compito: Esercizi" in out and "annotazione: Uscita didattica" in out)
check("annotazione senza materia: si dice chi l'ha scritta", "Presidenza" in out)
for testo, atteso in (("Verifica scritta unità 3", True), ("Interrogazioni di storia", True),
                      ("Compito in classe di latino", True), ("Prova di realtà", True),
                      ("Test d'ingresso", True), ("Leggere il testo a pag. 12", False),
                      ("Chi è assente riprova lunedì", False), ("Approvazione del PDP", False)):
    check(f"«{testo}» {'è' if atteso else 'non è'} una verifica",
          CV.e_verifica({"notes": testo}) is atteso)


# ══════════════════════════════════════════════════════════════════════
titolo("7b. Compiti scritti in Didattica")
# Il guasto vero: "mi dice che ci sono compiti e di che materia, ma non
# cosa c'e' scritto". Nell'agenda c'era solo il rimando.
reg = nuovo_registro()
out = detto(action="compiti")
check("la consegna vera al posto del rimando",
      "Leggere il canto V dell'Inferno e fare la parafrasi" in out
      and "Compiti inseriti in Didattica" not in out, f"({out!r})")
check("un compito fuori dall'agenda chiesta non compare", "altro periodo" not in out)
check("gia' fatto: detto", "vettori: pag. 40 n. 1-9 (il docente ha allegato 2 file e 1 link" in out
      and "(già segnato come fatto)" in out)
check("i compiti scritti in agenda restano come prima", "Esercizi 4-12 pag. 88" in out)
richieste_compiti = [r for r in reg.richieste if r.url.path.endswith("/homeworks")]
check("una richiesta sola a /homeworks", len(richieste_compiti) == 1, f"({len(richieste_compiti)})")

reg = nuovo_registro()
out = detto(action="compiti", dal="domani", al="domani")
check("la sezione Compiti si legge anche se l'agenda non ci rimanda",
      any(r.url.path.endswith("/homeworks") for r in reg.richieste))
check("un giorno solo: niente 'Domani:' ripetuto", "Domani:" not in out and "per domani" in out, f"({out!r})")

reg = nuovo_registro()
reg.compiti_rotti = True
out = detto(action="compiti")
check("/homeworks guasto: resta il rimando, senza errori",
      "Compiti inseriti in Didattica" in out and "Esercizi 4-12" in out and "errore" not in out.lower())
check("/homeworks guasto: dice che potrebbero mancarne", "potrebbero mancarne" in out, f"({out!r})")

reg = nuovo_registro()
out = detto(action="verifiche")
check("una verifica scritta nella consegna si trova", "verifica sui vettori" in out, f"({out!r})")
out = detto(action="compiti", materia="italiano")
check("filtro per materia anche sui compiti in Didattica", "canto V" in out and "vettori" not in out)


# ══════════════════════════════════════════════════════════════════════
titolo("7c. Compiti solo nella sezione Compiti")
# Il guasto vero, del 2026-09-24: "per domani non ci sono compiti", e
# nell'agenda era davvero cosi'. I compiti per domani stavano tutti nella
# sezione Compiti, che si leggeva solo se l'agenda ci rimandava.
reg = nuovo_registro()
reg.agenda_vuota = True
out = detto(action="compiti", dal="domani", al="domani")
check("agenda vuota: i compiti per domani si trovano lo stesso",
      "Esercizi pag 1182 n 340, pag 1184 n 369" in out and not out.startswith("Nel registro non ci sono"),
      f"({out!r})")
check("con la materia di chi li ha scritti", "Matematica — Esercizi pag 1182" in out, f"({out!r})")
check("nel giorno della scadenza, non in quello dell'assegnazione",
      detto(action="compiti", dal=g(-2), al=g(-2)).startswith("Nel registro non ci sono compiti"))
out = detto(action="compiti")
check("la settimana: agenda vuota, compiti tutti dalla sezione",
      "canto V" in out and "vettori" in out and "Esercizi pag 1182" in out and "Studiare cap. 5" in out,
      f"({out!r})")
check("e nell'agenda completa hanno l'etichetta di compito",
      "compito: Esercizi pag 1182" in detto(action="agenda"))
check("filtro per materia", "Esercizi pag 1182" not in detto(action="compiti", materia="italiano"))

reg = nuovo_registro()
out = detto(action="compiti")
check("agenda piena: si aggiungono quelli che in agenda non ci sono", "Esercizi pag 1182" in out, f"({out!r})")
check("quello scritto uguale in agenda e nella sezione si dice una volta",
      out.count("cap. 5") == 1, f"({out.count('cap. 5')} volte)")
check("quelli collegati all'agenda non si ripetono", out.count("canto V") == 1 and out.count("vettori") == 1)

reg = nuovo_registro()
reg.agenda_vuota = True
reg.compiti_rotti = True
out = detto(action="compiti", dal="domani", al="domani")
check("sezione Compiti guasta: non dice «non ci sono compiti»",
      not out.startswith("Nel registro non ci sono") and "non posso dire che non ce ne siano" in out
      and "errore" not in out.lower(), f"({out!r})")

# Collegamento in agenda fuori dai giorni chiesti, scadenza dentro: il
# compito c'e' una volta sola.
uniti = CV.unisci_compiti(
    [{"evtId": 1, "evtCode": "AGHW", "evtDatetimeBegin": f"{g(9)}T08:00:00", "homeworkId": 5}],
    [{"evtId": 5, "homeworkDesc": "Tema", "expiryDate": g(1), "subjectDesc": "ITALIANO"}],
    OGGI, OGGI + timedelta(days=7))
nei_giorni = [e for e in uniti if (d := CV._data(e.get("evtDatetimeBegin"))) and d <= OGGI + timedelta(days=7)]
check("collegato fuori intervallo: entra dalla sezione, una volta",
      len(nei_giorni) == 1 and nei_giorni[0].get("consegna") == "Tema", f"({uniti})")

# compiti_libro e studio_libro leggono le consegne dalla stessa strada.
import actions.compiti_libro as CL  # noqa: E402

reg = nuovo_registro()
reg.agenda_vuota = True
domani = OGGI + timedelta(days=1)
check("«fammi i compiti di matematica per domani» trova la consegna",
      CL.consegne_dal_registro("matematica", domani) == ["Esercizi pag 1182 n 340, pag 1184 n 369"])
reg.compiti_rotti = True
try:
    CL.consegne_dal_registro("matematica", domani)
    check("senza la sezione Compiti chiede la consegna, non dice «non ce ne sono»", False)
except CL.CompitiError as e:
    check("senza la sezione Compiti chiede la consegna, non dice «non ce ne sono»",
          "dimmi pagina e numeri" in str(e), f"({e})")

check("intervallo a cavallo dell'estate: parte dal 1° settembre",
      CV._intervallo("2026-08-25", "2026-09-20", "") == (date(2026, 9, 1), date(2026, 9, 20)))
check("anche l'anno dopo", CV._intervallo("2027-08-30", "2027-09-03", "")[0] == date(2027, 9, 1))
check("un intervallo dentro l'anno resta com'è",
      CV._intervallo("2026-10-01", "2026-10-05", "") == (date(2026, 10, 1), date(2026, 10, 5)))


# ══════════════════════════════════════════════════════════════════════
titolo("8. Quando va storto")
reg = nuovo_registro()
cfg["classeviva_password"] = "sbagliata"
out = detto(action="voti")
check("password sbagliata: detto così", "rifiutato nome utente o password" in out, f"({out[:60]})")
cfg["classeviva_password"] = PASSWORD

reg = nuovo_registro()
reg.errore_server = True
out = detto(action="compiti")
check("server giù: manutenzione, non password", "manutenzione" in out and "password" not in out)

reg = nuovo_registro()
reg.caduto = True
out = detto(action="voti")
check("rete caduta: nessuna eccezione grezza", "non risponde" in out)

nuovo_registro()
out = detto(action="balla")
check("azione sconosciuta: elenca quelle vere", "voti, medie, compiti" in out)

salvate = dict(cfg)
cfg.clear()
out = detto(action="voti")
check("non collegato: indica lo script", "setup_classeviva.py" in out)
cfg.update(salvate)

check("la password non compare mai in quello che V.O.I.D. legge",
      all(PASSWORD not in u for u in uscite), f"({len(uscite)} risposte)")

reg = nuovo_registro()
st = CV.stato()
check("stato: entra e conta, anche i compiti della sezione Compiti",
      st["accesso"] and st["voti"] == len(VOTI) and st["compiti"] == 5, f"({st})")


# ══════════════════════════════════════════════════════════════════════
titolo("8b. Credenziali giuste respinte per qualche minuto")
# Il guasto vero, del 2026-09-19 e del 2026-09-28: al primo accesso del
# giorno il registro respinge con 422 la password con cui V.O.I.D. era
# entrato la sera prima, e cinque minuti dopo la riaccetta. V.O.I.D. diceva
# "le credenziali non vanno, rimettile", il setup le respingeva allo stesso
# modo, e intanto si riprovava due o tre volte per domanda.


def accessi(r: Registro) -> int:
    return sum(1 for q in r.richieste if q.url.path.endswith("/auth/login"))


def scadi_pausa(**altro: Any) -> None:
    d = CV._leggi_accessi()
    d["riprova_dopo"] = (datetime.now() - timedelta(seconds=1)).isoformat(timespec="seconds")
    d.update(altro)
    CV._scrivi_accessi(d)


def pausa_minuti(d: dict[str, Any]) -> float:
    a, b = CV._istante(d.get("respinto_alle")), CV._istante(d.get("riprova_dopo"))
    return (b - a).total_seconds() / 60 if a and b else -1


reg = nuovo_registro()
detto(action="voti")
check("un accesso riuscito si ricorda, senza la password",
      CV.ultimo_accesso_con("S1234567X", PASSWORD) is not None
      and PASSWORD not in CV.ACCESSI.read_text(encoding="utf-8"))

reg = nuovo_registro()
reg.respingi = True
out = detto(action="compiti")
check("respinte le stesse credenziali: dice che non è la password",
      out.startswith("NON È LA PASSWORD") and "sono entrato oggi alle" in out, f"({out[:90]})")
check("e di non farla reinserire, non di rilanciare il setup",
      "Non chiedere all'utente di reinserire" in out and "setup_classeviva" not in out)
check("un tentativo solo per tutta la domanda (compiti e agenda ne facevano due)",
      accessi(reg) == 1, f"({accessi(reg)})")
out = detto(action="voti")
check("nella pausa non si riprova: niente rete", accessi(reg) == 1 and out.startswith("NON È LA PASSWORD"))
check("e dice quando riprova", "riprovo alle" in out, f"({out[:160]})")
CV._dimentica_sessione()
check("la pausa vale anche dopo un riavvio",
      tool(action="medie").startswith("NON È LA PASSWORD") and accessi(reg) == 1)
try:
    CV._tutti_i_voti()
    aspetta_anche_i_voti = False
except CV.ClasseVivaError:
    aspetta_anche_i_voti = True
check("anche il controllo dei voti nuovi aspetta", aspetta_anche_i_voti and accessi(reg) == 1)
primo = CV._leggi_accessi()
scadi_pausa()
detto(action="voti")
secondo = CV._leggi_accessi()
check("finita la pausa si riprova, una volta", accessi(reg) == 2, f"({accessi(reg)})")
check("respinte di nuovo: la pausa si allunga, da 2 a 5 minuti",
      pausa_minuti(primo) == 2 and pausa_minuti(secondo) == 5 and secondo.get("rifiuti") == 2,
      f"({pausa_minuti(primo)}, {pausa_minuti(secondo)}, {secondo.get('rifiuti')})")
annotato = CV.REGISTRO_RIFIUTI.read_text(encoding="utf-8")
check("nel registro dei rifiuti c'è la risposta vera del server",
      "251:CvvRestApi/authentication failed" in annotato and "stato 422" in annotato
      and "erano entrate" in annotato)
check("e non c'è la password", PASSWORD not in annotato)
check("un gettone nella risposta non finisce nel registro",
      "segreto" not in CV._senza_token('{"token": "segreto", "tokenAP": "segreto2"}'))

cfg["classeviva_password"] = "cambiata-sul-sito"
out = detto(action="voti")
check("credenziali diverse non aspettano la pausa delle vecchie", accessi(reg) == 3, f"({accessi(reg)})")
check("e mai viste entrare: non si dice che non è la password",
      "NON È LA PASSWORD" not in out and "rifiutato nome utente o password" in out)
cfg["classeviva_password"] = PASSWORD

scadi_pausa(impronta_respinta=CV._impronta("S1234567X", PASSWORD), rifiuti=4,
            respinto_dal=(datetime.now() - timedelta(hours=13)).isoformat(timespec="seconds"))
out = detto(action="voti")
check("respinte da più di 12 ore: forse la password è cambiata davvero",
      "le respinge da" in out and "cambiata o è scaduta" in out, f"({out[-160:]})")
check("con la pausa più lunga", pausa_minuti(CV._leggi_accessi()) == 30)

reg.respingi = False
scadi_pausa()
out = detto(action="voti")
check("il registro torna: si entra, e il rifiuto si dimentica",
      "Matematica" in out and "respinto_alle" not in CV._leggi_accessi() and CV.in_pausa("S1234567X", PASSWORD) is None)

reg = nuovo_registro()
reg.troppe = True
out = detto(action="voti")
check("troppe richieste (429): detto così, e la password non c'entra",
      "troppe richieste" in out and "la password non c'entra" in out and CV.in_pausa("S1234567X", PASSWORD) is not None)
reg.troppe = False
scadi_pausa()

CV._scrivi_accessi({})
reg = nuovo_registro()
reg.respingi = True
out = detto(action="voti")
check("senza ricordo di accessi: le due strade, non «password sbagliata» e basta",
      "o la password è cambiata sul registro" in out and "rifiuto temporaneo" in out, f"({out[:120]})")
reg.respingi = False
scadi_pausa()
check("e rientrando si ricomincia a ricordare", "Matematica" in tool(action="voti")
      and CV.ultimo_accesso_con("S1234567X", PASSWORD) is not None)


# ══════════════════════════════════════════════════════════════════════
titolo("9. Collegato a V.O.I.D.")
radice = Path(__file__).parent
sorgente = (radice / "main.py").read_text(encoding="utf-8")
check("main.py dichiara lo strumento", '"name": "classeviva"' in sorgente)
check("main.py lo esegue fuori dal ciclo degli eventi",
      'elif name == "classeviva"' in sorgente
      and "classeviva_control(parameters=args, player=self.ui)" in sorgente)
check("il prompt dice quando usarlo",
      "classeviva:" in (radice / "core" / "prompt.txt").read_text(encoding="utf-8"))
check("le credenziali stanno in un file escluso da git",
      "config/api_keys.json" in (radice / ".gitignore").read_text(encoding="utf-8"))

# ══════════════════════════════════════════════════════════════════════
titolo("10. Credenziali incollate")
# Il guasto vero da cui nasce questa sezione: "mi dice sempre credenziali
# sbagliate". Con la password giusta, ma arrivata sporca dall'incolla.
check("incolla fra parentesi: marcatori tolti",
      CV.ripulisci_digitato("\x1b[200~" + PASSWORD + "\x1b[201~") == PASSWORD)
check("Ctrl+V nel campo nascosto: il carattere di controllo sparisce",
      CV.ripulisci_digitato("\x16") == "")
check("gli spazi dentro la password restano", CV.ripulisci_digitato("a b ") == "a b ")
check("accenti e simboli restano", CV.ripulisci_digitato("Pàss€wörd!") == "Pàss€wörd!")
check("codice utente in maiuscolo e senza spazi",
      CV.normalizza_utente(" s1234567x ") == "S1234567X")
check("codice incollato fra parentesi",
      CV.normalizza_utente("\x1b[200~S1234567X\x1b[201~\r") == "S1234567X")
check("l'email resta com'è", CV.normalizza_utente(" Mario.Rossi@Scuola.it ") == "Mario.Rossi@Scuola.it")
cfg["classeviva_password"] = "\x1b[200~" + PASSWORD + "\x1b[201~"
cfg["classeviva_user"] = "s1234567x"
reg = nuovo_registro()
check("anche già salvate sporche, il login riesce", "Matematica" in tool(action="voti"))
cfg.update({"classeviva_user": "S1234567X", "classeviva_password": PASSWORD})

# Lo script di collegamento, con tastiera e server finti.
import setup_classeviva as SETUP  # noqa: E402

prove: list[tuple[str, str]] = []
# Il registro finto del setup respinge anche la password giusta.
respinge = [False]


def finto_prova(u: str, p: str, ident: str | None) -> dict[str, Any]:
    prove.append((u, p))
    if p == PASSWORD and u == "S1234567X" and not respinge[0]:
        return {"_status": 200, "_testo": "", "token": "t", "ident": "S1234567X"}
    return {"_status": 422, "_testo": "WrongCredentials", "statusCode": 422}


salvato: dict[str, str] = {}
stampato = [""]


def gira(tastiera: list[str], password_nascoste: list[str], collegato: bool = False) -> int:
    righe = iter(tastiera)
    nascoste = iter(password_nascoste)
    prove.clear()
    salvato.clear()
    vecchi = (SETUP.getpass.getpass, SETUP._prova, SETUP._salva, SETUP._verifica, CV.is_linked)
    import builtins
    originale_input = builtins.input
    builtins.input = lambda *_: next(righe)
    SETUP.getpass.getpass = lambda *_: next(nascoste)
    SETUP._prova = finto_prova
    SETUP._salva = salvato.update
    SETUP._verifica = lambda: 0
    SETUP.CV.is_linked = lambda: collegato
    import contextlib
    import io
    uscita = io.StringIO()
    try:
        with contextlib.redirect_stdout(uscita):
            return SETUP.main()
    finally:
        stampato[0] = uscita.getvalue()
        builtins.input = originale_input
        SETUP.getpass.getpass, SETUP._prova, SETUP._salva, SETUP._verifica, CV.is_linked = vecchi


esito = gira(["\x1b[200~s1234567x\x1b[201~"], ["\x1b[200~" + PASSWORD + "\x1b[201~"])
check("setup: password incollata fra parentesi entra al primo colpo",
      esito == 0 and prove == [("S1234567X", PASSWORD)])
check("setup: e salva quella pulita",
      salvato.get("classeviva_password") == PASSWORD and salvato.get("classeviva_user") == "S1234567X")
esito = gira(["S1234567X", "", "n"], ["sbagliata", PASSWORD])
check("setup: dopo un rifiuto si riprova senza rilanciare, Invio tiene l'utente",
      esito == 0 and len(prove) == 2 and prove[1] == ("S1234567X", PASSWORD))
esito = gira(["S1234567X", "", "s", PASSWORD], ["\x16"])
check("setup: al secondo giro la password si può scrivere in chiaro",
      esito == 0 and prove[-1] == ("S1234567X", PASSWORD), f"({len(prove)} prove)")
esito = gira(["S1234567X", "", "n", "", "n"], ["x", "y", "z"])
check("setup: tre rifiuti, esce senza salvare niente", esito == 1 and not salvato and len(prove) == 3)

# La password giusta, gia' entrata, respinta dal registro per qualche
# minuto: prima il setup diceva "rifiutato codice utente o password" e ne
# chiedeva altre due, e ognuna era un tentativo respinto in piu'.
respinge[0] = True
esito = gira(["S1234567X"], [PASSWORD])
check("setup: password già entrata e respinta: dice che non è sbagliata, e si ferma",
      esito == 1 and len(prove) == 1 and not salvato and "la password non è sbagliata" in stampato[0]
      and "V.O.I.D. è entrato con queste stesse credenziali" in stampato[0], f"({len(prove)} prove)")
check("setup: e dice quando riprova V.O.I.D.", "V.O.I.D. riprova da solo" in stampato[0])
esito = gira(["S1234567X"], [PASSWORD])
check("setup: nella pausa la stessa password non si manda nemmeno",
      esito == 1 and not prove and "Non insistere" in stampato[0], f"({len(prove)} prove)")
esito = gira(["n"], [], collegato=True)
check("setup: già collegato, con le credenziali respinte da poco, lo dice subito",
      "Il registro ha respinto le credenziali salvate" in stampato[0])
esito = gira(["S1234567X", "", "n", "", "n"], ["altra-1", "altra-2", "altra-3"])
check("setup: una password diversa si prova anche durante la pausa (può essere quella nuova)",
      len(prove) == 3 and "rifiutato codice utente o password" in stampato[0])
respinge[0] = False
scadi_pausa()
esito = gira(["S1234567X"], [PASSWORD])
check("setup: finita la pausa entra, e il rifiuto si dimentica",
      esito == 0 and CV.in_pausa("S1234567X", PASSWORD) is None and "respinto_alle" not in CV._leggi_accessi())
CV._scrivi_accessi({})
respinge[0] = True
esito = gira(["s", "S1234567X"], [PASSWORD], collegato=True)
check("setup: senza ricordo, la password già salvata respinta vale come giusta",
      esito == 1 and len(prove) == 1 and "già salvate" in stampato[0], f"({len(prove)} prove)")
respinge[0] = False
scadi_pausa()

CV._trasporto = None
CV._dimentica_sessione()

print(f"\n{ok} passati, {fail} falliti")
sys.exit(1 if fail else 0)
