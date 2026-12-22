# Verifica generalista delle serie macro

Dalla radice del progetto, usando il Python del progetto:

```sh
.venv/bin/python -m src.data_collection.macro_series_audit \
  --as-of 2026-10-31 --snapshot 2022-10-31 --snapshot 2022-11-30 \
  --output data/processed/real_inputs/macro_series_audit.json
```

Senza una lista di serie il comando verifica i codici FRED del collector
macro, le quattro versioni STLFSI, il WTI mensile, WUI e WUPI. Per aggiungere
o selezionare qualsiasi altra serie usa una o più opzioni `--series CODICE`.
Le credenziali sono lette dal file .env o dall'ambiente.

La data `--as-of` fissa il limite dell'archivio da verificare. Il comando
scarica e conserva metadati ufficiali e catalogo delle versioni, confronta
il primo snapshot con quello alla data richiesta e gli snapshot aggiuntivi
scelti. Il catalogo include sia revisioni sia nuove pubblicazioni:
il numero di versioni non è il numero di revisioni di ciascuna osservazione.
Le revisioni riportate sono quelle rilevate nei campioni confrontati.
La cronologia completa di ogni singolo valore richiederebbe tutti gli snapshot.

## Confronto di versioni e file locali

```sh
.venv/bin/python -m src.data_collection.macro_series_audit \
  --series STLFSI --series STLFSI2 --series STLFSI3 --series STLFSI4 \
  --compare STLFSI,STLFSI2,STLFSI3,STLFSI4 \
  --as-of 2026-10-31 --snapshot 2020-03-31 --snapshot 2022-11-30 \
  --local-csv STLFSI4 "/percorso/STLFSI4.csv" \
  --output data/processed/real_inputs/stress_series_audit.json
```

I gruppi `--compare` sono espliciti e ripetibili. Il report verifica
frequenza, unità e aggiustamento stagionale e confronta date comuni,
correlazione, scarto medio, RMSE e massimo scarto. Le statistiche sono
descrittive e calcolate agli snapshot indicati. Non sono parametri di
standardizzazione da applicare al backtest. L'unione fra versioni resta
una scelta metodologica da verificare nelle note ufficiali, conservate
nel JSON. Il comando non modifica le feature del modello o i CSV originali.

Un file locale con data e valore può essere confrontato con una serie
ufficiale. Questo confronto non ricostruisce la disponibilità storica.
Per fonti indipendenti non presenti su FRED, inclusi GPR o altri futuri
dataset CSV, XLS e XLSX, puoi verificarne la copertura e conservarne
l'identità senza assumere un codice FRED equivalente:

```sh
.venv/bin/python -m src.data_collection.macro_series_audit \
  --local-only GPR "/percorso/data_gpr_export.xls" \
  --output data/processed/real_inputs/gpr_file_audit.json
```

`--local-only` non richiede una chiave API se non si indicano anche serie
FRED o confronti ufficiali. Usa una colonna data chiamata
observation_date, date, DATE o month e il nome della colonna numerica
desiderata. Il report conserva l'hash del file, il periodo delle
osservazioni e la distanza mediana fra date. La frequenza ufficiale
e le date di pubblicazione vanno documentate dalla fonte.
Lo stato `release_history_unverified` richiede questa integrazione.

Il programma genera il report anche se alcune serie falliscono, indicando
quali non sono state verificate. Codice uscita 1 per errori parziali, 2 per
parametri o file di configurazione non validi. Una serie senza archivio
è esplicitamente segnalata, senza sostituzioni con dati correnti.
Le risposte originali sono in data/raw/macro_audit e non contengono
la chiave API. A parità di cutoff, parametri e cache, il risultato
è riproducibile.

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_macro_series_audit.py' -v
```
