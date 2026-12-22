# Step 4.12 · Ottimizzazione per capitale

Dalla radice del progetto, con l'ambiente virtuale attivo:

```sh
python3 -m src.portfolio.capital_aware_optimizer \
  --capital 100 --capital 1000 --capital 10000 --capital 100000 \
  --demo-spread-bps 10 > capital_aware_report.json
```

La demo usa la data, i rendimenti, le covarianze e i pesi prodotti dal 4.9,
i prezzi di chiusura nel database ETF e il costo annuo documentato. La
commissione di 1 unità della valuta del conto per ordine e lo spread bid-ask
totale di 10 punti base nel comando sono ipotesi. La demo usa quote intere.

## Input di uno scenario con broker

```sh
python3 -m src.portfolio.capital_aware_optimizer \
  --capital 1000 --broker "Nome broker" --plan standard \
  --quotes quotes.json --gamma 10 --horizon 1 > capital_aware_report.json
```

Il piano deve esistere nel database broker alla data dello Step 4.9.
Per una tariffa di simulazione già registrata aggiungi `--simulation`.
Il file JSON di quotazioni deve contenere una voce per ogni `asset_id`
del 4.9, inclusi gli strumenti con peso teorico zero. Esempio di una voce
con valori ipotetici:

```json
{
  "IE00B4L5Y983|XETRA|EUNL|EUR": {
    "date": "2026-11-04",
    "bid": "100.00",
    "ask": "100.10",
    "manual_step": "1",
    "manual_minimum": "0",
    "pac": {"eligible": true, "step": "0.01", "minimum": "10"}
  }
}
```

Inserisci `pac.eligible: true` solo dopo aver verificato che lo strumento
sia idoneo presso il broker e che i limiti indicati siano applicabili.
La modalità PAC rappresenta la prima esecuzione. Il passo è espresso in
quote e i minimi nella valuta del conto. Gli ordini manuali usano quote
intere per impostazione predefinita. I decimali di prezzo, passo e
tariffa possono essere espressi come stringhe. Per listing in valuta
estera fornisci anche `fx_rate` (valuta conto per unità di valuta
listing) e `fx_fee_percent` (percentuale sul controvalore eseguito).
La valuta conto e la valuta dei rendimenti del 4.9 devono coincidere.
Il motore usa la tariffa broker configurata nella valuta del conto.

## Calcolo e report

- Confronta acquisti e liquidità. Per impostazione predefinita usa la
  variazione a 12 mesi dell'IPCA italiano (indice generale) dalla prima
  pubblicazione completa Eurostat, serie `prc_hicp_fpd`. Alla data del
  4.9 usa il mese di due mesi prima, lasciando trascorrere l'intero mese
  di pubblicazione. Il report registra fonte e mese di riferimento.
  L'osservazione storica è l'ipotesi costante di base dello scenario.
  `--inflation 2` imposta manualmente un'ipotesi annua del 2% e funziona
  anche offline. Se Eurostat o l'osservazione non sono disponibili,
  il comando termina con un messaggio esplicito. `--cash-rate` è il tasso annuo nominale sulla liquidità,
  pari a zero se omesso. Il budget comprende acquisti all'ask, commissioni broker e costo FX.
  Il peso calcolato al prezzo medio è limitato da `--max-weight` (40% di default).
- La funzione obiettivo è rendimento reale atteso sull'orizzonte
  meno avversione al rischio × varianza reale sull'orizzonte / 2.
  La proiezione ETF è lineare e il tasso della liquidità è composto. Il
  motore sottrae i costi iniziali una sola volta, deflaziona il capitale
  finale atteso per (1 + inflazione annua) elevato agli anni e divide
  la varianza nominale per il quadrato dello stesso fattore. L'inflazione
  è un'ipotesi comune e costante per tutte le allocazioni.
  La ricerca è esaustiva per problemi piccoli e usa una griglia e una
  ricerca a larghezza limitata per quelli più grandi.
- Il rendimento storico del 4.9 incorpora già i costi ricorrenti. Il
  costo annuo di detenzione è esposto nel report. Per input dichiaratamente
  lordi, `--gross-returns` sottrae il costo ricorrente una sola volta.
- Il report contiene quantità, modalità, costi, pesi sul capitale
  iniziale, liquidità residua, rendimento, volatilità e riferimento teorico.
  Il report include il rendimento reale netto e il valore atteso in
  potere d'acquisto iniziale, con una base di confronto tutta in liquidità.
  Le quotazioni stimano l'esecuzione e il piano assume che le quantità
  siano disponibili ai prezzi indicati. Il perimetro è un nuovo portafoglio.

```sh
python3 -m unittest discover -s tests -v
```
