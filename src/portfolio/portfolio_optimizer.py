
from pathlib import Path
import sqlite3

import numpy as np
import pandas as pd
from scipy.optimize import minimize


# =====================================================
# CONFIGURATION
# =====================================================

BASE_DIR = Path(__file__).resolve().parents[2]

DB_PATH = BASE_DIR / "data/etf/etf_database.sqlite"

RETURNS_PATH = (
    BASE_DIR / "data/processed/portfolio"
    / "etf_returns_validated.csv"
)

OUTPUT_DIR = (
    BASE_DIR / "data/processed/portfolio/optimization"
)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

TRADING_DAYS = 252

# None = usa l'ultima data disponibile.
AS_OF_DATE = None

# Finestra storica per la stima.
LOOKBACK_DAYS = 756

MIN_OBSERVATIONS = 252
MIN_COVERAGE = 0.90

# Parametri iniziali configurabili.
RISK_FREE_RATE = 0.02
RISK_AVERSION = 10.0
MAX_WEIGHT = 0.40

# Regolarizzazione della covarianza.
COV_SHRINKAGE = 0.10

# Per ora soltanto UCITS.
# Gli ETC verranno gestiti separatamente.
REQUIRE_UCITS = True


# =====================================================
# DATA
# =====================================================

def load_returns():
    returns = pd.read_csv(
        RETURNS_PATH,
        index_col=0,
        parse_dates=True
    )

    returns.index = pd.to_datetime(
        returns.index
    ).normalize()

    returns = returns.sort_index()

    returns = returns.replace(
        [np.inf, -np.inf], np.nan
    )

    if returns.index.has_duplicates:
        raise ValueError(
            "Date duplicate nella matrice rendimenti."
        )

    if returns.columns.has_duplicates:
        raise ValueError(
            "Asset ID duplicati nella matrice."
        )

    return returns.astype(float)


def load_universe():
    query = """
    SELECT
        l.isin,
        l.ticker,
        l.exchange,
        l.trading_currency,
        l.yahoo_ticker,
        m.fund_name,
        m.asset_class,
        m.ucits

    FROM etf_listings l

    JOIN etf_master m
        ON l.isin = m.isin

    WHERE l.active = 1
    """

    with sqlite3.connect(DB_PATH) as conn:
        metadata = pd.read_sql_query(
            query, conn
        )

    metadata["asset_id"] = (
        metadata["isin"].astype(str)
        + "|"
        + metadata["exchange"].astype(str)
        + "|"
        + metadata["ticker"].astype(str)
        + "|"
        + metadata["trading_currency"].astype(str)
    )

    if REQUIRE_UCITS:
        metadata = metadata.loc[
            metadata["ucits"] == 1
        ]

    if metadata["asset_id"].duplicated().any():
        raise ValueError(
            "Asset ID duplicati nel database ETF."
        )

    return metadata.set_index("asset_id")


# =====================================================
# HISTORICAL SAMPLE
# =====================================================

def prepare_sample(returns, metadata):
    if AS_OF_DATE is None:
        as_of = returns.index.max()
    else:
        as_of = pd.Timestamp(
            AS_OF_DATE
        ).normalize()

    available = returns.loc[
        returns.index <= as_of
    ]

    # LOOKBACK_DAYS indica sedute presenti
    # nell'indice aggregato, non giorni solari.
    sample = available.tail(LOOKBACK_DAYS)

    if sample.empty:
        raise ValueError(
            "Nessun rendimento disponibile."
        )

    selected = []
    records = []

    for asset_id in returns.columns:
        in_universe = asset_id in metadata.index

        series = (
            sample[asset_id]
            if in_universe
            else pd.Series(dtype=float)
        )

        observations = int(series.notna().sum())

        coverage = (
            observations / len(sample)
            if len(sample) > 0
            else 0.0
        )

        eligible = (
            in_universe
            and observations >= MIN_OBSERVATIONS
            and coverage >= MIN_COVERAGE
        )

        if eligible:
            selected.append(asset_id)

        records.append({
            "asset_id": asset_id,
            "in_universe": in_universe,
            "observations": observations,
            "coverage": coverage,
            "selected": eligible
        })

    quality = pd.DataFrame(records)

    if not selected:
        raise ValueError(
            "Nessun ETF soddisfa i requisiti."
        )

    # Intersezione delle sedute osservate.
    # Non vengono riempiti i NaN.
    clean = sample[selected].dropna(
        how="any"
    )

    if len(clean) < MIN_OBSERVATIONS:
        raise ValueError(
            "Troppo poche sedute comuni dopo "
            "l'esclusione dei rendimenti mancanti. "
            "Ridurre l'universo o rivedere "
            "la copertura minima."
        )

    return clean, quality, as_of


# =====================================================
# PARAMETER ESTIMATION
# =====================================================

def estimate_parameters(returns):
    mu = (
        returns.mean().to_numpy()
        * TRADING_DAYS
    )

    covariance = (
        returns.cov().to_numpy()
        * TRADING_DAYS
    )

    # Shrinkage verso una matrice diagonale.
    # Riduce la sensibilità delle stime.
    diagonal = np.diag(
        np.diag(covariance)
    )

    covariance = (
        (1 - COV_SHRINKAGE) * covariance
        + COV_SHRINKAGE * diagonal
    )

    covariance = (
        covariance + covariance.T
    ) / 2

    return mu, covariance


# =====================================================
# PORTFOLIO STATISTICS
# =====================================================

