"""Large catalogue choices remain explicit and respect existing risk budgets."""
import copy,json,tempfile,unittest
from pathlib import Path
import numpy as np
from src.data_collection.etf_universe_pipeline import load_catalog
from src.portfolio.personalized_allocation import risk_constraints,load_profile
from src.portfolio.scalable_cost_allocation import allocate
from src.portfolio.fund_descriptions import describe
from src.dashboard.presentation import filter_catalog
ROOT=Path(__file__).resolve().parents[1]

class BroadCatalogueTests(unittest.TestCase):
 def test_fifty_distinct_operational_isins_with_descriptions_and_currency_metadata(self):
  catalog=load_catalog(ROOT/'config/investment_catalog_frontend.json')
  active=[a for a in catalog['assets'] if a.get('enabled',True)]
  self.assertEqual(len(active),50);self.assertEqual(len({a['isin'] for a in active}),50)
  for a in active:
   self.assertEqual(a['trading_currency'],'EUR')
   self.assertIn(a['exposure'],catalog['exposures'])
   info=describe(a,ROOT)
   self.assertTrue(info['tracks']);self.assertTrue(info['summary']);self.assertTrue(info['main_risk'])
 def test_new_theme_group_cannot_bypass_prudent_risk_limits(self):
  topics=['nasdaq_equity','technology_equity','semiconductor_equity','clean_mobility_equity','infrastructure_equity','cybersecurity_equity','water_equity']
  assets=[{'exposure':e,'product_type':'ETF'} for e in [*topics,'eurozone_government_bonds','eur_investment_grade_corporate_bonds']]
  profile=load_profile(ROOT/'config/risk_profiles.json','prudente');upper,A,b=risk_constraints(assets,profile,.65)
  outcome=allocate(10000,np.zeros(len(assets)),[.9]*len(topics)+[.01,.01],np.eye(len(assets))*.01,gamma=profile['gamma'],upper=upper,group_matrix=A,group_caps=b,fee=0,spread_bps=0,horizon=1)
  self.assertLessEqual(sum(outcome['weights'][:len(topics)]),profile['max_themes']+1e-8)
  self.assertLessEqual(max(outcome['weights'][:len(topics)]),profile['max_single_theme']+1e-8)
  self.assertAlmostEqual(sum(outcome['weights']),1)
 def test_search_is_accent_insensitive_and_does_not_mutate_selection_or_data(self):
  data={'assets':[{'isin':'IE000I8KRLL9','ticker':'SEC0','name':'Semiconduttori globali','label':'Tecnologia'},
                  {'isin':'IE00BGL86Z12','ticker':'IEVD','name':'Mobilità elettrica','label':'Azioni'}]}
  original=copy.deepcopy(data)
  self.assertEqual(filter_catalog(data,'mobilita')['assets'][0]['ticker'],'IEVD')
  self.assertEqual(filter_catalog(data,'sec0')['assets'][0]['isin'],'IE000I8KRLL9')
  self.assertEqual(len(filter_catalog(data,'IE000I8KRLL9')['assets']),1)
  self.assertEqual(filter_catalog(data,'nessuno')['assets'],[])
  self.assertEqual(data,original);self.assertIs(filter_catalog(data,''),data)
 def test_currency_hedging_is_explicit_for_hedged_share_classes(self):
  assets=load_catalog(ROOT/'config/investment_catalog_frontend.json')['assets']
  for isin in ('IE00BYVQ9F29','IE00BDFK1573','IE00BKPT2S34'):
   a=next(x for x in assets if x['isin']==isin)
   self.assertEqual(a['fund_currency'],'EUR');self.assertIn('EUR Hedged',a['name'])
   self.assertIn('copertura valutaria',describe(a,ROOT)['currency_note'])

if __name__=='__main__':unittest.main()
