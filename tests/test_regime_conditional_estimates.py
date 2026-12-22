import unittest
from datetime import date

import numpy as np

from src.models.adaptive_regime_engine import VintagePanel, calibrate, demo_vintages
from src.models.regime_conditional_estimates import ReturnPanel, ReturnVintage, estimate


class RegimeEstimateTests(unittest.TestCase):
    def setUp(self):
        self.calibration = {
            "decision_month": "2025-06",
            "information_before": "2025-06-01",
            "status": "ok",
            "regime_scope": "2025-06:RAW_K2",
            "selected_model": "RAW_K2",
            "regime_probabilities": [0.6, 0.4],
            "historical_signals": [
                self.signal(3, 1, [1, 0]),
                self.signal(4, 2, [0, 1]),
                self.signal(5, 3, [0, 1]),
            ],
        }
        self.returns = [self.row(3, 0.01), self.row(4, 0.02), self.row(5, -0.01)]

    @staticmethod
    def signal(decision, observation, probabilities):
        return {
            "decision_month": f"2025-{decision:02d}",
            "observation_month": f"2025-{observation:02d}",
            "latest_input_available_on": date(2025, decision - 1, 15).isoformat(),
            "probabilities": probabilities,
        }

    @staticmethod
    def row(month, value, *, release=None, asset="ETF"):
        day = date(2025, month + 1, 5) if release is None else release
        return ReturnVintage(date(2025, month, 1), asset, day, value)

    def test_pairs_by_historical_decision_month_with_known_returns(self):
        panel = ReturnPanel(self.returns, ["ETF"])
        report = estimate(self.calibration, panel, min_months=2)
        self.assertEqual([item["return_month"] for item in report["paired_months"]],
                         ["2025-03", "2025-04"])
        self.assertAlmostEqual(report["unconditional"]["annual_expected_returns"]["ETF"], 0.18)
        self.assertEqual(report["regimes"][0]["conditional_weight"], 0)

    def test_future_return_and_revision_at_cutoff_cannot_change_estimate(self):
        baseline = estimate(self.calibration, ReturnPanel(self.returns, ["ETF"]), min_months=2)
        future = [self.row(3, 0.99, release=date(2025, 6, 1)), self.row(6, 0.75)]
        actual = estimate(self.calibration, ReturnPanel(self.returns + future, ["ETF"]), min_months=2)
        self.assertEqual(actual, baseline)

    def test_delayed_macro_signal_and_missing_etf_are_handled(self):
        self.calibration["historical_signals"][0]["latest_input_available_on"] = "2025-03-01"
        with self.assertRaisesRegex(ValueError, "point-in-time"):
            estimate(self.calibration, ReturnPanel(self.returns, ["ETF"]), min_months=2)
        self.calibration["historical_signals"][0]["latest_input_available_on"] = "2025-02-15"
        rows = self.returns + [self.row(3, 0.02, asset="ETF_B")]
        actual = estimate(self.calibration, ReturnPanel(rows, ["ETF", "ETF_B"]), min_months=2)
        self.assertEqual(actual["status"], "unavailable")
        self.assertEqual(actual["observations"], 1)

    def test_total_covariance_includes_differences_between_regime_means(self):
        self.returns = [self.row(3, -0.10), self.row(4, -0.10), self.row(5, 0.10),
                        self.row(6, 0.10)]
        self.calibration["decision_month"] = "2025-08"
        self.calibration["information_before"] = "2025-08-01"
        self.calibration["historical_signals"] = [
            self.signal(month, month - 2, [1, 0] if month < 5 else [0, 1])
            for month in range(3, 7)
        ]
        report = estimate(self.calibration, ReturnPanel(self.returns, ["ETF"]),
                          min_months=2, shrinkage_months=1)
        means = [row["annual_expected_returns"]["ETF"] for row in report["regimes"]]
        covs = [row["annual_covariance"]["ETF"]["ETF"] for row in report["regimes"]]
        combined_mean = report["annual_expected_returns"]["ETF"]
        combined_cov = report["annual_covariance"]["ETF"]["ETF"]
        self.assertAlmostEqual(combined_mean, 0.6 * means[0] + 0.4 * means[1])
        self.assertGreater(combined_cov, 0.6 * covs[0] + 0.4 * covs[1])
        self.assertAlmostEqual(combined_cov, 0.6 * covs[0] + 0.4 * covs[1]
                               + 0.6 * 0.4 * (means[0] - means[1]) ** 2 / 12)

    def test_historical_replay_uses_only_available_macro_inputs(self):
        panel = VintagePanel(demo_vintages(), ("growth", "inflation", "stress"))
        calibration = calibrate(panel, date(2025, 6, 1), components=2)
        history = calibration["historical_signals"]
        self.assertTrue(history)
        for signal in history:
            decision = signal["decision_month"]
            self.assertLess(signal["latest_input_available_on"], decision + "-01")
            self.assertLess(decision, calibration["decision_month"])
            self.assertTrue(np.isclose(sum(signal["probabilities"]), 1))
