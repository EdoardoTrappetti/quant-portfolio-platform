# Acquisizione e ammissibilità dell'universo ETF

La pipeline `src.data_collection.etf_universe_pipeline` legge `config/etf_candidates.json`, riusa il fetcher OpenBB V4 già presente e produce un dataset separato in `data/processed/expanded_etf`. Non modifica il database ETF, il confronto a quattro strumenti, la dashboard o i tariffari broker.

## Esecuzione

Dalla radice del progetto, per ricontrollare le cache già scaricate senza rete o OpenBB installato nell'ambiente principale:

```bash
.venv/bin/python -m src.data_collection.etf_universe_pipeline --offline
```

Il catalogo predefinito contiene sei candidati: EUNL, SXR8, IS3N, EUNA, XGLE e D5BG. Il simbolo provider di D5BG è `D5BG.DE`, coerente con il ticker attuale della borsa. Il vecchio codice Reuters `XBLC.DE` della scheda emittente non è accettato da Yahoo: non viene usato come fallback. DWS e Deutsche Börse documentano identità, accumulazione e listing dei nuovi candidati. Non vengono inseriti costi o tariffe non verificati.

Per scaricare le cache mancanti, preparare una volta un ambiente separato compatibile con i requisiti OpenBB V4 (Python 3.13 già usato nel progetto):

```bash
python3.13 -m venv .venv-openbb
.venv-openbb/bin/python -m pip install -r requirements-openbb.txt
```

Poi:

```bash
.venv-openbb/bin/python -m src.data_collection.etf_universe_pipeline \
  --catalog config/etf_candidates.json \
  --download-start 2010-01-01 --download-end 2026-11-05 \
  --selection-cutoff 2023-11-01 --evaluation-end 2026-11-01 \
  --min-training-months 36 \
  --output-dir data/processed/expanded_etf
```

`--download-end` è esclusivo: eventuali righe del provider oltre il limite vengono ignorate nei controlli/esportazioni. `--evaluation-end` è la frontiera finale di valorizzazione: novembre 2026 completa il periodo di investimento ottobre 2026. Non significa investire durante novembre. Il buffer fino al 5 novembre consente di osservare la prima sessione utile. I periodi non vengono cambiati per accomodare uno strumento nuovo.

L'uscita è **0** se il dataset è pronto, **2** se bloccato o se la configurazione è invalida. Un errore del provider viene riportato per lo strumento e gli altri candidati sono comunque controllati; il dataset resta bloccato finché l'acquisizione dei candidati compatibili non è completa.

## Leggere l'output

```bash
.venv/bin/python - <<'PY'
import json
from pathlib import Path
r = json.loads(Path('data/processed/expanded_etf/admissibility_report.json').read_text())
print('Dataset pronto:', r['ready_for_research'])
for item in r['assets']:
    print(item['ticker'], item['selection_status'],
          'mesi training:', item.get('training', {}).get('usable_training_months', 0),
          'verifica periodo test:', item['evaluation_status'],
          'motivi:', ', '.join(item['selection_reasons']) or 'nessuno')
    for issue in item.get('evaluation', {}).get('issues', []):
        print('  Problema test:', issue)
print('Problemi campione comune:', r['joint_errors'])
PY
```

File prodotti:

- `admissibility_report.json`: controlli dettagliati per ETF e campione comune.
- `admissibility_summary.csv`: riepilogo leggibile.
- `selected_universe.json`: coorte deterministica, criteri, hash del catalogo e hash dei soli prezzi precedenti al cutoff.
- `market_provenance.json`: sorgenti/hash/cache dei soli dati utilizzabili; se bloccato `sources=[]`.
- `etf_monthly_vintages.csv`: rendimenti sulle frontiere comuni, disponibile il giorno successivo alla chiusura finale. Se bloccato contiene soltanto l'intestazione, senza risultati obsoleti del precedente run.

## Controlli

1. Schema del catalogo, checksum ISIN, duplicazione di ISIN e simboli provider, valute e fonte HTTPS con data di revisione.
2. Mapping ticker/exchange/provider dichiarato: nessuna deduzione dal solo nome. La verifica della fonte ufficiale resta una revisione documentata del catalogo, non una certificazione automatica da parte di Yahoo.
3. Ammissibilità del percorso attuale: accumulazione, stessa valuta di negoziazione del conto. ETF a distribuzione o in valuta diversa esclusi con motivo; nessuna distribuzione persa o conversione FX gratuita.
4. Corrispondenza tra richiesta e metadati della cache, data di acquisizione e hash del file.
5. Date duplicate, valori mancanti, non finiti o non positivi; presenza esplicita dei campi corporate action.
6. Distribuzioni o split osservati: percorso bloccato perché richiedono un ledger dedicato. Non vengono corretti silenziosamente.
7. Buchi superiori a cinque giorni feriali, frontiere mensili entro sette giorni di calendario, freschezza dei dati precedenti al cutoff.
8. Variazioni giornaliere assolute oltre il 25%, prezzi identici per oltre venti osservazioni e varianza nulla. Un movimento elevato è un segnale da verificare, non la prova che il prezzo sia errato; i dati originali restano intatti.
9. Almeno 36 rendimenti mensili di training effettivamente disponibili prima del cutoff (`available_on < cutoff`). Soglie configurabili da CLI.
10. Copertura dell'intero periodo richiesto, intersezione delle sessioni e numero di mesi comuni di training. Nessuna riduzione automatica del periodo, imputazione o riempimento con dati futuri.

La regola sui giorni feriali è un controllo preliminare, non un calendario certificato della borsa: festività o sospensioni possono richiedere revisione. Le soglie non sono calibrate sulle performance degli ETF.

## Separazione tra selezione e qualità fuori campione

`selection_status` usa esclusivamente prezzi prima del cutoff e metadati dichiarati nel catalogo. `evaluation_status` controlla il periodo successivo. Un buco o un prezzo invalido nel test blocca l'esportazione della coorte selezionata: non fa sparire retroattivamente l'ETF per ottenere un backtest migliore. Anche un campione comune insufficiente blocca l'intero dataset senza cambiare arbitrariamente i candidati.

Il catalogo è costruito oggi e i prezzi sono lo storico corrente del provider: questa separazione NON rende l'universo point-in-time o privo di survivorship bias. Le ammissioni non vanno scelte in base alle performance già osservate.

## Cache, aggiornamenti e riproducibilità

Senza `--refresh` si riusano le cache originali già disponibili. Con `--refresh` gli snapshot vengono salvati con un hash nel nome, preservando i file precedenti. Il report registra il percorso effettivamente usato. Per ripetere un esperimento usare il suo manifest e le cache esatte; la riesecuzione standard non seleziona implicitamente lo snapshot aggiornato. `--offline` e `--refresh` sono incompatibili.

Non vengono eseguite operazioni né creati spread, costi di transazione o TER fittizi. I costi correnti sono già incorporati nei prezzi. KID, macro FRED/ALFRED e tariffe rimangono nelle rispettive pipeline.

## Passaggio successivo

Il dataset esportato mantiene il formato del motore walk-forward, ma non viene collegato automaticamente al frontend o al vecchio confronto. La ricerca esaustiva su griglia dell'allocatore cresce rapidamente con il numero di strumenti: sei ETF al passo 5% possono superare il limite. La readiness dei dati non certifica la scalabilità dell'ottimizzatore; prima del confronto economico ampliato va fissata una ricerca adatta e dichiarata.

Test:

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_etf_universe_pipeline.py' -v
.venv/bin/python -m unittest discover -s tests
```
