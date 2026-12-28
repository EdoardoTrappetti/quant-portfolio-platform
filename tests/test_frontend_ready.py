import copy
from datetime import datetime,timezone,timedelta
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
from src.api.service import InvestmentService,ServiceError
from src.api.server import handler,openapi
from src.data_collection.fund_holdings_collector import position,parse_ishares
from src.portfolio.lookthrough import validate
ROOT=Path(__file__).resolve().parents[1]
A='IE00B5BMR087|XETRA|SXR8|EUR';B='LU0290355717|XETRA|XGLE|EUR'

class LocalizationTests(unittest.TestCase):
 def test_italian_cash_and_country_labels_preserve_originals(self):
  p=position(None,'CNH CASH',-.005,'Cina','Liquidità e/o derivati','Contanti')
  self.assertEqual(p['position_type'],'CASH');self.assertEqual(p['source_position_type'],'Contanti');self.assertEqual(p['country'],'CN');self.assertEqual(p['weight'],-.005)
  p=position('US0378331005','Apple',.05,'Stati Uniti','IT','Azionario')
  self.assertEqual(p['sector'],'Information Technology');self.assertEqual(p['position_type'],'EQUITY');self.assertEqual(p['source_sector'],'IT')
 def test_hedge_legs_and_published_mbs_signs_not_silently_removed(self):
  s={'schema_version':2,'fund_isin':A.split('|')[0],'holdings_date':'2026-12-01','available_on':'2026-12-02T00:00:00Z','source':'https://www.vanguard.co.uk/test',
     'positions':[{'weight':1.1,'position_type':'FIXED INCOME'},{'weight':-.1,'position_type':'FI.MBS'},{'weight':1.6,'position_type':'CT.FOREX'},{'weight':-1.6,'position_type':'CT.FOREX'}]}
  r=validate(s);self.assertEqual(len(r['positions']),4);self.assertAlmostEqual(sum(x['weight'] for x in r['positions']),1)
  s['positions'][1]['position_type']='EQUITY'
  with self.assertRaises(ValueError):validate(s)

class ServiceContractTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/'config').mkdir()
  for n in ('investment_catalog_frontend.json','investment_workflow_frontend.json','risk_profiles.json'):shutil.copyfile(ROOT/'config'/n,self.root/'config'/n)
  self.calls=[]
  def runner(**kw):
   self.calls.append(kw);folder=kw['output_root'];folder.mkdir(parents=True,exist_ok=True)
   raw={'status':'ok','as_of':'2026-12-10','profile':{'name':kw['profile'],'gamma':kw.get('gamma') or 10},
    'portfolio':[{'asset_id':A,'weight':.5,'value':500,'quantity_model_units':5},{'asset_id':B,'weight':.5,'value':500,'quantity_model_units':5}],
    'trade_republic_planning':{'known_fee_subtotal':'2'},'cash_after':0,'allocation':{'decision':'REBALANCE','cost':2},
    'annual_expected_return_before_trading':.05,'annual_volatility':.1,'scenario':{'fixed_fee_per_order':1,'full_bid_ask_spread_bps':10,'official_broker_tariff':False},
    'similarity_advice':{'alerts':[]},'overlap':{'dimensions':{}},'model':{'window':kw.get('window'),'dynamics':kw.get('dynamics')},'information_before':'2026-12-01','quote_date':'2026-12-09'}
   p=folder/'allocation.json';p.write_text(json.dumps(raw));return {'allocation':str(p)}
  self.service=InvestmentService(self.root,runner)
  assets=[]
  for ident in (A,B):
   a=self.service.assets[ident];assets.append({'asset_id':ident,'isin':a['isin'],'ticker':a['ticker'],'name':a['name'],'exposure':a['exposure'],'kid':{'annual_percent':'.2','source':'https://example.test/fixture.pdf','document_date':'2026-01-01'},'broker_public_listed':True})
  self.ready={'schema_version':1,'generated_at':datetime.now(timezone.utc).isoformat(),'status':'ready_for_planning','ready_for_frontend_planning':True,'assets':assets,'warnings':[],'input_sha256':{}}
  self.original_readiness=self.service.readiness;self.service.readiness=Mock(return_value=self.ready)
 def tearDown(self):self.tmp.cleanup()
 def test_valid_plan_roundtrip_and_risk_cap_toggle(self):
  r=self.service.plan({'mode':'new','capital':1000,'remove_etf_cap':True,'gamma':30,'horizon_years':5,'window':'expanding','dynamics':'independent'})
  self.assertEqual(self.calls[0]['max_weight'],1);self.assertEqual(self.calls[0]['gamma'],30);self.assertEqual(self.calls[0]['horizon_years'],5)
  self.assertEqual(r,self.service.allocation(r['id']));self.assertEqual(r['cash_after'],0);self.assertFalse(r['broker']['orders_submitted']);self.assertFalse(r['costs']['broker_all_in_cost_verified'])
  self.assertEqual(self.service.allocation(r['id'],advanced=True)['status'],'ok')
 def test_numeric_cap_and_invalid_caps(self):
  self.service.plan({'mode':'new','capital':1000,'max_weight':.4})
  self.assertEqual(self.calls[-1]['max_weight'],.4)
  for cap in (0,-1,1.1,float('nan'),True,'40'):
   with self.assertRaises(ServiceError):self.service.plan({'mode':'new','capital':1000,'max_weight':cap})
  with self.assertRaises(ServiceError):self.service.plan({'mode':'new','capital':1000,'max_weight':.4,'remove_etf_cap':True})
 def test_bad_capital_and_unknown_fields_never_reach_optimizer(self):
  for bad in (0,-1,float('nan'),float('inf'),True,'1000',None):
   with self.assertRaises(ServiceError):self.service.plan({'mode':'new','capital':bad})
  with self.assertRaises(ServiceError):self.service.plan({'mode':'new','capital':1000,'filepath':'/private/file'})
  self.assertEqual(self.calls,[])
 def test_recent_price_outage_is_reported_as_data_unavailable(self):
  def unavailable(**kw):
   folder=kw['output_root'];folder.mkdir(parents=True,exist_ok=True)
   p=folder/'allocation.json';p.write_text(json.dumps({'status':'blocked','reason':'provider details',
      'operational_checks':{'recent_quotes_status':'unavailable'}}))
   return {'allocation':str(p)}
  self.service.runner=unavailable
  with self.assertRaises(ServiceError) as e:self.service.plan({'mode':'new','capital':1000})
  self.assertEqual(e.exception.status,503);self.assertEqual(e.exception.code,'RECENT_QUOTES_UNAVAILABLE')
  self.assertNotIn('provider details',str(e.exception.payload()))
 def test_choices_and_account_errors(self):
  requests=[{'mode':'existing','capital':1000},
   {'mode':'existing','account':{'currency':'EUR','cash':100,'positions':{A:-1}}},
   {'mode':'new','capital':1000,'asset_ids':[]},
   {'mode':'new','capital':1000,'asset_ids':None},
   {'mode':'new','capital':1000,'exposures':None},
   {'mode':'new','capital':1000,'asset_ids':[A,A]},
   {'mode':'new','capital':1000,'asset_ids':['IE00BDVPNG13']},
   {'mode':'new','capital':1000,'asset_ids':[A],'exposures':['USA']}]
  for req in requests:
   with self.assertRaises(ServiceError):self.service.plan(req)
  self.assertEqual(self.calls,[])
 def test_exact_assets_reach_runner_without_one_per_exposure_restriction(self):
  self.service.assets[B]['exposure']='us_equity'
  self.service.plan({'mode':'new','capital':1000,'asset_ids':[A,B]})
  self.assertEqual(self.calls[0]['asset_ids'],[A,B]);self.assertIsNone(self.calls[0]['exposures']);self.assertEqual(self.calls[0]['choices'],{})
 def test_legacy_positions_retained_in_actionable_error(self):
  with self.assertRaises(ServiceError) as e:self.service.plan({'mode':'existing','account':{'currency':'EUR','cash':10,'positions':{'IE00BDBRDM35':3}}})
  self.assertEqual(e.exception.code,'LEGACY_HOLDINGS_REVIEW');self.assertEqual(e.exception.details[0]['quantity'],3);self.assertEqual(self.calls,[])
 def test_existing_positions_and_contribution_reach_runner(self):
  self.service.plan({'mode':'existing','account':{'currency':'EUR','cash':10,'positions':{A.split('|')[0]:3}},'contribution':100})
  kw=self.calls[0];self.assertEqual(kw['contribution'],100);self.assertIsNone(kw['capital']);self.assertEqual(json.loads(kw['holdings'].read_text())['positions'],{A:3})
 def test_identifiers_cannot_escape_storage(self):
  for value in ('../config','a'*33,'',A):
   with self.assertRaises(ServiceError) as e:self.service.allocation(value)
   self.assertEqual(e.exception.status,404)
 def test_expired_gate_and_changed_inputs_block(self):
  out=self.root/'data/processed/frontend_ready';out.mkdir(parents=True);r=copy.deepcopy(self.ready)
  r['generated_at']=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat();(out/'readiness.json').write_text(json.dumps(r))
  with self.assertRaises(ServiceError):self.original_readiness()
  r['generated_at']=datetime.now(timezone.utc).isoformat();r['input_sha256']={'config/investment_catalog_frontend.json':'tampered'};(out/'readiness.json').write_text(json.dumps(r))
  with self.assertRaises(ServiceError):self.original_readiness()
 def test_pdf_alone_does_not_certify_an_instrument(self):
  import base64
  from src.etf.etf_kid_parser import KIDCosts
  from decimal import Decimal
  with patch('src.etf.etf_kid_parser.parse_kid_pdf',return_value=KIDCosts('2026-01-01',Decimal('.2'),None)):
   r=self.service.inspect_kid({'isin':A.split('|')[0],'pdf_base64':base64.b64encode(b'%PDF-fixture').decode()})
  self.assertFalse(r['eligible_for_planning']);self.assertEqual(r['status'],'parsed_requires_official_verification')
 def test_catalogue_replacements_are_explicit_and_active(self):
  byisin={a['isin']:a for a in self.service.catalog['assets']}
  for old,new in (('IE00BDBRDM35','IE00BG47KH54'),('IE00BDVPNG13','IE00BYZK4552'),('IE00BF0H7608','IE00BYZK4776')):
   self.assertFalse(byisin[old]['enabled']);self.assertTrue(byisin[new]['enabled']);self.assertEqual(byisin[old]['replacement_isin'],new);self.assertTrue(byisin[new]['exposure_change_note'])

