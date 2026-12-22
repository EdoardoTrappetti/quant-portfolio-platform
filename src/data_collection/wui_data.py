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
    "series_id": "WUIGLOBALWEIGHTAVG",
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

wui_df = pd.DataFrame(data["observations"])

wui_df = wui_df[["date", "value"]]

wui_df["date"] = pd.to_datetime(wui_df["date"])

wui_df["value"] = pd.to_numeric(
    wui_df["value"],
    errors="coerce"
)

wui_df = wui_df.rename(
    columns={"value": "WUI"}
)

wui_df = wui_df.set_index("date")

wui_df = wui_df.sort_index()

# ==========================================
# RISULTATI
# ==========================================

print("\nWUI DATA:")
print(wui_df.tail())

print("\nDIMENSIONI:")
print(wui_df.shape)

print("\nVALORI MANCANTI:")
print(wui_df.isna().sum())

print("\nPRIMA OSSERVAZIONE:")
print(wui_df.index.min())

print("\nULTIMA OSSERVAZIONE:")
print(wui_df.index.max())

from pathlib import Path

output_dir = Path("data/raw")
output_dir.mkdir(parents=True, exist_ok=True)

wui_df.to_csv(output_dir / "wui.csv", index=True)

print("WUI salvato correttamente!")