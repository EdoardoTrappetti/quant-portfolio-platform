import tempfile
import unittest
from unittest.mock import patch
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

from src.data_collection.fred_vintage_collector import first_vintage, collect, monthly_features, snapshot
from src.data_collection.openbb_market_collector import execution_proxy, monthly_returns, normalize


class RealDataCollectorTests(unittest.TestCase):
    def test_fred_snapshot_is_dated_cached_and_excludes_key(self):
        session = Mock()
        session.get.return_value.status_code = 200
        session.get.return_value.json.return_value = {
            "count": 1, "observations": [{"date": "2024-01-01", "value": "100",
                                         "realtime_start": "2024-03-31", "realtime_end": "2024-03-31"}],
        }
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            first = snapshot(session, "secret-key", "CPIENGSL", "2020-01-01", date(2024, 3, 31), cache)
            self.assertEqual(first, snapshot(session, "secret-key", "CPIENGSL", "2020-01-01",
                                             date(2024, 3, 31), cache))
            self.assertEqual(session.get.call_count, 1)
            self.assertNotIn("secret-key", next(cache.iterdir()).read_text())
            self.assertEqual(session.get.call_args.kwargs["params"]["realtime_end"], "2024-03-31")

    def test_first_vintage_cache_preserves_true_archive_start(self):
        session = Mock()
        session.get.return_value.status_code = 200
        session.get.return_value.json.return_value = {"vintage_dates": ["2011-04-06"]}
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            self.assertEqual(first_vintage(session, "secret-key", "DCOILWTICO", cache),
                             date(2011, 4, 6))
            first_vintage(session, "secret-key", "DCOILWTICO", cache)
            self.assertEqual(session.get.call_count, 1)
            self.assertNotIn("secret-key", next(cache.iterdir()).read_text())

    @patch("src.data_collection.fred_vintage_collector.first_vintage")
    @patch("src.data_collection.fred_vintage_collector.snapshot")
    def test_pre_archive_snapshots_are_skipped_not_replaced(self, snapshot_mock, first_mock):
        first_mock.return_value = date(2011, 4, 6)
        with tempfile.TemporaryDirectory() as directory:
            rows, report = collect(["WTI_MOM"], date(2010, 12, 1), date(2011, 1, 1),
                                   "2000-01-01", "secret-key", Path(directory))
        snapshot_mock.assert_not_called()
        self.assertEqual(rows, [])
        self.assertEqual(len(report), 2)
        self.assertTrue(all(row["status"] == "unavailable_before_archive" for row in report))

    def test_fred_aggregation_uses_same_snapshot_for_growth(self):
        rows = [{"date": day, "value": str(value), "realtime_start": "2024-03-31",
                 "realtime_end": "2024-03-31"}
                for day, value in [("2024-01-31", 100), ("2024-02-15", 105),
                                   ("2024-02-29", 110), ("2024-03-30", 121)]]
        result = monthly_features(rows, date(2024, 3, 31), "last", "mom")
        self.assertAlmostEqual(result[date(2024, 2, 1)], 10)
        self.assertAlmostEqual(result[date(2024, 3, 1)], 10)

    def test_incompatible_fred_vintage_rejected(self):
        row = {"date": "2024-01-01", "value": "100",
               "realtime_start": "2024-04-01", "realtime_end": "9999-12-31"}
        with self.assertRaises(ValueError):
            monthly_features([row], date(2024, 3, 31), "last", "level")

    def test_total_return_includes_distribution(self):
        bars = normalize([
            {"date": "2024-01-31", "close": 100},
            {"date": "2024-02-29", "close": 99, "dividend": 2},
        ])
        rows = monthly_returns(bars, "ETF")
        self.assertEqual(rows[0]["return_month"], "2024-02")
        self.assertAlmostEqual(rows[0]["total_return"], 0.01)
        self.assertEqual(rows[0]["available_on"], "2024-03-01")

    def test_proxy_uses_first_actual_common_session_and_explicit_spread(self):
        series = {"ETF": normalize([{"date": "2024-06-03", "close": 100}])}
        rows = execution_proxy(series, "2024-06-01", "2024-06-01", 10)
        self.assertEqual(rows[0]["date"], "2024-06-03")
        self.assertEqual(Decimal(rows[0]["bid"]), Decimal("99.95"))
        self.assertEqual(Decimal(rows[0]["ask"]), Decimal("100.05"))

    def test_proxy_rejects_distribution_and_missing_month(self):
        series = {"ETF": normalize([{"date": "2024-06-03", "close": 100, "dividend": 1}])}
        with self.assertRaises(ValueError):
            execution_proxy(series, "2024-06-01", "2024-06-01", 10)
        with self.assertRaises(ValueError):
            execution_proxy({"ETF": normalize([{"date": "2024-07-03", "close": 100}])},
                            "2024-06-01", "2024-06-01", 10)
