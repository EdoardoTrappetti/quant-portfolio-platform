# Controlli automatici settimanali dei broker

Il modello e i dati macro restano mensili. Tariffe e liste ETF dei cinque broker
hanno un processo indipendente in `deployment/weekly-brokers.yml`, installato
come `.github/workflows/weekly-brokers.yml` solo nel repository privato cloud.
Non richiede la chiave FRED, il Mac acceso o un intervento da terminale.

- Lunedì 06:27 UTC: controllo settimanale.
- Gli altri giorni allo stesso orario: verifica rapida della scadenza; esecuzione
  completa solo se ci sono fonti da riprovare o un controllo scaduto.
- Tre tentativi per fonte, con attese progressive e acquisizione concorrente
  limitata. Origini e redirect consentiti solo sui domini ufficiali previsti.
- Documenti conservati per hash, stato pubblico in
  `config/broker_refresh_status.json`; data positiva rinnovata solo dopo parsing.
- Timeout: evidenza precedente ancora valida conservata; errore di formato:
  piano interessato sospeso. Nessuna estensione artificiale della validità.
- Release isolata, verifica offline, pubblicazione senza force-push. Lo stesso
  gruppo di concorrenza del processo mensile impedisce pubblicazioni simultanee.
- Unica issue privata per gli avvisi, chiusa automaticamente al recupero.

Sul sito basta scegliere il broker: appare l'ultimo controllo e, in caso di
problemi, un avviso con il prossimo tentativo. Non c'è un pulsante pubblico che
avvii processi pesanti o modifichi i tariffari.

## Controlli facoltativi da terminale

```bash
# Leggere lo stato salvato, senza effettuare aggiornamenti
.venv/bin/python -m src.operations.weekly_broker_refresh status

# Test
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 LOKY_MAX_CPU_COUNT=1 \
  .venv/bin/python -m unittest discover -s tests -p 'test_*.py'
```

Il controllo può anche essere avviato da GitHub: Actions → Weekly verified broker
tariffs and ETF lists → Run workflow. È un comando web facoltativo: la pianificazione
ordinaria è automatica. `MONTHLY_DATA_ENABLED=true`, già attivo, abilita anche
questo lavoro nel repository privato. Per fermare le automazioni si può disabilitare
il singolo workflow dall'interfaccia GitHub.

## Limiti dichiarati

I controlli coprono i piani e le sedi simulati. Una lista pubblica non certifica
l'accessibilità nel singolo conto, le frazioni, i lotti o le quotazioni eseguibili.
Le fonti che richiedono un login restano da confermare nel conto: non raccogliamo
credenziali. L'indisponibilità persistente o il cambio di struttura di una fonte
possono richiedere manutenzione, segnalata dal sito e dall'issue privata.
GitHub può ritardare gli orari dei lavori pianificati; il sito rileva controlli
in ritardo. Nessuna promessa di aggiornamento possibile se il servizio cloud o
GitHub è indisponibile.
