"""
actions/vendite_nuove.py
-------------------------
Le vendite nuove su itch.io, dette da V.O.I.D. senza che le si chieda: il
gemello di voti_nuovi.py, e si comporta allo stesso modo.

Ogni tanto (main.py, VENDITE_OGNI_S) `controlla()` chiede i contatori a
itch.io (itch_control.progetti), in un thread, e li confronta con quelli
visti l'ultima volta. Le copie in piu' non si dicono subito: si dicono alla
prima chiamata dopo, nella pausa che segue la risposta a quello che
l'utente ha chiesto (main.py, _momento_per_le_notizie), come messaggio
[VENDITE].

COSA SI DICE
Per ogni progetto: quante copie nuove e quanto hanno portato, e il totale
di adesso. La prima copia venduta di un progetto si dice come tale.

LA PRIMA VOLTA NON SI DICE NIENTE
Un progetto che non si era mai visto parte dai suoi numeri di adesso, senza
dirli. La prima volta (nessun file) sono tutti cosi': si prende nota e basta.

SI CONTA PER DIFFERENZA, E SI SOMMA
Fra due controlli possono arrivare piu' copie, e fra un controllo e il
momento di dirle altre ancora: le copie da dire si sommano per progetto, e
`detti` toglie solo quelle dette (quelle arrivate nel frattempo restano).
Un contatore che scende (un rimborso) aggiorna il visto e non si dice. Un
progetto che manca dalla risposta resta com'era: una risposta vuota non
vuol dire che le vendite sono sparite.

Il file (.cache/vendite_viste.json, in _PRODUZIONE di run_tests.py) tiene
solo id dei progetti e numeri: nessun titolo, nessun dato di chi compra
(l'API non ne da', vedi itch_control).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from actions import itch_control as IT
from config import scrivi_json_atomico

FILE = Path(__file__).resolve().parent.parent / ".cache" / "vendite_viste.json"

Contatori = dict[str, Any]      # {"acquisti": int, "guadagni": {valuta: centesimi}}


def _contatori(p: IT.Progetto) -> Contatori:
    return {"acquisti": p.acquisti, "guadagni": dict(p.guadagni)}


def _vuoto() -> Contatori:
    return {"acquisti": 0, "guadagni": {}, "prima": False}


def testo_vendite(da_dire: dict[str, Contatori], ultimi: dict[str, IT.Progetto]) -> str:
    """Il messaggio [VENDITE], senza l'etichetta."""
    voci = [(ultimi[i], d) for i, d in da_dire.items() if i in ultimi and d["acquisti"] > 0]
    copie_nuove = sum(d["acquisti"] for _, d in voci)
    righe = ["Una vendita nuova su itch.io:" if copie_nuove == 1 else f"{copie_nuove} vendite nuove su itch.io:"]
    for p, d in voci:
        riga = f"- {p.titolo}: {IT.copie(d['acquisti'])} in più"
        if any(c > 0 for c in d["guadagni"].values()):
            riga += f", {IT.guadagni_detti(d['guadagni'])}"
        riga += f". In tutto {IT.copie(p.acquisti)} e {IT.guadagni_detti(p.guadagni)}."
        if d.get("prima"):
            riga += " È la prima copia venduta di questo progetto."
        righe.append(riga)
    return "\n".join(righe)


