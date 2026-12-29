import copy,json,tempfile,unittest
from unittest.mock import Mock,patch
import requests
from datetime import date
from pathlib import Path
from src.data_collection.purchasing_power import SERIES,URL,SNAPSHOT,parse_indices,load_snapshot,purchasing_power,collect,refresh_reference


def payload(values=(100,110,121)):
    return {'id':['freq','unit','coicop18','geo','time'],'size':[1,1,1,1,3],
        'updated':'2024-04-01T10:00:00+0100','dimension':{**{k:{'category':{'index':{v:0}}} for k,v in SERIES.items()},
        'time':{'category':{'index':{'2024-01':0,'2024-02':1,'2024-03':2}}}},'value':{str(i):v for i,v in enumerate(values)}}


def snapshot(values=(100,110,121)):
    raw=payload(values)
    return {'schema_version':1,'fetched_at':'2024-04-01T10:00:00+00:00','as_of':'2024-04-01',
        'dataset':'prc_hicp_minr','source_updated':raw['updated'],'series':SERIES,'source':URL+'?geo=IT','raw_payload':raw,'indices':parse_indices(raw,'2024-04-01')}

class PurchasingPowerTests(unittest.TestCase):
    def test_deflates_level_ratio_and_keeps_nominal_cash_constant(self):
        rows=purchasing_power(snapshot(),1000,'2024-01','2024-03')
        self.assertEqual([r['nominal'] for r in rows],[1000]*3)
        self.assertEqual(rows[0]['real'],1000)
        self.assertAlmostEqual(rows[-1]['real'],1000/1.21)
    def test_amount_scales_and_deflation_can_increase_purchasing_power(self):
        a=purchasing_power(snapshot((100,98,95)),5000,'2024-01','2024-03')
        b=purchasing_power(snapshot((100,98,95)),10000,'2024-01','2024-03')
        self.assertGreater(a[-1]['real'],5000);self.assertAlmostEqual(b[-1]['real'],2*a[-1]['real'])
    def test_no_interpolation_or_unpublished_future_month(self):
        for start,end in [('2023-12','2024-03'),('2024-01','2024-04')]:
            with self.assertRaises(ValueError):purchasing_power(snapshot(),1000,start,end)
        data=snapshot();data['indices'].pop(1)
        with self.assertRaises(ValueError):purchasing_power(data,1000,'2024-01','2024-03')
    def test_invalid_amounts(self):
        for amount in (0,-1,float('nan'),float('inf')):
            with self.assertRaises(ValueError):purchasing_power(snapshot(),amount,'2024-01','2024-03')
    def test_wrong_country_and_annual_rate_series_are_rejected(self):
        for key,value in [('geo','US'),('unit','RCH_A')]:
            raw=payload();raw['dimension'][key]['category']['index']={value:0}
            with self.assertRaises(ValueError):parse_indices(raw,'2024-04-01')
    def test_missing_invalid_or_flagged_interior_month_is_rejected(self):
        for value in (None,0,-1,float('nan'),True):
            with self.assertRaises(ValueError):parse_indices(payload((100,value,121)),'2024-04-01')
        raw=payload();raw['status']={'1':'p'}
        with self.assertRaises(ValueError):parse_indices(raw,'2024-04-01')
    def test_trailing_provisional_and_current_month_are_not_used(self):
        raw=payload();raw['status']={'2':'p'}
        self.assertEqual(parse_indices(raw,'2024-04-01')[-1]['month'],'2024-02')
        current=payload();current['updated']='2024-03-18T10:00:00+0100'
        self.assertEqual(parse_indices(current,'2024-03-20')[-1]['month'],'2024-02')
    def test_archive_must_be_fresh_and_match_its_source(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/SNAPSHOT;path.parent.mkdir(parents=True)
            data=snapshot();path.write_text(json.dumps(data))
            self.assertEqual(load_snapshot(folder,today=date(2024,4,3))['indices'],data['indices'])
            with self.assertRaises(ValueError):load_snapshot(folder,today=date(2024,6,1))
            data['indices'][0]['index']=1;path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):load_snapshot(folder,today=date(2024,4,3))
    def test_failed_collection_preserves_the_previous_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/SNAPSHOT;path.parent.mkdir(parents=True);path.write_bytes(b'previous verified data')
            with self.assertRaises(requests.RequestException):
                collect(folder,fetcher=Mock(side_effect=requests.Timeout('provider unavailable')))
            self.assertEqual(path.read_bytes(),b'previous verified data')

    def test_future_publication_is_rejected(self):
        raw=payload();raw['updated']='2024-04-03T10:00:00+0100'
        with self.assertRaises(ValueError):parse_indices(raw,'2024-04-01')

    def test_retained_source_can_follow_new_model_without_renewing_source_dates(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/SNAPSHOT;target.parent.mkdir(parents=True)
            original=snapshot();target.write_text(json.dumps(original))
            period={'start':'2024-02','end':'2024-03'}
            with patch('src.data_collection.purchasing_power.reference_period',return_value=period):
                updated=refresh_reference(folder,today=date(2024,4,3))
            self.assertEqual(updated['reference_backtest'],period)
            for key in original:self.assertEqual(updated[key],original[key])
            self.assertEqual(json.loads(target.read_text()),updated)

if __name__=='__main__':unittest.main()
