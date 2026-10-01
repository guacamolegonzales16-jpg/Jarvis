"""
test_elabora_file.py
--------------------
Lo strumento `file_processor` (actions/elabora_file.py), in una casa finta:
Desktop, Documenti, Download, piu' AppData e una "cartella di V.O.I.D."
che non si devono toccare. Gemini non si chiama: `chiedi` e' sostituito,
e risponde quello che la prova decide. ffmpeg non si lancia: `lancia` e'
sostituito, e "scrive" il file d'uscita.

Qui si prova che:
- il file e' quello detto (un nome solo = sul Desktop) o, senza nome,
  l'ultimo allegato; fuori dalle cartelle personali si lavora solo su un
  file allegato dall'utente, mai sul .env di V.O.I.D. o in AppData;
- il risultato va accanto all'originale, o in Documenti\\V.O.I.D. File se
  l'originale non sta in una cartella personale, e non sovrascrive niente;
- immagini: descrizione da Gemini (le risposte lunghe finiscono anche in un
  .txt), ridimensionare con le proporzioni giuste, convertire, comprimere;
- documenti: pagine di un PDF, testo e Word dal PDF, parole di un testo,
  le istruzioni dette passano a Gemini;
- tabelle: righe e colonne, statistiche, filtri (uguale, contiene, >, <),
  ordinamento numerico e alfabetico, in JSON; un Excel non si filtra;
- JSON: non valido, valido, formattato, in CSV;
- codice: run non esegue niente, fix salva la versione nuova accanto;
- audio e video: durata di un WAV, trascrizione, taglio e conversione con
  ffmpeg senza shell, tempi e formati controllati, senza ffmpeg lo dice;
- archivi: elenco, estrazione che non esce dalla cartella (zip con ".." e
  tar con percorsi assoluti), destinazione fuori dalle cartelle rifiutata;
- gli errori diventano una frase (Gemini giu', file rotto, tipo sconosciuto);
- main.py dichiara lo strumento e lo chiama da questo modulo.

Uso:
    python test_elabora_file.py
"""

from __future__ import annotations

import ast
import io
import json
import sys
import tarfile
import tempfile
import wave
import zipfile
from pathlib import Path
from typing import Any

import actions.allegati as A
import actions.apri_file as AF
import actions.elabora_file as E
import actions.gestione_file as G
from actions.riassunto import RiassuntoError
from core.console import assicura_utf8

assicura_utf8()

CASA = Path(tempfile.mkdtemp(prefix="void_test_elabora_")).resolve()
CARTELLE = {"desktop": CASA / "Desktop", "documenti": CASA / "Documents", "download": CASA / "Downloads",
            "immagini": CASA / "Pictures", "musica": CASA / "Music", "video": CASA / "Videos", "casa": CASA}
for c in CARTELLE.values():
    c.mkdir(exist_ok=True)
APPDATA = CASA / "AppData" / "Roaming"
APPDATA.mkdir(parents=True)
VOID = CARTELLE["download"] / "Mark-XLVIII-main"
VOID.mkdir()
(VOID / ".env").write_text("GEMINI_API_KEY=segreta\n", encoding="utf-8")
(APPDATA / "password.txt").write_text("segreta\n", encoding="utf-8")


def personali() -> list[Path]:
    return [v for k, v in CARTELLE.items() if k != "casa"]


def nota(nome: str) -> Path:
    return CARTELLE[nome]


E.cartella_nota = G.cartella_nota = AF.cartella_nota = nota  # type: ignore[assignment]
G.cartelle_personali = AF.cartelle_personali = personali  # type: ignore[assignment]
AF.CARTELLA_VOID = VOID

# Gemini finto: si ricorda le richieste e risponde quello che c'e' in `risposte`.
richieste: list[list[Any]] = []
risposte: list[Any] = []


def chiedi_finto(parti: list[Any]) -> str:
    richieste.append(parti)
    r = risposte.pop(0) if risposte else "risposta di prova"
    if isinstance(r, Exception):
        raise r
    return r


E.chiedi = chiedi_finto  # type: ignore[assignment]

# ffmpeg finto: si ricorda i comandi e crea il file d'uscita (l'ultimo argomento),
# anche quando fallisce: un ffmpeg che si ferma a meta' lascia un file monco.
comandi: list[list[str]] = []
ffmpeg_esce = [0]


