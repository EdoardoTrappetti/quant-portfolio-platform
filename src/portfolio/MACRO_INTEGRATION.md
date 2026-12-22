# Step 4.15.3 · Integrazione delle stime macro

Dalla radice del progetto, con l'ambiente virtuale attivo:

```sh
python3 -m src.portfolio.macro_portfolio_integration --demo --output macro_portfolio_demo.json
```

La demo esegue 4.15.1, 4.15.2 e allocazione con dati sintetici, capitale
5000 EUR, due ETF, costo di un euro per ordine, bid 101.90 EUR, ask 102 EUR,
quote intere, inflazione del 2%, peso massimo 65%
e liquidità finale esattamente zero.
Il report riporta tutte queste ipotesi e le stime usate.

Per dati effettivi, rigenera il report 4.15.2 con la valuta comune
dei rendimenti, indicata da `--currency EUR`. I report precedenti privi
di `currency` e `returns_basis` vanno rigenerati.

```sh
python3 -m src.portfolio.macro_portfolio_integration \
  --estimates macro_etf_estimates.json --as-of 2025-12-01 \
  --holdings holdings.json --quotes quotes.json --broker "Nome broker" \
  --max-weight 0.40 --max-cash-weight 0 \
  --output macro_portfolio_report.json
```

Holdings e quotazioni seguono il formato del 4.13. Per costruire un
portafoglio iniziale indica `positions: {}` e il capitale in `cash`.
Il percorso iniziale riusa il calcolo dei costi e il caricamento
asset del 4.12, applicando gli ordini e i vincoli del 4.13 anche
all'acquisto iniziale. Il motore condizionato usa ordini manuali.

La calibrazione deve essere disponibile e appartenere allo stesso mese
della decisione. Il programma controlla identità degli asset, valuta,
simmetria e semidefinitezza della covarianza, date degli input e rendimenti
del campione. Il report include l'intera provenienza della stima.
I total return devono incorporare i costi ricorrenti. Il costo annuo ETF
rimane esposto e non viene sottratto nuovamente dall'utility.

Il residuo massimo predefinito è zero. Con quote intere e commissioni
può essere impossibile rispettarlo. `--max-cash-weight 0.02` autorizza
un residuo entro il 2% del patrimonio finale. I portafogli esistenti
possono restare HOLD quando rispettano i vincoli e il beneficio netto
non supera la soglia. Una ricerca approssimata è dichiarata nel JSON.
Questa integrazione produce una decisione puntuale. Il walk-forward
adattivo e le statistiche degli ultimi tre anni rientrano nel 4.16.

```sh
python3 -m unittest discover -s tests -v
```
