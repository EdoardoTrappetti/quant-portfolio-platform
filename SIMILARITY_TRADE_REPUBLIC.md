# ETF simili e Trade Republic

## Cosa cambia

Il workflow operativo aggiunge `similarity_advice` e `trade_republic_planning` al JSON. Le scelte e i pesi dell'utente non vengono modificati. La selezione delle alternative richiede ancora verifica di dati, profilo, costi e broker: un fondo meno simile può cambiare completamente esposizione geografica o classe di attività.

La soglia iniziale del 60% di sovrapposizione è una regola di ricerca modificabile con `--threshold`, non un criterio universale di adeguatezza. Si usa la somma dei minimi dei pesi di ISIN sottostanti condivisi. Gli avvisi mostrano date e titoli comuni. Le alternative richiedono almeno il 90% di identificazione dei titoli per entrambi i fondi e fonti entro 45 giorni. Fonti assenti non significano sovrapposizione nulla. Quote classi diverse della stessa società non vengono unite senza identificatori di emittente.

## Output da terminale

```sh
cd "/Users/edoardotrappetti/Desktop/Edoardo/Progetto/github/quant-portfolio-platform"

# Paniere illustrativo EUNL/SXR8/VWCE: controllo somiglianza, NON allocazione proposta
.venv/bin/python -m src.portfolio.etf_similarity

# Pianificazione Trade Republic sull'ultima allocazione operativa riuscita
.venv/bin/python -m src.brokers.trade_republic_bridge

# Valutare invece la modalità PAC (commissione zero solo se lo strumento risulta idoneo)
.venv/bin/python -m src.brokers.trade_republic_bridge --order-mode pac \
  --output data/processed/similarity_tr/trade_republic_pac.json

# Nuova allocazione, inclusi i due controlli
.venv/bin/python -m src.operations.investment_workflow \
  --config config/investment_workflow_current.json --mode new \
  --capital 10000 --profile bilanciato
```

Entrambi i moduli accettano `--allocation PERCORSO_ALLOCATION_JSON`. La somiglianza di un portafoglio effettivo riguarda solo i pesi positivi: possono non esserci coppie problematiche anche se nel catalogo esistono fondi simili. Il paniere illustrativo serve a vedere gli avvisi.

```sh
.venv/bin/python -m json.tool data/processed/similarity_tr/similarity.json
.venv/bin/python -m json.tool data/processed/similarity_tr/trade_republic.json
.venv/bin/python -m unittest discover -s tests
```

## Trade Republic: copertura e limiti

Riutilizziamo le tariffe datate in `config/broker_terms.json`: ordini singoli BUY/SELL 1 EUR, acquisti PAC idonei 0 EUR e vendite a pagamento. Non viene aggiunto 1 EUR al primo acquisto effettuato davvero tramite PAC. Un acquisto manuale iniziale resta un ordine singolo distinto.

Le regole pubbliche aggiuntive sono in `config/trade_republic_execution.json`: investimento frazionario condizionato all'idoneità, minimo di acquisto 1 EUR, ordini di mercato, indicazioni di routing da corroborare con l'anteprima dell'app e PAC con esecuzione programmata. I passi quantitativi non vengono inventati. Le pagine pubbliche descrivono anche nuove opzioni di routing: per questo la rotta effettiva non è attribuita automaticamente al singolo conto.

Il bridge è una **pianificazione**: la tariffa ETF documentata non dimostra che l'ISIN sia disponibile nel conto. I valori del modello usano spread ipotetici, non bid/ask live. Gli ETC restano senza tariffa verificata nel perimetro documentato; non li trattiamo implicitamente come ETF. Il subtotale delle commissioni note non è un costo totale. PAC gratuito non significa esecuzione immediata al prezzo corrente.

Per verificare una proposta esplicita di ordini con evidenza di conto e quotazioni:

```sh
.venv/bin/python -m src.brokers.trade_republic_bridge \
  --execution-request PERCORSO_RICHIESTA_ORDINI_JSON
```

Il formato è quello di `execution_preflight`: account, quotes, capabilities e orders. Non è stato creato un file con quotazioni o disponibilità inventate. Le frazioni richiedono `fractional_eligible: true`, `order_kind: market`, `actual_venue: "LS Exchange"` e `order_preview_source` nelle evidenze della capacità. I controlli esistenti verificano saldo, quantità, incrementi, minimi, costi aggiuntivi, freschezza e vincoli. Il preflight di ordini espliciti rimane separato dalla certificazione di corrispondenza ai pesi del modello. Nessun ordine viene trasmesso.

Fonti: [tariffe](https://traderepublic.com/it-it?openModal=pricing-scheme), [frazioni](https://support.traderepublic.com/it-it/1420-Wie-kann-ich-mit-Fractional-Shares-handeln), [PAC](https://support.traderepublic.com/it-it/760-Stock-savings-plans-explained), [routing](https://support.traderepublic.com/it-it/39).

## Confronto storico ampliato

Il confronto è stato rieseguito su 22 strumenti con storico ammissibile, da novembre 2023 a ottobre 2026: 36 mesi, tre profili e dieci confronti per profilo. MIBA è ammissibile per l'allocazione corrente ma non per l'intera finestra storica richiesta. Gli input congelati, i confronti e i benchmark originali restano separati dai nuovi report.

```sh
.venv/bin/python -m src.portfolio.profile_walk_forward \
  --catalog config/investment_catalog.json \
  --market-provenance data/processed/catalog_extension/market_provenance.json \
  --vintages data/processed/expanded_macro/macro_selected_vintages.csv \
  --feature-manifest data/processed/expanded_macro/macro_feature_manifest.json \
  --start 2023-11-01 --end 2026-10-01 --capital 10000 \
  --scenario-fee 1 --scenario-spread-bps 10 \
  --output data/processed/similarity_tr/profile_backtest.json
```

Le quattro alternative principali sono rolling/expanding e independent/Markov. Il motore incorpora mensilmente le nuove osservazioni disponibili. Il confronto include controlli non condizionati e benchmark con gli stessi costi ipotetici. Restano unità continue, zero cash strategico, prezzi storici reali e **scenario**, non tariffe Trade Republic storiche certificate. Costi di mantenimento già nei rendimenti non vengono sottratti due volte. Le composizioni correnti non sono state inserite nel backtest: mancano snapshot di composizione storici con disponibilità verificata. Non si sostiene di aver valutato economicamente il nuovo avviso di somiglianza su un periodo intatto.

Per leggere le performance già calcolate:

```sh
.venv/bin/python - <<'PY'
import json
from pathlib import Path
r=json.loads(Path('data/processed/similarity_tr/profile_backtest.json').read_text())
for name,c in r['cases'].items():
    if c['status']=='ok':
        print(f"{name:48} rendimento {c['total_net_return']:+.2%} volatilita {c['annualized_volatility_daily']:.2%} costi {c['trading_cost']:.2f} EUR")
    else:
        print(name,c['status'],c.get('reason'))
PY
```

## Fonti ancora aperte

Il refresh ufficiale è stato ritentato. Restano il KID BIOT e le composizioni complete EUNA/WTAI/BIOT. Nel tentativo corrente sono comparsi anche componenti con segno non supportato nelle nuove risposte EUNK/36BZ: i dati vengono messi in revisione; gli snapshot precedenti possono essere usati solo se ancora entro i criteri temporali, mantenendo la loro vera data. Nessuna serie o tariffa sostitutiva viene inventata. Queste lacune impediscono di dichiarare chiuso il punto sulle fonti.
