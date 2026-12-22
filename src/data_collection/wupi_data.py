import os
import requests
import pandas as pd

from dotenv import load_dotenv

# ==========================================
# CONFIGURAZIONE
# ==========================================

load_dotenv()

API_KEY = os.getenv("FRED_API_KEY")

if not API_KEY:
    raise ValueError("FRED_API_KEY non trovata")

url = "https://api.stlouisfed.org/fred/series/observations"

params = {
    "series_id": "WUPI",
    "api_key": API_KEY,
    "file_type": "json",
    "observation_start": "2000-01-01"
}

# ==========================================
# DOWNLOAD
# ==========================================

response = requests.get(
    url,
    params=params,
    timeout=30
)

print("Status Code:", response.status_code)

response.raise_for_status()

data = response.json()

# ==========================================
# COSTRUZIONE DATAFRAME
# ==========================================

wupi_df = pd.DataFrame(data["observations"])

wupi_df = wupi_df[["date", "value"]]

wupi_df["date"] = pd.to_datetime(wupi_df["date"])

wupi_df["value"] = pd.to_numeric(
    wupi_df["value"],
    errors="coerce"
)

wupi_df = wupi_df.rename(
    columns={"value": "WUPI"}
)

wupi_df = wupi_df.set_index("date")

wupi_df = wupi_df.sort_index()

# ==========================================
# RISULTATI
# ==========================================

print("\nWUPI DATA:")
print(wupi_df.tail())

print("\nDIMENSIONI:")
print(wupi_df.shape)

print("\nVALORI MANCANTI:")
print(wupi_df.isna().sum())

print("\nPRIMA OSSERVAZIONE:")
print(wupi_df.index.min())

print("\nULTIMA OSSERVAZIONE:")
print(wupi_df.index.max())

from pathlib import Path

output_dir = Path("data/raw")
output_dir.mkdir(parents=True, exist_ok=True)

wupi_df.to_csv(output_dir / "wupi.csv", index=True)

print("WUPI salvato correttamente!")