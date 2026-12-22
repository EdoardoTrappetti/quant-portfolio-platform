"""Estimate monthly ETF return moments conditional on macro-regime probabilities."""

import argparse
import csv
import json
import re
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite
from pathlib import Path

import numpy as np

from .adaptive_regime_engine import month_start, next_month


@dataclass(frozen=True)
class ReturnVintage:
    month: date
    asset_id: str
    available_on: date
    value: float


class ReturnPanel:
    def __init__(self, rows, assets):
        self.assets = tuple(assets)
        if not self.assets or len(self.assets) != len(set(self.assets)) or any(not asset for asset in self.assets):
            raise ValueError("Specify a fixed list of distinct ETF asset IDs")
        wanted = set(self.assets)
        values = defaultdict(dict)
        for row in rows:
            if row.asset_id not in wanted:
                continue
            if row.month.day != 1 or row.available_on < next_month(row.month) - timedelta(days=1):
                raise ValueError(f"Return became available before month-end: {row.asset_id}, {row.month}")
            if not isfinite(row.value) or row.value < -1:
                raise ValueError(f"Invalid total return: {row.asset_id}, {row.month}")
            key = row.month, row.asset_id
            if row.available_on in values[key]:
                raise ValueError(f"Duplicate return vintage: {row.asset_id}, {row.month}, {row.available_on}")
            values[key][row.available_on] = row.value
        self.series = {}
        for key, series in values.items():
            rows = sorted(series.items())
            self.series[key] = (tuple(day for day, _ in rows), tuple(value for _, value in rows))

    def before(self, month, cutoff):
        row = []
        for asset in self.assets:
            dates, values = self.series.get((month, asset), ((), ()))
            index = bisect_left(dates, cutoff) - 1
            if index < 0:
                return None
            row.append((dates[index], values[index]))
        return row


