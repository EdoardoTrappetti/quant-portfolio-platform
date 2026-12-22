# Allocazione operativa e verifica delle proposte

## Funzioni disponibili

- `src.operations.investment_workflow`: aggiornamento opzionale, controlli, ricalibrazione, allocazione, diagnostica e registrazione della proposta.
- `src.portfolio.lookthrough`: aggregazione per paese, settore, titolo e società/emittente; sovrapposizione fra fondi con identificativi comuni.
- `src.data_collection.issuer_sector_collector`: acquisizione delle distribuzioni settoriali datate pubblicate nelle pagine iShares supportate. Non inventa partecipazioni individuali da una distribuzione settoriale.
- `src.portfolio.paper_portfolio`: registro SQLite append-only e valutazione delle sedute successive, senza ordini reali.

Gli esperimenti storici precedenti restano separati. Il nuovo percorso considera per default tutte le esposizioni attive che superano i controlli alla data richiesta: questo universo operativo può differire dalla coorte di 22 strumenti congelata prima del vecchio backtest. Per esempio, un fondo con storia insufficiente nel 2023 può avere abbastanza osservazioni nel 2026. Le categorie esplicitamente richieste e non ammissibili bloccano la richiesta; nella modalità automatica tutte le esclusioni sono riportate.

## Output immediato con dati già aggiornati

Dalla cartella del repository:

```bash
.venv/bin/python -m src.operations.investment_workflow \
  --config config/investment_workflow_current.json \
  --mode new --capital 10000 --profile bilanciato
```

Il file `investment_workflow_current.json` punta allo snapshot di mercato/macro acquisito nella verifica del 10 dicembre 2026. Il programma stampa allocazione, importi, liquidità, costi e percorso JSON. Non riutilizza indefinitamente questi dati: quando diventano vecchi, blocca una richiesta attuale. `--as-of 2026-11-05`, con la configurazione originale, permette soltanto un replay storico dichiarato.

Per un investitore già investito, creare `conto.json` con le quantità effettive, non i pesi percentuali:

```json
{
  "currency": "EUR",
  "cash": 200,
  "positions": {
    "IE00B5BMR087|XETRA|SXR8|EUR": 3.5
  }
}
```

Questo è soltanto un esempio di formato, non una posizione raccomandata. Sostituire valori e strumenti con quelli del proprio conto.

```bash
.venv/bin/python -m src.operations.investment_workflow \
  --config config/investment_workflow_current.json \
  --mode existing --holdings conto.json --contribution 100 \
  --profile bilanciato
```

`--contribution` indica nuovo capitale, oltre al cash dichiarato. Non è rendimento. In modalità `existing` non si usa `--capital`; il patrimonio viene valorizzato dalle quantità. Posizioni fuori dall'universo ammissibile o dalle scelte finali non vengono liquidate silenziosamente: la richiesta viene bloccata. La scelta automatica di un'alternativa per categoria può richiedere `--choose categoria=ISIN` per conservare uno strumento detenuto.

## Aggiornamento completo

```bash
.venv/bin/python -m src.operations.investment_workflow \
  --config config/investment_workflow_current.json \
  --mode new --capital 10000 --profile bilanciato \
  --refresh \
  --market-python /Users/edoardotrappetti/Documents/Codex/2026-11-16/referenced-chatgpt-conversation-this-is-an/work/realdata/.venv-openbb/bin/python \
  --paper-account bilanciato-operativo
```

Il percorso dell'ambiente OpenBB è quello presente su questo Mac; su un'altra macchina va sostituito. Occorrono rete e configurazione FRED già usata dal progetto. Nessun servizio periodico viene installato.

Ogni richiesta ha una cartella distinta sotto `data/processed/operational_runs/`, con `allocation.json`, `run_summary.json`, eventuali log di acquisizione e `paper_record.json`. Gli snapshot precedenti non vengono sovrascritti. Il registro conserva anche una richiesta bloccata, se è specificato `--paper-account`.

