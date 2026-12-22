# Step 4.13 · Cost-Aware Rebalancing

Dalla radice di `quant-portfolio-platform`, con l'ambiente virtuale attivo,
crea un file `holdings.json` con valuta, liquidità e quantità detenute.

```json
{
  "currency": "EUR",
  "cash": "20",
  "positions": {"IE00B4WXJJ64|XETRA|EUNH|EUR": "10"}
}
```

I codici sono gli `asset_id` del 4.9. Le posizioni omesse hanno quantità zero.
Per una prova offline con importi ipotetici:

```sh
python3 -m src.portfolio.cost_aware_rebalancer \
  --holdings holdings.json --demo-fee 1 --demo-spread-bps 10 \
  --inflation 2 --output rebalancing_report.json
```

La demo parte dall'ultima chiusura disponibile alla data della valutazione,
assume 1 EUR per ordine e 10 punti base di spread bid/ask totale come
indicato nel comando. La tariffa demo è temporanea. Senza `--as-of` usa la
data del modello 4.9. Senza `--inflation` usa l'IPCA italiano via Eurostat,
con il criterio del 4.12.

## Quotazioni e tariffe del broker

```sh
python3 -m src.portfolio.cost_aware_rebalancer \
  --holdings holdings.json --quotes quotes.json --as-of 2026-11-04 \
  --broker "Nome broker" --plan standard --contribution 100 \
  --gamma 10 --horizon 1 --max-weight 0.40 --minimum-cash 25 \
  --min-gain-bps 5 --output rebalancing_report.json
```

Usa la data delle quotazioni, pari o successiva alla stima del 4.9. Ogni
asset del modello richiede una voce in `quotes.json` con `date`, `bid` e
`ask`, oltre al suo storico di prezzi e costo annuo nel database ETF.

- `manual_step` e `manual_minimum` definiscono il passo e il controvalore
  minimo di acquisto. I valori predefiniti sono una quota e zero.
  Le vendite usano gli stessi parametri, oppure `sell_step` e
  `sell_minimum` se forniti. Inserisci passi frazionari solo dove il
  broker li consente per quel lato. I minimi sono nella valuta del conto.
- Per un listing in valuta estera, indica anche `fx_rate` (valuta del
  conto per unità di valuta del listing) e `fx_fee_percent`. Il modello
  del 4.9 e il conto devono condividere la valuta, EUR di default.
- Il broker deve avere una tariffa BUY e, se ci sono posizioni, SELL
  alla data indicata. `--simulation` seleziona un piano simulato già
  registrato. Per una quotazione reale non vengono supposti spread,
  tassi FX o commissioni. Si valutano ordini manuali BUY e SELL.

## Decisione e vincoli

La base di confronto è HOLD, includendo il capitale aggiuntivo nella
liquidità iniziale. Ogni alternativa usa il rendimento reale atteso
netto sullo stesso orizzonte meno la penalità per la varianza reale.
Il capitale aggiuntivo è l'unico versamento. Il costo di negoziazione
riduce il patrimonio valutato al midpoint e comprende spread, FX e
commissioni. I rendimenti storici del 4.9 incorporano già i costi
ricorrenti. Usa `--gross-returns` solo per input al lordo.

Gli ordini comprano all'ask e vendono al bid. Le vendite con ricavi netti
positivi precedono le altre vendite e gli acquisti. Il modello assume che
i proventi siano riutilizzabili nella stessa sessione. Le proposte
rispettano quantità disponibili, passi, minimi, saldo finale e tetto per
singolo ETF calcolato sul patrimonio dopo i costi. HOLD può conservare
una violazione già presente e il report la mostra in `within_limits`.

Un ribilanciamento deve superare l'utility di HOLD di oltre
`--min-gain-bps` (punti base dell'utility sull'intero orizzonte).
Il turnover è la somma dei controvalori acquistati e venduti al midpoint,
divisa per il patrimonio iniziale. Il JSON è scritto su terminale e,
con `--output`, anche su file. La modalità `exhaustive` esamina tutte
le combinazioni candidate. `bounded` usa una griglia e una ricerca a
larghezza limitata, con garanzia globale disattivata nel report.

```sh
python3 -m unittest discover -s tests -v
```

## Esposizione obbligatoria

`--max-cash-weight 0` richiede zero cassa residua sul patrimonio finale.
Una frazione positiva, per esempio `0.02`, permette un residuo tecnico
entro il limite scelto. Se HOLD viola uno dei vincoli, il motore cerca
l'allocazione ammissibile con utility maggiore anche se l'utility scende
rispetto a HOLD. Il report indica `investment_constraint` come motivo.
Se HOLD è ammissibile, continua a valere la soglia di miglioramento.

Il comando segnala un errore se non trova candidati ammissibili. In
modalità approssimata questo significa che la ricerca non ha trovato
una soluzione. Quote, commissioni, minimi e tetti per ETF possono
rendere impraticabile il residuo zero. La strategia resta long-only.
