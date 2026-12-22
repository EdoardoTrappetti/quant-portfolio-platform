# Tre anni di walk-forward sui prezzi reali · scenario di ricerca

Questo percorso esegue 36 mesi senza saltare quelli in cui il modello macro
è indisponibile. Usa i prezzi reali già scaricati con OpenBB/Yahoo e un **costo
ipotetico autorizzato** di 1 EUR per ordine BUY o SELL, spread bid/ask totale
10 punti base (5 bps per lato). Non attribuisce queste condizioni a un broker.
Non modifica il database delle tariffe ufficiali, ancora vuoto.

## Esecuzione

Dalla radice del repository:

```sh
.venv/bin/python -m src.portfolio.real_data_walk_forward \
  --end 2026-10 --months 36 \
  --capital 10000 --gamma 10 --max-weight 0.65 \
  --scenario-fee 1 --scenario-spread-bps 10 \
  --output data/processed/real_backtest/walk_forward_3y.json
```

L'intervallo di investimento è novembre 2023–ottobre 2026, valorizzazione finale
alla prima sessione comune di novembre 2026. Senza `--end` usa l'ultimo periodo
mensile completabile con le chiusure comuni presenti in cache; `--months` è
configurabile. Nessun dato di mercato viene inventato o riscaricato.
L'universo attuale è EUNL e SXR8, entrambi quotati in EUR. Con due ETF un limite
inferiore al 50% renderebbe impossibile l'investimento completo.

## Ipotesi di esecuzione e costi

- Long only, capitale investito per intero, liquidità zero.
- **Quote/modelli continui**: si simulano pesi frazionabili per confrontare
  strategie. Non si certifica che un broker accetti quelle frazioni, quei
  minimi o quelle operazioni. Il motore a quote eseguibili 4.13 resta separato.
- Prezzi di esecuzione ipotetici intorno alle chiusure osservate: ask=close×1.0005,
  bid=close×0.9995. Lo spread non è un bid/ask storico osservato.
- Budget self-financing: patrimonio dopo il trade + commissioni + costo spread
  = patrimonio prima del trade, entro tolleranza numerica. Vendite prima degli
  acquisti; nessuna posizione negativa e cassa intermedia mai negativa oltre
  la tolleranza dichiarata nel codice. I residui contabili sono nel JSON.
- Le commissioni dei trade selezionati vengono controllate anche con
  `transaction_cost_engine.price_order` del 4.10, su tariffe in memoria marcate
  `simulation`. Nessuna tariffa viene registrata come verificata.
- I costi correnti degli ETF sono già incorporati in prezzi/NAV: nessuna seconda
  sottrazione di TER. Nessuna distribuzione/split osservati ammessi in questo
  percorso; in loro presenza occorre un ledger dedicato. Valute diverse sono
  rifiutate anziché assumere FX o conversioni gratuiti.
- Imposte, ulteriori slippage e impatto sul mercato non inclusi.

## Finestre, aggiornamento del campione e assenza di anticipazioni

Ogni decisione avviene al primo giorno di calendario del mese, con soli dati
macro disponibili prima di quel cutoff. Standardizzazione, PCA, numero di
regimi, classificatore e filtro Markov opzionale vengono ristimati mensilmente.
La valorizzazione ipotetica usa la prima sessione comune successiva/presente
nel mese (entro sette giorni). I prezzi sono chiusure osservate: sono fill
ideali di ricerca, non una ricostruzione degli ordini realmente eseguiti.

- Rolling: al massimo gli ultimi 120 mesi di osservazione macro; anche il
  campione ETF è limitato agli ultimi 120 mesi di calendario disponibili.
- Expanding: tutto lo storico disponibile dall'inizio, con progressiva crescita.
- I rendimenti di training sono ricalcolati sulle stesse frontiere della
  simulazione: prima chiusura comune del mese → prima chiusura comune del
  successivo. Sono utilizzabili dal **giorno dopo la chiusura finale** e sempre
  prima del cutoff di fitting. Un periodo appena iniziato non entra nel training.
- Esempio: il rendimento ottobre→novembre non è noto al cutoff del 1° novembre
  se deve ancora realizzarsi la prima chiusura di novembre. Entra solo nella
  prima ricalibrazione successiva alla sua effettiva disponibilità.
- Il mese di osservazione iniziale parziale, dovuto all'avvio di un listing,
  viene escluso esplicitamente dalla costruzione dei periodi. Buchi successivi
  o frontiere mancanti causano un errore; non si trasportano prezzi futuri.
- Le date dei nuovi mesi entrati nel campione e le dimensioni effettive sono
  esportate nel CSV `_sample_audit.csv`, per controllare lo scorrimento/crescita.

