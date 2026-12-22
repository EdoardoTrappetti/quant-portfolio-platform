# Catalogo di investimento e preferenze dell'utente

Il backend separa tre passaggi:

1. **Catalogo**: strumenti reali e categorie di esposizione, con fonti e data di revisione.
2. **Scelta dell'utente**: definisce l'universo ammesso. Un suggerimento non sostituisce una scelta esplicita.
3. **Verifica dati e allocazione**: l'universo scelto deve superare il controllo del campione comune prima della stima dei pesi.

Il frontend e il confronto storico attuale rimangono separati. Non vengono creati ordini o tariffe ufficiali.

## Copertura iniziale

`config/investment_catalog.json` contiene 29 strumenti in 27 categorie:

- USA (S&P 500 oppure NASDAQ 100), Europa, Italia, Giappone, Regno Unito, Cina A, India, Canada, Pacifico escluso Giappone, emergenti, sviluppati e globale sviluppati+emergenti.
- Intelligenza artificiale, innovazione farmaceutica/biotecnologie, healthcare, società energetiche, semiconduttori.
- ETF governativi Italia, USA e Germania; restano i governativi Eurozona, corporate EUR e global aggregate EUR hedged.
- Oro fisico, argento fisico, petrolio WTI e rame.

Le categorie non sono rischi indipendenti: World, All-World, USA e i settori possono sovrapporsi molto. Cina A non rappresenta tutta la Cina. Pharma Breakthrough è un tema di innovazione/biotecnologie, non l'intero settore farmaceutico mondiale. Il ticker provider, il ticker di borsa e l'ISIN sono campi distinti e verificabili nelle fonti del catalogo.

**Bond nazionali**, in questo intervento, significa ETF che detengono titoli di Stato di un paese, non singoli BTP/Bund/Treasury comprati direttamente. I Treasury quotati in EUR conservano il rischio USD se non coperti.

**Oro e argento sono ETC**, titoli di debito legati ai metalli, non fondi UCITS. **Petrolio e rame sono ETC su indici futures**, non prezzi spot: contango/backwardation e roll sono incorporati nel risultato del prodotto. Le azioni di società energetiche sono una categoria distinta dal petrolio. Prodotti a leva/inversi non sono ammessi in questo catalogo.

## Vedere categorie e strumenti

Dalla radice del repository:

```bash
.venv/bin/python -m src.portfolio.universe_selection --list
```

Le parole riconosciute sono alias dichiarati e verificabili, non interpretazioni libere di un modello linguistico. Ad esempio `Azioni America`, `USA`, `Pharma`, `AI`, `OIL`, `bond Italia`. Richieste generiche come `bond` richiedono una categoria più precisa: non vengono trasformate arbitrariamente in BTP o Treasury.

## Scegliere le esposizioni

```bash
.venv/bin/python -m src.portfolio.universe_selection \
  --exposure USA --exposure Europa --exposure Giappone \
  --exposure AI --exposure Oro \
  --choose Oro=JE00B1VS3770 \
  --output data/processed/user_selection/universe.json
```

In assenza di una scelta esplicita viene proposto il primo rappresentante della categoria nel catalogo, in modo deterministico. **Non è una graduatoria del miglior ETF**, né una raccomandazione personalizzata al profilo. Il backend può ricevere la raccomandazione di un modello tramite `recommendations` nell'API o `--suggest categoria=ISIN`; la fonte è registrata nel JSON. La connessione a un selettore ETF basato sul profilo resta un passaggio successivo.

Per preferire esplicitamente NASDAQ 100 al rappresentante S&P 500:

```bash
.venv/bin/python -m src.portfolio.universe_selection \
  --exposure USA --exposure Oro \
  --suggest USA=IE00B5BMR087 \
  --choose USA=IE00B53SZB19 \
  --output data/processed/user_selection/my_choice.json
```

Il JSON conserva sia il suggerimento sia il titolo scelto e indica `selection_origin=user_override`. Gli strumenti fuori dalle categorie richieste non entrano nell'universo. Una scelta incompatibile o con dati insufficienti viene segnalata/bloccata: non viene rimpiazzata con un altro titolo. Si usano ISIN o asset ID completi, evitando ticker ambigui.

