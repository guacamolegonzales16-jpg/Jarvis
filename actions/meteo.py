"""Il meteo di una citta', detto a voce: lo strumento `weather_report`.

PERCHE' NON APRE PIU' IL BROWSER
Fino al 2026-10-10 apriva nel browser la ricerca «meteo <citta'>» di Google
e diceva "e' sullo schermo". Il 2026-10-07 l'utente ha chiesto «dimmi il
meteo di domani», poi «leggimele», e V.O.I.D. ha risposto che non riusciva
a leggere la pagina: chi chiede il meteo a voce lo vuole sentire. Adesso
lo strumento legge le previsioni e le passa al modello, che le dice.

DA DOVE
Open-Meteo: previsioni gratuite per uso non commerciale, senza chiave e
senza account. Due richieste: il nome della citta' diventa coordinate
(geocoding-api), le coordinate diventano previsioni (api), con le ore del
posto (`timezone=auto`). Anche "oggi" e "adesso" sono quelli del posto,
letti dalla risposta e non dall'orologio del PC.

QUALE CITTA'
Fra i posti con quel nome vince il primo italiano: l'utente vive in Italia,
e «Roma» e' la capitale, non il villaggio in Romania che il servizio da'
per secondo. Se di italiani non ce n'e', si prende il primo e la risposta
dice in che paese e': il nome arriva da una trascrizione che sbaglia (il
2026-10-07 «Napoli» era scritto «navoli», e «navoli» e' un villaggio in
Bosnia), e il modello deve potersene accorgere. Un nome che non si trova
intero si riprova senza le ultime parole: «Milano centro» e' Milano.

QUANDO
`time` e' come lo dice l'utente: «oggi», «domani», «stasera», «sabato»,
«nel weekend», «fra tre giorni», «il 12 ottobre». Quello che non si
riconosce non diventa un giorno inventato: diventa la settimana, e la
risposta lo dice. Le previsioni arrivano a GIORNI giorni, e oltre si dice.

COSA DICE
Per uno o due giorni il dettaglio: il cielo, la minima e la massima, la
pioggia (probabilita' e millimetri), il vento, e mattina, pomeriggio e
sera; per oggi anche com'e' adesso, e solo le parti del giorno che devono
ancora venire. Per piu' giorni una riga ciascuno.

Legge e basta: si riprova da solo (`_SOLO_LETTURA` di core/errori_tool).
Un servizio che non risponde solleva, e core/errori_tool lo classifica
(rete, timeout, servizio fuori uso) per dirlo al modello.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

import requests

GEOCODING = "https://geocoding-api.open-meteo.com/v1/search"
PREVISIONI = "https://api.open-meteo.com/v1/forecast"
# Connessione e lettura, per richiesta: lo strumento ne fa al massimo quattro,
# e ha 60 secondi in tutto.
TIMEOUT_S = (5, 10)
GIORNI = 7
# Quante volte si accorcia un nome che non si trova: «Napoli centro storico»
# prova anche «Napoli centro» e «Napoli».
ACCORCIATURE = 2

# Le parti del giorno, in ore del posto: dalla prima ora compresa alla seconda esclusa.
PARTI = (("mattina", 6, 12), ("pomeriggio", 12, 18), ("sera", 18, 24))
# Sotto questa probabilita' la pioggia di una parte del giorno non si dice.
PIOGGIA_DA_DIRE = 10

# I codici del tempo dell'Organizzazione meteorologica mondiale (WMO 4677),
# quelli che usa Open-Meteo. Da 51 in su cade qualcosa.
CIELO = {
    0: "sereno", 1: "quasi sereno", 2: "poco nuvoloso", 3: "nuvoloso",
    45: "nebbia", 48: "nebbia con brina",
    51: "pioviggine leggera", 53: "pioviggine", 55: "pioviggine fitta",
    56: "pioviggine gelata", 57: "pioviggine gelata fitta",
    61: "pioggia debole", 63: "pioggia", 65: "pioggia forte",
    66: "pioggia gelata", 67: "pioggia gelata forte",
    71: "neve debole", 73: "neve", 75: "neve forte", 77: "nevischio",
    80: "rovesci deboli", 81: "rovesci", 82: "rovesci violenti",
    85: "rovesci di neve", 86: "rovesci di neve forti",
    95: "temporale", 96: "temporale con grandine", 99: "temporale con grandine forte",
}
CADE_QUALCOSA = 51

_GIORNI_SETTIMANA = ("lunedi", "martedi", "mercoledi", "giovedi", "venerdi", "sabato", "domenica")
_DETTI = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
_MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre",
         "ottobre", "novembre", "dicembre")
_NUMERI = {"un": 1, "uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7}

_OGGI = re.compile(r"\b(oggi|adesso|ora|stasera|stanotte|stamattina|stamani|stamane|in questo momento)\b")
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATA = re.compile(r"\b(\d{1,2})\s+(" + "|".join(_MESI) + r")\b")
_FRA = re.compile(r"\b(?:fra|tra)\s+(\d+|" + "|".join(_NUMERI) + r")\s+giorn")


# ══════════════════════════════════════════════════════════════════════
#  Quando
# ══════════════════════════════════════════════════════════════════════

def _semplice(testo: str) -> str:
    """Minuscolo, senza accenti e senza spazi doppi: «Lunedì» e' «lunedi»."""
    scomposto = unicodedata.normalize("NFKD", testo)
    return " ".join("".join(c for c in scomposto if not unicodedata.combining(c)).lower().split())


