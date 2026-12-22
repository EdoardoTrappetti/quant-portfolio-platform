import copy
import json
from datetime import datetime,date,timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from src.portfolio.lookthrough import analyze,validate,import_csv
from src.portfolio import paper_portfolio as paper
from src.operations.investment_workflow import run
from src.portfolio.personalized_allocation import load_profile
ROOT=Path(__file__).resolve().parents[1]
A='IE00B5BMR087|XETRA|SXR8|EUR';B='LU0290355717|XETRA|XGLE|EUR'

def report(day='2024-01-01',status='ok'):
 return {'status':status,'as_of':day,'profile':load_profile(ROOT/'config/risk_profiles.json','bilanciato'),'max_weight':.65,
  'portfolio':[{'asset_id':A,'weight':.5,'exposure':'us_equity','product_type':'ETF','value':500},
               {'asset_id':B,'weight':.5,'exposure':'eurozone_government_bonds','product_type':'ETF','value':500}],
  'scenario':{'fixed_fee_per_order':1,'full_bid_ask_spread_bps':10},'allocation':{'decision':'REBALANCE','cost':2},'cash_after':0}

def snapshot(isin,positions,**changes):
 return {'schema_version':1,'fund_isin':isin,'holdings_date':'2024-01-01','available_on':'2024-01-02T00:00:00Z','source':'https://example.test/issuer','positions':positions,**changes}

def clock(module,stamp):
 mock=patch(module+'.datetime',wraps=datetime);obj=mock.start();obj.now.return_value=datetime.fromisoformat(stamp.replace('Z','+00:00'));return mock