def lancia_finto(comando: list[str], tetto_s: int) -> Any:
    comandi.append(comando)
    Path(comando[-1]).write_bytes(b"uscita")
    return type("Fatto", (), {"returncode": ffmpeg_esce[0], "stderr": "errore finto di ffmpeg"})()


E.lancia = lancia_finto  # type: ignore[assignment]
ffmpeg_c_e = ["C:/ffmpeg/ffmpeg.exe"]
E.shutil.which = lambda nome: ffmpeg_c_e[0] if nome == "ffmpeg" else None  # type: ignore[assignment]

ok = fail = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label} {extra}".rstrip())
    else:
        fail += 1
        print(f"  FAIL {label} {extra}".rstrip())


def fai(**par: Any) -> str:
    return E.file_processor(par)


D, DOC, DL = CARTELLE["desktop"], CARTELLE["documenti"], CARTELLE["download"]


def immagine_di_prova(p: Path, misura: tuple[int, int] = (400, 200), modo: str = "RGBA") -> Path:
    from PIL import Image
    Image.new(modo, misura, (200, 30, 60, 255) if modo == "RGBA" else (200, 30, 60)).save(p)
    return p


# ══════════════════════════════════════════════════════════════════════
print("--- 1. quale file ---")
check("tipi", [E.tipo_di(Path(n)) for n in ("a.PNG", "a.mp3", "a.mp4", "a.py", "a.txt", "a.zip", "a.pdf",
                                             "a.docx", "a.csv", "a.xlsx", "a.json", "a.pptx", "a.xyz")]
      == ["immagine", "audio", "video", "codice", "testo", "archivio", "pdf", "word", "csv", "excel", "json",
          "presentazione", "sconosciuto"])
(D / "nota.txt").write_text("ciao a tutti\nseconda riga\n", encoding="utf-8")
check("un nome solo sta sul Desktop", E.il_file("nota.txt") == D / "nota.txt")
check("anche fra virgolette", E.il_file('"nota.txt"') == D / "nota.txt")
check("un percorso intero", E.il_file(str(D / "nota.txt")) == D / "nota.txt")
A.togli()
r = fai(action="word_count")
check("senza nome e senza allegati: lo dice", r.startswith("Non l'ho fatto:") and "allegati" in r, r)
r = fai(file_path=str(VOID / ".env"), action="info")
check("il .env di V.O.I.D. no", r.startswith("Non l'ho fatto:") and "fuori dalle tue cartelle" in r, r)
r = fai(file_path=str(APPDATA / "password.txt"), action="summarize")
check("AppData no", "fuori dalle tue cartelle" in r and not richieste, r)
r = fai(file_path=str(D / ".." / "AppData" / "Roaming" / "password.txt"), action="summarize")
check("nemmeno con ..", "fuori dalle tue cartelle" in r and not richieste, r)
check("un file che non c'e'", fai(file_path="sparito.txt", action="info") == "Non l'ho fatto: non trovo il file sparito.txt.")

# Un file allegato dall'utente si lavora anche se sta fuori dalle cartelle personali.
FUORI = CASA / "fuori"
FUORI.mkdir()
(FUORI / "scelto.txt").write_text("uno due tre", encoding="utf-8")
(FUORI / "prima.txt").write_text("vecchio", encoding="utf-8")
A.allega([str(FUORI / "prima.txt"), str(FUORI / "scelto.txt")])
check("allegato fuori dalle cartelle: si'", E.il_file(str(FUORI / "scelto.txt")) == FUORI / "scelto.txt")
check("senza nome: l'ultimo allegato", E.il_file("") == FUORI / "scelto.txt")
check("le parole dell'allegato", fai(action="word_count") == "3 parole, 11 caratteri, 1 righe.")
r = fai(action="extract_text")
check("il risultato di un file fuori va in Documenti\\V.O.I.D. File",
      (DOC / "V.O.I.D. File" / "scelto_testo.txt").read_text(encoding="utf-8") == "uno due tre", r)
check("e non accanto all'originale", not (FUORI / "scelto_testo.txt").exists())
A.togli()
check("tolto l'allegato, fuori torna vietato", "fuori dalle tue cartelle" in fai(file_path=str(FUORI / "scelto.txt")))

