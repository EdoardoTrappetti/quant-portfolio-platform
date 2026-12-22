
from pathlib import Path
import sqlite3
import re

import numpy as np
import pandas as pd
import yfinance as yf


# =====================================================
# CONFIGURATION
# =====================================================

BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data/etf/etf_database.sqlite"

INPUT_PATH = (
    BASE_DIR / "data/processed/portfolio"
    / "etf_returns_base_currency.csv"
)

PRICES_PATH = (
    BASE_DIR / "data/processed/portfolio"
    / "etf_prices_base_currency.csv"
)

OUTPUT_DIR = BASE_DIR / "data/processed/portfolio"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

BASE_CURRENCY = "EUR"

ROLLING_WINDOW = 252
MIN_PERIODS = 60
ROBUST_Z_THRESHOLD = 8.0
ABS_RETURN_THRESHOLD = 0.15
MAD_SCALE = 1.4826

# Evidenze richieste per sospettare un errore
SEVERE_RETURN_THRESHOLD = 0.20
SEVERE_BENCHMARK_GAP = 0.15
BENCHMARK_WINDOW_LIMIT = 0.08

# Coerenza preliminare con il benchmark
BENCHMARK_CONSISTENCY_TOLERANCE = 0.03

# Prezzi consecutivi identici
STALE_PRICE_DAYS = 4

# Mappatura configurabile per famiglie di indici.
# Non contiene ticker ETF o date di anomalie.
# Aggiungere nuove famiglie quando si espande
# il database.
BENCHMARK_RULES = [
    (r"NASDAQ[\s-]*100", "^NDX", "USD"),
    (r"S&P[\s-]*500", "^GSPC", "USD"),
]

# Una serie priva di benchmark riconosciuto
# non può superare la verifica benchmark.


# =====================================================
# DATA LOADING
# =====================================================

def load_returns():
    df = pd.read_csv(
        INPUT_PATH,
        index_col=0,
        parse_dates=True
    )
    df.index = pd.to_datetime(df.index).normalize()
    return df.sort_index().replace(
        [np.inf, -np.inf], np.nan
    )


def load_prices():
    df = pd.read_csv(
        PRICES_PATH,
        index_col=0,
        parse_dates=True
    )
    df.index = pd.to_datetime(df.index).normalize()
    return df.sort_index()


def load_metadata():
    query = """
    SELECT
        l.isin,
        l.ticker,
        l.exchange,
        l.trading_currency,
        l.yahoo_ticker,
        m.benchmark_index
    FROM etf_listings l
    JOIN etf_master m
        ON l.isin = m.isin
    WHERE l.active = 1
    """

    with sqlite3.connect(DB_PATH) as conn:
        df = pd.read_sql_query(query, conn)

    df["asset_id"] = (
        df["isin"].astype(str) + "|"
        + df["exchange"].astype(str) + "|"
        + df["ticker"].astype(str) + "|"
        + df["trading_currency"].astype(str)
    )

    return df.set_index("asset_id")


# =====================================================
# ANOMALY DETECTION
# =====================================================

def detect_anomalies(series):
    historical = series.shift(1)

    median = historical.rolling(
        ROLLING_WINDOW,
        min_periods=MIN_PERIODS
    ).median()

    mad = historical.rolling(
        ROLLING_WINDOW,
        min_periods=MIN_PERIODS
    ).apply(
        lambda x: np.median(
            np.abs(x - np.median(x))
        ),
        raw=True
    )

    sigma = MAD_SCALE * mad

    robust_z = (
        (series - median)
        / sigma.replace(0, np.nan)
    )

    absolute_flag = (
        series.abs() > ABS_RETURN_THRESHOLD
    )

    statistical_flag = (
        robust_z.abs() > ROBUST_Z_THRESHOLD
    )

    flag = (
        absolute_flag | statistical_flag
    ).fillna(False)

    return pd.DataFrame({
        "return": series,
        "robust_z": robust_z,
        "absolute_flag": absolute_flag,
        "statistical_flag": statistical_flag,
        "anomaly_flag": flag
    })


