import copy
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from src.models.adaptive_regime_engine import calibrate
from src.portfolio.adaptive_walk_forward import demo, evaluate


class AdaptiveWalkForwardTests(unittest.TestCase):
    def test_monthly_refits_zero_cash_and_reproducibility(self):
        with tempfile.TemporaryDirectory() as directory:
            result = demo(Path(directory), date(2025, 10, 1), date(2025, 12, 1))
        with tempfile.TemporaryDirectory() as directory:
            repeated = demo(Path(directory), date(2025, 10, 1), date(2025, 12, 1))
        self.assertEqual(result, repeated)
        self.assertEqual(result["months"], 3)
        self.assertEqual(len(result["calibrations"]), 3)
        adaptive = result["strategies"]["adaptive_macro"]
        self.assertEqual(len(adaptive["monthly"]), 3)
        self.assertTrue(all(item["cash"] == 0 for item in adaptive["monthly"]))
        for item in result["calibrations"]:
            cutoff = item["decision_date"]
            self.assertEqual(cutoff, item["macro"]["information_before"])
            self.assertTrue(all(row["latest_return_available_on"] < cutoff
                                for row in item["estimates"]["paired_months"]))
        self.assertTrue(all(value >= 0 for value in adaptive["final_holdings"].values()))

    def test_future_macro_revision_leaves_earlier_decision_unchanged(self):
        def revise(panel, cutoff, **kwargs):
            if cutoff == date(2025, 11, 1):
                revised = copy.deepcopy(panel)
                key = next(key for key in revised.series if key[1] == "growth")
                series = revised.series[key]
                from src.models.adaptive_regime_engine import Series
                pairs = sorted([*zip(series.dates, series.values), (date(2025, 12, 15), 999.0)])
                revised.series[key] = Series(tuple(p[0] for p in pairs), tuple(p[1] for p in pairs))
                return calibrate(revised, cutoff, **kwargs)
            return calibrate(panel, cutoff, **kwargs)
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            baseline = demo(Path(first), date(2025, 10, 1), date(2025, 11, 1))
            with patch("src.portfolio.adaptive_walk_forward.calibrate", side_effect=revise):
                changed = demo(Path(second), date(2025, 10, 1), date(2025, 11, 1))
        self.assertEqual(baseline, changed)

    def test_actual_execution_day_does_not_move_macro_cutoff(self):
        def shifted(*args, **kwargs):
            market = copy.deepcopy(args[2])
            # November 1 is replaced by an executable session on November 3.
            market["2025-11-03"] = market.pop("2025-11-01")
            changed_args = (*args[:2], market, *args[3:])
            return evaluate(*changed_args, **kwargs)
        with tempfile.TemporaryDirectory() as directory:
            with patch("src.portfolio.adaptive_walk_forward.evaluate", side_effect=shifted):
                report = demo(Path(directory), date(2025, 10, 1), date(2025, 11, 1))
        self.assertEqual(report["calibrations"][1]["decision_date"], "2025-11-03")
        self.assertEqual(report["calibrations"][1]["signal_cutoff"], "2025-11-01")
        self.assertEqual(report["calibrations"][1]["macro"]["information_before"], "2025-11-01")

    def test_full_three_years_include_terminal_valuation(self):
        with tempfile.TemporaryDirectory() as directory:
            result = demo(Path(directory), date(2023, 1, 1), date(2025, 12, 1))
        self.assertEqual(result["months"], 36)
        self.assertEqual(result["strategies"]["adaptive_macro"]["monthly"][-1]["date"], "2026-01-01")
        self.assertEqual(len(result["calibrations"]), 36)
