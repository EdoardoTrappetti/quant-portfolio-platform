import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd


# =====================================================
# CONFIGURATION
# =====================================================

BASE_DIR = Path(__file__).resolve().parents[2]

DB_PATH = BASE_DIR / "data" / "etf" / "etf_database.sqlite"

RETURNS_PATH = (
    BASE_DIR
    / "data"
    / "processed"
    / "portfolio"
    / "etf_returns_base_currency.csv"
)

OUTPUT_DIR = (
    BASE_DIR
    / "data"
    / "processed"
    / "portfolio"
)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

MIN_HISTORY_YEARS = 3
MIN_RETURN_OBSERVATIONS = 700
MIN_COVERAGE = 0.95
EXTREME_RETURN_THRESHOLD = 0.20

REQUIRE_UCITS = True


# =====================================================
# DATABASE
# =====================================================

def load_etf_metadata():

    conn = sqlite3.connect(DB_PATH)

    query = """
    SELECT
        l.listing_id,
        l.isin,
        l.ticker,
        l.exchange,
        l.trading_currency,
        l.active,
        m.fund_name,
        m.asset_class,
        m.ucits

    FROM etf_listings l

    JOIN etf_master m
        ON l.isin = m.isin

    WHERE l.active = 1
    """

    try:
        df = pd.read_sql_query(query, conn)
    finally:
        conn.close()

    df["asset_id"] = (
        df["isin"]
        + "|"
        + df["exchange"]
        + "|"
        + df["ticker"]
        + "|"
        + df["trading_currency"]
    )

    return df


# =====================================================
# RETURNS
# =====================================================

def load_returns():

    if not RETURNS_PATH.exists():
        raise FileNotFoundError(
            f"File rendimenti non trovato: {RETURNS_PATH}"
        )

    returns = pd.read_csv(
        RETURNS_PATH,
        index_col=0,
        parse_dates=True
    )

    returns = returns.sort_index()

    return returns


# =====================================================
# ELIGIBILITY
# =====================================================

def evaluate_investment_universe(
    as_of_date=None
):

    print("\n" + "=" * 60)
    print("ETF INVESTMENT UNIVERSE")
    print("=" * 60)

    metadata = load_etf_metadata()
    returns = load_returns()

    if as_of_date is None:
        as_of_date = returns.index.max()
    else:
        as_of_date = pd.Timestamp(as_of_date)

    returns = returns.loc[
        returns.index <= as_of_date
    ]

    results = []

    for _, etf in metadata.iterrows():

        asset_id = etf["asset_id"]

        if asset_id not in returns.columns:
            continue

        series = returns[asset_id]

        valid = series.dropna()

        if valid.empty:
            continue

        first_date = valid.index.min()
        last_date = valid.index.max()

        history_years = (
            (last_date - first_date).days / 365.25
        )

        observations = len(valid)

        # La copertura è calcolata sulle date
        # della matrice comune comprese tra
        # prima e ultima osservazione dell'ETF.
        relevant_dates = returns.loc[
            (returns.index >= first_date)
            & (returns.index <= last_date)
        ].index

        expected = len(relevant_dates)

        coverage = (
            observations / expected
            if expected > 0
            else 0.0
        )

        extreme_returns = int(
            (valid.abs() > EXTREME_RETURN_THRESHOLD).sum()
        )

        reasons = []

        if REQUIRE_UCITS and etf["ucits"] != 1:
            reasons.append("NOT_UCITS")

        if history_years < MIN_HISTORY_YEARS:
            reasons.append("SHORT_HISTORY")

        if observations < MIN_RETURN_OBSERVATIONS:
            reasons.append("INSUFFICIENT_RETURNS")

        if coverage < MIN_COVERAGE:
            reasons.append("LOW_COVERAGE")

        if extreme_returns > 0:
            reasons.append("EXTREME_RETURNS_REVIEW")

        if not reasons:
            status = "ELIGIBLE"

        elif reasons == ["EXTREME_RETURNS_REVIEW"]:
            status = "REVIEW"

        elif "EXTREME_RETURNS_REVIEW" in reasons:
            status = "REVIEW"

        else:
            status = "INELIGIBLE"

        results.append({
            "asset_id": asset_id,
            "isin": etf["isin"],
            "ticker": etf["ticker"],
            "fund_name": etf["fund_name"],
            "asset_class": etf["asset_class"],
            "ucits": etf["ucits"],
            "first_return_date": first_date.date(),
            "last_return_date": last_date.date(),
            "history_years": round(history_years, 2),
            "observations": observations,
            "coverage": round(coverage, 4),
            "extreme_returns": extreme_returns,
            "status": status,
            "reasons": "|".join(reasons)
        })

    report = pd.DataFrame(results)

    output_path = (
        OUTPUT_DIR / "investment_universe_report.csv"
    )

    report.to_csv(
        output_path,
        index=False
    )

    print(f"\nData valutazione: {as_of_date.date()}")

    print("\nRISULTATI:")

    columns = [
        "ticker",
        "history_years",
        "observations",
        "coverage",
        "extreme_returns",
        "status",
        "reasons"
    ]

    print(
        report[columns].to_string(index=False)
    )

    print("\nRIEPILOGO:")

    print(
        report["status"].value_counts().to_string()
    )

    print("\nFILE SALVATO:")
    print(output_path)

    print("\nINVESTMENT UNIVERSE COMPLETATO!")

    return report


if __name__ == "__main__":

    evaluate_investment_universe()