# Estensione ETF, KID e verifiche — 9 dicembre 2026

## Risultato

Il catalogo contiene 32 strumenti: 9 precedentemente problematici sono disabilitati, 23 restano candidati attuali. L'audit storico ammette 22 strumenti. I due nuovi strumenti ammessi sono:

| Esposizione | ISIN | Quotazione usata |
|---|---|---|
| Governativi eurozona indicizzati all'inflazione | IE00B0M62X26 | IBCI.MI, EUR, Milano |
| Small cap dei paesi sviluppati | IE00BF4RFH31 | IUSN.DE, EUR, Xetra |

Le small cap rientrano nei limiti azionari del profilo. Le obbligazioni indicizzate restano strumenti obbligazionari con rischio di prezzo: non viene promesso un rendimento pari all'inflazione.

MIBA, Amundi FTSE MIB Acc, FR0014002H76, MIBA.MI è il candidato sostitutivo per l'azionario italiano. L'audit non ha rilevato problemi nel periodo di valutazione, ma la storia dal 2021 non raggiunge 36 mesi prima di novembre 2023: non viene inserito retroattivamente nel vecchio backtest. Per le altre esposizioni escluse non viene inventato un sostituto: rimangono indisponibili finché un'alternativa non supera i controlli.

Il catalogo originale a 29 strumenti è conservato in `config/investment_catalog_research_v1.json`. `backend_suite.json` continua a usarlo per mantenere confrontabile l'esperimento precedente. Il nuovo esperimento usa `backend_suite_extended.json` e `data/processed/catalog_extension/market_provenance.json`.

