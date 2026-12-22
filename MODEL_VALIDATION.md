# Validazione e stabilità del modello

Studio descrittivo riproducibile, eseguito sui dati reali archiviati dal progetto. Non modifica profili, allocatore, catalogo operativo, tariffari o front. Non sceglie i parametri con il rendimento migliore.

## Esecuzione

Dalla radice del repository:

```bash
.venv/bin/python -m src.validation.model_stability
```

Il primo avvio congela configurazione, catalogo, profili, manifest macro e vintage macro in `data/processed/model_validation/current/`. I prezzi originali sono richiamati tramite percorso e SHA-256. Si conserva tutto l'universo attivo: se manca lo storico comune per tre anni, il periodo viene accorciato esplicitamente. Per l'universo di 23 strumenti archiviato il 15 dicembre 2026 il periodo è giugno 2024–novembre 2026, 30 mesi, con almeno 36 osservazioni mensili utilizzabili prima della prima decisione. La prima esecuzione e la valutazione finale usano le effettive sedute comuni.

Il confronto parte da 10.000 EUR con orizzonte di utilità di 5 anni, come nel front. L'orizzonte non estende lo storico disponibile e non è una previsione di performance a cinque anni. I costi base sono lo scenario ipotetico già configurato (1 EUR per ordine, spread totale 10 bps), non un tariffario ufficiale. Le spese annue sono già incorporate nei prezzi e non sono sottratte di nuovo.

Per stampare nuovamente il riepilogo, ripetere lo stesso comando: la cache è riutilizzata solo con fonti, parametri e codice identici. Per rieseguire anche i calcoli:

```bash
.venv/bin/python -m src.validation.model_stability --recompute
```

Per uno studio distinto con altro capitale/orizzonte o nuovi dati, usare una nuova cartella:

```bash
.venv/bin/python -m src.validation.model_stability \
  --capital 1000 --horizon-years 5 \
  --output data/processed/model_validation/capitale_1000
```

Lo studio già congelato non viene aggiornato automaticamente leggendo una nuova configurazione del front. Fonti modificate fanno fallire la verifica, non producono risultati apparentemente comparabili. I cambiamenti del codice invalidano le cache e sono registrati nel report; per conservare studi di versioni diverse usare cartelle diverse.

## Controlli

1. **Confronto storico:** tre profili; finestra mobile ed espansiva; probabilità classiche e Markov; stime senza macro con le stesse disponibilità temporali; equiparità proiettata sui vincoli e buy-and-hold dello stesso insieme di strumenti. Tutti pagano i costi dichiarati. Nel buy-and-hold i pesi possono derivare dopo l'investimento iniziale, come dichiarato nel motore.
2. **Sensibilità lungo il percorso:** gamma −10%/+10%, capitale 1.000/100.000 EUR, scenario senza commissioni/spread e stress 5 EUR/ordine + spread 30 bps. Si ricalcolano decisioni e conti per ogni variante.
3. **Sensibilità del modello:** finestra macro 96/144 mesi contro 120; PCA con 4/8 componenti contro 6. Standardizzazione, PCA e regimi sono nuovamente stimati ogni mese con i soli dati disponibili prima della decisione. Le serie ETF comuni possono avere meno di 120 mesi: il parametro non inventa osservazioni mancanti.
4. **Incertezza nelle stime:** per ciascuno degli ultimi sei mesi e ciascun profilo, 12 campioni a blocchi circolari di tre mesi dei rendimenti multivariati conosciuti prima della decisione. Si applica alla media condizionata la differenza di media ricampionata; la covarianza è una miscela PSD 80% base + 20% ricampionata. Ogni prova riparte dalle stesse posizioni ed equity della strategia base; non si accumulano gli shock nel conto. È uno stress condizionato delle stime, non un bootstrap completo di PCA/regimi né una distribuzione probabilistica calibrata.
5. **Misura dei pesi:** metà della somma degli scarti assoluti. Il 10% significa che occorrerebbe riallocare il 10% del patrimonio per passare da un vettore all'altro. Si riportano media, percentile 95, massimo e mesi; le soglie diagnostiche (media 10%, percentile 95 25%) sono euristiche dichiarate prima dell'esecuzione, non limiti di rischio certificati.
6. **Incertezza del confronto economico:** bootstrap appaiato dei rendimenti netti mensili con blocchi di 3 e 12 mesi, 2.000 repliche e seme fisso. Intervalli descrittivi delle differenze, senza proclamare significatività o superiorità dopo confronti multipli. Con 30 mesi i blocchi annuali hanno pochissima informazione indipendente.
7. **Contabilità separata:** ricostruzione delle quantità e del valore giornaliero dagli ordini e dai flussi monetari, senza utilizzare i pesi finali del motore. Controlli su vendite eccedenti, saldo durante le operazioni, liquidità, patrimonio e disponibilità dei rendimenti prima della decisione. Restano anche i controlli di budget/vincoli del motore originale.
8. **Dati mancanti:** i mesi con macro non utilizzabile restano nel risultato, con la regola documentata di mantenimento/ripristino dei limiti del profilo. Nessun mese viene saltato e nessuna previsione inventata.

Le varianti sono confronti uno alla volta, non una selezione automatica del vincitore. La scelta mensile fra algoritmi di ottimizzazione della tesi non viene introdotta da questo studio: l'allocatore resta mean–variance sensibile ai costi.

## Output

- `risultati.md`: tabella leggibile e limiti.
- `report.json`: metriche, sensibilità, bootstrap, diagnostica e impronte del motore.
- `performance.csv`: tutte le performance confrontabili.
- `performance.png`, `stability.png`: grafici esportabili.
- `cases/`: risultati completi di ogni percorso, ordini e verifica contabile.
- `forecasts_*.json`: stime mensili per le varianti, legate a input e codice.
- `spec.json`: parametri e soglie congelati; gli altri file di input consentono il replay.

Per aprire il riepilogo e i grafici sul Mac:

```bash
open data/processed/model_validation/current/risultati.md
open data/processed/model_validation/current/performance.png
open data/processed/model_validation/current/stability.png
```

## Limiti metodologici

Il periodo storico è già stato osservato nello sviluppo. Non viene ribattezzato holdout indipendente dividendo oggi lo stesso campione. Universo attuale, storici scaricati oggi e metadati dei prodotti non ricostruiscono un universo investibile storico senza survivorship bias. Le composizioni correnti non sono applicate retroattivamente; la concentrazione in paesi/aziende non è certificata da questi test. Esecuzioni continue, costi ipotetici, assenza di imposte e di impatto di mercato limitano la trasferibilità a un broker reale.

Una covarianza ben formata e test software superati non dimostrano capacità predittiva. Eventuali instabilità o mancanza di vantaggio della macro sono risultati da riportare, non motivi per cambiare a posteriori le soglie o nascondere confronti. La validazione prospettica e la revisione indipendente dei profili restano distinte da questo studio.

## Test

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_model_stability.py'
.venv/bin/python -m unittest discover -s tests
```
