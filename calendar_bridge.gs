/**
 * ══════════════════════════════════════════════════════════════════════
 *  PONTE FRA V.O.I.D. E GOOGLE CALENDAR
 * ══════════════════════════════════════════════════════════════════════
 *
 * PERCHÉ ESISTE
 * Il modo normale di parlare con Google Calendar è l'API ufficiale, che
 * per funzionare vuole un progetto su Google Cloud. Quel progetto è
 * gratuito — Google lo scrive nero su bianco — ma per crearlo bisogna
 * passare dalla console di Google Cloud, che è la pagina dove Google
 * propone la fatturazione e da cui si esce convinti che costi qualcosa.
 *
 * Questo ponte fa la stessa identica cosa senza quella console: è uno
 * script che gira dentro il TUO account Google, e V.O.I.D. lo chiama via
 * HTTPS. Niente progetto, niente carta di credito, niente schermata di
 * consenso da pubblicare, niente token che scade dopo sette giorni.
 *
 * COME È FATTO, E PERCHÉ COSÌ
 * Lo script risponde con lo STESSO JSON che risponderebbe l'API ufficiale
 * di Google (stessi campi, stessa forma). Non è un vezzo: è quello che
 * permette a V.O.I.D. di cambiare strada senza cambiare nient'altro, e
 * di avere una sola versione di tutto il resto — date, elenchi, ricerca,
 * messaggi d'errore. Se un giorno il ponte sparisse, V.O.I.D. tornerebbe
 * all'API ufficiale senza accorgersene.
 *
 * COME SI INSTALLA (una volta sola, cinque minuti)
 *   1. vai su  https://script.google.com  →  "Nuovo progetto"
 *   2. nel file "Codice.gs" seleziona tutto e incolla TUTTO questo file
 *      (setup_calendar_bridge.py te lo mette già negli appunti)
 *   3. salva con Ctrl+S
 *   4. "Implementa" (Deploy) → "Nuova implementazione"
 *   5. accanto a "Seleziona tipo" premi l'ingranaggio → "App web"
 *   6. compila così:
 *        Descrizione       : V.O.I.D.
 *        Esegui come       : Me (il tuo indirizzo)
 *        Chi ha accesso    : Chiunque
 *      e premi "Implementa"
 *   7. Google chiede l'autorizzazione — "Autorizza accesso" → scegli il
 *      tuo account → "Avanzate" → "Vai a ... (non sicuro)" → "Consenti".
 *      L'avviso c'è perché lo script è tuo e non è pubblicato: è la
 *      stessa cosa dell'avviso che si vede con qualunque app personale.
 *   8. copia l'indirizzo che finisce con  /exec  e dallo a V.O.I.D.:
 *      python setup_calendar_bridge.py
 *
 * ⚠️  QUELL'INDIRIZZO È UNA PASSWORD
 * Chi lo ha può leggere e cancellare il tuo calendario, senza altre
 * credenziali. Non incollarlo in una chat, in un repository o in una
 * schermata condivisa. Se ti accorgi che è uscito: "Implementa" →
 * "Gestisci implementazioni" → archivia quella e fanne una nuova, poi
 * rilancia setup_calendar_bridge.py con il nuovo indirizzo.
 *
 * COSA NON SA FARE (di proposito)
 * Gli inviti ad altri, i calendari condivisi e i promemoria degli eventi
 * stanno fuori: sono permessi che V.O.I.D. non chiede. E la ricerca per
 * parole guarda titolo, luogo e descrizione — non tutto il resto.
 */

// Il fuso in cui lo script legge e scrive gli orari. Deve essere quello
// in cui V.O.I.D. ragiona (la voce "timezone" di config/api_keys.json),
// altrimenti un appuntamento delle 15:00 finirebbe segnato alle 13:00.
var FUSO = "Europe/Rome";


// ════════════════════════════════════════════════════════════════════
//  Ingresso
// ════════════════════════════════════════════════════════════════════

/**
 * Aprire l'indirizzo nel browser deve dire che il ponte è vivo, senza
 * toccare il calendario: è il modo più veloce per capire se l'URL è
 * quello giusto prima ancora di darlo a V.O.I.D.
 */
function doGet() {
  return rispondi({
    ok: true,
    ponte: "V.O.I.D.",
    messaggio: "Il ponte è attivo. Ora passa questo indirizzo a setup_calendar_bridge.py."
  });
}

function doPost(e) {
  var richiesta;
  try {
    richiesta = JSON.parse(e.postData.contents);
  } catch (err) {
    return rispondi({ ok: false, stato: 400, errore: "Richiesta illeggibile." });
  }
  try {
    return rispondi({ ok: true, dati: instrada(richiesta) });
  } catch (err) {
    // Gli errori "previsti" portano con sé uno stato in stile HTTP: è
    // quello che permette a V.O.I.D. di tradurli nella stessa frase che
    // userebbe con l'API ufficiale.
    return rispondi({
      ok: false,
      stato: err.stato || 500,
      errore: String(err.message || err)
    });
  }
}

