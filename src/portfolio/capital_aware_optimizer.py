"""Optimize a new long-only ETF portfolio within an executable purchase budget."""

import argparse
import csv
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from decimal import Decimal
from functools import lru_cache
from heapq import nlargest
from math import isfinite, prod, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ..brokers.broker_database import (
    DATABASE_PATH as BROKER_DB, BrokerDatabase, OrderCostRule, TariffNotFoundError, currency_code,
    decimal_amount, iso_date,
)
from ..brokers.transaction_cost_engine import Order, price_order
from ..etf.database import DATABASE_PATH as ETF_DB
from ..etf.etf_cost_engine import ETFCostDataError, ETFCostEngine, TER
from .inflation import InflationAssumption, load_italian_hicp

OPTIMIZATION_DIR = ETF_DB.parents[1] / "processed/portfolio/optimization"
ZERO = Decimal("0")
EXACT_LIMIT = 12000
BEAM_WIDTH = 48


@dataclass(frozen=True)
class Execution:
    order_type: str
    quantity_step: Decimal
    minimum_notional: Decimal


@dataclass(frozen=True)
class Asset:
    asset_id: str
    listing_id: int
    close: Decimal
    price_date: str
    target_weight: float
    annual_cost: TER
    bid: Decimal
    ask: Decimal
    fx_rate: Decimal | None
    fx_fee_percent: Decimal | None
    executions: tuple[Execution, ...]


@dataclass(frozen=True)
class Purchase:
    asset_id: str
    order_type: str
    quantity: Decimal
    mid_value: Decimal
    execution_value: Decimal
    broker_fee: Decimal
    spread_cost: Decimal
    fx_cost: Decimal

    @property
    def upfront_cost(self):
        return self.broker_fee + self.spread_cost + self.fx_cost

    @property
    def spend(self):
        return self.mid_value + self.upfront_cost


@dataclass(frozen=True)
class Candidate:
    orders: tuple[Purchase, ...]
    exposure: tuple[float, ...]
    spend: Decimal
    upfront_cost: Decimal


def _positive(value, label):
    amount = decimal_amount(value, label)
    if amount == 0:
        raise ValueError(f"{label} must be positive")
    return amount


