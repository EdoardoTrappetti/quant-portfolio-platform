import unittest
from unittest.mock import Mock, patch

from src.portfolio.inflation import DATASET, SERIES, load_italian_hicp


class InflationTests(unittest.TestCase):
    def response(self, month="2026-09", values=None):
        filters = {**SERIES, "time": month}
        response = Mock(url="https://ec.europa.eu/example")
        response.json.return_value = {
            "id": list(filters),
            "size": [1] * len(filters),
            "dimension": {key: {"category": {"index": {value: 0}}}
                          for key, value in filters.items()},
            "value": {"0": 1.7} if values is None else values,
        }
        return response

    @patch("src.portfolio.inflation.requests.get")
    def test_valuation_date_selects_first_final_release(self, get):
        get.return_value = self.response()
        result = load_italian_hicp("2026-11-04")
        self.assertEqual((result.annual_percent, result.reference_month, result.dataset),
                         (1.7, "2026-09", DATASET))
        self.assertEqual(get.call_args.kwargs["params"], {**SERIES, "time": "2026-09"})

    @patch("src.portfolio.inflation.requests.get")
    def test_future_observation_is_rejected(self, get):
        get.return_value = self.response("2026-10")
        with self.assertRaisesRegex(ValueError, "supply --inflation"):
            load_italian_hicp("2026-11-04")

    @patch("src.portfolio.inflation.requests.get")
    def test_missing_value_is_not_replaced_by_zero(self, get):
        get.return_value = self.response(values={})
        with self.assertRaisesRegex(ValueError, "unavailable"):
            load_italian_hicp("2026-11-04")
