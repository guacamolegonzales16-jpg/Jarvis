"""
actions/voti_nuovi.py
----------------------
I voti nuovi del registro, detti da V.O.I.D. senza che li si chieda.

Ogni tanto (main.py, VOTI_OGNI_S) `controlla()` chiede i voti al registro,
in un thread, e li confronta con quelli gia' visti. Un voto nuovo non si
dice subito: da dormiente V.O.I.D. tace, e a meta' di una risposta
interromperebbe. Si dice alla prima chiamata dopo, nella pausa che segue
la risposta a quello che l'utente ha chiesto (main.py,
_momento_per_i_voti), come messaggio [VOTI].

COSA SI DICE
Il voto, la materia, il giorno, e la media della materia nel periodo del
voto, com'era e com'e'. Se e' sotto il 6 lo si dice, con quanto serve nel
prossimo voto per tornarci (classeviva_control.cosa_serve, la stessa
frase di "quanto devo prendere"); se e' appena tornata sopra, anche.

LA PRIMA VOLTA NON SI DICE NIENTE
Senza il file dei voti visti (il primo avvio, o il file perso) tutti i
voti del registro sembrano nuovi, e dirli vorrebbe dire leggere l'anno
intero. La prima volta si prende nota di quelli che ci sono, e da li' si
dicono solo quelli dopo.

UN VOTO VISTO RESTA VISTO
L'elenco dei visti si allunga e basta. Se si tenessero solo i voti
dell'ultima risposta, basterebbe che una volta il registro rispondesse
con un elenco vuoto (una manutenzione) perche' alla volta dopo tutti i
voti dell'anno tornassero nuovi.

QUELLI DA DIRE SOPRAVVIVONO A UNA CHIUSURA
Il file tiene anche i voti trovati e non ancora detti: chiuso V.O.I.D.
prima di chiamarlo, si dicono alla prima chiamata dopo la riaccensione.

Il file (.cache/voti_visti.json, in _PRODUZIONE di run_tests.py) tiene
solo gli id dei voti del registro: nessun voto, nessuna materia.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from actions import classeviva_control as CV
from config import scrivi_json_atomico

FILE = Path(__file__).resolve().parent.parent / ".cache" / "voti_visti.json"

# Quanti voti dire uno per uno: dopo una settimana spento possono essere
# dieci, e a voce un elenco cosi' non lo ascolta nessuno.
MASSIMI_DETTI = 6


def _id(v: dict[str, Any]) -> str | None:
    return None if v.get("evtId") is None else str(v["evtId"])


def _in_ordine(voti: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dal piu' vecchio al piu' recente, come si raccontano."""
    return sorted(voti, key=lambda v: (str(v.get("evtDate", "")), str(v.get("evtId", ""))))


def testo_voti(nuovi: list[dict[str, Any]], tutti: list[dict[str, Any]],
               periodi: list[dict[str, Any]]) -> str:
    """Il messaggio [VOTI], senza l'etichetta. Vedi il docstring del modulo."""
    nuovi = _in_ordine(nuovi)
    righe = ["Un voto nuovo sul registro:" if len(nuovi) == 1 else f"{len(nuovi)} voti nuovi sul registro:"]
    righe += [f"- {CV.descrivi_voto(v)}" for v in nuovi[:MASSIMI_DETTI]]
    if len(nuovi) > MASSIMI_DETTI:
        righe.append(f"- e altri {len(nuovi) - MASSIMI_DETTI}: se li vuole, l'elenco lo dà classeviva.")

    # Una riga di media per ogni materia e periodo toccati, anche dai voti
    # non detti uno per uno: la media di adesso li contiene tutti.
    ids_nuovi = {_id(v) for v in nuovi}
    toccati: list[tuple[str, Any]] = []
    for v in nuovi:
        chiave = (CV.nome_materia(v.get("subjectDesc")), v.get("periodPos"))
        if chiave not in toccati:
            toccati.append(chiave)
    for materia, pos in toccati:
        stessi = [v for v in tutti if not v.get("canceled")
                  and CV.nome_materia(v.get("subjectDesc")) == materia and v.get("periodPos") == pos]
        dopo = CV.media(stessi)
        if dopo is None:
            continue            # solo giudizi senza numero: nessuna media da dire
        prima = CV.media([v for v in stessi if _id(v) not in ids_nuovi])
        riga = f"Media di {materia} {CV.nel_periodo(pos, periodi)}: {CV._numero(dopo)}"
        if prima is not None and CV._numero(prima) != CV._numero(dopo):
            riga += f" (prima {CV._numero(prima)})"
        if dopo < CV.SUFFICIENZA:
            riga += ", sotto il 6. " + CV.cosa_serve(stessi, CV.SUFFICIENZA)
        elif prima is not None and prima < CV.SUFFICIENZA:
            riga += ": è tornata sopra il 6."
        else:
            riga += "."
        righe.append(riga)
    return "\n".join(righe)