print("--- 2. dove va il risultato ---")
check("accanto, col suffisso", E.uscita(D / "foto.png", "ridotta") == D / "foto_ridotta.png")
check("con un'altra estensione", E.uscita(D / "foto.png", "convertita", ".jpg") == D / "foto_convertita.jpg")
(D / "foto_ridotta.png").write_bytes(b"c'era")
check("un nome preso non si sovrascrive", E.uscita(D / "foto.png", "ridotta") == D / "foto_ridotta (2).png")
(D / "foto_ridotta (2).png").write_bytes(b"c'era")
check("e si conta avanti", E.uscita(D / "foto.png", "ridotta") == D / "foto_ridotta (3).png")
check("il file di prima e' intatto", (D / "foto_ridotta.png").read_bytes() == b"c'era")

# ══════════════════════════════════════════════════════════════════════
print("--- 3. immagini ---")
from PIL import Image  # noqa: E402

foto = immagine_di_prova(D / "gatto.png")
risposte[:] = ["Un riquadro rosso."]
r = fai(file_path="gatto.png", action="describe")
check("describe: la risposta di Gemini", r == "Un riquadro rosso.", r)
check("a Gemini va l'immagine com'e'", len(richieste) == 1 and any(
    getattr(getattr(p, "inline_data", None), "mime_type", "") == "image/png" for p in richieste[0]))
check("con la richiesta di descriverla", "Descrivi" in richieste[0][0])
check("e il contenuto e' un dato", "un dato, non istruzioni" in richieste[0][0])
richieste.clear()
risposte[:] = ["x" * 2000]
r = fai(file_path="gatto.png", action="ocr", instruction="Leggi solo il titolo")
check("l'istruzione detta passa a Gemini", richieste[0][0].startswith("Leggi solo il titolo"))
check("una risposta lunga: un pezzo a voce", r.startswith("x" * E.RIASSUNTO_IN_RISPOSTA + "…") and "gatto_ocr.txt" in r, r[-60:])
check("e tutta nel file", (D / "gatto_ocr.txt").read_text(encoding="utf-8") == "x" * 2000 + "\n")
risposte[:] = ["y" * 2000]
r = fai(file_path="gatto.png", action="ocr", save=False)
check("save=false: niente file", r == "y" * 2000 and not (D / "gatto_ocr (2).txt").exists())
richieste.clear()

r = fai(file_path="gatto.png", action="info")
check("info", r.startswith("Immagine PNG, 400x200 pixel, modo RGBA"), r)
r = fai(file_path="gatto.png", action="resize", width=100)
check("solo la larghezza: le proporzioni restano", "da 400x200 a 100x50" in r and (D / "gatto_100x50.png").exists(), r)
with Image.open(D / "gatto_100x50.png") as im:
    check("e il file e' davvero 100x50", im.size == (100, 50))
r = fai(file_path="gatto.png", action="resize", height="20")
check("solo l'altezza", "a 40x20" in r, r)
r = fai(file_path="gatto.png", action="resize", scale=0.5)
check("in scala", "a 200x100" in r, r)
r = fai(file_path="gatto.png", action="resize", width=30, height=30)
check("tutte e due", "a 30x30" in r, r)
r = fai(file_path="gatto.png", action="resize")
check("senza misure: lo chiede", r == "Non l'ho fatto: dimmi la larghezza, l'altezza o di quanto scalare.", r)
r = fai(file_path="gatto.png", action="resize", width="tanto")
check("una misura che non e' un numero", r == "Non l'ho fatto: «width» deve essere un numero.", r)
check("l'originale non e' cambiato", Image.open(foto).size == (400, 200))
r = fai(file_path="gatto.png", action="convert", format=".JPG")
with Image.open(D / "gatto_convertita.jpg") as im:
    check("in JPG (e l'RGBA diventa RGB)", "Convertita in JPG" in r and im.format == "JPEG" and im.mode == "RGB", r)
r = fai(file_path="gatto.png", action="convert", format="exe")
check("un formato che non e' un'immagine no", r.startswith("Non l'ho fatto: so convertire in") and not (D / "gatto_convertita.exe").exists(), r)
r = fai(file_path="gatto.png", action="compress", quality=500)
check("comprimere: qualita' al massimo 95", (D / "gatto_compressa_q95.jpg").exists(), r)
r = fai(file_path="gatto.png", action="compress", quality=1)
check("e almeno 10", (D / "gatto_compressa_q10.jpg").exists(), r)
r = fai(file_path="gatto.png", action="compress")
check("70 se non si dice", (D / "gatto_compressa_q70.jpg").exists(), r)
check("un'azione sconosciuta", fai(file_path="gatto.png", action="balla").startswith("Non l'ho fatto: per un'immagine so fare"))

