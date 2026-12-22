# Collegamento profilo, strumenti e pesi

`src.portfolio.personalized_allocation` collega il catalogo ampliato e le preferenze a stime macro-condizionate e allocazione netta dei costi. È un percorso di ricerca offline: non invia ordini, non certifica adeguatezza o eseguibilità del broker e non modifica il frontend o il vecchio confronto triennale.

## Avvio sui prezzi reali disponibili

Dalla radice del repository:

```bash
.venv/bin/python -m src.portfolio.personalized_allocation \
  --as-of 2026-11-05 --profile bilanciato --capital 10000 \
  --scenario-fee 1 --scenario-spread-bps 10 \
  --output data/processed/personalized/bilanciato.json
```

La data è esplicita: le cache del progetto terminano ai primi di novembre 2026. La proposta non viene presentata come aggiornata a oggi. Sono usate solo chiusure comuni precedenti ad `as_of`, con massimo sette giorni di ritardo, e rendimenti disponibili prima del primo giorno del mese di decisione. Per date successive servono cache aggiornate: il programma non ricicla quotazioni vecchie come attuali.

Le commissioni richieste da CLI sono uno scenario ipotetico in EUR, non un tariffario ufficiale. 10 bps indicano lo spread totale bid/ask (5 bps per lato). Nessuna nuova sottrazione di TER o roll già incorporati nei prezzi. Il modulo 4.10 verifica le commissioni degli ordini selezionati.

## Profili configurabili

`config/risk_profiles.json` definisce una politica **provvisoria di ricerca**, versione `research-1`. Non deriva da un questionario validato, dalla normativa o da una calibrazione indipendente di adeguatezza.

| Profilo | Gamma | Massimo azioni | Massimo temi, incluso nelle azioni | Massimo materie prime | Massimo singola materia prima |
|---|---:|---:|---:|---:|---:|
| prudente | 30 | 35% | 10% | 15% | 10% |
| bilanciato | 10 | 75% | 20% | 20% | 15% |
| dinamico | 3 | 100% | 35% | 25% | 20% |

Il limite aggiuntivo per singolo tema è 10%, 15%, 25% rispettivamente. Il limite generale per strumento è 65%, modificabile con `--max-weight 1`. Rimuovere il limite generale non annulla i budget del profilo. `--gamma` cambia solo l'avversione al rischio, mantenendo gli altri vincoli del profilo.

Gamma da solo non rende prudente un universo esclusivamente azionario. Per questo il motore applica anche i budget sopra. Un universo scelto incompatibile con profilo e full investment causa `status=blocked`, senza aggiungere ETF non richiesti o rilassare i limiti. I profili non garantiscono un tetto alla volatilità o alle perdite realizzate.

In assenza di `--exposure` si usano le categorie predefinite, visibili nel file della politica. Sono diverse tra profili e sono riportate nel JSON. Se l'utente specifica le categorie, si usano esclusivamente quelle.

## Preferenze e scelta esplicita

Esempio compatibile col profilo bilanciato:

```bash
.venv/bin/python -m src.portfolio.personalized_allocation \
  --as-of 2026-11-05 --profile bilanciato --capital 10000 \
  --exposure USA --exposure Europa --exposure AI \
  --exposure 'bond eurozona' --exposure Oro \
  --choose Oro=JE00B1VS3770 \
  --scenario-fee 1 --scenario-spread-bps 10 \
  --output data/processed/personalized/scelta_utente.json
```

Per ogni categoria richiesta si confrontano gli strumenti con dati utilizzabili tramite:

`score_i = y_i (1 + h mu_i)/F - 1 - gamma h y_i² Sigma_ii/(2 F²)`

con `y_i = max(0, (capitale - commissione)/(1 + spread_totale/2)/capitale)` e `F=(1+inflazione)^h` se esplicitamente fornita, altrimenti `F=1` per risultati nominali. È una valutazione individuale mean–variance, condizionata al regime e netta dello scenario di acquisto: non è il massimo globale della selezione congiunta di fondi e correlazioni, né una certificazione del miglior prodotto.

Gli strumenti vengono classificati con gamma del profilo e dati noti al cutoff; i costi ricorrenti sono già nei rendimenti. Non viene attribuito un TER inventato a strumenti senza costi verificati. Le alternative nello stesso scenario hanno la stessa commissione fissa e lo stesso spread ipotetico.

`--choose categoria=ISIN` prevale sul suggerimento. Il JSON conserva suggerimento, scelta e origine. Se la scelta non ha dati utilizzabili, resta indicata e il processo si blocca: non viene sostituita con un fondo diverso. Scegliere una categoria o uno strumento lo ammette nell'universo ma non impone un peso minimo positivo.

## Stime e assenza di anticipazioni