class VenditeNuove:
    """I contatori visti e le copie ancora da dire. Un'istanza per processo (main.py)."""

    def __init__(self, file: Path | None = None) -> None:
        self._file = file
        self._lock = threading.Lock()
        self._caricato = False
        self._visti: dict[str, Contatori] = {}
        self._da_dire: dict[str, Contatori] = {}
        self._ultimi: dict[str, IT.Progetto] = {}      # l'ultima risposta di itch.io, per id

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
            self._visti = {str(k): {"acquisti": int(v["acquisti"]),
                                    "guadagni": {str(x): int(y) for x, y in dict(v.get("guadagni") or {}).items()}}
                           for k, v in dict(dati["visti"]).items()}
            self._da_dire = {str(k): {"acquisti": int(v["acquisti"]),
                                      "guadagni": {str(x): int(y) for x, y in dict(v.get("guadagni") or {}).items()},
                                      "prima": bool(v.get("prima"))}
                             for k, v in dict(dati.get("da_dire") or {}).items()}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"[Vendite] {self.percorso.name} illeggibile ({type(e).__name__}): "
                  "riparto dai numeri di adesso, senza dirli")
            self._visti, self._da_dire = {}, {}

    def _salva(self) -> None:
        scrivi_json_atomico(self.percorso, {"visti": self._visti, "da_dire": self._da_dire})

    def controlla(self) -> int:
        """Chiede i contatori a itch.io. Torna quante copie ci sono da dire.

        Solleva quello che solleva itch_control.progetti (ItchError, errori
        di rete): niente cambia, e chi chiama riprova dopo. Gira in un
        thread: rete e disco.
        """
        with self._lock:
            self._carica()
        elenco = IT.progetti()
        with self._lock:
            self._ultimi.update({p.id: p for p in elenco})
            cambiato = False
            for p in elenco:
                visto = self._visti.get(p.id)
                if visto is None:
                    # Mai visto (o la prima volta): si parte dai suoi numeri di adesso.
                    self._visti[p.id] = _contatori(p)
                    cambiato = True
                    print(f"[Vendite] Seguo {p.titolo} su itch.io: da qui dico solo le vendite nuove")
                    continue
                in_piu = p.acquisti - visto["acquisti"]
                if in_piu > 0:
                    d = self._da_dire.setdefault(p.id, _vuoto())
                    d["prima"] = d["prima"] or visto["acquisti"] == 0
                    d["acquisti"] += in_piu
                    for valuta, centesimi in p.guadagni.items():
                        guadagnati = centesimi - visto["guadagni"].get(valuta, 0)
                        if guadagnati > 0:
                            d["guadagni"][valuta] = d["guadagni"].get(valuta, 0) + guadagnati
                    print(f"[Vendite] {p.titolo}: {IT.copie(in_piu)} in più")
                if _contatori(p) != visto:
                    self._visti[p.id] = _contatori(p)
                    cambiato = True
            if cambiato:
                self._salva()
            return self._copie_da_dire()

    def _copie_da_dire(self) -> int:
        # Solo dei progetti di cui si sa il nome: uno cancellato da itch.io con
        # copie ancora da dire resterebbe "da dire" per sempre, senza un messaggio.
        return sum(d["acquisti"] for i, d in self._da_dire.items() if i in self._ultimi)

    def da_dire(self) -> bool:
        """C'e' qualcosa da dire. Solo memoria, niente disco: lo chiede il ciclo della voce."""
        with self._lock:
            return self._copie_da_dire() > 0

    def messaggio(self) -> tuple[str, dict[str, Contatori]]:
        """Il testo per [VENDITE] e quello che contiene, da passare poi a `detti` ("" se niente)."""
        with self._lock:
            detti = {i: json.loads(json.dumps(d)) for i, d in self._da_dire.items()
                     if i in self._ultimi and d["acquisti"] > 0}
            if not detti:
                return "", {}
            return testo_vendite(detti, self._ultimi), detti

    def detti(self, detti: dict[str, Contatori]) -> None:
        """Toglie quello che e' stato detto. Solo quello: le copie arrivate nel frattempo restano."""
        with self._lock:
            for i, d in detti.items():
                resta = self._da_dire.get(i)
                if resta is None:
                    continue
                resta["acquisti"] -= d["acquisti"]
                for valuta, centesimi in d["guadagni"].items():
                    resta["guadagni"][valuta] = resta["guadagni"].get(valuta, 0) - centesimi
                resta["guadagni"] = {v: c for v, c in resta["guadagni"].items() if c > 0}
                resta["prima"] = False
                if resta["acquisti"] <= 0:
                    del self._da_dire[i]
            self._salva()