class VotiNuovi:
    """Chi ha visto quali voti, e quali restano da dire. Un'istanza per processo (main.py)."""

    def __init__(self, file: Path | None = None) -> None:
        self._file = file
        self._lock = threading.Lock()
        self._caricato = False
        self._primo = False          # nessun file: al primo controllo si prende nota e basta
        self._visti: set[str] = set()
        self._da_dire: list[str] = []
        self._voti: list[dict[str, Any]] = []       # l'ultima risposta del registro
        self._periodi: list[dict[str, Any]] = []

    @property
    def percorso(self) -> Path:
        # Letto a ogni uso: i test spostano FILE in testa, prima di tutto.
        return self._file or FILE

    def _carica(self) -> None:
        if self._caricato:
            return
        self._caricato = True
        try:
            dati = json.loads(self.percorso.read_text(encoding="utf-8"))
            self._visti = {str(x) for x in dati["visti"]}
            self._da_dire = [str(x) for x in dati.get("da_dire") or []]
        except FileNotFoundError:
            self._primo = True
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"[Voti] {self.percorso.name} illeggibile ({type(e).__name__}): "
                  "riparto dai voti di adesso, senza dirli")
            self._primo = True

    def _salva(self) -> None:
        scrivi_json_atomico(self.percorso, {"visti": sorted(self._visti), "da_dire": self._da_dire})

    def controlla(self) -> int:
        """Chiede i voti al registro. Torna quanti ce ne sono da dire.

        Solleva ClasseVivaError se il registro non risponde: niente cambia,
        e chi chiama riprova dopo. Gira in un thread: rete e disco.
        """
        with self._lock:
            self._carica()
        voti = CV._tutti_i_voti()
        try:
            periodi = CV.periodi()
        except CV.ClasseVivaError:
            periodi = []
        with self._lock:
            self._voti, self._periodi = voti, periodi
            per_id = {i: v for v in voti if (i := _id(v)) is not None}
            if self._primo:
                self._primo = False
                self._visti.update(per_id)
                self._salva()
                print(f"[Voti] Prima volta: {len(per_id)} voti nel registro, da qui dico solo quelli nuovi")
                return 0
            nuovi = [i for i in (_id(v) for v in _in_ordine(voti)) if i is not None and i not in self._visti]
            # Uno annullato prima di essere detto non si dice piu'; uno che
            # manca dalla risposta resta (un elenco vuoto non vuol dire niente).
            da_dire = [i for i in self._da_dire if not (i in per_id and per_id[i].get("canceled"))]
            # Uno gia' annullato quando lo si vede non si dice.
            da_dire += [i for i in nuovi if not per_id[i].get("canceled")]
            if nuovi or da_dire != self._da_dire:
                self._visti.update(nuovi)
                self._da_dire = da_dire
                self._salva()
            if nuovi:
                print(f"[Voti] {len(nuovi)} voti nuovi sul registro")
            return len(self._pendenti())

    def _pendenti(self) -> list[dict[str, Any]]:
        """I voti da dire che ci sono nell'ultima risposta (gli annullati li toglie controlla)."""
        da_dire = set(self._da_dire)
        return [v for v in self._voti if _id(v) in da_dire]

    def da_dire(self) -> bool:
        """C'e' qualcosa da dire. Solo memoria, niente disco: lo chiede il ciclo della voce."""
        with self._lock:
            return bool(self._pendenti())

    def messaggio(self) -> tuple[str, list[str]]:
        """Il testo per [VOTI] e gli id che contiene ("" se non c'e' niente)."""
        with self._lock:
            pendenti = self._pendenti()
            if not pendenti:
                return "", []
            return testo_voti(pendenti, self._voti, self._periodi), list(self._da_dire)

    def detti(self, ids: list[str]) -> None:
        """Quelli detti non si ridicono. Solo quelli: uno arrivato nel frattempo resta."""
        with self._lock:
            detti = set(ids)
            self._da_dire = [i for i in self._da_dire if i not in detti]
            self._salva()
