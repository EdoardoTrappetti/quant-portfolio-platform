import copy
from datetime import date
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from src.brokers.planning_catalog import availability,fee_evidence,profile,review
from src.brokers.refresh_planning_sources import verifies,refresh
from src.data_collection.etf_universe_pipeline import load_catalog,asset_id
ROOT=Path(__file__).resolve().parents[1]

class BrokerPlanningTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/'config').mkdir()
  for name in ('broker_profiles.json','broker_terms_frontend.json','broker_universe.json','investment_catalog_frontend.json'):
   shutil.copyfile(ROOT/'config'/name,self.root/'config'/name)
  self.assets=load_catalog(self.root/'config/investment_catalog_frontend.json')['assets']
  self.a=next(a for a in self.assets if a['isin']=='IE00B5BMR087')
 def tearDown(self):self.tmp.cleanup()
 def test_official_fixed_buy_sell_fees_and_source_scope(self):
  for identifier,amount,venue in [('trade_republic','1','BROKER_DEFAULT'),('scalable_free_gettex','1.99','GETTEX'),('directa_semplice','5','MILAN')]:
   for side in ('BUY','SELL'):
    q=fee_evidence(identifier,as_of=date(2026,12,28),root=self.root,side=side)
    self.assertEqual(float(q['order_fee']),float(amount));self.assertEqual(q['venue'],venue);self.assertFalse(q['all_in_cost_verified'])
    self.assertIn('spread',q['excluded_costs'])
 def test_expired_unknown_and_unsupported_do_not_default_to_zero(self):
  for p,day,kind in [('directa_semplice',date(2027,3,1),'ETF'),('scalable_free_gettex',date(2026,12,28),'ETC'),('unknown',date(2026,12,28),'ETF')]:
   with self.assertRaises(ValueError):fee_evidence(p,as_of=day,root=self.root,product_type=kind)
 def test_directa_exact_isin_match_and_expiry_and_sc_unknown(self):
  q=availability(self.a,'directa_semplice',root=self.root,as_of=date(2026,12,28))
  self.assertEqual(q['status'],'public_listed');self.assertEqual(q['broker_ticker'],'CSSPX');self.assertFalse(q['execution_verified'])
  self.assertEqual(availability(self.a,'directa_semplice',root=self.root,as_of=date(2027,3,1))['status'],'needs_account_confirmation')
  self.assertEqual(availability(self.a,'scalable_free_gettex',root=self.root,as_of=date(2026,12,28))['status'],'needs_account_confirmation')
 def test_review_checks_optimizer_fee_and_does_not_double_count(self):
  raw={'capital_before':10000,'allocation':{'orders':[{'asset_id':asset_id(self.a),'side':'BUY','execution_value':9990,'commission':5}]}}
  r=review(raw,'directa_semplice',as_of=date(2026,12,28),root=self.root)
  self.assertEqual(float(r['known_fee_subtotal']),5);self.assertTrue(r['no_orders_submitted'])
  raw['allocation']['orders'][0]['commission']=1
  with self.assertRaises(ValueError):review(raw,'directa_semplice',as_of=date(2026,12,28),root=self.root)
  raw['capital_before']=500001
  with self.assertRaises(ValueError):review(raw,'directa_semplice',as_of=date(2026,12,28),root=self.root)
 def test_changed_fee_source_requires_review(self):
  self.assertTrue(verifies('sc_gettex_xetra_current',"Costi d'ordine - gettex e Xetra Per operazione 1,99 €"))
  self.assertFalse(verifies('sc_gettex_xetra_current',"Costi d'ordine - gettex e Xetra Per operazione 2,99 €"))
  path=self.root/'config/broker_terms_frontend.json';terms=json.loads(path.read_text())
  next(e for e in terms['entries'] if e['id']=='directa_simple_milan')['review_required']=True;path.write_text(json.dumps(terms))
  with self.assertRaises(ValueError):fee_evidence('directa_semplice',as_of=date(2026,12,28),root=self.root)
 def test_all_live_instruments_have_original_plain_language_cards(self):
  from src.portfolio.fund_descriptions import describe
  for a in self.assets:
   if a.get('enabled',True):
    card=describe(a,ROOT);self.assertTrue(card['tracks']);self.assertTrue(card['main_risk']);self.assertEqual(card['isin'],a['isin'])
    self.assertNotEqual(card['summary'],'Consulta il KID ufficiale per obiettivo e politica di investimento.')