def giorni_chiesti(quando: str, oggi: date) -> tuple[list[date], str]:
    """(i giorni chiesti in ordine, una nota per il modello se qualcosa non torna).

    Senza `quando` e' oggi. Quello che non si riconosce e' la settimana,
    con la nota che lo dice: meglio sette giorni veri che uno indovinato.
    """
    t = _semplice(quando)
    if not t:
        return [oggi], ""
    if re.search(r"\b(ieri|l'altro ieri)\b", t):
        return [], "Del passato non ho le previsioni: solo da oggi in avanti."
    settimana = [oggi + timedelta(days=i) for i in range(GIORNI)]
    trovati: list[tuple[int, date]] = []
    fra_una_settimana = re.search(r"\b(?:fra|tra) una settimana\b", t)
    if fra_una_settimana:
        trovati.append((fra_una_settimana.start(), oggi + timedelta(days=7)))
    elif re.search(r"\b(settimana|prossimi giorni)\b", t) and not re.search(r"\bfine settimana\b", t):
        return settimana, ""
    if re.search(r"\b(weekend|week end|fine settimana)\b", t):
        if oggi.weekday() == 6:
            trovati.append((0, oggi))
        else:
            sabato = oggi + timedelta(days=(5 - oggi.weekday()) % 7)
            trovati += [(0, sabato), (0, sabato + timedelta(days=1))]
    for m in _OGGI.finditer(t):
        trovati.append((m.start(), oggi))
    for m in re.finditer(r"\bdopodomani\b", t):
        trovati.append((m.start(), oggi + timedelta(days=2)))
    for m in re.finditer(r"\bdomani\b", t):
        trovati.append((m.start(), oggi + timedelta(days=1)))
    for i, nome in enumerate(_GIORNI_SETTIMANA):
        for m in re.finditer(rf"\b{nome}\b", t):
            trovati.append((m.start(), oggi + timedelta(days=(i - oggi.weekday()) % 7)))
    for m in _FRA.finditer(t):
        n = int(m.group(1)) if m.group(1).isdigit() else _NUMERI[m.group(1)]
        trovati.append((m.start(), oggi + timedelta(days=n)))
    for m in _ISO.finditer(t):
        try:
            trovati.append((m.start(), date(int(m.group(1)), int(m.group(2)), int(m.group(3)))))
        except ValueError:
            pass
    for m in _DATA.finditer(t):
        mese = _MESI.index(m.group(2)) + 1
        try:
            giorno = date(oggi.year, mese, int(m.group(1)))
            if giorno < oggi:
                giorno = date(oggi.year + 1, mese, int(m.group(1)))
            trovati.append((m.start(), giorno))
        except ValueError:
            pass
    if not trovati:
        return settimana, f"Non ho capito quale giorno sia «{quando.strip()}»: ecco la settimana."
    giorni = list(dict.fromkeys(g for _, g in sorted(trovati, key=lambda x: x[0])))
    ultimo = settimana[-1]
    fuori = [g for g in giorni if not oggi <= g <= ultimo]
    giorni = [g for g in giorni if oggi <= g <= ultimo]
    nota = ""
    if fuori:
        nota = (f"Le previsioni arrivano fino a {_data(ultimo)}: per {_elenca([_data(g) for g in fuori])} "
                f"non ce ne sono ancora.")
    return giorni, nota


# ══════════════════════════════════════════════════════════════════════
#  Il servizio
# ══════════════════════════════════════════════════════════════════════

def _chiedi(indirizzo: str, parametri: dict[str, Any]) -> dict[str, Any]:
    risposta = requests.get(indirizzo, params=parametri, timeout=TIMEOUT_S)
    risposta.raise_for_status()
    return risposta.json()


