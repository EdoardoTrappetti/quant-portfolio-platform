# Condivisione del sito dal Mac

Il repository GitHub privato e il sito sono indipendenti. Il sito resta sul Mac: il servizio scelto inoltra le visite da internet. Mac acceso, connesso e senza sospensione sono necessari. Non viene installato alcun avvio automatico.

## Link fisso gratuito con ngrok

È installato il programma ufficiale in `.tools/ngrok` (macOS Apple Silicon, versione 3.39.15, firma del produttore verificata). Serve un account ngrok gratuito: il suo dominio di sviluppo resta uguale dopo gli avvii. Il nome è assegnato da ngrok; non è un dominio personalizzabile.

Una sola volta:

1. Accedere o registrarsi su https://dashboard.ngrok.com/signup e completare l’eventuale verifica email.
2. Aprire https://dashboard.ngrok.com/get-started/your-authtoken.
3. Nel terminale del progetto eseguire:

```bash
.venv/bin/python -m src.operations.share_dashboard setup-ngrok
```

Incollare il proprio authtoken quando viene chiesto e premere Invio. Il testo non sarà visibile. Non inviare il token in chat e non inserirlo nel codice o nella cronologia del terminale. La configurazione è salvata in `.local_share/ngrok.yml` con permessi di lettura/scrittura riservati all’utente; non viene salvata in Git. Questo controllo valida il formato della configurazione: l’autenticazione viene verificata soltanto all’avvio del collegamento.

Per accendere il sito con il link fisso:

```bash
.venv/bin/python -m src.operations.share_dashboard start --public
```

Dopo `setup-ngrok`, questo comando usa automaticamente ngrok. Stampa il vero indirizzo assegnato dall’account alla prima connessione. Non è possibile assegnare l’indirizzo senza collegare l’account. Una condivisione Cloudflare già attiva viene sostituita al primo avvio ngrok, dopo il controllo dei prerequisiti.

Per spegnere il collegamento o recuperare l’indirizzo:

```bash
.venv/bin/python -m src.operations.share_dashboard stop
.venv/bin/python -m src.operations.share_dashboard status
```

`stop` chiude il tunnel e solo l’istanza del sito eventualmente avviata dal comando. Se l’app era già attiva autonomamente, resta disponibile in locale. Non interviene su Raven o altri progetti. L’indirizzo ngrok rimane in `.local_share/settings.json` anche dopo lo stop. Un avvio che restituisce un indirizzo diverso da quello salvato viene interrotto per evitare di condividere silenziosamente un link differente: verificare di usare lo stesso account.

Il sito è pubblico senza codici email: chiunque conosca l’indirizzo può aprirlo mentre è attivo. Ngrok inoltra il traffico. La cattura locale delle richieste e l’interfaccia di ispezione sono disattivate. Restano attive le protezioni CORS/XSRF del sito e la verifica dei certificati. Nessun programma viene eseguito automaticamente quando si accende il Mac.

Il piano gratuito ha limiti di traffico e richieste. Può mostrare una pagina introduttiva di ngrok prima del sito. Non è un servizio di hosting permanente: spegnendo il Mac o il tunnel la dashboard non è raggiungibile. Le condizioni del servizio e la disponibilità del dominio dipendono dall’account ngrok.

## Cloudflare temporaneo, come alternativa esplicita

```bash
.venv/bin/python -m src.operations.share_dashboard start --public --provider cloudflare
```

Il dominio `trycloudflare.com` può cambiare ad ogni avvio. Per proteggere questa modalità con email autorizzate:

```bash
.venv/bin/python -m src.operations.share_dashboard start --provider cloudflare --email nome@example.com
```

La protezione tramite email non viene applicata alla modalità ngrok. Non viene mai eliminata silenziosamente quando si cambia servizio.

## File e test

`.tools/` e `.local_share/` sono ignorate da Git. Nessun token è presente nei comandi dei processi, nello stato o nei messaggi del comando. Stato, configurazione riservata e log sono locali. Non pubblicare questi file.

```bash
.venv/bin/python -m unittest discover -s tests -p test_share_dashboard.py
```

Fonti ufficiali:

- https://ngrok.com/docs/gateway/endpoints/agent-cli-quickstart
- https://ngrok.com/docs/gateway/domains/index
- https://ngrok.com/pricing
- https://ngrok.com/docs/faq/is-ngrok-a-virus
- https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/
