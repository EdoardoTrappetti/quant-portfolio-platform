# Aggiornamento mensile e conservazione dei dati pubblici

## Stato

Il codice e il modello di lavoro automatico sono predisposti. Il lavoro rimane disattivato finché non viene impostata la variabile `MONTHLY_DATA_ENABLED=true` nel repository **privato** di distribuzione e configurato il Secret `FRED_API_KEY` per GitHub Actions. La chiave già presente su Streamlit non viene copiata automaticamente a un altro servizio.

La scelta tra prezzi mensili di riferimento e prezzi recenti per gli importi deve precedere l’attivazione. I controlli attuali sulla freschezza restano rigorosi: programmare un download mensile, da solo, non rende idonei prezzi vecchi per una proposta corrente.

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

I dati possono far crescere la cronologia Git: ogni file è limitato a 95 MB e il pacchetto a 250 MB. Questa soluzione è adatta al prototipo; volumi maggiori richiederanno un archivio dedicato. Il salvataggio dei dati dal pulsante del sito continua a essere locale al server: questa procedura rende persistenti gli snapshot pubblicati dal lavoro automatico.

## Comandi locali

Dal repository principale, per verificare isolamento, mancata pubblicazione su errore e protezione delle credenziali:

```bash
.venv/bin/python -m unittest discover -s tests -p test_monthly_refresh.py
```

Per leggere la ricevuta dell’ultimo snapshot automatico di una copia cloud:

```bash
.venv/bin/python -m src.operations.monthly_refresh status --root /percorso/copia-cloud
```

Prima dell’attivazione è normale leggere `not_yet_published`.

Per preparare una release locale senza pubblicarla, con `FRED_API_KEY` già nell’ambiente e un interprete con il provider configurato:

```bash
.venv/bin/python -m src.operations.monthly_refresh create \
  --root /percorso/copia-cloud \
  --market-python /percorso/ambiente-provider/bin/python \
  --output /percorso/nuova-release
```

La destinazione deve essere nuova ed esterna alla copia cloud. L’operazione non modifica il pacchetto sorgente e non esegue un push.

Fonti: [programmazione GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows), [Secrets](https://docs.github.com/en/actions/concepts/security/secrets), [quote e fatturazione](https://docs.github.com/en/billing/concepts/product-billing/github-actions).
