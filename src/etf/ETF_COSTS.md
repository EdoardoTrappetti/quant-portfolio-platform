# Step 4.11 · Costi ETF

Il modulo usa il database SQLite ETF esistente. `etf_costs` conserva il TER
annuo per ISIN con data di decorrenza e fonte. La tabella `etf_listings`
fornisce la valuta di negoziazione. I dati di mercato e le condizioni di
conversione valutaria devono essere forniti per ogni stima.

## Esempio riproducibile

Esegui dalla radice del progetto con Python 3.10 o superiore. L'esempio usa
un database in memoria e valori fittizi.

```sh
python3 - <<'PY'
from contextlib import closing
import sqlite3

from src.etf.database import SCHEMA_PATH
from src.etf.etf_cost_engine import ETFCostEngine

with closing(sqlite3.connect(":memory:")) as conn:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.execute("INSERT INTO etf_master (isin, fund_name) VALUES ('DEMO', 'ETF demo')")
    conn.execute("""
        INSERT INTO etf_listings (listing_id, isin, ticker, exchange, trading_currency)
        VALUES (1, 'DEMO', 'DEMO', 'DEMO', 'USD')
    """)
    costs = ETFCostEngine(conn)
    costs.record_ter("DEMO", "0.20", valid_from="2026-01-01", source="Ipotesi demo")
    holding = costs.estimate_holding("DEMO", 1000, currency="EUR", as_of="2026-11-16")
    trade = costs.estimate_trade(
        1, 10, side="BUY", bid="99.90", ask="100.10", account_currency="EUR",
        fx_rate="0.85", fx_fee_percent="0.25",
    )
    print(f"TER stimato per un anno: {holding.cost:.2f} {holding.currency}")
    print(f"Spread: {trade.spread_cost:.2f} {trade.account_currency}")
    print(f"Costo cambio: {trade.fx_cost:.2f} {trade.account_currency}")
PY
```

Nel progetto usa `src.etf.database.get_connection()` per aprire il
database esistente. Registra i TER verificati con `record_ter`,
indicando il documento dell'emittente e la decorrenza. Chiama
`conn.commit()` per salvare gli inserimenti.

## Convenzioni di calcolo

- `annual_percent="0.20"` indica lo 0,20% annuo. La stima usa il TER
  in vigore alla data richiesta, un valore della posizione costante e
  `days / 365`. Per un periodo con aliquote diverse, calcola la stima
  per ciascun tratto e somma i risultati.
- Per un'operazione si applica metà del bid-ask spread al controvalore
  rispetto al prezzo medio. La stima assume esecuzione all'ask per
  `BUY` e al bid per `SELL` e usa quotazioni nella valuta del listing.
- Per negoziazioni in un'altra valuta, `fx_rate` indica quante unità della
  valuta del conto corrispondono a un'unità della valuta del listing.
  Usa il tasso di riferimento prima della maggiorazione e indica
  `fx_fee_percent` separatamente, anche se zero. La commissione
  percentuale di conversione si applica al controvalore di esecuzione.
  La valuta del fondo può differire dalla valuta di negoziazione.
- Il totale di negoziazione somma spread e costo FX. Le commissioni per
  ordine si calcolano con il modulo broker dello Step 4.10. Il TER è
  incorporato nel valore del fondo e va tenuto distinto quando i
  rendimenti di partenza lo incorporano già.

Per eseguire i test:

```sh
python3 -m unittest discover -s tests -p 'test_etf_cost_engine.py' -v
```