def read_returns(path):
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        required = {"return_month", "asset_id", "available_on", "total_return"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("Returns CSV needs return_month,asset_id,available_on,total_return")
        for row in reader:
            try:
                yield ReturnVintage(month_start(row["return_month"]), row["asset_id"].strip(),
                                    date.fromisoformat(row["available_on"]), float(row["total_return"]))
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValueError(f"{path}:{reader.line_num}: {exc}") from exc


def _probabilities(values, size=None):
    array = np.asarray(values, dtype=float)
    if (array.ndim != 1 or len(array) < 1 or (size is not None and len(array) != size)
            or not np.isfinite(array).all() or np.any(array < 0)
            or not np.isclose(array.sum(), 1, atol=1e-8, rtol=0)):
        raise ValueError("Invalid regime probability vector")
    return array / array.sum()


def _moments(values, weights):
    normalized = weights / weights.sum()
    mean = normalized @ values
    centered = values - mean
    cov = (centered.T * normalized) @ centered
    return mean, cov


def _mixture(weights, means, covariances):
    mean = weights @ means
    centered = means - mean
    cov = np.sum(weights[:, None, None] * covariances, axis=0) + (centered.T * weights) @ centered
    return mean, (cov + cov.T) / 2


def estimate(calibration, panel, *, min_months=24, shrinkage_months=12):
    """Pair each historical decision with its own completed month's return, once."""
    if min_months < 2 or not isfinite(shrinkage_months) or shrinkage_months <= 0:
        raise ValueError("Expected min_months >= 2 and positive finite shrinkage_months")
    cutoff = month_start(calibration["decision_month"])
    if date.fromisoformat(calibration["information_before"]) != cutoff:
        raise ValueError("Calibration cutoff must match the first day of its decision month")
    result = {"decision_month": calibration["decision_month"],
              "information_before": cutoff.isoformat(), "assets": list(panel.assets)}
    if calibration["status"] != "ok":
        return dict(result, status="unavailable", reason="Macro calibration unavailable")
    if "historical_signals" not in calibration:
        raise ValueError("Regenerate the 4.15.1 report to include historical_signals")

    current = _probabilities(calibration["regime_probabilities"])
    paired, weights, returns, seen = [], [], [], set()
    for signal in sorted(calibration["historical_signals"], key=lambda row: row["decision_month"]):
        month = month_start(signal["decision_month"])
        observation = month_start(signal["observation_month"])
        release = date.fromisoformat(signal["latest_input_available_on"])
        if (month >= cutoff or observation >= month or month in seen
                or not next_month(observation) - timedelta(days=1) <= release < month):
            raise ValueError(f"Invalid or duplicate point-in-time signal for {month:%Y-%m}")
        seen.add(month)
        probabilities = _probabilities(signal["probabilities"], len(current))
        available = panel.before(month, cutoff)
        if available is None:
            continue
        dates, values = zip(*available)
        paired.append({"return_month": month.isoformat()[:7],
                       "macro_observation_month": signal["observation_month"],
                       "latest_input_available_on": release.isoformat(),
                       "latest_return_available_on": max(dates).isoformat()})
        weights.append(probabilities)
        returns.append(values)

    result.update(regime_scope=calibration["regime_scope"], selected_model=calibration["selected_model"],
                  regime_probabilities=current.tolist(), paired_months=paired,
                  observations=len(paired))
    if len(paired) < min_months:
        return dict(result, status="unavailable", reason="Insufficient completed common ETF months")

    values, memberships = np.asarray(returns), np.asarray(weights)
    base_mean, base_cov = _moments(values, np.ones(len(values)))
    means, covariances, regimes = [], [], []

    def moments_report(mean, cov):
        return {
            "annual_expected_returns": dict(zip(panel.assets, (12 * mean).tolist())),
            "annual_covariance": {
                key: dict(zip(panel.assets, row)) for key, row in zip(panel.assets, (12 * cov).tolist())
            },
        }

    for index, membership in enumerate(memberships.T):
        mass = float(membership.sum())
        effective = float(np.sum((membership / mass) ** 2)) ** -1 if mass > 0 else 0.0
        support = min(effective, mass)
        strength = support / (support + shrinkage_months) if effective >= 2 else 0.0
        if strength:
            mean, cov = _moments(values, membership)
            mean, cov = _mixture(np.array([strength, 1 - strength]),
                                 np.array([mean, base_mean]), np.array([cov, base_cov]))
        else:
            mean, cov = base_mean, base_cov
        means.append(mean)
        covariances.append(cov)
        regimes.append({"regime": index, "probability": current[index], "effective_months": effective,
                        "membership_mass": mass, "conditional_weight": strength,
                        **moments_report(mean, cov)})

    mean, cov = _mixture(current, np.asarray(means), np.asarray(covariances))
    return dict(result, status="ok", unconditional=moments_report(base_mean, base_cov), regimes=regimes,
                **moments_report(mean, cov))


def demo_returns(assets):
    rng = np.random.default_rng(4152)
    month = date(2011, 1, 1)
    for index in range(180):
        following = next_month(month)
        common = rng.normal(scale=0.02)
        for asset_index, asset in enumerate(assets):
            value = (0.004 + ((index // 4) % 3 - 1) * (asset_index + 1) * 0.003
                     + common + rng.normal(scale=0.01))
            yield ReturnVintage(month, asset, following + timedelta(days=2), value)
        month = following


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--regimes", type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--returns", type=Path)
    source.add_argument("--demo", action="store_true")
    parser.add_argument("--asset", action="append")
    parser.add_argument("--currency", default="EUR", help="Common reference currency of ETF returns")
    parser.add_argument("--min-months", type=int, default=24)
    parser.add_argument("--shrinkage-months", type=float, default=12)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.returns and not args.asset:
        parser.error("--returns requires a fixed list of --asset IDs")
    try:
        if not re.fullmatch("[A-Z]{3}", args.currency):
            raise ValueError("Currency must be a three-letter uppercase code")
        report = json.loads(args.regimes.read_text(encoding="utf-8"))
        if not report["calibrations"]:
            raise ValueError("Regime report has no calibrations")
        if not args.demo and report.get("source") == "synthetic demo":
            raise ValueError("Use actual macro vintages with actual ETF returns")
        assets = args.asset or ("ETF_DEMO_A", "ETF_DEMO_B")
        rows = demo_returns(assets) if args.demo else read_returns(args.returns)
        panel = ReturnPanel(rows, assets)
        estimates = [estimate(item, panel, min_months=args.min_months,
                              shrinkage_months=args.shrinkage_months)
                     for item in report["calibrations"]]
        output = json.dumps({
            "currency": args.currency,
            "returns_basis": "net_of_ongoing_costs",
            "regime_source": str(args.regimes),
            "returns_source": "synthetic demo" if args.demo else str(args.returns),
            "units": "annual decimal returns and covariance of decimal returns",
            "min_months": args.min_months, "shrinkage_months": args.shrinkage_months,
            "calibrations": estimates,
        }, indent=2, allow_nan=False) + "\n"
        if args.output:
            args.output.write_text(output, encoding="utf-8")
        print(output, end="")
        return 0 if all(item["status"] == "ok" for item in estimates) else 1
    except (KeyError, TypeError, OSError, ValueError) as exc:
        parser.exit(2, f"Cannot estimate regime-conditional ETF moments: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
