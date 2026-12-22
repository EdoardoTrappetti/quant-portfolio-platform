import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd


# =====================================================
# CONFIGURATION
# =====================================================

BASE_DIR = Path(__file__).resolve().parents[2]

DB_PATH = BASE_DIR / "data" / "etf" / "etf_database.sqlite"

OUTPUT_DIR = BASE_DIR / "data" / "processed" / "etf"

OUTPUT_DIR.mkdir(
    parents=True,
    exist_ok=True
)

PRICES_OUTPUT = OUTPUT_DIR / "etf_adjusted_prices.csv"
RETURNS_OUTPUT = OUTPUT_DIR / "etf_daily_returns.csv"
QUALITY_OUTPUT = OUTPUT_DIR / "etf_returns_quality.csv"

# Soglia diagnostica: non elimina automaticamente i dati.
EXTREME_RETURN_THRESHOLD = 0.20


# =====================================================
# DATABASE
# =====================================================

def get_connection():

    conn = sqlite3.connect(DB_PATH)

    conn.execute("PRAGMA foreign_keys = ON")

    return conn


# =====================================================
# LOAD ETF PRICES
# =====================================================

def load_etf_prices(conn):

    """
    Carica i prezzi rettificati degli ETF attivi.

    La selezione degli strumenti avviene
    automaticamente dal database.
    """

    query = """
    SELECT
        p.price_date,
        p.adjusted_close,
        p.close_price,
        p.listing_id,

        l.isin,
        l.ticker,
        l.exchange,
        l.trading_currency,
        l.yahoo_ticker

    FROM etf_prices p

    JOIN etf_listings l
        ON p.listing_id = l.listing_id

    WHERE l.active = 1

    ORDER BY
        p.price_date,
        p.listing_id
    """

    df = pd.read_sql_query(
        query,
        conn
    )

    if df.empty:
        raise ValueError(
            "Nessun prezzo ETF disponibile nel database."
        )

    df["price_date"] = pd.to_datetime(
        df["price_date"],
        errors="coerce"
    )

    df["adjusted_close"] = pd.to_numeric(
        df["adjusted_close"],
        errors="coerce"
    )

    df["close_price"] = pd.to_numeric(
        df["close_price"],
        errors="coerce"
    )

    return df


# =====================================================
# BUILD PRICE MATRIX
# =====================================================

def build_price_matrix(df):

    """
    Costruisce una matrice:

    date | ETF_1 | ETF_2 | ... | ETF_N

    Ogni colonna rappresenta una specifica
    linea di negoziazione.
    """

    df = df.copy()

    # Identificativo univoco della linea di negoziazione.
    # Non dipende dalla convenzione di naming del provider.
    df["asset_id"] = (
        df["isin"].astype(str)
        + "|"
        + df["exchange"].astype(str)
        + "|"
        + df["ticker"].astype(str)
        + "|"
        + df["trading_currency"].astype(str)
    )

    # Controlliamo che ogni asset_id identifichi un solo listing.
    mapping = df[
        ["asset_id", "listing_id"]
    ].drop_duplicates()

    if mapping["asset_id"].duplicated().any():
        raise ValueError(
            "Identificativo asset_id non univoco."
        )

    # Controlliamo che non esistano osservazioni duplicate.
    duplicates = df.duplicated(
        subset=["price_date", "asset_id"]
    )

    if duplicates.any():
        raise ValueError(
            "Sono presenti prezzi duplicati per data e asset."
        )

    # Scartiamo date non interpretabili.
    invalid_dates = df["price_date"].isna().sum()

    if invalid_dates:
        raise ValueError(
            f"Date non valide nel database: {invalid_dates}"
        )

    prices = df.pivot(
        index="price_date",
        columns="asset_id",
        values="adjusted_close"
    )

    prices = prices.sort_index()

    prices.index.name = "date"

    prices.columns.name = None

    # Prezzi nulli o negativi non sono utilizzabili
    # per calcolare rendimenti percentuali.
    prices = prices.where(
        np.isfinite(prices) & (prices > 0)
    )

    return prices


