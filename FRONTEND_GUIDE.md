# Front Io Investo — percorso semplice

## Avvio

Dalla radice del repository:

```sh
.venv/bin/python -m streamlit run app.py \
  --server.address 127.0.0.1 --server.port 8513 --theme.base light
```

Aprire `http://127.0.0.1:8513`. Non serve avviare anche il server API: il front utilizza direttamente lo stesso servizio verificato. Il comando resta attivo nel terminale; Ctrl+C lo ferma. L’anteprima locale è distinta dal sito pubblicato su Streamlit.

## Esperienza

- **Il tuo percorso**: importo o conto esistente, orizzonte, broker e preferenza di rischio in parole comuni. Il calcolo parte solo premendo “Crea la mia proposta”.
- **Scelta facoltativa**: categorie e strumenti del catalogo verificato; lettura del KID con identificazione dell'ISIN. Una lettura del documento non viene presentata come verifica ufficiale se manca la corrispondenza con l'archivio verificato.
- **Risultato**: distribuzione, importi visibili senza scorrimento orizzontale, costi ipotizzati, sovrapposizioni e fonti. I dettagli dei costi rimangono in una sezione espandibile. Nessun acquisto e nessuna connessione operativa al conto.
- **Come funziona**: spiegazione del percorso e dei limiti senza formule.
- **Statistiche avanzate**: storico delle operazioni simulate della strategia selezionata: acquisti, vendite, quantità teoriche, prezzi, controvalori, commissioni, spread, cambio e flussi di cassa. Filtri per data, strumento e lato; esportazione CSV filtrata e JSON completo. Non è un estratto conto reale.

Per le posizioni esistenti si inseriscono quantità, anche frazionate fino a otto decimali nella UI. Il backend conserva i controlli su quantità e budget. Se l'utente segnala titoli fuori elenco, il front non produce una rappresentazione incompleta del conto.

Il riepilogo conserva l'importo, il profilo e la data del calcolo. Cambiare campi non ricalcola automaticamente: una proposta precedente rimane identificata come tale. La creazione di un nuovo risultato non invia ordini. Il limite generale per ETF parte dal 65% ed è modificabile tra 1% e 100%; rimangono i limiti del profilo.

## Comunicazione e stile

Viola morbido, sfondi caldi, accenti salvia e forme morbide, superfici chiare e tipografia senza grazie. Decorazioni create in CSS, senza dipendenze da immagini o font remoti. Etichette leggibili per le esposizioni; nomi ufficiali e documenti restano consultabili nei dettagli. Non si apre con Sharpe, volatilità o proiezioni di rendimento. Colori accompagnati da testi e percentuali; layout con adattamento CSS agli schermi stretti e rispetto delle preferenze di movimento ridotto.

Le commissioni seguono il piano del broker selezionato e la relativa fonte verificata; lo spread rimane un’ipotesi dichiarata. Il risultato non è un preventivo completo del broker. Le spese annue di gestione e le transazioni interne del fondo sono distinte e non vengono sottratte di nuovo dai rendimenti. Le condizioni effettive vanno verificate nel conto.

## File e manutenzione

- `app.py`: ingresso del nuovo front.
- `src/dashboard/investment_app.py`: pagine e collegamento al servizio.
- `src/dashboard/presentation.py`: formattazione e modelli di visualizzazione in italiano.
- `src/dashboard/style.css`: spaziature, tipografia, componenti e adattamento agli schermi.
- `src/dashboard/visual_identity.py`: apertura, bussola vettoriale, messaggio sul rischio e palette viola.
- `.streamlit/config.toml`: tema dei controlli nativi.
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

## Identità in viola morbido e salvia

Io Investo usa lo stile viola morbido/salvia e la rosa dei venti su tutte le pagine e nei grafici. Il selettore delle alternative è stato rimosso; eventuali vecchie preferenze cromatiche della sessione vengono ignorate. Il nome rimane una scelta di identità, non una verifica di disponibilità del marchio.

## Aggiornamento automatico e disponibilità

Il pulsante pubblico «Aggiorna i dati» è stato rimosso. Sotto al modulo viene mostrata la data dell’ultimo aggiornamento mensile verificato. Il modello si aggiorna mensilmente; tariffe ed elenchi broker hanno controlli automatici settimanali, anticipati alle scadenze documentate e con nuovi tentativi in caso di errore. I prezzi recenti utilizzati nel calcolo degli importi sono indicati nel risultato. Le procedure sono documentate in `MONTHLY_DATA.md` e `WEEKLY_BROKERS.md`.

