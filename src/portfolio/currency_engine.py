from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf


# =====================================================
# CONFIGURATION
# =====================================================

BASE_DIR = Path(__file__).resolve().parents[2]

OUTPUT_DIR = BASE_DIR / "data" / "processed" / "currency"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

BASE_CURRENCY = "EUR"

START_DATE = "2000-01-01"

# Yahoo: unità della seconda valuta per una unità della prima
FX_MAPPING = {
    ("USD", "EUR"): ("EURUSD=X", "divide"),
    ("EUR", "USD"): ("EURUSD=X", "multiply"),
}


# =====================================================
# FX DATA
# =====================================================

def download_fx_rates(
    ticker,
    start=START_DATE,
    end=None
):

    df = yf.download(
        ticker,
        start=start,
        end=end,
        auto_adjust=False,
        progress=False,
        threads=False
    )

    if df.empty:
        raise ValueError(
            f"Nessun dato FX disponibile per {ticker}"
        )

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    prices = df["Close"].copy()

    prices.index = pd.to_datetime(
        prices.index
    ).normalize()

    prices = pd.to_numeric(
        prices,
        errors="coerce"
    )

    prices = prices.sort_index()

    prices = prices.where(
        np.isfinite(prices) & (prices > 0)
    )

    return prices.dropna()


# =====================================================
# CURRENCY CONVERSION
# =====================================================

def convert_prices(
    prices,
    source_currency,
    target_currency,
    fx_rates=None
):

    source_currency = source_currency.upper()
    target_currency = target_currency.upper()

    prices = prices.astype(float).sort_index()

    if source_currency == target_currency:
        return prices.copy()

    pair = (source_currency, target_currency)

    if pair not in FX_MAPPING:
        raise ValueError(
            f"Conversione non configurata: {pair}"
        )

    ticker, operation = FX_MAPPING[pair]

    if fx_rates is None:
        fx_rates = download_fx_rates(
            ticker,
            start=prices.index.min().strftime("%Y-%m-%d")
        )

    fx_rates = fx_rates.astype(float).sort_index()

    # Allineamento delle date senza anticipare
    # informazioni future.
    #
    # Non effettuiamo backfill.
    # Limitiamo il forward-fill a tre giorni
    # per evitare l'uso di cambi troppo vecchi.

    aligned_fx = fx_rates.reindex(
        prices.index,
        method="ffill",
        tolerance=pd.Timedelta(days=3)
    )

    if operation == "divide":

        converted = prices / aligned_fx

    elif operation == "multiply":

        converted = prices * aligned_fx

    else:

        raise ValueError(
            f"Operazione FX sconosciuta: {operation}"
        )

    converted.name = (
        f"{prices.name}_{target_currency}"
        if prices.name is not None
        else f"prices_{target_currency}"
    )

    return converted


# =====================================================
# RETURNS
# =====================================================

def calculate_returns(prices):

    returns = prices.pct_change(
        fill_method=None
    )

    return returns.replace(
        [np.inf, -np.inf],
        np.nan
    )


# =====================================================
# TEST
# =====================================================

def main():

    print("\n" + "=" * 60)
    print("CURRENCY ENGINE TEST")
    print("=" * 60)

    ticker = "SPY"

    print(f"\nDownload: {ticker}")

    df = yf.download(
        ticker,
        start="2020-01-01",
        auto_adjust=False,
        progress=False,
        threads=False
    )

    if df.empty:
        raise ValueError("Nessun dato SPY disponibile.")

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    prices_usd = df["Adj Close"].copy()

    prices_usd.index = pd.to_datetime(
        prices_usd.index
    ).normalize()

    prices_usd.name = "SPY"

    fx_rates = download_fx_rates(
        "EURUSD=X",
        start="2020-01-01"
    )

    prices_eur = convert_prices(
        prices=prices_usd,
        source_currency="USD",
        target_currency="EUR",
        fx_rates=fx_rates
    )

    returns_usd = calculate_returns(
        prices_usd
    )

    returns_eur = calculate_returns(
        prices_eur
    )

    comparison = pd.concat(
        [
            prices_usd.rename("price_usd"),
            prices_eur.rename("price_eur"),
            returns_usd.rename("return_usd"),
            returns_eur.rename("return_eur")
        ],
        axis=1,
        sort=True
    )

    comparison.index.name = "date"

    output_path = (
        OUTPUT_DIR / "spy_currency_comparison.csv"
    )

    comparison.to_csv(output_path)

    print("\nULTIME OSSERVAZIONI:")

    print(
        comparison.tail(10).to_string()
    )

    print("\nSTATISTICHE:")

    print(
        comparison[
            ["return_usd", "return_eur"]
        ].describe().to_string()
    )

    print("\nFILE SALVATO:")
    print(output_path)

    print("\nCURRENCY ENGINE COMPLETATO!")


if __name__ == "__main__":

    main()