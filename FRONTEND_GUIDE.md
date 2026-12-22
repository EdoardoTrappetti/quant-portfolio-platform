# Front Io Investo — percorso semplice

## Avvio

Dalla radice del repository:

```sh
.venv/bin/python -m streamlit run app.py \
  --server.address 127.0.0.1 --server.port 8513 --theme.base light
```

Aprire `http://127.0.0.1:8513`. Non serve avviare anche il server API: il front utilizza direttamente lo stesso servizio verificato. Il comando resta attivo nel terminale; Ctrl+C lo ferma. Non sono stati pubblicati siti né aperti tunnel.

## Esperienza

- **Il tuo percorso**: importo o conto esistente, orizzonte, broker e preferenza di rischio in parole comuni. Il calcolo parte solo premendo “Crea la mia proposta”.
- **Scelta facoltativa**: categorie e strumenti del catalogo verificato; lettura del KID con identificazione dell'ISIN. Una lettura del documento non viene presentata come verifica ufficiale se manca la corrispondenza con l'archivio verificato.
- **Risultato**: distribuzione, importi visibili senza scorrimento orizzontale, costi ipotizzati, sovrapposizioni e fonti. I dettagli dei costi rimangono in una sezione espandibile. Nessun acquisto e nessuna connessione operativa al conto.
- **Come funziona**: spiegazione del percorso e dei limiti senza formule.
- **Statistiche avanzate**: storico delle operazioni simulate della strategia selezionata: acquisti, vendite, quantità teoriche, prezzi, controvalori, commissioni, spread, cambio e flussi di cassa. Filtri per data, strumento e lato; esportazione CSV filtrata e JSON completo. Non è un estratto conto reale.

Per le posizioni esistenti si inseriscono quantità, anche frazionate fino a otto decimali nella UI. Il backend conserva i controlli su quantità e budget. Se l'utente segnala titoli fuori elenco, il front non produce una rappresentazione incompleta del conto.

Il riepilogo conserva l'importo, il profilo e la data del calcolo. Cambiare campi non ricalcola automaticamente: una proposta precedente rimane identificata come tale. La creazione di un nuovo risultato non invia ordini. Il limite generale del 65% per ETF si può rimuovere esplicitamente; rimangono i limiti del profilo.

## Comunicazione e stile

Viola, lavanda, forme morbide, superfici chiare e tipografia senza grazie. Decorazioni create in CSS, senza dipendenze da immagini o font remoti. Etichette leggibili per le esposizioni; nomi ufficiali e documenti restano consultabili nei dettagli. Non si apre con Sharpe, volatilità o proiezioni di rendimento. Colori accompagnati da testi e percentuali; layout con adattamento CSS agli schermi stretti e rispetto delle preferenze di movimento ridotto.

I costi di operazione mostrati sono quelli dello scenario del motore (1 EUR e spread ipotizzato di 10 bps), non un preventivo completo Trade Republic. Le spese annue di gestione e le transazioni interne del fondo sono distinte e non vengono sottratte di nuovo dai rendimenti. Le condizioni effettive vanno verificate nel conto.

## File e manutenzione

- `app.py`: ingresso del nuovo front.
- `src/dashboard/investment_app.py`: pagine e collegamento al servizio.
- `src/dashboard/presentation.py`: formattazione e modelli di visualizzazione in italiano.
- `src/dashboard/style.css` e `.streamlit/config.toml`: identità visiva e tema.
- `research_app.py`: precedente dashboard storica conservata separatamente.
- `tests/test_friendly_front.py`: percorsi utente, errori, quantità frazionate e separazione delle statistiche.

Per i dati, il servizio applica gli stessi controlli documentati in `FRONTEND_BACKEND.md`. Quando il gate richiede aggiornamento:

```sh
.venv/bin/python -m src.operations.prepare_frontend
```

Se sono scaduti anche prezzi o fonti, serve il refresh descritto in quel documento. L'interfaccia non sostituisce dati mancanti o vecchi con esempi inventati.

```sh
.venv/bin/python -m unittest discover -s tests
```

## Statistiche della proposta

Crea la proposta: grafico storico, metriche, spiegazioni e limiti compaiono direttamente in **Il tuo percorso**, dopo la distribuzione e i costi. **Statistiche avanzate** contiene invece il registro delle operazioni simulate. Modificare preferenze senza ricalcolare non cambia le statistiche dell’ultima proposta. Tornando a “Il tuo percorso” le preferenze dell’ultimo calcolo vengono ripristinate. Non servono selettori separati del profilo o del metodo nella pagina delle statistiche.

Il primo accesso ricalcola mensilmente il modello sui prezzi archiviati, usando solo informazioni macro e rendimenti disponibili prima della decisione; gli accessi successivi riusano il risultato finché proposta, dati e motore rimangono identici. Non scarica dati e non richiede un nuovo calcolo della proposta. Le impronte dei file impediscono di attribuire a una proposta uno storico calcolato con fonti modificate.

Si cercano gli ultimi 36 mesi completi precedenti alla proposta. Se tutti gli strumenti scelti non hanno uno storico comune sufficiente per almeno 36 mesi di stima iniziale, il periodo viene accorciato e segnalato. Non si eliminano strumenti per allungare il grafico. Se non c’è un periodo valido, non vengono mostrate statistiche sostitutive.

