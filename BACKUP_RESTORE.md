# Codice su GitHub e backup dei dati

Il repository principale conserva codice, test, configurazioni riutilizzabili e documentazione. I dati finanziari completi, i backtest, i conti caricati, i report delle proposte e le credenziali non vengono pubblicati nel repository pubblico.

La distribuzione del sito resta nel repository privato `quant-portfolio-platform-cloud`. Aggiornare il repository principale non aggiorna automaticamente quello del sito.

## Creare un backup locale

Dalla cartella `quant-portfolio-platform`, scegliere una cartella nuova, esterna al progetto:

```bash
.venv/bin/python -m src.operations.project_backup create --output "$HOME/Documents/Codex/Backups/quant-portfolio-platform/backup-nuovo"
```

Il comando crea:

- `project-backup.tar.gz`: codice, test, documenti, dati, report e risultati dei backtest.
- `manifest.json`: elenco dei file con impronte SHA-256 e riferimento al commit del codice.
- `report.json`: esito della verifica, dimensione e numero di file con credenziali rimosse o esclusi.

Sono esclusi `.env`, i file delle credenziali, i token dei tunnel, gli ambienti Python, `.git`, cache Python e file temporanei di blocco. Le credenziali note presenti in file di testo vengono sostituite con `[REDACTED]`. I file binari che contengono credenziali vengono esclusi e indicati nel manifest, senza modificarli. L’esclusione di un binario può richiedere di riscaricare la relativa fonte al ripristino.

I database SQLite vengono copiati tramite il meccanismo di backup SQLite, includendo i dati già confermati anche se presenti nel WAL. Il backup blocca l’aggiornamento dati della dashboard durante la copia; le altre elaborazioni manuali vanno terminate prima di avviarlo. I file e i database sono verificati singolarmente: non è una transazione unica tra tutte le fonti.

Il backup contiene dati personali quando presenti nei report e nei conti: mantenerlo privato. Non è cifrato. La cartella è accessibile soltanto all’utente locale; copiarla su un disco esterno o in uno spazio di backup privato per proteggerla anche dalla perdita del Mac. GitHub non conserva questo archivio.

## Originali salvati fuori dal progetto

Il backup ordinario comprende la cartella del repository. Per includere file originali in altre cartelle, aggiungere una o più opzioni `--extra-input /percorso/file.csv` al comando di creazione. Sono ammessi soltanto file esplicitamente indicati, con gli stessi controlli sulle credenziali. Nell’archivio si trovano sotto `external_inputs/`; il manifest conserva la corrispondenza con i percorsi originali. Non vengono copiate intere cartelle personali esterne al progetto.

## Verificare un backup

```bash
.venv/bin/python -m src.operations.project_backup verify \
  --archive /percorso/backup/project-backup.tar.gz \
  --manifest /percorso/backup/manifest.json
```

Il controllo verifica sia l’archivio completo sia il contenuto e l’impronta di ogni file, senza estrarre o eseguire il codice.

## Ripristinare su un altro computer

1. Copiare l’intera cartella del backup e verificarne l’integrità.
2. Estrarre l’archivio in una cartella vuota con un programma per archivi o `tar -xzf`.
3. Installare Python 3.13, ricreare l’ambiente e installare `requirements.txt`.
4. Ricreare le credenziali separatamente, usando `.env.example` come modello. I vecchi token non sono nel backup.
5. Per l’ambiente OpenBB separato usare `requirements-openbb.txt`. Copiare `config/frontend_update.example.json` in `config/frontend_update.json` e adattare il percorso dell’interprete.
6. Le fonti conservano le date e i riferimenti originali: i percorsi assoluti del vecchio computer e gli eventuali dati scaduti richiedono una nuova preparazione/verifica. L’estrazione del backup non rende automaticamente attuali i dati.

## Test

```bash
.venv/bin/python -m unittest discover -s tests -p test_project_backup.py
```