def luogo(citta: str) -> tuple[dict[str, Any] | None, str]:
    """(il posto, il nome cercato davvero): il primo italiano, o il primo e basta."""
    parole = citta.split()
    tentativi = [" ".join(parole[:n]) for n in range(len(parole), max(len(parole) - ACCORCIATURE, 1) - 1, -1)]
    # Accorciato non scende sotto una parola vera: «San» da solo e' un villaggio del Mali.
    tentativi = tentativi[:1] + [n for n in tentativi[1:] if len(n) >= 4]
    for nome in tentativi:
        risultati = _chiedi(GEOCODING, {"name": nome, "count": 10, "language": "it", "format": "json"})
        posti = risultati.get("results") or []
        if posti:
            italiani = [p for p in posti if p.get("country_code") == "IT"]
            return (italiani or posti)[0], nome
    return None, citta


def _etichetta(posto: dict[str, Any]) -> str:
    """«Napoli (Campania)», o col paese se non e' in Italia: «Navolići (…, Bosnia ed Erzegovina)»."""
    nome = str(posto.get("name") or "")
    regione = str(posto.get("admin1") or "")
    dettagli = [regione] if regione and regione != nome else []
    if posto.get("country_code") != "IT":
        dettagli.append(str(posto.get("country") or posto.get("country_code") or "paese sconosciuto"))
    return f"{nome} ({', '.join(dettagli)})" if dettagli else nome