Gli avvisi su tariffe non verificate, dati mancanti o aggiornamenti in corso rimangono visibili. Il motivo del blocco appare vicino a «Crea la mia proposta». «Ricontrolla la disponibilità» rilegge l’esito e non avvia download. Date, fonti e condizioni del broker sono consultabili in «Tariffe e verifiche del broker»; i requisiti del piano da confermare restano fuori dai dettagli richiudibili.

## Registro delle operazioni simulate

Il servizio `proposal_transactions(id)` deriva le quantità dal controvalore al prezzo medio di riferimento e dalla quotazione archiviata della stessa data. Il prezzo simulato di esecuzione è calcolato dal controvalore effettivo e include lo spread ipotizzato. I file prezzo devono corrispondere sia all’impronta della proposta originaria sia a quella della simulazione storica.

La tabella conserva acquisti e vendite nell’ordine della simulazione. La somma dei costi di ogni ordine deve coincidere con quella della decisione mensile e con il report complessivo. I mesi HOLD restano nella tabella delle decisioni mensili, con zero ordini e zero costi. Non vengono creati ordini fittizi per rappresentare quei mesi. Le spese annue dei fondi restano incorporate nei prezzi e non sono aggiunte ai costi degli ordini.

Le metriche in alto si riferiscono all’intero periodo; tabella, riepilogo filtrato e CSV seguono i filtri. Un volume è il controvalore positivo delle operazioni, incluse le vendite, non un rendimento o un nuovo versamento. Non si sommano quantità di ETF diversi. I flussi di cassa hanno segno negativo per gli acquisti e positivo per le vendite. Le frazioni sono unità teoriche della ricerca, non una conferma di frazionamento sul broker.

Anche per un conto esistente si tratta della simulazione storica della strategia: il progetto non dispone degli estratti conto personali e non ricostruisce operazioni reali non fornite dall’utente.

La futura preferenza “Da cosa ti vuoi proteggere?” è rinviata a un intervento separato su definizione degli scenari, stime e ottimizzazione. Non è stata introdotta come scelta grafica priva di effetto sull’allocatore.

## Leggibilità

Testo base a 18 px, note secondarie almeno 16 px e indicatori su due righe per evitare etichette o importi tagliati. Le note ripetute sono state ridotte; spiegazioni tecniche e limiti restano nelle sezioni apribili. Il periodo disponibile è espresso con mesi italiani in un riquadro lavanda chiaro, insieme alla frase «I rendimenti del passato non sono una garanzia per il futuro».

## Indicatore di caricamento

L’icona sportiva nativa è sostituita da un piccolo grafico viola che oscilla, con etichetta «Calcolo». È un’animazione decorativa, senza quotazioni né percentuali di avanzamento inventate. Rimangono il comando Stop e lo stato accessibile del caricamento. Con la preferenza di sistema per movimento ridotto il grafico diventa statico. La personalizzazione CSS è limitata a `stStatusWidgetRunningIcon` di Streamlit.

## Apertura e risultati

L’apertura usa la frase unica «Più chiarezza nelle tue scelte» e tre passaggi che spiegano il servizio prima di qualsiasi proposta. «Comincia da te» porta al modulo nella stessa pagina; il collegamento secondario spiega cosa leggere nella proposta. Non mostra allocazioni precostituite, quote percentuali o importi di investimento prima delle preferenze. Non ci sono immagini o font remoti da scaricare.

Nei risultati, gli strumenti sono ordinati per peso decrescente. Le barre rappresentano le quote effettive della proposta e usano gli stessi colori del grafico per ciascuna area; gli importi e le percentuali restano espressi in testo. Il grafico storico usa esclusivamente la serie della strategia già calcolata e conserva periodo, scala in euro e avvertenza sui rendimenti passati. Le statistiche avanzate restano una pagina secondaria.

Verifica locale dell’interfaccia:

```sh
.venv/bin/python -m unittest discover -s tests -p test_friendly_front.py
```

Le precedenti versioni viola acceso e blu sono conservate rispettivamente nei commit `bde2d47` e `57353f4`. Nessun parametro finanziario dipende dalla palette.

## Movimento delicato

Apertura, titoli dei passaggi, riepilogo e schede entrano con una breve dissolvenza e uno spostamento massimo di 6 px. Le barre raggiungono la quota effettiva con una scala orizzontale: gli importi e le percentuali sono sempre espressi in testo. Il ritardo tra le righe è limitato a 180 ms. La bussola resta ferma; nessuna animazione decorativa continua durante la lettura.

Il collegamento iniziale scorre dolcemente al percorso. Con `prefers-reduced-motion: reduce` entrate, barre, scorrimento e movimenti al passaggio del puntatore sono disabilitati; valori, pulsanti e schermate restano pienamente utilizzabili. L’indicatore di caricamento conserva la propria versione statica già prevista. Le animazioni usano soltanto CSS, senza dipendenze o chiamate esterne.

