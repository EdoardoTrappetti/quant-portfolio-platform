# Dataset macro ampliato e PCA

Aggiornamento del motore: sono disponibili finestre rolling/expanding,
validazione predittiva, regimi rari e Markov opzionale. Vedi
[REGIME_WINDOWS.md](../models/REGIME_WINDOWS.md). Il confronto aggiornato è
`data/processed/expanded_macro/window_comparison.json` (33/36 mesi utilizzabili);
l’esito 5/36 riportato in fondo descrive il criterio di selezione precedente.

`macro_dataset_pipeline.py` usa il catalogo configurabile
`config/macro_candidates.json`: 27 candidate tra energia, inflazione, attività,
lavoro, consumi, immobiliare, credito, tassi e cambio. Per le condizioni
finanziarie propone VIX, BAA10Y, spread high yield, NFCI e ANFCI. Sono misure
complementari, non sostituzioni metodologicamente equivalenti di STLFSI4.
STLFSI4 è esclusa esplicitamente dal nuovo catalogo. I vecchi file rimangono.
Il catalogo è prevalentemente statunitense: la pertinenza per il portafoglio
va verificata successivamente, specialmente con ETF globali/europei.

## Esecuzione dalla radice del repository

```sh
.venv/bin/python -m src.data_collection.macro_dataset_pipeline \
  --first-snapshot 2010-12 --start 2023-11 --end 2026-10 \
  --returns data/processed/real_inputs/etf_monthly_vintages.csv \
  --components 6
```

Serve `FRED_API_KEY` nel `.env` del progetto. Le risposte si conservano in
`data/raw/macro_expansion`, senza chiave. Si possono riprendere i download. Le esclusioni ufficiali per
assenza di archivio sono anch’esse conservate per una ripetizione offline;
per richiedere nuovamente quella verifica si elimina la relativa voce in
`data/raw/macro_expansion/rejections`. Errori di autenticazione o connessione
non vengono memorizzati come esclusioni.
Per ampliare il catalogo basta aggiungere una voce con `feature`, `series_id`,
`aggregation` (`mean`, `last`, `carry`), `transform` (`level`, `mom`, `yoy`,
`delta`) e, per `carry`, `max_carry_months`. Non serve modificare Python.
Le variazioni percentuali richiedono entrambi i livelli positivi e lo stesso
snapshot; `delta` è la variazione assoluta per serie che possono attraversare zero.

## Controlli e selezione

- Riusa `macro_series_audit`: metadati storici, prima versione archiviata,
  campioni storici, valori mancanti e revisioni. Una versione precedente
  alla finestra delle osservazioni viene segnalata senza inviare una richiesta
  con date incompatibili. Una prima versione tardiva
  non autorizza l'uso delle osservazioni ricostruite prima della sua data.
- Scarica gli intervalli real-time ALFRED (`output_type=1`), incluse revisioni
  e ritiri; ricostruisce tutti gli snapshot mensili. Le richieste oltre il limite
  FRED di versioni vengono suddivise automaticamente in intervalli disgiunti. Li confronta con tre
  richieste indipendenti di snapshot: primo mese utilizzabile, prima del test,
  fine del test. Non è una prova di identità raw su ogni singolo mese.
- Controlla date, valori finiti, duplicati, sovrapposizioni degli intervalli,
  copertura e disponibilità. I ritiri che il formato CSV non può rappresentare
  provocano un errore esplicito; non si conservano silenziosamente vecchi valori.
- Esclude variabili costanti, troppo vecchie o con più del 5% di mesi mancanti
  nella finestra; richiede almeno 36 mesi di training prima delle pubblicazioni
  della validazione, 12 mesi di validazione, un segnale separato e copertura
  delle 24 decisioni storiche precedenti. Nessuna interpolazione retrospettiva.
- La lista è congelata usando solo informazioni strettamente precedenti al
  primo mese di valutazione. La copertura congiunta è verificata aggiungendo
  le candidate nell'ordine del catalogo. Non si seleziona sui rendimenti futuri.
  I controlli sui mesi successivi sono diagnostici: non riscrivono la lista.
  Il catalogo proposto oggi resta una scelta di ricerca attuale, non la prova
  di un universo che fosse stato scelto allora.
