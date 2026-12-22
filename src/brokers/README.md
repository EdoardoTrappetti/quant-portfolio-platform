# Step 4.10 · Tariffe broker e commissioni per ordine

Dalla radice del repository, con Python 3.10 o successivo:

```sh
python -m src.brokers.broker_database
python -m unittest discover -s tests -p 'test_brokers.py' -v
```

Il primo comando inizializza `data/brokers/broker_database.sqlite`. Usa
`--db PERCORSO` per scegliere un altro file. Lo schema è identificato da
`PRAGMA user_version`. Il database iniziale è vuoto. Il comando aggiorna anche lo schema dalla
versione 1 alla 2, conservando le tariffe già registrate.

## Simulazione riproducibile

Dalla radice del repository:

```sh
python - <<'PY'
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from src.brokers.broker_database import BrokerDatabase, OrderCostRule
from src.brokers.transaction_cost_engine import Order, evaluate_capital_scenario

with TemporaryDirectory() as tmp:
    db = BrokerDatabase(Path(tmp) / "demo.sqlite")
    db.add_plan_version(
        "Broker demo",
        "standard",
        valid_from="2026-01-01",
        source="Ipotesi didattica di 1 EUR per ordine",
        simulation=True,
        rules=[
            OrderCostRule("BUY", "EUR", fixed_fee="1"),
            OrderCostRule("SELL", "EUR", fixed_fee="1"),
        ],
    )

    for capital in (Decimal("100"), Decimal("100000")):
        orders = [Order("BUY", capital * weight)
                  for weight in map(Decimal, ("0.2", "0.4", "0.4"))]
        scenario = evaluate_capital_scenario(
            "Broker demo", capital, orders,
            as_of="2026-11-04", simulation=True, database=db,
        )
        print(f"{capital} EUR | {scenario.total_fee} EUR | "
              f"{scenario.fee_pct_of_capital}% del capitale")
PY
```

I tre acquisti costano 3 EUR in entrambi gli scenari, pari al 3% di 100 EUR
e allo 0,003% di 100.000 EUR. Gli importi degli ordini sono proposte lorde.
`net_cash_flow` include il valore degli acquisti, il ricavato delle vendite
e le commissioni. Se si investe tutto il capitale lordo, le commissioni
richiedono liquidità aggiuntiva.

## Registrazione e calcolo

- Per registrare una tariffa verificata, passa a `add_plan_version` il nome
  del broker, il piano, le regole, `valid_from`, il riferimento al documento
  ufficiale in `source` e la data di verifica in `source_checked_on`. La
  verifica della fonte è a carico di chi inserisce i dati. Per una simulazione
  usa `simulation=True` sia in registrazione sia in lettura.
- Ogni versione contiene una regola per coppia tipo di transazione/valuta. `valid_from` è
  incluso e `valid_until` è escluso. Per sostituire una versione senza data
  di fine, passa il suo ID come `replaces_version_id`. Il database la chiude
  all'inizio della nuova versione nella stessa transazione.
- `calculate_transaction_cost(broker, order_value, order_type, ...)` usa
  per impostazione predefinita il piano `standard`, la valuta `EUR` e la
  data locale di esecuzione. Passa `as_of` per un calcolo storico
  riproducibile. Il risultato include commissione, flusso di cassa e
  versione tariffaria applicata. Una tariffa mancante genera
  `TariffNotFoundError`.
- La formula è quota fissa + controvalore × aliquota / 100, con minimo e
  massimo applicati alla somma quando presenti. Ad esempio
  `percentage_rate="0.5"` significa 0,5%. Gli importi usano `Decimal`
  senza arrotondamento all'unità minima di valuta. Nello scenario capitale,
  controvalore e commissioni devono condividere la stessa valuta. Il
  perimetro del calcolo è la commissione per ordine.

## Ordini singoli e PAC

| Tipo | Operazione |
| --- | --- |
| `BUY` | Acquisto singolo |
| `SELL` | Vendita singola |
| `PAC_INITIAL` | Prima esecuzione di un PAC |
| `PAC_RECURRING` | Esecuzione successiva di un PAC |
| `PAC_SELL` | Vendita di una posizione accumulata via PAC |

Indica il tipo in `Order(...)` o in `calculate_transaction_cost(...)`.
Il chiamante identifica la prima rata di ciascun PAC. Per le operazioni
gratuite configura una regola esplicita con importi a zero. Una regola
assente genera `TariffNotFoundError`, anche se esiste una regola per un
altro tipo di transazione. `PAC_SELL` rappresenta una vendita. La
cancellazione del PAC senza vendita delle quote è fuori dal calcolo.

Per provare il caso ipotetico con 1 EUR alla prima rata e zero alle
successive, sostituisci le regole del broker demo con queste:

```python
rules = [
    OrderCostRule("BUY", "EUR", fixed_fee="1"),
    OrderCostRule("SELL", "EUR", fixed_fee="1"),
    OrderCostRule("PAC_INITIAL", "EUR", fixed_fee="1"),
    OrderCostRule("PAC_RECURRING", "EUR", fixed_fee="0"),
    OrderCostRule("PAC_SELL", "EUR", fixed_fee="1"),
]
orders = [Order("PAC_INITIAL", 100), Order("PAC_RECURRING", 100), Order("PAC_SELL", 200)]
```
