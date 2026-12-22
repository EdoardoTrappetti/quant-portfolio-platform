# Step 4.11.1 · Acquisizione automatica dei KID

Installa le dipendenze con `python3 -m pip install -r requirements.txt`.
Dalla radice del progetto, aggiorna il database e genera il report:

```sh
python3 -m src.etf.etf_cost_collector > data/processed/etf/etf_kid_coverage.csv
```

Il collector legge gli ISIN da `etf_master`. Per iShares/BlackRock cerca
il prodotto per ISIN nell'indice ufficiale iShares Italia e segue il link
al KID PRIIPs italiano dalla pagina dell'emittente. Verifica nel PDF
l'ISIN, la data del documento e le voci annuali di costo. Conserva il
documento in `data/etf/kid/official/` e registra URL e data in SQLite.
La ricerca usa un solo indice per esecuzione e fino a quattro richieste
in parallelo. Gli altri emittenti vengono segnalati nel report.

Per aggiungere strumenti da `etf_universe.csv`, usa
`python3 src/etf/import_etfs.py`. Al termine dell'importazione, lo script
cerca i KID per gli ISIN appena importati che ancora non dispongono di un
KID completo. Per un'importazione offline usa `--skip-kids`.
Il collector si può avviare anche da solo con uno o più `--isin` per
riprovare o aggiornare solo gli strumenti desiderati.

I costi ricorrenti (`KID_ONGOING`) e i costi di transazione interni al
prodotto (`KID_TRANSACTION`) sono memorizzati separatamente. Le stime di
detenzione usano il costo ricorrente KID in vigore alla data richiesta,
con il TER da factsheet come riserva. I costi di transazione interni
rimangono disponibili per analisi. Le commissioni broker, lo spread
di mercato e il cambio vengono calcolati dai rispettivi moduli.

Una voce mancante o ambigua viene segnalata. Se manca il costo di
transazione, il report indica copertura parziale e salva solo il costo
ricorrente verificato. Documenti successivi ad `--as-of` vengono esclusi.
La ricerca consulta il KID attualmente pubblicato, quindi per analisi
storiche usa anche i documenti già acquisiti nel database.
Il comando restituisce 0 con copertura completa, 1 con copertura
incompleta e 2 per errori di configurazione o del database.

Il CSV manuale è disponibile per revisione e reimportazione offline:

```sh
python3 -m src.etf.etf_cost_collector --catalog data/etf/imports/etf_cost_sources.csv
python3 -m unittest discover -s tests -v
```