I quattro portafogli sono rolling/classico, rolling/Markov, expanding/classico,
expanding/Markov. Si confrontano con equiponderato periodico, equiponderato
buy & hold e buy & hold con gli stessi pesi iniziali del rolling/classico.
Quest'ultimo isola l'effetto della scelta iniziale degli ETF da quello dei
ribilanciamenti, senza usare risultati futuri per stabilire il mix.
Tutti ricevono lo stesso capitale e le stesse ipotesi di costo.

## Allocazione e ricerca

Si riusa l'utility mean-variance del 4.9:

`U = -costi/V + (1/12) × [mu @ esposizioni - gamma/2 × esposizioni @ Sigma @ esposizioni]`

Le esposizioni sono normalizzate al patrimonio prima del trade; i costi riducono
il patrimonio effettivamente investito. Per ogni target di peso, la soluzione
self-financing è calcolata enumerando i segni BUY/HOLD/SELL. A parità di pesi
finali si sceglie la soluzione di finanziamento con patrimonio residuo maggiore,
evita spese ridondanti. HOLD è sempre confrontato quando ammissibile.

La griglia di pesi predefinita ha passo 1 punto percentuale (`--weight-step 0.01`),
con aggiunta di HOLD ed eventualmente della proiezione sui limiti di peso.
È una **ricerca approssimata rispetto ai pesi continui**, dichiarata nel report;
non si promette il massimo globale continuo. Una griglia eccessiva viene
rifiutata con un messaggio e può essere ridotta con un passo più grande.
La crescita combinatoria dei pattern limita questo percorso a piccoli universi.

## Mesi macro indisponibili

Si mantengono le posizioni esistenti senza fabbricare stime nuove. Se un limite
di peso è violato, si cerca un intervento di solo ripristino dei vincoli e lo
si segnala come tale; non come segnale macro o miglioramento previsto di utility.
Il primo investimento richiede invece un modello disponibile.
I mesi restano nella performance e nel conteggio dei 36 periodi.
Il massimo peso viene controllato alle decisioni adattive; durante il mese
può cambiare per effetto del mercato. Il benchmark buy & hold può derivare
anche oltre il cap, essendo per definizione privo di ribilanciamenti.

## Output e statistiche

- JSON: NAV giornalieri/mensili, statistiche totali e annuali, costi, ordini
  modellistici, pesi, ragioni di HOLD/REBALANCE, calibrazioni e training.
- `_summary.csv`: rendimento totale netto dei costi **simulati**, CAGR,
  volatilità e drawdown giornalieri, Sharpe con riferimento zero, costi e ordini.
- `_sample_audit.csv`: osservazioni che entrano nel training a ogni decisione.
- `_daily_nav.csv`: serie giornaliere affiancate per i grafici.

CAGR sui giorni effettivi/365.25. Volatilità giornaliera annualizzata con 252;
si usano sessioni osservate comuni a tutti gli ETF. Il primo rendimento include
il costo iniziale. I NAV giornalieri sono dopo i trade; i NAV mensili sono alla
chiusura iniziale del mese successivo prima del suo ribilanciamento, così i costi
del mese successivo non vengono attribuiti al periodo precedente. I report ogni
12 mesi sono su questi rendimenti mensili e riportano volatilità/drawdown mensili.
Il drawdown giornaliero può essere sensibilmente maggiore di quello mensile.

I risultati sono **nominali in EUR**, senza correzione per inflazione realizzata.
Le probabilità e i rendimenti dei regimi sono stime; le performance esterne
non vengono usate per selezionare K o modificare le regole durante il test.

## Limiti della validazione

Le serie macro rispettano le versioni archiviate disponibili. Lo storico dei
prezzi è invece la storia corrente del provider, non un archivio di revisioni.
L'universo ETF è fissato per questo esperimento, non ricostruito point-in-time
su tutti gli strumenti disponibili storicamente. La metodologia è stata
sviluppata dopo aver ispezionato il periodo 2023–2026: questa è una valutazione
walk-forward di ricerca, non una prova finale su un campione mai esaminato.

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_real_data_walk_forward.py' -v
```

## Dashboard ed esportazione dei grafici

```sh
.venv/bin/python -m streamlit run src/dashboard/performance_app.py \
  --server.address 127.0.0.1 --theme.base light
```

Mostra statistiche, curve, blocchi annuali e campione mensile per le due
finestre. Con `REAL_BACKTEST_REPORT=/percorso/report.json` si sceglie un report
diverso. Il grafico statico raggruppa soltanto curve effettivamente coincidenti:
le quattro varianti restano distinte nel JSON e nella tabella.

```sh
.venv/bin/python -m src.dashboard.export_performance
```

Genera `performance_3y.png` e `.svg` nella cartella del report predefinito.
La dashboard e i grafici leggono i risultati salvati senza ristimare i modelli.
