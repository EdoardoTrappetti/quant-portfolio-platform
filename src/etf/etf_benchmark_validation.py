import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf


# =====================================================
# CONFIGURATION
# =====================================================

BASE_DIR = Path(__file__).resolve().parents[2]

DB_PATH = BASE_DIR / "data" / "etf" / "etf_database.sqlite"

OUTPUT_DIR = BASE_DIR / "data" / "processed" / "etf" / "benchmark_validation"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

START_DATE = "2010-01-01"

END_DATE = None

TRADING_DAYS = 252

# Soglia diagnostica: 5 punti percentuali
DIVERGENCE_THRESHOLD = 0.05

# Mappatura iniziale: ISIN -> benchmark
# In futuro sarà caricata da una tabella del database.
BENCHMARK_MAPPING = {
    "IE00B5BMR087": {
        "benchmark": "^GSPC",
        "name": "S&P 500",
        "currency": "USD"
    },
    "IE00B53SZB19": {
        "benchmark": "^NDX",
        "name": "NASDAQ 100",
        "currency": "USD"
    }
}

# EURUSD=X indica USD per 1 EUR.
FX_TICKER = "EURUSD=X"


# =====================================================
# DATABASE
# =====================================================

def get_connection():

    conn = sqlite3.connect(DB_PATH)

    conn.execute("PRAGMA foreign_keys = ON")

    return conn


def load_etf_prices(conn):

    query = """
    SELECT
        p.price_date,
        p.adjusted_close,
        l.isin,
        l.yahoo_ticker,
        l.trading_currency

    FROM etf_prices p

    JOIN etf_listings l
        ON p.listing_id = l.listing_id

    WHERE l.active = 1
      AND p.adjusted_close IS NOT NULL

    ORDER BY p.price_date
    """

    df = pd.read_sql_query(query, conn)

    if df.empty:
        raise ValueError("Nessun prezzo ETF disponibile.")

    df["price_date"] = pd.to_datetime(df["price_date"])

    return df


# =====================================================
# YAHOO FINANCE
# =====================================================

def download_adjusted_close(ticker, start, end=None):

    data = yf.download(
        ticker,
        start=start,
        end=end,
        auto_adjust=False,
        progress=False,
        threads=False
    )

    if data.empty:
        raise ValueError(
            f"Nessun dato disponibile per {ticker}"
        )

    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)

    if "Adj Close" in data.columns:
        prices = data["Adj Close"]
    else:
        prices = data["Close"]

    prices = pd.to_numeric(prices, errors="coerce")

    prices.index = pd.to_datetime(prices.index).normalize()

    prices = prices.sort_index()

    return prices


# =====================================================
# BENCHMARK IN EUR
# =====================================================

def build_benchmark_eur(benchmark_usd, eurusd):

    """
    Conversione di un indice espresso in USD
    in un indice espresso in EUR.

    Benchmark_EUR = Benchmark_USD / EURUSD
    """

    combined = pd.concat(
        [
            benchmark_usd.rename("benchmark_usd"),
            eurusd.rename("eurusd")
        ],
        axis=1
    )

    # Allineamento conservativo:
    # utilizziamo soltanto date con entrambe le quotazioni.
    combined = combined.dropna()

    combined = combined[
        (combined["benchmark_usd"] > 0)
        & (combined["eurusd"] > 0)
    ]

    benchmark_eur = (
        combined["benchmark_usd"] / combined["eurusd"]
    )

    benchmark_eur.name = "benchmark_eur"

    return benchmark_eur


# =====================================================
# METRICS
# =====================================================

def calculate_metrics(comparison):

    etf_returns = comparison["etf_return"]
    benchmark_returns = comparison["benchmark_return"]

    difference = etf_returns - benchmark_returns

    correlation = etf_returns.corr(benchmark_returns)

    tracking_error = (
        difference.std() * np.sqrt(TRADING_DAYS)
    )

    mean_daily_difference = difference.mean()

    annualized_difference = (
        mean_daily_difference * TRADING_DAYS
    )

    if benchmark_returns.var() > 0:

        beta = (
            etf_returns.cov(benchmark_returns)
            / benchmark_returns.var()
        )

    else:
        beta = np.nan

    alpha_daily = (
        etf_returns.mean()
        - beta * benchmark_returns.mean()
    )

    alpha_annual = alpha_daily * TRADING_DAYS

    return {
        "observations": len(comparison),
        "correlation": correlation,
        "tracking_error": tracking_error,
        "annualized_mean_difference": annualized_difference,
        "beta": beta,
        "alpha_annual": alpha_annual,
        "max_absolute_daily_difference": difference.abs().max(),
        "anomalies": int(
            (difference.abs() > DIVERGENCE_THRESHOLD).sum()
        )
    }


# =====================================================
# VALIDATION
# =====================================================

