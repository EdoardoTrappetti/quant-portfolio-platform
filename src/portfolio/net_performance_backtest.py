"""Walk-forward backtest of cost-aware rebalancing and same-universe benchmarks."""

import argparse
import csv
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from math import isfinite, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from ..brokers.broker_database import (
    BrokerDatabase, OrderCostRule, TariffNotFoundError, currency_code, decimal_amount, iso_date,
)
from ..brokers.transaction_cost_engine import Order, price_order
from ..etf.etf_cost_engine import ETFCostEngine
from .capital_aware_optimizer import BROKER_DB, ETF_DB, Execution, ZERO
from .cost_aware_rebalancer import AllocationInfeasibleError, Trade, _write_report, rebalance
from .portfolio_optimizer import TRADING_DAYS, estimate_parameters

ONE = Decimal(1)
STRATEGIES = ("cost_aware", "equal_weight_periodic", "equal_weight_buy_and_hold", "cash")


@dataclass(frozen=True)
class MarketRow:
    bid: Decimal
    ask: Decimal
    distribution: Decimal
    split: Decimal
    step: Decimal = ONE
    minimum: Decimal = ZERO
    fx_rate: Decimal | None = None
    fx_fee_percent: Decimal | None = None


@dataclass(frozen=True)
class HistoricalAsset:
    asset_id: str
    listing_id: int
    bid: Decimal
    ask: Decimal
    fx_rate: Decimal | None
    fx_fee_percent: Decimal | None
    executions: tuple[Execution, ...]
    annual_cost: None = None


@dataclass
class Account:
    cash: Decimal
    holdings: dict[str, Decimal]
    history: list = field(default_factory=list)
    decisions: list = field(default_factory=list)
    trading_cost: Decimal = ZERO
    trading_value: Decimal = ZERO


def positive(value, label):
    amount = decimal_amount(value, label)
    if amount == 0:
        raise ValueError(f"{label} must be positive")
    return amount


