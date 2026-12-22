"""Reconstruct monthly feature vintages from dated FRED/ALFRED snapshots."""

import argparse
import csv
import hashlib
import json
import math
import os
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .collection_dates import month_start, next_month

ROOT = Path(__file__).resolve().parents[2]
URL = "https://api.stlouisfed.org/fred/series/observations"
SERIES = {
    "WTI_MOM": ("DCOILWTICO", "last", "mom"),
    "GAS_MOM": ("MHHNGSP", "last", "mom"),
    "ENERGY_CPI_MOM": ("CPIENGSL", "last", "mom"),
    "FIN_STRESS": ("STLFSI4", "mean", "level"),
    "BANK_LENDING": ("DRTSCILM", "carry", "level"),
}


def first_vintage(session, key, series, cache):
    """Discover when this exact ALFRED series first became available."""
    path = cache / f"{series}_first_vintage.json"
    if path.exists():
        payload = json.loads(path.read_text())
        if payload.get("series_id") != series:
            raise ValueError("ALFRED coverage cache does not match the series")
        return date.fromisoformat(payload["first_vintage"])
    try:
        response = session.get(
            "https://api.stlouisfed.org/fred/series/vintagedates",
            params={"series_id": series, "api_key": key, "file_type": "json",
                    "realtime_start": "1776-07-04", "realtime_end": date.today().isoformat(),
                    "sort_order": "asc", "limit": 1},
            timeout=(8, 45),
        )
    except requests.RequestException:
        raise ValueError(f"Cannot inspect ALFRED coverage for {series}") from None
    if response.status_code != 200:
        raise ValueError(f"ALFRED coverage request returned HTTP {response.status_code} for {series}")
    payload = response.json()
    if not payload.get("vintage_dates"):
        raise ValueError(f"ALFRED has no archived vintages for {series}")
    first = date.fromisoformat(payload["vintage_dates"][0])
    cache.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"series_id": series, "first_vintage": first.isoformat()}))
    temporary.replace(path)
    return first


def snapshot(session, key, series, observation_start, vintage, cache):
    query = {
        "series_id": series, "file_type": "json", "observation_start": observation_start,
        "observation_end": vintage.isoformat(), "realtime_start": vintage.isoformat(),
        "realtime_end": vintage.isoformat(), "limit": 100000, "output_type": 1,
    }
    digest = hashlib.sha256(json.dumps(query, sort_keys=True).encode()).hexdigest()
    path = cache / f"{series}_{digest}.json"
    if path.exists():
        payload = json.loads(path.read_text())
    else:
        observations, offset = [], 0
        while True:
            try:
                response = session.get(URL, params={**query, "api_key": key, "offset": offset},
                                       timeout=(8, 45))
                if response.status_code != 200:
                    raise ValueError(f"FRED returned HTTP {response.status_code} for {series} on {vintage}")
                page = response.json()
            except requests.RequestException:
                # requests exceptions can contain the credential-bearing URL.
                raise ValueError(f"FRED connection failed for {series} on {vintage}") from None
            if "observations" not in page or not isinstance(page.get("count"), int):
                raise ValueError(f"Unexpected FRED response for {series} on {vintage}")
            batch = page["observations"]
            observations.extend(batch)
            offset += len(batch)
            if offset >= page["count"]:
                break
            if not batch:
                raise ValueError("FRED pagination stopped before all observations")
        payload = {"query": query, "observations": observations, "retrieved_on": date.today().isoformat()}
        cache.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, sort_keys=True))
        temporary.replace(path)
    if payload["query"] != query:
        raise ValueError("FRED snapshot cache parameters do not match")
    return payload["observations"]


def monthly_features(rows, snapshot_day, aggregation, transform):
    grouped = defaultdict(list)
    for row in rows:
        observed = date.fromisoformat(row["date"])
        if observed > snapshot_day or row["value"] == ".":
            continue
        if not date.fromisoformat(row["realtime_start"]) <= snapshot_day <= date.fromisoformat(row["realtime_end"]):
            raise ValueError("FRED returned a value outside the requested vintage")
        value = float(row["value"])
        if not math.isfinite(value):
            raise ValueError("Non-finite FRED observation")
        grouped[observed.replace(day=1)].append((observed, value))
    aggregated = {}
    for month, points in grouped.items():
        if next_month(month) - timedelta(days=1) > snapshot_day:
            continue
        points.sort()
        aggregated[month] = (sum(value for _, value in points) / len(points)
                             if aggregation == "mean" else points[-1][1])
    if not aggregated:
        return {}
    if aggregation == "carry":
        month, last = min(aggregated), None
        while next_month(month) - timedelta(days=1) <= snapshot_day:
            last = aggregated.get(month, last)
            if last is not None:
                aggregated[month] = last
            month = next_month(month)
    if transform == "level":
        return aggregated
    changes = {}
    for month, value in aggregated.items():
        previous = (month - timedelta(days=1)).replace(day=1)
        if previous in aggregated and aggregated[previous] != 0:
            changes[month] = 100 * (value / aggregated[previous] - 1)
    return changes


