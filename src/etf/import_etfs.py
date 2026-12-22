import argparse
import subprocess
import sys

import pandas as pd

from pathlib import Path

from etf_repository import ETFRepository
from etf_validator import validate_etf_dataframe


BASE_DIR = Path(__file__).resolve().parents[2]

CSV_PATH = (
    BASE_DIR
    / "data"
    / "etf"
    / "imports"
    / "etf_universe.csv"
)


ETF_COLUMNS = [
    "isin",
    "fund_name",
    "issuer",
    "asset_class",
    "sub_asset_class",
    "benchmark_index",
    "replication_method",
    "distribution_policy",
    "fund_currency",
    "domicile",
    "inception_date",
    "ucits"
]


LISTING_COLUMNS = [
    "isin",
    "ticker",
    "exchange",
    "trading_currency",
    "yahoo_ticker"
]


def clean_value(value):

    if pd.isna(value):
        return None

    if isinstance(value, str):

        value = value.strip()

        if not value:
            return None

    return value


def import_etf_universe():

    print("\n" + "=" * 60)
    print("IMPORTAZIONE ETF UNIVERSE")
    print("=" * 60)

    df = pd.read_csv(
        CSV_PATH,
        dtype=str
    )

    df = df.map(clean_value)

    errors = validate_etf_dataframe(df)

    if not errors.empty:

        print("\nERRORI DI VALIDAZIONE:")
        print(errors.to_string(index=False))

        raise ValueError(
            "Importazione annullata: dati non validi."
        )

    print(f"\nETF DA IMPORTARE: {len(df)}")

    repo = ETFRepository()

    try:

        repo.conn.execute("BEGIN")

        for _, row in df.iterrows():

            etf = {
                column: row.get(column)
                for column in ETF_COLUMNS
            }

            if etf["ucits"] is not None:
                etf["ucits"] = int(etf["ucits"])

            listing = {
                column: row.get(column)
                for column in LISTING_COLUMNS
            }

            listing["active"] = 1

            repo.upsert_etf(etf)

            repo.upsert_listing(listing)

            print(
                f"Importato: {etf['isin']} - "
                f"{etf['fund_name']}"
            )

        repo.conn.commit()
        complete_kids = {
            row[0] for row in repo.conn.execute(
                """SELECT DISTINCT d.isin FROM etf_documents d
                   JOIN etf_costs ongoing ON ongoing.isin = d.isin
                       AND ongoing.valid_from = d.document_date AND ongoing.source = d.source_url
                       AND ongoing.cost_type = 'KID_ONGOING'
                   JOIN etf_costs trades ON trades.isin = d.isin
                       AND trades.valid_from = d.document_date AND trades.source = d.source_url
                       AND trades.cost_type = 'KID_TRANSACTION'
                   WHERE d.document_type = 'PRIIPS_KID' AND d.document_date <= date('now')"""
            )
        }

    except Exception:

        repo.conn.rollback()

        raise

    finally:

        repo.close()

    print("\nIMPORTAZIONE COMPLETATA!")


    return sorted(set(df["isin"]) - complete_kids)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Import ETFs and fetch their official KIDs.")
    parser.add_argument("--skip-kids", action="store_true", help="Import the universe without network access")
    args = parser.parse_args()
    isins = import_etf_universe()
    if isins and not args.skip_kids:
        command = [sys.executable, "-m", "src.etf.etf_cost_collector"]
        for isin in isins:
            command.extend(("--isin", isin))
        result = subprocess.run(command, cwd=BASE_DIR, check=False)
        sys.exit(result.returncode)