I mesi con segnali macro indisponibili sono segnalati: si usa la regola del backtest già validato di mantenimento/ripristino dei limiti del profilo, senza inventare previsioni. È una simulazione storica della strategia con lo stesso universo e i parametri della proposta, non la ricostruzione delle operazioni personali o un risultato garantito. Per un conto esistente si parte dall’equivalente del patrimonio attuale come nuovo investimento storico. Restano le limitazioni dell’universo scelto oggi, degli storici del provider e dell’esecuzione ipotetica; le composizioni correnti non sono applicate al passato.

L’orizzonte scelto serve al criterio di allocazione, non estende la durata dello storico. L’eventuale inflazione assunta entra nel criterio di scelta; i risultati storici mostrati sono nominali in euro. Le spese annue sono già nei prezzi e non sono sottratte di nuovo.

Per stampare il riepilogo dell’ultima proposta anche da terminale:

```sh
.venv/bin/python -m src.portfolio.proposal_performance --latest
```

Per una proposta specifica:

```sh
.venv/bin/python -m src.portfolio.proposal_performance --proposal-id ID_DELLA_PROPOSTA
```

Il JSON è salvato in `data/processed/frontend_ready/api_runs/ID_DELLA_PROPOSTA/strategy_performance.json`. Nessun ordine viene inviato.

## Identità definitiva in viola

Io Investo usa lo stile viola/lavanda e la rosa dei venti su tutte le pagine e nei grafici. Il selettore delle alternative è stato rimosso; eventuali vecchie preferenze cromatiche della sessione vengono ignorate. Il nome rimane una scelta di identità, non una verifica di disponibilità del marchio.

## Aggiornamento direttamente dal sito

Accanto a “Crea la mia proposta” compare il motivo del blocco (dati da aggiornare, aggiornamento in corso oppure conto incompleto). Subito sotto, **Aggiorna i dati** avvia in background la procedura reale già utilizzata dal progetto: elenco broker, KID, composizioni, prezzi, dati macro e verifiche finali. Si vede la fase attuale e l’esito; non serve un terminale per il refresh. **Ricontrolla la disponibilità** rilegge l’esito senza avviare altri download.

L’aggiornamento continua cambiando pagina e si può riaprire dopo un ricaricamento. Un blocco condiviso sul processo impedisce download duplicati da più schede o sessioni locali. Durante il lavoro anche il servizio rifiuta nuove proposte. La cache del catalogo viene invalidata quando cambia lo stato: il calcolo torna disponibile solo dopo verifiche riuscite. Un processo interrotto o un fornitore non disponibile viene segnalato; non si usano dati inventati e non si rimuovono automaticamente strumenti problematici.

Il sito e il Mac devono restare attivi. Per questo progetto l’interprete OpenBB già installato è configurato sul server in `config/frontend_update.json` (`market_python`); spostando il progetto, va aggiornato quel percorso o installato OpenBB nell’ambiente del servizio. Nessun percorso, comando o credenziale è accettato dal browser. I dettagli diagnostici restano in `data/processed/frontend_ready/site_update/`; l’interfaccia non espone le eccezioni dei fornitori.

Il comando CLI di manutenzione rimane disponibile; non eseguirlo contemporaneamente a un aggiornamento dal sito. Nessun aggiornamento invia ordini o pubblica l’app su internet.

## Registro delle operazioni simulate

Il servizio `proposal_transactions(id)` deriva le quantità dal controvalore al prezzo medio di riferimento e dalla quotazione archiviata della stessa data. Il prezzo simulato di esecuzione è calcolato dal controvalore effettivo e include lo spread ipotizzato. I file prezzo devono corrispondere sia all’impronta della proposta originaria sia a quella della simulazione storica.

La tabella conserva acquisti e vendite nell’ordine della simulazione. La somma dei costi di ogni ordine deve coincidere con quella della decisione mensile e con il report complessivo. I mesi HOLD restano nella tabella delle decisioni mensili, con zero ordini e zero costi. Non vengono creati ordini fittizi per rappresentare quei mesi. Le spese annue dei fondi restano incorporate nei prezzi e non sono aggiunte ai costi degli ordini.

Le metriche in alto si riferiscono all’intero periodo; tabella, riepilogo filtrato e CSV seguono i filtri. Un volume è il controvalore positivo delle operazioni, incluse le vendite, non un rendimento o un nuovo versamento. Non si sommano quantità di ETF diversi. I flussi di cassa hanno segno negativo per gli acquisti e positivo per le vendite. Le frazioni sono unità teoriche della ricerca, non una conferma di frazionamento sul broker.

Anche per un conto esistente si tratta della simulazione storica della strategia: il progetto non dispone degli estratti conto personali e non ricostruisce operazioni reali non fornite dall’utente.

La futura preferenza “Da cosa ti vuoi proteggere?” è rinviata a un intervento separato su definizione degli scenari, stime e ottimizzazione. Non è stata introdotta come scelta grafica priva di effetto sull’allocatore.

## Leggibilità

Testo base a 18 px, note secondarie almeno 16 px e indicatori su due righe per evitare etichette o importi tagliati. Le note ripetute sono state ridotte; spiegazioni tecniche e limiti restano nelle sezioni apribili. Il periodo disponibile è espresso con mesi italiani in un riquadro lavanda, insieme alla frase «I rendimenti del passato non sono una garanzia per il futuro».

## Indicatore di caricamento

L’icona sportiva nativa è sostituita da un piccolo grafico viola che oscilla, con etichetta «Calcolo». È un’animazione decorativa, senza quotazioni né percentuali di avanzamento inventate. Rimangono il comando Stop e lo stato accessibile del caricamento. Con la preferenza di sistema per movimento ridotto il grafico diventa statico. La personalizzazione CSS è limitata a `stStatusWidgetRunningIcon` di Streamlit.
