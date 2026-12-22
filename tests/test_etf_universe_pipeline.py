import copy
import csv
from datetime import date,timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from src.data_collection.etf_universe_pipeline import acquire,load_catalog,run,valid_isin


def prices(start=date(2018,1,1),end=date(2022,4,8)):
    rows=[];day=start;i=0
    while day<end:
        if day.weekday()<5:
            rows.append({'date':str(day),'close':100*(1.0002**i),'dividend':0,'split_ratio':0})
            i+=1
        day+=timedelta(days=1)
    return rows


def asset(isin='IE00B4L5Y983',symbol='A.DE',ticker='A'):
    return dict(isin=isin,name='Test fund',exposure='test',exchange='XETRA',ticker=ticker,
        provider_symbol=symbol,trading_currency='EUR',fund_currency='USD',distribution_policy='Accumulating',
        source='https://issuer.example/fund',reviewed_on='2022-01-01',enabled=True)


class ETFUniverseTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.catalog=self.root/'catalog.json';self.items=[asset()]
        self.write_catalog()
        self.kw=dict(start=date(2018,1,1),end=date(2022,4,8),cutoff=date(2022,1,1),
            evaluation_end=date(2022,4,1),cache=self.root/'cache',output=self.root/'output')

    def tearDown(self): self.tmp.cleanup()

    def write_catalog(self):
        self.catalog.write_text(json.dumps({'schema_version':1,'assets':self.items}))

    def execute(self,rows=None,**changes):
        options={**self.kw,**changes}
        return run(self.catalog,fetcher=lambda *_:copy.deepcopy(rows if rows is not None else prices()),**options)

    def test_isin_checksum_duplicate_and_unsafe_mapping(self):
        self.assertTrue(valid_isin('LU0478205379'))
        self.assertFalse(valid_isin('IE00B4L5Y984'))
        for mutate in ('duplicate','symbol','source','currency'):
            self.items=[asset()]
            if mutate=='duplicate': self.items.append(asset(symbol='B.DE',ticker='B'))
            if mutate=='symbol': self.items[0]['provider_symbol']='../secret'
            if mutate=='source': self.items[0]['source']='file:///etc/passwd'
            if mutate=='currency': self.items[0]['trading_currency']='euro'
            self.write_catalog()
            with self.assertRaises(ValueError): load_catalog(self.catalog)

    def test_ready_exports_use_actual_common_close_and_next_day_availability(self):
        result=self.execute()
        self.assertTrue(result['ready_for_research'])
        with (self.kw['output']/'etf_monthly_vintages.csv').open() as stream:
            rows=list(csv.DictReader(stream))
        january=next(r for r in rows if r['return_month']=='2022-01')
        self.assertEqual(january['available_on'],'2022-02-02')
        raw={r['date']:r['close'] for r in prices()}
        self.assertAlmostEqual(float(january['total_return']),raw['2022-02-01']/raw['2022-01-03']-1)
        frozen=json.loads((self.kw['output']/'selected_universe.json').read_text())
        self.assertEqual(frozen['selected_assets'],result['selected_assets'])

    def test_evaluation_gaps_block_export_without_reselecting_or_shortening(self):
        first=self.execute();before=(self.kw['output']/'selected_universe.json').read_bytes()
        changed=[r for r in prices() if not r['date'].startswith('2022-02')]
        second=self.execute(changed,refresh=True)
        self.assertEqual(first['selected_assets'],second['selected_assets'])
        self.assertEqual(before,(self.kw['output']/'selected_universe.json').read_bytes())
        self.assertFalse(second['ready_for_research'])
        self.assertEqual(second['assets'][0]['selection_status'],'eligible')
        self.assertEqual(second['assets'][0]['evaluation_status'],'blocked')
        self.assertEqual(json.loads((self.kw['output']/'market_provenance.json').read_text())['sources'],[])
        self.assertEqual(len((self.kw['output']/'etf_monthly_vintages.csv').read_text().splitlines()),1)

    def test_future_invalid_price_does_not_change_pre_cutoff_membership(self):
        self.execute();before=(self.kw['output']/'selected_universe.json').read_bytes()
        raw=prices();raw[-20]['close']=-1
        changed=self.execute(raw,refresh=True)
        self.assertEqual(before,(self.kw['output']/'selected_universe.json').read_bytes())
        self.assertFalse(changed['ready_for_research'])

    def test_training_duplicate_negative_nan_and_actions_rejected(self):
        for kind in ('duplicate','negative','nan','distribution','split','action_fields'):
            raw=prices()
            if kind=='duplicate': raw.append(raw[5].copy())
            if kind=='negative': raw[5]['close']=-1
            if kind=='nan': raw[5]['close']=float('nan')
            if kind=='distribution': raw[5]['dividend']=1
            if kind=='split': raw[5]['split_ratio']=2
            if kind=='action_fields': raw[5].pop('dividend')
            with tempfile.TemporaryDirectory() as output:
                result=self.execute(raw,refresh=True,output=Path(output))
                self.assertFalse(result['ready_for_research'],kind)
                self.assertNotEqual(result['assets'][0]['selection_status'],'eligible',kind)

    def test_anomalies_are_flagged_not_repaired(self):
        raw=prices();raw[5]['close']*=2
        result=self.execute(raw)
        self.assertIn('large_daily_move_review',result['assets'][0]['selection_reasons'])
        payload=json.loads(next(self.kw['cache'].glob('*.json')).read_text())
        self.assertEqual(payload['bars'][5]['close'],raw[5]['close'])

    def test_insufficient_history_and_custom_minimum(self):
        result=self.execute(min_training_months=60)
        self.assertIn('insufficient_training_months',result['assets'][0]['selection_reasons'])
        replay=self.execute(min_training_months=12,offline=True)
        self.assertTrue(replay['ready_for_research'])

    def test_distribution_fx_and_disabled_not_downloaded(self):
        for field,value,reason in [('distribution_policy','Distributing','distribution_ledger_required'),
                ('trading_currency','USD','fx_conversion_required'),('enabled',False,'disabled')]:
            self.items=[asset()];self.items[0][field]=value;self.write_catalog()
            fetcher=Mock()
            result=run(self.catalog,fetcher=fetcher,**self.kw)
            fetcher.assert_not_called()
            self.assertEqual(result['assets'][0]['selection_reasons'],[reason])

    def test_one_provider_failure_is_reported_and_blocks_incomplete_cohort(self):
        self.items.append(asset('IE00B5BMR087','B.DE','B'));self.write_catalog()
        def fetch(symbol,*_):
            if symbol=='B.DE': raise ConnectionError('provider unavailable')
            return prices()
        result=run(self.catalog,fetcher=fetch,**self.kw)
        self.assertFalse(result['ready_for_research'])
        self.assertEqual([r['selection_status'] for r in result['assets']],['eligible','unavailable'])
        self.assertIn('candidate_acquisition_incomplete',result['joint_errors'])

    def test_cache_identity_offline_and_refresh_immutability(self):
        fetch=Mock(return_value=prices())
        first=acquire(asset(),self.kw['start'],self.kw['end'],self.kw['cache'],fetcher=fetch)
        original=Path(first[1]['cache']);before=original.read_bytes()
        acquire(asset(),self.kw['start'],self.kw['end'],self.kw['cache'],offline=True,fetcher=fetch)
        self.assertEqual(fetch.call_count,1)
        altered=prices();altered[-1]['close']*=1.001
        refreshed=acquire(asset(),self.kw['start'],self.kw['end'],self.kw['cache'],refresh=True,fetcher=lambda *_:altered)
        self.assertNotEqual(first[1]['cache'],refreshed[1]['cache'])
        self.assertEqual(original.read_bytes(),before)
        raw=json.loads(before);raw['symbol']='WRONG';original.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError,'identity'):
            acquire(asset(),self.kw['start'],self.kw['end'],self.kw['cache'],offline=True)
        with self.assertRaises(FileNotFoundError):
            acquire(asset(symbol='NEW.DE'),self.kw['start'],self.kw['end'],self.kw['cache'],offline=True)

    def test_common_boundary_failure_is_not_hidden_by_per_asset_passes(self):
        self.items.append(asset('IE00B5BMR087','B.DE','B'));self.write_catalog()
        def fetch(symbol,*_):
            return [r for r in prices() if date.fromisoformat(r['date']).day>7
                    or date.fromisoformat(r['date']).day%2==(symbol=='A.DE')]
        result=run(self.catalog,fetcher=fetch,**self.kw)
        self.assertEqual(len(result['selected_assets']),2)
        self.assertTrue(all(r['evaluation_status']=='pass' for r in result['assets']))
        self.assertFalse(result['ready_for_research'])
        self.assertIn('requested_evaluation_horizon_not_covered',result['joint_errors'])

    def test_identical_replays_produce_identical_artifacts(self):
        self.execute()
        before={p.name:p.read_bytes() for p in self.kw['output'].iterdir()}
        self.execute(offline=True)
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.kw['output'].iterdir()})

    def test_invalid_dates_thresholds_and_offline_refresh_are_rejected(self):
        for changes in ({'cutoff':date(2022,1,2)},{'min_training_months':0},
                        {'max_daily_move':float('nan')},{'offline':True,'refresh':True}):
            with self.assertRaises(ValueError): self.execute(**changes)


if __name__=='__main__': unittest.main()