def previsioni(posto: dict[str, Any]) -> dict[str, Any]:
    return _chiedi(PREVISIONI, {
        "latitude": posto["latitude"], "longitude": posto["longitude"],
        "timezone": "auto", "forecast_days": GIORNI,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
        "daily": ("weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                  "precipitation_sum,wind_speed_10m_max"),
        "hourly": "weather_code,temperature_2m,precipitation_probability",
    })


# ══════════════════════════════════════════════════════════════════════
#  Dai numeri alle frasi
# ══════════════════════════════════════════════════════════════════════

def _elenca(cose: list[str]) -> str:
    return cose[0] if len(cose) == 1 else ", ".join(cose[:-1]) + " e " + cose[-1]


def _data(g: date) -> str:
    return f"{_DETTI[g.weekday()]} {g.day} {_MESI[g.month - 1]}"


def _giorno(g: date, oggi: date) -> str:
    if g == oggi:
        return f"Oggi, {_data(g)}"
    if g == oggi + timedelta(days=1):
        return f"Domani, {_data(g)}"
    return _data(g)[0].upper() + _data(g)[1:]


def _gradi(valore: Any) -> str:
    return f"{round(valore)}°"


def _cielo(codice: Any) -> str:
    return CIELO.get(int(codice), "tempo variabile") if isinstance(codice, (int, float)) else "tempo non indicato"


def _pieno(*valori: Any) -> bool:
    """Vero se nessun valore manca: il servizio mette null dove non ha il dato."""
    return all(isinstance(v, (int, float)) for v in valori)


def _adesso(attuale: dict[str, Any]) -> str:
    t, percepita = attuale.get("temperature_2m"), attuale.get("apparent_temperature")
    pezzi = [_cielo(attuale.get("weather_code"))]
    if isinstance(t, (int, float)):
        pezzi.append(_gradi(t))
        if isinstance(percepita, (int, float)) and abs(percepita - t) >= 2:
            pezzi[-1] += f" (percepiti {_gradi(percepita)})"
    if _pieno(attuale.get("wind_speed_10m")):
        pezzi.append(f"vento {round(attuale['wind_speed_10m'])} km/h")
    return "Adesso: " + ", ".join(pezzi) + "."


def _al(n: int) -> str:
    """«al 53%», ma «all'80%» e «all'11%»: davanti a una vocale."""
    return f"all'{n}%" if n in (1, 8, 11) or 80 <= n <= 89 else f"al {n}%"


def _ore(hourly: dict[str, Any], g: date, da: int = 0, a: int = 24) -> list[int]:
    """Gli indici delle ore di quel giorno, dalla `da` compresa alla `a` esclusa."""
    prefisso = g.isoformat()
    return [i for i, t in enumerate(hourly["time"]) if t.startswith(prefisso) and da <= int(t[11:13]) < a]


def _tempo(hourly: dict[str, Any], ore: list[int]) -> str | None:
    """Il cielo di quelle ore: quello di quasi tutte, e quello che cade anche solo per un po'.

    Non il codice del giorno di Open-Meteo: e' il peggiore della giornata, e
    il 2026-10-10 per Roma diceva «pioggia debole» con il 3% di probabilita'.
    Quello che cade si dice solo nelle ore in cui la probabilita' lo rende vero.
    """
    codici = [(int(hourly["weather_code"][i]), hourly["precipitation_probability"][i]) for i in ore
              if _pieno(hourly["weather_code"][i])]
    if not codici:
        return None
    solito = Counter(c for c, _ in codici).most_common(1)[0][0]
    cade = [c for c, p in codici if c >= CADE_QUALCOSA and (not _pieno(p) or p >= PIOGGIA_DA_DIRE)]
    frase = _cielo(solito)
    if cade and max(cade) != solito:
        frase += f", a tratti {_cielo(max(cade))}"
    return frase


def _riga_giorno(daily: dict[str, Any], hourly: dict[str, Any], i: int, oggi: date, g: date) -> str:
    pezzi = [_tempo(hourly, _ore(hourly, g)) or _cielo(daily["weather_code"][i])]
    minima, massima = daily["temperature_2m_min"][i], daily["temperature_2m_max"][i]
    if _pieno(minima, massima):
        pezzi.append(f"minima {_gradi(minima)}, massima {_gradi(massima)}")
    probabilita, millimetri = daily["precipitation_probability_max"][i], daily["precipitation_sum"][i]
    if _pieno(probabilita):
        pioggia = f"pioggia {round(probabilita)}%"
        if _pieno(millimetri) and millimetri >= 0.1:
            pioggia += f" ({millimetri:.1f} mm)".replace(".", ",")
        pezzi.append(pioggia)
    if _pieno(daily["wind_speed_10m_max"][i]):
        pezzi.append(f"vento fino a {round(daily['wind_speed_10m_max'][i])} km/h")
    return f"{_giorno(g, oggi)}: " + ", ".join(pezzi) + "."


def _parti(hourly: dict[str, Any], g: date, da_ora: int) -> list[str]:
    """Mattina, pomeriggio e sera di un giorno, dall'ora `da_ora` in poi."""
    righe = []
    for nome, inizio, fine in PARTI:
        dentro = _ore(hourly, g, max(inizio, da_ora), fine)
        frase = _tempo(hourly, dentro)
        if frase is None:
            continue
        temperature = [hourly["temperature_2m"][i] for i in dentro if _pieno(hourly["temperature_2m"][i])]
        if temperature:
            bassa, alta = round(min(temperature)), round(max(temperature))
            frase += f", {bassa}°" if bassa == alta else f", da {bassa}° a {alta}°"
        probabilita = [hourly["precipitation_probability"][i] for i in dentro
                       if _pieno(hourly["precipitation_probability"][i])]
        if probabilita and max(probabilita) >= PIOGGIA_DA_DIRE:
            frase += f", pioggia fino {_al(round(max(probabilita)))}"
        righe.append(f"  {nome}: {frase}")
    return righe


def racconta(etichetta: str, dati: dict[str, Any], quando: str) -> str:
    """Le previsioni chieste, in frasi per il modello."""
    daily, hourly = dati["daily"], dati["hourly"]
    oggi = date.fromisoformat(daily["time"][0])
    attuale = dati.get("current") or {}
    try:
        ora = datetime.fromisoformat(attuale["time"]).hour
    except (KeyError, TypeError, ValueError):
        ora = 0
    giorni, nota = giorni_chiesti(quando, oggi)
    indice = {date.fromisoformat(t): i for i, t in enumerate(daily["time"])}
    giorni = [g for g in giorni if g in indice]
    righe = [f"Meteo di {etichetta}:"]
    if nota:
        righe.append(nota)
    dettaglio = len(giorni) <= 2
    for g in giorni:
        if dettaglio and g == oggi and attuale:
            righe.append(_adesso(attuale))
        righe.append(_riga_giorno(daily, hourly, indice[g], oggi, g))
        if dettaglio:
            righe += _parti(hourly, g, ora if g == oggi else 0)
    return "\n".join(righe)


# ══════════════════════════════════════════════════════════════════════
#  Lo strumento
# ══════════════════════════════════════════════════════════════════════

def meteo(parameters: dict[str, Any] | None = None, player: Any = None) -> str:
    """Le previsioni di `city` (e, se c'e', di `time`: "domani", "sabato"), da dire a voce."""
    richiesta = parameters or {}
    citta = " ".join(str(richiesta.get("city") or "").split())
    quando = str(richiesta.get("time") or "").strip()
    if not citta:
        return "Non ho guardato niente: manca la città di cui dire il meteo."
    posto, cercato = luogo(citta)
    if posto is None:
        return (f"Non trovo nessun posto che si chiami «{citta}»: forse il nome è stato capito male. "
                f"Chiedi all'utente di ripeterlo.")
    etichetta = _etichetta(posto)
    testo = racconta(etichetta, previsioni(posto), quando)
    if cercato != citta:
        testo = f"«{citta}» non lo trovo: ho preso {cercato}.\n" + testo
    if posto.get("country_code") != "IT":
        testo = ("Attenzione: il posto con questo nome che ho trovato non è in Italia. Se non è quello che "
                 "l'utente intendeva, chiedigli di ripetere la città.\n") + testo
    if player is not None:
        player.write_log(f"SYS: meteo di {etichetta}.")
    return testo
