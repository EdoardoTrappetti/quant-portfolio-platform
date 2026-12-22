# Osservatorio delle probabilità dei regimi

Prima interfaccia Streamlit riutilizzabile per il progetto. Visualizza le
probabilità già calcolate dal motore; non ristima modelli né genera allocazioni.
Usa Streamlit, Vega-Altair e Matplotlib già presenti nell'ambiente del repository.
L'attuale `app.py` rimane invariato.

## Avvio

Dalla radice di `quant-portfolio-platform`:

```sh
.venv/bin/python -m streamlit run src/dashboard/regime_app.py \
  --server.address 127.0.0.1 --theme.base light
```

Aprire l'indirizzo locale indicato nel terminale (normalmente
`http://127.0.0.1:8501`). Per fermare il server: Ctrl+C.
Il report predefinito è `data/processed/expanded_macro/window_comparison.json`.
Per un report diverso:

```sh
REGIME_REPORT=/percorso/al/report.json \
.venv/bin/python -m streamlit run src/dashboard/regime_app.py \
  --server.address 127.0.0.1 --theme.base light
```

Se il report deve essere rigenerato, il comando sui dati reali già scaricati è:

```sh
.venv/bin/python -m src.models.regime_window_comparison \
  --vintages data/processed/expanded_macro/macro_selected_vintages.csv \
  --feature-manifest data/processed/expanded_macro/macro_feature_manifest.json \
  --returns data/processed/real_inputs/etf_monthly_vintages.csv \
  --start 2023-11 --end 2026-10 \
  --window rolling --window expanding \
  --regime-dynamics independent --regime-dynamics markov \
  --output data/processed/expanded_macro/window_comparison.json
```

Il codice di uscita 1 di quest'ultimo comando indica mesi non disponibili;
il report viene comunque salvato. I grafici lasciano quei mesi vuoti.

## Cosa mostra

- Apertura sul **primo mese di valutazione del report**: novembre 2023 per gli
  input reali attuali, con informazioni strettamente precedenti al 1° novembre
  e segnale macro di settembre 2023. Non viene usato come primo OOS uno dei
  mesi retrospettivi del training o della validazione interna.
- Selettori di finestra mobile/espansiva e del mese; ritorno al primo mese.
- Probabilità alla stessa decisione: classico e Markov filtrato, in barre
  affiancate e tabella con precisione sufficiente a conservare le probabilità
  piccole. Il dato originale non viene normalizzato o arrotondato nel download.
- Previsione Markov **per il mese successivo**, su un grafico distinto. Nel
  primo mese attuale: decisione novembre 2023, previsione dicembre 2023.
  Non si mette una classificazione di novembre a confronto con una previsione
  di dicembre come se misurassero lo stesso orizzonte. Il classico non produce
  una previsione autonoma delle transizioni: quel valore non viene inventato.
- Matrice delle transizioni con righe sommate a uno e tooltip dei valori esatti.
- Probabilità del regime prevalente a ogni decisione, con interruzioni e fasce
  grigie per i mesi mancanti. Le linee hanno anche tratti e simboli differenti.
- Dettagli su cutoff, segnale, training effettivo, PCA e impronta del report;
  download CSV delle probabilità della decisione e della previsione separata.

Gli indici dei regimi sono **locali a ogni refit**. Non vengono disegnate linee
chiamate "Regime 1" attraverso ricalibrazioni come se rappresentassero uno
stesso stato economico. Il grafico temporale usa il massimo della distribuzione,
invariante alla permutazione degli stati; non è un indice di accuratezza e
può risentire del numero di stati del modello. Nessun regime viene chiamato
"crisi", "espansione" o simili senza una caratterizzazione economica verificata.

Prima di affiancare gli stati classico/Markov della stessa finestra e dello
stesso mese vengono confrontati modello, training, input del segnale e
impronte delle probabilità di training indipendenti. In caso di disallineamento
l'interfaccia mostra distribuzioni separate e non crea corrispondenze arbitrarie.

