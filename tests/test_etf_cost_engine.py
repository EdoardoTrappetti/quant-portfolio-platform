import sqlite3
import unittest
from decimal import Decimal

from src.etf.database import SCHEMA_PATH
from src.etf.etf_cost_engine import ETFCostDataError, ETFCostEngine

ISIN = "TESTETF"


class ETFCostEngineTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.addCleanup(self.connection.close)
        self.connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.connection.execute("INSERT INTO etf_master (isin, fund_name) VALUES (?, 'Test ETF')",
                                (ISIN,))
        self.connection.executemany(
            """INSERT INTO etf_listings (listing_id, isin, ticker, exchange, trading_currency)
               VALUES (?, ?, 'TEST', 'TEST', ?)""", [(1, ISIN, "EUR"), (2, ISIN, "USD")],
        )
        self.engine = ETFCostEngine(self.connection)

    def test_historical_ter_and_prorated_cost(self):
        self.engine.record_ter(ISIN, "0.20", valid_from="2025-01-01", source="Fixture 2025")
        self.engine.record_ter(ISIN, "0.15", valid_from="2026-01-01", source="Fixture 2026")
        with self.assertRaises(ETFCostDataError):
            self.engine.get_ter(ISIN, as_of="2024-12-31")
        historical = self.engine.estimate_holding(
            ISIN, 36500, currency="eur", as_of="2025-12-31", days=30,
        )
        self.assertEqual(historical.cost, Decimal("6"))
        self.assertEqual(historical.ter.source, "Fixture 2025")
        current = self.engine.estimate_holding(ISIN, 10000, currency="EUR", as_of="2026-01-01")
        self.assertEqual(current.cost, Decimal("15"))
        self.assertEqual(current.ter.valid_from, "2026-01-01")

    def test_idempotent_ter_and_conflict(self):
        for _ in range(2):
            self.engine.record_ter(ISIN, "0.20", valid_from="2026-01-01", source="Fixture")
        with self.assertRaises(ValueError):
            self.engine.record_ter(ISIN, "0.25", valid_from="2026-01-01", source="Fixture")
        count = self.connection.execute("SELECT count(*) FROM etf_costs").fetchone()[0]
        self.assertEqual(count, 1)
        with self.assertRaises(ETFCostDataError):
            self.engine.record_ter("UNKNOWN", "0.25", valid_from="2026-01-01", source="Fixture")

    def test_missing_source_and_ambiguous_ter(self):
        self.connection.execute(
            """INSERT INTO etf_costs (isin, cost_type, cost_value, valid_from)
               VALUES (?, 'TER', 0.1, '2026-01-01')""", (ISIN,),
        )
        with self.assertRaisesRegex(ETFCostDataError, "Invalid"):
            self.engine.get_ter(ISIN, as_of="2026-01-02")
        self.connection.execute(
            """INSERT INTO etf_costs (isin, cost_type, cost_value, valid_from, source)
               VALUES (?, 'TER', 0.2, '2026-01-01', 'Fixture')""", (ISIN,),
        )
        with self.assertRaisesRegex(ETFCostDataError, "Ambiguous"):
            self.engine.get_ter(ISIN, as_of="2026-01-02")

    def test_same_currency_spread(self):
        result = self.engine.estimate_trade(
            1, "10.5", side="BUY", bid="99.90", ask="100.10", account_currency="EUR",
        )
        self.assertEqual(result.mid_notional, 1050)
        self.assertEqual(result.execution_notional, Decimal("1051.05"))
        self.assertEqual(result.spread_cost, Decimal("1.05"))
        self.assertEqual(result.fx_cost, 0)

    def test_fx_fee_uses_side_specific_execution_notional(self):
        for side, notional, fx_cost in [("BUY", 808, "2.02"), ("SELL", 792, "1.98")]:
            with self.subTest(side=side):
                result = self.engine.estimate_trade(
                    2, 10, side=side, bid=99, ask=101, account_currency="EUR",
                    fx_rate="0.80", fx_fee_percent="0.25",
                )
                self.assertEqual(result.mid_notional, 800)
                self.assertEqual(result.execution_notional, notional)
                self.assertEqual(result.spread_cost, 8)
                self.assertEqual(result.fx_cost, Decimal(fx_cost))
                self.assertEqual(result.total, 8 + Decimal(fx_cost))

    def test_invalid_or_missing_trade_inputs(self):
        inputs = dict(side="BUY", bid=99, ask=101, account_currency="EUR")
        with self.assertRaises(ETFCostDataError):
            self.engine.estimate_trade(999, 1, **inputs)
        with self.assertRaisesRegex(ValueError, "require"):
            self.engine.estimate_trade(2, 1, **inputs)
        with self.assertRaisesRegex(ValueError, "Omit"):
            self.engine.estimate_trade(1, 1, fx_rate="0.8", fx_fee_percent=0, **inputs)
        with self.assertRaisesRegex(ValueError, "bid"):
            self.engine.estimate_trade(1, 1, **{**inputs, "bid": 102})
