import copy
import csv
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from src.api.transaction_history import build_history,export_csv
from src.data_collection.etf_universe_pipeline import digest

A='IE00B5BMR087|XETRA|SXR8|EUR'


class TransactionHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'prices.json'
        self.path.write_text(json.dumps({'symbol':'SXR8.DE','bars':[{'date':'2024-01-02','close':100},{'date':'2024-02-01','close':120}]}))
        sha=digest(self.path)
        self.raw={'status':'ok','selection':{'selected_assets':[A]},'source':{'price_sources':{A:{'cache':str(self.path),'cache_sha256':sha,'symbol':'SXR8.DE'}}}}
        buy={'asset_id':A,'side':'BUY','midpoint_value':250,'execution_value':250.25,'commission':1,'spread_cost':.25,'fx_cost':0,'cash_flow':-251.25}
        sell={'asset_id':A,'side':'SELL','midpoint_value':150,'execution_value':149.85,'commission':2,'spread_cost':.15,'fx_cost':.5,'cash_flow':147.35}
        self.report={'status':'ok','proposal_id':'a'*32,'binding_sha256':'test','strategy':{'assets':[A],'profile':{'name':'bilanciato'}},
            'first_execution':'2024-01-02','final_valuation':'2024-04-02','source':{'price_cache_sha256':{A:sha}},
            'result':{'capital':1000,'trading_cost':3.9,'commissions':3,'spread_cost':.4,'order_count':2,
                'decisions':[{'month':'2024-01','date':'2024-01-02','decision':'REBALANCE','cost':1.25,'orders':[buy]},
                             {'month':'2024-02','date':'2024-02-01','decision':'REBALANCE','cost':2.65,'orders':[sell]},
                             {'month':'2024-03','date':'2024-03-01','decision':'HOLD','cost':0,'orders':[]}]}}

    def test_fractional_buy_sell_volumes_and_costs_reconcile(self):
        h=build_history(self.report,self.raw)
        self.assertTrue(h['simulation']);self.assertEqual(h['rows'][0]['quantity_model_units'],2.5)
        self.assertEqual(h['rows'][1]['quantity_model_units'],1.25)
        self.assertAlmostEqual(h['totals']['volume_eur'],400.10)
        self.assertAlmostEqual(h['totals']['total_cost_eur'],3.9)
        self.assertEqual(h['months'][2]['decision'],'HOLD');self.assertEqual(h['months'][2]['orders'],0)
        self.assertIn('not actual',h['scope'])
        self.assertEqual(h,build_history(self.report,self.raw))

    def test_csv_retains_precision_and_signed_cash_flow(self):
        h=build_history(self.report,self.raw);rows=list(csv.DictReader(StringIO(export_csv(h['rows']))))
        self.assertEqual(len(rows),2);self.assertEqual(float(rows[0]['quantity_model_units']),2.5)
        self.assertLess(float(rows[0]['cash_flow_eur']),0);self.assertGreater(float(rows[1]['cash_flow_eur']),0)
        self.assertEqual(rows[1]['side'],'SELL')
        self.assertEqual(len(list(csv.DictReader(StringIO(export_csv([]))))),0)

    def test_modified_archives_and_missing_execution_prices_are_rejected(self):
        self.path.write_text('{}')
        with self.assertRaisesRegex(ValueError,'archive changed'):build_history(self.report,self.raw)
        sha=digest(self.path);self.raw['source']['price_sources'][A]['cache_sha256']=sha
        with self.assertRaisesRegex(ValueError,'archive changed'):build_history(self.report,self.raw)

    def test_mismatched_costs_cash_flow_and_order_count_are_rejected(self):
        for field in ('trading_cost','commissions','spread_cost','order_count'):
            r=copy.deepcopy(self.report);r['result'][field]+=1
            with self.assertRaises(ValueError):build_history(r,self.raw)
        r=copy.deepcopy(self.report);r['result']['decisions'][0]['orders'][0]['cash_flow']+=1
        with self.assertRaisesRegex(ValueError,'accounting mismatch'):build_history(r,self.raw)
        r=copy.deepcopy(self.report);r['strategy']['assets']=[]
        with self.assertRaisesRegex(ValueError,'universe'):build_history(r,self.raw)


if __name__=='__main__':unittest.main()
