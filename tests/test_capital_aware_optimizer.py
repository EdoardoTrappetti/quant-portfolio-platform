import json
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
import unittest
from decimal import Decimal
from itertools import product
from pathlib import Path

import numpy as np

from src.brokers.broker_database import BrokerDatabase, OrderCostRule, TariffNotFoundError
from src.etf.database import SCHEMA_PATH
from src.etf.etf_cost_engine import ETFCostDataError, ETFCostEngine
from src.portfolio.capital_aware_optimizer import load_assets, optimize

DAY = "2026-11-04"
ISIN = "TEST"
ASSET = f"{ISIN}|XETRA|TEST|EUR"


class CapitalOptimizerTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.executescript(SCHEMA_PATH.read_text())
        self.conn.executescript(f"""
            INSERT INTO etf_master (isin, fund_name) VALUES ('{ISIN}', 'Test');
            INSERT INTO etf_listings (listing_id, isin, ticker, exchange, trading_currency)
                VALUES (1, '{ISIN}', 'TEST', 'XETRA', 'EUR');
            INSERT INTO etf_prices (listing_id, price_date, close_price, adjusted_close)
                VALUES (1, '{DAY}', 10, 5), (1, '2026-11-05', 90, 50);
        """)
        self.engine = ETFCostEngine(self.conn)
        self.engine.record_ter(ISIN, "0.20", valid_from=DAY, source="Test")
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = BrokerDatabase(Path(directory.name) / "broker.sqlite")
        self.database.add_plan_version(
            "Demo", "standard", valid_from=DAY, source="Test", simulation=True,
            rules=[OrderCostRule("BUY", "EUR", fixed_fee=1),
                   OrderCostRule("PAC_INITIAL", "EUR", fixed_fee=0)],
        )

    def load_assets(self, **quote):
        return load_assets(
            self.conn, [ASSET], [1.0], as_of=DAY, currency="EUR",
            quotes={ASSET: {"date": DAY, "bid": 9, "ask": 11, **quote}},
        )

    def run_optimizer(self, capital, assets, *, gamma=0, gross_returns=False,
                      inflation=0, cash_rate=0, horizon=1):
        return optimize(
            assets, np.array([0.50]), np.array([[0.25]]), capital=capital, currency="EUR",
            gamma=gamma, horizon=horizon, max_weight=1, engine=self.engine,
            inflation=inflation, cash_rate=cash_rate,
            tariffs=self.database.find_tariffs(
                "Demo", "standard",
                {mode.order_type for asset in assets for mode in asset.executions},
                "EUR", as_of=DAY, simulation=True,
            ),
            gross_returns=gross_returns,
        )

    def test_budget_at_ask_includes_fixed_fee_and_no_future_price(self):
        assets = self.load_assets()
        self.assertEqual((assets[0].close, assets[0].price_date), (Decimal(10), DAY))
        report = self.run_optimizer(22, assets)
        self.assertEqual(len(report["orders"]), 1)
        order, = report["orders"]
        self.assertEqual(order["quantity"], 1)
        self.assertEqual(report["cash"], 10)
        self.assertEqual(report["upfront_cost"], 2)

    def test_high_risk_aversion_can_choose_cash(self):
        report = self.run_optimizer(22, self.load_assets(), gamma=20)
        self.assertEqual(report["orders"], [])
        self.assertEqual(report["cash"], 22)

    def test_pac_requires_eligibility_and_respects_minimum(self):
        not_eligible = self.run_optimizer(
            22, self.load_assets(pac={"eligible": False, "step": "0.5", "minimum": 15}),
        )
        self.assertEqual(not_eligible["orders"][0]["order_type"], "BUY")
        eligible = self.run_optimizer(
            22, self.load_assets(pac={"eligible": True, "step": "0.5", "minimum": 15}),
        )
        self.assertEqual(eligible["orders"][0]["order_type"], "PAC_INITIAL")
        self.assertEqual(eligible["orders"][0]["quantity"], 2)
        self.assertEqual(eligible["cash"], 0)
        below_minimum = self.run_optimizer(
            13, self.load_assets(pac={"eligible": True, "step": "0.5", "minimum": 15}),
        )
        self.assertEqual(below_minimum["orders"][0]["order_type"], "BUY")

    def test_ongoing_cost_is_deducted_only_from_gross_input(self):
        assets = self.load_assets()
        net = self.run_optimizer(22, assets)
        gross = self.run_optimizer(22, assets, gross_returns=True)
        self.assertAlmostEqual(net["annual_expected_return"] - gross["annual_expected_return"],
                               float(Decimal("0.02") / 22))
        self.assertEqual(net["annual_holding_cost_estimate"], Decimal("0.02"))

    def test_cash_loses_purchasing_power_at_positive_inflation(self):
        report = self.run_optimizer(1000, self.load_assets(), gamma=1000, inflation=0.02, horizon=2)
        self.assertEqual(report["orders"], [])
        self.assertAlmostEqual(report["utility"], (1 / 1.02**2) - 1)
        self.assertAlmostEqual(report["cash_only_horizon_real_value"], 1000 / 1.02**2)
        self.assertEqual(report["cash"], 1000)

    def test_cash_yield_offsets_inflation_when_they_match(self):
        report = self.run_optimizer(1000, self.load_assets(), gamma=100, inflation=0.02,
                                    cash_rate=0.02, horizon=2)
        self.assertAlmostEqual(report["cash_only_horizon_real_return"], 0)
        self.assertAlmostEqual(report["cash_only_horizon_real_value"], 1000)

    def test_utility_uses_real_returns_and_real_variance(self):
        report = self.run_optimizer(22, self.load_assets(), gamma=1, inflation=0.02)
        nominal_net = (10 / 22) * 0.50 - 2 / 22
        variance = (10 / 22)**2 * 0.25
        self.assertAlmostEqual(report["horizon_net_expected_return"], nominal_net)
        self.assertAlmostEqual(report["utility"], (1 + nominal_net) / 1.02 - 1
                               - variance / (2 * 1.02**2))

    def test_insufficient_capital_leaves_the_full_budget_in_cash(self):
        result = self.run_optimizer(Decimal("11.99"), self.load_assets())
        self.assertEqual(result["orders"], [])
        self.assertEqual(result["cash"], Decimal("11.99"))

    def test_high_fee_can_make_an_affordable_trade_unattractive(self):
        self.database.add_plan_version(
            "Expensive", "standard", valid_from=DAY, source="Test", simulation=True,
            rules=[OrderCostRule("BUY", "EUR", fixed_fee=80)],
        )
        result = optimize(
            self.load_assets(), np.array([0.50]), np.array([[0.25]]),
            capital=100, currency="EUR", gamma=0, horizon=1, max_weight=1,
            engine=self.engine, inflation=0,
            tariffs=self.database.find_tariffs(
                "Expensive", "standard", {"BUY"}, "EUR", as_of=DAY, simulation=True,
            ),
        )
        self.assertLessEqual(11 + 80, 100)
        self.assertEqual(result["orders"], [])

    def test_missing_quote_price_and_annual_cost_raise(self):
        with self.assertRaises(KeyError):
            load_assets(self.conn, [ASSET], [1], as_of=DAY, currency="EUR", quotes={})
        self.conn.execute("DELETE FROM etf_costs")
        with self.assertRaisesRegex(ETFCostDataError, "annual cost"):
            self.load_assets()
        self.conn.execute("DELETE FROM etf_prices")
        with self.assertRaisesRegex(ETFCostDataError, "close price"):
            self.load_assets()

    def test_exhaustive_search_matches_independent_enumeration(self):
        second = "TEST2|XETRA|SECOND|EUR"
        self.conn.executescript(f"""
            INSERT INTO etf_master (isin, fund_name) VALUES ('TEST2', 'Second');
            INSERT INTO etf_listings (listing_id, isin, ticker, exchange, trading_currency)
                VALUES (2, 'TEST2', 'SECOND', 'XETRA', 'EUR');
            INSERT INTO etf_prices (listing_id, price_date, close_price)
                VALUES (2, '{DAY}', 6);
        """)
        self.engine.record_ter("TEST2", "0.15", valid_from=DAY, source="Test")
        assets = load_assets(
            self.conn, [ASSET, second], [0.5, 0.5], as_of=DAY, currency="EUR",
            quotes={ASSET: {"date": DAY, "bid": 9, "ask": 11},
                    second: {"date": DAY, "bid": 5, "ask": 7}},
        )
        tariff = self.database.find_tariffs(
            "Demo", "standard", {"BUY"}, "EUR", as_of=DAY, simulation=True,
        )
        for capital, gamma in product((18, 24, 50, 100), (0, 0.5, 2, 8)):
            with self.subTest(capital=capital, gamma=gamma):
                report = optimize(
                    assets, np.array([0.45, 0.30]), np.array([[0.08, 0.02], [0.02, 0.06]]),
                    capital=capital, currency="EUR", gamma=gamma, horizon=2, max_weight="0.6",
                    engine=self.engine, tariffs=tariff, inflation=0.02,
                )
                candidates = []
                for a, b in product(range(capital // 10 + 1), range(capital // 6 + 1)):
                    fees = int(a > 0) + int(b > 0)
                    spend = 11 * a + 7 * b + fees
                    if spend > capital or max(10 * a, 6 * b) * 5 > 3 * capital:
                        continue
                    x, y = (10 * a / capital, 6 * b / capital)
                    nominal = 2 * (0.45 * x + 0.30 * y) - (a + b + fees) / capital
                    variance = 0.08 * x**2 + 0.04 * x * y + 0.06 * y**2
                    price_level = 1.02**2
                    candidates.append((1 + nominal) / price_level - 1 - gamma * variance / price_level**2)
                self.assertEqual(report["search"], "exhaustive")
                self.assertAlmostEqual(report["utility"], max(candidates))
                self.assertGreaterEqual(report["cash"], 0)
                self.assertEqual(report["cash"] + sum(row["spend"] for row in report["orders"]),
                                 capital)
                self.assertTrue(all(weight <= 0.6 for weight in report["weights"].values()))

    def test_cli_saves_reproducible_reports_in_both_search_modes(self):
        self.conn.commit()
        directory = self.database.path.parent
        etf_db = directory / "etf.sqlite"
        with closing(sqlite3.connect(etf_db)) as target:
            self.conn.backup(target)
        inputs = {
            "portfolio_statistics.csv": f"strategy,as_of_date\nMaximum_Sharpe,{DAY}\n",
            "optimal_weights.csv": f"strategy,asset_id,weight\nMaximum_Sharpe,{ASSET},1\n",
            "expected_returns.csv": f",annual_expected_return\n{ASSET},0.50\n",
            "covariance_matrix.csv": f",{ASSET}\n{ASSET},0.25\n",
        }
        for name, contents in inputs.items():
            (directory / name).write_text(contents, encoding="utf-8")
        command = [
            sys.executable, "-B", "-m", "src.portfolio.capital_aware_optimizer",
            "--capital", "5", "--capital", "400000", "--gamma", "1.5", "--inflation", "2",
            "--demo-spread-bps", "10", "--etf-db", str(etf_db), "--model-dir", str(directory),
        ]
        reports = [directory / "first.json", directory / "second.json"]
        for path in reports:
            with path.open("wb") as output:
                subprocess.run(command, check=True, stdout=output)
        self.assertEqual(reports[0].read_bytes(), reports[1].read_bytes())
        report = json.loads(reports[0].read_text())
        self.assertEqual(report["inflation"]["source"], "manual")
        self.assertEqual([s["search"] for s in report["scenarios"]], ["exhaustive", "bounded"])
        for scenario in report["scenarios"]:
            spend = sum(Decimal(order["spend"]) for order in scenario["orders"])
            self.assertEqual(Decimal(scenario["cash"]) + spend, Decimal(scenario["capital"]))
            self.assertGreaterEqual(Decimal(scenario["cash"]), 0)

    def test_missing_real_tariff_is_not_replaced_with_zero(self):
        with self.assertRaises(TariffNotFoundError):
            self.database.find_tariffs("Demo", "standard", {"BUY"}, "EUR", as_of=DAY)