def _rows(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def load_model(directory, strategy):
    stats, = [row for row in _rows(directory / "portfolio_statistics.csv")
              if row["strategy"] == strategy]
    weights = {row["asset_id"]: float(row["weight"])
               for row in _rows(directory / "optimal_weights.csv") if row["strategy"] == strategy}
    returns = {row[""]: float(row["annual_expected_return"])
               for row in _rows(directory / "expected_returns.csv")}
    covariance = {row[""]: row for row in _rows(directory / "covariance_matrix.csv")}
    if not weights or set(weights) != set(returns) or set(weights) != set(covariance):
        raise ValueError("Step 4.9 files describe different sets of assets")
    ids = list(weights)
    target = np.array([weights[key] if weights[key] > 1e-10 else 0.0 for key in ids])
    if not np.isfinite(list(weights.values())).all() or min(weights.values()) < -1e-10:
        raise ValueError("Invalid theoretical weights")
    if not np.isclose(target.sum(), 1):
        raise ValueError("Theoretical weights must sum to one")
    matrix = np.array([[float(covariance[key][other]) for other in ids] for key in ids])
    mu = np.array([returns[key] for key in ids])
    if not np.isfinite(mu).all() or not np.isfinite(matrix).all() or not np.allclose(matrix, matrix.T):
        raise ValueError("Invalid Step 4.9 returns or covariance")
    if np.linalg.eigvalsh(matrix).min() < -1e-9:
        raise ValueError("Covariance must be positive semidefinite")
    return ids, target, mu, matrix, iso_date(stats["as_of_date"])


def load_assets(connection, ids, target, *, as_of, currency, quotes, demo_spread_bps=None):
    engine = ETFCostEngine(connection)
    assets = []
    for asset_id, weight in zip(ids, target):
        isin, exchange, ticker, trading = asset_id.split("|")
        listing = connection.execute(
            """SELECT l.listing_id, p.price_date, p.close_price
               FROM etf_listings l JOIN etf_prices p ON p.listing_id = l.listing_id
               WHERE l.isin = ? AND l.exchange = ? AND l.ticker = ?
               AND l.trading_currency = ? AND l.active = 1 AND p.price_date <= ?
               AND p.close_price > 0 ORDER BY p.price_date DESC LIMIT 1""",
            (isin, exchange, ticker, trading, as_of),
        ).fetchone()
        if listing is None:
            raise ETFCostDataError(f"No eligible close price for {asset_id} on {as_of}")
        listing_id, price_date, price = listing
        close = _positive(price, "close price")
        annual_cost = engine.get_annual_cost(isin, as_of=as_of)
        if demo_spread_bps is not None:
            if trading != currency:
                raise ValueError(f"Demo requires a listing in {currency}: {asset_id}")
            half_spread = decimal_amount(demo_spread_bps, "spread bps") / 20000
            quote = {"bid": close * (1 - half_spread), "ask": close * (1 + half_spread)}
        else:
            quote = quotes[asset_id]
            if iso_date(quote["date"]) != as_of:
                raise ValueError(f"Quote date must match the model date for {asset_id}")

        modes = [Execution("BUY", _positive(quote.get("manual_step", 1), "manual step"),
                           decimal_amount(quote.get("manual_minimum", 0), "manual minimum"))]
        pac = quote.get("pac")
        if pac and pac.get("eligible") is True:
            modes.append(Execution("PAC_INITIAL", _positive(pac["step"], "PAC step"),
                                   _positive(pac["minimum"], "PAC minimum")))
        bid, ask = _positive(quote["bid"], "bid"), _positive(quote["ask"], "ask")
        fx_rate, fx_fee = quote.get("fx_rate"), quote.get("fx_fee_percent")
        engine.estimate_trade(
            listing_id, 1, side="BUY", bid=bid, ask=ask, account_currency=currency,
            fx_rate=fx_rate, fx_fee_percent=fx_fee,
        )
        assets.append(Asset(
            asset_id, listing_id, close, price_date, float(weight), annual_cost,
            bid, ask, fx_rate, fx_fee, tuple(modes),
        ))
    return assets


def optimize(
    assets, mu, covariance, *, capital, currency, gamma, horizon, max_weight,
    engine, tariffs, inflation, cash_rate=0, gross_returns=False,
):
    """Enumerate small problems and use a bounded deterministic search for larger ones."""
    capital = _positive(capital, "capital")
    max_weight = _positive(max_weight, "max_weight")
    if not isfinite(gamma) or gamma < 0 or not isfinite(horizon) or horizon <= 0 or max_weight > 1:
        raise ValueError("Expected gamma >= 0, horizon > 0 and 0 < max_weight <= 1")
    if not all(isfinite(rate) and rate > -1 for rate in (inflation, cash_rate)):
        raise ValueError("Inflation and the nominal cash rate must be finite and above -100%")
    try:
        price_level = (1 + inflation) ** horizon
        cash_growth = (1 + cash_rate) ** horizon
    except OverflowError as exc:
        raise ValueError("Rate and horizon combination exceeds numeric limits") from exc
    real_scale = 1 / price_level if price_level > 0 else float("inf")
    real_variance_scale = real_scale * real_scale
    if not all(isfinite(value) and value > 0 for value in (
        price_level, cash_growth, real_variance_scale,
    )):
        raise ValueError("Rate and horizon combination exceeds numeric limits")
    annual_rates = np.array([float(asset.annual_cost.annual_percent / 100) for asset in assets])
    adjusted_mu = mu - annual_rates if gross_returns else mu
    empty = Candidate((), (), ZERO, ZERO)

    def metrics(exposure):
        size = len(exposure)
        weights = np.asarray(exposure)
        return float(weights @ adjusted_mu[:size]), max(
            0.0, float(weights @ covariance[:size, :size] @ weights),
        )

    def horizon_returns(candidate, etf_return):
        cash_weight = float((capital - candidate.spend) / capital)
        nominal = (horizon * etf_return + cash_weight * (cash_growth - 1)
                   - float(candidate.upfront_cost / capital))
        real = (nominal - (price_level - 1)) * real_scale
        return nominal, real

    def score(candidate):
        expected, variance = metrics(candidate.exposure)
        _, real = horizon_returns(candidate, expected)
        risk_penalty = gamma * horizon * variance * real_variance_scale / 2
        return real - risk_penalty, -candidate.upfront_cost, -len(candidate.orders)

    def expand(candidates, index, options):
        for candidate in candidates:
            for order in options:
                if order is None:
                    yield Candidate(candidate.orders, (*candidate.exposure, 0.0),
                                    candidate.spend, candidate.upfront_cost)
                elif candidate.spend + order.spend <= capital:
                    yield Candidate((*candidate.orders, order),
                                    (*candidate.exposure, float(order.mid_value / capital)),
                                    candidate.spend + order.spend,
                                    candidate.upfront_cost + order.upfront_cost)

    @lru_cache(maxsize=8192)
    def purchase(index, mode, units):
        asset = assets[index]
        quantity = mode.quantity_step * units
        trade = engine.estimate_trade(
            asset.listing_id, quantity, side="BUY", bid=asset.bid, ask=asset.ask,
            account_currency=currency, fx_rate=asset.fx_rate, fx_fee_percent=asset.fx_fee_percent,
        )
        fee = price_order(Order(mode.order_type, trade.execution_notional), tariffs[mode.order_type])
        return Purchase(asset.asset_id, mode.order_type, quantity, trade.mid_notional,
                        trade.execution_notional, fee.fee, trade.spread_cost, trade.fx_cost)

    def bounds(index, mode):
        first = purchase(index, mode, 1)
        minimum = max(1, int((mode.minimum_notional / first.execution_value)
                             .to_integral_value(rounding="ROUND_CEILING")))
        upper = int(capital * max_weight / first.mid_value)
        return minimum, upper

    ranges = [[(mode, *bounds(i, mode)) for mode in asset.executions]
              for i, asset in enumerate(assets)]
    exact = prod(1 + sum(max(0, end - start + 1) for _, start, end in modes)
                 for modes in ranges) <= EXACT_LIMIT
    frontier = [empty]
    for i, modes in enumerate(ranges):
        options = [None]
        for mode, start, end in modes:
            if end < start:
                continue
            if exact or end - start <= 64:
                units = range(start, end + 1)
            else:
                units = {start + (end - start) * j // 64 for j in range(65)}
                per_unit = purchase(i, mode, 1).mid_value
                target = int(capital * Decimal(str(assets[i].target_weight)) / per_unit)
                units.update(n for n in range(target - 2, target + 3) if start <= n <= end)
                units = sorted(units)
            options.extend(purchase(i, mode, n) for n in units)
        candidates = expand(frontier, i, options)
        if exact:
            frontier = list(candidates)
        else:
            frontier = nlargest(BEAM_WIDTH, candidates, key=score)
            cash = Candidate((), (0.0,) * (i + 1), ZERO, ZERO)
            if cash not in frontier:
                frontier.append(cash)

    best = max(frontier, key=score)
    annual_costs = {asset.asset_id: asset.annual_cost.annual_percent for asset in assets}
    expected, variance = metrics(best.exposure)
    nominal, real = horizon_returns(best, expected)
    cash_weight = (capital - best.spend) / capital
    cash_only_real = (cash_growth - price_level) * real_scale
    return {
        "search": "exhaustive" if exact else "bounded",
        "capital": capital,
        "currency": currency,
        "orders": [dict(asdict(order), spend=order.spend) for order in best.orders],
        "weights": {asset.asset_id: weight for asset, weight in zip(assets, best.exposure)},
        "cash": capital - best.spend,
        "cash_weight": cash_weight,
        "broker_fees": sum((order.broker_fee for order in best.orders), ZERO),
        "spread_cost": sum((order.spread_cost for order in best.orders), ZERO),
        "fx_cost": sum((order.fx_cost for order in best.orders), ZERO),
        "annual_expected_return": expected + float(cash_weight) * cash_rate,
        "annual_volatility": sqrt(variance),
        "horizon_net_expected_return": nominal,
        "horizon_real_net_expected_return": real,
        "horizon_real_expected_value": float(capital) * (1 + nominal) * real_scale,
        "cash_only_horizon_real_return": cash_only_real,
        "horizon_real_return_vs_cash": real - cash_only_real,
        "cash_only_horizon_real_value": float(capital) * cash_growth * real_scale,
        "upfront_cost": best.upfront_cost,
        "annual_holding_cost_estimate": sum(
            (order.mid_value * annual_costs[order.asset_id] / 100 for order in best.orders), ZERO,
        ),
        "utility": score(best)[0],
    }


def _run(args, broker_db, broker, *, simulation):
    ids, target, mu, covariance, day = load_model(args.model_dir, args.strategy)
    currency = currency_code(args.currency)
    inflation = (
        load_italian_hicp(day) if args.inflation is None
        else InflationAssumption(args.inflation, "manual")
    )
    annual_inflation = inflation.annual_percent / 100
    with closing(sqlite3.connect(args.etf_db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        quotes = json.loads(args.quotes.read_text(), parse_float=Decimal) if args.quotes else {}
        assets = load_assets(
            conn, ids, target, as_of=day, currency=currency, quotes=quotes,
            demo_spread_bps=args.demo_spread_bps,
        )
        engine = ETFCostEngine(conn)
        tariffs = broker_db.find_tariffs(
            broker, args.plan, {mode.order_type for asset in assets for mode in asset.executions},
            currency, as_of=day, simulation=simulation,
        )
        scenarios = [
            optimize(
                assets, mu, covariance, capital=value, currency=currency,
                gamma=args.gamma, horizon=args.horizon, max_weight=args.max_weight,
                engine=engine, tariffs=tariffs, inflation=annual_inflation,
                cash_rate=args.cash_rate / 100, gross_returns=args.gross_returns,
            )
            for value in args.capital
        ]
    rates = np.array([float(asset.annual_cost.annual_percent / 100) for asset in assets])
    comparable_mu = mu - rates if args.gross_returns else mu
    theoretical_return = float(target @ comparable_mu)
    price_level = (1 + annual_inflation) ** args.horizon
    return {
        "as_of": day,
        "reference_strategy": args.strategy,
        "broker": broker,
        "plan": args.plan,
        "simulation": simulation,
        "demo_spread_bps": args.demo_spread_bps,
        "risk_aversion": args.gamma,
        "horizon_years": args.horizon,
        "annual_inflation_percent": inflation.annual_percent,
        "inflation": asdict(inflation),
        "annual_cash_rate_percent": args.cash_rate,
        "max_weight": args.max_weight,
        "input_returns": "gross_of_ongoing_costs" if args.gross_returns else "net_of_ongoing_costs",
        "theoretical": {
            "weights": dict(zip(ids, target.tolist())),
            "annual_expected_return": theoretical_return,
            "horizon_real_expected_return_before_trading": (
                args.horizon * theoretical_return - (price_level - 1)
            ) / price_level,
            "annual_volatility": sqrt(max(0.0, float(target @ covariance @ target))),
        },
        "assets": [
            asdict(asset)
            for asset in assets
        ],
        "tariffs": {
            order_type: {"version_id": tariff.version_id, "source": tariff.source,
                         "status": tariff.status}
            for order_type, tariff in tariffs.items()
        },
        "scenarios": scenarios,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capital", required=True, action="append", help="Repeat for multiple budgets")
    parser.add_argument("--broker")
    parser.add_argument("--plan", default="standard")
    parser.add_argument("--currency", default="EUR", help="Account and Step 4.9 model currency")
    parser.add_argument("--strategy", default="Maximum_Sharpe",
                        choices=("Maximum_Sharpe", "Mean_Variance"))
    parser.add_argument("--gamma", type=float, default=10, help="Risk aversion")
    parser.add_argument("--horizon", type=float, default=1, help="Horizon in years")
    parser.add_argument("--inflation", type=float,
                        help="Override automatic Italian HICP with a percentage (for example 2)")
    parser.add_argument("--cash-rate", type=float, default=0,
                        help="Nominal annual cash rate in percent, default 0")
    parser.add_argument("--max-weight", default="0.40")
    parser.add_argument("--quotes", type=Path)
    parser.add_argument("--demo-spread-bps", help="Run a hypothetical flat-fee simulation")
    parser.add_argument("--simulation", action="store_true", help="Select a registered simulation tariff")
    parser.add_argument("--gross-returns", action="store_true", help="Deduct ongoing costs from gross inputs")
    parser.add_argument("--etf-db", type=Path, default=ETF_DB)
    parser.add_argument("--broker-db", type=Path, default=BROKER_DB)
    parser.add_argument("--model-dir", type=Path, default=OPTIMIZATION_DIR)
    args = parser.parse_args()
    demo = args.demo_spread_bps is not None
    if demo and (args.broker or args.quotes or args.simulation):
        parser.error("Demo mode supplies its own broker and quotes")
    if not demo and (not args.quotes or not args.broker):
        parser.error("Provide --broker and --quotes, or use --demo-spread-bps")
    try:
        if demo:
            with TemporaryDirectory() as tmp:
                broker_db = BrokerDatabase(Path(tmp) / "demo.sqlite")
                broker_db.add_plan_version(
                    "Broker demo", args.plan, valid_from="2000-01-01",
                    source="Simulation assumption: 1 account currency unit per manual purchase",
                    rules=[OrderCostRule("BUY", args.currency, fixed_fee=1)],
                    simulation=True,
                )
                report = _run(args, broker_db, "Broker demo", simulation=True)
        else:
            report = _run(args, BrokerDatabase(args.broker_db), args.broker, simulation=args.simulation)
    except (ValueError, KeyError, OSError, sqlite3.Error, ETFCostDataError, TariffNotFoundError) as exc:
        parser.exit(2, f"Cannot optimize portfolio: {exc}\n")
    print(json.dumps(report, default=str, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
