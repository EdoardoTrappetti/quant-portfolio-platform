import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock

from src.data_collection.macro_series_audit import (
    AuditClient, audit, compare_values, inspect_local_source, inspect_series, numeric_observations,
)

AS_OF = date(2024, 12, 31)


class FakeClient:
    def metadata(self, series, as_of):
        if series == "BROKEN":
            raise ValueError("Series not found")
        return {"id": series, "frequency": "Weekly", "units": "Index",
                "seasonal_adjustment": "Not Seasonally Adjusted", "notes": "Methodology"}

    def vintages(self, series, as_of):
        return ["2022-11-10", "2023-01-10"]

    def observations(self, series, vintage, start):
        value = "1" if vintage == date(2022, 11, 10) else "2"
        return [{"date": "2020-01-03", "value": value,
                 "realtime_start": str(vintage), "realtime_end": str(vintage)}]


class MacroAuditTests(unittest.TestCase):
    def test_coverage_distinguishes_backfill_from_historical_availability(self):
        result, values = inspect_series(FakeClient(), "ANY_FUTURE_SERIES", AS_OF, "1990-01-01",
                                        [date(2021, 12, 31)])
        self.assertEqual(result["first_archived_vintage"], "2022-11-10")
        self.assertEqual(result["snapshots"][0]["status"], "before_archive")
        self.assertEqual(result["snapshots"][1]["backfilled_observations_before_archive"], 1)
        self.assertEqual(result["sampled_revisions"][0]["changed_observations"], 1)
        self.assertNotIn(date(2021, 12, 31), values)

    def test_old_first_vintage_before_requested_observation_window_needs_no_fetch(self):
        client=Mock(wraps=FakeClient())
        result,values=inspect_series(client,'ANY',AS_OF,'2023-01-01',[])
        self.assertEqual(result['status'],'ok')
        self.assertEqual(result['snapshots'][0]['status'],'before_observation_window')
        self.assertEqual(client.observations.call_count,1)
        self.assertNotIn(date(2022,11,10),values)

    def test_series_errors_do_not_hide_other_results(self):
        report = audit(FakeClient(), ["OK", "BROKEN"], AS_OF, "1990-01-01", [], [], [])
        self.assertEqual(report["status"], "partial_failure")
        self.assertEqual([row["status"] for row in report["series"]], ["ok", "error"])

    def test_comparison_never_automatically_authorizes_splicing(self):
        report = audit(FakeClient(), ["A", "B"], AS_OF, "1990-01-01", [], [("A", "B")], [])
        comparison, = report["comparisons"]
        self.assertTrue(comparison["metadata_compatible"])
        self.assertEqual(comparison["methodology_decision"], "manual_review_required")
        self.assertEqual(comparison["comparison"]["rmse"], 0)

    def test_numeric_comparison_and_constant_series(self):
        result = compare_values({"2020-01-01": 1, "2020-02-01": 3},
                                {"2020-01-01": 2, "2020-02-01": 4})
        self.assertEqual(result["rmse"], 1)
        self.assertAlmostEqual(result["correlation"], 1)
        self.assertIsNone(compare_values({"2020-01-01": 1}, {"2020-01-01": 2})["correlation"])
        self.assertEqual(compare_values({}, {})["common_observations"], 0)

    def test_future_snapshot_observation_is_rejected(self):
        with self.assertRaises(ValueError):
            numeric_observations([{"date": "2025-01-01", "value": "1",
                                   "realtime_start": "2024-12-31", "realtime_end": "2024-12-31"}], AS_OF)

    def test_api_cache_preserves_query_without_secret(self):
        session = Mock()
        session.get.return_value.status_code = 200
        session.get.return_value.json.return_value = {"vintage_dates": ["2022-11-10"], "count": 1}
        with tempfile.TemporaryDirectory() as directory:
            client = AuditClient("private-key", Path(directory), session)
            self.assertEqual(client.vintages("TEST", AS_OF), ["2022-11-10"])
            self.assertEqual(client.vintages("TEST", AS_OF), ["2022-11-10"])
            self.assertEqual(session.get.call_count, 1)
            for path in Path(directory).iterdir():
                self.assertNotIn("private-key", path.read_text())

    def test_paginated_vintage_catalog_is_complete(self):
        session = Mock()
        session.get.return_value.status_code = 200
        session.get.return_value.json.side_effect = [
            {"vintage_dates": ["2022-11-10"], "count": 2},
            {"vintage_dates": ["2023-01-10"], "count": 2},
        ]
        with tempfile.TemporaryDirectory() as directory:
            client = AuditClient("key", Path(directory), session)
            self.assertEqual(client.vintages("TEST", AS_OF), ["2022-11-10", "2023-01-10"])
            self.assertEqual(session.get.call_args.kwargs["params"]["offset"], 1)

    def test_local_csv_matches_values_without_establishing_release_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "local.csv")
            path.write_text("observation_date,A\n2020-01-03,2\n")
            report = audit(FakeClient(), ["A"], AS_OF, "1990-01-01", [], [], [("A", path)])
            self.assertEqual(report["local_files"][0]["comparison"]["rmse"], 0)
            self.assertEqual(report["local_files"][0]["vintage_provenance"],
                             "not_established_by_date_value_csv")


class IndependentFileAuditTests(unittest.TestCase):
    def test_independent_series_has_coverage_but_unknown_release_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "macro.csv")
            path.write_text("month,FUTURE_SOURCE\n2020-01-01,1\n2020-02-01,2\n")
            report = inspect_local_source("FUTURE_SOURCE", path)
            self.assertEqual(report["numeric_observations"], 2)
            self.assertEqual(report["status"], "release_history_unverified")
            self.assertEqual(report["median_spacing_days"], 31)
            self.assertEqual(len(report["sha256"]), 64)
