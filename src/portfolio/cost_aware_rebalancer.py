"""Rebalance an existing long-only portfolio using executable, self-financing orders."""

import argparse
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from decimal import Decimal
from functools import lru_cache
from heapq import nlargest
from math import isfinite, prod, sqrt
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

import numpy as np

from ..brokers.broker_database import (
    BrokerDatabase, OrderCostRule, TariffNotFoundError, currency_code, decimal_amount, iso_date,
)
from ..brokers.transaction_cost_engine import Order, price_order
from ..etf.etf_cost_engine import ETFCostDataError, ETFCostEngine
from .capital_aware_optimizer import (
    BROKER_DB, ETF_DB, OPTIMIZATION_DIR, ZERO, load_assets, load_model,
)
from .inflation import InflationAssumption, load_italian_hicp

EXACT_LIMIT = 12000
BEAM_WIDTH = 96


class AllocationInfeasibleError(ValueError):
    """No allocation meeting the requested investment constraints was found."""


@dataclass(frozen=True)
class Trade:
    asset_id: str
    side: str
    quantity: Decimal
    midpoint_value: Decimal
    execution_value: Decimal
    commission: Decimal
    spread_cost: Decimal
    fx_cost: Decimal
    cash_flow: Decimal


@dataclass(frozen=True)
class Candidate:
    values: tuple[Decimal, ...]
    trades: tuple[Trade, ...]
    cash: Decimal