class LookThroughTests(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
 def tearDown(self):self.tmp.cleanup()
 def write(self,name,s):p=self.root/name;p.write_text(json.dumps(s));return p
 def test_aggregate_overlapping_holdings_and_unknown_residual(self):
  self.write('a.json',snapshot(A.split('|')[0],[{'security_id':'US:ONE','issuer_id':'LEI:ONE','country':'US','sector':'IT','weight':.8}]))
  self.write('b.json',snapshot(B.split('|')[0],[{'security_id':'US:ONE','issuer_id':'LEI:ONE','country':'US','sector':'IT','weight':.5}]))
  r=analyze(report()['portfolio'],self.root,as_of='2024-01-03T00:00:00Z')
  self.assertAlmostEqual(r['dimensions']['country']['known_portfolio_weight'],.65);self.assertAlmostEqual(r['dimensions']['country']['unknown_portfolio_weight'],.35)
  self.assertAlmostEqual(r['pair_overlaps'][0]['known_security_overlap_lower_bound'],.5)
  self.assertTrue(r['dimensions']['country']['exposures'][0]['exceeds_warning_limit']);self.assertFalse(r['allocation_changed'])
 def test_no_data_is_not_zero_concentration(self):
  r=analyze(report()['portfolio'],self.root,as_of='2024-01-03T00:00:00Z')
  self.assertEqual(r['status'],'partial_coverage');self.assertEqual(r['dimensions']['issuer']['unknown_portfolio_weight'],1)
  self.assertEqual(r['dimensions']['issuer']['assessment'],'incomplete_cannot_clear_concentration')
 def test_future_and_stale_snapshots_not_used(self):
  self.write('a.json',snapshot(A.split('|')[0],[],available_on='2024-02-01T00:00:00Z'))
  r=analyze(report()['portfolio'],self.root,as_of='2024-01-03T00:00:00Z');self.assertEqual(r['funds'][0]['status'],'missing_or_not_yet_available')
  r=analyze(report()['portfolio'],self.root,as_of='2024-04-03T00:00:00Z');self.assertEqual(r['funds'][0]['status'],'stale')
 def test_missing_issuer_id_does_not_infer_company_from_name(self):
  self.write('a.json',snapshot(A.split('|')[0],[{'security_id':'S','name':'Example','country':'US','sector':'IT','weight':1}]))
  r=analyze(report()['portfolio'],self.root,as_of='2024-01-03T00:00:00Z')
  self.assertEqual(r['dimensions']['issuer']['known_portfolio_weight'],0);self.assertAlmostEqual(r['dimensions']['security']['known_portfolio_weight'],.5)
 def test_conflicting_same_date_snapshot_blocks_fund(self):
  self.write('a.json',snapshot(A.split('|')[0],[]));self.write('b.json',snapshot(A.split('|')[0],[{'weight':.5}]))
  self.assertEqual(analyze(report()['portfolio'],self.root,as_of='2024-01-03T00:00:00Z')['funds'][0]['status'],'conflicting_snapshots')
 def test_invalid_leverage_duplicate_dates_and_country(self):
  for rows in ([{'weight':-.1}],[{'weight':1.1}],[{'weight':.5,'security_id':'x'},{'weight':.5,'security_id':'x'}],[{'weight':1,'country':'USA'}]):
   with self.assertRaises(ValueError):validate(snapshot(A.split('|')[0],rows))
 def test_csv_identity_and_explicit_units(self):
  p=self.root/'holdings.csv';p.write_text('fund_isin,security_id,name,issuer_id,country,sector,weight\nIE00B5BMR087,US:ONE,Example,LEI:ONE,US,IT,25\n')
  r=import_csv(p,fund_isin=A.split('|')[0],holdings_date='2024-01-01',available_on='2024-01-02T00:00:00Z',source='https://example.test/file',weight_unit='percent');self.assertEqual(r['positions'][0]['weight'],.25)
  with self.assertRaises(ValueError):import_csv(p,fund_isin=B.split('|')[0],holdings_date='2024-01-01',available_on='2024-01-02T00:00:00Z',source='https://example.test/file',weight_unit='percent')

class PaperTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.db=Path(self.tmp.name)/'paper.sqlite';self.account={'currency':'EUR','cash':1000,'positions':{}}
 def tearDown(self):self.tmp.cleanup()
 def record(self,r=None,stamp='2024-01-01T12:00:00Z',key=None,policy=None):
  m=clock('src.portfolio.paper_portfolio',stamp)
  try:return paper.record(self.db,account_id='a',initial_account=self.account,report=r or report(),policy=policy or {'version':1},recorded_at=stamp,idempotency_key=key)
  finally:m.stop()
 def prices(self):
  return [{'asset_id':a,'date':f'2024-01-0{d}','available_on':f'2024-01-0{d+1}T00:00:00Z','close':100 if a==B else 100*(1.1**(d-2)),'currency':'EUR','source':'https://example.test/fixture','source_sha256':'test'} for d in (1,2,3,4) for a in (A,B)]
 def evaluate(self,obs=None):
  m=clock('src.portfolio.paper_portfolio','2024-01-06T12:00:00Z')
  try:return paper.evaluate(self.db,'a',obs if obs is not None else self.prices())
  finally:m.stop()
 def test_next_session_only_fees_accounting_and_deterministic(self):
  r=self.record();self.assertEqual(r['mode'],'prospective');a=self.evaluate();b=self.evaluate();self.assertEqual(a,b)
  model=a['strategies']['model'];self.assertEqual(a['first_session'],'2024-01-02');self.assertEqual(model['executions'][0]['date'],'2024-01-02');self.assertGreater(model['executions'][0]['cost'],2)
  self.assertEqual(model['cash'],0);self.assertEqual(a['strategies']['hold']['total_net_time_weighted_return'],0);self.assertFalse(a['minimum_12_months_observed'])
 def test_historical_replay_cannot_become_prospective(self):
  self.record(report('2023-01-01'));r=self.evaluate();self.assertEqual(r['status'],'awaiting_prospective_decisions');self.assertEqual(r['historical_replays_excluded'],1)
 def test_backdated_registration_not_prospective(self):
  r=paper.record(self.db,account_id='a',initial_account=self.account,report=report(),policy={},recorded_at='2024-01-01T12:00:00Z')
  self.assertEqual(r['mode'],'historical_replay')
 def test_no_future_prices_no_fabricated_returns(self):
  self.record();r=self.evaluate([]);self.assertEqual(r['status'],'awaiting_future_prices')
 def test_idempotency_and_append_only_storage(self):
  self.record(key='id');r=self.record(key='id');self.assertEqual(r['status'],'already_recorded')
  other=report();other['portfolio'][0]['weight']=.6;other['portfolio'][1]['weight']=.4
  with self.assertRaises(ValueError):self.record(other,key='id')
  with paper.database(self.db) as c:
   with self.assertRaises(sqlite3.IntegrityError):c.execute("UPDATE decisions SET mode='prospective'")
 def test_changes_in_policy_are_visible(self):
  self.record();self.record(report('2024-01-02'),stamp='2024-01-02T12:00:00Z',policy={'version':2})
  r=self.evaluate();self.assertFalse(r['unchanged_policy']);self.assertEqual(len(r['policy_versions']),2)
 def test_contributions_are_not_profit_and_hold_has_no_orders(self):
  self.record();r=report('2024-01-02');r['operational_contribution']=500;self.record(r,stamp='2024-01-02T12:00:00Z')
  result=self.evaluate();hold=result['strategies']['hold'];self.assertEqual(hold['cash'],1500);self.assertEqual(hold['total_net_time_weighted_return'],0);self.assertEqual(hold['executions'],[])
 def test_hold_decision_does_not_rebalance(self):
  self.record();r=report('2024-01-02');r['allocation']['decision']='HOLD';self.record(r,stamp='2024-01-02T12:00:00Z')
  self.assertEqual(len(self.evaluate()['strategies']['model']['executions']),1)
 def test_missing_duplicate_price_and_actions_rejected(self):
  self.record();obs=self.prices();obs.append(copy.deepcopy(obs[-1]))
  with self.assertRaises(ValueError):self.evaluate(obs)
  obs=self.prices();obs[-1]['dividend']=1
  with self.assertRaisesRegex(ValueError,'corporate'):self.evaluate(obs)
 def test_missing_initial_execution_window_rejected(self):
  self.record();obs=[{'asset_id':a,'date':'2024-01-20','available_on':'2024-01-21T00:00:00Z','close':100,'currency':'EUR','source':'fixture'} for a in (A,B)]
  m=clock('src.portfolio.paper_portfolio','2024-01-30T12:00:00Z')
  try:
   with self.assertRaisesRegex(ValueError,'initial execution'):paper.evaluate(self.db,'a',obs)
  finally:m.stop()
 def test_evaluation_engine_change_is_not_a_frozen_validation(self):
  self.record(policy={'code_sha256':{'fake.py':'old'}});r=self.evaluate()
  self.assertFalse(r['unchanged_policy']);self.assertEqual(list(r['evaluation_engine_matches_recorded_code'].values()),[False])
 def test_blocked_proposal_retained(self):
  self.record();self.record(report('2024-01-02','blocked'),stamp='2024-01-02T12:00:00Z')
  self.assertEqual(len(self.evaluate()['blocked_decisions_retained']),1)

class OperationalTests(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
 def tearDown(self):self.tmp.cleanup()
 def call(self,**changes):
  args=dict(config_path=ROOT/'config/investment_workflow.json',mode='new',as_of=date(2026,11,5),capital=1000,root=ROOT,output_root=self.root,proposer=lambda **kwargs:report('2026-11-05'))
  args.update(changes);return run(**args)
 def test_new_and_existing_modes_and_saved_coverage(self):
  a=self.call();self.assertEqual(a['status'],'ok');self.assertFalse(a['current']);self.assertEqual(a['overlap_status'],'partial_coverage')
  p=self.root/'account.json';p.write_text(json.dumps({'currency':'EUR','cash':100,'positions':{A:5}}))
  b=self.call(mode='existing',capital=None,holdings=p,contribution=100);self.assertEqual(b['status'],'ok')
 def test_mode_conflicts_and_future_dates(self):
  for kw in ({'mode':'existing'},{'holdings':Path('unknown')},{'as_of':date(2099,1,1)}):
   with self.assertRaises(ValueError):self.call(**kw)
 def test_historical_refresh_rejected(self):
  with self.assertRaises(ValueError):self.call(refresh=True)
 def test_blocked_model_saved_and_audited(self):
  r=self.call(proposer=lambda **kwargs:{'status':'blocked','as_of':'2026-11-05','reason':'Macro unavailable'},paper_account='replay',paper_database=self.root/'paper.sqlite')
  self.assertEqual(r['status'],'blocked');self.assertEqual(r['paper']['mode'],'historical_replay');self.assertTrue(Path(r['allocation']).exists())


class ProviderTailTests(unittest.TestCase):
 def test_only_unfinished_trailing_session_is_removed(self):
  from src.data_collection.operational_market_refresh import complete_tail,clean_payload
  rows=clean_payload([{'date':'2024-01-01','close':100},{'date':'2024-01-02','close':float('nan')}])
  usable,missing=complete_tail(rows);self.assertEqual(len(usable),1);self.assertEqual(missing[0]['date'],'2024-01-02');self.assertEqual(len(rows),2)
 def test_interior_missing_price_is_not_deleted(self):
  from src.data_collection.operational_market_refresh import complete_tail
  rows=[{'date':'2024-01-01','close':None},{'date':'2024-01-02','close':100}]
  usable,missing=complete_tail(rows);self.assertIsNone(usable[0]['close']);self.assertEqual(missing,[])
 def test_wrong_date_order_rejected(self):
  from src.data_collection.operational_market_refresh import complete_tail
  with self.assertRaises(ValueError):complete_tail([{'date':'2024-01-02','close':100},{'date':'2024-01-01','close':100}])


class MacroRefreshTests(unittest.TestCase):
 def test_optional_candidate_failure_does_not_replace_required_features(self):
  from src.operations.investment_workflow import macro_refresh_coverage
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);manifest=root/'manifest.json';manifest.write_text(json.dumps({'selection_policy':'frozen_before_evaluation','information_before':'2023-01-01','selected_features':['required']}))
   audit={'series':[{'feature':'required','status':'ok'},{'feature':'optional','status':'error'}]}
   (root/'macro_expansion_audit.json').write_text(json.dumps(audit))
   (root/'macro_candidates_vintages.csv').write_text('observation_month,feature,available_on,value\n2024-01,required,2024-02-02,1\n')
   self.assertEqual(macro_refresh_coverage(root,manifest,date(2024,3,1)),['optional'])
   audit['series'][0]['status']='error';(root/'macro_expansion_audit.json').write_text(json.dumps(audit))
   with self.assertRaises(ValueError):macro_refresh_coverage(root,manifest,date(2024,3,1))

class IssuerMarginalTests(unittest.TestCase):
 def test_marginals_do_not_invent_underlying_security_overlap(self):
  with tempfile.TemporaryDirectory() as d:
   s=snapshot(A.split('|')[0],[],aggregate_exposures={'sector':[{'id':'Information Technology','weight':.5}]})
   Path(d,'marginal.json').write_text(json.dumps(s));r=analyze(report()['portfolio'],d,as_of='2024-01-03T00:00:00Z')
   self.assertAlmostEqual(r['dimensions']['sector']['known_portfolio_weight'],.25);self.assertEqual(r['dimensions']['security']['known_portfolio_weight'],0)
 def test_parse_dated_issuer_sector_data(self):
  from src.data_collection.issuer_sector_collector import parse
  from html import escape
  data={'asOf':{'value':20240101},'type':{'value':['Information Technology','Cash and/or Derivatives']},'fund':{'value':[99.,1.]}}
  html=A.split('|')[0]+'<div componentprops="'+escape(json.dumps(data),quote=True)+'"></div>'
  r=parse(html,A.split('|')[0]);self.assertEqual(r['holdings_date'],'2024-01-01');self.assertEqual(r['sector'][0]['weight'],.99)
  with self.assertRaises(ValueError):parse(html,B.split('|')[0])

if __name__=='__main__':unittest.main()