Le risposte originali dei prezzi sono archiviate. Una riga finale senza chiusura non è un prezzo: il nuovo lettore può omettere soltanto la coda incompleta, indicandola in `provider_payload_audit.json`. Non elimina prezzi mancanti interni, non interpola e non sostituisce prezzi invalidi. Si usa l'ultima chiusura comune disponibile prima della data richiesta, con i controlli di freschezza già presenti (massimo 7 giorni e controlli dei buchi fra sedute). Non si tratta di un preventivo eseguibile in tempo reale.

Il refresh macro verifica tutte le 26 variabili del manifest congelato, disponibilità prima del cutoff mensile e freschezza. Errori di candidati esclusi, come HIGH_YIELD_SPREAD, sono riportati separatamente e non sostituiscono le variabili richieste. Se fallisce una variabile necessaria, l'allocazione viene bloccata. PCA, regimi e stime vengono ricalcolati mensilmente dal motore esistente. Modifiche al codice durante una richiesta la rendono non valida e richiedono un nuovo tentativo.

## Sovrapposizioni e copertura

Il report `overlap` mostra la parte nota e sconosciuta del portafoglio per ciascuna dimensione. Soglie diagnostiche provvisorie: paese 60%, settore 35%, titolo/emittente 10%, sovrapposizione fra due fondi 50%. Sono avvisi di ricerca, non nuovi vincoli imposti all'ottimizzazione né certificazioni di adeguatezza.

La sovrapposizione fra due ETF è `somma(min(peso titolo nel fondo A, peso titolo nel fondo B))` sugli identificativi comuni. Con dati parziali è un limite inferiore; zero osservato non prova assenza di sovrapposizione. Per aggregare una stessa società attraverso azioni, classi o obbligazioni diverse serve un `issuer_id` coerente. Non si sommano società soltanto perché hanno nomi simili. Paese di classificazione non significa paese dei ricavi.

Il collettore iShares fornisce soltanto la distribuzione settoriale disponibile; un dettaglio settoriale non identifica aziende né paesi. Per questi servono gli export completi delle partecipazioni, e gli altri emittenti possono richiedere un adattatore. I collegamenti CSV pubblici provati non hanno restituito file utilizzabili: nessun ETF USA diverso è stato usato come sostituto del fondo UCITS.

Per aggiornare i dati settoriali durante una richiesta su cache:

```bash
.venv/bin/python -m src.operations.investment_workflow \
  --config config/investment_workflow_current.json \
  --mode new --capital 10000 --profile bilanciato --refresh-holdings
```

Per importare un export normalizzato delle partecipazioni, il CSV deve avere queste colonne:

```text
fund_isin,security_id,name,issuer_id,country,sector,weight
```

Ogni riga deve riportare l'ISIN del fondo. `country` richiede codici ISO a due lettere, `sector` una tassonomia coerente fra le fonti. I campi identificativi o classificazioni non disponibili possono rimanere vuoti e restano sconosciuti. Non riempirli con informazioni inventate. Usare percentuali o frazioni dichiarandolo esplicitamente:

```bash
.venv/bin/python -m src.portfolio.lookthrough import \
  --csv /percorso/export_normalizzato.csv --isin ISIN_DEL_FONDO \
  --holdings-date AAAA-MM-GG --available-on AAAA-MM-GGTHH:MM:SS+00:00 \
  --source 'https://sito-emittente/documento-originale' --weight-unit percent
```

Data e disponibilità devono essere documentate. L'importazione conserva hash e fonte indicata, ma non autentica l'export tramite una connessione all'emittente. Snapshot futuri, troppo vecchi o in conflitto non vengono usati; somme superiori al 100%, posizioni negative e identificativi duplicati richiedono revisione. Distribuzioni aggregate di paese/settore possono essere importate nel formato JSON senza essere confuse con partecipazioni individuali.