def rebalance(
    assets, mu, covariance, *, holdings, cash, contribution=0, currency, engine, tariffs,
    gamma, horizon, inflation, cash_rate=0, max_weight="0.40", minimum_cash=0,
    min_gain_bps=0, sell_rules=None, gross_returns=False, max_cash_weight=None,
):
    """Compare all admissible combinations when small, otherwise use a bounded beam."""
    currency = currency_code(currency)
    cash = decimal_amount(cash, "cash")
    contribution = decimal_amount(contribution, "contribution")
    minimum_cash = decimal_amount(minimum_cash, "minimum cash")
    cap = decimal_amount(max_weight, "max weight")
    if max_cash_weight is not None:
        max_cash_weight = decimal_amount(max_cash_weight, "max cash weight")
        if max_cash_weight >= 1:
            raise ValueError("Max cash weight must be in [0, 1)")
    minimum_gain = float(decimal_amount(min_gain_bps, "minimum utility gain bps")) / 10000
    if not 0 < cap <= 1 or not isfinite(minimum_gain):
        raise ValueError("Weight limit must be within (0, 1] and gain threshold finite")
    if not all(isfinite(x) for x in (gamma, horizon, inflation, cash_rate)):
        raise ValueError("Scenario parameters must be finite")
    if gamma < 0 or horizon <= 0 or min(inflation, cash_rate) <= -1:
        raise ValueError("Expected gamma >= 0, horizon > 0 and rates above -100%")
    try:
        prices_growth = (1 + inflation) ** horizon
        cash_growth = (1 + cash_rate) ** horizon
    except OverflowError as exc:
        raise ValueError("Rate and horizon combination exceeds numeric limits") from exc
    discount = 1 / prices_growth if prices_growth else float("inf")
    risk_scale = horizon * discount * discount
    if not all(isfinite(x) and x > 0 for x in (cash_growth, discount, risk_scale)):
        raise ValueError("Rate and horizon combination exceeds numeric limits")

    ids = [asset.asset_id for asset in assets]
    unknown = set(holdings).difference(ids)
    if unknown:
        raise ValueError(f"Holdings outside the Step 4.9 model: {', '.join(sorted(unknown))}")
    quantities = [decimal_amount(holdings.get(key, 0), key) for key in ids]
    starting_cash = cash + contribution
    sell_rules = {} if sell_rules is None else sell_rules

    def quote(index, quantity, side):
        asset = assets[index]
        return engine.estimate_trade(
            asset.listing_id, quantity, side=side, bid=asset.bid, ask=asset.ask,
            account_currency=currency, fx_rate=asset.fx_rate, fx_fee_percent=asset.fx_fee_percent,
        )

    units = [quote(i, Decimal(1), "BUY") for i in range(len(assets))]
    marks = [unit.mid_notional for unit in units]
    initial_values = tuple(q * mark for q, mark in zip(quantities, marks))
    equity = starting_cash + sum(initial_values, ZERO)
    if equity <= 0 or not isfinite(float(equity)):
        raise ValueError("Starting equity including contributions must be positive and finite")

    if max_cash_weight is not None and (
        cap * len(assets) + max_cash_weight < 1
        or minimum_cash > equity * max_cash_weight
    ):
        raise AllocationInfeasibleError("Cash and position weight limits are incompatible")

    adjusted_mu = mu
    if gross_returns:
        if any(asset.annual_cost is None for asset in assets):
            raise ETFCostDataError("Gross returns require documented annual costs")
        rates = np.array([float(asset.annual_cost.annual_percent / 100) for asset in assets])
        adjusted_mu = mu - rates
    hold = Candidate(initial_values, (), starting_cash)

    def metrics(candidate):
        values = np.array([float(value / equity) for value in candidate.values])
        annual_return = float(values @ adjusted_mu)
        variance = max(0.0, float(values @ covariance @ values))
        final_mark = sum(candidate.values, ZERO)
        nominal_gain = (
            float((final_mark + candidate.cash - equity) / equity)
            + horizon * annual_return + float(candidate.cash / equity) * (cash_growth - 1)
        )
        real_return = (nominal_gain - (prices_growth - 1)) * discount
        return real_return - gamma * variance * risk_scale / 2, real_return, sqrt(variance)

    def score(candidate):
        costs = equity - (sum(candidate.values, ZERO) + candidate.cash)
        return metrics(candidate)[0], -costs, -len(candidate.trades)

    def feasible(candidate):
        final_value = candidate.cash + sum(candidate.values, ZERO)
        return (candidate.cash >= minimum_cash and final_value > 0
                and all(ZERO <= value <= cap * final_value for value in candidate.values)
                and (max_cash_weight is None or candidate.cash <= max_cash_weight * final_value))

    @lru_cache(maxsize=8192)
    def trade(index, side, quantity):
        fee_tariff = tariffs.get(side)
        if fee_tariff is None:
            raise TariffNotFoundError(f"Missing {side} tariff for {currency}")
        estimate = quote(index, quantity, side)
        commission = price_order(Order(side, estimate.execution_notional), fee_tariff).fee
        execution = estimate.execution_notional
        marked = quantity * marks[index]
        fees = commission + estimate.fx_cost
        cash_flow = execution - fees if side == "SELL" else -execution - fees
        return Trade(ids[index], side, quantity, marked, execution, commission,
                     abs(execution - marked), estimate.fx_cost, cash_flow)

    ranges = []
    for i, asset in enumerate(assets):
        buy = next(mode for mode in asset.executions if mode.order_type == "BUY")
        sell_step, sell_minimum = sell_rules.get(asset.asset_id, (buy.quantity_step, buy.minimum_notional))
        modes = []
        for side, step, minimum, available in (
            ("BUY", buy.quantity_step, buy.minimum_notional, cap * equity / marks[i] - quantities[i]),
            ("SELL", sell_step, sell_minimum, quantities[i]),
        ):
            step = decimal_amount(step, f"{side} quantity step")
            minimum = decimal_amount(minimum, f"{side} minimum")
            if not step:
                raise ValueError(f"{side} quantity step must be positive")
            per_step = quote(i, step, side).execution_notional
            first = max(1, int((minimum / per_step).to_integral_value(rounding="ROUND_CEILING")))
            last = int((available / step).to_integral_value(rounding="ROUND_FLOOR"))
            if first <= last:
                modes.append((side, step, minimum, first, last))
        ranges.append(modes)

    exact = prod(1 + sum(last - first + 1 for _, _, _, first, last in row)
                 for row in ranges) <= EXACT_LIMIT
    options = []
    for i, modes in enumerate(ranges):
        choices = [(initial_values[i], None)]
        for side, step, minimum, first, last in modes:
            if exact or last - first <= 48:
                counts = range(first, last + 1)
            else:
                counts = sorted({first + (last - first) * j // 48 for j in range(49)}
                                | set(range(first, first + 5)))
            for count in counts:
                quantity = step * count
                if side == "SELL" and quantity > quantities[i]:
                    continue
                order = trade(i, side, quantity)
                if order.execution_value < minimum:
                    continue
                delta = order.midpoint_value if side == "BUY" else -order.midpoint_value
                choices.append((initial_values[i] + delta, order))
        options.append(choices)

    # Bound the remaining proceeds so decisions are never pruned just because
    # an earlier asset needs cash that a later sale can supply.
    remaining_credit = [ZERO] * (len(assets) + 1)
    remaining_debit = [ZERO] * (len(assets) + 1)
    for i in reversed(range(len(assets))):
        flows = [order.cash_flow if order else ZERO for _, order in options[i]]
        remaining_credit[i] = remaining_credit[i + 1] + max(flows)
        remaining_debit[i] = remaining_debit[i + 1] + min(flows)

    def expand(frontier, i):
        for candidate in frontier:
            for value, order in options[i]:
                balance = candidate.cash + (order.cash_flow if order else ZERO)
                if balance + remaining_credit[i + 1] < minimum_cash:
                    continue
                if max_cash_weight is not None and balance + remaining_debit[i + 1] > equity * max_cash_weight:
                    continue
                if order is None:
                    yield candidate
                else:
                    yield Candidate(
                        (*candidate.values[:i], value, *candidate.values[i+1:]),
                        (*candidate.trades, order), balance,
                    )

    frontier = [hold]
    for i in range(len(assets)):
        expanded = expand(frontier, i)
        if exact:
            frontier = list(expanded)
        elif i + 1 == len(assets):
            frontier = nlargest(BEAM_WIDTH, (c for c in expanded if feasible(c)), key=score)
        else:
            frontier = nlargest(BEAM_WIDTH, expanded, key=score)
            if hold not in frontier:
                frontier.append(hold)

    before = metrics(hold)
    best = max((c for c in frontier if c.trades and feasible(c)), key=score, default=hold)
    best_gain = metrics(best)[0] - before[0]
    must_invest = max_cash_weight is not None and not feasible(hold)
    if must_invest and not best.trades:
        detail = "No allocation satisfies" if exact else "Bounded search found no allocation satisfying"
        raise AllocationInfeasibleError(f"{detail} maximum cash, weight, and trading constraints")
    chosen = best if must_invest or best_gain > max(minimum_gain, 1e-12) else hold
    after = metrics(chosen)
    ordered = sorted(chosen.trades, key=lambda row: (row.side != "SELL", row.cash_flow < 0, row.asset_id))
    final_equity = chosen.cash + sum(chosen.values, ZERO)
    costs = {
        "broker": sum((order.commission for order in ordered), ZERO),
        "spread": sum((order.spread_cost for order in ordered), ZERO),
        "fx": sum((order.fx_cost for order in ordered), ZERO),
    }

    initial_quantities = dict(zip(ids, quantities))
    final_quantities = initial_quantities.copy()
    for order in ordered:
        final_quantities[order.asset_id] += order.quantity if order.side == "BUY" else -order.quantity

    def positions(shares, values, total):
        return {key: {"quantity": shares[key], "market_value": value, "weight": value / total}
                for key, value in zip(ids, values)}

    def ongoing_cost(values):
        held = [(value, asset.annual_cost) for value, asset in zip(values, assets) if value > 0]
        if any(cost is None for _, cost in held):
            return None
        return sum((value * cost.annual_percent / 100 for value, cost in held), ZERO)

    return {
        "decision": "REBALANCE" if ordered else "HOLD",
        "reason": ("investment_constraint" if must_invest else "utility_improvement" if ordered else
                   "no_trade_clears_utility_threshold" if best.trades else "no_feasible_trade_found"),
        "max_cash_weight": max_cash_weight,
        "search": "exhaustive" if exact else "bounded",
        "global_optimum_guaranteed": exact,
        "best_trade_utility_gain": best_gain if best.trades else None,
        "min_utility_gain_bps": min_gain_bps,
        "utility_before": before[0], "utility_after": after[0], "utility_gain": after[0] - before[0],
        "horizon_real_return_before": before[1], "horizon_real_return_after": after[1],
        "annual_volatility_before": before[2], "annual_volatility_after": after[2],
        "initial": {"cash_before_contribution": cash, "contribution": contribution,
                    "cash": starting_cash, "cash_weight": starting_cash / equity, "equity": equity,
                    "positions": positions(initial_quantities, initial_values, equity), "within_limits": feasible(hold)},
        "final": {"cash": chosen.cash, "cash_weight": chosen.cash / final_equity, "equity": final_equity,
                  "positions": positions(final_quantities, chosen.values, final_equity), "within_limits": feasible(chosen)},
        "orders": [asdict(order) for order in ordered],
        "turnover": sum((order.midpoint_value for order in ordered), ZERO) / equity,
        "costs": {**costs, "total": sum(costs.values(), ZERO)},
        "annual_ongoing_cost_estimate_before": ongoing_cost(initial_values),
        "annual_ongoing_cost_estimate_after": ongoing_cost(chosen.values),
    }


def _read_json(path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream, parse_float=Decimal)


def _run(args, broker_db, broker, simulation):
    ids, targets, mu, covariance, model_day = load_model(args.model_dir, args.strategy)
    day = iso_date(args.as_of) if args.as_of else model_day
    if day < model_day:
        raise ValueError("Valuation date cannot precede the Step 4.9 model")
    account = _read_json(args.holdings)
    if not isinstance(account, dict) or not isinstance(account.get("positions"), dict):
        raise ValueError("Holdings JSON needs a positions object and cash")
    holdings = account["positions"]
    currency = currency_code(account["currency"])
    if currency != currency_code(args.model_currency):
        raise ValueError("Holdings currency must match the Step 4.9 model currency")
    quotes = _read_json(args.quotes) if args.quotes else {}
    if not isinstance(quotes, dict) or any(not isinstance(value, dict) for value in quotes.values()):
        raise ValueError("Quotes JSON must map asset_id to quote objects")
    # Rebalancing uses ordinary orders. PAC executions are outside this scenario.
    quotes = {key: {name: value for name, value in row.items() if name != "pac"}
              for key, row in quotes.items()}
    inflation = (load_italian_hicp(day) if args.inflation is None
                 else InflationAssumption(args.inflation, "manual"))
    with closing(sqlite3.connect(args.etf_db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        assets = load_assets(conn, ids, targets, as_of=day, currency=currency, quotes=quotes,
                             demo_spread_bps=args.demo_spread_bps)
        directions = {"BUY"}
        if any(decimal_amount(value, key) > 0 for key, value in holdings.items()):
            directions.add("SELL")
        tariffs = broker_db.find_tariffs(
            broker, args.plan, directions, currency, as_of=day, simulation=simulation,
        )
        sell_rules = {
            key: (row.get("sell_step", row.get("manual_step", 1)),
                  row.get("sell_minimum", row.get("manual_minimum", 0)))
            for key, row in quotes.items()
        }
        report = rebalance(
            assets, mu, covariance, holdings=holdings, cash=account["cash"],
            contribution=args.contribution, currency=currency, engine=ETFCostEngine(conn),
            tariffs=tariffs, gamma=args.gamma, horizon=args.horizon,
            inflation=inflation.annual_percent / 100, cash_rate=args.cash_rate / 100,
            max_weight=args.max_weight, minimum_cash=args.minimum_cash,
            min_gain_bps=args.min_gain_bps, sell_rules=sell_rules, gross_returns=args.gross_returns,
            max_cash_weight=args.max_cash_weight,
        )
    return {
        "as_of": day, "model_as_of": model_day, "reference_strategy": args.strategy,
        "currency": currency, "broker": broker, "plan": args.plan, "simulation": simulation,
        "demo_spread_bps": args.demo_spread_bps,
        "risk_aversion": args.gamma, "horizon_years": args.horizon, "inflation": asdict(inflation),
        "annual_cash_rate_percent": args.cash_rate, "max_weight": args.max_weight,
        "market_inputs": [dict(asdict(asset), sell_rule=sell_rules.get(asset.asset_id))
                          for asset in assets],
        "minimum_cash": args.minimum_cash, "gross_return_inputs": args.gross_returns,
        "tariffs": {side: {"version_id": item.version_id, "source": item.source, "status": item.status}
                    for side, item in sorted(tariffs.items())},
        **report,
    }


def _write_report(report, output):
    data = json.dumps(report, indent=2, default=str, allow_nan=False) + "\n"
    if output:
        with NamedTemporaryFile(dir=output.parent, delete=False, mode="w", encoding="utf-8") as stream:
            temporary = Path(stream.name)
            try:
                stream.write(data)
                stream.close()
                temporary.replace(output)
            finally:
                temporary.unlink(missing_ok=True)
    print(data, end="")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--holdings", type=Path, required=True)
    parser.add_argument("--quotes", type=Path)
    parser.add_argument("--as-of", help="Trading and valuation date, YYYY-MM-DD")
    parser.add_argument("--broker")
    parser.add_argument("--plan", default="standard")
    parser.add_argument("--simulation", action="store_true", help="Use a registered simulation tariff")
    parser.add_argument("--demo-spread-bps", help="Explicit hypothetical full bid/ask spread")
    parser.add_argument("--demo-fee", help="Explicit hypothetical fixed charge per BUY or SELL")
    parser.add_argument("--contribution", default="0")
    parser.add_argument("--gamma", type=float, default=10)
    parser.add_argument("--horizon", type=float, default=1)
    parser.add_argument("--inflation", type=float, help="Annual percent. Defaults to Italian HICP")
    parser.add_argument("--cash-rate", type=float, default=0, help="Annual nominal percent")
    parser.add_argument("--max-weight", default="0.40")
    parser.add_argument("--max-cash-weight", help="Maximum final cash fraction; 0 requires zero residual")
    parser.add_argument("--minimum-cash", default="0")
    parser.add_argument("--min-gain-bps", default="0")
    parser.add_argument("--gross-returns", action="store_true", help="Deduct annual ETF costs from gross inputs")
    parser.add_argument("--model-currency", default="EUR")
    parser.add_argument("--strategy", default="Maximum_Sharpe", choices=("Maximum_Sharpe", "Mean_Variance"))
    parser.add_argument("--etf-db", type=Path, default=ETF_DB)
    parser.add_argument("--broker-db", type=Path, default=BROKER_DB)
    parser.add_argument("--model-dir", type=Path, default=OPTIMIZATION_DIR)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    demo = args.demo_fee is not None or args.demo_spread_bps is not None
    if demo and (args.demo_fee is None or args.demo_spread_bps is None
                 or args.broker or args.quotes or args.simulation):
        parser.error("Demo requires both --demo-fee and --demo-spread-bps, without broker or quotes")
    if not demo and not (args.as_of and args.broker and args.quotes):
        parser.error("Provide --as-of, --broker and --quotes, or use explicit demo inputs")

    try:
        if demo:
            with TemporaryDirectory() as tmp:
                broker = "Broker demo"
                db = BrokerDatabase(Path(tmp) / "demo.sqlite")
                db.add_plan_version(
                    broker, args.plan, valid_from="1900-01-01", simulation=True,
                    source="Explicit user-supplied demo commission",
                    rules=[OrderCostRule(side, args.model_currency, fixed_fee=args.demo_fee)
                           for side in ("BUY", "SELL")],
                )
                report = _run(args, db, broker, True)
        else:
            report = _run(args, BrokerDatabase(args.broker_db), args.broker, args.simulation)
        _write_report(report, args.output)
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error,
            ETFCostDataError, TariffNotFoundError) as exc:
        parser.exit(2, f"Cannot rebalance portfolio: {exc}\n")


if __name__ == "__main__":
    main()
