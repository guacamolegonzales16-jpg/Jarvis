"""
core/pigro.py
--------------
Le librerie pesanti si caricano al primo uso, non all'avvio.

IL CONTO
Far partire V.O.I.D. costa 1426 ms di soli import. Di questi, 1145 sono
`google.genai`: e' la libreria con cui si parla al modello, serve subito
e non si puo' rimandare. Tolta quella restano 281 ms, e **174 sono
pyautogui** — che a sua volta si tira dietro cv2, numpy e PIL.

pyautogui muove il mouse e preme i tasti. Serve quando l'utente chiede di
cliccare qualcosa, cioe' forse mai in un'intera sessione. Pagarlo a ogni
avvio per averlo pronto "casomai" e' il 12% del tempo di partenza speso
in anticipo su un forse.

COME
Al posto del modulo si mette un segnaposto che sa come diventarlo. Legge
un attributo, e solo in quel momento importa davvero. Il resto del codice
non cambia di una riga: continua a scrivere `pyautogui.click(...)`.

LE IMPOSTAZIONI, UNA VOLTA SOLA E IN CHIARO
Prima cinque moduli scrivevano FAILSAFE e PAUSE per conto loro, con
valori diversi (0.05, 0.06, 0.1), tutti all'import: vinceva l'ultimo
importato, cioe' computer_control, per il solo fatto di stare piu' in
basso nella lista degli import di main.py. Nessuno l'aveva deciso.

Adesso si decidono qui, e sono gli stessi che vincevano prima — cosi'
il comportamento non cambia, cambia solo che e' scritto da qualche parte.

FAILSAFE serve: e' l'interruzione d'emergenza di pyautogui. Con quella
accesa, buttare il mouse in un angolo dello schermo ferma qualunque
automazione in corso. E' l'unico modo che ha l'utente per riprendere il
controllo se V.O.I.D. sta cliccando dove non deve.
"""

from __future__ import annotations

import importlib
from typing import Any, Callable


class ModuloPigro:
    """Un modulo che si carica quando lo si usa, non quando lo si importa.

    Si comporta come il modulo vero: leggerne un attributo lo carica,
    scrivercelo pure, e in un `if` vale falso se la libreria non c'e' —
    esattamente come faceva il flag booleano che stava al suo posto.
    """

    def __init__(self, nome: str,
                 al_caricamento: Callable[[Any], None] | None = None) -> None:
        # object.__setattr__ e non self._x = ...: __setattr__ e'
        # ridefinito piu' sotto per inoltrare al modulo vero, e qui il
        # modulo vero non c'e' ancora.
        object.__setattr__(self, "_nome", nome)
        object.__setattr__(self, "_al_caricamento", al_caricamento)
        object.__setattr__(self, "_vero", None)
        object.__setattr__(self, "_provato", False)

    def _carica(self) -> Any:
        """Il modulo vero, importandolo se e' la prima volta.

        Il tentativo si fa una volta sola: una libreria non si installa
        da sola mentre il programma gira, e riprovare a ogni chiamata
        vorrebbe dire pagare un ImportError per sempre.
        """
        if not self._provato:
            object.__setattr__(self, "_provato", True)
            try:
                modulo = importlib.import_module(self._nome)
            except Exception:
                modulo = None           # non installato: si dira' di no
            object.__setattr__(self, "_vero", modulo)
            if modulo is not None and self._al_caricamento is not None:
                try:
                    self._al_caricamento(modulo)
                except Exception:
                    pass                # le impostazioni non sono vitali
        return self._vero

    # __getattr__ scatta solo quando l'attributo non si trova per le vie
    # normali, quindi _nome, _vero e i metodi qui sopra non ci passano e
    # non c'e' ricorsione.
    def __getattr__(self, attributo: str) -> Any:
        vero = self._carica()
        if vero is None:
            raise AttributeError(
                f"{self._nome} non e' installato: "
                f"'{attributo}' non e' disponibile")
        return getattr(vero, attributo)

    def __setattr__(self, attributo: str, valore: Any) -> None:
        vero = self._carica()
        if vero is None:
            raise AttributeError(
                f"{self._nome} non e' installato: "
                f"non posso impostare '{attributo}'")
        setattr(vero, attributo, valore)

    def __bool__(self) -> bool:
        """Vero se la libreria c'e'. Prende il posto dei flag _PYAUTOGUI."""
        return self._carica() is not None

    def __repr__(self) -> str:
        stato = ("caricato" if self._vero is not None
                 else "assente" if self._provato else "non ancora caricato")
        return f"<ModuloPigro {self._nome}: {stato}>"


def _imposta_pyautogui(modulo: Any) -> None:
    modulo.FAILSAFE = True      # mouse in un angolo = tutto si ferma
    modulo.PAUSE = 0.05         # respiro fra un'azione e l'altra


# I due nomi che il resto del progetto importa da qui. `pyautogui` e'
# annotato Any perche' e' un modulo intero: elencarne gli attributi non
# aiuterebbe nessuno.
pyautogui: Any = ModuloPigro("pyautogui", _imposta_pyautogui)

# Lo stesso oggetto, sotto il nome che i moduli usavano per chiedersi
# "c'e'?". Un `if PYAUTOGUI_C_E:` adesso carica la libreria e risponde.
PYAUTOGUI_C_E: Any = pyautogui

# OpenCV: 82 ms, e serve solo per la webcam. Finche' pyautogui era acceso
# all'avvio se lo tirava dietro da solo e renderlo pigro non avrebbe
# cambiato niente; adesso che pyautogui aspetta, questi 82 ms si possono
# aspettare anche loro.
cv2: Any = ModuloPigro("cv2")
CV2_C_E: Any = cv2
