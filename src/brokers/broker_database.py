"""SQLite storage for dated broker tariff plans."""

import argparse
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

DATABASE_PATH = Path(__file__).resolve().parents[2] / "data/brokers/broker_database.sqlite"
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
MIGRATIONS = (SCHEMA_PATH, SCHEMA_PATH.with_name("migration_002.sql"))
SCHEMA_VERSION = len(MIGRATIONS)
ORDER_TYPES = ("BUY", "SELL", "PAC_INITIAL", "PAC_RECURRING", "PAC_SELL")


def decimal_amount(value, name):
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"{name} must be a decimal number") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return amount


def currency_code(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z]{3}", value):
        raise ValueError("currency must be a three-letter currency code")
    return value.upper()


def normalize_order_type(value):
    if not isinstance(value, str) or value.upper() not in ORDER_TYPES:
        raise ValueError(f"order_type must be one of: {', '.join(ORDER_TYPES)}")
    return value.upper()


def iso_date(value):
    if type(value) is date:
        return value.isoformat()
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return date.fromisoformat(value).isoformat()
    raise ValueError("date must be a date or YYYY-MM-DD")


def required_text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be nonempty")
    return value.strip()


@dataclass(frozen=True)
class OrderCostRule:
    order_type: str
    currency: str
    fixed_fee: Decimal = Decimal("0")
    percentage_rate: Decimal = Decimal("0")
    minimum_fee: Decimal | None = None
    maximum_fee: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "order_type", normalize_order_type(self.order_type))
        object.__setattr__(self, "currency", currency_code(self.currency))
        for name in ("fixed_fee", "percentage_rate", "minimum_fee", "maximum_fee"):
            value = getattr(self, name)
            if value is not None or name in ("fixed_fee", "percentage_rate"):
                object.__setattr__(self, name, decimal_amount(value, name))
        if (self.minimum_fee is not None and self.maximum_fee is not None
                and self.minimum_fee > self.maximum_fee):
            raise ValueError("minimum_fee cannot exceed maximum_fee")


@dataclass(frozen=True)
class AppliedTariff:
    version_id: int
    broker: str
    plan: str
    status: str
    valid_from: str
    valid_until: str | None
    source: str
    source_checked_on: str | None
    rule: OrderCostRule


class TariffNotFoundError(LookupError):
    """No tariff covers the requested plan, date, order type and currency."""


