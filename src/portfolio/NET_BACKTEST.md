# Step 4.14 · Backtest netto dei costi

Da `quant-portfolio-platform`, con l'ambiente virtuale attivo:

```sh
python3 -m src.portfolio.net_performance_backtest \
  --start 2025-01-02 --end 2026-11-04 --capital 1000 --lookback 126 \
  --asset 'IE00B4L5Y983|XETRA|EUNL|EUR' \
  --asset 'IE00B53SZB19|XETRA|SXRV|EUR' \
  --asset 'IE00B5BMR087|XETRA|SXR8|EUR' \
  --demo-fee 1 --demo-spread-bps 10 --output net_backtest_demo.json
```

È una demo sui prezzi di chiusura SQLite, con tariffa fissa e spread
ipotetici espliciti e senza flussi societari. Le date derivano
dall'intersezione delle sedute dei listing selezionati. Per valutare i
risultati come ricerca storica servono prezzi eseguibili e azioni
societarie storiche come descritto sotto. Il JSON viene mostrato nel
terminale e salvato nel percorso indicato.

## Dati storici di mercato

Sostituisci le opzioni demo con `--market market.csv --broker "Nome broker"
--plan standard`. Le colonne richieste sono:

```csv
date,asset_id,available_on,bid,ask,distribution,split_ratio
2026-01-02,IE00B4L5Y983|XETRA|EUNL|EUR,2026-01-02,99.90,100.10,0,1
```

Il CSV deve includere un prezzo bid/ask eseguibile per ogni asset di ogni
seduta inclusa, oltre a `lookback + 1` sedute di preparazione prima di
`--start`. Usa prezzi per quota dell'epoca, su cui gli split non siano
già applicati retroattivamente. `distribution` è il contante accreditato
per quota detenuta prima delle operazioni sulla seduta e prima di un
eventuale split, espresso nella valuta del listing. Usa `0` se non c'è
accredito e `1` se non c'è split. Le distribuzioni vanno datate quando
diventano utilizzabili nel conto. Il segnale usa il total return
ricostruito alla stessa data di accredito. Per valute diverse dal conto,
aggiungi `fx_rate` e `fx_fee_percent` a ogni riga. I passi degli ordini e
minimi opzionali si chiamano `step` e `minimum` e si applicano a entrambi
i lati. La commissione per ordine viene selezionata alla data di
esecuzione. Le tariffe reali devono risultare già verificate a quella
data. `--simulation` sceglie un piano simulato registrato. La liquidità
può avere un tasso nominale esplicito con `--cash-rate`; il default è zero.

## Regole del confronto

- La prima esecuzione avviene nella prima seduta disponibile a partire
  da `--start`; le successive ogni `--interval` sedute (21 di default).
  Per ognuna, si ricalcolano rendimenti e covarianze del 4.9 usando
  soltanto i rendimenti fino alla seduta precedente. Il JSON riporta
  l'ultima data utilizzata da ciascun segnale.
- I benchmark sono equiripartizione periodica sulle stesse date,
  acquisto equiripartito iniziale seguito da buy-and-hold, e sola
  liquidità. Le strategie che operano usano gli stessi prezzi, costi,
  passi, minimi e vincolo di liquidità. Il limite `--max-weight` è
  quello della strategia 4.13. I benchmark mirano al peso (1/N) al
  midpoint e usano quantità acquistabili dopo le vendite e i costi.
- Il risultato usa il valore al midpoint dell'ultima seduta, senza
  liquidazione forzata. Il report espone serie giornaliera, ordini,
  rendimenti nominali netti, volatilità, drawdown, turnover, costi
  e differenza di rendimento rispetto ai benchmark. I costi ricorrenti
  già riflessi nei prezzi non vengono sottratti una seconda volta.
- Il codice controlla l'ordine temporale e rifiuta sedute parziali e
  dati dichiarati disponibili in ritardo. La qualità storica dipende
  anche dalla fonte: usa un universo fissato in anticipo e dati
  disponibili alla data indicata. Un universo scelto oggi può
  introdurre bias di sopravvivenza. Il file deve includere tutte le
  sedute rilevanti: una seduta mancante per ogni asset non è rilevabile
  senza un calendario esterno. Si assume esecuzione ai prezzi forniti
  e riutilizzo immediato dei ricavi delle vendite. Il modello tratta
  accrediti e prezzi come input al netto di eventuali effetti già
  incorporati dai dati e non calcola imposte o slippage aggiuntivo.
  Quando `search` è `bounded`, il 4.13 usa una ricerca approssimata.

```sh
python3 -m unittest discover -s tests -v
```

## Strategia long-only con esposizione obbligatoria

Aggiungi `--max-cash-weight 0` per richiedere zero liquidità dopo ogni
decisione della strategia sensibile ai costi. Con quote intere e
commissioni, una tolleranza come `--max-cash-weight 0.02` limita al 2%
il residuo tecnico. La modalità esclude il benchmark di sola liquidità.
I due benchmark equiripartiti mantengono le proprie regole di esecuzione.
Il tetto è controllato alle decisioni. Tra due sedute di ribilanciamento
il peso della liquidità può cambiare per mercato, interessi e accrediti.

Esempio offline con due ETF e massimo 2% di liquidità residua:

```sh
python3 -m src.portfolio.net_performance_backtest \
  --start 2025-01-02 --end 2026-11-04 --capital 5000 --lookback 126 \
  --asset 'IE00B4WXJJ64|XETRA|EUNH|EUR' \
  --asset 'IE00B4L5Y983|XETRA|EUNL|EUR' \
  --max-weight 0.65 --max-cash-weight 0.02 \
  --demo-fee 1 --demo-spread-bps 10 --output net_backtest_full_invested.json
```