def validate_etf(
    isin,
    etf_data,
    benchmark_data,
    fx_data,
    benchmark_info
):

    etf = etf_data[
        etf_data["isin"] == isin
    ].copy()

    if etf.empty:
        print(f"Nessun dato per ISIN: {isin}")
        return None

    if etf["yahoo_ticker"].nunique() != 1:
        raise ValueError(
            f"Più listing per {isin}: selezione necessaria."
        )

    if not (etf["trading_currency"] == "EUR").all():
        raise ValueError(
            f"Valuta diversa da EUR per {isin}."
        )

    ticker = etf["yahoo_ticker"].iloc[0]

    etf_prices = (
        etf.set_index("price_date")["adjusted_close"]
        .astype(float)
        .sort_index()
    )

    if etf_prices.index.has_duplicates:
        raise ValueError(
            f"Date duplicate per {ticker}."
        )

    benchmark_eur = build_benchmark_eur(
        benchmark_data,
        fx_data
    )

    # Rendimenti calcolati prima dell'allineamento:
    # evita rendimenti artificiali su intervalli lunghi
    # introdotti da un dropna preliminare.
    etf_returns = etf_prices.pct_change(fill_method=None)

    benchmark_returns = benchmark_eur.pct_change(
        fill_method=None
    )

    comparison = pd.concat(
        [
            etf_returns.rename("etf_return"),
            benchmark_returns.rename("benchmark_return")
        ],
        axis=1
    ).dropna()

    if comparison.empty:
        print(f"Nessuna data comune per {ticker}.")
        return None

    comparison["difference"] = (
        comparison["etf_return"]
        - comparison["benchmark_return"]
    )

    comparison["absolute_difference"] = (
        comparison["difference"].abs()
    )

    comparison["anomaly"] = (
        comparison["absolute_difference"]
        > DIVERGENCE_THRESHOLD
    )

    metrics = calculate_metrics(comparison)

    metrics.update({
        "isin": isin,
        "etf_ticker": ticker,
        "benchmark_ticker": benchmark_info["benchmark"],
        "benchmark_name": benchmark_info["name"]
    })

    comparison.index.name = "date"

    comparison.to_csv(
        OUTPUT_DIR / f"{ticker}_comparison.csv"
    )

    anomalies = comparison[
        comparison["anomaly"]
    ].copy()

    anomalies.to_csv(
        OUTPUT_DIR / f"{ticker}_anomalies.csv"
    )

    print("\n" + "-" * 60)
    print(f"ETF: {ticker}")
    print(f"BENCHMARK: {benchmark_info['name']}")
    print("-" * 60)

    print(f"Osservazioni comuni: {metrics['observations']}")
    print(f"Correlazione: {metrics['correlation']:.4f}")
    print(f"Tracking Error: {metrics['tracking_error']:.2%}")
    print(f"Beta: {metrics['beta']:.4f}")
    print(f"Alpha annualizzato: {metrics['alpha_annual']:.2%}")
    print(f"Anomalie rilevate: {metrics['anomalies']}")

    if not anomalies.empty:

        print("\nPRINCIPALI ANOMALIE:")

        print(
            anomalies.sort_values(
                "absolute_difference",
                ascending=False
            ).head(10).to_string()
        )

    return metrics


# =====================================================
# MAIN
# =====================================================

def run_benchmark_validation():

    print("\n" + "=" * 60)
    print("ETF BENCHMARK VALIDATION")
    print("=" * 60)

    conn = get_connection()

    try:
        etf_data = load_etf_prices(conn)
    finally:
        conn.close()

    print("\nDownload benchmark...")

    fx_data = download_adjusted_close(
        FX_TICKER,
        START_DATE,
        END_DATE
    )

    results = []

    for isin, info in BENCHMARK_MAPPING.items():

        try:

            benchmark_data = download_adjusted_close(
                info["benchmark"],
                START_DATE,
                END_DATE
            )

            metrics = validate_etf(
                isin=isin,
                etf_data=etf_data,
                benchmark_data=benchmark_data,
                fx_data=fx_data,
                benchmark_info=info
            )

            if metrics is not None:
                results.append(metrics)

        except Exception as exc:
            print(
                f"\nERRORE nella validazione di {isin}: {exc}"
            )

    if not results:
        raise RuntimeError(
            "Nessun ETF validato. Controllare download e ticker."
        )

    report = pd.DataFrame(results)

    report.to_csv(
        OUTPUT_DIR / "benchmark_validation_report.csv",
        index=False
    )

    print("\n" + "=" * 60)
    print("REPORT FINALE")
    print("=" * 60)

    columns = [
        "etf_ticker",
        "benchmark_ticker",
        "observations",
        "correlation",
        "tracking_error",
        "beta",
        "anomalies"
    ]

    print(report[columns].to_string(index=False))

    print("\nFile salvati in:")
    print(OUTPUT_DIR)

    print("\nBENCHMARK VALIDATION COMPLETATA!")


if __name__ == "__main__":

    run_benchmark_validation()