## Pagina iniziale e anteprima della proposta

L’apertura spiega il processo: preferenze, confronto di strumenti/costi e proposta da valutare. La bussola resta il logo attivo; le alternative di identità vengono valutate separatamente.

Tre pannelli spiegano cosa leggere nella proposta: distribuzione, costi e sovrapposizioni. Il percorso usa un unico pannello con partenza e broker affiancati su desktop e impilati su telefono. Parametri, selezioni manuali, requisiti dei piani e motivi di blocco restano quelli del servizio. Dopo il modulo iniziale, tutti gli strumenti del catalogo verificato sono consultabili in una fila scorrevole, con collegamento al KID quando disponibile; non sono una raccomandazione personalizzata. Il titolo è «Scopri gli strumenti prima di scegliere». Frecce, scorrimento orizzontale nativo con touch/trackpad e tastiera permettono di raggiungere ogni scheda senza ricalcolare la proposta. Gli ETC sono identificati separatamente dagli ETF; la disponibilità sul broker resta verificata dal percorso di investimento.

## Potere d’acquisto: esempio educativo su dati ufficiali

La sezione usa l’IPCA generale italiano Eurostat (`prc_hicp_minr`, `geo=IT`, `unit=I25`, `coicop18=TOTAL`). Mostra saldo nominale e importo × indice iniziale / indice mensile. Non somma tassi annui, non ricostruisce interessi del conto e non applica l’inflazione ai risultati del motore. I prezzi sono medie mensili; è una lettura retrospettiva con i dati oggi disponibili, non un input point-in-time per il backtest.

L’importo illustrativo parte da 5.000 EUR e può essere cambiato, indipendentemente dal capitale del modulo. Il periodo segue i mesi del backtest di riferimento sul catalogo completo, calcolati con la stessa regola di disponibilità e training di `proposal_performance`. Periodo e ultimo indice sono sempre indicati; se l’inflazione arriva meno avanti del backtest il grafico viene accorciato e segnalato. Non inventa il valore di dicembre prima della pubblicazione.

Lo snapshot pubblico è archiviato in `data/processed/frontend_ready/purchasing_power.json`, con risposta originale, fonte, pubblicazione e acquisizione. Il refresh mensile lo aggiorna dopo i controlli principali; un errore Eurostat conserva la copia precedente senza bloccare le proposte e riallinea soltanto il periodo al nuovo modello, senza rinnovare le date della fonte o dell’acquisizione. Dopo 45 giorni il grafico segnala indisponibilità. Nessun download parte dalla pagina e nessuna preferenza educativa cambia l’allocazione.

```sh
.venv/bin/python -m src.data_collection.purchasing_power --amount 5000
```

Per aggiornare manualmente solo questa fonte pubblica:

```sh
.venv/bin/python -m src.data_collection.purchasing_power --refresh
```


La sezione «Quanto valgono i tuoi risparmi nel tempo?» è raccolta in un riquadro lavanda chiaro. Importo sul conto, potere d’acquisto finale e variazione reale usano gli stessi dati e lo stesso periodo già verificati. La nuova formulazione non modifica indici, arrotondamenti o calcolo dell’inflazione.

Il catalogo usa un componente nativo Streamlit senza librerie esterne, scorrimento automatico o cattura della rotella verticale. Lo scorrimento resta orizzontale soltanto quando lo sceglie l’utente; il gesto verticale continua a muovere la pagina. Tab raggiunge i documenti; con il riquadro a fuoco, frecce e Home/End navigano nell’elenco. I comandi rispettano la preferenza di movimento ridotto e vengono disabilitati ai due estremi. I campi sono escapati e i link accettano solo HTTP(S). L’apertura dei KID e lo scorrimento non inviano selezioni né richieste di allocazione al servizio.


## Schede degli strumenti e selezione

Un clic sulla scheda o su «Scopri e scegli» apre una finestra con obiettivo/indice, costi del fondo, rischi principali, indicatore SRI del KID, durata raccomandata e documento ufficiale. Il collegamento al KID rimane separato. I pulsanti selezionano o rimuovono uno strumento; soltanto «Crea la mia proposta» avvia il calcolo. La selezione limita l’universo e non impone un peso positivo per ogni ETF. Disponibilità e conferme del broker restano quelle del motore esistente. Una selezione da dialogo viene applicata nel successivo giro della pagina, prima di creare i widget, e resta distinta per piano broker.

