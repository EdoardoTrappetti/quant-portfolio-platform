# Backend per il front — versione 1

Il percorso operativo per il front è `src.api.service.InvestmentService`, disponibile anche tramite API JSON locale. Il catalogo è `config/investment_catalog_frontend.json`; gli esperimenti e i cataloghi precedenti sono conservati separatamente. La pagina Streamlit esistente non è stata ridisegnata.

## Stato verificato

Al 10 dicembre 2026: 23 strumenti attivi, 23 KID ufficiali verificati, composizioni complete dalla fonte per tutti i 19 ETF e presenza di tutti i 23 ISIN nell'elenco pubblico italiano Trade Republic. I quattro ETC restano strumenti su materie prime: non attribuiamo loro una composizione azionaria fittizia. Le loro caratteristiche, il tipo di replica e le fonti KID restano espliciti.

Sostituzioni nel catalogo operativo:

| Escluso | Sostituto verificato | Differenza da mostrare |
| --- | --- | --- |
| EUNA, IE00BDBRDM35 | VAGF, IE00BG47KH54 | Stessa categoria global aggregate bond EUR hedged, fondo diverso |
| WTAI, IE00BDVPNG13 | 2B76, IE00BYZK4552 | Robotica e automazione: non equivale a sola AI |
| BIOT, IE00BF0H7608 | 2B78, IE00BYZK4776 | Innovazione sanitaria: non equivale a pharma/orphan drugs |

Il controllo di EUNK e 36BZ è stato risolto traducendo esplicitamente le classificazioni dell'emittente (`Contanti`, `Azionario`, paesi e settori italiani), conservando le etichette originali. Non abbiamo eliminato saldi negativi. I componenti Vanguard FI.MBS/DE.COMM e le coperture FX riportate dall'emittente sono conservati con segno e somma lorda, anche quando questa supera tre volte il NAV. Il lordo delle componenti di copertura non va interpretato automaticamente come leva direzionale del cliente. I pesi dell'utente rimangono long only; niente liquidità strategica.

`ready_for_planning` significa dati sufficienti per la proposta del front. Non certifica adeguatezza finanziaria del profilo o futura redditività. `broker_execution_ready` resta falso finché mancano anteprima del conto, quotazioni correnti e condizioni effettive dell'ordine: nessun programma può sostituirle con dati inventati. La presenza nell'elenco pubblico non dimostra l'idoneità a PAC o frazioni nel singolo conto.

## Avvio e output

Dalla cartella del repository:

```sh
.venv/bin/python -m src.api.check
.venv/bin/python -m src.api.server --port 8013
```

Il server resta attivo nel terminale; si ferma con Ctrl+C. Non richiede nuovi pacchetti, ascolta solo su `127.0.0.1` e non apre tunnel o condivisioni.

Da un secondo terminale:

```sh
curl -s http://127.0.0.1:8013/v1/catalog | .venv/bin/python -m json.tool
curl -s http://127.0.0.1:8013/v1/performance | .venv/bin/python -m json.tool
curl -s http://127.0.0.1:8013/openapi.json | .venv/bin/python -m json.tool

curl -s http://127.0.0.1:8013/v1/allocations \
  -H 'Content-Type: application/json' \
  -d '{"mode":"new","capital":10000,"profile":"bilanciato"}' \
  | .venv/bin/python -m json.tool
```

Per un front locale con origine diversa, abilitarla esplicitamente:

```sh
.venv/bin/python -m src.api.server --port 8013 --allow-origin http://localhost:5173
```

Non esiste un endpoint per inviare ordini al broker.

## Contratto dati

Tutte le risposte applicative hanno `schema_version: 1`. Errori strutturati: `error.code`, `error.message`, `error.details`. Il contratto leggibile dai tool è `/openapi.json` (OpenAPI 3.1).