# =====================================================
# STALE PRICE DETECTION
# =====================================================

def count_stale_prices(prices, date):
    """
    Conta i prezzi consecutivi identici
    immediatamente precedenti all'evento.

    Utilizza soltanto dati fino alla data
    precedente, evitando look-ahead.
    """

    historical = prices.loc[
        prices.index < date
    ].dropna()

    if len(historical) < 2:
        return 0

    values = historical.to_numpy()

    last = values[-1]
    count = 1

    for value in values[-2::-1]:
        if np.isclose(
            value, last,
            rtol=0,
            atol=1e-8
        ):
            count += 1
        else:
            break

    return count


# =====================================================
# YAHOO DATA
# =====================================================

def download_history(ticker, start, end):
    try:
        history = yf.Ticker(ticker).history(
            start=start,
            end=end,
            auto_adjust=False,
            actions=True
        )

        if history.empty:
            return pd.DataFrame()

        idx = pd.to_datetime(history.index)

        if idx.tz is not None:
            idx = idx.tz_localize(None)

        history.index = idx.normalize()

        return history.sort_index()

    except Exception as exc:
        print(f"Download fallito {ticker}: {exc}")
        return pd.DataFrame()


# =====================================================
# CORPORATE ACTIONS
# =====================================================

def check_corporate_actions(history, date):
    result = {
        "split": np.nan,
        "dividend": np.nan,
        "action_found": False,
        "action_consistent": False
    }

    if history.empty or date not in history.index:
        return result

    row = history.loc[date]

    split = float(row.get("Stock Splits", 0))
    dividend = float(row.get("Dividends", 0))

    result["split"] = split
    result["dividend"] = dividend

    result["action_found"] = (
        split > 0 or dividend != 0
    )

    if not result["action_found"]:
        return result

    position = history.index.get_loc(date)

    if not isinstance(position, (int, np.integer)):
        return result

    if position == 0:
        return result

    previous = float(
        history["Close"].iloc[position - 1]
    )

    current = float(
        history["Close"].iloc[position]
    )

    if previous <= 0 or current <= 0:
        return result

    split_factor = split if split > 0 else 1.0

    # Controllo di coerenza del rendimento
    # economico, non semplice presenza evento.
    total_return = (
        (current * split_factor + dividend)
        / previous - 1
    )

    # Il controllo è preliminare:
    # l'Adj Close può incorporare rettifiche
    # secondo convenzioni del provider.
    result["action_consistent"] = (
        np.isfinite(total_return)
        and abs(total_return) <= 0.10
    )

    return result


# =====================================================
# BENCHMARK RESOLUTION
# =====================================================

def resolve_benchmark(name):
    if pd.isna(name):
        return None

    normalized = str(name).upper().strip()

    for pattern, ticker, currency in BENCHMARK_RULES:
        if re.search(pattern, normalized):
            return ticker, currency

    return None


def download_benchmark(
    ticker,
    currency,
    start,
    end
):
    history = download_history(ticker, start, end)

    if history.empty:
        return pd.Series(dtype=float)

    column = (
        "Adj Close"
        if "Adj Close" in history.columns
        else "Close"
    )

    prices = history[column].astype(float)

    if currency == "USD" and BASE_CURRENCY == "EUR":
        fx = download_history("EURUSD=X", start, end)

        if fx.empty:
            return pd.Series(dtype=float)

        fx_prices = fx["Close"].astype(float)

        aligned_fx = fx_prices.reindex(
            prices.index,
            method="ffill",
            tolerance=pd.Timedelta(days=3)
        )

        prices = prices / aligned_fx

    elif currency != BASE_CURRENCY:
        # Conversione non configurata:
        # nessuna verifica benchmark possibile.
        return pd.Series(dtype=float)

    return prices.pct_change(fill_method=None)


