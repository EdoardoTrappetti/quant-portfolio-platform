"""Acquire real ETF bars with OpenBB and export dated total-return inputs."""

import argparse
import csv
import importlib.metadata
import json
import math
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from .collection_dates import month_start, next_month

ROOT = Path(__file__).resolve().parents[2]


def fetch_bars(symbol, start, end):
    try:
        from openbb_yfinance.models.equity_historical import YFinanceEquityHistoricalFetcher as Fetcher
    except ImportError:
        raise ValueError("Install requirements-openbb.txt in a separate environment") from None
    query = Fetcher.transform_query({
        "symbol": symbol, "start_date": start, "end_date": end,
        "interval": "1d", "include_actions": True, "adjustment": "splits_only",
    })
    raw = Fetcher.extract_data(query, None)
    return [row.model_dump(mode="json") for row in Fetcher.transform_data(query, raw)]


def normalize(bars):
    output = {}
    for row in bars:
        day = date.fromisoformat(str(row["date"])[:10])
        close = float(row["close"])
        adjusted = float(row.get("adj_close") or row.get("adjusted_close") or close)
        dividend = float(row.get("dividend") or 0)
        split = float(row.get("split_ratio") or 0)
        if day in output or any(not math.isfinite(x) for x in (close, adjusted, dividend, split)):
            raise ValueError(f"Duplicate date or invalid data on {day}")
        if min(close, adjusted) <= 0 or dividend < 0 or split < 0:
            raise ValueError(f"Invalid price or action on {day}")
        output[day] = {"close": close, "adjusted": adjusted, "dividend": dividend, "split": split}
    if not output:
        raise ValueError("Provider returned no prices")
    return dict(sorted(output.items()))


def monthly_returns(bars, asset_id):
    months = {}
    previous_close, wealth = None, 1.0
    for day, row in bars.items():
        if previous_close is not None:
            # Provider prices and distributions are split-adjusted together.
            wealth *= (row["close"] + row["dividend"]) / previous_close
        previous_close = row["close"]
        months[day.replace(day=1)] = (day, wealth)
    rows = []
    for month, (_, value) in sorted(months.items()):
        previous_month = (month - timedelta(days=1)).replace(day=1)
        if previous_month not in months:
            continue
        # End-of-month reference date is not complete until the month ends.
        # The additional day avoids same-session use of a closing observation.
        available = next_month(month)
        if available > date.today():
            continue
        rows.append({"return_month": str(month)[:7], "asset_id": asset_id,
                     "available_on": available.isoformat(),
                     "total_return": value / months[previous_month][1] - 1})
    return rows