Scegliere uno strumento lo rende **ammesso nell'universo**, non obbliga l'ottimizzatore a mantenerne un peso positivo. Un minimo di peso e un massimo del 65% sono vincoli distinti: vanno verificati dal motore di allocazione. Ad esempio un solo ETF è incompatibile con full invested e limite del 65%; il catalogo non modifica quel limite automaticamente.

## Scaricare e verificare solo i titoli scelti

Usare l'ambiente OpenBB V4 separato già previsto in `requirements-openbb.txt`:

```bash
.venv-openbb/bin/python -m src.data_collection.etf_universe_pipeline \
  --catalog config/investment_catalog.json \
  --selection data/processed/user_selection/universe.json \
  --output-dir data/processed/user_selection/audit
```

Se tutte le cache richieste sono già disponibili, basta l'ambiente principale senza rete:

```bash
.venv/bin/python -m src.data_collection.etf_universe_pipeline \
  --catalog config/investment_catalog.json \
  --selection data/processed/user_selection/universe.json \
  --output-dir data/processed/user_selection/audit --offline
```

Il catalogo deve avere lo stesso hash della selezione. Le preferenze sono registrate nel report attraverso gli asset richiesti e l'hash del file di selezione. Non si modifica il catalogo per ottenere un risultato retroattivamente favorevole.

Per verificare tutto il catalogo (operazione distinta da investire in tutti i titoli):

```bash
.venv-openbb/bin/python -m src.data_collection.etf_universe_pipeline \
  --catalog config/investment_catalog.json \
  --output-dir data/processed/investment_catalog_audit
```

Il vecchio `config/etf_candidates.json` a sei ETF resta utilizzabile come prima. Le regole dei controlli, le date storiche predefinite e i limiti dell'audit sono in `src/data_collection/ETF_UNIVERSE.md`.

## Validare la scelta con un audit

```bash
.venv/bin/python -m src.portfolio.universe_selection \
  --exposure USA --exposure Europa --exposure Giappone \
  --exposure AI --exposure Oro \
  --choose Oro=JE00B1VS3770 \
  --audit data/processed/user_selection/audit/admissibility_report.json \
  --output data/processed/user_selection/validated_universe.json
```

`ready_for_estimation=true` richiede un audit pronto con lo stesso catalogo e la stessa coorte. Un audit più ampio con controlli individuali superati non basta a certificare la storia comune del sottoinsieme; va rieseguito per la scelta precisa. Un audit con errori nei titoli scelti mantiene gli identificativi dell'utente e riporta il blocco.

## Limiti noti

- Essere nel catalogo non equivale a essere ammesso nel backtest: ci possono essere storici corti, prezzi da revisionare o mapping provider non disponibili.
- BTP13 (LU1598691050) è passato da distribuzione ad accumulazione il 13 luglio 2026, come documentato dall'emittente. Lo storico precedente richiede un ledger dividendi. Rimane selezionabile e identificabile, ma il percorso storico close-only lo blocca esplicitamente. Non viene finto uno storico ad accumulazione. Fonte: https://www.amundi.lu/retail/files/nuxeo/dl/4c1a28fd-25af-4f5e-8008-9ab4a0483710?inline=
- PHAU offre una seconda scelta esplicita per l’oro fisico. PPFB rimane nel catalogo anche quando lo storico del suo listing è troppo corto per il cutoff richiesto.
- Per ETF/ETC si controllano comunque distribuzioni e split osservati. Lo status NoIncome non autorizza a ignorare corporate action.
- Non sono acquisiti prezzi spot per sostituire i prodotti quotati né sottratti due volte costi ricorrenti/roll già incorporati nei prezzi.
- Non sono certificati disponibilità e minimi del broker, profilazione, adeguatezza o eseguibilità delle quote.
- Il motore attuale su griglia non scala a 29 strumenti. Si verificano prima i dati dell'universo richiesto; non si avvia automaticamente un nuovo backtest economico né si modifica la dashboard.

Test:

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_universe_selection.py' -v
.venv/bin/python -m unittest discover -s tests
```
