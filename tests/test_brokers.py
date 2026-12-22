import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from src.brokers.broker_database import (
    SCHEMA_PATH, BrokerDatabase, OrderCostRule, TariffNotFoundError,
)
from src.brokers.transaction_cost_engine import (
    Order, calculate_transaction_cost, evaluate_capital_scenario,
)


class BrokerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = BrokerDatabase(Path(directory.name) / "brokers.sqlite")

    def register(self, rules, **options):
        args = dict(valid_from="2026-01-01", source="Test fixture", simulation=True)
        args.update(options)
        return self.db.add_plan_version("Broker test", "standard", rules=rules, **args)

    def cost(self, value, side="BUY", **options):
        args = dict(as_of="2026-05-01", simulation=True, database=self.db)
        args.update(options)
        return calculate_transaction_cost("broker test", value, side, **args)

    def test_schema_version_and_empty_database(self):
        self.db.initialize()
        self.db.initialize()
        with sqlite3.connect(self.db.path) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT count(*) FROM brokers").fetchone()[0], 0)
            conn.execute("PRAGMA user_version = 99")
        with self.assertRaisesRegex(RuntimeError, "99"):
            self.db.initialize()

    def test_fixed_percent_min_max_and_cash_flow(self):
        self.register([
            OrderCostRule("buy", "eur", fixed_fee="1", percentage_rate="0.5",
                          minimum_fee="2", maximum_fee="6"),
            OrderCostRule("SELL", "EUR", percentage_rate="1"),
            OrderCostRule("BUY", "USD", fixed_fee="3"),
        ])
        for value, expected in [(10, "2"), (500, "3.5"), (2000, "6")]:
            with self.subTest(value=value):
                result = self.cost(value)
                self.assertEqual(result.fee, Decimal(expected))
                self.assertEqual(result.cash_flow, -Decimal(value) - Decimal(expected))
        sell = self.cost(100, "SELL")
        self.assertEqual(sell.cash_flow, Decimal("99"))
        self.assertEqual(self.cost(100, currency="usd").fee, Decimal("3"))
        with self.assertRaises(TariffNotFoundError):
            self.cost(100, "SELL", currency="USD")

    def test_verified_and_simulation_do_not_fall_back(self):
        rule = OrderCostRule("BUY", "EUR", fixed_fee="1")
        self.register([rule])
        with self.assertRaises(TariffNotFoundError):
            self.cost(100, simulation=False)
        with self.assertRaisesRegex(ValueError, "source_checked_on"):
            self.register([rule], simulation=False)
        version = self.register([OrderCostRule("BUY", "EUR")], simulation=False,
                                source_checked_on="2026-01-02")
        verified = self.cost(100, simulation=False)
        self.assertEqual(verified.fee, 0)
        self.assertEqual(verified.tariff.version_id, version)
        self.assertEqual(verified.tariff.status, "verified")
        self.assertEqual(verified.tariff.source, "Test fixture")
        self.assertEqual(verified.tariff.source_checked_on, "2026-01-02")
        self.assertEqual(self.cost(100).tariff.status, "simulation")

    def test_version_overlap_replacement_and_validity_boundaries(self):
        first = OrderCostRule("BUY", "EUR", fixed_fee=1)
        second = OrderCostRule("BUY", "EUR", fixed_fee=2)
        previous = self.register([first])
        with self.assertRaisesRegex(ValueError, "overlaps"):
            self.register([second], valid_from="2026-06-01")
        current = self.register([second], valid_from="2026-06-01",
                                replaces_version_id=previous)
        self.assertEqual(self.cost(100, as_of="2026-05-31").fee, 1)
        self.assertEqual(self.cost(100, as_of="2026-06-01").fee, 2)
        self.db.close_plan_version(current, valid_until="2026-07-01")
        for day in ("2025-12-31", "2026-07-01"):
            with self.subTest(day=day), self.assertRaises(TariffNotFoundError):
                self.cost(100, as_of=day)

    def test_capital_scenarios(self):
        self.register([
            OrderCostRule("BUY", "EUR", fixed_fee=1),
            OrderCostRule("SELL", "EUR", fixed_fee=2),
        ])
        for capital, expected_pct in [(100, "3"), (100000, "0.003")]:
            with self.subTest(capital=capital):
                orders = [Order("BUY", Decimal(capital) / 2),
                          Order("SELL", Decimal(capital) / 2)]
                scenario = evaluate_capital_scenario(
                    "Broker test", capital, orders, simulation=True,
                    as_of="2026-05-01", database=self.db,
                )
                self.assertEqual(scenario.total_fee, 3)
                self.assertEqual(scenario.fee_pct_of_capital, Decimal(expected_pct))
                self.assertEqual(scenario.net_cash_flow, -3)

    def test_migrate_v1_preserving_tariffs(self):
        with sqlite3.connect(self.db.path) as conn:
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            conn.executescript("""
                INSERT INTO brokers VALUES (1, 'Broker test');
                INSERT INTO pricing_plans VALUES (2, 1, 'standard');
                INSERT INTO plan_versions VALUES (
                    3, 2, 'simulation', '2026-01-01', NULL, 'Fixture v1', NULL
                );
                INSERT INTO order_cost_rules VALUES (3, 'BUY', 'EUR', '1.25', '0', NULL, NULL);
                PRAGMA user_version = 1;
            """)
        result = self.cost(100)
        self.assertEqual(result.fee, Decimal("1.25"))
        self.assertEqual(result.tariff.version_id, 3)
        self.assertEqual(result.tariff.source, "Fixture v1")
        with sqlite3.connect(self.db.path) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        with self.assertRaises(TariffNotFoundError):
            self.cost(100, "PAC_INITIAL")

    def test_pac_rules_and_cash_flows(self):
        self.register([
            OrderCostRule("BUY", "EUR", fixed_fee=1),
            OrderCostRule("SELL", "EUR", fixed_fee=2),
            OrderCostRule("PAC_INITIAL", "EUR", fixed_fee="0.5"),
            OrderCostRule("PAC_RECURRING", "EUR", fixed_fee=0),
            OrderCostRule("PAC_SELL", "EUR", fixed_fee=1),
        ])
        scenario = evaluate_capital_scenario(
            "Broker test", 200,
            [Order(kind, 100) for kind in
             ("BUY", "SELL", "pac_initial", "PAC_RECURRING", "PAC_SELL")],
            as_of="2026-05-01", simulation=True, database=self.db,
        )
        self.assertEqual([order.fee for order in scenario.orders],
                         [1, 2, Decimal("0.5"), 0, 1])
        self.assertEqual([order.cash_flow for order in scenario.orders],
                         [-101, 98, Decimal("-100.5"), -100, 99])
        self.assertEqual(scenario.total_fee, Decimal("4.5"))
        self.assertEqual(scenario.net_cash_flow, Decimal("-104.5"))

    def test_invalid_inputs(self):
        for value in (0, -1, "NaN", "Infinity", "x"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.cost(value)
        with self.assertRaises(ValueError):
            self.cost(100, "HOLD")
        with self.assertRaises(ValueError):
            self.cost(100, currency="EU")
        with self.assertRaises(ValueError):
            OrderCostRule("BUY", "EUR", minimum_fee=3, maximum_fee=2)
        with self.assertRaises(ValueError):
            self.register([OrderCostRule("BUY", "EUR")], valid_from="2026-02-30")
        with self.assertRaises(ValueError):
            evaluate_capital_scenario("Broker test", 0, [], database=self.db)


if __name__ == "__main__":
    unittest.main()
