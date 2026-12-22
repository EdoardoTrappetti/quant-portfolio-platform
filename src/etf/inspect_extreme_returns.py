from pathlib import Path

import pandas as pd


BASE_DIR = Path(__file__).resolve().parents[2]

DATA_DIR = BASE_DIR / "data" / "processed" / "etf"

PRICES_PATH = DATA_DIR / "etf_adjusted_prices.csv"
RETURNS_PATH = DATA_DIR / "etf_daily_returns.csv"

THRESHOLD = 0.20


def inspect_extreme_returns():

    prices = pd.read_csv(
        PRICES_PATH,
        index_col=0,
        parse_dates=True
    )

    returns = pd.read_csv(
        RETURNS_PATH,
        index_col=0,
        parse_dates=True
    )

    print("\n" + "=" * 60)
    print("ETF EXTREME RETURNS ANALYSIS")
    print("=" * 60)

    extreme = returns.abs() > THRESHOLD

    for asset in returns.columns:

        dates = returns.index[extreme[asset]]

        if len(dates) == 0:
            continue

        print("\n" + "-" * 60)
        print(f"ETF: {asset}")
        print("-" * 60)

        for date in dates:

            position = prices.index.get_loc(date)

            start = max(0, position - 3)
            end = min(len(prices), position + 4)

            print(f"\nDATA ANOMALIA: {date.date()}")

            print(
                f"RENDIMENTO: "
                f"{returns.loc[date, asset]:.2%}"
            )

            print("\nPREZZI CIRCOSTANTI:")

            print(
                prices.iloc[start:end][[asset]].to_string()
            )

            print("\nRENDIMENTI CIRCOSTANTI:")

            print(
                returns.iloc[start:end][[asset]].to_string()
            )

    print("\nANALISI COMPLETATA!")


if __name__ == "__main__":

    inspect_extreme_returns()