Il catalogo operativo comprende 27 strumenti: aggiunti VUAA (Milano), VGVF (Xetra), MVOL (Milano) e SXRT (Xetra). Per ciascuno sono archiviati KID, composizione completa e prezzi verificati. IWQU/IS3Q resta escluso: le serie candidate presentavano anomalie o lacune storiche. Nessun dato è stato interpolato o corretto per far passare i controlli. I vecchi archivi prezzi e i precedenti esperimenti non vengono sovrascritti.

## Riepilogo PDF

«Scarica la proposta in PDF» sostituisce il TXT nell’interfaccia. Il report riporta logo, data/profilo/broker/orizzonte, allocazione, costi di scenario e informazioni essenziali di ogni strumento con peso positivo. Costi di gestione, transazioni interne del fondo e negoziazione sul broker restano separati; non viene applicata una seconda sottrazione alle performance. I link rimandano ai KID ufficiali, con data e impronta del documento. Le sintesi SRI e durata usano soltanto frasi esplicite del documento verificato: dati assenti o ambigui restano non disponibili, senza dedurli dal profilo dell’utente. Il PDF conserva i dati e le preferenze della proposta mostrata, anche dopo modifiche al modulo o aggiornamenti del catalogo. Non effettua nuovi download o ricalcoli durante l’esportazione.

```sh
.venv/bin/python -m streamlit run app.py
.venv/bin/python -m unittest discover -s tests -p test_proposal_pdf.py
```

Da un riepilogo JSON già salvato dal servizio:

```sh
.venv/bin/python -m src.dashboard.proposal_pdf --proposal percorso/response.json --output io_investo_la_tua_proposta.pdf
```


## Catalogo ampliato a 50 strumenti

Il catalogo operativo contiene 50 ETF/ETC verificati, con ricerca per nome, ticker, ISIN e area. Le 23 aggiunte includono Francia, Australia, Messico, semiconduttori, tecnologia/Nasdaq, mobilità elettrica, sicurezza digitale, infrastrutture, acqua, titoli di Stato USA brevi coperti in EUR, governativi euro a diverse scadenze e inflation linked globali coperti. Le alternative World/USA/Europa/emergenti non sono presentate come rischi indipendenti.

Ogni aggiunta conserva KID ufficiale, costi, SRI/durata, composizione completa e un’esatta quotazione EUR verificata per ISIN. Le serie candidate anomale sono conservate fuori dal catalogo operativo; non sono stati interpolati prezzi, abbassate soglie o sostituiti costi mancanti con zero. Le nuove serie hanno una cartella separata; i vecchi prezzi, le date del modello e gli esperimenti restano invariati. Le quotazioni di riferimento possono essere Xetra, Milano o Amsterdam; non certificano la sede di esecuzione del broker.

I nuovi temi azionari concorrono sia al limite azionario sia al limite aggregato dei temi e al relativo limite per singolo strumento. Le classi con copertura in euro sono dichiarate nelle schede, senza attribuire la copertura alla semplice quotazione EUR. La ricerca nel catalogo non modifica la selezione già effettuata.

```sh
.venv/bin/python -m src.operations.frontend_readiness
.venv/bin/python -m unittest discover -s tests -p test_broad_catalog.py
.venv/bin/python -m streamlit run app.py
```

Con il catalogo completo di 50 strumenti, il periodo comune attuale con training sufficiente è gennaio 2025 – novembre 2026 (23 mesi). Il grafico educativo è allineato a questo intervallo senza rinnovare le date di acquisizione o pubblicazione degli indici. Una selezione diversa può consentire una simulazione più lunga. I backtest precedenti restano invariati.


## Confronto delle palette: Base e Petrolio e salvia

La precedente combinazione viola morbido/salvia è conservata con il nome **Base**, senza modificarne colori e grafica. **Petrolio e salvia** è la variante iniziale: blu petrolio per titoli, logo e azioni, dettagli salvia e sfondi bianco caldo. Il menu «Aspetto» permette di confrontare le due versioni nella stessa sessione. La preferenza è solo grafica, non viene inviata all’allocazione e non modifica una proposta già calcolata.

Pulsanti, schede, caricamento, bussola e grafici condividono la palette selezionata. I testi mantengono contrasto leggibile; dati, vincoli e controlli restano identici. La preferenza di movimento ridotto continua a essere rispettata. I PDF mantengono per ora l’identità originale del documento già verificato.

```sh
.venv/bin/python -m streamlit run app.py
```

La variante Petrolio e salvia usa ora un riquadro iniziale blu petrolio più deciso e campi azzurri chiari, con salvia nei dettagli. La configurazione nativa di Streamlit segue il petrolio anche nei pulsanti dei moduli e nei menu; la scelta Base ripristina i colori originali dei controlli. Il foglio di stile Base resta conservato.
