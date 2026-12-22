import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from src.brokers.broker_database import BrokerDatabase, OrderCostRule, TariffNotFoundError
from src.etf.database import SCHEMA_PATH
from src.etf.etf_cost_engine import ETFCostEngine
from src.portfolio.net_performance_backtest import MarketRow, backtest, load_market_csv


class BacktestTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.executescript(SCHEMA_PATH.read_text())
        self.conn.executescript("""
            INSERT INTO etf_master (isin,fund_name) VALUES ('TEST','ETF');
            INSERT INTO etf_listings (listing_id,isin,ticker,exchange,trading_currency)
            VALUES (1,'TEST','ETF','XETRA','EUR');
        """)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.database = BrokerDatabase(self.directory / "broker.sqlite")
        self.database.add_plan_version(
            "Broker", "standard", valid_from="2026-01-01",
            source="Test plan", simulation=True,
            rules=[OrderCostRule(side, "EUR", fixed_fee=1) for side in ("BUY", "SELL")],
        )
        self.asset = "TEST|XETRA|ETF|EUR"
        self.days = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(8)]
        self.panel = {
            day: {self.asset: MarketRow(Decimal(price), Decimal(price), Decimal(0), Decimal(1))}
            for day, price in zip(self.days, (10, 11, 12, 13, 14, 15, 16, 17))
        }

    def run_backtest(self, panel, *, end=None, interval=1, max_cash_weight=None):
        return backtest(
            panel, {self.asset: 1}, start=self.days[3], end=end or self.days[-1],
            capital=100, currency="EUR", engine=ETFCostEngine(self.conn),
            tariff_at=lambda day: self.database.find_tariffs(
                "Broker", "standard", {"BUY", "SELL"}, "EUR", as_of=day, simulation=True,
            ),
            lookback=2, interval=interval, cap=1, gamma=1, max_cash_weight=max_cash_weight,
        )

    def test_execution_day_return_is_excluded_from_fit(self):
        first = self.days[3]
        original = self.run_backtest(self.panel)
        changed = dict(self.panel)
        changed[first] = {self.asset: MarketRow(Decimal(50), Decimal(50), Decimal(0), Decimal(1))}
        altered = self.run_backtest(changed)
        before = original["strategies"]["cost_aware"]["decisions"][0]
        after = altered["strategies"]["cost_aware"]["decisions"][0]
        self.assertEqual(before["signal_as_of"], self.days[2])
        self.assertLess(before["signal_as_of"], before["date"])
        self.assertEqual(before["expected_returns"], after["expected_returns"])
        self.assertNotEqual(before["orders"], after["orders"])

    def test_changing_future_data_leaves_past_outputs_identical(self):
        baseline = self.run_backtest(self.panel, end=self.days[5])
        future = dict(self.panel)
        future[self.days[-1]] = {
            self.asset: MarketRow(Decimal(200), Decimal(205), Decimal(0), Decimal(1))
        }
        extended = self.run_backtest(future)
        for name, result in baseline["strategies"].items():
            compared = extended["strategies"][name]
            self.assertEqual(result["daily"], compared["daily"][:len(result["daily"])])
            self.assertEqual(result["decisions"], compared["decisions"][:len(result["decisions"])])

    def test_dividends_splits_and_initial_commission_reconcile(self):
        changed = dict(self.panel)
        changed[self.days[4]] = {self.asset: MarketRow(Decimal("6.5"), Decimal("6.5"),
                                                       Decimal("0.50"), Decimal(2))}
        result = self.run_backtest(changed, end=self.days[4])
        benchmark = result["strategies"]["equal_weight_buy_and_hold"]
        self.assertEqual(benchmark["summary"]["trading_cost"], 1)
        self.assertEqual(benchmark["daily"][0]["value"], 99)
        self.assertEqual(benchmark["daily"][1]["value"], Decimal("102.5"))
        self.assertEqual(benchmark["final_holdings"][self.asset], 14)
        self.assertEqual(result["strategies"]["cash"]["summary"]["final_equity"], 100)

    def test_tariff_is_resolved_on_trade_date(self):
        self.database.close_plan_version(1, valid_until=self.days[4])
        self.database.add_plan_version(
            "Broker", "standard", valid_from=self.days[4], source="Test new", simulation=True,
            rules=[OrderCostRule(side, "EUR", fixed_fee=2) for side in ("BUY", "SELL")],
        )
        result = self.run_backtest(self.panel, end=self.days[4])
        decisions = result["strategies"]["equal_weight_periodic"]["decisions"]
        self.assertEqual([d["tariff_versions"]["BUY"] for d in decisions], [1, 2])
        self.database.close_plan_version(2, valid_until=self.days[5])
        with self.assertRaises(TariffNotFoundError):
            self.run_backtest(self.panel, end=self.days[5])

    def test_missing_quotes_and_delayed_observation_fail(self):
        incomplete = dict(self.panel, **{self.days[4]: {}})
        with self.assertRaisesRegex(ValueError, "Incomplete session"):
            self.run_backtest(incomplete)
        path = self.directory / "market.csv"
        path.write_text("date,asset_id,available_on,bid,ask,distribution,split_ratio\n"
                        f"{self.days[2]},{self.asset},{self.days[3]},10,11,0,1\n")
        with self.assertRaisesRegex(ValueError, "available"):
            load_market_csv(path, {self.asset}, self.days[-1])

    def test_full_investment_policy_is_checked_on_each_rebalance(self):
        result = self.run_backtest(self.panel, max_cash_weight="0.10")
        self.assertNotIn("cash", result["strategies"])
        decisions = result["strategies"]["cost_aware"]["decisions"]
        self.assertEqual(len(decisions), 5)
        self.assertTrue(all(row["cash_weight"] <= Decimal("0.10") for row in decisions))

    def test_repeat_is_deterministic(self):
        self.assertEqual(self.run_backtest(self.panel), self.run_backtest(self.panel))
