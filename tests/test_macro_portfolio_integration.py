import copy
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from src.portfolio.macro_portfolio_integration import demo, select_estimate


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            cls.result = demo(Path(tmp))

    def report(self):
        return {"currency": "EUR", "returns_basis": "net_of_ongoing_costs",
                "calibrations": [copy.deepcopy(self.result["estimate_provenance"])]}

    def test_initial_allocation_is_long_only_and_reconciles(self):
        result = self.result
        self.assertEqual(result["mode"], "initial_allocation")
        self.assertEqual(result["decision"], "REBALANCE")
        self.assertTrue(result["final"]["within_limits"])
        self.assertEqual(result["final"]["cash_weight"], Decimal("0"))
        self.assertEqual(result["final"]["cash"], Decimal("0"))
        self.assertTrue(all(row["side"] == "BUY" for row in result["orders"]))
        self.assertEqual(result["initial"]["equity"] - result["costs"]["total"],
                         result["final"]["equity"])

    def test_future_or_stale_calibration_rejected(self):
        for day in ("2025-11-30", "2026-01-01"):
            with self.subTest(day=day), self.assertRaises(ValueError):
                select_estimate(self.report(), day, "EUR")

    def test_wrong_assets_currency_and_future_return_rejected(self):
        report = self.report()
        with self.assertRaises(ValueError):
            select_estimate(report, "2025-12-01", "USD")
        report["calibrations"][0]["paired_months"][0]["latest_return_available_on"] = "2025-12-01"
        with self.assertRaises(ValueError):
            select_estimate(report, "2025-12-01", "EUR")
        report = self.report()
        report["calibrations"][0]["annual_covariance"].pop(next(iter(
            report["calibrations"][0]["annual_covariance"])))
        with self.assertRaises(ValueError):
            select_estimate(report, "2025-12-01", "EUR")

    def test_demo_reproducible(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.result, demo(Path(tmp)))
