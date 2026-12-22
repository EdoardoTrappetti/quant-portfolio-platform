# Step 4.15.1 · Regime Engine

Aggiornamento: finestre rolling/expanding, validazione predittiva con regimi
persistenti, gestione dei regimi rari, K=1..5 e Markov opzionale.
Vedi [REGIME_WINDOWS.md](REGIME_WINDOWS.md) per metodo, assunzioni e comandi.

Dalla radice del progetto, con l'ambiente virtuale attivo:

```sh
python3 -m src.models.adaptive_regime_engine \
  --demo --start 2025-10 --end 2025-12 --components 2 \
  --output macro_regime_demo.json
```

La demo è sintetica. Per usare una fonte storica, inserisci una riga
per ogni versione di una feature mensile, con la data in cui il valore
era effettivamente utilizzabile.

```csv
observation_month,feature,available_on,value
2025-01,growth,2025-02-14,1.25
2025-01,growth,2025-03-14,1.31
```

```sh
python3 -m src.models.adaptive_regime_engine \
  --vintages macro_vintages.csv --feature growth --feature inflation --feature stress \
  --start 2025-10 --end 2025-12 --output macro_regimes.json
```

Il CSV esistente `macro_features_complete.csv` contiene valori finali
senza date effettive di diffusione o versioni storiche. L'input vintage
va preparato dalle fonti. Per una feature derivata, la data deve
riflettere la disponibilità di tutti gli input. Per serie con frequenza
diversa, l'eventuale allineamento mensile va costruito rispettando
le date originali di rilascio. Il motore non inventa pubblicazioni,
non completa mesi mancanti e non verifica l'autenticità delle date
dichiarate nel CSV.

## Ricalibrazione e selezione

- All'inizio di ogni mese usa solo informazioni disponibili nei giorni
  precedenti. Seleziona l'ultimo mese di osservazione completo per tutte
  le feature richieste. Il report distingue il mese della decisione
  dal mese macro effettivamente utilizzato.
- Confronta feature standardizzate (`RAW`) e PCA, con K-Means da 1 a 5
  cluster e LDA (classificatore gaussiano regolarizzato per classi rare) per stimare le probabilità di appartenenza. Tutta la
  trasformazione è stimata solo sul blocco di addestramento.
- La selezione usa un blocco cronologico antecedente al segnale.
  La stima usa le versioni disponibili prima dell'inizio della
  validazione. I vettori di validazione sono quelli disponibili
  quando ciascun mese è completo per la prima volta. Il punteggio
  predittivo usa una miscela gaussiana regolarizzata nello stesso spazio
  standardizzato per tutti i candidati e ammette un solo regime in validazione.
  La silhouette precedente rimane disponibile con `--selection silhouette`.
  Le probabilità LDA rappresentano appartenenza ai cluster e
  il punteggio non misura rendimento di portafoglio.
- Il candidato selezionato viene ristimato sulla storia nota al
  momento della ricalibrazione. L'ultimo vettore macro viene lasciato
  fuori dalla stima e classificato a parte. Il JSON include anche
  le probabilità storiche di addestramento della stessa calibrazione
  per lo Step 4.15.2. Sono classificazioni retrospettive di quel
  modello. Gli indici dei regimi sono locali a `regime_scope` e
  non vanno concatenati come se identificassero lo stesso cluster.
- Se mancano mesi completi o nessun candidato supera la validazione,
  la ricalibrazione è `unavailable` con il motivo. Il comando genera
  il JSON e restituisce codice 1 se almeno un mese è indisponibile.

```sh
python3 -m unittest discover -s tests -p 'test_adaptive_regime_engine.py' -v
```

Il campo `historical_signals` rilegge gli input disponibili prima di
ciascuna decisione storica e li classifica con il modello selezionato
alla calibrazione corrente. Serve a stimare i rendimenti per regime
nello stesso spazio di classificazione. Vedi `REGIME_ESTIMATES.md`.
