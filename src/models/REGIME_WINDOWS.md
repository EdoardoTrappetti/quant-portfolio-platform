# Finestre, selezione dei regimi e Markov opzionale

Il motore ricalibra ogni mese standardizzazione, PCA, K-Means e classificatore,
con disponibilità strettamente antecedente al primo giorno del mese. Il mese
macro del segnale è separato dal training. Il portafoglio viene eseguito nella
prima sessione di mercato prevista, con i controlli di budget, commissioni,
quote e investimento già presenti. Un segnale troppo vecchio non viene
reso valido cambiando automaticamente la soglia.

## Finestre

- `--window rolling --training-months 120`: al massimo i 120 mesi di calendario
  precedenti al mese macro del segnale; le lacune non vengono compensate
  recuperando mesi più vecchi. È l'orizzonte dello storico macro, non una
  promessa di 120 decisioni o 120 rendimenti ETF utilizzabili.
- `--window expanding`: tutti i mesi di osservazione utilizzabili dall'inizio
  dell'input; `training-months` non limita la stima del regime.
- `--sample-start YYYY-MM`: limita esplicitamente l'inizio dello storico
  per entrambi i casi. In assenza dell'opzione l'inizio è quello dell'input.

Le stime ETF usano i segnali storici nello spazio del modello corrente e i
rendimenti completati/disponibili prima della decisione. La finestra mobile
limita lo storico macro di fitting; il replay dei segnali ETF parte dall'inizio
dello storico scelto e può includere decisioni successive relative a input
pubblicati in ritardo. Nel caso espansivo anche questo campione cresce.

## Numero di regimi e validazione

Il default confronta K=1,2,3,4,5, modificabile con `--clusters`. K=1 è il caso
in cui non emerge una divisione utile in più regimi. Non è liquidità: le stime
ETF continuano a passare all'ottimizzatore long only con i vincoli richiesti.

La selezione `--selection predictive` usa la log-densità media dei dati macro
su un blocco cronologico di validazione (12 mesi di default). Tutti i candidati
vengono confrontati nello stesso spazio delle feature originali standardizzate,
con una miscela gaussiana diagonale regolarizzata basata sui cluster di training.
Non si confrontano direttamente densità PCA di dimensioni diverse. Il modello
con punteggio maggiore è selezionato; a parità si preferiscono meno regimi.
La selezione non richiede cambi di regime nella validazione e non usa i
rendimenti esterni del portafoglio per scegliere K.

Le trasformazioni e le densità di selezione sono stimate solo sui dati noti
prima delle prime pubblicazioni della validazione. Il refit finale può usare
le revisioni già note al cutoff corrente. Il mese del segnale resta escluso.
Le classi con una o due osservazioni usano un classificatore gaussiano con
momenti avvicinati a quelli globali (massa di shrinkage 12), varianze positive
e prior di classe regolarizzati. Per le altre classi resta LDA con shrinkage.
Anche i momenti ETF dei regimi rari continuano a essere avvicinati ai momenti
non condizionati: massa/effective sample size e peso condizionato sono nel JSON.

`--selection silhouette` conserva il confronto storico più restrittivo:
richiede separazione nella validazione e almeno tre osservazioni per classe.
Non è il default. Il nuovo criterio serve a risolvere il problema statistico
osservato, non costituisce una conferma indipendente della strategia dopo aver
ispezionato il periodo 2023-2026. La valutazione economica futura va mantenuta
separata. Una selezione basata sui rendimenti netti richiederebbe un ulteriore
walk-forward interno con esecuzioni e costi, non è implementata qui.

## Markov opzionale

`--regime-dynamics independent` è la base. `--regime-dynamics markov` attiva
un filtro di Markov sui **regimi informativi al momento delle decisioni**.
Non è un HMM stimato congiuntamente sui dati macro.

- I conteggi delle transizioni sono somme di prodotti esterni tra probabilità
  grezze di decisioni mensili consecutive; i buchi temporali non diventano
  transizioni di un solo mese. I segnali storici oltre la soglia di freschezza
  sono esclusi anche dal replay e dalla stima dei momenti ETF. È un'approssimazione delle transizioni soft.
- Ogni riga della matrice viene regolarizzata verso il prior delle classi,
  con massa di prior 5 di default (`--markov-prior-mass`). Anche uno stato raro
  conserva una distribuzione di uscita definita.
- Il prior per la decisione corrente è la probabilità filtrata precedente
  moltiplicata per la matrice. L'evidenza del classificatore corrente viene
  corretta per il suo prior e combinata con quel prior di transizione:
  `p_current ∝ (q_current / class_prior) * (p_previous @ P)`.