- Disponibilità conservativa alla fine del mese dello snapshot; il giorno
  della prima pubblicazione non è inventato. Carry trimestrale limitato.

Output in `data/processed/expanded_macro`:

- `macro_expansion_audit.json`: controlli, provenienza ed errori per candidata.
- `macro_feature_manifest.json`: variabili ammesse/escluse e motivazioni.
- `macro_candidates_vintages.csv`: tutte le candidate acquisite con successo.
- `macro_selected_vintages.csv`: universo ammesso, formato già usato dal 4.16.
- `macro_pca_panels.json`: coordinate, loadings, media e scala per ogni decisione;
  le basi cambiano mensilmente e le coordinate di basi diverse non vanno unite
  come se appartenessero a una PCA globale.
- `macro_pca_readiness.json`: calibrazione mensile PCA e, con `--returns`,
  stime ETF condizionate; conta i mesi utilizzabili e quelli non disponibili.

Codice di uscita 0 se tutti i mesi sono utilizzabili, 1 se il dataset viene
salvato ma restano mesi non disponibili, 2 per errore di configurazione/esecuzione.
Gli errori di una candidata vengono registrati e le altre proseguono.

## PCA e collegamento ai motori

StandardScaler e PCA sono ricalibrati dentro ogni finestra di training.
La selezione cronologica dei modelli usa trasformazioni stimate prima della
validazione. Il refit finale usa soltanto dati precedenti alla decisione;
il mese del segnale è separato. Il numero massimo di componenti è fissato
prima del test; non viene scelto sul risultato economico del test.
Il report mostra componenti e varianza spiegata a ogni calibrazione.
Nessuna PCA globale sull'intero periodo di valutazione.

Per produrre anche il report standard 4.15.1:

```sh
.venv/bin/python -m src.models.adaptive_regime_engine \
  --vintages data/processed/expanded_macro/macro_selected_vintages.csv \
  --feature-manifest data/processed/expanded_macro/macro_feature_manifest.json \
  --space PCA --components 6 --start 2023-11 --end 2026-10 \
  --output data/processed/expanded_macro/macro_regimes_pca.json
```

Anche `src.portfolio.adaptive_walk_forward` accetta `--feature-manifest`,
`--space PCA` e `--components 6`. La selezione successiva alla data di avvio
viene rifiutata. Restano necessari prezzi di esecuzione coerenti e tariffe
broker documentate. Le opzioni precedenti senza manifest restano compatibili.

Questo passaggio verifica dati e stime, non misura ancora performance economiche.
Un modello può restare indisponibile anche con dati completi se nessun candidato
supera i criteri di selezione: il codice lo segnala, senza inventare probabilità,
allentare automaticamente i vincoli o scartare variabili guardando il futuro.

```sh
.venv/bin/python -m unittest discover -s tests -v
```

## Esito dell'acquisizione verificata (2023-11 / 2026-10)

26 candidate su 27 hanno superato l'acquisizione, le verifiche raw e lo screening
individuale/congiunto iniziale. `BAMLH0A0HYM2` non risulta disponibile in ALFRED:
la candidata rimane esclusa, con l'errore ufficiale nel report.
Le 26 variabili vengono ridotte a 6 componenti in tutte le 36 finestre
mensili; le coordinate e la base di ogni finestra sono esportate anche quando
la successiva selezione del regime viene rifiutata.
Con il criterio preesistente di validazione dei regimi e questi parametri,
soltanto 5 mesi su 36 producono sia modello sia stime condizionate utilizzabili.
Negli altri mesi prevale il rifiuto dei candidati per assenza di separazione
tra regimi nella validazione o per regimi con meno di tre osservazioni;
in due mesi è presente anche un problema di freschezza del dato congiunto.
Questo risultato non giustifica l'eliminazione retrospettiva di variabili sane.
Non sono stati modificati i criteri per ottenere copertura completa e non è
stato eseguito un backtest economico incompleto spacciandolo per 36 mesi.
Prima della valutazione economica occorre definire e verificare una politica
di selezione/continuità del modello quando la validazione osserva un solo regime.