Fonti ufficiali:
- [iShares inflation linked](https://www.ishares.com/uk/individual/en/products/251739/ishares-inflation-linked-govt-bond-ucits-etf)
- [iShares small cap](https://www.ishares.com/uk/individual/en/products/296576/ishares-msci-world-small-cap-ucits-etf)
- [Amundi FTSE MIB Acc](https://www.amundietf.it/it/privati/products/equity/amundi-ftse-mib-ucits-etf-acc/fr0014002h76)
- [Quotazione MIBA a Milano](https://www.borsaitaliana.it/borsa/etf/listino-ufficiale.html?isin=FR0014002H76&lang=it)

## Comandi

Dalla cartella del repository:

```bash
.venv/bin/python -m src.operations.backend_pipeline \
  --config config/backend_suite_extended.json --resume

.venv/bin/python -m src.portfolio.personalized_allocation \
  --as-of 2026-11-05 --profile bilanciato --capital 10000 \
  --scenario-fee 1 --scenario-spread-bps 10 \
  --exposure USA --exposure 'small cap' --exposure 'bond inflazione' \
  --output data/processed/catalog_extension/allocation_new_exposures.json

.venv/bin/python -m unittest discover -s tests -q
```

La data dell'allocazione è deliberatamente storica: usa prezzi disponibili nel dataset, non preventivi odierni. I costi di EUR 1/ordine e spread totale 10 bps sono ipotetici. La ricerca è approssimata, long only, interamente investita in quote continue: non sono ordini pronti da trasmettere al broker.

## Come completare i KID

`catalog_sync` ora legge i link PRIIPs direttamente dalle pagine italiane iShares, usando gli ID prodotto già documentati. Questa via aggira l'indice dell'emittente che restituiva 404. Il registro `config/kid_sources.json` può contenere `ISIN -> {"product_page": "https://..."}` oppure `ISIN -> {"url": "https://...pdf"}`; nessuna tariffa viene scritta manualmente nel registro.

```bash
.venv/bin/python -m src.etf.catalog_sync --refresh \
  --output data/processed/catalog_extension/kid_coverage.json
```

Alla verifica effettuata: 13 dei 23 candidati attivi hanno un costo KID verificato; per gli altri 10 servono il collegamento al documento ufficiale o un parser specifico. Un KIID precedente alla disciplina PRIIPs non viene accettato come KID.

Se il download automatico non riesce, aprire il sito dell'emittente, cercare l'ISIN, scaricare il KID e copiare il suo collegamento diretto. Registrare prima il catalogo con `catalog_sync`, poi:

```bash
.venv/bin/python -m src.etf.kid_document_ingestion \
  --isin IE00BF4RFH31 \
  --url 'https://www.ishares.com/gls-download/literature/kiid/eu-priips-ishares-msci-world-small-cap-ucits-etf-usd-acc-ie00bf4rfh31-it.pdf'
```

Per verificare anche un PDF già salvato, aggiungere `--pdf /percorso/documento.pdf`: il file deve coincidere con il documento scaricato dall'URL ufficiale. Con il solo `--pdf`, il contenuto viene letto e archiviato per revisione, ma non inserito tra i costi autenticati. Sono conservati ISIN, data documento, fonte, data verifica e hash del PDF. Documento futuro, ISIN diverso, costi ambigui e reindirizzamenti fuori dai domini approvati bloccano l'acquisizione. Nessun costo mancante viene convertito in zero.

Il dato archiviato in SQLite è la percentuale annua di gestione/amministrazione etichettata nel KID. L'eventuale stima delle transazioni interne al fondo resta distinta nei metadati del documento; non è una commissione del broker. L'archivio PDF è cumulativo: interrogare la copertura corrente, non contare semplicemente tutti i file storici.

## Quali costi contano per il progetto

- Costi del prodotto: gestione/amministrazione e ulteriori componenti esplicitamente documentate. I rendimenti storici del fondo li incorporano già: non sottrarli una seconda volta.
- Costi dell'operazione: commissioni BUY/SELL/PAC e differenza bid/ask. Lo spread non è una tariffa fissa ricavabile da una pagina web.
- Cambio del broker, se l'ordine richiede una conversione; la valuta di denominazione del fondo da sola non dimostra tale costo.
- Eventuali costi del conto, abbonamenti o connessione alle sedi: separarli da quelli per ordine e attribuirli solo se applicabili.

La fiscalità resta separata e non è stata implementata come un costo universale del fondo.

## Cosa possiamo sapere da internet sui broker

`config/broker_execution_sources.json` conserva le fonti pubbliche e distingue ciò che è documentato da ciò che richiede verifica per ISIN/conto. Trade Republic documenta la negoziazione frazionaria condizionata all'idoneità e al tipo di ordine. Scalable documenta frazioni nei PAC con arrotondamento a sei decimali; questo non prova un identico incremento per gli ordini manuali o le vendite. Directa pubblica il servizio PAC e la sua selezione di strumenti. Nessuna di queste pagine fornisce un bid/ask eseguibile oggi per l'intero catalogo.

Il preflight già presente resta obbligatorio per chiamare un ordine eseguibile: deve ricevere disponibilità, quantità/minimi e preventivi attuali. Il progetto non accede al conto, non invia ordini e non dichiara negoziabile qualsiasi frazione derivata dall'ottimizzazione.

## Validazione: cosa è stato risolto e cosa richiede tempo

1. Controlli matematici: 24 scenari deterministici verificano limiti dei profili, classificazione delle nuove esposizioni, budget e contabilità; un confronto a vincoli identici verifica l'effetto dell'avversione al rischio. Gli input di stress sintetici servono soltanto a controllare il software, non a dimostrare performance.
2. Evidenza storica: l'esperimento ampliato ricalibra mensilmente e confronta le stesse alternative con finestre mobile/espansiva, Markov/classico, costi e benchmark. Nuove osservazioni entrano nel campione soltanto dopo essere disponibili.
3. Evidenza indipendente: i dati già usati per sviluppare le regole non diventano indipendenti ripetendo il test. Il nuovo protocollo `forward_protocol_v3.json` congela la versione corrente per almeno 12 mesi successivi; gli altri protocolli restano immutati. Cambiamenti successivi richiedono una versione nuova.

I test dimostrano che il programma applica la politica dichiarata; non dimostrano che il profilo sia adatto a qualsiasi persona o che il rendimento futuro sarà migliore. La revisione indipendente dei profili resta un controllo esterno. Il frontend del prototipo può essere sviluppato nel frattempo, mostrando questi limiti senza presentare la ricerca come validazione conclusa.

Per ristampare i controlli:

```bash
.venv/bin/python -m src.portfolio.profile_policy_checks
```
