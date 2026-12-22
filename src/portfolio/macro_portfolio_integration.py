"""Apply dated macro-conditional ETF estimates to executable long-only portfolios."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ..brokers.broker_database import BrokerDatabase, OrderCostRule, currency_code, decimal_amount, iso_date
from ..etf.etf_cost_engine import ETFCostEngine
from .capital_aware_optimizer import BROKER_DB, ETF_DB, load_assets
from .cost_aware_rebalancer import _read_json, _write_report, rebalance
from .inflation import InflationAssumption, load_italian_hicp


def select_estimate(report, as_of, currency):
    """Require a successful calibration for the actual decision month."""
    day = date.fromisoformat(iso_date(as_of))
    if currency_code(report["currency"]) != currency_code(currency):
        raise ValueError("Estimate currency and account currency differ")
    if report["returns_basis"] != "net_of_ongoing_costs":
        raise ValueError("Integration requires total returns already net of ongoing costs")
    candidates = [row for row in report["calibrations"] if row["decision_month"] == str(day)[:7]]
    if len(candidates) != 1:
        raise ValueError("Expected exactly one calibration for the decision month")
    row = candidates[0]
    if row["status"] != "ok":
        raise ValueError("Macro estimates unavailable for the decision month")
    cutoff = date.fromisoformat(row["information_before"])
    if cutoff != day.replace(day=1):
        raise ValueError("Estimate cutoff does not match the decision month")
    if not row["paired_months"]:
        raise ValueError("Missing temporal provenance for ETF estimates")
    for pair in row["paired_months"]:
        month = date.fromisoformat(pair["return_month"] + "-01")
        if (month >= cutoff or date.fromisoformat(pair["latest_return_available_on"]) >= cutoff
                or date.fromisoformat(pair["latest_input_available_on"]) >= month):
            raise ValueError("An input was unavailable at the stated decision cutoff")
    ids = row["assets"]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("Invalid estimate asset IDs")
    if set(row["annual_expected_returns"]) != set(ids) or set(row["annual_covariance"]) != set(ids):
        raise ValueError("Moment asset IDs differ")
    if any(set(values) != set(ids) for values in row["annual_covariance"].values()):
        raise ValueError("Covariance columns differ from estimate assets")
    mu = np.array([row["annual_expected_returns"][key] for key in ids], dtype=float)
    cov = np.array([[row["annual_covariance"][key][other] for other in ids] for key in ids], dtype=float)
    probabilities = np.array(row["regime_probabilities"], dtype=float)
    if (not np.isfinite(mu).all() or not np.isfinite(cov).all()
            or not np.allclose(cov, cov.T, atol=1e-10, rtol=0)
            or np.linalg.eigvalsh(cov).min() < -1e-10):
        raise ValueError("Invalid conditional moments")
    if (probabilities.ndim != 1 or len(probabilities) < 1 or not np.isfinite(probabilities).all()
            or np.any(probabilities < 0) or not np.isclose(probabilities.sum(), 1)):
        raise ValueError("Invalid regime probabilities")
    return row, ids, mu, cov


def allocate(conn, database, estimates, account, quotes, *, as_of, broker, plan="standard",
             simulation=False, contribution=0, gamma=10, horizon=1, inflation=0,
             max_weight="0.40", max_cash_weight="0", min_gain_bps=0, cash_rate=0):
    currency = currency_code(account["currency"])
    row, ids, mu, cov = select_estimate(estimates, as_of, currency)
    if set(quotes) != set(ids):
        raise ValueError("Provide a quote for every estimate asset and no additional assets")
    manual_quotes = {key: {name: value for name, value in quote.items() if name != "pac"}
                     for key, quote in quotes.items()}
    assets = load_assets(conn, ids, np.repeat(1 / len(ids), len(ids)),
                         as_of=as_of, currency=currency, quotes=manual_quotes)
    holdings = account["positions"]
    sides = {"BUY"}
    if any(decimal_amount(value, key) > 0 for key, value in holdings.items()):
        sides.add("SELL")
    tariffs = database.find_tariffs(broker, plan, sides, currency, as_of=as_of, simulation=simulation)
    sell_rules = {
        key: (quote.get("sell_step", quote.get("manual_step", 1)),
              quote.get("sell_minimum", quote.get("manual_minimum", 0)))
        for key, quote in quotes.items()
    }
    result = rebalance(
        assets, mu, cov, holdings=holdings, cash=account["cash"], contribution=contribution,
        currency=currency, engine=ETFCostEngine(conn), tariffs=tariffs,
        gamma=gamma, horizon=horizon, inflation=inflation, cash_rate=cash_rate,
        max_weight=max_weight, max_cash_weight=max_cash_weight, min_gain_bps=min_gain_bps,
        sell_rules=sell_rules,
    )
    return {
        "as_of": as_of, "mode": "rebalance" if any(decimal_amount(v, k) > 0 for k, v in holdings.items())
        else "initial_allocation",
        "currency": currency, "broker": broker, "plan": plan, "simulation": simulation,
        "estimate_provenance": row, "gamma": gamma, "horizon_years": horizon,
        "max_weight": max_weight, "inflation_annual_decimal": inflation,
        "cash_rate_annual_decimal": cash_rate,
        "market_inputs": quotes,
        "tariffs": {side: {"version_id": item.version_id, "source": item.source}
                    for side, item in sorted(tariffs.items())},
        **result,
    }


def demo(directory):
    from ..models.adaptive_regime_engine import VintagePanel, calibrate, demo_vintages
    from ..models.regime_conditional_estimates import ReturnPanel, demo_returns, estimate
    from ..etf.database import SCHEMA_PATH

    ids = ["DEMO_A|DEMO|A|EUR", "DEMO_B|DEMO|B|EUR"]
    cutoff = "2025-12-01"
    calibration = calibrate(VintagePanel(demo_vintages(), ("growth", "inflation", "stress")),
                            date.fromisoformat(cutoff), components=2)
    moments = estimate(calibration, ReturnPanel(demo_returns(ids), ids))
    report = {"currency": "EUR", "returns_basis": "net_of_ongoing_costs",
              "source": "synthetic demo", "calibrations": [moments]}
    db_path = directory / "etf.sqlite"
    with closing(sqlite3.connect(db_path)) as conn:
        conn.executescript(SCHEMA_PATH.read_text())
        for index, key in enumerate(ids, 1):
            isin, exchange, ticker, currency = key.split("|")
            conn.execute("INSERT INTO etf_master(isin,fund_name) VALUES (?,?)", (isin, isin))
            conn.execute("""INSERT INTO etf_listings(listing_id,isin,ticker,exchange,trading_currency)
                            VALUES (?,?,?,?,?)""", (index, isin, ticker, exchange, currency))
            conn.execute("INSERT INTO etf_prices(listing_id,price_date,close_price) VALUES (?,?,?)",
                         (index, cutoff, 101.95))
            ETFCostEngine(conn).record_ter(isin, "0.20", valid_from="2025-01-01", source="Synthetic demo")
        conn.commit()
    broker = BrokerDatabase(directory / "brokers.sqlite")
    broker.add_plan_version("Demo", "standard", valid_from="2025-01-01", simulation=True,
                            source="Synthetic fee 1 EUR per BUY or SELL",
                            rules=[OrderCostRule(side, "EUR", fixed_fee=1) for side in ("BUY", "SELL")])
    quotes = {key: {"date": cutoff, "bid": "101.90", "ask": "102.00", "manual_step": "1"} for key in ids}
    account = {"currency": "EUR", "cash": "5000", "positions": {}}
    with closing(sqlite3.connect(db_path)) as conn:
        result = allocate(conn, broker, report, account, quotes, as_of=cutoff, broker="Demo",
                          simulation=True, max_weight="0.65", max_cash_weight="0", inflation=0.02)
    result["demo_assumptions"] = "Synthetic macro/ETF returns, prices, spread, fees, inflation, whole-share quantities and strictly zero cash"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--estimates", type=Path)
    parser.add_argument("--holdings", type=Path)
    parser.add_argument("--quotes", type=Path)
    parser.add_argument("--as-of")
    parser.add_argument("--broker")
    parser.add_argument("--plan", default="standard")
    parser.add_argument("--simulation", action="store_true")
    parser.add_argument("--contribution", default="0")
    parser.add_argument("--gamma", type=float, default=10)
    parser.add_argument("--horizon", type=float, default=1)
    parser.add_argument("--inflation", type=float)
    parser.add_argument("--cash-rate", type=float, default=0)
    parser.add_argument("--max-weight", default="0.40")
    parser.add_argument("--max-cash-weight", default="0")
    parser.add_argument("--min-gain-bps", default="0")
    parser.add_argument("--etf-db", type=Path, default=ETF_DB)
    parser.add_argument("--broker-db", type=Path, default=BROKER_DB)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.demo and any((args.estimates, args.holdings, args.quotes, args.as_of, args.broker)):
        parser.error("--demo supplies its own scenario")
    if not args.demo and not all((args.estimates, args.holdings, args.quotes, args.as_of, args.broker)):
        parser.error("Provide --estimates --holdings --quotes --as-of --broker or use --demo")
    try:
        if args.demo:
            with TemporaryDirectory() as tmp:
                result = demo(Path(tmp))
        else:
            day = iso_date(args.as_of)
            inflation = (load_italian_hicp(day) if args.inflation is None
                         else InflationAssumption(args.inflation, "manual"))
            with closing(sqlite3.connect(args.etf_db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                result = allocate(
                    conn, BrokerDatabase(args.broker_db), _read_json(args.estimates),
                    _read_json(args.holdings), _read_json(args.quotes), as_of=day, broker=args.broker,
                    plan=args.plan, simulation=args.simulation, contribution=args.contribution,
                    gamma=args.gamma, horizon=args.horizon, inflation=inflation.annual_percent / 100,
                    cash_rate=args.cash_rate / 100, max_weight=args.max_weight,
                    max_cash_weight=args.max_cash_weight, min_gain_bps=args.min_gain_bps,
                )
                result["inflation"] = inflation.__dict__
        _write_report(result, args.output)
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, LookupError) as exc:
        parser.exit(2, f"Cannot integrate macro portfolio estimates: {exc}\n")


if __name__ == "__main__":
    main()
