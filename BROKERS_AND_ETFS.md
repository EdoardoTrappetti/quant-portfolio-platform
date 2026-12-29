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

## Fineco e DEGIRO — verifica del 28 dicembre 2026

La scelta del broker e quella del piano sono separate nella pagina. Il limite per
strumento è una percentuale numerica (1–100%, inizialmente 65%). Il vincolo entra
nell'ottimizzazione, nel ribilanciamento e nella simulazione della stessa strategia;
restano applicati anche i limiti del profilo. Se i vincoli non consentono il 100%
investito, la proposta è bloccata: non viene creato un portafoglio diverso.
La CLI usa frazioni: `--max-weight .40` significa 40%.

| Broker / piano simulato | BUY / SELL ordinari in EUR |
| --- | --- |
| Fineco Trading | 0,19%, minimo 2,95 €, massimo 19 € per ordine |
| Fineco Trading Under 30 | 2,95 €, con conferma dei requisiti del conto |
| Fineco One / Classic / Max standard | 19 €; fasce personali ridotte non presunte |
| DEGIRO Basic / Active / Trader / Custody, Core su Tradegate | 0 € + 1 € di gestione |
| DEGIRO stessi profili, standard su Milano | 2 € + 1 € di gestione |

Fineco One, Classic e Max hanno canoni distinti, mostrati separatamente. Le fasce
ridotte, l'introduzione a 9,95 €, le esenzioni dal canone e le condizioni Under 30
non si possono dedurre dal capitale della proposta. Custody non è presentato come
nuovo conto apribile: l'utente deve confermare di possederlo. Replay è descritto
come servizio PAC con costo per rata/paniere (1/4/10 ETF: 2,95/6,95/13,95 €),
ma il motore qui simula ordini singoli, non esecuzioni di un PAC programmato.

Fonti ufficiali:

- [Fineco Trading: foglio informativo](https://finecobank.com/it/public/fogli-informativi/dettaglio?area=pubblica&cartella=contoeuro&categoria=76010)
- [Confronto delle commissioni Fineco](https://landing.finecobank.com/conto-trading/)
- [Conti Fineco e canoni](https://landing.finecobank.com/change-is-good/)
- [Lista ufficiale Fineco degli ETF in promozione](https://images.fineco.it/cms/mail/immagini/docs/2022_Promo_ETF/PromoETFZeroCommissioni_Lista.pdf)
- [Regolamento Xtrackers](https://finecobank.it/it/promo/Promo_zero_commissioni_Xtrackers_ETF/regolamento.html)
- [Regolamento Amundi](https://finecobank.it/it/promo/Promo_zero_commissioni_Amundi_ETF_e_LYXOR_ETF/regolamento.html)
- [Regolamento iShares](https://finecobank.it/it/promo/Promo_zero_commissioni_BlackRock_ETF/regolamento.html)
- [Tariffario DEGIRO Basic, Active e Trader](https://www.degiro.it/data/pdf/it/NIB_Tariffario.pdf)
- [Tariffario DEGIRO Custody](https://www.degiro.it/data/pdf/it/NIB_Tariffario_CUSTODY.pdf)
- [Core Selection DEGIRO](https://www.degiro.it/prezzi/etf-core-selection)

### Disponibilità: evidenza precisa, non cataloghi inventati

La Core Selection DEGIRO contiene 22 dei 23 ISIN del catalogo corrente. Per 17 la
lista riporta EUR; per gli altri 5 riporta GBP o USD. Questi ultimi richiedono
conferma esplicita di una quotazione EUR sulla stessa sede prima di simulare.
MIBA non compare nella Core verificata. Per DEGIRO Milano manca una lista pubblica
per ISIN acquisita: gli strumenti vanno scelti e confermati nel conto. La presenza
su un'altra borsa non dimostra l'accessibilità sulla sede simulata.

La lista Fineco acquisita è un sottoinsieme promozionale: vi compaiono XGLE,
D5BG, MIBA e l'ISIN di 2B78. Il nome di quest'ultimo nella lista non è coerente
con la descrizione del catalogo: richiede revisione/conferma e non riceve lo
sconto. Gli altri ETF non sono dichiarati assenti dal broker: la disponibilità
richiede scelta esplicita e conferma nel conto.

BUY gratuito solo per ISIN verificati e finché il regolamento è valido: Xtrackers
fino al 1/12/2027, Amundi fino al 1/7/2027, iShares fino al 31/3/2028 inclusi.
Il sistema applica attualmente lo sconto ai tre ISIN coerenti XGLE, D5BG e MIBA;
non lo estende a tutti gli ETF dello stesso emittente. SELL resta a tariffa
ordinaria. Fonte, data, hash della lista e scadenza sono salvati nel JSON.

### Accounting e limiti

Per ogni target il motore risolve il budget dopo costi sugli intervalli delimitati
dai cambi BUY/SELL e dalle soglie min/max delle commissioni. Le commissioni sono
calcolate sul controvalore eseguito; le vendite finanziano gli acquisti. Non viene
usata una commissione media né un costo percentuale applicato a posteriori.
La ricerca dei target resta deterministica e approssimata, senza garanzia di
ottimo globale. HOLD resta candidato se rispetta i vincoli.

Spread di 10 bps resta uno scenario dichiarato, non uno spread ufficiale. Le
quantità continue non attestano la disponibilità di frazioni sul broker. Non
sono inclusi tasse, canoni del conto, marginazione, telefono e FX; le sedi
DEGIRO simulate sono esenti dal costo di connessione. Altre sedi e valute non
sono coperte da questi piani. Non inviamo ordini.

Il controllo automatico delle fonti broker è indipendente dal modello mensile.
GitHub Actions lo avvia ogni lunedì alle 06:27 UTC nel repository privato, anche
con il Mac spento e Streamlit sospeso. Ogni fonte riceve al massimo tre tentativi
con attese progressive; le fonti non verificate vengono riprovate nei giorni
successivi. Le altre fonti non vengono bloccate da un singolo errore.

Gli aggiornamenti usano solo pagine e documenti ufficiali, tramite HTTPS o
rendering pubblico quando la pagina richiede JavaScript. Nessun login, CAPTCHA,
credenziale del broker o aggiramento delle protezioni. Le tariffe riconosciute
aggiornano sia i componenti di costo sia il profilo usato dall'ottimizzatore.
Fonti ambigue o strutture non riconosciute non diventano costi pari a zero.
La promozione Fineco è limitata anche al periodo mensile indicato nella lista:
un regolamento pluriennale non prolunga da solo una lista scaduta.

Un timeout conserva la precedente evidenza solo finché resta valida (30 giorni,
o la scadenza contrattuale/lista se anteriore). Un cambiamento non interpretabile
sospende il solo piano coinvolto. Il sito mostra data di controllo, prossimo
tentativo e avviso; segnala anche controlli in ritardo. Il gestore riceve una
singola issue nel repository privato, aggiornata e chiusa al rientro. Le email
sono quelle eventualmente abilitate nelle preferenze personali di GitHub.

Scalable non pubblica un elenco completo di ISIN negoziabili nel conto: il
controllo automatico conferma questo limite informativo e mantiene la richiesta
di verifica nell'area clienti. Analogamente, la lista Fineco è promozionale e
la Core Selection DEGIRO riguarda Tradegate: nessuna presenza viene inventata
su altri conti o sedi. L'automazione elimina l'intervento ordinario da terminale;
fonti rimosse, autenticazione imposta o cambiamenti strutturali possono richiedere
una revisione del collegamento, segnalata automaticamente.

Il backtest congela il modello dei costi della proposta come scenario su tutto
il periodo: non ricostruisce le tariffe/promozioni ufficiali di ogni data passata.
I costi interni ETF già incorporati nei prezzi non vengono sottratti di nuovo.

### Comandi

```bash
# Catalogo e tariffe: scegliere un ID presente in config/broker_profiles.json
.venv/bin/python -m src.brokers.planning_catalog \
  --broker-profile degiro_basic_core \
  --output data/processed/brokers/degiro_core.json

# Tre strumenti verificati Fineco; nessuno può superare il 40%
.venv/bin/python -m src.operations.investment_workflow \
  --config config/investment_workflow_frontend.json --mode new \
  --capital 10000 --profile bilanciato --broker-profile fineco_trading \
  --asset LU0290355717 --asset LU0478205379 --asset FR0014002H76 \
  --max-weight .40 --output data/processed/brokers/fineco_allocation.json

# DEGIRO Core, massimo 60% per strumento
.venv/bin/python -m src.operations.investment_workflow \
  --config config/investment_workflow_frontend.json --mode new \
  --capital 10000 --profile bilanciato --broker-profile degiro_basic_core \
  --asset IE00B5BMR087 --asset LU0290355717 \
  --max-weight .60 --output data/processed/brokers/degiro_allocation.json

# Test completi
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 LOKY_MAX_CPU_COUNT=1 \
  .venv/bin/python -m unittest discover -s tests -p 'test_*.py'

# Sito locale
.venv/bin/python -m streamlit run app.py
```
