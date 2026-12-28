"""Independent analytic budget checks for actual BUY/SELL fee curves."""
import unittest
import numpy as np
from src.portfolio.priced_execution import Costs,execute_priced
from src.portfolio.scalable_cost_allocation import execute,allocate


def model(n,buy=None,sell=None):
 buy=buy or [{'percentage_rate':'.19','minimum_fee':'2.95','maximum_fee':'19'}]
 sell=sell or buy
 return {'schema_version':1,'assets':[{'asset_id':str(i),'BUY':{'components':buy},'SELL':{'components':sell}} for i in range(n)]}

class PricedExecutionTests(unittest.TestCase):
 def test_initial_purchase_analytic_min_percentage_max(self):
  for capital,expected in [(100,97.05),(2000,2000/1.0019),(20000,19981)]:
   result=execute(capital,[0],[1],0,0,model(1))
   self.assertAlmostEqual(result['post_equity'],expected,places=7)
   self.assertAlmostEqual(capital-result['post_equity'],result['commission'],places=9)
 def test_single_fixed_broker_tariff_accepts_sequence_target(self):
  result=execute(1000,[0.],[1.],0,0,model(1,[{'fixed_fee':'1'}]))
  self.assertAlmostEqual(result['post_equity'],999);self.assertEqual(result['commission'],1)
 def test_fixed_model_matches_existing_exact_accounting(self):
  rng=np.random.default_rng(42)
  for _ in range(50):
   capital=10000.;held=capital*rng.dirichlet(np.ones(4));target=rng.dirichlet(np.ones(4))
   fixed=model(4,[{'fixed_fee':'1'}]);a=execute(capital,held,target,1,10)
   b=execute_priced(capital,held,target,10,fixed)
   self.assertIsNotNone(b);np.testing.assert_allclose(a['values'],b['values'],rtol=0,atol=1e-8)
   self.assertAlmostEqual(a['cost'],b['cost'],places=8)
 def test_zero_buy_paid_sell_and_cash_path(self):
  m=model(2,[{'fixed_fee':'0'}],[{'percentage_rate':'.19','minimum_fee':'2.95','maximum_fee':'19'}])
  result=execute(10000,[10000,0],[.5,.5],0,10,m)
  self.assertEqual([o['side'] for o in result['orders']],['SELL','BUY'])
  self.assertEqual(result['orders'][1]['commission'],0)
  cash=0.
  for order in result['orders']:
   cash+=order['cash_flow'];self.assertGreaterEqual(cash,-1e-8)
  self.assertAlmostEqual(cash,0,places=8);self.assertLessEqual(result['orders'][0]['midpoint_value'],10000)
  self.assertAlmostEqual(result['post_equity']+result['cost'],10000,places=8)
 def test_high_costs_hold_insufficient_capital_missing_tariff(self):
  m=model(2,[{'fixed_fee':'300'}])
  result=allocate(1000,[500,500],[.05,.051],np.eye(2)*.01,gamma=10,upper=[.8,.8],fee=0,spread_bps=10,fee_model=m)
  self.assertEqual(result['decision'],'HOLD');self.assertEqual(result['cost'],0)
  self.assertIsNone(execute(1,[0,0],[.5,.5],0,10,model(2)))
  with self.assertRaises((KeyError,ValueError)):Costs({'schema_version':1,'assets':[{'asset_id':'0','BUY':{'components':[]}}]})
 def test_cap_40_percent_deterministic_with_variable_fees(self):
  args=dict(gamma=10,upper=[.4,.4,.4],fee=0,spread_bps=10,fee_model=model(3))
  a=allocate(10000,[0,0,0],[.1,.06,.02],np.eye(3)*.02,**args)
  b=allocate(10000,[0,0,0],[.1,.06,.02],np.eye(3)*.02,**args)
  np.testing.assert_array_equal(a['weights'],b['weights']);self.assertLessEqual(max(a['weights']),.40000001)
  self.assertAlmostEqual(sum(a['weights']),1);self.assertAlmostEqual(a['cost']+a['post_equity'],10000,places=7)
  with self.assertRaises(ValueError):allocate(10000,[0,0],[.1,.06],np.eye(2)*.02,gamma=10,upper=[.4,.4],fee=0,spread_bps=10,fee_model=model(2))

class HistoricalCostTests(unittest.TestCase):
 def test_walk_forward_uses_saved_buy_sell_curves_and_independent_ledger(self):
  from datetime import date
  from pathlib import Path
  from src.portfolio.profile_walk_forward import run_case
  from src.portfolio.personalized_allocation import load_profile
  from src.validation.model_stability import independent_ledger
  dates=[date(2024,m,1) for m in (1,2,3,4)]
  rec={'status':'ok','mu':[.15,.01],'cov':[[.04,0],[0,.01]],'latest_return_available_on':'2023-12-31'}
  import copy
  prepared={'ids':['0','1'],'assets':[{'exposure':'us_equity','product_type':'ETF'},{'exposure':'eurozone_government_bonds','product_type':'ETF'}],
   'prices':{d:np.array([100.,100.]) for d in dates},'boundaries':{d:d for d in dates},'start':dates[0],'end':dates[-2],
   'forecasts':{str(d)[:7]:{'rolling_markov':copy.deepcopy(rec)} for d in dates[:-1]}}
  prepared['forecasts']['2024-02']['rolling_markov']['mu']=[-.15,.15]
  profile=load_profile(Path(__file__).resolve().parents[1]/'config/risk_profiles.json','dinamico')
  m=model(2,[{'fixed_fee':'0'}],[{'percentage_rate':'.19','minimum_fee':'2.95','maximum_fee':'19'}])
  a=run_case(prepared,profile,strategy='rolling_markov',fee=0,fee_model=m)
  b=run_case(prepared,profile,strategy='rolling_markov',fee=0,fee_model=m)
  self.assertEqual(a,b);self.assertEqual(independent_ledger(a,prepared)['status'],'pass')
  orders=[o for d in a['decisions'] for o in d['orders']]
  self.assertTrue(any(o['side']=='SELL' for o in orders))
  for o in orders:
   expected=0 if o['side']=='BUY' else min(19,max(2.95,o['execution_value']*.0019))
   self.assertAlmostEqual(o['commission'],expected,places=9)
  self.assertAlmostEqual(a['commissions'],sum(o['commission'] for o in orders),places=9)