class BrokerDatabase:
    def __init__(self, path=DATABASE_PATH):
        self.path = Path(path)

    def _connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if not 0 <= version <= SCHEMA_VERSION:
                raise RuntimeError(f"Unsupported broker schema version: {version}")
            if version == 0 and conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
            ).fetchone():
                raise RuntimeError("Expected an empty database for broker schema initialization")
            for next_version, migration in enumerate(MIGRATIONS[version:], start=version + 1):
                statement = ""
                for line in migration.read_text(encoding="utf-8").splitlines(keepends=True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        conn.execute(statement)
                        statement = ""
                if statement.strip():
                    raise RuntimeError(f"Incomplete broker schema migration: {migration.name}")
                conn.execute(f"PRAGMA user_version = {next_version}")

    def add_plan_version(
        self, broker, plan, *, valid_from, source, rules, valid_until=None,
        source_checked_on=None, simulation=False, replaces_version_id=None,
    ):
        """Store one tariff version. The optional end date is exclusive."""
        broker = required_text(broker, "broker")
        plan = required_text(plan, "plan")
        source = required_text(source, "source")
        start = iso_date(valid_from)
        end = None if valid_until is None else iso_date(valid_until)
        checked = None if source_checked_on is None else iso_date(source_checked_on)
        status = "simulation" if simulation else "verified"
        rules = tuple(rules)
        if end is not None and end <= start:
            raise ValueError("valid_until must be after valid_from")
        if not simulation and checked is None:
            raise ValueError("verified tariffs require source_checked_on")
        if not rules or any(not isinstance(rule, OrderCostRule) for rule in rules):
            raise ValueError("rules must contain at least one OrderCostRule")
        if len({(rule.order_type, rule.currency) for rule in rules}) != len(rules):
            raise ValueError("duplicate rule for order type and currency")

        self.initialize()
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO brokers(name) VALUES (?) ON CONFLICT(name) DO NOTHING", (broker,))
            broker_id = conn.execute("SELECT id FROM brokers WHERE name = ?", (broker,)).fetchone()[0]
            conn.execute(
                "INSERT INTO pricing_plans(broker_id, name) VALUES (?, ?) "
                "ON CONFLICT(broker_id, name) DO NOTHING", (broker_id, plan),
            )
            plan_id = conn.execute(
                "SELECT id FROM pricing_plans WHERE broker_id = ? AND name = ?", (broker_id, plan),
            ).fetchone()[0]
            if replaces_version_id is not None:
                closed = conn.execute(
                    """UPDATE plan_versions SET valid_until = ?
                       WHERE id = ? AND plan_id = ? AND status = ?
                       AND valid_until IS NULL AND valid_from < ?""",
                    (start, replaces_version_id, plan_id, status, start),
                ).rowcount
                if closed != 1:
                    raise ValueError("replacement requires an earlier open version of the same plan")
            overlap = conn.execute(
                """SELECT 1 FROM plan_versions
                   WHERE plan_id = ? AND status = ?
                   AND (? IS NULL OR valid_from < ?)
                   AND (valid_until IS NULL OR ? < valid_until)""",
                (plan_id, status, end, end, start),
            ).fetchone()
            if overlap:
                raise ValueError("tariff validity overlaps an existing version")
            version_id = conn.execute(
                """INSERT INTO plan_versions
                   (plan_id, status, valid_from, valid_until, source, source_checked_on)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (plan_id, status, start, end, source, checked),
            ).lastrowid
            conn.executemany(
                """INSERT INTO order_cost_rules
                   (plan_version_id, order_type, currency, fixed_fee, percentage_rate,
                    minimum_fee, maximum_fee) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        version_id, rule.order_type, rule.currency,
                        str(rule.fixed_fee), str(rule.percentage_rate),
                        None if rule.minimum_fee is None else str(rule.minimum_fee),
                        None if rule.maximum_fee is None else str(rule.maximum_fee),
                    )
                    for rule in rules
                ],
            )
            return version_id

    def close_plan_version(self, version_id, *, valid_until):
        """Set the exclusive end of a previously open version."""
        end = iso_date(valid_until)
        self.initialize()
        with closing(self._connect()) as conn, conn:
            updated = conn.execute(
                """UPDATE plan_versions SET valid_until = ?
                   WHERE id = ? AND valid_until IS NULL AND valid_from < ?""",
                (end, version_id, end),
            ).rowcount
            if updated != 1:
                raise ValueError("expected an open version and an end date after its start")

    def find_tariff(self, broker, plan, order_type, currency, *, as_of, simulation=False):
        kind = normalize_order_type(order_type)
        return self.find_tariffs(
            broker, plan, {kind}, currency, as_of=as_of, simulation=simulation,
        )[kind]

    def find_tariffs(self, broker, plan, order_types, currency, *, as_of, simulation=False):
        """Read all requested order types in one SQLite snapshot."""
        day = iso_date(as_of)
        kinds = {normalize_order_type(kind) for kind in order_types}
        currency = currency_code(currency)
        status = "simulation" if simulation else "verified"
        self.initialize()
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """SELECT v.id, b.name AS broker, p.name AS plan, v.status,
                          v.valid_from, v.valid_until, v.source, v.source_checked_on,
                          r.order_type, r.fixed_fee, r.percentage_rate, r.minimum_fee, r.maximum_fee
                   FROM brokers b
                   JOIN pricing_plans p ON p.broker_id = b.id
                   JOIN plan_versions v ON v.plan_id = p.id
                   JOIN order_cost_rules r ON r.plan_version_id = v.id
                   WHERE b.name = ? AND p.name = ? AND v.status = ?
                   AND v.valid_from <= ? AND (v.valid_until IS NULL OR ? < v.valid_until)
                   AND r.currency = ?""",
                (required_text(broker, "broker"), required_text(plan, "plan"),
                 status, day, day, currency),
            ).fetchall()
        tariffs = {}
        for row in rows:
            kind = row["order_type"]
            if kind not in kinds:
                continue
            if kind in tariffs:
                raise RuntimeError("Multiple tariff versions cover the requested order")
            rule = OrderCostRule(
                kind, currency, row["fixed_fee"], row["percentage_rate"],
                row["minimum_fee"], row["maximum_fee"],
            )
            tariffs[kind] = AppliedTariff(
                row["id"], row["broker"], row["plan"], row["status"], row["valid_from"],
                row["valid_until"], row["source"], row["source_checked_on"], rule,
            )
        if missing := kinds.difference(tariffs):
            requested = ", ".join(sorted(missing))
            raise TariffNotFoundError(
                f"No {status} tariff for {broker}/{plan}, {requested} {currency}, {day}"
            )
        return tariffs

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Initialize the SQLite broker tariff database.")
    parser.add_argument("--db", type=Path, default=DATABASE_PATH)
    args = parser.parse_args()
    BrokerDatabase(args.db).initialize()
    print(f"{args.db} (schema {SCHEMA_VERSION})")
