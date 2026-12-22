# Backend: confronto, controlli ed esecuzione

## Esecuzione

Dalla cartella del repository:

```bash
.venv/bin/python -m src.operations.backend_pipeline --resume
```

Il riepilogo finale indica la cartella `data/processed/backend_runs/<run_id>/`.
Contiene:

- `profile_backtest.json`, `_summary.csv` e `_forecasts.json`: confronto economico e stime mensili;
- `validation.json`: sensibilità, bootstrap appaiato, contabilità e controlli temporali;
- `data_review.json`: anomalie da risolvere con una fonte indipendente;
- `kid_coverage.json`: costi documentati oppure esplicitamente mancanti;
- `documented_terms.sqlite`: copia versionata delle condizioni di commissione;
- `run_summary.json`: stato operativo e copertura residua.

`--resume` riusa soltanto stadi riusciti con stessi input, codice e hash degli output. File mancanti/modificati o stadi falliti vengono rieseguiti. Le nuove esecuzioni hanno cartelle distinte; SQLite registra gli stadi e un lock impedisce due workflow contemporanei. Nessun servizio periodico viene installato.

Per stampare le performance dell'ultima esecuzione completa:

```bash
.venv/bin/python - <<'PY'
import json
from pathlib import Path
runs = Path('data/processed/backend_runs')
reports = []
for p in runs.glob('*/run_summary.json'):
    r = json.loads(p.read_text())
    if r['workflow_status'] == 'complete':
        reports.append(p)
if not reports:
    raise SystemExit('Nessuna esecuzione completa: controllare run_summary.json e runs.sqlite')
p = max(reports, key=lambda x: x.stat().st_mtime).parent
report = json.loads((p/'profile_backtest.json').read_text())
for name, r in report['cases'].items():
    if r['status'] != 'ok':
        print(name, 'BLOCCATO:', r['reason'])
        continue
    print(f"{name:48} rendimento {r['total_net_return']:+.2%}  "
          f"vol {r['annualized_volatility_daily']:.2%}  "
          f"DD {r['maximum_drawdown_daily']:.2%}  costi EUR {r['trading_cost']:.2f}")
print('Report:', p)
PY
```

Test:

```bash
.venv/bin/python -m unittest discover -s tests -q
```

Aggiornamento facoltativo delle fonti correnti (rete e chiave FRED necessarie):

```bash
.venv/bin/python -m src.operations.backend_pipeline --refresh \
  --market-python /percorso/ambiente-openbb/bin/python
```

Il refresh deposita nuovi dati in una cartella separata: non sostituisce retroattivamente gli input congelati del confronto. Verificare sempre i singoli stadi: disponibilità del provider e parser KID non sono garantiti. L'eventuale pianificazione esterna deve invocare questo stesso comando; non è stata attivata automaticamente.

## Metodo del confronto

Novembre 2023–ottobre 2026: 36 mesi, 20 strumenti ammessi da un catalogo di 29. Tre profili provvisori (prudente, bilanciato, dinamico) e dieci alternative: finestre mobile/espansiva, regime classico/Markov, controlli non condizionati, decisioni senza sensibilità ai costi ma costi comunque applicati, equiponderazione periodica vincolata, buy & hold equiponderato vincolato all'ingresso e buy & hold con gli stessi pesi iniziali della strategia mobile classica.

Stime ricalibrate mensilmente, rendimenti disponibili strettamente prima della decisione; nuove osservazioni entrano solo nelle decisioni successive. I dati macro mantengono le disponibilità storiche. Standardizzazione/PCA e selezione dei regimi restano nel campione disponibile. Finestra mobile 120 mesi, espansiva dall'inizio disponibile. Nei mesi di macro non aggiornata si mantiene il portafoglio oppure si riparano i vincoli: non si inventano previsioni e non si saltano i mesi.

Capitale EUR 10.000, commissione ipotetica EUR 1 per ordine e spread totale ipotetico 10 bps. Sono scenari autorizzati, non tariffe storiche dei broker. Posizioni continue, long only, interamente investite; nessuna garanzia di negoziabilità delle frazioni. Prezzi EUR, rendimenti nominali già comprensivi dei costi ricorrenti del prodotto: nessuna seconda sottrazione TER. Orizzonte dell'utility un anno; statistiche sul NAV giornaliero e blocchi annuali. Il buy & hold rispetta i limiti all'ingresso, poi ammette la deriva dei pesi.

Il controllo dei costi confronta HOLD con proposte ammissibili. La ricerca dei supporti è approssimata, dichiarata nel report; l'esecuzione di un target riconcilia capitale, vendite, acquisti e costi. Non si dichiara un ottimo globale misto intero.

