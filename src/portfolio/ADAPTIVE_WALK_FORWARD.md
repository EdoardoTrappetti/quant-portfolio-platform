# Step 4.16 · Adaptive Walk-Forward Evaluation

Dalla radice del progetto, con l'ambiente virtuale attivo:

```sh
python3 -m src.portfolio.adaptive_walk_forward \
  --demo --start 2023-01 --end 2025-12 --output adaptive_walk_forward_demo.json
```

La demo è sintetica e riproducibile. Usa osservazioni macro con pubblicazioni
e revisioni simulate, prezzi sintetici crescenti/decrescenti, quote intere,
commissioni zero e spread zero. Il capitale iniziale corrisponde al prezzo
del primo asset moltiplicato per 100 per permettere un investimento con
saldo zero nella prima decisione. Il peso massimo demo è 100%. Il report
esplicita tutti questi parametri. Le ipotesi consentono di verificare il
flusso a zero cassa e non misurano la performance degli ETF reali.

## Esecuzione su input reali

Gli strumenti reali si identificano con gli asset ID del database.
I file contengono i dati e il terminale avvia la valutazione.

```sh
python3 -m src.portfolio.adaptive_walk_forward \
  --start 2023-11 --end 2026-10 --capital 10000 \
  --vintages macro_vintages.csv --feature growth --feature inflation --feature stress \
  --returns etf_monthly_vintages.csv --market monthly_market.csv \
  --asset 'IE00B4L5Y983|XETRA|EUNL|EUR' \
  --asset 'IE00B4WXJJ64|XETRA|EUNH|EUR' \
  --broker 'Nome broker' --max-weight 0.65 --max-cash-weight 0 \
  --output adaptive_walk_forward.json
```

I percorsi e le feature vanno sostituiti con gli input effettivamente
disponibili. Per macro e total return si usano gli stessi formati dei
4.15.1 e 4.15.2. La storia deve precedere l'inizio della valutazione abbastanza
da soddisfare training e validazione macro e almeno 24 mesi ETF comuni.
I dati macro finalizzati esistenti non contengono le versioni storiche
necessarie. Ogni return deve essere nella valuta del conto e includere
distribuzioni e costi ricorrenti già incorporati nei prezzi.

Il file mercato usa le colonne del 4.14:
`date,asset_id,available_on,bid,ask,distribution,split_ratio`, con passo,
minimi e cambio opzionali. Richiede una quotazione alla prima data
di ciascun mese e alla prima data del mese successivo all'ultimo valutato.
Sono confini mensili di esecuzione e valutazione dichiarati dalla fonte.
Se la borsa è chiusa a quella data, serve un dataset coerente di confini
eseguibili oppure un'estensione del calendario: il motore segnala il
confine mancante e non anticipa una chiusura successiva.
`distribution` è l'accredito per quota precedente aggregato fino al confine;
`split_ratio` è il fattore aggregato. I prezzi devono essere quelli delle
quote dell'epoca. I ricavi delle vendite sono subito disponibili.
I benchmark sono l'equiponderato mensile e il buy-and-hold equiponderato,
con le stesse condizioni di esecuzione. I benchmark conservano i loro
residui operativi e l'adattivo impone il tetto scelto a ciascuna decisione.

## Metodo e risultati

Ogni primo del mese ricostruisce le versioni macro pubblicate prima del
cutoff, ripete selezione e calibrazione dei regimi, ristima rendimenti
e covarianze condizionati e chiama il motore 4.13. Non legge i risultati
futuri per scegliere modelli o parametri. I rendimenti usati per la
stima hanno disponibilità precedente al cutoff. I rendimenti realizzati
derivano invece dal portafoglio e dai prezzi successivi.

Il default usa 36 mesi a partire dal mese finale selezionato. La CLI
consente intervalli diversi. Il JSON contiene ogni calibrazione,
tutti gli ordini, le tariffe, la serie dei patrimoni mensili e statistiche
nominali nette: rendimento totale/annualizzato, volatilità annualizzata
su rendimenti mensili, drawdown mensile, costi e turnover.
Il drawdown inframensile non è osservato. L'utility è nominale in questa
valutazione e l'inflazione è zero per tutte le strategie. Per misurare
potere d'acquisto storico serve una serie IPCA realizzata aggiuntiva.

Con zero cassa, quote e commissioni possono rendere la decisione
inammissibile. Il programma si ferma e segnala l'errore. Le ricerche
approssimate sono dichiarate per ciascuna decisione. Imposte, impatto
di mercato e slippage aggiuntivo non sono modellati. L'universo va fissato
prima del test per controllare il bias di sopravvivenza.
`--simulation` usa una tariffa simulata già registrata nel database.

```sh
python3 -m unittest discover -s tests -p 'test_adaptive_walk_forward.py' -v
```

## Finestre e report annuali

Sono disponibili `--window rolling --training-months 120` e `--window expanding`,
con `--sample-start` opzionale. La selezione predefinita è predittiva macro,
con K=1..5 e regimi persistenti/rari ammessi. Markov è opzionale tramite
`--regime-dynamics markov`; `independent` è la base. Le performance dei
blocchi successivi di 12 mesi sono in `strategies.*.annual_periods`;
non vengono usate per scegliere retrospettivamente il modello.
Vedi [REGIME_WINDOWS.md](../models/REGIME_WINDOWS.md) per assunzioni e limiti.
