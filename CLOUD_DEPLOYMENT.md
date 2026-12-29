# Io Investo senza il Mac acceso

Destinazione: Streamlit Community Cloud, piano gratuito. L’app usa un URL fisso `*.streamlit.app`; può sospendersi dopo inattività e risvegliarsi quando viene visitata. Non offre una garanzia di disponibilità continua. Non è necessario acquistare un dominio.

## Preparazione completata

- `app_cloud.py` avvia la stessa applicazione e lo stesso motore del sito locale.
- `cloud_bundle` esporta solo codice, configurazioni e fonti necessarie ai dati verificati; controlla le impronte delle fonti prima della copia.
- Conti caricati, proposte personali, credenziali, tunnel locali, log e archivi di simulazioni dell’utente sono esclusi.
- I percorsi locali vengono resi portabili; i tempi originali delle fonti vengono conservati. La data del caricamento sul cloud non viene usata come data di acquisizione dei documenti.
- Al primo avvio viene installato un ambiente separato per il provider OpenBB e ricontrollata l’idoneità dei dati. Non si azzerano costi mancanti né si eliminano i controlli sulla freschezza.

## Pubblicazione

Da https://share.streamlit.io accedere con GitHub e autorizzare il repository privato di distribuzione `EdoardoTrappetti/quant-portfolio-platform-cloud`.

Creare l’app con:

- Repository: `EdoardoTrappetti/quant-portfolio-platform-cloud`
- Branch: `main`
- Main file path: `app_cloud.py`
- Python: `3.13` nelle impostazioni avanzate
- Nome URL: scegliere un sottodominio disponibile (il nome definitivo non è assegnato finché non viene confermata la creazione).

Nelle impostazioni riservate **Secrets** aggiungere la propria chiave FRED se si vogliono aggiornare le serie macro dal sito:

```toml
FRED_API_KEY = "inserire-la-propria-chiave"
```

Non caricare `.env` o token ngrok su GitHub e non incollarli in chat. La chiave FRED è sufficiente; la copia pubblicabile non usa credenziali ngrok. Per un’app aperta al pubblico cambiare la visibilità dell’app nelle impostazioni di Community Cloud; il repository del codice può rimanere privato.

Al primo avvio l’installazione delle dipendenze del provider e la verifica dei documenti possono richiedere diversi minuti. Controllare i log della piattaforma se l’app non completa la preparazione. I test su macOS non sostituiscono la verifica finale del processo Linux sulla piattaforma.

## Limiti della versione gratuita

È una versione dimostrativa: i file scritti sul server non sono un archivio permanente del conto e possono andare persi dopo ricreazione/redeploy. Scaricare i riepiloghi di interesse. Per un prodotto con utenti e professionisti occorrono login, separazione degli archivi per utente, conservazione controllata, database e backup esterni.

Gli aggiornamenti delle fonti continuano a usare i controlli esistenti: possono essere bloccati da documenti incerti, dati vecchi o errori dei provider. Non si può garantire un servizio commerciale sempre aggiornato con un hosting gratuito e con i soli file temporanei.

## Rigenerare e verificare la copia

Dalla cartella locale `quant-portfolio-platform`:

```bash
.venv/bin/python -m unittest discover -s tests -p test_cloud_deployment.py
.venv/bin/python -m src.operations.cloud_bundle --output /percorso/nuova-cartella-cloud
```

La destinazione deve essere nuova ed esterna al repository. L’esportazione non pubblica nulla automaticamente. Per aggiornare il sito occorre pubblicare intenzionalmente la nuova copia nel repository privato di distribuzione.

Fonti: https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app e https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app.

## Stato dei dati nella pagina pubblica e controlli mobile

La pagina pubblica mostra la data dell’ultimo snapshot verificato, letta dalla ricevuta dell’aggiornamento mensile. Non usa la data di riapertura del sito o dell’ultimo controllo giornaliero. Se la ricevuta manca o non è valida, la data è indicata come non disponibile.

Gli aggiornamenti completi sono gestiti automaticamente da GitHub Actions e possono essere avviati manualmente dal gestore nella scheda Actions del repository privato. Il pulsante pubblico di acquisizione è stato rimosso. Quando i dati non sono idonei, la proposta resta bloccata e un messaggio invita a riprovare più tardi. Il comando “Ricontrolla la disponibilità” compare solo in questa situazione e rilegge lo stato senza avviare download. Se mancano prezzi recenti, il messaggio indica esplicitamente l’indisponibilità dei prezzi.

Dopo modifiche alla configurazione di avvio, riavviare l’app dalle impostazioni di Community Cloud e attendere la preparazione dell’ambiente. Il semplice aggiornamento della scheda non riavvia necessariamente le risorse del server.

La verifica del layout comprende larghezze di 360 e 390 pixel, navigazione e download del riepilogo e dello storico. La legenda dell’allocazione usa una sola colonna per mantenere visibili tutte le voci su schermi stretti. Si tratta di una verifica in browser con dimensioni mobili; non sostituisce una prova fisica su iPhone e Android.

Per ripetere i test locali dell’aggiornamento:

```bash
.venv/bin/python -m unittest discover -s tests -p test_frontend_update.py
```

La procedura per acquisire, verificare e conservare snapshot mensili è descritta in [MONTHLY_DATA.md](MONTHLY_DATA.md). La modalità adottata aggiorna il modello mensilmente e acquisisce separatamente prezzi di chiusura recenti per gli importi. Le impostazioni del lavoro sono nel repository privato; nessuna chiave entra nei file o nei commit.

## Riavvio dopo un aggiornamento grafico

Un aggiornamento del manifesto invalida la preparazione memorizzata. I percorsi JSON e la banca dati del catalogo possono essere già stati adattati dal precedente avvio. Su un’istanza già inizializzata, il runtime recupera soltanto i file JSON/SQLite di `config/` e `data/` dalle copie del commit corrente, e solo quando i loro byte coincidono con l’impronta prevista dal manifesto. Tutti i file vengono verificati prima di qualsiasi ripristino. Codice non verificato, copie iniziali alterate e copie Git non corrispondenti rimangono bloccati.

Il ripristino locale non scarica nuove fonti e non rinnova le date di acquisizione: tempi dei documenti e controlli di disponibilità vengono conservati. A manifesto invariato, l’inizializzazione rimane idempotente e non sovrascrive gli aggiornamenti del runtime.
