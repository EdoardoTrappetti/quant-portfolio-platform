import os
import requests

from dotenv import load_dotenv

# Carica le variabili dal file .env
load_dotenv()

# Recupera la chiave API
API_KEY = os.getenv("FRED_API_KEY")

if not API_KEY:
    raise ValueError("FRED_API_KEY non trovata nel file .env")

# Endpoint API FRED
url = "https://api.stlouisfed.org/fred/series/observations"

# Parametri della richiesta
params = {
    "series_id": "DGS10",
    "api_key": API_KEY,
    "file_type": "json",
    "observation_start": "2026-01-01"
}

# Richiesta HTTP
response = requests.get(url, params=params, timeout=30)

print("Status Code:", response.status_code)

# Solleva un errore se la richiesta non è riuscita
response.raise_for_status()

# Conversione JSON -> dizionario Python
data = response.json()

# Estrazione delle osservazioni
observations = data["observations"]

# Visualizzazione delle ultime cinque osservazioni
for obs in observations[-5:]:
    print(obs["date"], obs["value"])