| Metodo | Endpoint | Contenuto |
| --- | --- | --- |
| GET | `/health` | Servizio attivo, ordini disabilitati |
| GET | `/v1/readiness` | Stato dei dati, conteggi e avvisi |
| GET | `/v1/catalog` | Strumenti disponibili, KID, costi, categorie, sostituzioni ed esclusioni |
| GET | `/v1/profiles` | Gamma, vincoli e possibilità di rimuovere il limite per ETF |
| POST | `/v1/allocations` | Nuovo investimento o conto esistente |
| GET | `/v1/allocations/{id}` | Risposta salvata della proposta |
| GET | `/v1/allocations/{id}/advanced` | Dettagli salvati della proposta |
| GET | `/v1/allocations/{id}/transactions` | Registro completo delle operazioni della simulazione, con quantità derivate dai prezzi verificati e costi riconciliati |
| GET | `/v1/allocations/{id}/performance` | Storico ricalcolato con universo, capitale, profilo, orizzonte e costi della proposta; cache vincolata alle fonti |
| GET | `/v1/performance` | Riepilogo dei 30 confronti storici |
| GET | `/v1/performance?case=bilanciato__rolling_markov` | Serie e decisioni del caso, per i grafici |
| POST | `/v1/kids/inspect` | Lettura PDF con verifica dell'ISIN e confronto con l'archivio ufficiale |

Esempio per conto già investito, con quantità reali inserite dall'utente:

```json
{
  "mode": "existing",
  "profile": "bilanciato",
  "account": {
    "currency": "EUR",
    "cash": 200,
    "positions": {"IE00B5BMR087": 3, "LU0290355717": 5}
  },
  "contribution": 100
}
```

Le quantità nell'esempio sono illustrative, non dati del conto dell'utente. Il backend risolve ISIN o asset ID completo; rifiuta strumenti sconosciuti, quantità negative, duplicati e modalità incoerenti. Se il conto contiene un ETF escluso, restituisce `LEGACY_HOLDINGS_REVIEW`, conserva le quantità nell'errore e indica il sostituto: non vende o converte automaticamente.

Campi opzionali:

- `asset_ids`: ISIN o asset ID degli strumenti scelti esplicitamente; uno per categoria. La scelta prevale sul suggerimento.
- `exposures`: categorie richieste, in alternativa ad `asset_ids`. Se nessuna delle due liste è fornita, si considera l'universo attivo idoneo.
- `gamma`: avversione al rischio finita e positiva; altrimenti quella del profilo.
- `remove_etf_cap`: default falso; se vero rimuove il tetto generale del 65%, conservando i limiti complessivi del profilo e quelli tematici/commodity.
- `horizon_years`: positivo, massimo 50; `inflation`: ipotesi annua decimale esplicita, maggiore di -1. In assenza non viene inventata una previsione CPI.
- `window`: `rolling` o `expanding`; `dynamics`: `independent` o `markov`.

Output principale: `portfolio` con pesi, importi EUR, costi KID, quantità di modello e fonti; `costs` distingue scenario e tariffa broker; `similarity` contiene avvisi e alternative senza sovrascrivere la scelta dell'utente; `broker.required_actions` descrive i controlli di conto mancanti; `advanced_url` rinvia ai dettagli. Rendimenti attesi e volatilità sono stime del modello, non performance promesse. Le quantità continue non sono dichiarate ordini eseguibili.

Le richieste impossibili restituiscono 409, gli input invalidi 422, i dati scaduti/cambiati 503 e un secondo calcolo simultaneo 429. Il corpo è limitato a 64 KB per le allocazioni e 16 MB per l'ispezione KID. NaN, Infinity e chiavi JSON duplicate sono rifiutati. CORS non è aperto a origini arbitrarie. Nessun input accetta percorsi di file del server.

Per il KID: inviare `{"isin":"...","pdf_base64":"..."}`. Un PDF letto correttamente non diventa automaticamente autentico o negoziabile. Solo una corrispondenza SHA-256 con un KID già verificato ufficialmente abilita `verified_official_cached_match`. Per nuovi prodotti o documenti differenti l'esito resta `parsed_requires_official_verification`; non si aggiorna automaticamente l'universo.

## Manutenzione dei dati

Verifica/rigenerazione offline del gate:

```sh
.venv/bin/python -m src.operations.prepare_frontend
```

