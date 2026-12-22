"""Import official PRIIPs KIDs or, on request, replay a reviewed factsheet catalog."""

import argparse
import csv
import sqlite3
import sys
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from ..brokers.broker_database import iso_date
from .database import DATABASE_PATH
from .etf_cost_engine import ETFCostDataError, ETFCostEngine
from .etf_cost_validation import load_cost_sources

DEFAULT_CATALOG = DATABASE_PATH.parent / "imports" / "etf_cost_sources.csv"


@dataclass
class CoverageRow:
    isin: str
    fund_name: str
    as_of: str
    status: str
    product_type: str = ""
    annual_percent: str = ""
    observed_on: str = ""
    source: str = ""
    detail: str = ""


def collect_costs(connection, catalog_path, *, as_of):
    """Import documented observations up to as_of and cross-check the active cost."""
    day = iso_date(as_of)
    catalog = load_cost_sources(catalog_path)
    engine = ETFCostEngine(connection)
    coverage = []
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        products = connection.execute(
            "SELECT isin, fund_name, issuer, ucits FROM etf_master ORDER BY isin"
        ).fetchall()
        for isin, fund_name, issuer, ucits in products:
            row = CoverageRow(isin, fund_name, day, "unverified")
            coverage.append(row)
            observations = catalog.get(isin, {})
            dates = sorted(start for start in observations if start <= day)
            if not dates:
                row.detail = "No reviewed factsheet on or before the requested date"
                continue

            latest = observations[dates[-1]]
            row.product_type = latest.product_type
            row.annual_percent = str(latest.annual_percent)
            row.observed_on = latest.observed_on
            row.source = latest.source
            if (issuer or "").strip().casefold() not in ("ishares", "blackrock"):
                row.detail = "Issuer does not match the iShares catalog"
                continue
            if (any(observations[start].product_type != latest.product_type for start in dates)
                    or (ucits == 1 and latest.product_type == "ETC")):
                row.detail = "Inconsistent product type"
                continue

            connection.execute("SAVEPOINT import_product")
            try:
                for start in dates:
                    observation = observations[start]
                    engine.record_ter(
                        isin, observation.annual_percent,
                        valid_from=start, source=observation.source,
                    )
                active = engine.get_ter(isin, as_of=day)
                if active.valid_from != latest.observed_on:
                    raise ETFCostDataError("Database contains a newer cost not verified by the catalog")
            except (ValueError, ETFCostDataError) as exc:
                connection.execute("ROLLBACK TO SAVEPOINT import_product")
                row.status = "conflict"
                row.detail = str(exc)
            else:
                row.status = "verified"
            finally:
                connection.execute("RELEASE SAVEPOINT import_product")
    return coverage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DATABASE_PATH)
    parser.add_argument("--catalog", type=Path, help="Replay a reviewed CSV instead of downloading KIDs")
    parser.add_argument("--archive", type=Path, help="Directory for downloaded KIDs")
    parser.add_argument("--isin", action="append", type=str.upper, default=[],
                        help="Limit automatic collection to this ISIN (repeatable)")
    parser.add_argument("--as-of", default=date.today().isoformat())
    args = parser.parse_args()
    if args.catalog and (args.isin or args.archive):
        parser.error("--isin and --archive apply only to automatic KID collection")
    row_type = CoverageRow
    try:
        with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=rw", uri=True)) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            if args.catalog:
                rows = collect_costs(conn, args.catalog, as_of=args.as_of)
            else:
                from .etf_kid_collector import KIDCoverage, collect_kid_costs

                row_type = KIDCoverage
                archive = args.archive or args.db.parent / "kid" / "official"
                rows = collect_kid_costs(conn, archive, as_of=args.as_of, isins=args.isin)
    except (ImportError, OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(2, f"{exc}\n")

    writer = csv.DictWriter(sys.stdout, fieldnames=list(row_type.__dataclass_fields__))
    writer.writeheader()
    writer.writerows(asdict(row) for row in rows)
    verified = sum(row.status == "verified" for row in rows)
    print(f"Verified cost coverage: {verified}/{len(rows)}", file=sys.stderr)
    return 0 if rows and verified == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
