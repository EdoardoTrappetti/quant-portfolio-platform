# KID e composizioni ufficiali

## Risultato verificato il 10 dicembre 2026

Universo corrente: 23 strumenti attivi, di cui 19 ETF e 4 ETC. I nove strumenti precedentemente esclusi restano esclusi.

- KID PRIIPs acquisiti e verificati: **22/23** (prima: 13/23). Mancante: **BIOT, IE00BF0H7608**. Il servizio pubblico L&G trovato restituisce il vecchio UCITS KIID, che viene rifiutato; le copie PRIIPs trovate su distributori esterni non vengono automaticamente promosse a fonte ufficiale verificata. Nessun costo sostitutivo inventato.
- Composizioni complete dalla fonte: **16/19 ETF**. Mancano **EUNA, WTAI e BIOT**. EUNA raggiunge il limite di risposta di 20.000 righe e non viene certificato completo. Per WTAI e BIOT non è stato verificato un endpoint pubblico della composizione completa. Una top ten non viene presentata come portafoglio intero.
- I quattro ETC su metalli/petrolio/rame sono riportati separatamente: non sono fondi azionari. Non sono state acquisite liste di barre, collateral o controparti; non si presume diversificazione per emittente o controparte.

Questi numeri descrivono l'esecuzione corrente: gli aggiornamenti successivi possono modificare disponibilità e copertura. Il report include gli errori effettivi dell'ultimo tentativo.

## Comandi

Dalla cartella del repository, mostrare il riepilogo già calcolato (nessuna rete):

```sh
.venv/bin/python -m src.data_collection.fund_evidence_pipeline --show
```

Verificare archivi e rigenerare il confronto senza rete:

```sh
.venv/bin/python -m src.data_collection.fund_evidence_pipeline
```

Acquisire nuovamente tutti i documenti e le composizioni dalle fonti ufficiali:

```sh
.venv/bin/python -m src.data_collection.fund_evidence_pipeline --refresh
```

Usare un portafoglio specifico anziché l'ultima esecuzione operativa riuscita:

```sh
.venv/bin/python -m src.data_collection.fund_evidence_pipeline \
  --allocation data/processed/operational_runs/NOME_ESECUZIONE/allocation.json
```

Sostituire `NOME_ESECUZIONE` con la directory effettiva. Per il confronto del solo universo non è necessario un portafoglio: i pesi uguali interni servono esclusivamente al diagnostico, non sono una raccomandazione.

Esaminare i JSON completi:

```sh
.venv/bin/python -m json.tool data/processed/fund_evidence/kid_coverage.json
.venv/bin/python -m json.tool data/processed/fund_evidence/holdings_coverage.json
.venv/bin/python -m json.tool data/processed/fund_evidence/universe_overlaps.json
.venv/bin/python -m json.tool data/processed/fund_evidence/portfolio_overlaps.json
```

Aggiornare solo un fondo supportato:

```sh
.venv/bin/python -m src.data_collection.fund_holdings_collector \
  --isin IE00B5BMR087 --output data/processed/fund_evidence/sxr8_holdings.json
```

Test offline:

```sh
.venv/bin/python -m unittest tests.test_fund_evidence tests.test_etf_kids
.venv/bin/python -m unittest discover -s tests
```

## Fonti e controlli

KID: iShares/BlackRock, Vanguard fund-docs, DWS, WisdomTree Dataspan e Amundi DocumentAPI. Gli URL espliciti sono in `config/kid_sources.json`; iShares e Amundi consentono anche la scoperta dal servizio dell'emittente. `catalog_sync --refresh` scarica nuovamente anche i documenti già in cache. Il database isolato resta `data/etf/catalog_metadata.sqlite`. Per aggiungere un URL KID occorrono un host ufficiale consentito e un documento che superi i controlli; non basta attribuire un costo al fondo.

Verifiche KID: intestazione PRIIPs, ISIN univoco richiesto, data etichettata non futura, percentuale annua esplicita nella categoria gestione/amministrazione, conservazione separata delle transazioni interne. Il parser gestisce intestazioni a più righe, tabelle a colonne e legature PDF. Tassi ambigui e il vecchio KIID restano esclusi. Le spese annue già incorporate nei rendimenti/NAV non vengono sottratte di nuovo. Le transazioni interne del fondo non sono commissioni BUY/SELL del broker.

Composizioni: servizio JSON pubblico iShares; ProductAPI Amundi; tabella completa DWS con precisione numerica originale; GraphQL pubblico Vanguard, con paginazione fino all'ultima pagina e conteggio controllato. Identificatori pubblici del frontend non sono credenziali utente. Non si accede a servizi autenticati né si aggirano blocchi. `fund_holdings_collector` mantiene parser separati per emittente, unità esplicite e controlli su identità, date, conteggi, duplicati e riconciliazione NAV.

PDF e impronte: `data/etf/kid/catalog/`. Risposte originali e richieste: `data/holdings/raw/`. Snapshot normalizzati: `data/holdings/*_full_*.json`. Gli archivi originali sono indirizzati tramite SHA-256; le riletture offline controllano gli hash. Ogni snapshot conserva la data della composizione e l'effettivo momento di acquisizione. La modalità offline preserva tale disponibilità e non finge di aver scaricato prima il documento. Ripetendo il diagnostico sugli stessi input e allo stesso istante si ottengono gli stessi risultati; un nuovo download ha un nuovo timestamp di acquisizione.

## Interpretazione e limiti

La sovrapposizione fra due fondi è `somma(min(peso_A_ISIN, peso_B_ISIN))` per gli ISIN sottostanti positivi condivisi. Il JSON riporta numero e principali titoli condivisi, entrambe le date e la loro distanza. Non è una correlazione, né misura tutte le dipendenze economiche. Date differenti rendono il confronto indicativo. Cash senza identificatore e posizioni sconosciute non diventano titoli comuni.

Le componenti interne del fondo possono includere cash negativo o derivati pur essendo il portafoglio dell'utente long only: lo schema 2 conserva segni, somma netta e somma lorda, senza eliminare o rinormalizzare posizioni. Le quantità long only e il cash dell'utente non vengono modificati. La copertura usa valore assoluto identificato diviso `max(1, somma lorda)`, mentre le esposizioni conservano il loro peso NAV con segno. Lo schema 1 mantiene i precedenti divieti sui pesi negativi.

I nomi delle aziende non vengono trasformati in identificatori certi: **l'aggregazione per emittente societario resta sconosciuta senza LEI/identificatori equivalenti**. Due classi di azioni dello stesso emittente possono quindi non essere aggregate; questo limite compare esplicitamente nel report. Le etichette settoriali tra emittenti non sono completamente armonizzate; il paese dichiarato non coincide necessariamente con la geografia dei ricavi. Fondi sottostanti non vengono espansi ricorsivamente. L'oro, ad esempio, non riceve una falsa esposizione azionaria pari a zero.

Gli snapshot oltre 45 giorni o non ancora disponibili all'istante di analisi sono esclusi. Una composizione completa fresca ha priorità su una marginale settoriale più recente; conflitti allo stesso istante restano bloccanti. Il nuovo refresh del workflow operativo usa il collettore completo per gli strumenti detenuti. Il diagnostico **non cambia automaticamente i pesi**, non introduce nuovi limiti e non modifica il front-end.

Queste composizioni correnti non possono essere inserite retroattivamente nei backtest: per quel lavoro occorrono snapshot storici con disponibilità documentata. I report operativi e le decisioni paper precedenti restano invariati; il nuovo diagnostico punta al loro hash o a una nuova esecuzione. Le nuove regole di codice costituiscono una nuova versione del protocollo prospettico.