1. Si controllano le cache delle alternative nelle sole categorie richieste. Prezzi futuri rispetto ad `as_of` non entrano nel controllo, nel ranking o nelle quotazioni; i dati del modello si fermano al cutoff mensile.
2. Si costruiscono rendimenti fra le prime chiusure comuni dei mesi, disponibili il giorno successivo alla chiusura finale. Si mantengono le disponibilità originali del percorso 4.16.
3. Standardizzazione, PCA, selezione del regime e Markov/classico riusano 4.15.1. Le medie/covarianze riusano 4.15.2 e la validazione temporale di 4.15.3.
4. Finestra mobile o espansiva con `--window rolling|expanding`; probabilità con `--dynamics independent|markov`. La finestra mobile limita anche i segnali abbinati ai rendimenti ai mesi richiesti.
5. Sono richiesti almeno 36 mesi abbinati per default (`--min-months`), con policy di shrinkage già esistente. La dimensione effettiva del campione è esportata, anche se inferiore ai 120 mesi nominali a causa della storia comune disponibile.
6. Le stime sono calcolate sul campione comune di tutte le alternative ammissibili considerate, poi ristrette agli strumenti scelti: ranking e pesi usano gli stessi momenti e date. È una scelta esplicita, non un ricalcolo opportunistico dopo il ranking.

Il catalogo è costruito oggi e le cache sono le storie correnti del provider: eseguire una proposta con una data storica non dimostra l'assenza di survivorship bias o revisioni storiche dei prezzi. È una ricostruzione di ricerca, non una raccomandazione archiviata allora.

## Ottimizzazione scalabile e accounting

`src.portfolio.scalable_cost_allocation` sostituisce la griglia combinatoria con proposte QP, riduzione deterministica dei supporti e combinazioni con i pesi esistenti. Si riusa la utility mean–variance del 4.9. I target sono valutati al netto dei costi usando:

`U = (somma(y) + h mu@y)/F - 1 - gamma h y@Sigma@y/(2 F²)`

dove `y` sono i valori finali divisi per il patrimonio iniziale. Il benchmark HOLD include anche l'eventuale liquidità iniziale a rendimento nominale zero. HOLD viene considerato come decisione solo se rispetta full investment e tutti i vincoli. L'investimento iniziale o il ripristino di vincoli possono essere obbligati anche quando HOLD avrebbe utility più alta; lo stato di ammissibilità è riportato.

Per ogni target `w`, il patrimonio dopo i costi `A` soddisfa:

`A + fee × numero_ordini + mezzo_spread × somma(abs(A w - valori_detenuti)) = patrimonio_iniziale`

I segni cambiano solo alle frontiere `A = detenuto_i/w_i`. La ricerca esamina un numero lineare di intervalli/segni, incluse le tolleranze numeriche, anziché `3^N`. Il finanziamento e gli ordini riusano `execute_target` del percorso 4.13; il risultato è confrontato nei test con l'enumerazione esaustiva su piccoli universi.

Vincoli: long only, somma pesi 100%, cassa finale zero, budget dopo costi, massimi individuali e per gruppi, vendite non superiori alle quantità detenute, vendite prima degli acquisti e cassa intermedia non negativa entro tolleranza. HOLD resta disponibile quando i costi dominano e i vincoli sono rispettati.

**La ricerca dei target è approssimata.** Non c'è garanzia di ottimo continuo/globale del problema con commissioni fisse. La QP non usa una ricerca su tutti i supporti. I candidati, gli eventuali fallimenti del solver e la metodologia sono registrati nel report. Quote continue del modello non significano frazioni supportate dal broker.

## Holdings e contributi

Formato `account.json`:

```json
{"currency":"EUR","cash":100,"positions":{"IE00B4L5Y983|XETRA|EUNL|EUR":10}}
```

Usare `--holdings account.json --contribution 200`, senza `--capital`. Gli strumenti già detenuti devono essere inclusi esplicitamente nella scelta risultante: non vengono liquidati silenziosamente se fuori universo o non più suggeriti. Quantità e liquidità sono validate. Il file descrive quantità modellistiche, non autorizza operazioni reali.

## Inflazione e output

`--inflation .02` aggiunge un'ipotesi annuale esplicita del 2%, trasformando rendimento e varianza dell'orizzonte in termini reali. Senza questa opzione il report è nominale e dichiara che l'inflazione non è fornita; non finge di aver scaricato una previsione CPI. Il caricatore CPI/HICP esistente resta separato.

Il JSON contiene profilo/versione, scelte e alternative, diagnostica delle esclusioni, stime e probabilità dei regimi, data delle quotazioni, hash delle fonti, posizioni iniziali/finali, ordini, turnover, costi, utility e motivazione HOLD/REBALANCE. `status=blocked` conserva la richiesta e spiega perché non può essere soddisfatta.

Test:

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_personalized_allocation.py' -v
.venv/bin/python -m unittest discover -s tests
```

Restano da fare la validazione indipendente del collegamento profilo-parametri e il confronto storico completo/ablation del nuovo motore. I report triennali precedenti non vengono riscritti o presentati come già ricalcolati con questa logica.