def collect(features, first_snapshot, last_snapshot, observation_start, key, cache):
    if first_snapshot > last_snapshot or month_start(observation_start[:7]) > first_snapshot:
        raise ValueError("Observation history and snapshot interval are inconsistent")
    snapshots, result, previous = [], [], {}
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=Retry(
            total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))))
        coverage = {
            series: first_vintage(session, key, series, cache)
            for series in dict.fromkeys(SERIES[feature][0] for feature in features)
        }
        for series, first in coverage.items():
            print(f"ALFRED {series}: first archived vintage {first}", file=sys.stderr)
        month = first_snapshot
        while month <= last_snapshot:
            vintage = next_month(month) - timedelta(days=1)
            if vintage >= date.today():
                raise ValueError("Only completed past snapshot months are supported")
            for feature in features:
                series, aggregation, transform = SERIES[feature]
                if vintage < coverage[series]:
                    snapshots.append({
                        "feature": feature, "series_id": series, "vintage": vintage.isoformat(),
                        "status": "unavailable_before_archive",
                        "first_archived_vintage": coverage[series].isoformat(),
                    })
                    continue
                rows = snapshot(session, key, series, observation_start, vintage, cache)
                values = monthly_features(rows, vintage, aggregation, transform)
                withdrawn = [observed for (observed, key_name) in previous
                             if key_name == feature and observed not in values]
                if withdrawn:
                    raise ValueError(f"Previously observed {feature} months disappeared in {vintage}")
                snapshots.append({"feature": feature, "series_id": series, "vintage": vintage.isoformat(),
                                  "monthly_values": len(values), "status": "ok",
                                  "first_archived_vintage": coverage[series].isoformat()})
                for observed, value in sorted(values.items()):
                    identity = observed, feature
                    if identity not in previous or previous[identity] != value:
                        result.append({"observation_month": observed.isoformat()[:7], "feature": feature,
                                       "available_on": vintage.isoformat(), "value": value})
                        previous[identity] = value
            print(f"FRED snapshot {vintage} complete", file=sys.stderr)
            month = next_month(month)
    return sorted(result, key=lambda row: (row["available_on"], row["observation_month"], row["feature"])), snapshots


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first-snapshot", required=True, help="YYYY-MM; include macro training years")
    parser.add_argument("--last-snapshot", required=True)
    parser.add_argument("--observation-start", default="2000-01-01")
    parser.add_argument("--feature", choices=sorted(SERIES), action="append")
    parser.add_argument("--cache", type=Path, default=ROOT / "data/raw/alfred_snapshots")
    parser.add_argument("--output", type=Path, default=ROOT / "data/processed/macro_vintages.csv")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    key = os.getenv("FRED_API_KEY")
    if not key:
        parser.error("FRED_API_KEY is required in the environment or project .env")
    try:
        date.fromisoformat(args.observation_start)
        rows, sources = collect(args.feature or list(SERIES), month_start(args.first_snapshot),
                                month_start(args.last_snapshot), args.observation_start, key, args.cache)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_suffix(".tmp")
        with temporary.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=["observation_month", "feature", "available_on", "value"])
            writer.writeheader()
            writer.writerows(rows)
        temporary.replace(args.output)
        args.output.with_suffix(".provenance.json").write_text(json.dumps({
            "source": URL, "availability_policy": "Conservative month-end ALFRED snapshot date",
            "warning": "Snapshot availability is an upper bound, not the original publication date",
            "snapshots": sources, "rows": len(rows),
            "skipped_before_archive": sum(row["status"] == "unavailable_before_archive" for row in sources),
        }, indent=2))
        skipped = sum(row["status"] == "unavailable_before_archive" for row in sources)
        print(f"{len(rows)} feature vintages written to {args.output}; "
              f"{skipped} snapshots unavailable before archive")
        if not rows:
            parser.exit(1, "No archived feature observations in the requested period\n")
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"Cannot collect FRED vintages: {exc}\n")


if __name__ == "__main__":
    main()