## Registro simulato: proposta prima, risultati dopo

Aggiungere `--paper-account nome` per registrare una richiesta. Le evidenze sono in `data/paper/paper.sqlite`: conto iniziale, versione del codice/configurazione, proposta completa, timestamp e successive valutazioni. Trigger SQLite impediscono modifiche/cancellazioni tramite le normali operazioni del database; non è una firma crittografica contro la manomissione del file da parte del proprietario.

- Una richiesta con data passata è `historical_replay`, esclusa dai risultati prospettici.
- Una proposta attuale viene simulata alla prima seduta comune strettamente successiva al giorno di registrazione, con chiusura +/- mezzo spread ipotetico e commissioni registrate.
- Le quantità sono continue, senza promessa di frazioni negoziabili o prezzo di esecuzione reale.
- Il conto simulato prosegue dalle sue quantità precedenti. HOLD non forza ordini. Eventuali proposte superate prima della stessa seduta restano distinte da quella effettivamente applicata.
- Ogni contributo registrato viene accreditato una volta e trattato come flusso esterno, non come guadagno. Non ripetere lo stesso versamento in richieste diverse se non rappresenta nuovi apporti.
- Il confronto include equiponderazione iniziale vincolata al profilo, poi buy & hold, e riferimento non operare. Quest'ultimo può mantenere liquidità; non è una raccomandazione di cash.
- Dividendi/split richiedono un ledger verificato: la valutazione paper si blocca invece di ignorarli. Buchi superiori a 10 giorni fra valutazioni richiedono revisione.

Valutazione con lo snapshot prezzi aggiornato:

```bash
.venv/bin/python -m src.portfolio.paper_portfolio \
  --account bilanciato-operativo \
  --cache PERCORSO_DELL_ULTIMA_CARTELLA_PRICE_CACHE \
  --cache-end AAAA-MM-GG \
  --output data/paper/bilanciato-operativo_report.json \
  --holdings-output data/paper/bilanciato-operativo_holdings.json
```

La cartella e l'estremo esclusivo delle richieste sono negli output del refresh. In alternativa `--prices file.json` accetta osservazioni datate con `asset_id`, `date`, `available_on` con fuso, `close`, `currency` EUR, `source`, eventuale `source_sha256`, `dividend` e `split_ratio`. La funzione può leggere l'intera cache storica ma usa soltanto dati successivi alle proposte e disponibili entro la valutazione.

Per proseguire la simulazione con una nuova allocazione, usare il file esportato con `--mode existing --holdings data/paper/bilanciato-operativo_holdings.json --paper-account bilanciato-operativo`. Queste sono posizioni simulate, non quelle del broker. Il conto iniziale del libro non viene reinizializzato a ogni proposta.

Il report contiene NAV giornaliero, rendimento netto ponderato per il tempo, drawdown, blocchi annuali anche parziali, costi e ordini simulati, proposte bloccate/superate/in attesa e versioni della politica. Cambiare versione impedisce di presentare il periodo come una sola politica congelata. Anche il codice del motore di valutazione è confrontato con quello registrato: una differenza viene esposta e impedisce la dichiarazione di politica invariata. Il raggiungimento di 12 mesi è indicato, senza certificare automaticamente strategia o profili.

Oggi una prima proposta valida è in attesa di prezzi futuri: nessuna performance futura viene inventata. Questa infrastruttura rende verificabile il comportamento nel tempo, ma non sostituisce una revisione indipendente dei profili e non dimostra che un rendimento futuro sarà migliore.

## Test

```bash
.venv/bin/python -m unittest discover -s tests -q
```

Verifiche eseguite: 250 test automatici superati; refresh completo e allocazione attuale completati; caso già investito coerente verificato con HOLD e costi zero. Il dettaglio settoriale iShares copre una parte del portafoglio, mentre paesi, titoli e società restano incompleti senza export delle partecipazioni.
