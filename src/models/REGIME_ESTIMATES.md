# Step 4.15.2 · Stime ETF condizionate ai regimi

Dalla radice del progetto, con l'ambiente virtuale attivo:

```sh
python3 -m src.models.adaptive_regime_engine \
  --demo --start 2025-10 --end 2025-12 --components 2 \
  --output macro_regime_demo.json > /dev/null

python3 -m src.models.regime_conditional_estimates \
  --regimes macro_regime_demo.json --demo --output macro_etf_estimates_demo.json
```

Entrambi i dataset della demo sono sintetici. I report 4.15.1 precedenti
all'introduzione di `historical_signals` vanno rigenerati.

## Dati effettivi

Al posto della demo, passa `--returns etf_monthly_vintages.csv` e
un'opzione `--asset` per ciascun asset ID. Usa un report 4.15.1 prodotto
da osservazioni macro con date di disponibilità documentate. Il CSV
dei rendimenti ha questo formato:

```csv
return_month,asset_id,available_on,total_return
2025-01,IE00B4L5Y983|XETRA|EUNL|EUR,2025-02-03,0.0125
```

Il total return è in decimali, include le distribuzioni e dev'essere
nella stessa valuta di riferimento per tutti gli ETF. La data di
disponibilità si riferisce all'intero mese e a tutti gli input usati
nel calcolo. Per le revisioni aggiungi righe con la nuova data.
Una riga con data pari o successiva al cutoff resta esclusa.

## Metodo

- Per una calibrazione, il modello del mese rilegge gli input macro
  che erano disponibili all'inizio di ciascun mese storico. I
  rendimenti si abbinano al mese della decisione, che inizia dopo
  la disponibilità del segnale macro. Gli ETF devono avere tutti
  un rendimento disponibile entro il cutoff corrente.
- I segnali storici appartengono allo spazio dei regimi del modello
  corrente. Sono classificazioni retrospettive con input storici,
  non previsioni emesse allora. Nel walk-forward si ricostruisce
  l'intera calibrazione a ogni data.
- Le probabilità storiche pesano le medie e le covarianze per
  regime. Regimi con poco supporto vengono avvicinati al campione
  non condizionato. Il report riporta massa, numerosità effettiva
  e peso attribuito alla stima specifica del regime.
- Le probabilità correnti combinano le stime. La covarianza finale
  include anche la dispersione fra le medie dei regimi. Media e
  covarianza mensili vengono moltiplicate per 12 sotto l'ipotesi di
  assenza di autocorrelazione. I costi ricorrenti già incorporati
  nei total return non vengono sottratti di nuovo.
- Il JSON riporta stime non condizionate, stime per regime, stima
  combinata, campione temporale e stato di ogni calibrazione.
  Con meno di 24 mesi comuni (modificabile con `--min-months`),
  la stima è indisponibile. Il collegamento agli ottimizzatori
  rientra nel 4.15.3.

```sh
python3 -m unittest discover -s tests -p 'test_regime_conditional_estimates.py' -v
```
