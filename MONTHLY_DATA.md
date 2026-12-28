# Aggiornamento mensile e conservazione dei dati pubblici

## Stato

Il lavoro usa il repository **privato** di distribuzione, la variabile `MONTHLY_DATA_ENABLED=true` e il Secret `FRED_API_KEY` di GitHub Actions. La chiave viene configurata separatamente da Streamlit, soltanto dopo autorizzazione del gestore; non compare nei file del progetto.

La modalità adottata è **modello mensile e prezzi recenti**. Il pacchetto congela lo storico ETF, i dati macro e la data del modello (`model_as_of`). La stima viene ricostruita da questi stessi input anche al cambio di mese, fino al prossimo snapshot verificato; dopo 35 giorni il modello richiede un aggiornamento.

Quando si crea una proposta vengono acquisiti separatamente gli ultimi prezzi di chiusura completati, attraverso OpenBB/yfinance. La richiesta usa una cache della sola giornata e una seduta osservata comune, strettamente precedente alla data della proposta e non più vecchia di sette giorni di calendario. Questi prezzi aggiornano valorizzazioni, quantità e valutazione dei costi senza entrare nello storico del modello mensile. Non sono quotazioni live bid/ask né prezzi di esecuzione garantiti. La data del modello e quella dei prezzi sono mostrate nel risultato.

I controlli su documenti, composizioni e condizioni del broker restano applicati alla data attuale e vengono ripetuti giornalmente al primo utilizzo del sito. L’elenco pubblico del broker viene riacquisito quando necessario, prima della scadenza del controllo; non vengono prolungate artificialmente le date dei documenti. Un errore nel prezzo recente blocca la nuova proposta, senza usare silenziosamente i prezzi del modello.

## Funzionamento

Il modello `deployment/monthly-data.yml` viene esportato come `.github/workflows/monthly-data.yml` soltanto nella copia cloud. Non è un workflow attivo del repository pubblico di ricerca.

La programmazione prevista è il giorno **5 di ogni mese alle 07:17 UTC**. Evita il primo giorno del mese, che il motore attuale esclude per le acquisizioni operative. È disponibile anche l’avvio manuale da Actions. GitHub può ritardare un avvio programmato; non è una garanzia sull’orario esatto.

1. Il lavoro verifica le impronte del pacchetto pubblicato e copia soltanto i file dichiarati nel manifest in una cartella separata.
2. Esegue la procedura reale già usata dal sito: elenco del broker, KID, composizioni, prezzi, dati macro e verifiche finali.
3. Esporta esclusivamente le fonti pubbliche necessarie, con le date reali e i percorsi portabili. Scansiona anche il pacchetto risultante per impedire la pubblicazione delle credenziali note.
4. Se tutto è valido, salva la nuova versione nel repository privato. Il normale collegamento GitHub–Streamlit distribuisce il pacchetto.
5. Se l’acquisizione fallisce, il lavoro scade o viene trovato un dato non idoneo, la versione remota precedente resta invariata. I suoi dati possono comunque scadere: non viene prolungata artificialmente la loro validità.

Non vengono archiviati i conti caricati, le proposte personali o i relativi backtest. Questo archivio conserva le fonti del servizio; per gli archivi personali vale la procedura separata in `BACKUP_RESTORE.md`.

## Persistenza e limiti

Le versioni valide rimangono nella cronologia del repository privato, indipendentemente dai file temporanei di Streamlit e dalla scadenza degli artifact di Actions. Si può ripristinare una versione tramite un normale commit di revert; i controlli sulla validità delle sue fonti restano applicati.

Il lavoro usa un runner Linux standard, ha un limite di 45 minuti, non crea cache o artifact di Actions e impedisce l’esecuzione contemporanea di due aggiornamenti. L’esecuzione usa le risorse incluse nel piano GitHub; la disponibilità gratuita dipende dalla quota residua dell’account. Non vengono acquistate risorse aggiuntive né modificati i limiti di spesa.

I dati possono far crescere la cronologia Git: ogni file è limitato a 95 MB e il pacchetto a 250 MB. Questa soluzione è adatta al prototipo; volumi maggiori richiederanno un archivio dedicato. La pagina pubblica mostra la data dell’ultimo aggiornamento verificato e non espone comandi di acquisizione. Il gestore può avviare il lavoro manualmente da GitHub Actions: gli snapshot pubblicati da questa procedura rimangono persistenti.

## Comandi locali

Dal repository principale, per verificare isolamento, mancata pubblicazione su errore e protezione delle credenziali:

```bash
.venv/bin/python -m unittest discover -s tests -p test_monthly_refresh.py
.venv/bin/python -m unittest discover -s tests -p test_recent_quotes.py
```

Per leggere la ricevuta dell’ultimo snapshot automatico di una copia cloud:

```bash
.venv/bin/python -m src.operations.monthly_refresh status --root /percorso/copia-cloud
```

Prima della prima pubblicazione riuscita è normale leggere `not_yet_published`. La ricevuta descrive l’ultimo snapshot automatico; non certifica che un vecchio documento sia ancora valido oggi.

Per preparare una release locale senza pubblicarla, con `FRED_API_KEY` già nell’ambiente e un interprete con il provider configurato:

```bash
.venv/bin/python -m src.operations.monthly_refresh create \
  --root /percorso/copia-cloud \
  --market-python /percorso/ambiente-provider/bin/python \
  --output /percorso/nuova-release
```

La destinazione deve essere nuova ed esterna alla copia cloud. L’operazione non modifica il pacchetto sorgente e non esegue un push.

Fonti: [programmazione GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows), [Secrets](https://docs.github.com/en/actions/concepts/security/secrets), [quote e fatturazione](https://docs.github.com/en/billing/concepts/product-billing/github-actions).