class HttpBoundaryTests(unittest.TestCase):
 def setUp(self):
  self.service=Mock();self.service.public_catalog.return_value={'schema_version':1,'assets':[]}
  self.http=ThreadingHTTPServer(('127.0.0.1',0),handler(self.service,{'http://localhost:5173'}));self.thread=threading.Thread(target=lambda:self.http.serve_forever(poll_interval=.01),daemon=True);self.thread.start();self.url=f'http://127.0.0.1:{self.http.server_port}'
 def tearDown(self):self.http.shutdown();self.http.server_close();self.thread.join()
 def test_health_schema_and_origin_boundary(self):
  with urlopen(self.url+'/health') as r:self.assertFalse(json.load(r)['broker_orders_enabled'])
  with urlopen(self.url+'/openapi.json') as r:self.assertIn('/v1/kids/inspect',json.load(r)['paths'])
  with self.assertRaises(HTTPError) as e:urlopen(Request(self.url+'/v1/catalog',headers={'Origin':'https://untrusted.test'}))
  self.assertEqual(e.exception.code,403);self.service.public_catalog.assert_not_called()
 def test_proposal_history_route_and_lock_release_after_error(self):
  ident='a'*32
  self.assertIn('/v1/allocations/{id}/performance',openapi()['paths'])
  self.service.proposal_performance.side_effect=ServiceError(409,'STRATEGY_HISTORY_UNAVAILABLE','missing')
  with self.assertRaises(HTTPError) as e:urlopen(self.url+'/v1/allocations/'+ident+'/performance')
  self.assertEqual(e.exception.code,409)
  self.service.proposal_performance.side_effect=None
  self.service.proposal_performance.return_value={'proposal_id':ident,'status':'ok'}
  with urlopen(self.url+'/v1/allocations/'+ident+'/performance') as r:self.assertEqual(json.load(r)['proposal_id'],ident)
  self.service.proposal_performance.assert_called_with(ident);self.service.performance.assert_not_called()
 def test_transaction_resource_is_bound_to_one_proposal(self):
  ident='a'*32;self.service.proposal_transactions.return_value={'proposal_id':ident,'simulation':True,'rows':[]}
  self.assertIn('/v1/allocations/{id}/transactions',openapi()['paths'])
  with urlopen(self.url+'/v1/allocations/'+ident+'/transactions') as r:self.assertEqual(json.load(r)['proposal_id'],ident)
  self.service.proposal_transactions.assert_called_once_with(ident)
 def test_invalid_json_and_nonfinite_never_reach_service(self):
  for body in (b'not-json',b'{"capital":NaN}',b'{"mode":"new","capital":100,"capital":100000}'):
   with self.assertRaises(HTTPError) as e:urlopen(Request(self.url+'/v1/allocations',data=body,headers={'Content-Type':'application/json'}))
   self.assertEqual(e.exception.code,422)
  self.service.plan.assert_not_called()
 def test_json_content_type_and_size_limits(self):
  with self.assertRaises(HTTPError) as e:urlopen(Request(self.url+'/v1/allocations',data=b'{}',headers={'Content-Type':'text/plain'}))
  self.assertEqual(e.exception.code,415)
  with self.assertRaises(HTTPError) as e:urlopen(Request(self.url+'/v1/allocations',data=b' '*65537,headers={'Content-Type':'application/json'}))
  self.assertEqual(e.exception.code,413)
if __name__=='__main__':unittest.main()
