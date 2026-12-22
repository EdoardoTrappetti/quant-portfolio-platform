import os
import requests
import pandas as pd

from pathlib import Path
from dotenv import load_dotenv


# ==========================================
# CONFIGURAZIONE
# ==========================================

load_dotenv()

API_KEY = os.getenv("FRED_API_KEY")

if not API_KEY:
    raise ValueError("FRED_API_KEY non trovata nel file .env")

BASE_URL = "https://api.stlouisfed.org/fred/series/observations"

START_DATE = "2000-01-01"

RAW_DIR = Path("data/raw")
RAW_DIR.mkdir(parents=True, exist_ok=True)


# ==========================================
# VARIABILI MACROECONOMICHE FRED
# ==========================================

fred_series = {
    "WTI": "DCOILWTICO",
    "GAS": "MHHNGSP",
    "ENERGY_CPI": "CPIENGSL",
    "FIN_STRESS": "STLFSI4",
    "BANK_LENDING": "DRTSCILM"
}


# ==========================================
# FUNZIONE DOWNLOAD FRED
# ==========================================

def download_fred_series(series_id, start_date):

    params = {
        "series_id": series_id,
        "api_key": API_KEY,
        "file_type": "json",
        "observation_start": start_date
    }

    response = requests.get(
        BASE_URL,
        params=params,
        timeout=30
    )

    response.raise_for_status()

    data = response.json()

    observations = data["observations"]

    df = pd.DataFrame(observations)

    df = df[["date", "value"]].copy()

    df["date"] = pd.to_datetime(df["date"])

    df["value"] = pd.to_numeric(
        df["value"],
        errors="coerce"
    )

    df = df.set_index("date")

    df = df.sort_index()

    return df["value"]


# ==========================================
# DOWNLOAD DI TUTTE LE SERIE
# ==========================================

def download_macro_data():

    macro_data = {}

    for name, series_id in fred_series.items():

        print(f"Downloading {name}...")

        macro_data[name] = download_fred_series(
            series_id,
            START_DATE
        )

    # Costruzione DataFrame
    macro_df = pd.DataFrame(macro_data)

    macro_df = macro_df.sort_index()

    return macro_df


# ==========================================
# ESECUZIONE
# ==========================================

if __name__ == "__main__":

    macro_df = download_macro_data()

    print("\nMACRO DATA:")
    print(macro_df.tail())

    print("\nDIMENSIONI:")
    print(macro_df.shape)

    print("\nVALORI MANCANTI:")
    print(macro_df.isna().sum())

    # Salvataggio
    output_path = RAW_DIR / "macro_fred.csv"

    macro_df.to_csv(output_path, index=True)

    print(f"\nDataset salvato in: {output_path}")