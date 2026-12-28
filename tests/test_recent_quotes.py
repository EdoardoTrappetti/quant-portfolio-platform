import copy
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from zoneinfo import ZoneInfo

from src.data_collection.etf_universe_pipeline import asset_id, digest, load_catalog
from src.data_collection.recent_quotes import collect, obtain, prices_for
import test_personalized_allocation as personalized_tests

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'config/investment_catalog_frontend.json'


def quote_fixture(ids, day, value=100):
    return {'as_of': str(day), 'retrieved_at': str(day) + 'T12:00:00+00:00',
        'catalog_sha256': digest(CATALOG), 'assets': {ident: {'bars': [
            {'date': str(day-timedelta(days=1)), 'close': value}]} for ident in ids}}


class RecentQuoteTests(unittest.TestCase):
    def setUp(self):
        self.day = datetime.now(ZoneInfo('Europe/Rome')).date()
        self.assets = [a for a in load_catalog(CATALOG)['assets'] if a.get('enabled', True)][:2]
        self.ids = [asset_id(a) for a in self.assets]

    def test_completed_close_only_and_no_interpolation(self):
        payload = quote_fixture(self.ids, self.day)
        day, values = prices_for(self.ids, payload, self.day)
        self.assertLess(day, self.day)
        self.assertEqual(values, [100, 100])
        payload['assets'][self.ids[1]]['bars'][0]['date'] = str(self.day-timedelta(days=2))
        with self.assertRaisesRegex(ValueError, 'common'):
            prices_for(self.ids, payload, self.day)

    def test_stale_future_nonfinite_and_nonpositive_prices_block(self):
        for value in (0, -1, float('nan'), float('inf'), True):
            with self.assertRaises(ValueError):
                prices_for(self.ids, quote_fixture(self.ids, self.day, value), self.day)
        for offset in (0, -1, 8):
            payload = quote_fixture(self.ids, self.day)
            for entry in payload['assets'].values():
                entry['bars'][0]['date'] = str(self.day-timedelta(days=offset))
            with self.assertRaises(ValueError):
                prices_for(self.ids, payload, self.day)

    def test_previous_day_cache_is_not_presented_as_new_acquisition(self):
        payload = quote_fixture(self.ids, self.day-timedelta(days=1))
        with self.assertRaises(ValueError):
            prices_for(self.ids, payload, self.day)

    def test_collection_omits_unfinished_session_without_using_it(self):
        def fake(symbol, start, end):
            day = date.fromisoformat(start); rows = []; i = 0
            while day <= self.day:
                if day.weekday() < 5:
                    rows.append({'date': str(day), 'close': 100+i*.1 if day < self.day else 1e9,
                                 'dividend': 0, 'split_ratio': 0}); i += 1
                day += timedelta(days=1)
            return rows
        payload = collect(CATALOG, self.ids, self.day, fake)
        selected, values = prices_for(self.ids, payload, self.day)
        self.assertLess(selected, self.day)
        self.assertTrue(all(v < 110 for v in values))

    def test_cached_batch_reused_and_failure_does_not_fall_back_to_old_prices(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root/'config').mkdir(); python=root/'python'; python.touch()
            (root/'config/frontend_update.json').write_text(json.dumps({'market_python': str(python)}))
            calls = []
            def execute(command, **kwargs):
                calls.append(command)
                Path(command[command.index('--output')+1]).write_text(json.dumps(quote_fixture(self.ids, self.day)))
                return SimpleNamespace(returncode=0)
            first, evidence = obtain(root, CATALOG, self.ids, self.day, executor=execute)
            second, _ = obtain(root, CATALOG, self.ids, self.day, executor=execute)
            self.assertEqual(len(calls), 1); self.assertEqual(first, second)
            self.assertEqual(evidence['sha256'], digest(evidence['path']))
            with self.assertRaisesRegex(ValueError, 'no stale quote fallback'):
                obtain(root, CATALOG, self.ids, self.day+timedelta(days=1),
                       executor=lambda *a, **k: SimpleNamespace(returncode=2))


class MonthlyModelTests(unittest.TestCase):
    def setUp(self):
        self.fixture = personalized_tests.PersonalizedPipelineTests('test_same_input_reproduces_full_json')
        self.fixture.setUp(); self.addCleanup(self.fixture.tearDown)
        self.ids = [asset_id(a) for a in load_catalog(self.fixture.catalog)['assets']]

    def test_crossing_month_keeps_model_and_changes_sizing_from_recent_prices(self):
        reference = date(2026, 11, 5)
        first = self.fixture.invoke(as_of=date(2026, 11, 20), model_as_of=reference,
            execution_quotes=quote_fixture(self.ids, date(2026, 11, 20), 100))
        later = self.fixture.invoke(as_of=date(2026, 12, 2), model_as_of=reference,
            execution_quotes=quote_fixture(self.ids, date(2026, 12, 2), 200))
        self.assertEqual(first['status'], 'ok'); self.assertEqual(later['status'], 'ok')
        self.assertEqual(later['information_before'], '2026-11-01')
        self.assertEqual(first['model'], later['model'])
        self.assertEqual(later['quote_date'], '2026-12-01')
        for before, after in zip(first['portfolio'], later['portfolio']):
            self.assertAlmostEqual(before['weight'], after['weight'])
            self.assertAlmostEqual(before['quantity_model_units']/2, after['quantity_model_units'])
        self.assertEqual(first['cash_after'], 0); self.assertEqual(later['cash_after'], 0)

    def test_expired_or_future_model_and_missing_recent_prices_are_rejected(self):
        for reference in (date(2026, 9, 30), date(2026, 12, 1)):
            with self.assertRaises(ValueError):
                self.fixture.invoke(model_as_of=reference,
                    execution_quotes=quote_fixture(self.ids, date(2026, 11, 5)))
        with self.assertRaises(ValueError):
            self.fixture.invoke(model_as_of=date(2026, 11, 5))


if __name__ == '__main__':
    unittest.main()
