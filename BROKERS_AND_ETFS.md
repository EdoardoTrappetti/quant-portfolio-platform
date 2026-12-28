# Broker, strumenti scelti e schede ETF

La proposta può usare tre piani italiani, con costo per ordine BUY e SELL documentato:

| Identificatore | Piano e sede simulati | Componente fissa per ordine |
|---|---|---|
| `trade_republic` | Trade Republic standard, modalità predefinita | 1 € di regolamento esterno |
| `scalable_free_gettex` | Scalable FREE, gettex | 1,99 € |
| `directa_semplice` | Directa Semplice, Milano, senza promozioni | 5 € |

Fonti: [Trade Republic](https://support.traderepublic.com/it-it/784-Are-there-commissions-for-order-execution), [Scalable](https://it.scalable.capital/costi-broker), [Directa](https://www.directa.it/commissioni). Le date effettive di verifica sono nei JSON, non sono date di decorrenza storica. Le condizioni Scalable EIX/PRIME e i PAC possono essere più convenienti: non sono convertiti in ordini singoli gratuiti. Directa Variabile e gli altri tariffari percentuali già presenti nel motore delle commissioni non sono ancora selezionabili nel calcolo continuo dei pesi.

La componente fissa entra nel criterio di ottimizzazione e nel budget. Un controllo per ogni ordine verifica la corrispondenza con il motore delle tariffe: nessuna seconda deduzione a posteriori. Una tariffa scaduta, assente, cambiata o marcata per revisione blocca quel piano, senza sostituirla con zero. Directa Semplice è limitato a patrimoni fino a 500.000 € per evitare di applicare il costo ordinario agli ordini soggetti alla maggiorazione.

Lo spread resta uno **scenario ipotetico di 10 bps**, non un dato ufficiale. Imposte, altri addebiti, canoni, cambio, frazioni, minimi e prezzi eseguibili richiedono l’anteprima nel conto. I valori sono una proposta in pesi continui; non ordini da inviare. Le spese annue dei fondi sono già nei rendimenti. Nei backtest la tariffa corrente è mantenuta costante come scenario: non viene presentata come tariffa storica ufficiale.

## Disponibilità e schede

La lista Trade Republic è verificata dal PDF ufficiale esistente. Per Directa l’acquisitore legge la tabella pubblica effettivamente usata dal sito (`/api/v2/tabelle/titoli?mercato=4_ETF`), confronta gli ISIN e conserva ticker, sezione, fonte, data e impronta. Un ISIN non trovato è **non verificato**, non dichiarato inesistente. Per Scalable non si deduce l’ammissibilità dei singoli ETF dalla presenza generale del loro emittente: la scelta è esplicita e richiede conferma nel conto. La conferma dell’utente resta distinta dalla prova pubblica.

In questa versione gli altri due piani coprono ETF; gli ETC restano sul percorso Trade Republic. Gli strumenti non supportati non vengono proposti sul piano selezionato. Nessun titolo già detenuto viene ignorato o venduto automaticamente per cambiare broker.

Le schede per i 23 strumenti attivi spiegano cosa seguono, il rischio principale, il tipo ETF/ETC, l’accumulazione o distribuzione e i costi KID. Il KID ufficiale verificato resta il riferimento; le descrizioni non certificano la suitability. EUR di quotazione non equivale a copertura valutaria. Petrolio e rame seguono contratti future, non direttamente il prezzo spot.

## Selezione esatta

Nel sito: scegli broker → “Vuoi scegliere tu le aree o gli strumenti?” → “Scelgo i singoli ETF da confrontare”. Si possono selezionare più ETF della stessa categoria. Il calcolo usa esclusivamente gli ISIN scelti, sia per le stime sia per l’allocazione, senza aggiungere fondi o sostituire quelli non idonei. Un fondo può avere peso zero. Restano long only, pieno investimento e vincoli del profilo: una selezione incompatibile viene bloccata.

API `POST /v1/allocations`:

```json
{"mode":"new","capital":10000,"profile":"bilanciato","broker_profile":"directa_semplice","asset_ids":["IE00B5BMR087","LU0290355717"]}
```

Per disponibilità non documentata, aggiungere `confirmed_asset_ids` solo dopo aver verificato gli strumenti scelti nel conto. In assenza di selezione esplicita, vengono usati soltanto strumenti con presenza pubblica verificata nel broker scelto; nessuna auto conferma per Scalable.

## Terminale

Dalla cartella del repository:

```bash
# Elenco, tariffe, disponibilità e descrizioni; non avvia download
.venv/bin/python -m src.brokers.planning_catalog --broker-profile directa_semplice --output data/processed/brokers/directa_catalog.json

# Ottimizzazione con i soli due ISIN indicati e tariffa ufficiale del piano
.venv/bin/python -m src.operations.investment_workflow \
  --config config/investment_workflow_frontend.json \
  --mode new --capital 10000 --profile bilanciato \
  --broker-profile directa_semplice \
  --asset IE00B5BMR087 --asset LU0290355717 \
  --output data/processed/brokers/allocation_directa.json

# Scalable: confermare soltanto gli ISIN effettivamente verificati nel conto
.venv/bin/python -m src.operations.investment_workflow \
  --config config/investment_workflow_frontend.json \
  --mode new --capital 10000 --profile bilanciato \
  --broker-profile scalable_free_gettex \
  --asset IE00B5BMR087 --asset LU0290355717 \
  --confirm-asset 'IE00B5BMR087|XETRA|SXR8|EUR' \
  --confirm-asset 'LU0290355717|XETRA|XGLE|EUR' \
  --output data/processed/brokers/allocation_scalable.json

# Avvio locale
.venv/bin/python -m streamlit run app.py --server.port 8513

# Test completi
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 LOKY_MAX_CPU_COUNT=1 \
  .venv/bin/python -m unittest discover -s tests -p 'test_*.py'
```

I comandi di allocazione usano lo snapshot mensile verificato e prezzi recenti. Se lo snapshot manca o è scaduto, l’aggiornamento amministrativo completo è `.venv/bin/python -m src.operations.prepare_frontend --refresh --monthly-model`. Sul cloud rimane il lavoro mensile automatico, senza bottone pubblico.

L’aggiornamento mensile verifica nuovamente le due fonti Scalable/Directa; una struttura cambiata richiede revisione e blocca il piano. La fonte dinamica Trade Republic mantiene la propria data di verifica separata: non la rendiamo “fresca” solo perché la pagina restituisce HTTP 200. La documentazione tariffaria può richiedere revisione amministrativa. Il catalogo pubblico broker viene conservato come sottoinsieme pertinente all’ecosistema, non come intero universo negoziabile del broker.

Ricerca dei pesi approssimata e deterministica; nessuna garanzia di optimum globale o di rendimento futuro.