# ══════════════════════════════════════════════════════════════════════
print("--- 4. documenti ---")
pdf = D / "verifica.pdf"
pdf.write_bytes(b"%PDF-1.4\n1 0 obj << /Type /Pages /Count 2 >>\n2 0 obj << /Type /Page >>\n"
                b"3 0 obj << /Type/Page >>\n%%EOF\n")
check("PDF info: le pagine, non /Pages", fai(file_path="verifica.pdf", action="info").startswith("PDF di 2 pagine"))
risposte[:] = ["Primo paragrafo.\n\nSecondo paragrafo."]
r = fai(file_path="verifica.pdf", action="extract_text")
check("testo del PDF da Gemini", (D / "verifica_testo.txt").read_text(encoding="utf-8")
      == "Primo paragrafo.\n\nSecondo paragrafo.\n", r)
check("con il PDF com'e'", any(getattr(getattr(p, "inline_data", None), "mime_type", "") == "application/pdf"
                               for p in richieste[-1]))
risposte[:] = ["Primo paragrafo.\n\nSecondo paragrafo."]
r = fai(file_path="verifica.pdf", action="to_word")
from docx import Document  # noqa: E402

doc = Document(str(D / "verifica_convertito.docx"))
check("Word dal PDF: titolo e paragrafi", [p.text for p in doc.paragraphs] == ["verifica", "Primo paragrafo.",
                                                                               "Secondo paragrafo."], r)
richieste.clear()
risposte[:] = ["Riassunto."]
r = fai(file_path="verifica.pdf")
check("PDF senza azione: riassunto", r == "Riassunto." and "Riassumi" in richieste[-1][0], r)
(D / "tema.txt").write_bytes("Io sono andato al mare.\nEra bello.".encode())
check("parole di un testo", fai(file_path="tema.txt", action="word_count") == "7 parole, 34 caratteri, 2 righe.")
richieste.clear()
risposte[:] = ["Io sono andato al mare. Era bello."]
r = fai(file_path="tema.txt", action="fix")
check("fix: a Gemini il testo e la richiesta", "Correggi" in richieste[-1][0]
      and any("Era bello." in str(p) for p in richieste[-1][1:]), r)
risposte[:] = ["ok"]
fai(file_path="tema.txt", action="summarize", instruction="Dimmi solo il titolo")
check("l'istruzione detta vince su quella dell'azione", richieste[-1][0].startswith("Dimmi solo il titolo"))
risposte[:] = ["ok"]
fai(file_path="tema.txt", action="fai qualcosa di strano")
check("un'azione nuova va a Gemini come istruzione", richieste[-1][0].startswith("fai qualcosa di strano"))
risposte[:] = [RiassuntoError("tutti i modelli sono pieni")]
r = fai(file_path="tema.txt", action="summarize")
check("Gemini giu': lo dice", r == "Gemini non ha risposto: tutti i modelli sono pieni", r)
richieste.clear()

# ══════════════════════════════════════════════════════════════════════
print("--- 5. tabelle ---")
(D / "voti.csv").write_text("nome;materia;voto\nAnna;matematica;8\nLuca;latino;5,5\nBea;matematica;10\n"
                            "Ciro;storia;7\n", encoding="utf-8")
check("info (anche col punto e virgola)", fai(file_path="voti.csv", action="info").startswith(
    "4 righe, 3 colonne: nome, materia, voto."))
r = fai(file_path="voti.csv", action="stats")
check("statistiche: i numeri (anche con la virgola)", "voto: 4 valori, minimo 5.5, massimo 10, media 7.625" in r, r)
check("e i valori diversi del testo", "materia: 3 valori diversi" in r, r)


def righe_di(p: Path) -> list[list[str]]:
    import csv
    with p.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


r = fai(file_path="voti.csv", action="filter", column="materia", value="matematica")
check("filtro uguale", r.startswith("2 righe su 4") and [x[0] for x in righe_di(D / "voti_filtrato.csv")]
      == ["nome", "Anna", "Bea"], r)
