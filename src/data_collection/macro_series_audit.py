"""Audit FRED/ALFRED coverage, revisions and explicitly selected series comparisons."""

import argparse
import csv
import hashlib
import json
import math
import os
import re
from datetime import date
from itertools import combinations
from pathlib import Path

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .fred_vintage_collector import ROOT, SERIES, snapshot

BASE = "https://api.stlouisfed.org/fred/"
IDENTIFIER = re.compile(r"[A-Za-z0-9_]+")
DEFAULT_SERIES = tuple(dict.fromkeys([*(item[0] for item in SERIES.values()),
                                     "STLFSI", "STLFSI2", "STLFSI3",
                                     "MCOILWTICO", "WUIGLOBALWEIGHTAVG", "WUPI"]))


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"Invalid series identifier: {value!r}")
    return value


class AuditClient:
    def __init__(self, key, cache, session):
        self.key, self.cache, self.session = key, Path(cache), session

    def get(self, endpoint, params):
        request = {"endpoint": endpoint, "params": {**params, "file_type": "json"}}
        digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        path = self.cache / f"{digest}.json"
        if path.exists():
            cached = json.loads(path.read_text())
            if cached["request"] != request:
                raise ValueError("Audit cache does not match request")
            return cached["response"]
        try:
            response = self.session.get(BASE + endpoint,
                                        params={**request["params"], "api_key": self.key},
                                        timeout=(8, 40))
            if response.status_code != 200:
                try:
                    detail = str(response.json().get("error_message", "No API explanation"))
                except ValueError:
                    detail = "Non-JSON API response"
                detail = detail.replace(self.key, "[REDACTED]")
                raise ValueError(f"FRED HTTP {response.status_code}: {detail[:500]}")
            payload = response.json()
        except requests.RequestException:
            raise ValueError("FRED request failed; no credential-bearing URL logged") from None
        self.cache.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({
            "request": request, "retrieved_on": date.today().isoformat(), "response": payload,
        }, sort_keys=True))
        temporary.replace(path)
        return payload

    def metadata(self, series, as_of):
        records = self.get("series", {
            "series_id": series, "realtime_start": str(as_of), "realtime_end": str(as_of),
        }).get("seriess", [])
        if len(records) != 1 or records[0]["id"] != series:
            raise ValueError(f"Unexpected series metadata for {series}")
        return records[0]

    def vintages(self, series, as_of):
        result, offset = [], 0
        while True:
            payload = self.get("series/vintagedates", {
                "series_id": series, "realtime_start": "1776-07-04", "realtime_end": str(as_of),
                "sort_order": "asc", "limit": 10000, "offset": offset,
            })
            batch = payload["vintage_dates"]
            count = int(payload["count"])
            if not isinstance(batch, list) or offset + len(batch) > count:
                raise ValueError("Invalid ALFRED vintage pagination")
            result.extend(batch)
            offset += len(batch)
            if offset >= count:
                break
            if not batch:
                raise ValueError("Incomplete ALFRED vintage pagination")
        if result != sorted(set(result)) or any(date.fromisoformat(day) > as_of for day in result):
            raise ValueError("Invalid ALFRED vintage chronology")
        return result

    def observations(self, series, vintage, observation_start):
        return snapshot(self.session, self.key, series, observation_start, vintage,
                        self.cache / "observations")


def numeric_observations(rows, vintage):
    values, missing = {}, 0
    for row in rows:
        day = date.fromisoformat(row["date"])
        if (day > vintage or not date.fromisoformat(row["realtime_start"]) <= vintage
                <= date.fromisoformat(row["realtime_end"])):
            raise ValueError("Snapshot contains an observation outside its information date")
        if row["date"] in values:
            raise ValueError("Duplicate numeric observation in snapshot")
        if row["value"] == ".":
            missing += 1
            continue
        value = float(row["value"])
        if not math.isfinite(value):
            raise ValueError("Non-finite macro value")
        values[row["date"]] = value
    return values, missing


def compare_values(left, right, tolerance=1e-8):
    days = sorted(set(left).intersection(right))
    if not days:
        return {"common_observations": 0}
    differences = [right[day] - left[day] for day in days]
    n = len(days)
    mean_l = sum(left[day] for day in days) / n
    mean_r = sum(right[day] for day in days) / n
    centered_l = [left[day] - mean_l for day in days]
    centered_r = [right[day] - mean_r for day in days]
    energy_l = sum(value * value for value in centered_l)
    energy_r = sum(value * value for value in centered_r)
    correlation = (sum(a * b for a, b in zip(centered_l, centered_r))
                   / math.sqrt(energy_l * energy_r)) if min(energy_l, energy_r) > 0 else None
    return {
        "common_observations": n, "from": days[0], "through": days[-1],
        "changed_observations": sum(abs(value) > tolerance for value in differences),
        "mean_right_minus_left": sum(differences) / n,
        "rmse": math.sqrt(sum(value * value for value in differences) / n),
        "max_absolute_difference": max(abs(value) for value in differences),
        "correlation": correlation,
    }


