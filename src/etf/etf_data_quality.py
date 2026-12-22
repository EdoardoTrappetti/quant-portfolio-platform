import pandas as pd

from etf_repository import ETFRepository
from etf_validator import validate_isin, validate_currency


def analyze_data_quality():

    repo = ETFRepository()

    try:

        etfs = repo.get_all_etfs()

        listings = repo.get_listings()

    finally:

        repo.close()

    print("\n" + "=" * 60)
    print("ETF DATABASE - DATA QUALITY")
    print("=" * 60)

    print(f"\nNumero ETF: {len(etfs)}")
    print(f"Numero listings: {len(listings)}")

    if etfs.empty:
        print("\nDatabase vuoto.")
        return

    # -------------------------------------------------
    # ISIN VALIDATION
    # -------------------------------------------------

    invalid_isins = etfs[
        ~etfs["isin"].apply(validate_isin)
    ]

    print("\nISIN NON VALIDI:")
    print(len(invalid_isins))

    # -------------------------------------------------
    # MISSING DATA
    # -------------------------------------------------

    missing_data = (
        etfs.isna()
        .sum()
        .sort_values(ascending=False)
    )

    print("\nVALORI MANCANTI PER COLONNA:")
    print(missing_data.to_string())

    # -------------------------------------------------
    # ASSET CLASS DISTRIBUTION
    # -------------------------------------------------

    print("\nDISTRIBUZIONE ASSET CLASS:")

    print(
        etfs["asset_class"]
        .value_counts(dropna=False)
        .to_string()
    )

    # -------------------------------------------------
    # UCITS DISTRIBUTION
    # -------------------------------------------------

    print("\nDISTRIBUZIONE UCITS:")

    print(
        etfs["ucits"]
        .value_counts(dropna=False)
        .to_string()
    )

    # -------------------------------------------------
    # LISTING CURRENCY CHECK
    # -------------------------------------------------

    invalid_currencies = listings[
        ~listings["trading_currency"].apply(
            validate_currency
        )
    ]

    print("\nVALUTE DI NEGOZIAZIONE NON VALIDE:")
    print(len(invalid_currencies))

    print("\nDATA QUALITY COMPLETATO!")


if __name__ == "__main__":

    analyze_data_quality()