# quant-portfolio-platform
Personalized ETF portfolio optimization and investments analytics platform


## Sito online e distribuzione

Il sito dimostrativo è disponibile su [Io Investo](https://io-investo.streamlit.app/).
La copia distribuita su Streamlit Community Cloud è nel repository privato
`quant-portfolio-platform-cloud`; questo repository principale conserva il
codice di sviluppo, i test e la documentazione. Aggiornare questo repository
non aggiorna automaticamente quello del sito.

## Ambiente locale

Usare Python 3.13 e un ambiente virtuale:

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Creare il proprio `.env` usando `.env.example` come modello. Non pubblicare
credenziali, conti o archivi delle proposte. Per il provider OpenBB separato
consultare `requirements-openbb.txt` e [la guida ai dati](src/data_collection/REAL_DATA.md).

I dati completi non sono inclusi nel repository. Per recuperare lo stato del
progetto usare il backup locale o acquisire e verificare nuovamente le fonti.
Il programma non sostituisce dati mancanti con tariffe o rendimenti inventati.

## Test

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
```

## Backup e pubblicazione

- [Backup, verifica e ripristino](BACKUP_RESTORE.md)
- [Distribuzione senza il Mac acceso](CLOUD_DEPLOYMENT.md)
- [Condivisione locale temporanea](SHARING.md)
- [Documentazione del frontend e backend](FRONTEND_BACKEND.md)
- [Validazione del modello](MODEL_VALIDATION.md)

Broker e scelta esatta degli ETF: [tariffe documentate, schede, API e comandi](BROKERS_AND_ETFS.md).