# =====================================================
# CALCULATE RETURNS
# =====================================================

def calculate_returns(prices):

    """
    Calcola i rendimenti giornalieri semplici:

    R_t = P_t / P_(t-1) - 1

    Non vengono riempiti i prezzi mancanti.
    """

    returns = prices.pct_change(
        fill_method=None
    )

    returns = returns.replace(
        [np.inf, -np.inf],
        np.nan
    )

    returns.index.name = "date"

    return returns


# =====================================================
# DATA QUALITY
# =====================================================

def analyze_returns_quality(prices, returns):

    """
    Produce statistiche diagnostiche
    per ogni strumento.
    """

    records = []

    for asset in prices.columns:

        price_series = prices[asset].dropna()

        return_series = returns[asset].dropna()

        if price_series.empty:
            first_date = None
            last_date = None
        else:
            first_date = price_series.index.min().date()
            last_date = price_series.index.max().date()

        extreme_returns = (
            return_series.abs() > EXTREME_RETURN_THRESHOLD
        ).sum()

        records.append({
            "asset_id": asset,
            "first_price_date": first_date,
            "last_price_date": last_date,
            "price_observations": len(price_series),
            "return_observations": len(return_series),
            "missing_returns": returns[asset].isna().sum(),
            "extreme_returns": int(extreme_returns),
            "min_daily_return": (
                return_series.min()
                if not return_series.empty
                else np.nan
            ),
            "max_daily_return": (
                return_series.max()
                if not return_series.empty
                else np.nan
            ),
            "mean_daily_return": (
                return_series.mean()
                if not return_series.empty
                else np.nan
            ),
            "daily_volatility": (
                return_series.std()
                if not return_series.empty
                else np.nan
            )
        })

    quality = pd.DataFrame(records)

    return quality


# =====================================================
# MAIN
# =====================================================

def build_etf_returns():

    print("\n" + "=" * 60)
    print("ETF RETURNS BUILDER")
    print("=" * 60)

    conn = get_connection()

    try:
        raw_prices = load_etf_prices(conn)
    finally:
        conn.close()

    print(
        f"\nOsservazioni caricate dal database: "
        f"{len(raw_prices)}"
    )

    print(
        f"Listing presenti nei prezzi: "
        f"{raw_prices['listing_id'].nunique()}"
    )

    # -------------------------------------------------
    # PRICE MATRIX
    # -------------------------------------------------

    prices = build_price_matrix(raw_prices)

    print("\nMATRICE PREZZI")
    print(f"Dimensioni: {prices.shape}")

    print(
        f"Periodo: {prices.index.min().date()} "
        f"-> {prices.index.max().date()}"
    )

    # -------------------------------------------------
    # RETURNS MATRIX
    # -------------------------------------------------

    returns = calculate_returns(prices)

    print("\nMATRICE RENDIMENTI")
    print(f"Dimensioni: {returns.shape}")

    # -------------------------------------------------
    # QUALITY REPORT
    # -------------------------------------------------

    quality = analyze_returns_quality(
        prices,
        returns
    )

    print("\nCONTROLLO QUALITÀ")

    columns_to_display = [
        "asset_id",
        "price_observations",
        "return_observations",
        "extreme_returns"
    ]

    print(
        quality[columns_to_display].to_string(
            index=False
        )
    )

    # -------------------------------------------------
    # SAVE OUTPUT
    # -------------------------------------------------

    prices.to_csv(
        PRICES_OUTPUT,
        index=True
    )

    returns.to_csv(
        RETURNS_OUTPUT,
        index=True
    )

    quality.to_csv(
        QUALITY_OUTPUT,
        index=False
    )

    print("\nFILE SALVATI:")

    print(PRICES_OUTPUT)
    print(RETURNS_OUTPUT)
    print(QUALITY_OUTPUT)

    print("\nETF RETURNS BUILDER COMPLETATO!")

    return prices, returns, quality


if __name__ == "__main__":

    build_etf_returns()