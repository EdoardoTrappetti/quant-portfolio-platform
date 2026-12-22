# Input reali per il 4.16 · ALFRED e OpenBB

Il collector ALFRED ricostruisce snapshot storici delle serie FRED esistenti.
Il collector OpenBB legge il ticker Yahoo del listing dal database ETF,
scarica prezzi e azioni societarie e prepara rendimenti mensili.
Le cache contengono le risposte originali e i report registrano la provenienza.

## 1. Versioni macro disponibili all'epoca

Con l'ambiente principale del progetto attivo:

```sh
python3 -m src.data_collection.fred_vintage_collector \
  --first-snapshot 2010-12 --last-snapshot 2026-10 \
  --observation-start 2000-01-01 \
  --output data/processed/real_inputs/macro_vintages.csv
```

Serve la chiave `FRED_API_KEY` già nel file `.env`. Non viene scritta
nelle cache o nei messaggi d'errore. Ogni mese richiede cinque richieste,
più eventuali pagine. Le risposte vengono conservate per riprendere
l'acquisizione senza riscaricare. Non modificare il formato della cache.

Le feature sono WTI_MOM, GAS_MOM, ENERGY_CPI_MOM, FIN_STRESS e BANK_LENDING.
Le variazioni mensili sono calcolate interamente nello stesso snapshot;
lo stress è una media mensile e il lending trimestrale è riportato ai mesi
successivi solo dopo che il dato è presente nello snapshot.

`available_on` è la fine del mese dello snapshot: una data conservativa
di disponibilità verificata, non il giorno esatto della prima pubblicazione.
Il motore consulta soltanto snapshot antecedenti al cutoff. Le revisioni
sono registrate come nuove versioni. I campi real-time originali rimangono
nelle risposte FRED. Le serie WUI, WUPI, GPR e GSCPI richiedono acquisitori
con storia delle revisioni separati. Questo percorso usa il sottoinsieme
FRED dichiarato, non attribuisce date fittizie a quelle serie.

## 2. OpenBB in ambiente separato

L'adapter collaudato usa OpenBB 4.7.2 e openbb-yfinance 1.6.3. La V5
ha interfacce e provider differenti. Le dipendenze sono isolate.

```sh
python3 -m venv .venv-openbb
.venv-openbb/bin/python -m pip install -r requirements-openbb.txt

.venv-openbb/bin/python -m src.data_collection.openbb_market_collector \
  --start 2010-01-01 --end 2026-11-05 \
  --asset 'IE00B4L5Y983|XETRA|EUNL|EUR' \
  --asset 'IE00B5BMR087|XETRA|SXR8|EUR' \
  --output-dir data/processed/real_inputs \
  --execution-proxy-spread-bps 10 --execution-start 2023-11 --execution-end 2026-11
```

I rendimenti mensili provengono da prezzi veri. Includono le distribuzioni
tramite reinvestimento giornaliero sui prezzi e dividendi corretti per split
forniti dal provider. Il download rappresenta la storia corrente di Yahoo,
non un archivio delle revisioni storiche dei prezzi. `available_on` è il
primo giorno del mese seguente. Nel motore la disponibilità è strettamente
precedente al cutoff, perciò quel mese entra nella stima dalla decisione
successiva.

L'opzione execution-proxy produce un file con prezzi di esecuzione
ipotetici attorno alle chiusure reali. Non scarica bid/ask storici.
Richiede fondi ad accumulazione senza split o distribuzioni osservati.
Può essere omessa per esportare soltanto i rendimenti. Per dati di
esecuzione effettivi passa al 4.16 un file mercato da una fonte appropriata.

## 3. Walk-forward con il sottoinsieme reale

Con l'ambiente principale del progetto attivo:

```sh
python3 -m src.portfolio.adaptive_walk_forward \
  --start 2023-11 --end 2026-10 --capital 10000 \
  --vintages data/processed/real_inputs/macro_vintages.csv \
  --feature WTI_MOM --feature GAS_MOM --feature ENERGY_CPI_MOM \
  --feature FIN_STRESS --feature BANK_LENDING \
  --returns data/processed/real_inputs/etf_monthly_vintages.csv \
  --market data/processed/real_inputs/monthly_market_proxy.csv \
  --asset 'IE00B4L5Y983|XETRA|EUNL|EUR' \
  --asset 'IE00B5BMR087|XETRA|SXR8|EUR' \
  --broker 'Nome broker configurato' --max-weight 0.65 --max-cash-weight 0 \
  --output adaptive_walk_forward_real_prices.json
```

Il nome del broker deve corrispondere a un piano tariffario documentato,
con copertura di tutto l'intervallo. Per uno scenario con commissioni
ipotetiche occorre un piano esplicitamente simulato e `--simulation`.
Il collector non crea tariffe. Con vincolo di liquidità zero le quote
intere e le commissioni possono rendere il problema inammissibile.
Il motore mantiene il vincolo e segnala l'errore.

Il 4.16 ora esegue nella prima sessione comune presente del mese
(entro sette giorni dal primo). La calibrazione macro resta fissata
al primo del mese, precedente alla sessione. La valutazione finale richiede
anche la prima sessione del mese successivo. La stessa convenzione vale
per tutte le strategie. I dati macro in cache e la storia di mercato
vanno mantenuti per riprodurre la stessa esecuzione.

```sh
python3 -m unittest discover -s tests -v
```

## Copertura effettiva ALFRED

Il collector verifica la prima versione archiviata per ogni serie tramite
`series/vintagedates`. Salta solo gli snapshot precedenti a quella data
e li registra come `unavailable_before_archive` nella provenienza.
Le versioni presenti sono esportate normalmente. Altri errori API
interrompono l'acquisizione.

Copertura verificata sulle serie utilizzate:

| Serie | Prima versione archiviata |
| --- | --- |
| DCOILWTICO | 2011-04-06 |
| MHHNGSP | 2014-12-10 |
| CPIENGSL | 1996-12-12 |
| STLFSI4 | 2022-11-10 |
| DRTSCILM | 2010-04-20 |

Lo storico economico osservato può essere molto più lungo dello storico
delle versioni archiviate. Usare un valore odierno al posto di uno
snapshot mancante anticiperebbe informazioni. Il collector mantiene
distinti i due casi. Dopo l'export verifica il numero di snapshot saltati
e le prime date della provenienza prima di avviare il backtest.

Con STLFSI4 l'archivio non contiene abbastanza decisioni storiche per
la stima e validazione precedenti a un backtest iniziato nel 2023.
Per quell'intervallo si può scegliere esplicitamente un modello con le
quattro altre feature oppure integrare una fonte storica dello stress.
La serie non viene sostituita automaticamente con una diversa versione
dell'indice. Le versioni dell'indice possono avere metodologie differenti.
