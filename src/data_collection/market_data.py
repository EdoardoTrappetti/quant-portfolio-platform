import yfinance as yf
import pandas as pd

from pathlib import Path


# ============================================
# CONFIGURAZIONE
# ============================================

TICKERS = [
    "SPY",
    "QQQ",
    "TLT",
    "GLD",
    "BIL"
]

START_DATE = "2000-01-01"

RAW_DIR = Path("data/raw")

RAW_DIR.mkdir(
    parents=True,
    exist_ok=True
)


# ============================================
# DOWNLOAD PREZZI
# ============================================

print("\nDOWNLOAD DATI FINANZIARI...")

data = yf.download(
    TICKERS,
    start=START_DATE,
    end=None,
    auto_adjust=True,
    progress=False,
    threads=False
)

if data.empty:
    raise RuntimeError(
        "Download fallito: nessun dato ricevuto."
    )

prices = data["Close"].copy()

prices = prices.reindex(
    columns=TICKERS
)

prices = prices.sort_index()


# ============================================
# CONTROLLO DOWNLOAD
# ============================================

print("\nCONTROLLO PREZZI SCARICATI:")

print(
    prices.notna().sum()
)

failed_tickers = prices.columns[
    prices.isna().all()
].tolist()

if failed_tickers:

    raise RuntimeError(
        f"Download fallito per: {failed_tickers}. "
        "Dataset non salvato. Riprovare più tardi."
    )


# ============================================
# COPERTURA TEMPORALE ETF
# ============================================

print("\nCOPERTURA TEMPORALE ETF:")

coverage_summary = []

for ticker in TICKERS:

    valid_prices = prices[ticker].dropna()

    first_date = valid_prices.index.min()

    last_date = valid_prices.index.max()

    n_observations = len(valid_prices)

    coverage_summary.append(
        {
            "Ticker": ticker,
            "First_Date": first_date,
            "Last_Date": last_date,
            "Observations": n_observations
        }
    )

coverage_df = pd.DataFrame(
    coverage_summary
)

print(
    coverage_df.to_string(index=False)
)


# ============================================
# CALCOLO RENDIMENTI COMPLETI
# ============================================

returns = prices.pct_change(
    fill_method=None
)

# Rimuoviamo soltanto le righe completamente vuote
returns = returns.dropna(
    how="all"
)

if returns.empty:
    raise RuntimeError(
        "Il DataFrame dei rendimenti è vuoto."
    )


# ============================================
# RENDIMENTI SU PERIODO COMUNE
# ============================================

returns_common = returns.dropna(
    how="any"
)

if returns_common.empty:
    raise RuntimeError(
        "Nessun periodo comune disponibile "
        "per tutti gli ETF."
    )


# ============================================
# RISULTATI
# ============================================

print("\nULTIMI PREZZI:")
print(
    prices.tail()
)

print("\nULTIMI RENDIMENTI:")
print(
    returns.tail()
)

print("\nDIMENSIONI PREZZI:")
print(
    prices.shape
)

print("\nDIMENSIONI RENDIMENTI COMPLETI:")
print(
    returns.shape
)

print("\nDIMENSIONI RENDIMENTI COMUNI:")
print(
    returns_common.shape
)

print("\nPERIODO RENDIMENTI COMPLETI:")
print(
    returns.index.min(),
    "->",
    returns.index.max()
)

print("\nPERIODO RENDIMENTI COMUNI:")
print(
    returns_common.index.min(),
    "->",
    returns_common.index.max()
)


# ============================================
# SALVATAGGIO
# ============================================

prices.to_csv(
    RAW_DIR / "market_prices.csv"
)

returns.to_csv(
    RAW_DIR / "market_returns.csv"
)

returns_common.to_csv(
    RAW_DIR / "market_returns_common.csv"
)

coverage_df.to_csv(
    RAW_DIR / "market_coverage.csv",
    index=False
)

print("\nDataset finanziari salvati correttamente!")