La sensibilità è un'analisi di scenari separati, non una selezione del parametro vincente. Il bootstrap appaiato circolare a blocchi di 3/12 mesi è descrittivo: non trasforma gli stessi tre anni in una validazione indipendente. I risultati mostrano anche benchmark migliori del modello.

## Broker ed eseguibilità

`config/broker_terms.json` contiene componenti documentate per Trade Republic, Scalable FREE, Directa, DEGIRO e Fineco Trading, osservate il 9 dicembre 2026. Non sono retrodatate al 2023; dopo 30 giorni vanno ricontrollate. La selezione richiede paese, valuta, piano, sede, tipo di ordine e condizioni di eleggibilità. Costi di sede/connettività/terzi eventualmente esclusi restano espliciti. Il primo acquisto PAC e i successivi sono tipi distinti, senza assumere che debbano avere costi diversi.

Fonti ufficiali da ricontrollare prima dell'uso:
[Trade Republic](https://traderepublic.com/it-it?openModal=pricing-scheme),
[PAC Trade Republic](https://support.traderepublic.com/it-it/760-What-are-savings-plans),
[Scalable](https://it.scalable.capital/costi-broker),
[Directa](https://www.directa.it/commissioni),
[DEGIRO](https://www.degiro.it/investire/comprare-etfs),
[Fineco](https://it.finecobank.com/trading/commissioni/).

```bash
.venv/bin/python -m src.brokers.documented_terms
.venv/bin/python -m src.portfolio.execution_preflight \
  --request conto_e_ordini.json --output verifica_ordini.json
```

Il JSON per il preflight deve contenere `as_of` con fuso, broker/piano, profilo, conto EUR con cash e quantità, ordini espliciti in sequenza, bid/ask con fonte e orario, disponibilità per strumento, sede, incrementi BUY/SELL, minimi, condizioni tariffarie e fonti degli eventuali costi aggiuntivi. Consultare `execution_preflight.py` e i relativi test per lo schema esatto. Non inserire evidenze fittizie nel proprio conto.

Il preflight blocca overselling, cash intermedio negativo, frazioni non supportate, minimi, preventivi scaduti e pesi incompatibili. La liquidità tecnica residua deve avere un limite esplicito ed essere al massimo l'1% del patrimonio; non è liquidità strategica. Non arrotonda automaticamente l'allocazione continua, non autentica le evidenze e non invia ordini. La conversione di grandi portafogli in lotti eseguibili e la connessione al conto restano da integrare.

## Qualità dei dati e KID

`market_review.py` produce una coda non distruttiva. Include un indice total return con convenzione di prezzo esplicita, un ledger per split e dividendi che accredita soltanto alla data di pagamento e sulle quantità aventi diritto, e un confronto con prezzi indipendenti dello stesso ISIN/listing. Questi strumenti non rendono automaticamente validi i nove strumenti esclusi: occorrono evidenze/eventi verificati e integrazione nel percorso eseguibile. Nessuna interpolazione o soglia allentata per migliorare i risultati.

`catalog_sync.py` registra tutti i 29 strumenti in un database isolato e riusa l'acquisitore KID. Accetta anche un registro JSON `ISIN -> {"url": "https://..."}` con URL ufficiali approvati, verifica ISIN/data nel PDF, archivia hash e costo verificato. KID non trovato o parser incerto non significa costo zero. I provider possono cambiare endpoint: le indisponibilità restano in copertura. I rendimenti storici non richiedono di sottrarre nuovamente questi costi.

## Cosa non è ancora certificato

- Nove serie richiedono riconciliazione/eventi o maggiore storia; alcuni KID restano mancanti/non leggibili.
- Universo corrente, prezzi scaricati oggi: non un universo storico completo di prodotti esistenti/delistati; alternative nella stessa categoria ancora limitate.
- Profili e limiti sono provvisori, non validazione indipendente di adeguatezza.
- Tariffe documentate non provano disponibilità, frazioni, minimi e qualità di esecuzione sul conto dell'utente; fiscalità e impatto di mercato esclusi.
- `forward_protocol_v2.json` congela le regole per una valutazione futura di almeno 12 mesi. Nessuna performance futura può essere attestata ora. Modifiche alle regole richiedono una nuova versione: il protocollo precedente non viene sovrascritto.

Il completamento del workflow indica che i programmi sono terminati e hanno prodotto gli output attesi, non che tutte le fonti siano complete o che il prodotto sia pronto alla produzione. Frontend invariato.