function rispondi(oggetto) {
  return ContentService
    .createTextOutput(JSON.stringify(oggetto))
    .setMimeType(ContentService.MimeType.JSON);
}

function errore(stato, messaggio) {
  var e = new Error(messaggio);
  e.stato = stato;
  return e;
}


// ════════════════════════════════════════════════════════════════════
//  Instradamento
// ════════════════════════════════════════════════════════════════════

/**
 * I percorsi sono quelli dell'API ufficiale di Google, tradotti in
 * chiamate a CalendarApp. Tutto il resto dello script non sa che esiste
 * un protocollo: riceve già i pezzi smontati.
 */
function instrada(richiesta) {
  var metodo = String(richiesta.method || "GET").toUpperCase();
  var percorso = String(richiesta.path || "");
  var parametri = richiesta.params || {};
  var corpo = richiesta.body || {};

  if (percorso === "/users/me/calendarList") {
    return elencoCalendari();
  }

  var pezzi = /^\/calendars\/([^/]+)\/events(?:\/(.+))?$/.exec(percorso);
  if (!pezzi) {
    throw errore(400, "Percorso non riconosciuto: " + percorso);
  }
  var idCalendario = decodeURIComponent(pezzi[1]);
  var idEvento = pezzi[2] ? decodeURIComponent(pezzi[2]) : "";

  if (!idEvento) {
    if (metodo === "GET") return elencoEventi(idCalendario, parametri);
    if (metodo === "POST") return creaEvento(idCalendario, corpo);
  } else {
    if (metodo === "GET") return leggiEvento(idCalendario, idEvento);
    if (metodo === "PATCH") return aggiornaEvento(idCalendario, idEvento, corpo);
    if (metodo === "DELETE") return cancellaEvento(idCalendario, idEvento);
  }
  throw errore(400, "Il metodo " + metodo + " qui non è previsto.");
}

function calendario(id) {
  if (!id || id === "primary") {
    return CalendarApp.getDefaultCalendar();
  }
  var cal = CalendarApp.getCalendarById(id);
  if (!cal) {
    throw errore(404, "Non trovo il calendario «" + id + "».");
  }
  return cal;
}

/**
 * L'id che V.O.I.D. vede è l'iCalUID (quello che finisce con
 * "@google.com"): è l'unico che CalendarApp sappia ritrovare. Si cerca
 * prima nel calendario giusto e poi ovunque, perché un impegno letto da
 * un elenco potrebbe stare su un calendario diverso da quello nominato.
 */
function trovaEvento(idCalendario, idEvento) {
  var ev = null;
  try {
    ev = calendario(idCalendario).getEventById(idEvento);
  } catch (err) {
    ev = null;
  }
  if (!ev) {
    try {
      ev = CalendarApp.getEventById(idEvento);
    } catch (err) {
      ev = null;
    }
  }
  return ev;
}


// ════════════════════════════════════════════════════════════════════
//  Le cinque operazioni
// ════════════════════════════════════════════════════════════════════

function elencoCalendari() {
  var predefinito = CalendarApp.getDefaultCalendar();
  var idPredefinito = predefinito ? predefinito.getId() : "";
  return {
    items: CalendarApp.getAllCalendars().map(function (cal) {
      return {
        id: cal.getId(),
        summary: cal.getName(),
        primary: cal.getId() === idPredefinito
      };
    })
  };
}

function elencoEventi(idCalendario, parametri) {
  var cal = calendario(idCalendario);
  var da = parametri.timeMin ? new Date(parametri.timeMin) : new Date();
  // Senza una fine si guarda un anno avanti — ma da ADESSO, non da `da`.
  // Una ricerca comincia un anno indietro (serve per "quando era la
  // visita?"), e misurando la fine da lì la finestra si chiuderebbe oggi:
  // l'agenda di domani risulterebbe vuota e un impegno appena creato
  // introvabile. Si prende il più avanti dei due, così valgono sia la
  // ricerca all'indietro sia l'elenco di quello che deve ancora venire.
  var a = parametri.timeMax
    ? new Date(parametri.timeMax)
    : new Date(Math.max(Date.now(), da.getTime()) + 365 * 24 * 3600 * 1000);
  var quanti = Number(parametri.maxResults || 10);
  var cerca = String(parametri.q || "").toLowerCase().trim();

  var eventi = cal.getEvents(da, a);

  if (cerca) {
    eventi = eventi.filter(function (ev) {
      return (ev.getTitle() || "").toLowerCase().indexOf(cerca) >= 0
          || (ev.getLocation() || "").toLowerCase().indexOf(cerca) >= 0
          || (ev.getDescription() || "").toLowerCase().indexOf(cerca) >= 0;
    });
  }

  eventi.sort(function (x, y) { return x.getStartTime() - y.getStartTime(); });

  return { items: eventi.slice(0, quanti).map(serializza) };
}

function leggiEvento(idCalendario, idEvento) {
  var ev = trovaEvento(idCalendario, idEvento);
  if (!ev) {
    throw errore(404, "Non trovo quell'impegno.");
  }
  return serializza(ev);
}

