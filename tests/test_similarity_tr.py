import json
from pathlib import Path
import tempfile
import unittest
from src.portfolio.etf_similarity import advise
from src.brokers.trade_republic_bridge import review
ROOT=Path(__file__).resolve().parents[1]
A='IE00B4L5Y983|XETRA|EUNL|EUR';B='IE00B5BMR087|XETRA|SXR8|EUR'
class SimilarityTests(unittest.TestCase):
 def test_shared_security_warning_user_choice_preserved_and_reproducible(self):
  with tempfile.TemporaryDirectory() as d:
   for ident in (A,B):
    s={'schema_version':1,'fund_isin':ident.split('|')[0],'holdings_date':'2026-12-01','available_on':'2026-12-02T00:00:00Z','source':'https://example.test/fixture','positions':[{'security_id':'S','weight':1}]}
    Path(d,ident.split('|')[0]+'.json').write_text(json.dumps(s))
   portfolio=[{'asset_id':A,'weight':.5},{'asset_id':B,'weight':.5}]
   r=advise(portfolio,ROOT/'config/investment_catalog.json',d,as_of='2026-12-10T00:00:00Z')
   self.assertEqual(len(r['alerts']),1);self.assertEqual(r['alerts'][0]['overlap_lower_bound'],1)
   self.assertFalse(r['allocation_changed']);self.assertTrue(r['user_override_allowed']);self.assertEqual(portfolio[0]['weight'],.5)
   self.assertEqual(r,advise(portfolio,ROOT/'config/investment_catalog.json',d,as_of='2026-12-10T00:00:00Z'))
 def test_missing_is_unknown_not_recommendation_to_diversify(self):
  with tempfile.TemporaryDirectory() as d:
   r=advise([{'asset_id':A,'weight':.5},{'asset_id':B,'weight':.5}],ROOT/'config/investment_catalog.json',d,as_of='2026-12-10T00:00:00Z')
   self.assertEqual(r['alerts'],[]);self.assertEqual(r['pair_checks'][0]['status'],'insufficient_evidence');self.assertEqual(len(r['unassessed_assets']),2)
 def test_bad_threshold_rejected(self):
  for v in (0,-1,float('nan'),1.1):
   with self.assertRaises(ValueError):advise([],ROOT/'config/investment_catalog.json','missing',as_of='2026-12-10T00:00:00Z',threshold=v)

class TradeRepublicTests(unittest.TestCase):
 def review(self,orders,mode='manual',stamp='2026-12-10T00:00:00Z'):
  return review({'status':'ok','allocation':{'orders':orders}},as_of=stamp,catalog_path=ROOT/'config/investment_catalog.json',terms_path=ROOT/'config/broker_terms.json',execution_sources=ROOT/'config/broker_execution_sources.json',order_mode=mode)
 def order(self,side='BUY',ident=A):return {'asset_id':ident,'side':side,'execution_value':1000}
 def test_manual_buys_and_sales_one_euro_no_execution_claim(self):
  r=self.review([self.order(),self.order('SELL')]);self.assertEqual(r['known_fee_subtotal'],'2');self.assertFalse(r['subtotal_is_all_in_cost']);self.assertTrue(r['no_orders_submitted']);self.assertTrue(all(not x['execution_ready'] for x in r['orders']))
 def test_pac_zero_conditional_eligibility_sales_not_free(self):
  r=self.review([self.order(),self.order('SELL')],'pac');self.assertEqual(r['known_fee_subtotal'],'1');self.assertTrue(r['orders'][0]['fee_conditional_on_pac_eligibility']);self.assertFalse(r['orders'][1]['fee_conditional_on_pac_eligibility'])
 def test_etc_and_historical_terms_not_invented(self):
  r=self.review([self.order(ident='JE00B1VS3770|MILAN|PHAU|EUR')]);self.assertFalse(r['tariff_coverage_complete']);self.assertIsNone(r['orders'][0]['documented_fee'])
  self.assertFalse(self.review([self.order()],stamp='2023-01-01T00:00:00Z')['tariff_coverage_complete'])
 def test_hold_and_absent_orders_distinguished(self):
  self.assertEqual(self.review([])['status'],'hold_no_orders')
  r=review({'status':'ok','allocation':{}},as_of='2026-12-10T00:00:00Z',catalog_path=ROOT/'config/investment_catalog.json',terms_path=ROOT/'config/broker_terms.json',execution_sources=ROOT/'config/broker_execution_sources.json');self.assertEqual(r['status'],'requires_explicit_model_orders')

class FractionalTests(unittest.TestCase):
 def test_fractional_eligibility_and_market_kind_required(self):
  from src.brokers.trade_republic_bridge import check_fractional_rules
  request={'orders':[{'asset_id':A,'quantity':'.5','order_kind':'market'}],'capabilities':{A:{'fractional_eligible':True,'actual_venue':'LS Exchange','order_preview_source':'test fixture'}}}
  self.assertTrue(check_fractional_rules(request))
  request['orders'][0]['order_kind']='limit'
  with self.assertRaises(ValueError):check_fractional_rules(request)
  request['orders'][0]['order_kind']='market';request['capabilities'][A]['fractional_eligible']=False
  with self.assertRaises(ValueError):check_fractional_rules(request)

if __name__=='__main__':unittest.main()