Sono controllati somme, intervalli e finitezza delle probabilità, dimensioni,
date di disponibilità, esclusione del segnale dal training e identità della
previsione con `p_filtrata @ P`. Un mese senza stime ETF può comunque mostrare
probabilità macro valide: i due stati di disponibilità rimangono separati.

## Immagini esportabili

```sh
.venv/bin/python -m src.dashboard.export_regime_charts
```

Genera PNG e SVG in `data/processed/regime_charts`, con entrambe le finestre,
probabilità del primo mese OOS e previsione Markov successiva. Il titolo riporta
il mese effettivo e la fonte è identificata dall'impronta del report.
Per scegliere un altro mese:

```sh
.venv/bin/python -m src.dashboard.export_regime_charts --month 2024-03
```

Sono immagini statiche per consultazione e condivisione; la dashboard permette
l'esplorazione interattiva, i tooltip e i download. Nessuna delle due viste
presenta le probabilità come percentuali del capitale investito.

## Struttura per il futuro frontend

- `regime_data.py`: lettura, controlli e dati compatti per mese/finestra.
- `regime_charts.py`: componenti grafici indipendenti dal layout Streamlit.
- `regime_app.py`: interazioni e impaginazione.
- `export_regime_charts.py`: esportazione scientifica statica.

L'interfaccia è una base del frontend sui regimi. Il collegamento visivo ad
allocazioni effettive, ordini, costi e performance resta una fase successiva;
non viene mostrato un portafoglio consigliato senza averne i risultati reali.
Le probabilità sono ricostruzioni storiche point-in-time del modello e non
previsioni live archiviate o probabilità già calibrate empiricamente.

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_regime_dashboard.py' -v
```

## Statistiche avanzate e limite per ETF

La pagina `performance_app.py` è un approfondimento facoltativo denominato
**Statistiche avanzate**. Il limite di concentrazione del report (65% nel caso
predefinito) può essere rimosso con il pulsante con icona a lucchetto aperto.
Questo avvia un ricalcolo effettivo con `max_weight=1`, mantenendo invariati
campione, capitale, gamma, costi e universo. Il report originale non viene
sovrascritto: il nuovo scenario è separato. Il lucchetto permette di ripristinare
la versione iniziale. Long only e investimento completo rimangono attivi.
Prima del confronto vengono verificate le impronte delle fonti macro e prezzi.
Se le fonti sono cambiate, la pagina non presenta risultati su dati diversi
come se differissero soltanto per il limite.

L'obiettivo dell'attuale backtest è mean-variance al netto dei costi simulati.
Lo Sharpe è riportato come statistica; l'ottimizzazione Maximum_Sharpe esiste
nel modulo 4.9, ma non è l'obiettivo di questo backtest.

## Percorso principale previsto per il frontend finale

Due ingressi convergono su uno stesso universo ETF verificato:

1. **Ho già degli ETF**: caricamento di uno o più PDF KID, identificazione
   dell'ISIN, verifica documento/classe/fonte/data, acquisizione dei costi e
   collegamento a listing e storico prezzi. Il KID da solo non fornisce lo
   storico necessario a stimare rendimenti, covarianze e regimi.
2. **So dove vorrei investire**: richiesta come “Azioni America”, interpretazione
   dell'esposizione da mostrare all'utente, ricerca nel catalogo del progetto e
   selezione di candidati compatibili con capitale, broker, orizzonte e profilo.
   I confronti devono usare costi documentati, disponibilità sul broker,
   copertura dello storico e caratteristiche dell'esposizione. Se il catalogo
   non contiene un candidato adeguato, occorre acquisirlo e validarlo.

Il profilo guida soprattutto il rischio del portafoglio e il mix delle
esposizioni: un ETF azionario non diventa prudente solo perché ha costi bassi.
Il passo comune successivo produce pesi, costi attesi e motivazione della scelta,
con impostazioni avanzate separate e la pagina Statistiche avanzate facoltativa.

Questi due percorsi di ingresso sono requisiti del frontend finale, non una
funzionalità di selezione automatica già completata. Il prototipo attuale
visualizza i risultati reali dei due ETF del test e i relativi scenari.