def benchmark_evidence(
    benchmark_returns,
    date,
    observed_return
):
    result = {
        "benchmark_return": np.nan,
        "benchmark_gap": np.nan,
        "benchmark_window_move": np.nan,
        "benchmark_consistent": False,
        "benchmark_calm": False
    }

    if benchmark_returns.empty:
        return result

    # Finestra di tre osservazioni del benchmark
    # terminante alla data dell'evento.
    # Mitiga, ma non elimina, il problema degli
    # orari di chiusura diversi.
    history = benchmark_returns.loc[
        benchmark_returns.index <= date
    ].dropna()

    if date not in history.index or len(history) < 3:
        return result

    current = float(history.loc[date])

    window = history.tail(3)

    compounded = float(
        (1 + window).prod() - 1
    )

    gap = abs(observed_return - current)

    result["benchmark_return"] = current
    result["benchmark_gap"] = gap
    result["benchmark_window_move"] = compounded

    result["benchmark_consistent"] = (
        gap <= BENCHMARK_CONSISTENCY_TOLERANCE
    )

    result["benchmark_calm"] = (
        abs(compounded) <= BENCHMARK_WINDOW_LIMIT
    )

    return result


# =====================================================
# CLASSIFICATION
# =====================================================

def classify_event(
    observed_return,
    corporate,
    benchmark,
    stale_count
):
    """
    Classificazione prudenziale.

    CONFIRMED_DATA_ERROR non viene assegnato
    automaticamente: richiede una verifica
    indipendente non disponibile qui.
    """

    if corporate["action_found"]:
        if corporate["action_consistent"]:
            return (
                "UNVERIFIED",
                "CORPORATE_ACTION_REQUIRES_RECONCILIATION",
                "KEEP"
            )

        return (
            "UNVERIFIED",
            "CORPORATE_ACTION_NOT_RECONCILED",
            "KEEP"
        )

    if benchmark["benchmark_consistent"]:
        return (
            "EXPLAINED",
            "BENCHMARK_CONSISTENT",
            "KEEP"
        )

    gap = benchmark["benchmark_gap"]

    severe_gap = (
        np.isfinite(gap)
        and gap > SEVERE_BENCHMARK_GAP
    )

    severe_return = (
        abs(observed_return)
        > SEVERE_RETURN_THRESHOLD
    )

    stale_signal = (
        stale_count >= STALE_PRICE_DAYS
    )

    # Due percorsi di sospetto:
    # A) salto estremo + discrepanza estrema;
    # B) prezzi stantii + discrepanza estrema.
    #
    # Serve sempre un benchmark disponibile
    # e relativamente stabile nella finestra.
    suspected_error = (
        severe_gap
        and benchmark["benchmark_calm"]
        and (severe_return or stale_signal)
    )

    if suspected_error:
        return (
            "SUSPECTED_DATA_ERROR",
            "SEVERE_UNEXPLAINED_BENCHMARK_DIVERGENCE",
            "QUARANTINE"
        )

    return (
        "UNVERIFIED",
        "INSUFFICIENT_EVIDENCE",
        "KEEP"
    )


# =====================================================
# MAIN PIPELINE
# =====================================================

