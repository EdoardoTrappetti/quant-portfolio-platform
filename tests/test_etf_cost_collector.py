import sqlite3
import unittest
from decimal import Decimal

from src.etf.database import SCHEMA_PATH
from src.etf.etf_cost_collector import DEFAULT_CATALOG, collect_costs
from src.etf.etf_cost_engine import ETFCostEngine


class ETFCostCollectorTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.conn.executemany(
            "INSERT INTO etf_master (isin, fund_name, issuer, ucits) VALUES (?, ?, ?, ?)",
            [("IE00B4ND3602", "Gold", "iShares", 0),
             ("IE00B5BMR087", "S&P 500", "iShares", 1),
             ("IE00B0000000", "Unknown", "Other issuer", 1)],
        )
        self.conn.commit()

    def test_as_of_does_not_import_future_costs(self):
        rows = collect_costs(self.conn, DEFAULT_CATALOG, as_of="2026-11-04")
        by_isin = {row.isin: row for row in rows}
        self.assertEqual(by_isin["IE00B4ND3602"].status, "unverified")
        self.assertEqual(by_isin["IE00B5BMR087"].status, "verified")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM etf_costs").fetchone()[0], 1)

    def test_repeated_import_and_etc_classification(self):
        for _ in range(2):
            rows = collect_costs(self.conn, DEFAULT_CATALOG, as_of="2026-11-17")
        gold = next(row for row in rows if row.isin == "IE00B4ND3602")
        self.assertEqual((gold.product_type, gold.status), ("ETC", "verified"))
        cost = ETFCostEngine(self.conn).get_ter(gold.isin, as_of="2026-11-17")
        self.assertEqual(cost.annual_percent, Decimal("0.12"))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM etf_costs").fetchone()[0], 2)

    def test_existing_conflict_is_reported_and_preserved(self):
        engine = ETFCostEngine(self.conn)
        engine.record_ter("IE00B5BMR087", "0.09", valid_from="2026-11-04", source="Existing")
        self.conn.commit()
        rows = collect_costs(self.conn, DEFAULT_CATALOG, as_of="2026-11-17")
        by_isin = {row.isin: row for row in rows}
        self.assertEqual(by_isin["IE00B5BMR087"].status, "conflict")
        self.assertEqual(by_isin["IE00B4ND3602"].status, "verified")
        cost = engine.get_ter("IE00B5BMR087", as_of="2026-11-17")
        self.assertEqual(cost.annual_percent, Decimal("0.09"))