function creaEvento(idCalendario, corpo) {
  var cal = calendario(idCalendario);
  var titolo = String(corpo.summary || "Senza titolo");
  var opzioni = {};
  if (corpo.location) opzioni.location = String(corpo.location);
  if (corpo.description) opzioni.description = String(corpo.description);

  var inizio = corpo.start || {};
  var fine = corpo.end || {};

  // Tutto il giorno: Google vuole la data di fine ESCLUSA, e V.O.I.D. la
  // manda già così. Se non arriva, un evento di un giorno finisce il
  // giorno dopo.
  if (inizio.date) {
    var dal = daGiorno(inizio.date);
    var al = fine.date ? daGiorno(fine.date)
                       : new Date(dal.getTime() + 24 * 3600 * 1000);
    return serializza(cal.createAllDayEvent(titolo, dal, al, opzioni));
  }

  if (!inizio.dateTime) {
    throw errore(400, "Manca l'orario di inizio.");
  }
  var a = daIstante(inizio.dateTime);
  var b = fine.dateTime ? daIstante(fine.dateTime)
                        : new Date(a.getTime() + 3600 * 1000);
  return serializza(cal.createEvent(titolo, a, b, opzioni));
}

function aggiornaEvento(idCalendario, idEvento, corpo) {
  var ev = trovaEvento(idCalendario, idEvento);
  if (!ev) {
    throw errore(404, "Non trovo quell'impegno.");
  }

  if (corpo.summary) ev.setTitle(String(corpo.summary));
  if (corpo.location !== undefined) ev.setLocation(String(corpo.location));
  if (corpo.description !== undefined) ev.setDescription(String(corpo.description));

  var inizio = corpo.start || {};
  var fine = corpo.end || {};
  if (inizio.dateTime || fine.dateTime) {
    var a = inizio.dateTime ? daIstante(inizio.dateTime) : ev.getStartTime();
    var b = fine.dateTime ? daIstante(fine.dateTime) : ev.getEndTime();
    if (ev.isAllDayEvent()) {
      ev.setAllDayDates(a, b);
    } else {
      ev.setTime(a, b);
    }
  }

  return serializza(trovaEvento(idCalendario, idEvento));
}

function cancellaEvento(idCalendario, idEvento) {
  var ev = trovaEvento(idCalendario, idEvento);
  if (!ev) {
    throw errore(404, "Non trovo quell'impegno.");
  }
  // Se l'impegno fa parte di una serie ripetuta, CalendarApp non sa
  // cancellare la singola occorrenza: se ne va tutta la serie. V.O.I.D.
  // non crea serie, quindi capita solo con eventi creati a mano — ma
  // vale la pena saperlo.
  ev.deleteEvent();
  return null;
}


// ════════════════════════════════════════════════════════════════════
//  Da e verso il JSON dell'API ufficiale
// ════════════════════════════════════════════════════════════════════

function serializza(ev) {
  var fuori = {
    id: ev.getId(),
    summary: ev.getTitle(),
    // Gli eventi cancellati non arrivano fin qui: CalendarApp non li
    // restituisce affatto. Il campo serve perché V.O.I.D. lo controlla.
    status: "confirmed"
  };
  if (ev.getLocation()) fuori.location = ev.getLocation();
  if (ev.getDescription()) fuori.description = ev.getDescription();

  if (ev.isAllDayEvent()) {
    fuori.start = { date: isoGiorno(ev.getStartTime()) };
    fuori.end = { date: isoGiorno(ev.getEndTime()) };
  } else {
    fuori.start = { dateTime: isoIstante(ev.getStartTime()) };
    fuori.end = { dateTime: isoIstante(ev.getEndTime()) };
  }
  return fuori;
}

function duecifre(n) {
  return (n < 10 ? "0" : "") + n;
}

/** "2026-09-14", dalle componenti locali: mai da UTC, che sposterebbe il giorno. */
function isoGiorno(d) {
  return d.getFullYear() + "-" + duecifre(d.getMonth() + 1) + "-" + duecifre(d.getDate());
}

/** "2026-09-14T15:00:00+02:00": lo stesso formato che usa Google. */
function isoIstante(d) {
  var minuti = -d.getTimezoneOffset();
  var segno = minuti < 0 ? "-" : "+";
  var assoluto = Math.abs(minuti);
  return isoGiorno(d) + "T" + duecifre(d.getHours()) + ":" + duecifre(d.getMinutes())
       + ":00" + segno + duecifre(Math.floor(assoluto / 60)) + ":" + duecifre(assoluto % 60);
}

/** "2026-09-14" → la mezzanotte di quel giorno, ora locale. */
function daGiorno(iso) {
  var p = String(iso).split("-");
  return new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
}

/** Un istante ISO completo. new Date regge il fuso scritto in coda. */
function daIstante(iso) {
  var d = new Date(iso);
  if (isNaN(d.getTime())) {
    throw errore(400, "Data illeggibile: " + iso);
  }
  return d;
}
