import sqlite3
import time

from datetime import timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf


# =====================================================
# CONFIGURATION
# =====================================================

BASE_DIR = Path(__file__).resolve().parents[2]

DB_PATH = BASE_DIR / "data" / "etf" / "etf_database.sqlite"

START_DATE = "2000-01-01"

REQUEST_DELAY = 1
OVERLAP_DAYS = 7

DATA_SOURCE = "Yahoo Finance"


# =====================================================
# DATABASE
# =====================================================

def get_connection():

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")

    return conn


def get_active_listings(conn):

    query = """
    SELECT
        listing_id,
        isin,
        ticker,
        exchange,
        trading_currency,
        yahoo_ticker
    FROM etf_listings
    WHERE active = 1
      AND yahoo_ticker IS NOT NULL
      AND TRIM(yahoo_ticker) <> ''
    ORDER BY isin, exchange, ticker
    """

    return pd.read_sql_query(query, conn)


def get_last_price_date(conn, listing_id):

    query = """
    SELECT MAX(price_date)
    FROM etf_prices
    WHERE listing_id = ?
    """

    result = conn.execute(
        query,
        (listing_id,)
    ).fetchone()[0]

    return pd.to_datetime(result) if result else None


# =====================================================
# DOWNLOAD MARKET DATA
# =====================================================

def download_prices(yahoo_ticker, start_date):

    data = yf.download(
        yahoo_ticker,
        start=start_date,
        end=None,
        auto_adjust=False,
        progress=False,
        threads=False
    )

    if data.empty:
        return pd.DataFrame()

    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)

    data = data.reset_index()

    data.columns = [
        str(column).lower().replace(" ", "_")
        for column in data.columns
    ]

    required = [
        "date",
        "close",
        "adj_close",
        "volume"
    ]

    missing = [
        column
        for column in required
        if column not in data.columns
    ]

    if missing:
        raise ValueError(
            f"Colonne mancanti per {yahoo_ticker}: {missing}"
        )

    data = data[required].copy()

    data["date"] = pd.to_datetime(
        data["date"]
    ).dt.date

    data = data.dropna(subset=["close"])

    data = data.sort_values("date")

    return data


# =====================================================
# SAVE PRICES
# =====================================================

def save_prices(conn, listing_id, prices):

    if prices.empty:
        return 0

    query = """
    INSERT INTO etf_prices (
        listing_id,
        price_date,
        close_price,
        adjusted_close,
        volume,
        data_source
    )

    VALUES (?, ?, ?, ?, ?, ?)

    ON CONFLICT(listing_id, price_date)
    DO UPDATE SET

        close_price = excluded.close_price,
        adjusted_close = excluded.adjusted_close,
        volume = excluded.volume,
        data_source = excluded.data_source
    """

    rows = []

    for row in prices.itertuples(index=False):

        rows.append((
            listing_id,
            str(row.date),
            float(row.close),
            float(row.adj_close)
                if pd.notna(row.adj_close)
                else None,
            float(row.volume)
                if pd.notna(row.volume)
                else None,
            DATA_SOURCE
        ))

    conn.executemany(query, rows)
    conn.commit()

    return len(rows)


# =====================================================
# PRICE COVERAGE
# =====================================================

def get_price_coverage(conn):

    query = """
    SELECT
        l.isin,
        l.ticker,
        l.exchange,
        l.trading_currency,
        l.yahoo_ticker,

        MIN(p.price_date) AS first_date,
        MAX(p.price_date) AS last_date,
        COUNT(p.price_date) AS observations

    FROM etf_listings l

    LEFT JOIN etf_prices p
        ON l.listing_id = p.listing_id

    GROUP BY
        l.listing_id,
        l.isin,
        l.ticker,
        l.exchange,
        l.trading_currency,
        l.yahoo_ticker

    ORDER BY l.isin, l.exchange
    """

    return pd.read_sql_query(query, conn)


# =====================================================
# MAIN
# =====================================================

def update_etf_market_data():

    print("\n" + "=" * 60)
    print("ETF MARKET DATA UPDATE")
    print("=" * 60)

    conn = get_connection()

    try:

        listings = get_active_listings(conn)

        print(f"\nLISTING ATTIVI: {len(listings)}")

        if listings.empty:
            print("Nessun listing disponibile.")
            return

        for listing in listings.itertuples(index=False):

            print("\n" + "-" * 60)

            print(f"ISIN: {listing.isin}")
            print(f"TICKER: {listing.yahoo_ticker}")

            last_date = get_last_price_date(
                conn,
                listing.listing_id
            )

            if last_date is None:

                start_date = START_DATE

            else:

                start_date = (
                    last_date - timedelta(days=OVERLAP_DAYS)
                ).strftime("%Y-%m-%d")

            print(f"Download da: {start_date}")

            try:

                prices = download_prices(
                    listing.yahoo_ticker,
                    start_date
                )

                if prices.empty:

                    print(
                        "ATTENZIONE: nessun dato disponibile."
                    )

                    continue

                observations = save_prices(
                    conn,
                    listing.listing_id,
                    prices
                )

                print(
                    f"Osservazioni inserite/aggiornate: "
                    f"{observations}"
                )

                print(
                    f"Periodo: {prices['date'].min()} "
                    f"-> {prices['date'].max()}"
                )

            except Exception as exc:

                print(f"ERRORE: {exc}")

            time.sleep(REQUEST_DELAY)

        coverage = get_price_coverage(conn)

        output_path = (
            BASE_DIR
            / "data"
            / "etf"
            / "etf_price_coverage.csv"
        )

        coverage.to_csv(
            output_path,
            index=False
        )

        print("\n" + "=" * 60)
        print("COPERTURA PREZZI ETF")
        print("=" * 60)

        print(coverage.to_string(index=False))

        print(
            f"\nReport salvato in: {output_path}"
        )

    finally:

        conn.close()

    print("\nETF MARKET DATA UPDATE COMPLETATO!")


if __name__ == "__main__":

    update_etf_market_data()