- Il portafoglio usa `filtered_probabilities` della decisione corrente.
  `next_decision_forecast = p_current @ P` è soltanto la previsione del mese
  seguente e non viene confusa con il mese di rendimento da allocare ora.
- Nel replay storico, una transizione aggiorna i conteggi dopo la decisione
  corrispondente; non modifica le probabilità filtrate dei mesi precedenti.
  I classificatori di quel replay sono comunque quelli del refit corrente:
  sono etichette retrospettive interne all'addestramento, non previsioni live
  archiviate all'epoca.
- Gli stati e le matrici sono locali a `regime_scope`: se K cambia, non si
  collegano gli indici dei vecchi stati con quelli nuovi. Ogni refit ricostruisce
  la propria storia e la propria matrice.

L'ipotesi è di primo ordine e con matrice costante dentro ogni calibrazione,
ristimata mensilmente. La persistenza è geometrica a matrice fissata. Queste
sono scelte strutturali esplicite, non parametri che il modello possa inventare.
K e le probabilità sono stimati dai dati entro le famiglie candidate; ordine,
famiglia, finestra e prior possono diventare ulteriori candidati in una futura
validazione interna. Non sono selezionati automaticamente sul risultato esterno.
Le probabilità prodotte non hanno ancora una verifica di calibrazione empirica.

## Confronto sui dati reali già scaricati

Dalla radice del repository:

```sh
.venv/bin/python -m src.models.regime_window_comparison \
  --vintages data/processed/expanded_macro/macro_selected_vintages.csv \
  --feature-manifest data/processed/expanded_macro/macro_feature_manifest.json \
  --returns data/processed/real_inputs/etf_monthly_vintages.csv \
  --start 2023-11 --end 2026-10 \
  --regime-dynamics independent --regime-dynamics markov \
  --output data/processed/expanded_macro/window_comparison.json
```

Confronta entrambe le finestre e le due dinamiche, seleziona K ogni mese ed
esporta candidati, probabilità, matrici, finestre effettive e momenti ETF.
Legge i file locali senza download e non produce rendimenti di portafoglio.
Un codice di uscita 1 segnala che uno o più mesi non sono utilizzabili;
il JSON contiene i motivi. In particolare non si riempiono dati macro mancanti.

Anche i moduli `adaptive_regime_engine` e `adaptive_walk_forward` accettano
`--window`, `--sample-start`, `--selection`, `--clusters`, `--regime-dynamics`,
`--markov-prior-mass` e `--max-stale-months`. Il dataset pipeline accetta finestra,
criterio e dinamica per produrre report coerenti con il motore aggiornato.

## Statistiche ogni 12 mesi

Il report `adaptive_walk_forward` include `strategies.*.annual_periods`, blocchi
non sovrapposti di 12 mesi di investimento, con rendimento netto, rendimento
annualizzato, volatilità, drawdown mensile, mesi positivi e rendimento mensile
minimo/massimo. L'eventuale coda più breve è marcata come incompleta.
I NAV includono i costi applicati dal motore. Questi report non modificano le
regole né selezionano il modello che li ha prodotti. Restano necessari prezzi
eseguibili, tariffe documentate e fattibilità del vincolo di liquidità zero.

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Riferimenti metodologici: [mixture gaussiane e regolarizzazione](https://scikit-learn.org/stable/modules/mixture.html),
[modelli Markov switching](https://www.statsmodels.org/stable/examples/notebooks/generated/markov_regression.html).
Il filtro implementato qui è lo strato approssimato descritto sopra, non una
chiamata al modello HMM/MarkovRegression di quei riferimenti.

## Esito verificato sui file reali attuali

Nel periodo 2023-11 / 2026-10 entrambe le finestre, con entrambe le dinamiche,
producono calibrazioni e stime ETF utilizzabili in 33 mesi su 36.
2025-12, 2026-01 e 2026-02 restano indisponibili per un mese macro congiunto
troppo vecchio rispetto alla soglia di tre mesi. Questi mesi non sono
sostituiti con stime inventate, né eliminati silenziosamente dal backtest.
La finestra rolling seleziona K=2 in 3 mesi, K=3 in 1, K=4 in 1 e K=5 in 28;
quella expanding K=3 in 15 e K=5 in 18. Il filtro Markov viene applicato dopo
la selezione macro di K e non ne cambia il criterio. Questa copertura tecnica
non misura un vantaggio economico di una finestra o della catena di Markov.
La verifica corretta e completa della freschezza identifica quindi tre mesi
residui; il precedente riepilogo ne citava due.