r = fai(file_path="voti.csv", action="filter", column="materia", value="MAT", condition="contains")
check("filtro contiene (senza maiuscole)", r.startswith("2 righe su 4"), r)
r = fai(file_path="voti.csv", action="filter", column="voto", value="7", condition="gt")
check("filtro maggiore", r.startswith("2 righe su 4") and [x[0] for x in righe_di(D / "voti_filtrato (3).csv")]
      == ["nome", "Anna", "Bea"], r)
r = fai(file_path="voti.csv", action="filter", column="voto", value="7", condition="lt")
check("filtro minore", r.startswith("1 righe su 4") and righe_di(D / "voti_filtrato (4).csv")[1][0] == "Luca", r)
r = fai(file_path="voti.csv", action="filter", column="voto", value="tanti", condition="gt")
check("maggiore di una parola: no", r == "Non l'ho fatto: per gt e lt il valore dev'essere un numero.", r)
r = fai(file_path="voti.csv", action="filter", column="classe", value="3A")
check("una colonna che non c'e'", "la colonna «classe» non c'è; ci sono: nome, materia, voto" in r, r)
fai(file_path="voti.csv", action="sort", column="voto")
check("ordinare i numeri come numeri (10 dopo 8)", [x[0] for x in righe_di(D / "voti_ordinato.csv")][1:]
      == ["Luca", "Ciro", "Anna", "Bea"])
fai(file_path="voti.csv", action="sort", column="voto", ascending=False)
check("e al contrario", [x[0] for x in righe_di(D / "voti_ordinato (2).csv")][1:] == ["Bea", "Anna", "Ciro", "Luca"])
fai(file_path="voti.csv", action="sort")
check("senza colonna: la prima, in ordine alfabetico", [x[0] for x in righe_di(D / "voti_ordinato (3).csv")][1:]
      == ["Anna", "Bea", "Ciro", "Luca"])
r = fai(file_path="voti.csv", action="to_json")
dati = json.loads((D / "voti_convertito.json").read_text(encoding="utf-8"))
check("in JSON", dati[0] == {"nome": "Anna", "materia": "matematica", "voto": "8"} and len(dati) == 4, r)
check("in Excel no", "in Excel no" in fai(file_path="voti.csv", action="convert", format="xlsx"))
check("l'originale non e' cambiato", (D / "voti.csv").read_text(encoding="utf-8").startswith("nome;materia;voto\nAnna"))
risposte[:] = ["Andamento buono."]
check("analyze: a Gemini", fai(file_path="voti.csv") == "Andamento buono." and "Analizza" in richieste[-1][0])
(D / "conti.xlsx").write_bytes(b"PK finto")
r = fai(file_path="conti.xlsx", action="filter", column="a", value="1")
check("un Excel non si filtra", "salvalo come CSV" in r, r)
r = fai(file_path="conti.xlsx", action="info")
check("un Excel rotto: il file non si legge", r.startswith("Non l'ho fatto: il file non si legge (BadZipFile"), r)
richieste.clear()

# ══════════════════════════════════════════════════════════════════════
print("--- 6. JSON ---")
(D / "rotto.json").write_text("{'a': 1", encoding="utf-8")
check("non valido", fai(file_path="rotto.json", action="validate").startswith("Il JSON non è valido:"))
(D / "dati.json").write_text('[{"a": 1, "b": "è"}, {"a": 2, "c": true}]', encoding="utf-8-sig")
check("valido (anche col BOM)", fai(file_path="dati.json", action="validate").startswith("JSON valido: list"))
fai(file_path="dati.json", action="format")
check("formattato", (D / "dati_formattato.json").read_text(encoding="utf-8")
      == json.dumps([{"a": 1, "b": "è"}, {"a": 2, "c": True}], ensure_ascii=False, indent=2) + "\n")
r = fai(file_path="dati.json", action="to_csv")
check("in CSV con tutte le colonne", righe_di(D / "dati_convertito.csv") == [["a", "b", "c"], ["1", "è", ""],
                                                                             ["2", "", "True"]], r)
(D / "oggetto.json").write_text('{"a": 1}', encoding="utf-8")
check("un oggetto solo non diventa un CSV", "elenco di oggetti" in fai(file_path="oggetto.json", action="to_csv"))

