"""Monthly point-in-time evaluation of adaptive macro allocation."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ..brokers.broker_database import BrokerDatabase, OrderCostRule, currency_code
from ..etf.etf_cost_engine import ETFCostEngine
from ..models.adaptive_regime_engine import VintagePanel, calibrate, demo_vintages, month_start, next_month, read_vintages, read_feature_manifest
from ..models.regime_conditional_estimates import ReturnPanel, ReturnVintage, estimate, read_returns
from .capital_aware_optimizer import BROKER_DB, ETF_DB, Execution, ZERO
from .cost_aware_rebalancer import _write_report, rebalance
from .macro_portfolio_integration import select_estimate
from .performance_periods import annual_blocks
from .net_performance_backtest import (
    Account, HistoricalAsset, apply_orders, asset_listings, equal_weight_orders, load_market_csv,
)


def evaluate(macro, returns, market, listings, *, start, end, capital, currency, engine,
             tariff_at, gamma=10, max_weight="0.40", max_cash_weight="0", training_months=120,
             min_train=36, validation_months=12, min_return_months=24,
             spaces=("RAW", "PCA"), components=6, window="rolling",sample_start=None,
             selection="predictive",regime_dynamics="independent",markov_prior_mass=5.0,
             max_stale_months=3,candidates=(1,2,3,4,5)):
    """Decide at each month start, settle at the next boundary, then recalibrate."""
    capital = Decimal(str(capital))
    if not capital.is_finite() or capital <= 0 or start > end:
        raise ValueError("Expected positive finite capital and an ordered monthly interval")
    if list(returns.assets) != list(listings):
        raise ValueError("Return asset order and fixed investable universe must match")
    keys = list(listings)
    names = ("adaptive_macro", "equal_weight_periodic", "equal_weight_buy_and_hold")
    accounts = {name: Account(capital, dict.fromkeys(keys, ZERO)) for name in names}
    moments_log = []
    month = start
    previous_marks = None
    # A final boundary is required to measure the last month's realised result.
    while month <= next_month(end):
        sessions = sorted(day for day in market
                          if month.isoformat() <= day < next_month(month).isoformat())
        if not sessions:
            raise ValueError(f"Missing executable market boundary for {month:%Y-%m}")
        day = sessions[0]
        if (date.fromisoformat(day) - month).days > 7 or set(market[day]) != set(keys):
            raise ValueError(f"Missing complete timely executable market boundary on {day}")
        assets, marks = [], {}
        for key in keys:
            quote = market[day][key]
            asset = HistoricalAsset(key, listings[key], quote.bid, quote.ask, quote.fx_rate,
                                    quote.fx_fee_percent, (Execution("BUY", quote.step, quote.minimum),))
            assets.append(asset)
            mark = engine.estimate_trade(listings[key], 1, side="BUY", bid=quote.bid, ask=quote.ask,
                                         account_currency=currency, fx_rate=quote.fx_rate,
                                         fx_fee_percent=quote.fx_fee_percent).mid_notional
            marks[key] = mark
        if previous_marks is not None:
            for account in accounts.values():
                for key in keys:
                    quote = market[day][key]
                    conversion = Decimal(str(quote.fx_rate)) if quote.fx_rate is not None else Decimal(1)
                    account.cash += account.holdings[key] * quote.distribution * conversion
                    account.holdings[key] *= quote.split
                value = account.cash + sum((account.holdings[k] * marks[k] for k in keys), ZERO)
                if value <= 0:
                    raise ValueError("Portfolio exhausted")
                account.history.append({"date": day, "value": value, "cash": account.cash})
        if month > end:
            break

        calibration = calibrate(macro, month, training_months=training_months,
                                min_train=min_train, validation_months=validation_months,
                                spaces=spaces, components=components,window=window,sample_start=sample_start,
                                selection=selection,regime_dynamics=regime_dynamics,
                                markov_prior_mass=markov_prior_mass,max_stale_months=max_stale_months,
                                candidates=candidates)
        moments = estimate(calibration, returns, min_months=min_return_months)
        report = {"currency": currency, "returns_basis": "net_of_ongoing_costs", "calibrations": [moments]}
        _, _, mu, covariance = select_estimate(report, day, currency)
        tariffs = tariff_at(day)
        aware = accounts["adaptive_macro"]
        decision = rebalance(
            assets, mu, covariance, holdings=aware.holdings, cash=aware.cash,
            currency=currency, engine=engine, tariffs=tariffs, gamma=gamma, horizon=1,
            inflation=0, max_weight=max_weight, max_cash_weight=max_cash_weight,
        )
        orders = {"adaptive_macro": decision["orders"]}
        for name in names[1:]:
            if month == start or name == "equal_weight_periodic":
                orders[name] = equal_weight_orders(accounts[name], assets, marks, engine, currency, tariffs)
        for name, trades in orders.items():
            account = accounts[name]
            before = account.cash + sum((account.holdings[k] * marks[k] for k in keys), ZERO)
            costs_before = account.trading_cost
            apply_orders(account, trades)
            after = account.cash + sum((account.holdings[k] * marks[k] for k in keys), ZERO)
            if abs(before - after - account.trading_cost + costs_before) > Decimal("1e-8"):
                raise RuntimeError("Self-financing accounting failed")
            entry = {"date": day, "orders": trades,
                     "tariffs": {side: {"version": t.version_id, "source": t.source}
                                 for side, t in sorted(tariffs.items())}}
            if name == "adaptive_macro":
                entry.update(decision=decision["decision"], search=decision["search"],
                             cash_weight=decision["final"]["cash_weight"], utility_gain=decision["utility_gain"])
            account.decisions.append(entry)
        moments_log.append({"decision_date": day, "signal_cutoff": month.isoformat(),
                            "macro": calibration, "estimates": moments})
        previous_marks = marks
        month = next_month(month)

    results = {}
    periods = len(accounts[names[0]].history)
    for name, account in accounts.items():
        navs = np.array([float(capital), *(float(row["value"]) for row in account.history)])
        changes = navs[1:] / navs[:-1] - 1
        total = navs[-1] / navs[0]
        results[name] = {
            "total_net_return": float(total - 1),
            "annualized_net_return": float(total ** (12 / periods) - 1),
            "annualized_volatility": float(changes.std(ddof=1) * np.sqrt(12)) if periods > 1 else None,
            "maximum_drawdown_monthly": float((1 - navs / np.maximum.accumulate(navs)).max()),
            "final_equity": account.history[-1]["value"],
            "trading_cost": account.trading_cost, "turnover": account.trading_value / capital,
            "final_holdings": account.holdings, "monthly": account.history, "decisions": account.decisions,
            "annual_periods":annual_blocks(capital,account.history,account.decisions[0]["date"]),
        }
    return {"start": start.isoformat(), "end": end.isoformat(), "months": periods,
            "currency": currency, "capital": capital, "gamma": gamma,
            "max_weight": max_weight, "max_cash_weight": max_cash_weight,
            "training_months": training_months if window == "rolling" else None, "min_train": min_train,
            "window":window,"sample_start":str(sample_start) if sample_start else None,
            "selection":selection,"regime_dynamics":regime_dynamics,
            "markov_prior_mass":markov_prior_mass,"max_stale_months":max_stale_months,
            "regime_candidates":list(candidates),
            "model_selection_uses":"historical macro validation; not outer portfolio performance",
            "validation_months": validation_months, "min_return_months": min_return_months,
            "strategies": results,
            "adaptive_excess_net_return": {
                name: results["adaptive_macro"]["total_net_return"] - values["total_net_return"]
                for name, values in results.items() if name != "adaptive_macro"
            },
            "calibrations": moments_log}


def demo(directory, start, end, **calibration_settings):
    from ..etf.database import SCHEMA_PATH
    from .net_performance_backtest import MarketRow

    ids = ["DEMO_A|DEMO|A|EUR", "DEMO_B|DEMO|B|EUR"]
    panel = VintagePanel(demo_vintages(), ("growth", "inflation", "stress"))
    rows, market = [], {}
    month = date(2011, 1, 1)
    # Prices rise on one asset and fall on the other. The fixed synthetic
    # monthly series generates both the estimation data and realised prices.
    for index in range(181):
        prices = (Decimal(100 + index), Decimal(500 - index))
        market[month.isoformat()] = {
            key: MarketRow(price, price, ZERO, Decimal(1))
            for key, price in zip(ids, prices)
        }
        if index:
            previous = (Decimal(99 + index), Decimal(501 - index))
            prior_month = (month - timedelta(days=1)).replace(day=1)
            for key, price, old in zip(ids, prices, previous):
                rows.append(ReturnVintage(prior_month, key, month, float(price / old - 1)))
        month = next_month(month)
    path = directory / "etf.sqlite"
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(SCHEMA_PATH.read_text())
        for i, key in enumerate(ids, 1):
            isin, exchange, ticker, currency = key.split("|")
            conn.execute("INSERT INTO etf_master(isin,fund_name) VALUES (?,?)", (isin, isin))
            conn.execute("""INSERT INTO etf_listings(listing_id,isin,ticker,exchange,trading_currency)
                            VALUES (?,?,?,?,?)""", (i, isin, ticker, exchange, currency))
        conn.commit()
        db = BrokerDatabase(directory / "broker.sqlite")
        db.add_plan_version("Demo", "standard", valid_from="2010-01-01", simulation=True,
                            source="Synthetic zero fee and zero spread, whole shares",
                            rules=[OrderCostRule(side, "EUR") for side in ("BUY", "SELL")])
        result = evaluate(panel, ReturnPanel(rows, ids), market, dict(zip(ids, (1, 2))),
                          start=start, end=end, capital=market[start.isoformat()][ids[0]].ask * 100, currency="EUR",
                          engine=ETFCostEngine(conn), tariff_at=lambda day: db.find_tariffs(
                              "Demo", "standard", {"BUY", "SELL"}, "EUR", as_of=day, simulation=True),
                          max_weight=1,**calibration_settings)
    result["source"] = "Synthetic macro vintages, prices and returns; zero fees/spread; zero cash"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--end", default="2025-12", help="Last completed investment month")
    parser.add_argument("--start", help="Defaults to 35 months before --end")
    parser.add_argument("--vintages", type=Path)
    parser.add_argument("--returns", type=Path)
    parser.add_argument("--market", type=Path)
    parser.add_argument("--feature", action="append")
    parser.add_argument("--feature-manifest", type=Path)
    parser.add_argument("--space", choices=("RAW", "PCA"), action="append")
    parser.add_argument("--components", type=int, default=6)
    parser.add_argument("--asset", action="append")
    parser.add_argument("--capital", default="10000")
    parser.add_argument("--currency", default="EUR")
    parser.add_argument("--broker")
    parser.add_argument("--plan", default="standard")
    parser.add_argument("--simulation", action="store_true")
    parser.add_argument("--etf-db", type=Path, default=ETF_DB)
    parser.add_argument("--broker-db", type=Path, default=BROKER_DB)
    parser.add_argument("--gamma", type=float, default=10)
    parser.add_argument("--max-weight", default="0.40")
    parser.add_argument("--max-cash-weight", default="0")
    parser.add_argument("--training-months", type=int, default=120)
    parser.add_argument("--window",choices=("rolling","expanding"),default="rolling")
    parser.add_argument("--sample-start")
    parser.add_argument("--selection",choices=("predictive","silhouette"),default="predictive")
    parser.add_argument("--regime-dynamics",choices=("independent","markov"),default="independent")
    parser.add_argument("--markov-prior-mass",type=float,default=5.0)
    parser.add_argument("--max-stale-months",type=int,default=3)
    parser.add_argument("--clusters",type=int,nargs="+",default=[1,2,3,4,5])
    parser.add_argument("--min-train", type=int, default=36)
    parser.add_argument("--validation-months", type=int, default=12)
    parser.add_argument("--min-return-months", type=int, default=24)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not args.demo and not all((args.vintages, args.returns, args.market, (args.feature or args.feature_manifest), args.asset, args.broker)):
        parser.error("Provide vintages, returns, market, features, assets and broker, or --demo")
    try:
        end = month_start(args.end)
        ordinal = end.year * 12 + end.month - 1 - 35
        start = month_start(args.start) if args.start else date(ordinal // 12, ordinal % 12 + 1, 1)
        if args.demo:
            if any((args.vintages, args.returns, args.market, (args.feature or args.feature_manifest), args.asset, args.broker, args.space)):
                raise ValueError("Demo supplies its own fixed scenario")
            with TemporaryDirectory() as tmp:
                result = demo(Path(tmp), start, end,window=args.window,
                    sample_start=month_start(args.sample_start) if args.sample_start else None,
                    selection=args.selection,regime_dynamics=args.regime_dynamics,
                    markov_prior_mass=args.markov_prior_mass,max_stale_months=args.max_stale_months,
                    candidates=args.clusters,components=args.components,training_months=args.training_months,
                    min_train=args.min_train,validation_months=args.validation_months,
                    min_return_months=args.min_return_months)
        else:
            currency = currency_code(args.currency)
            if args.feature and args.feature_manifest:
                raise ValueError("Choose --feature or --feature-manifest")
            features = (read_feature_manifest(args.feature_manifest, start)
                        if args.feature_manifest else args.feature)
            macro = VintagePanel(read_vintages(args.vintages), features)
            returns = ReturnPanel(read_returns(args.returns), args.asset)
            market = load_market_csv(args.market, args.asset, (next_month(end) + timedelta(days=7)).isoformat())
            db = BrokerDatabase(args.broker_db)
            def tariffs(day):
                items = db.find_tariffs(args.broker, args.plan, {"BUY", "SELL"}, currency,
                                       as_of=day, simulation=args.simulation)
                if not args.simulation and any(item.source_checked_on > day for item in items.values()):
                    raise ValueError(f"Tariff source verified after {day}")
                return items
            with closing(sqlite3.connect(args.etf_db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                result = evaluate(
                    macro, returns, market, asset_listings(conn, args.asset), start=start, end=end,
                    capital=args.capital, currency=currency, engine=ETFCostEngine(conn), tariff_at=tariffs,
                    gamma=args.gamma, max_weight=args.max_weight, max_cash_weight=args.max_cash_weight,
                    training_months=args.training_months, min_train=args.min_train,
                    validation_months=args.validation_months, min_return_months=args.min_return_months,
                    spaces=args.space or ("RAW", "PCA"), components=args.components,window=args.window,
                    sample_start=month_start(args.sample_start) if args.sample_start else None,
                    selection=args.selection,regime_dynamics=args.regime_dynamics,
                    markov_prior_mass=args.markov_prior_mass,max_stale_months=args.max_stale_months,
                    candidates=args.clusters)
            result["source"] = {"macro": str(args.vintages), "returns": str(args.returns),
                                "market": str(args.market), "broker": args.broker, "simulation": args.simulation}
        _write_report(result, args.output)
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, LookupError, RuntimeError) as exc:
        parser.exit(2, f"Cannot evaluate adaptive walk-forward: {exc}\n")


if __name__ == "__main__":
    main()