def write_csv(path, fields, rows):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def execution_proxy(series, start, end, spread_bps):
    """Explicit close-price simulation for accumulating, split-free listings."""
    spread = Decimal(str(spread_bps)) / 20000
    if not 0 <= spread < 1:
        raise ValueError("Spread must be in [0,20000) basis points")
    if any(row["split"] not in (0, 1) or row["dividend"] != 0
           for bars in series.values() for row in bars.values()):
        raise ValueError("Close proxy requires accumulating listings with no observed splits/distributions")
    common = set.intersection(*(set(bars) for bars in series.values()))
    rows = []
    month = month_start(start[:7])
    terminal = month_start(end[:7])
    while month <= terminal:
        dates = sorted(day for day in common if day.year == month.year and day.month == month.month)
        if not dates:
            raise ValueError(f"No common execution session for {month:%Y-%m}")
        execution = dates[0]
        if (execution - month).days > 7:
            raise ValueError(f"First available execution is stale in {month:%Y-%m}")
        for asset, bars in series.items():
            mid = Decimal(str(bars[execution]["close"]))
            rows.append({"date": execution.isoformat(), "asset_id": asset,
                         "available_on": execution.isoformat(),
                         "bid": str(mid * (1 - spread)), "ask": str(mid * (1 + spread)),
                         "distribution": 0, "split_ratio": 1})
        month = next_month(month)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default="2010-01-01")
    parser.add_argument("--end", required=True, help="Exclusive download endpoint")
    parser.add_argument("--asset", action="append", required=True)
    parser.add_argument("--db", type=Path, default=ROOT / "data/etf/etf_database.sqlite")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=ROOT / "data/raw/openbb_bars")
    parser.add_argument("--execution-proxy-spread-bps",
                        help="Explicit hypothetical spread around real closes, not historical bid/ask")
    parser.add_argument("--execution-start", help="First month of simulated execution (YYYY-MM)")
    parser.add_argument("--execution-end", help="Final valuation boundary month (YYYY-MM)")
    args = parser.parse_args()
    try:
        start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
        if start >= end or end > date.today() + timedelta(days=1):
            raise ValueError("Download dates must be ordered and not in the future")
        if len(set(args.asset)) != len(args.asset):
            raise ValueError("Duplicate asset ID")
        if args.execution_proxy_spread_bps is not None and not all((args.execution_start, args.execution_end)):
            raise ValueError("Execution proxy requires --execution-start and --execution-end")
        currencies = {asset.split("|")[-1] for asset in args.asset}
        if len(currencies) != 1:
            raise ValueError("ETF total returns must share one reference currency; convert foreign listings first")
        args.output_dir.mkdir(parents=True, exist_ok=True)
        args.cache.mkdir(parents=True, exist_ok=True)
        series, provenance, returns = {}, [], []
        with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            for asset in args.asset:
                isin, exchange, ticker, currency = asset.split("|")
                row = conn.execute(
                    """SELECT l.yahoo_ticker,m.distribution_policy FROM etf_listings l
                       JOIN etf_master m ON m.isin=l.isin WHERE l.isin=? AND l.exchange=?
                       AND l.ticker=? AND l.trading_currency=?""", (isin, exchange, ticker, currency),
                ).fetchone()
                if not row or not row[0]:
                    raise ValueError(f"No Yahoo ticker mapping in database for {asset}")
                symbol, policy = row
                if args.execution_proxy_spread_bps is not None and (policy or "").casefold() != "accumulating":
                    raise ValueError(f"Execution proxy supports accumulating ETFs only: {asset}")
                cache = args.cache / f"{symbol}_{start}_{end}.json"
                if cache.exists():
                    payload = json.loads(cache.read_text())
                else:
                    data = fetch_bars(symbol, str(start), str(end))
                    payload = {"symbol": symbol, "start": str(start), "end": str(end),
                               "retrieved_on": date.today().isoformat(),
                               "provider": "OpenBB openbb-yfinance", "bars": data}
                    temporary = cache.with_suffix(".tmp")
                    temporary.write_text(json.dumps(payload, default=str))
                    temporary.replace(cache)
                if (payload["symbol"], payload["start"], payload["end"]) != (symbol, str(start), str(end)):
                    raise ValueError("Cached market request does not match")
                bars = normalize(payload["bars"])
                series[asset] = bars
                returns.extend(monthly_returns(bars, asset))
                provenance.append({"asset_id": asset, "symbol": symbol, "cache": str(cache),
                                   "retrieved_on": payload["retrieved_on"], "sessions": len(bars)})
        write_csv(args.output_dir / "etf_monthly_vintages.csv",
                  ["return_month", "asset_id", "available_on", "total_return"], returns)
        if args.execution_proxy_spread_bps is not None:
            rows = execution_proxy(series, args.execution_start + "-01",
                                   args.execution_end + "-01", args.execution_proxy_spread_bps)
            write_csv(args.output_dir / "monthly_market_proxy.csv",
                      ["date", "asset_id", "available_on", "bid", "ask", "distribution", "split_ratio"], rows)
        versions = {}
        for package in ("openbb-core", "openbb-yfinance"):
            try:
                versions[package] = importlib.metadata.version(package)
            except importlib.metadata.PackageNotFoundError:
                versions[package] = "cache replay"
        manifest = {
            "sources": provenance, "versions": versions,
            "return_availability_policy": "Month complete at next calendar month; strict-before cutoff",
            "vintage_warning": "Latest provider history; historical revisions cannot be reconstructed from this download",
            "execution_proxy_spread_bps": args.execution_proxy_spread_bps,
            "execution_warning": "Close-based hypothetical fills. Not observed historical quotes.",
        }
        (args.output_dir / "market_provenance.json").write_text(json.dumps(manifest, indent=2))
        print(f"{len(returns)} real monthly ETF returns written to {args.output_dir}")
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        parser.exit(2, f"Cannot collect OpenBB market data: {exc}\n")


if __name__ == "__main__":
    main()