def inspect_series(client, series, as_of, observation_start, probes):
    metadata = client.metadata(series, as_of)
    dates = client.vintages(series, as_of)
    base = {
        "series_id": series, "source": f"https://fred.stlouisfed.org/series/{series}",
        "metadata": metadata, "vintage_count": len(dates), "snapshots": [],
    }
    if not dates:
        return dict(base, status="no_archived_vintages"), {}
    first, last = date.fromisoformat(dates[0]), date.fromisoformat(dates[-1])
    base.update(first_archived_vintage=str(first), latest_archived_vintage=str(last))
    observations = {}
    for vintage in sorted({first, as_of, *probes}):
        if vintage > as_of:
            raise ValueError("Requested snapshot is after the audit cutoff")
        if vintage < first:
            base["snapshots"].append({"as_of": str(vintage), "status": "before_archive"})
            continue
        if vintage < date.fromisoformat(observation_start):
            base["snapshots"].append({"as_of": str(vintage), "status": "before_observation_window"})
            continue
        values, missing = numeric_observations(
            client.observations(series, vintage, observation_start), vintage,
        )
        observations[vintage] = values
        base["snapshots"].append({
            "as_of": str(vintage), "status": "ok" if values else "no_numeric_observations",
            "numeric_observations": len(values), "missing_observations": missing,
            "observation_start": min(values, default=None), "observation_end": max(values, default=None),
            "backfilled_observations_before_archive": sum(day < str(first) for day in values),
        })
    revisions = []
    for earlier, later in zip(sorted(observations), sorted(observations)[1:]):
        revisions.append({"earlier_as_of": str(earlier), "later_as_of": str(later),
                          **compare_values(observations[earlier], observations[later])})
    return dict(base, status="ok", sampled_revisions=revisions), observations