def validate_returns():
    print("\n" + "=" * 60)
    print("ETF DATA QUALITY VALIDATION")
    print("=" * 60)

    returns = load_returns()
    prices = load_prices()
    metadata = load_metadata()

    validated = returns.copy()

    records = []
    history_cache = {}
    benchmark_cache = {}

    start = (
        returns.index.min() - pd.Timedelta(days=10)
    ).strftime("%Y-%m-%d")

    end = (
        returns.index.max() + pd.Timedelta(days=3)
    ).strftime("%Y-%m-%d")

    for asset_id in returns.columns:
        print(f"\nAnalisi: {asset_id}")

        detection = detect_anomalies(
            returns[asset_id]
        )

        anomalies = detection.loc[
            detection["anomaly_flag"]
        ]

        print(f"Anomalie rilevate: {len(anomalies)}")

        if anomalies.empty:
            continue

        if asset_id in metadata.index:
            info = metadata.loc[asset_id]

            yahoo_ticker = info["yahoo_ticker"]
            benchmark_info = resolve_benchmark(
                info["benchmark_index"]
            )
        else:
            yahoo_ticker = None
            benchmark_info = None

        if (
            isinstance(yahoo_ticker, str)
            and yahoo_ticker
        ):
            if yahoo_ticker not in history_cache:
                history_cache[yahoo_ticker] = (
                    download_history(
                        yahoo_ticker, start, end
                    )
                )

            history = history_cache[yahoo_ticker]
        else:
            history = pd.DataFrame()

        benchmark_returns = pd.Series(dtype=float)
        benchmark_ticker = None

        if benchmark_info is not None:
            benchmark_ticker, benchmark_currency = (
                benchmark_info
            )

            cache_key = (
                benchmark_ticker,
                benchmark_currency
            )

            if cache_key not in benchmark_cache:
                benchmark_cache[cache_key] = (
                    download_benchmark(
                        benchmark_ticker,
                        benchmark_currency,
                        start,
                        end
                    )
                )

            benchmark_returns = benchmark_cache[
                cache_key
            ]

        for date, row in anomalies.iterrows():
            observed_return = float(row["return"])

            corporate = check_corporate_actions(
                history, date
            )

            benchmark = benchmark_evidence(
                benchmark_returns,
                date,
                observed_return
            )

            stale_count = (
                count_stale_prices(
                    prices[asset_id], date
                )
                if asset_id in prices.columns
                else 0
            )

            status, reason, action = classify_event(
                observed_return,
                corporate,
                benchmark,
                stale_count
            )

            if action == "QUARANTINE":
                validated.loc[date, asset_id] = np.nan

            records.append({
                "asset_id": asset_id,
                "date": date,
                "original_return": observed_return,
                "robust_z": row["robust_z"],
                "split": corporate["split"],
                "dividend": corporate["dividend"],
                "corporate_action_found": (
                    corporate["action_found"]
                ),
                "stale_price_days": stale_count,
                "benchmark_ticker": benchmark_ticker,
                "benchmark_return": (
                    benchmark["benchmark_return"]
                ),
                "benchmark_gap": (
                    benchmark["benchmark_gap"]
                ),
                "benchmark_window_move": (
                    benchmark["benchmark_window_move"]
                ),
                "status": status,
                "reason": reason,
                "action": action
            })

    columns = [
        "asset_id", "date", "original_return",
        "robust_z", "split", "dividend",
        "corporate_action_found",
        "stale_price_days", "benchmark_ticker",
        "benchmark_return", "benchmark_gap",
        "benchmark_window_move",
        "status", "reason", "action"
    ]

    report = pd.DataFrame(records, columns=columns)

    if not report.empty:
        report = report.sort_values(
            ["asset_id", "date"]
        )

    validated.index.name = "date"

    validated.to_csv(
        OUTPUT_DIR / "etf_returns_validated.csv"
    )

    report.to_csv(
        OUTPUT_DIR / "etf_return_validation_report.csv",
        index=False
    )

    print("\n" + "=" * 60)
    print("RISULTATI")
    print("=" * 60)

    print(f"ETF analizzati: {len(returns.columns)}")
    print(f"Anomalie rilevate: {len(report)}")

    if not report.empty:
        print("\nCLASSIFICAZIONE:")
        print(report["status"].value_counts().to_string())

        print("\nQUARANTENA:")
        quarantined = report.loc[
            report["action"] == "QUARANTINE"
        ]

        if quarantined.empty:
            print("Nessuna osservazione.")
        else:
            print(
                quarantined[
                    [
                        "asset_id", "date",
                        "original_return",
                        "benchmark_gap",
                        "stale_price_days",
                        "reason"
                    ]
                ].to_string(index=False)
            )

    print("\nVALIDAZIONE COMPLETATA!")

    return validated, report


if __name__ == "__main__":
    validate_returns()