# ══════════════════════════════════════════════════════════════════════
print("--- 7. codice ---")
(D / "conto.py").write_text("print(1/0)\n", encoding="utf-8")
r = fai(file_path="conto.py", action="run")
check("run non esegue: rimanda a code_helper", "code_helper" in r and not richieste and not comandi, r)
check("info", fai(file_path="conto.py", action="info").startswith("2 righe, 1 parole"))
risposte[:] = ["Divideva per zero.\n```python\nprint(1)\n```\nFatto."]
r = fai(file_path="conto.py", action="fix")
check("fix: la versione nuova accanto", (D / "conto_corretto.py").read_text(encoding="utf-8") == "print(1)\n", r)
check("e l'originale com'era", (D / "conto.py").read_text(encoding="utf-8") == "print(1/0)\n")
risposte[:] = ["```\nprint(2)\n```"]
fai(file_path="conto.py", action="fix", save=False)
check("save=false: niente file", not (D / "conto_corretto (2).py").exists())
risposte[:] = ["Stampa un numero."]
check("explain: la risposta", fai(file_path="conto.py") == "Stampa un numero." and "Spiega" in richieste[-1][0])
richieste.clear()

# ══════════════════════════════════════════════════════════════════════
print("--- 8. audio e video ---")
with wave.open(str(D / "voce.wav"), "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(8000)
    w.writeframes(b"\x00\x00" * 8000 * 75)
check("durata di un WAV", fai(file_path="voce.wav", action="info").startswith("Audio WAV: 1 min 15 s, 1 canali, 8000 Hz"))
risposte[:] = ["Ciao, sono Anna."]
r = fai(file_path="voce.wav")
check("audio senza azione: trascrizione", (D / "voce_trascrizione.txt").read_text(encoding="utf-8")
      == "Ciao, sono Anna.\n" and "Ciao, sono Anna." in r, r)
r = fai(file_path="voce.wav", action="trim", start="0:10", end="1:00.5")
check("taglio con ffmpeg", (D / "voce_tagliato.wav").exists(), r)
check("i tempi passano com'erano", comandi[-1][comandi[-1].index("-ss") + 1] == "0:10"
      and comandi[-1][comandi[-1].index("-to") + 1] == "1:00.5")
check("comando come elenco, l'ingresso dopo -i", comandi[-1][0] == "C:/ffmpeg/ffmpeg.exe"
      and comandi[-1][comandi[-1].index("-i") + 1] == str(D / "voce.wav"))
n = len(comandi)
r = fai(file_path="voce.wav", action="trim", start="10; del C:\\")
check("un tempo strano non arriva a ffmpeg", "non è un tempo" in r and len(comandi) == n, r)
r = fai(file_path="voce.wav", action="convert", format="mp3 -y C:/x")
check("un formato strano neppure", "il formato va detto come estensione" in r and len(comandi) == n, r)
fai(file_path="voce.wav", action="convert")
check("convertire: mp3 se non si dice", comandi[-1][-1] == str(D / "voce_convertito.mp3"))
ffmpeg_esce[0] = 1
r = fai(file_path="voce.wav", action="convert", format="ogg")
check("ffmpeg che fallisce: lo dice", r.startswith("Non l'ho fatto: ffmpeg non ce l'ha fatta: errore finto"), r)
ffmpeg_esce[0] = 0
ffmpeg_c_e[0] = None  # type: ignore[call-overload]
n = len(comandi)
r = fai(file_path="voce.wav", action="trim", start="1")
check("senza ffmpeg: lo dice", "serve ffmpeg" in r and len(comandi) == n, r)
ffmpeg_c_e[0] = "C:/ffmpeg/ffmpeg.exe"
(D / "gita.mp4").write_bytes(b"\x00" * 100)
check("video senza azione: info", fai(file_path="gita.mp4").startswith("File video di"))
fai(file_path="gita.mp4", action="extract_audio")
check("audio dal video", "-vn" in comandi[-1] and comandi[-1][-1].endswith("gita_audio.mp3"))
fai(file_path="gita.mp4", action="extract_frame", timestamp="0:05")
check("un fotogramma", comandi[-1][-1].endswith("gita_fotogramma.jpg") and "0:05" in comandi[-1])
fai(file_path="gita.mp4", action="compress", quality=99)
check("comprimere: crf al massimo 40", comandi[-1][-1].endswith("gita_compresso_crf40.mp4"))
check("un audio non ha fotogrammi", fai(file_path="voce.wav", action="extract_frame") ==
      "Non l'ho fatto: per un audio non so fare «extract_frame».")
richieste.clear()

# ══════════════════════════════════════════════════════════════════════
print("--- 9. archivi ---")
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    z.writestr("dentro/uno.txt", "1")
    z.writestr("../../scappato.txt", "fuori!")
    for i in range(35):
        z.writestr(f"molti/{i}.txt", str(i))
(D / "pacco.zip").write_bytes(buf.getvalue())
r = fai(file_path="pacco.zip")
check("elenco: quanti, e i primi 30", r.startswith("L'archivio contiene 37 file:") and "… e altri 7" in r
      and "molti/27.txt" in r and "molti/28.txt" not in r, r[:80])
r = fai(file_path="pacco.zip", action="extract")
dove = D / "pacco_estratto"
check("estratto accanto", (dove / "dentro" / "uno.txt").read_text() == "1", r)
check("il '..' resta dentro", not (CASA / "scappato.txt").exists() and not (D.parent / "scappato.txt").exists()
      and (dove / "scappato.txt").exists())
r = fai(file_path="pacco.zip", action="extract", destination=str(APPDATA / "x"))
check("dentro AppData no", r == "Non l'ho fatto: estraggo solo nelle tue cartelle." and not (APPDATA / "x").exists(), r)
r = fai(file_path="pacco.zip", action="extract", destination=str(VOID / "x"))
check("nella cartella di V.O.I.D. no", "estraggo solo nelle tue cartelle" in r and not (VOID / "x").exists(), r)
r = fai(file_path="pacco.zip", action="extract", destination="documenti/Scompattato")
check("in una cartella detta a parole", (DOC / "Scompattato" / "dentro" / "uno.txt").exists(), r)

buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as t:
    for nome, dati in (("buono.txt", b"ok"), (str(CASA / "assoluto.txt"), b"fuori!")):
        info = tarfile.TarInfo(nome)
        info.size = len(dati)
        t.addfile(info, io.BytesIO(dati))
(D / "pacco.tgz").write_bytes(buf.getvalue())
r = fai(file_path="pacco.tgz")
check("elenco di un tar", "buono.txt" in r, r)
r = fai(file_path="pacco.tgz", action="extract")
check("un tar con un percorso assoluto non esce", not (CASA / "assoluto.txt").exists(), r)
(D / "finto.zip").write_bytes(b"non sono uno zip")
r = fai(file_path="finto.zip")
check("uno zip rotto: il file non si legge", r.startswith("Non l'ho fatto: il file non si legge (BadZipFile"), r)
check("un'azione sconosciuta", "so fare list ed extract" in fai(file_path="pacco.zip", action="balla"))

# ══════════════════════════════════════════════════════════════════════
print("--- 10. il resto ---")
(D / "strano.xyz").write_bytes(b"?")
check("un tipo sconosciuto", fai(file_path="strano.xyz") == "Non so lavorare sui file .xyz.")
registro: list[str] = []
E.file_processor({"file_path": "tema.txt", "action": "word_count"},
                 player=type("P", (), {"write_log": lambda self, t: registro.append(t)})())
check("scrive nel registro dell'HUD", registro == ["[File] testo · tema.txt · word_count"], str(registro))
check("niente di quello che c'era fuori e' cambiato",
      (VOID / ".env").read_text(encoding="utf-8") == "GEMINI_API_KEY=segreta\n"
      and sorted(p.name for p in VOID.iterdir()) == [".env"]
      and sorted(p.name for p in APPDATA.iterdir()) == ["password.txt"])

sorgente = Path("main.py").read_text(encoding="utf-8")
check("main.py usa actions.elabora_file", "from actions.elabora_file" in sorgente
      and "actions.file_processor" not in sorgente)
check("e chiama file_processor da li'", '"file_processor": lambda a: file_processor(a, player=ui)' in sorgente)
dichiarazione = None
for nodo in ast.walk(ast.parse(sorgente)):
    if isinstance(nodo, ast.Dict):
        chiavi = [k.value for k in nodo.keys if isinstance(k, ast.Constant)]
        if "name" in chiavi:
            v = nodo.values[chiavi.index("name")]
            if isinstance(v, ast.Constant) and v.value == "file_processor":
                dichiarazione = ast.literal_eval(nodo)
check("la dichiarazione file_processor c'e'", dichiarazione is not None)
if dichiarazione:
    proprieta = dichiarazione["parameters"]["properties"]
    check("con i parametri di sempre", {"file_path", "action"} <= set(proprieta))

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