def portfolio_statistics(
    weights,
    mu,
    covariance,
    risk_free_rate
):
    annual_return = float(
        weights @ mu
    )

    annual_variance = float(
        weights @ covariance @ weights
    )

    annual_volatility = np.sqrt(
        max(annual_variance, 0.0)
    )

    sharpe = (
        (annual_return - risk_free_rate)
        / annual_volatility
        if annual_volatility > 1e-12
        else np.nan
    )

    return {
        "annual_return": annual_return,
        "annual_volatility": annual_volatility,
        "sharpe": sharpe
    }


# =====================================================
# OBJECTIVES
# =====================================================

def negative_sharpe(
    weights,
    mu,
    covariance,
    risk_free_rate
):
    stats = portfolio_statistics(
        weights,
        mu,
        covariance,
        risk_free_rate
    )

    if not np.isfinite(stats["sharpe"]):
        return 1e12

    return -stats["sharpe"]


def negative_mean_variance(
    weights,
    mu,
    covariance,
    risk_aversion
):
    expected_return = weights @ mu

    variance = (
        weights @ covariance @ weights
    )

    utility = (
        expected_return
        - 0.5 * risk_aversion * variance
    )

    return -float(utility)


# =====================================================
# OPTIMIZATION
# =====================================================

def optimize_portfolio(
    mu,
    covariance,
    strategy
):
    n_assets = len(mu)

    if n_assets * MAX_WEIGHT < 1 - 1e-10:
        raise ValueError(
            f"Vincoli non fattibili: {n_assets} "
            f"ETF con peso massimo {MAX_WEIGHT:.0%}. "
            "Aumentare MAX_WEIGHT oppure "
            "ampliare l'universo."
        )

    initial_weights = np.repeat(
        1 / n_assets,
        n_assets
    )

    bounds = [
        (0.0, MAX_WEIGHT)
        for _ in range(n_assets)
    ]

    constraints = [{
        "type": "eq",
        "fun": lambda w: np.sum(w) - 1
    }]

    if strategy == "Maximum_Sharpe":
        objective = lambda w: negative_sharpe(
            w, mu, covariance, RISK_FREE_RATE
        )

    elif strategy == "Mean_Variance":
        objective = lambda w: negative_mean_variance(
            w, mu, covariance, RISK_AVERSION
        )

    else:
        raise ValueError(
            f"Strategia sconosciuta: {strategy}"
        )

    result = minimize(
        objective,
        initial_weights,
        method="SLSQP",
        bounds=bounds,
        constraints=constraints,
        options={
            "maxiter": 3000,
            "ftol": 1e-12
        }
    )

    if not result.success:
        raise RuntimeError(
            f"Ottimizzazione fallita: {result.message}"
        )

    weights = result.x

    if (
        abs(weights.sum() - 1) > 1e-6
        or np.any(weights < -1e-7)
        or np.any(weights > MAX_WEIGHT + 1e-7)
    ):
        raise RuntimeError(
            "La soluzione viola i vincoli."
        )

    return weights


# =====================================================
# MAIN
# =====================================================

def run_optimization():
    print("\n" + "=" * 60)
    print("PORTFOLIO OPTIMIZATION ENGINE")
    print("=" * 60)

    returns = load_returns()
    metadata = load_universe()

    sample, quality, as_of = prepare_sample(
        returns, metadata
    )

    mu, covariance = estimate_parameters(
        sample
    )

    print(f"\nData valutazione: {as_of.date()}")
    print(f"ETF selezionati: {len(sample.columns)}")
    print(f"Sedute comuni: {len(sample)}")

    quality.to_csv(
        OUTPUT_DIR / "universe_quality.csv",
        index=False
    )

    pd.DataFrame(
        covariance,
        index=sample.columns,
        columns=sample.columns
    ).to_csv(
        OUTPUT_DIR / "covariance_matrix.csv"
    )

    pd.Series(
        mu,
        index=sample.columns,
        name="annual_expected_return"
    ).to_csv(
        OUTPUT_DIR / "expected_returns.csv"
    )

    weights_records = []
    performance_records = []

    strategies = [
        "Maximum_Sharpe",
        "Mean_Variance"
    ]

    for strategy in strategies:
        weights = optimize_portfolio(
            mu, covariance, strategy
        )

        stats = portfolio_statistics(
            weights,
            mu,
            covariance,
            RISK_FREE_RATE
        )

        performance_records.append({
            "strategy": strategy,
            "as_of_date": as_of.date(),
            "risk_free_rate": RISK_FREE_RATE,
            "risk_aversion": RISK_AVERSION,
            **stats
        })

        for asset_id, weight in zip(
            sample.columns, weights
        ):
            weights_records.append({
                "strategy": strategy,
                "asset_id": asset_id,
                "ticker": metadata.loc[
                    asset_id, "ticker"
                ],
                "weight": weight
            })

        print(f"\n{strategy}")
        print(
            f"Expected Return: "
            f"{stats['annual_return']:.2%}"
        )
        print(
            f"Volatility: "
            f"{stats['annual_volatility']:.2%}"
        )
        print(
            f"Sharpe: {stats['sharpe']:.4f}"
        )

    weights_df = pd.DataFrame(
        weights_records
    )

    performance_df = pd.DataFrame(
        performance_records
    )

    weights_df.to_csv(
        OUTPUT_DIR / "optimal_weights.csv",
        index=False
    )

    performance_df.to_csv(
        OUTPUT_DIR / "portfolio_statistics.csv",
        index=False
    )

    print("\nPESI OTTIMALI:")
    print(
        weights_df.pivot(
            index="ticker",
            columns="strategy",
            values="weight"
        ).round(4).to_string()
    )

    print("\nOTTIMIZZAZIONE COMPLETATA!")

    return weights_df, performance_df


if __name__ == "__main__":
    run_optimization()