def local_values(path, series):
    if path.suffix.lower() in (".xls", ".xlsx"):
        import pandas as pd
        frame = pd.read_excel(path)
        columns = list(frame.columns)
        records = frame.to_dict("records")
    else:
        with path.open(newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            columns, records = reader.fieldnames or [], list(reader)
    date_column = next((name for name in ("observation_date", "date", "DATE", "month")
                        if name in columns), None)
    if date_column is None or series not in columns:
        raise ValueError("Local file requires a date column and a column named after the series")
    result = {}
    for row in records:
        value = row[series]
        if value in ("", ".", None) or (isinstance(value, float) and math.isnan(value)):
            continue
        raw_day = row[date_column]
        if hasattr(raw_day, "date"):
            day = raw_day.date().isoformat()
        else:
            day = date.fromisoformat(str(raw_day)[:10]).isoformat()
        number = float(value)
        if not math.isfinite(number) or day in result:
            raise ValueError("Invalid or duplicate local observation")
        result[day] = number
    return result


def inspect_local_source(series, path):
    values = local_values(path, series)
    days = sorted(date.fromisoformat(day) for day in values)
    gaps = [(right - left).days for left, right in zip(days, days[1:])]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "series_id": series, "path": str(path), "sha256": digest,
        "status": "release_history_unverified",
        "numeric_observations": len(values),
        "observation_start": str(days[0]) if days else None,
        "observation_end": str(days[-1]) if days else None,
        "median_spacing_days": sorted(gaps)[len(gaps) // 2] if gaps else None,
        "availability": "Date/value file alone cannot establish historical publication or revision dates",
    }


def audit(client, ids, as_of, observation_start, probes, groups, local_files):
    results, snapshots, failed = [], {}, False
    for series in ids:
        try:
            result, values = inspect_series(client, series, as_of, observation_start, probes)
        except (ValueError, KeyError, TypeError) as exc:
            result, values = {"series_id": series, "status": "error", "reason": str(exc)}, {}
            failed = True
        results.append(result)
        snapshots[series] = values
    by_id = {item["series_id"]: item for item in results}
    comparisons = []
    for group in groups:
        for left, right in combinations(group, 2):
            meta_l, meta_r = by_id[left].get("metadata", {}), by_id[right].get("metadata", {})
            compatible = all(meta_l.get(key) and meta_l.get(key) == meta_r.get(key)
                             for key in ("frequency", "units", "seasonal_adjustment"))
            values_l, values_r = snapshots[left].get(as_of), snapshots[right].get(as_of)
            comparisons.append({
                "left": left, "right": right, "as_of": str(as_of),
                "metadata_compatible": bool(compatible),
                "methodology_decision": "manual_review_required",
                "comparison": (compare_values(values_l, values_r) if values_l is not None and values_r is not None
                               else {"status": "unavailable"}),
            })
    local_reports = []
    for series, path in local_files:
        try:
            local = local_values(path, series)
            official = snapshots[series].get(as_of)
            local_reports.append({
                "series_id": series, "path": str(path),
                "vintage_provenance": "not_established_by_date_value_csv",
                "comparison": compare_values(local, official) if official is not None else {"status": "unavailable"},
            })
        except (ValueError, OSError, KeyError) as exc:
            local_reports.append({"series_id": series, "path": str(path), "status": "error", "reason": str(exc)})
            failed = True
    return {
        "audit_as_of": str(as_of), "observation_start": observation_start,
        "snapshot_probes": [str(day) for day in probes],
        "status": "partial_failure" if failed else "ok",
        "scope": "FRED/ALFRED and local file coverage; sampled snapshots, not certification of an entire backtest",
        "series": results, "comparisons": comparisons, "local_files": local_reports,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series", action="append", type=identifier,
                        help="Repeat for any FRED series ID; default includes project series and STLFSI versions")
    parser.add_argument("--compare", action="append", default=[], help="Comma-separated series IDs to compare")
    parser.add_argument("--local-csv", nargs=2, action="append", default=[], metavar=("SERIES_ID", "PATH"))
    parser.add_argument("--local-only", nargs=2, action="append", default=[], metavar=("COLUMN", "PATH"),
                        help="Inspect an independent CSV/XLS/XLSX source without assuming a FRED equivalent")
    parser.add_argument("--as-of", default=date.today().isoformat())
    parser.add_argument("--snapshot", action="append", default=[], help="Additional historical snapshot date")
    parser.add_argument("--observation-start", default="1990-01-01")
    parser.add_argument("--cache", type=Path, default=ROOT / "data/raw/macro_audit")
    parser.add_argument("--output", type=Path, default=ROOT / "data/processed/real_inputs/macro_series_audit.json")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    key = os.getenv("FRED_API_KEY")
    try:
        as_of, start = date.fromisoformat(args.as_of), date.fromisoformat(args.observation_start)
        probes = sorted(set(date.fromisoformat(value) for value in args.snapshot))
        if as_of > date.today() or start > as_of or any(day > as_of for day in probes):
            raise ValueError("Audit and snapshot dates must be ordered and not in the future")
        groups = [tuple(identifier(item.strip()) for item in group.split(",")) for group in args.compare]
        if not groups and not args.series and not args.local_only:
            groups = [("STLFSI", "STLFSI2", "STLFSI3", "STLFSI4")]
        if any(len(group) < 2 or len(set(group)) != len(group) for group in groups):
            raise ValueError("Comparison groups require distinct series IDs")
        local_files = [(identifier(series), Path(path)) for series, path in args.local_csv]
        ids = list(dict.fromkeys([*(args.series or (() if args.local_only else DEFAULT_SERIES)),
                                  *(item for group in groups for item in group),
                                  *(series for series, _ in local_files)]))
        if ids and not key:
            parser.error("FRED_API_KEY is missing from the environment or project .env")
        with requests.Session() as session:
            session.mount("https://", HTTPAdapter(max_retries=Retry(
                total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))))
            report = audit(AuditClient(key, args.cache, session), ids, as_of, str(start), probes, groups, local_files)
        report["independent_local_sources"] = []
        for series, filename in args.local_only:
            try:
                local = inspect_local_source(series, Path(filename))
            except (ValueError, OSError, KeyError, ImportError) as exc:
                local = {"series_id": series, "path": filename, "status": "error", "reason": str(exc)}
                report["status"] = "partial_failure"
            report["independent_local_sources"].append(local)
        data = json.dumps(report, indent=2, allow_nan=False) + "\n"
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_suffix(".tmp")
        temporary.write_text(data, encoding="utf-8")
        temporary.replace(args.output)
        for series in report["series"]:
            print(f"{series['series_id']:22} {series['status']:10} "
                  f"archive {series.get('first_archived_vintage', '-')} "
                  f"to {series.get('latest_archived_vintage', '-')}")
        for local in report["independent_local_sources"]:
            print(f"{local['series_id']:22} {local['status']}")
        print(f"Saved report: {args.output}")
        return 1 if report["status"] != "ok" else 0
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(2, f"Cannot audit macro series: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
