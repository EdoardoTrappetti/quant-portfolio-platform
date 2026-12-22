from pathlib import Path

import pandas as pd
import yfinance as yf


BASE_DIR = Path(__file__).resolve().parents[2]

OUTPUT_DIR = (
    BASE_DIR / "data" / "processed" / "etf" / "corporate_actions"
)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

TICKERS = ["SXR8.DE", "SXRV.DE"]

START_DATE = "2010-10-01"
END_DATE = "2010-12-01"


def inspect_corporate_actions():

    print("\n" + "=" * 60)
    print("ETF CORPORATE ACTIONS VALIDATION")
    print("=" * 60)

    for ticker in TICKERS:

        print(f"\n{'-' * 60}")
        print(f"ETF: {ticker}")
        print("-" * 60)

        instrument = yf.Ticker(ticker)

        history = instrument.history(
            start=START_DATE,
            end=END_DATE,
            auto_adjust=False,
            actions=True
        )

        if history.empty:
            print("Nessun dato disponibile.")
            continue

        history.index = pd.to_datetime(
            history.index
        ).tz_localize(None).normalize()

        columns = [
            col for col in [
                "Close",
                "Dividends",
                "Stock Splits"
            ]
            if col in history.columns
        ]

        report = history[columns].copy()

        print("\nPREZZI ED EVENTI:")

        print(
            report.loc[
                "2010-10-25":"2010-11-05"
            ].to_string()
        )

        if "Stock Splits" in report.columns:

            splits = report[
                report["Stock Splits"] != 0
            ]

            print("\nSPLIT REGISTRATI:")

            print(
                splits.to_string()
                if not splits.empty
                else "Nessuno"
            )

        if "Dividends" in report.columns:

            dividends = report[
                report["Dividends"] != 0
            ]

            print("\nDISTRIBUZIONI REGISTRATE:")

            print(
                dividends.to_string()
                if not dividends.empty
                else "Nessuna"
            )

        report.to_csv(
            OUTPUT_DIR / f"{ticker}_corporate_actions.csv"
        )

    print("\nCORPORATE ACTIONS VALIDATION COMPLETATA!")


if __name__ == "__main__":
    inspect_corporate_actions()