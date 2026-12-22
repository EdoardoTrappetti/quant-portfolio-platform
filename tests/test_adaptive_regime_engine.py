import unittest
from datetime import date

from src.models.adaptive_regime_engine import Vintage, VintagePanel, calibrate, demo_vintages


class AdaptiveRegimeTests(unittest.TestCase):
    features = ("growth", "inflation", "stress")
    cutoff = date(2025, 11, 1)

    def panel(self, extra=()):
        return VintagePanel([*demo_vintages(), *extra], self.features)

    def test_complete_month_and_release_cutoff(self):
        first = date(2025, 9, 1)
        second = date(2025, 10, 1)
        panel = VintagePanel([
            Vintage(first, "a", date(2025, 10, 2), 1),
            Vintage(first, "b", date(2025, 10, 18), 2),
            Vintage(first, "a", self.cutoff, 3),
            Vintage(second, "a", self.cutoff, 4),
            Vintage(second, "b", date(2025, 11, 12), 5),
        ], ("a", "b"))
        self.assertEqual(panel.snapshot(self.cutoff), {
            first: [(date(2025, 10, 2), 1), (date(2025, 10, 18), 2)],
        })
        self.assertEqual(panel.snapshot(date(2025, 11, 2))[first][0], (self.cutoff, 3))

    def test_future_macro_revision_cannot_change_calibration(self):
        expected = calibrate(self.panel(), self.cutoff, components=2)
        amended = calibrate(self.panel([
            Vintage(date(2023, 1, 1), "growth", self.cutoff, 999),
            Vintage(date(2025, 9, 1), "inflation", date(2025, 11, 2), -999),
        ]), self.cutoff, components=2)
        self.assertEqual(expected, amended)

    def test_late_revision_cannot_leak_into_model_selection(self):
        baseline = calibrate(self.panel(), self.cutoff, components=2)
        amended = calibrate(self.panel([
            Vintage(date(2023, 1, 1), "growth", date(2025, 10, 30), 99),
        ]), self.cutoff, components=2)
        self.assertEqual(baseline["candidate_results"], amended["candidate_results"])
        self.assertNotEqual(baseline["training_regimes"], amended["training_regimes"])

    def test_signal_is_separate_and_candidate_probabilities_are_valid(self):
        report = calibrate(self.panel(), self.cutoff, components=2)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["signal_observation_month"], "2025-09")
        self.assertAlmostEqual(sum(report["regime_probabilities"]), 1)
        self.assertTrue(all(row["observation_month"] < report["signal_observation_month"]
                            for row in report["training_regimes"]))
        self.assertTrue(all(row["latest_input_available_on"] < self.cutoff.isoformat()
                            for row in report["training_regimes"]))
        self.assertTrue(all(row["available_on"] < self.cutoff.isoformat()
                            for row in report["signal_inputs"].values()))
        self.assertEqual(sum(row["status"] == "selected" for row in report["candidate_results"]), 1)
        self.assertTrue(any(row["space"] == "PCA" for row in report["candidate_results"]))

    def test_insufficient_history_is_explicit(self):
        self.assertEqual(calibrate(self.panel(), date(2012, 1, 1))["status"], "unavailable")