def asset_listings(conn, ids):
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("Specify distinct asset IDs fixed before the test")
    listings = {}
    for asset_id in ids:
        isin, exchange, ticker, currency = asset_id.split("|")
        row = conn.execute(
            """SELECT listing_id FROM etf_listings
               WHERE isin=? AND exchange=? AND ticker=? AND trading_currency=?""",
            (isin, exchange, ticker, currency),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown listing: {asset_id}")
        listings[asset_id] = row[0]
    return listings


def load_market_csv(path, ids, through):
    """Read complete sessions for the requested, fixed investable universe."""
    panel = {}
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            key = row["asset_id"]
            if key not in ids:
                continue
            day = iso_date(row["date"])
            if day > through:
                continue
            session = panel.setdefault(day, {})
            if key in session:
                raise ValueError(f"Duplicate market row for {day} {key}")
            if day != iso_date(row["available_on"]):
                raise ValueError(f"Market inputs must be available in the execution session: {day} {key}")
            session[key] = MarketRow(
                positive(row["bid"], "bid"), positive(row["ask"], "ask"),
                decimal_amount(row["distribution"], "distribution"),
                positive(row["split_ratio"], "split ratio"),
                positive(row.get("step") or 1, "quantity step"),
                decimal_amount(row.get("minimum") or 0, "minimum notional"),
                row.get("fx_rate") or None, row.get("fx_fee_percent") or None,
            )
    return panel


def load_demo_market(conn, listings, through, spread_bps):
    half_spread = decimal_amount(spread_bps, "demo spread") / 20000
    if half_spread >= 1:
        raise ValueError("Demo spread must be below 20000 bps")
    by_asset = {}
    for key, listing_id in listings.items():
        by_asset[key] = dict(conn.execute(
            "SELECT price_date,close_price FROM etf_prices WHERE listing_id=? AND price_date<=?",
            (listing_id, through),
        ))
    sessions = set.intersection(*(set(items) for items in by_asset.values()))
    panel = {}
    for day in sorted(sessions):
        panel[day] = {}
        for key, items in by_asset.items():
            close = positive(items[day], "close price")
            panel[day][key] = MarketRow(close * (1 - half_spread), close * (1 + half_spread), ZERO, ONE)
    return panel


def evaluate_order(engine, asset, side, quantity, currency, tariffs):
    trade = engine.estimate_trade(
        asset.listing_id, quantity, side=side, bid=asset.bid, ask=asset.ask,
        account_currency=currency, fx_rate=asset.fx_rate, fx_fee_percent=asset.fx_fee_percent,
    )
    gross = trade.execution_notional
    fee = price_order(Order(side, gross), tariffs[side]).fee
    cash_flow = (gross if side == "SELL" else -gross) - fee - trade.fx_cost
    return Trade(asset.asset_id, side, quantity, trade.mid_notional, gross, fee,
                 abs(gross - trade.mid_notional), trade.fx_cost, cash_flow)


def equal_weight_orders(account, assets, marks, engine, currency, tariffs):
    """Set equal-weight targets at midpoint and execute whole steps after real costs."""
    equity = account.cash + sum((account.holdings[key] * value for key, value in marks.items()), ZERO)
    target_value = equity / len(assets)
    balances = account.cash
    result = []
    for asset in assets:
        key = asset.asset_id
        rule, = asset.executions
        surplus = account.holdings[key] - target_value / marks[key]
        count = int(surplus / rule.quantity_step)
        if count > 0:
            sale = evaluate_order(engine, asset, "SELL", count * rule.quantity_step, currency, tariffs)
            if sale.cash_flow > 0 and sale.execution_value >= rule.minimum_notional:
                result.append(sale)
                balances += sale.cash_flow

    # Prioritize the largest deficit. Sale-only assets cannot also buy on this date.
    for asset in sorted(assets, key=lambda item: (account.holdings[item.asset_id] * marks[item.asset_id],
                                                 item.asset_id)):
        key = asset.asset_id
        rule, = asset.executions
        deficit = target_value / marks[key] - account.holdings[key]
        start, end = 1, int(deficit / rule.quantity_step)
        affordable = None
        while start <= end:
            count = (start + end) // 2
            buy = evaluate_order(engine, asset, "BUY", count * rule.quantity_step, currency, tariffs)
            if -buy.cash_flow <= balances:
                affordable = buy
                start = count + 1
            else:
                end = count - 1
        if affordable is not None and affordable.execution_value >= rule.minimum_notional:
            result.append(affordable)
            balances += affordable.cash_flow
    return [asdict(order) for order in result]


def apply_orders(account, orders):
    for order in orders:
        key = order["asset_id"]
        quantity = order["quantity"]
        delta = quantity if order["side"] == "BUY" else -quantity
        account.holdings[key] += delta
        account.cash += order["cash_flow"]
        if account.holdings[key] < 0 or account.cash < 0:
            raise RuntimeError("Backtest order misfinanced or exceeds inventory")
        account.trading_cost += order["commission"] + order["spread_cost"] + order["fx_cost"]
        account.trading_value += order["midpoint_value"]


def summarize(account, capital, first_day, last_day):
    values = np.array([float(capital), *(float(row["value"]) for row in account.history)])
    returns = values[1:] / values[:-1] - 1
    days = (date.fromisoformat(last_day) - date.fromisoformat(first_day)).days
    return {
        "final_equity": account.history[-1]["value"],
        "total_net_return": float(values[-1] / values[0] - 1),
        "annualized_net_return": float((values[-1] / values[0]) ** (365 / days) - 1) if days else None,
        "annualized_volatility": float(returns.std(ddof=1) * sqrt(TRADING_DAYS)) if len(returns) > 1 else None,
        "maximum_drawdown": float((1 - values / np.maximum.accumulate(values)).max()),
        "trading_cost": account.trading_cost,
        "turnover_on_initial_capital": account.trading_value / capital,
        "order_count": sum(len(decision["orders"]) for decision in account.decisions),
    }


def backtest(panel, listings, *, start, end, capital, currency, engine, tariff_at,
             lookback=252, interval=21, gamma=10, horizon=1, cap="0.40",
             cash_rate=0, min_gain_bps=0, max_cash_weight=None):
    """Train through the preceding session and execute on the current quotes."""
    start, end = iso_date(start), iso_date(end)
    currency = currency_code(currency)
    capital = positive(capital, "starting capital")
    cap = positive(cap, "weight cap")
    min_gain_bps = decimal_amount(min_gain_bps, "minimum utility improvement")
    if start > end or lookback < 2 or interval < 1 or cap > 1:
        raise ValueError("Check date range, lookback >= 2, interval >= 1 and weight cap <= 1")
    if not all(isfinite(value) for value in (gamma, horizon, cash_rate)) or gamma < 0 or horizon <= 0 or cash_rate <= -1:
        raise ValueError("Expected finite gamma >= 0, horizon > 0 and cash rate above -100%")
    keys = list(listings)
    sessions = sorted(day for day in panel if day <= end)
    first = next((i for i, day in enumerate(sessions) if day >= start), len(sessions))
    if first < lookback + 1 or first == len(sessions):
        raise ValueError(f"Need {lookback + 1} complete pre-start sessions and data in the test period")
    strategies = STRATEGIES if max_cash_weight is None else STRATEGIES[:-1]
    accounts = {name: Account(capital, dict.fromkeys(keys, ZERO)) for name in strategies}
    history = []
    previous_marks = None
    previous_day = None
    for index in range(first - lookback - 1, len(sessions)):
        day = sessions[index]
        quotes = panel[day]
        if set(quotes) != set(keys):
            raise ValueError(f"Incomplete session {day}; every asset must have a quote")
        assets, marks, distributions = [], {}, {}
        for key in keys:
            row = quotes[key]
            asset = HistoricalAsset(
                key, listings[key], row.bid, row.ask, row.fx_rate, row.fx_fee_percent,
                (Execution("BUY", row.step, row.minimum),),
            )
            quoted = engine.estimate_trade(
                asset.listing_id, ONE, side="BUY", bid=row.bid, ask=row.ask,
                account_currency=currency, fx_rate=row.fx_rate, fx_fee_percent=row.fx_fee_percent,
            )
            assets.append(asset)
            marks[key] = quoted.mid_notional
            distributions[key] = row.distribution * (Decimal(str(row.fx_rate)) if row.fx_rate is not None else ONE)

        if index >= first:
            if index > first:
                days = (date.fromisoformat(day) - date.fromisoformat(previous_day)).days
                growth = Decimal(str((1 + cash_rate) ** (days / 365)))
                for account in accounts.values():
                    account.cash *= growth
                    for key in keys:
                        account.cash += account.holdings[key] * distributions[key]
                        account.holdings[key] *= quotes[key].split

            if (index - first) % interval == 0:
                # History deliberately excludes today's return. Today's quotes
                # determine executable size and prices only.
                mu, covariance = estimate_parameters(pd.DataFrame(history[-lookback:]))
                tariffs = tariff_at(day)
                aware = accounts["cost_aware"]
                try:
                    decision = rebalance(
                        assets, mu, covariance, holdings=aware.holdings, cash=aware.cash,
                        currency=currency, engine=engine, tariffs=tariffs, gamma=gamma,
                        horizon=horizon, inflation=0, cash_rate=cash_rate, max_weight=cap,
                        min_gain_bps=min_gain_bps, max_cash_weight=max_cash_weight,
                    )
                except AllocationInfeasibleError as exc:
                    raise AllocationInfeasibleError(f"{day}: {exc}") from exc
                orders_by_strategy = {"cost_aware": decision["orders"]}
                for name in ("equal_weight_periodic", "equal_weight_buy_and_hold"):
                    if index == first or name == "equal_weight_periodic":
                        orders_by_strategy[name] = equal_weight_orders(
                            accounts[name], assets, marks, engine, currency, tariffs,
                        )
                for name, orders in orders_by_strategy.items():
                    account = accounts[name]
                    before = account.cash + sum((account.holdings[key] * marks[key] for key in keys), ZERO)
                    previous_cost = account.trading_cost
                    apply_orders(account, orders)
                    after = account.cash + sum((account.holdings[key] * marks[key] for key in keys), ZERO)
                    if abs(before - after - (account.trading_cost - previous_cost)) > Decimal("0.00000001"):
                        raise RuntimeError("Trading ledger does not reconcile with net asset value")
                    metadata = {"date": day, "orders": orders,
                                "tariff_versions": {side: tariff.version_id for side, tariff in sorted(tariffs.items())}}
                    if name == "cost_aware":
                        metadata.update(
                            signal_window_start=sessions[index - lookback - 1],
                            signal_as_of=previous_day, decision=decision["decision"],
                            search=decision["search"], utility_gain=decision["utility_gain"],
                            reason=decision["reason"], cash_weight=decision["final"]["cash_weight"],
                            expected_returns=dict(zip(keys, mu.tolist())),
                        )
                    account.decisions.append(metadata)

            for account in accounts.values():
                account.history.append({
                    "date": day, "cash": account.cash,
                    "value": account.cash + sum((account.holdings[key] * marks[key] for key in keys), ZERO),
                })

        if previous_marks is not None:
            history.append([
                float((marks[key] * quotes[key].split + distributions[key]) / previous_marks[key] - ONE)
                for key in keys
            ])
        previous_marks, previous_day = marks, day

    results = {}
    for name, account in accounts.items():
        results[name] = {
            "summary": summarize(account, capital, sessions[first], sessions[-1]),
            "daily": account.history, "decisions": account.decisions,
            "final_holdings": account.holdings,
        }
    aware_return = results["cost_aware"]["summary"]["total_net_return"]
    return {
        "from": sessions[first], "through": sessions[-1], "capital": capital, "currency": currency,
        "universe": keys, "lookback_sessions": lookback, "rebalance_every_sessions": interval,
        "risk_aversion": gamma, "utility_horizon_years": horizon, "cost_aware_max_weight": cap,
        "cost_aware_max_cash_weight": max_cash_weight,
        "minimum_utility_gain_bps": min_gain_bps, "annual_cash_rate_percent": cash_rate * 100,
        "strategies": results,
        "cost_aware_excess_net_return": {
            name: aware_return - result["summary"]["total_net_return"]
            for name, result in results.items() if name != "cost_aware"
        },
    }


def run(args, database, broker, simulation):
    start, end = iso_date(args.start), iso_date(args.end)
    currency = currency_code(args.currency)
    if args.demo_fee is not None and any(key.split("|")[-1] != currency for key in args.asset):
        raise ValueError("Demo requires listings in the account currency")
    with closing(sqlite3.connect(args.etf_db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        listings = asset_listings(conn, args.asset)
        panel = (load_market_csv(args.market, listings, end) if args.market else
                 load_demo_market(conn, listings, end, args.demo_spread_bps))

        def tariff_at(day):
            tariffs = database.find_tariffs(
                broker, args.plan, {"BUY", "SELL"}, currency, as_of=day, simulation=simulation,
            )
            if not simulation and any(t.source_checked_on > day for t in tariffs.values()):
                raise TariffNotFoundError(f"Tariff source was not already verified on {day}")
            return tariffs

        results = backtest(
            panel, listings, start=start, end=end, capital=args.capital, currency=currency,
            engine=ETFCostEngine(conn), tariff_at=tariff_at, lookback=args.lookback,
            interval=args.interval, gamma=args.gamma, horizon=args.horizon, cap=args.max_weight,
            cash_rate=args.cash_rate / 100, min_gain_bps=args.min_gain_bps,
            max_cash_weight=args.max_cash_weight,
        )
    return {
        "broker": broker, "plan": args.plan, "simulation": simulation,
        "market_source": str(args.market) if args.market else "SQLite close - price-only demo",
        "demo_fee": args.demo_fee, "demo_spread_bps": args.demo_spread_bps, **results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--capital", required=True)
    parser.add_argument("--asset", required=True, action="append", help="Repeat with each Step 4.9 asset_id")
    parser.add_argument("--currency", default="EUR")
    parser.add_argument("--market", type=Path)
    parser.add_argument("--broker")
    parser.add_argument("--plan", default="standard")
    parser.add_argument("--simulation", action="store_true")
    parser.add_argument("--demo-fee")
    parser.add_argument("--demo-spread-bps")
    parser.add_argument("--lookback", type=int, default=252)
    parser.add_argument("--interval", type=int, default=21)
    parser.add_argument("--gamma", type=float, default=10)
    parser.add_argument("--horizon", type=float, default=1)
    parser.add_argument("--max-weight", default="0.40")
    parser.add_argument("--max-cash-weight", help="Maximum cash fraction at each cost-aware decision; 0 is strict")
    parser.add_argument("--cash-rate", type=float, default=0, help="Annual nominal percent")
    parser.add_argument("--min-gain-bps", default="0")
    parser.add_argument("--etf-db", type=Path, default=ETF_DB)
    parser.add_argument("--broker-db", type=Path, default=BROKER_DB)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    demo = args.demo_fee is not None or args.demo_spread_bps is not None
    if demo and (args.demo_fee is None or args.demo_spread_bps is None
                 or args.market or args.broker or args.simulation):
        parser.error("Demo requires explicit fee and spread, without supplied market or broker")
    if not demo and not (args.market and args.broker):
        parser.error("Supply historical --market and --broker or choose explicit demo assumptions")
    try:
        if demo:
            with TemporaryDirectory() as directory:
                database = BrokerDatabase(Path(directory) / "demo.sqlite")
                database.add_plan_version(
                    "Broker demo", args.plan, valid_from="1900-01-01", simulation=True,
                    source="Explicit hypothetical backtest fee",
                    rules=[OrderCostRule(side, args.currency, fixed_fee=args.demo_fee) for side in ("BUY", "SELL")],
                )
                result = run(args, database, "Broker demo", True)
        else:
            result = run(args, BrokerDatabase(args.broker_db), args.broker, args.simulation)
        _write_report(result, args.output)
    except (ValueError, KeyError, TypeError, OverflowError, OSError, sqlite3.Error,
            RuntimeError, TariffNotFoundError) as exc:
        parser.exit(2, f"Cannot backtest portfolio: {exc}\n")


if __name__ == "__main__":
    main()
