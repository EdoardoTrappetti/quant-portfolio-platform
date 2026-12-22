import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from currency_engine import (
    convert_prices,
    download_fx_rates,
    FX_MAPPING,
)


# =====================================================
# CONFIGURATION
# =====================================================

BASE_DIR = Path(__file__).resolve().parents[2]

DB_PATH = BASE_DIR / "data" / "etf" / "etf_database.sqlite"

OUTPUT_DIR = BASE_DIR / "data" / "processed" / "portfolio"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

BASE_CURRENCY = "EUR"


# =====================================================
# DATABASE
# =====================================================

def load_etf_data():

    conn = sqlite3.connect(DB_PATH)

    query = """
    SELECT
        p.price_date,
        p.adjusted_close,
        l.listing_id,
        l.isin,
        l.ticker,
        l.exchange,
        l.trading_currency,
        l.yahoo_ticker

    FROM etf_prices p

    JOIN etf_listings l
        ON p.listing_id = l.listing_id

    WHERE l.active = 1

    ORDER BY p.price_date
    """

    try:
        df = pd.read_sql_query(query, conn)
    finally:
        conn.close()

    if df.empty:
        raise ValueError("Nessun dato ETF disponibile.")

    df["price_date"] = pd.to_datetime(
        df["price_date"]
    )

    df["adjusted_close"] = pd.to_numeric(
        df["adjusted_close"],
        errors="coerce"
    )

    return df


# =====================================================
# CURRENCY INTEGRATION
# =====================================================

def build_currency_adjusted_universe():

    print("\n" + "=" * 60)
    print("ETF CURRENCY INTEGRATION")
    print("=" * 60)

    df = load_etf_data()

    print(f"\nOsservazioni caricate: {len(df)}")

    prices_dict = {}

    fx_cache = {}

    listings = df[
        [
            "listing_id",
            "isin",
            "ticker",
            "exchange",
            "trading_currency",
        ]
    ].drop_duplicates()

    for _, listing in listings.iterrows():

        listing_id = listing["listing_id"]

        isin = listing["isin"]

        ticker = listing["ticker"]

        exchange = listing["exchange"]

        currency = listing["trading_currency"]

        asset_id = (
            f"{isin}|{exchange}|{ticker}|{currency}"
        )

        asset_df = df[
            df["listing_id"] == listing_id
        ].copy()

        prices = asset_df.set_index(
            "price_date"
        )["adjusted_close"].sort_index()

        prices = prices.where(
            np.isfinite(prices) & (prices > 0)
        )

        print(
            f"\nETF: {ticker} | "
            f"Valuta: {currency} -> {BASE_CURRENCY}"
        )

        if currency == BASE_CURRENCY:

            converted_prices = prices.copy()

        else:

            pair = (currency, BASE_CURRENCY)

            if pair not in FX_MAPPING:
                print(
                    f"Conversione non disponibile: {pair}"
                )
                continue

            fx_ticker, _ = FX_MAPPING[pair]

            if fx_ticker not in fx_cache:

                fx_cache[fx_ticker] = download_fx_rates(
                    fx_ticker,
                    start=prices.index.min().strftime(
                        "%Y-%m-%d"
                    )
                )

            converted_prices = convert_prices(
                prices=prices,
                source_currency=currency,
                target_currency=BASE_CURRENCY,
                fx_rates=fx_cache[fx_ticker]
            )

        converted_prices.name = asset_id

        prices_dict[asset_id] = converted_prices

    if not prices_dict:
        raise RuntimeError(
            "Nessun ETF convertibile nella valuta base."
        )

    prices_matrix = pd.concat(
        prices_dict.values(),
        axis=1,
        sort=True
    ).sort_index()

    prices_matrix = prices_matrix.loc[
        ~prices_matrix.index.duplicated()
    ]

    returns_matrix = prices_matrix.pct_change(
        fill_method=None
    )

    returns_matrix = returns_matrix.replace(
        [np.inf, -np.inf],
        np.nan
    )

    prices_matrix.index.name = "date"

    returns_matrix.index.name = "date"

    prices_path = (
        OUTPUT_DIR / "etf_prices_base_currency.csv"
    )

    returns_path = (
        OUTPUT_DIR / "etf_returns_base_currency.csv"
    )

    prices_matrix.to_csv(prices_path)

    returns_matrix.to_csv(returns_path)

    print("\n" + "=" * 60)
    print("RISULTATI")
    print("=" * 60)

    print(f"Valuta base: {BASE_CURRENCY}")

    print(
        f"Dimensioni prezzi: {prices_matrix.shape}"
    )

    print(
        f"Dimensioni rendimenti: {returns_matrix.shape}"
    )

    print("\nOSSERVAZIONI PER ETF:")

    print(
        returns_matrix.count().to_string()
    )

    print("\nFILE SALVATI:")

    print(prices_path)

    print(returns_path)

    print("\nETF CURRENCY INTEGRATION COMPLETATA!")


if __name__ == "__main__":

    build_currency_adjusted_universe()