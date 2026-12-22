import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from decimal import Decimal
from itertools import product
from pathlib import Path

import numpy as np

from src.brokers.broker_database import BrokerDatabase, OrderCostRule, TariffNotFoundError
from src.etf.database import SCHEMA_PATH
from src.etf.etf_cost_engine import ETFCostEngine
from src.portfolio.capital_aware_optimizer import load_assets
from src.portfolio.cost_aware_rebalancer import AllocationInfeasibleError, rebalance

DAY = "2026-11-04"
A = "FIRST|XETRA|A|EUR"
B = "SECOND|XETRA|B|EUR"


class RebalancerTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.executescript(SCHEMA_PATH.read_text())
        self.conn.executescript(f"""
            INSERT INTO etf_master(isin,fund_name) VALUES ('FIRST','A'), ('SECOND','B');
            INSERT INTO etf_listings(listing_id,isin,ticker,exchange,trading_currency)
                VALUES (1,'FIRST','A','XETRA','EUR'), (2,'SECOND','B','XETRA','EUR');
            INSERT INTO etf_prices(listing_id,price_date,close_price)
                VALUES (1,'{DAY}',10), (2,'{DAY}',10);
        """)
        self.engine = ETFCostEngine(self.conn)
        for isin in ("FIRST", "SECOND"):
            self.engine.record_ter(isin, "0.1", valid_from=DAY, source="Test")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.database = BrokerDatabase(self.path / "brokers.sqlite")

    def run_scenario(self, *, holdings, cash, fee=1, quotes=None,
                     mu=(-0.2, 0.5), sides=("BUY", "SELL"), **kwargs):
        self.database.add_plan_version(
            "Test", "standard", valid_from=DAY, simulation=True, source="Fixture",
            rules=[OrderCostRule(side, "EUR", fixed_fee=fee) for side in sides],
        )
        tariff = self.database.find_tariffs(
            "Test", "standard", set(sides), "EUR", as_of=DAY, simulation=True,
        )
        if quotes is None:
            quotes = {key: {"date": DAY, "bid": "9.90", "ask": "10.10"} for key in (A, B)}
        assets = load_assets(
            self.conn, [A, B], [0.5, 0.5], as_of=DAY, currency="EUR", quotes=quotes,
        )
        return rebalance(
            assets, np.array(mu), np.diag([0.01, 0.01]), holdings=holdings, cash=cash,
            currency="EUR", engine=self.engine, tariffs=tariff, horizon=1, gamma=0,
            inflation=0, max_weight=1, **kwargs,
        )

    def test_high_costs_dominate_and_hold(self):
        result = self.run_scenario(holdings={A: 1}, cash=15, fee=20, mu=(-0.01, 0.02))
        self.assertEqual(result["decision"], "HOLD")
        self.assertEqual(result["utility_gain"], 0)
        self.assertEqual(result["orders"], [])

    def test_insufficient_cash_and_minimum_notional(self):
        quotes = {key: {"date": DAY, "bid": "9.90", "ask": "10.10", "manual_minimum": 20}
                  for key in (A, B)}
        result = self.run_scenario(holdings={}, cash=18, quotes=quotes, sides=("BUY",))
        self.assertEqual(result["final"]["cash"], 18)
        self.assertEqual(result["decision"], "HOLD")

    def test_sale_only_no_short_and_residual_fraction(self):
        result = self.run_scenario(holdings={A: "2.5"}, cash=0, mu=(-0.3, -0.1))
        order, = result["orders"]
        self.assertEqual((order["side"], order["quantity"]), ("SELL", Decimal(2)))
        self.assertEqual(result["final"]["positions"][A]["quantity"], Decimal("0.5"))
        self.assertEqual(result["final"]["cash"], Decimal("18.80"))

    def test_sale_funds_buy_and_matches_independent_optimum(self):
        result = self.run_scenario(holdings={A: 4}, cash=0, contribution=10, minimum_cash=5)
        self.assertEqual(result["search"], "exhaustive")
        self.assertEqual([order["side"] for order in result["orders"]], ["SELL", "BUY"])
        balance = Decimal(10)
        for order in result["orders"]:
            balance += order["cash_flow"]
            self.assertGreaterEqual(balance, 0)
        self.assertEqual(balance, result["final"]["cash"])
        self.assertEqual(result["initial"]["equity"] - result["costs"]["total"],
                         result["final"]["equity"])
        utilities = []
        for sell, buy in product(range(5), range(6)):
            cash = 10 + 9.9 * sell - 10.1 * buy - bool(sell) - bool(buy)
            if cash >= 5:
                costs = 0.1 * (sell + buy) + bool(sell) + bool(buy)
                utilities.append((-0.2 * (4 - sell) * 10 + 0.5 * buy * 10 - costs) / 50)
        self.assertAlmostEqual(result["utility_after"], max(utilities))

    def test_gain_threshold_enforces_no_trade_region(self):
        result = self.run_scenario(holdings={A: 4}, cash=10, min_gain_bps=10000)
        self.assertGreater(result["best_trade_utility_gain"], 0)
        self.assertEqual(result["decision"], "HOLD")

    def test_explicit_fractional_step(self):
        quotes = {key: {"date": DAY, "bid": 10, "ask": 10, "manual_step": "0.1"}
                  for key in (A, B)}
        result = self.run_scenario(holdings={}, cash=7, fee=0, quotes=quotes, sides=("BUY",))
        self.assertEqual(result["orders"][0]["quantity"], Decimal("0.7"))

    def test_sell_spread_fx_and_commission_are_charged_once(self):
        usd_id = B.replace("|EUR", "|USD")
        self.conn.execute("UPDATE etf_listings SET trading_currency = 'USD' WHERE listing_id = 2")
        assets = load_assets(
            self.conn, [usd_id], [1], as_of=DAY, currency="EUR",
            quotes={usd_id: {"date": DAY, "bid": 9, "ask": 11,
                             "fx_rate": "0.8", "fx_fee_percent": "1"}},
        )
        self.database.add_plan_version(
            "FX", "standard", valid_from=DAY, simulation=True, source="Fixture",
            rules=[OrderCostRule(side, "EUR", fixed_fee=1) for side in ("BUY", "SELL")],
        )
        result = rebalance(
            assets, np.array([-0.8]), np.array([[0.1]]), holdings={usd_id: 2}, cash=0,
            currency="EUR", engine=self.engine,
            tariffs=self.database.find_tariffs("FX", "standard", {"BUY", "SELL"}, "EUR",
                                               as_of=DAY, simulation=True),
            gamma=0, horizon=1, inflation=0, max_weight=1,
        )
        self.assertEqual(result["costs"]["fx"], Decimal("0.144"))
        self.assertEqual(result["costs"]["spread"], Decimal("1.6"))
        self.assertEqual(result["final"]["cash"], Decimal("13.256"))
        self.assertEqual(result["initial"]["equity"] - result["costs"]["total"],
                         result["final"]["equity"])

    def test_full_investment_excludes_all_cash_even_when_hold_scores_higher(self):
        quotes = {key: {"date": DAY, "bid": 10, "ask": 10} for key in (A, B)}
        result = self.run_scenario(
            holdings={}, cash=100, fee=0, quotes=quotes, mu=(-0.2, -0.3),
            sides=("BUY",), max_cash_weight=0,
        )
        self.assertEqual(result["decision"], "REBALANCE")
        self.assertEqual(result["reason"], "investment_constraint")
        self.assertLess(result["utility_gain"], 0)
        self.assertEqual(result["final"]["cash"], 0)
        self.assertTrue(all(order["side"] == "BUY" for order in result["orders"]))

    def test_strict_investment_rejects_unspendable_remainder(self):
        quotes = {key: {"date": DAY, "bid": 10, "ask": 10} for key in (A, B)}
        with self.assertRaisesRegex(AllocationInfeasibleError, "No allocation satisfies"):
            self.run_scenario(
                holdings={}, cash=9, fee=0, quotes=quotes, sides=("BUY",), max_cash_weight=0,
            )

    def test_already_invested_can_hold_without_trading(self):
        result = self.run_scenario(
            holdings={A: 2}, cash=0, fee=1, mu=(-0.3, -0.4), max_cash_weight=0,
        )
        self.assertEqual(result["decision"], "HOLD")
        self.assertEqual(result["final"]["cash_weight"], 0)

    def test_missing_sell_tariff_fails(self):
        with self.assertRaisesRegex(TariffNotFoundError, "SELL"):
            self.run_scenario(holdings={A: 4}, cash=0, sides=("BUY",))

    def test_cli_bounded_mode_and_saved_report_are_reproducible(self):
        db = self.path / "etf.sqlite"
        self.conn.commit()
        with closing(sqlite3.connect(db)) as destination:
            self.conn.backup(destination)
        (self.path / "portfolio_statistics.csv").write_text(
            f"strategy,as_of_date\nMaximum_Sharpe,{DAY}\n")
        (self.path / "optimal_weights.csv").write_text(
            f"strategy,asset_id,weight\nMaximum_Sharpe,{A},0.5\nMaximum_Sharpe,{B},0.5\n")
        (self.path / "expected_returns.csv").write_text(
            f",annual_expected_return\n{A},-0.2\n{B},0.5\n")
        (self.path / "covariance_matrix.csv").write_text(f",{A},{B}\n{A},0.01,0\n{B},0,0.01\n")
        holdings = self.path / "holdings.json"
        holdings.write_text(json.dumps({"currency": "EUR", "positions": {A: 500}, "cash": 5000}))
        output = self.path / "report.json"
        cmd = [sys.executable, "-B", "-m", "src.portfolio.cost_aware_rebalancer",
               "--holdings", str(holdings), "--demo-fee", "1", "--demo-spread-bps", "10",
               "--inflation", "2", "--etf-db", str(db), "--model-dir", str(self.path),
               "--output", str(output)]
        first = subprocess.check_output(cmd)
        self.assertEqual(first, subprocess.check_output(cmd))
        self.assertEqual(first, output.read_bytes())
        report = json.loads(first)
        self.assertEqual(report["search"], "bounded")
        self.assertFalse(report["global_optimum_guaranteed"])
        self.assertGreaterEqual(Decimal(report["final"]["cash"]), 0)
        self.assertTrue(all(Decimal(position["weight"]) <= Decimal("0.40")
                            for position in report["final"]["positions"].values()))