Il gate scade dopo 24 ore e controlla le impronte di catalogo, prezzi, documenti, composizioni e fonti. Una mutazione dei dati richiede una nuova verifica. Un cambio di catalogo/configurazione richiede il riavvio del server. I prezzi devono essere recenti, le composizioni entro 45 giorni, i KID entro la policy conservativa di 366 giorni; la tariffa e l'elenco broker hanno propri limiti temporali. Nessun fallback silenzioso a dati scaduti.

Refresh esplicito di fonti, prezzi OpenBB e macro, senza cambiare il confronto storico congelato:

```sh
.venv/bin/python -m src.operations.prepare_frontend --refresh \
  --market-python "/Users/edoardotrappetti/Documents/Codex/2026-11-16/referenced-chatgpt-conversation-this-is-an/work/realdata/.venv-openbb/bin/python"
```

Il percorso è l'ambiente OpenBB già presente su questo Mac; su altri computer va indicato il proprio interprete OpenBB. La procedura salva i nuovi input in una nuova directory, aggiorna la configurazione operativa e verifica il gate. Non presume che una tariffa scaduta sia ancora attuale: se serve rivedere le condizioni del broker il gate rimane bloccato. Non è stato installato un servizio pianificato automatico.

## Storico e validazione

Il nuovo confronto in `data/processed/frontend_ready/profile_backtest.json` usa 22 strumenti ammissibili per i 36 mesi novembre 2023–ottobre 2026. MIBA resta utilizzabile oggi ma escluso dalla coorte storica per il requisito di campione iniziale. Le stime si aggiornano mensilmente e usano solo dati disponibili alla decisione; alternative rolling/expanding e independent/Markov, tre profili e benchmark con gli stessi costi ipotetici. Il filtro sulle composizioni correnti non è applicato retroattivamente. Limiti su universo corrente, scelta delle regole dopo osservazione del periodo e mancanza di holdout finale rimangono dichiarati nel report.

```sh
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m src.validation.backend_validation \
  --backtest data/processed/frontend_ready/profile_backtest.json \
  --forecasts data/processed/frontend_ready/profile_backtest_forecasts.json \
  --catalog config/investment_catalog_frontend.json \
  --market-provenance data/processed/frontend_ready/historical_market/market_provenance.json \
  --profiles config/risk_profiles.json \
  --output data/processed/frontend_ready/validation.json \
  --protocol data/processed/frontend_ready/forward_protocol.json
```

File principali: `src/api/service.py` (contratto condiviso anche senza HTTP), `src/api/server.py` (trasporto JSON), `src/operations/frontend_readiness.py` (qualità), `src/operations/prepare_frontend.py` (manutenzione), `config/investment_catalog_frontend.json` (universo verificato). Il front può ora lavorare su questo contratto, senza dipendere dai vecchi JSON dimostrativi.


### Storico collegato alla proposta

`GET /v1/allocations/{id}/performance` esegue il walk-forward della sola strategia salvata, senza sostituire i candidati a peso zero o i titoli con meno storico. Riusa la cache soltanto con identiche impronte di proposta, fonti e motore. Non richiede un gate operativo fresco per consultare lo storico di una proposta salvata, ma le fonti archiviate devono corrispondere esattamente alle impronte registrate. In caso contrario restituisce `409 STRATEGY_HISTORY_UNAVAILABLE`, senza usare il confronto generale di `/v1/performance`. Il riepilogo storico in “Il tuo percorso” usa questa risorsa. La pagina “Statistiche avanzate” usa `/v1/allocations/{id}/transactions`, che deriva dal medesimo report e dalle sue quotazioni verificate.

Il periodo massimo è di 36 mesi completi, eventualmente ridotto per conservare l’intero universo e la stima iniziale minima. `period_shortened`, `complete_months`, `model_unavailable_months` e `historical_fallback_policy` rendono espliciti periodo e mesi in cui il backtest applica la regola di mantenimento/ripristino dei vincoli. L’universo è quello scelto oggi: non è una selezione storica point-in-time. Per i conti esistenti non vengono ricostruiti i flussi personali passati.

```sh
.venv/bin/python -m src.portfolio.proposal_performance --latest
```
