import copy
from datetime import date
from itertools import product
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from scipy.optimize import minimize
from src.portfolio.continuous_cost_allocation import execute_target
from src.portfolio.scalable_cost_allocation import allocate,execute,patterns_for_target
from src.portfolio.personalized_allocation import load_profile,risk_constraints

ROOT=Path(__file__).resolve().parents[1]

class ScalableAllocatorTests(unittest.TestCase):
    def test_linear_sign_search_matches_exhaustive_execution(self):
        rng=np.random.default_rng(42)
        for n in (1,2,4,6):
            patterns=np.asarray(list(product((-1,0,1),repeat=n)),dtype=float)
            for k in range(12):
                equity=1000.;held=rng.dirichlet(np.ones(n))*equity
                if k%3==0: held*=.7
                target=rng.dirichlet(np.ones(n))
                if k%4==0: target=held/held.sum()
                if k%5==0: target=np.eye(n)[0]
                fee=float(k%4);spread=float(k*2)
                reference=list(execute_target(equity,held,target,fee,spread/20000,patterns))
                result=execute(equity,held,target,fee,spread)
                if not reference: self.assertIsNone(result)
                else:
                    best=max(reference,key=lambda c:c['post_equity'])
                    self.assertIsNotNone(result)
                    self.assertAlmostEqual(result['post_equity'],best['post_equity'],places=8)
                    self.assertAlmostEqual(result['cost'],best['cost'],places=8)

    def test_twenty_asset_allocation_has_no_exponential_grid_and_is_self_financing(self):
        n=20
        result=allocate(10000,np.zeros(n),np.repeat(.05,n),np.eye(n)*.04,gamma=10,
                        upper=np.repeat(.65,n),fee=1,spread_bps=10)
        self.assertAlmostEqual(result['weights'].sum(),1)
        self.assertAlmostEqual(result['post_equity']+result['cost'],10000,places=7)
        self.assertEqual(result['cash'],0)
        self.assertLessEqual(max(result['weights']),.65+1e-8)
        self.assertFalse(result['search']['continuous_optimality_guaranteed'])
        patterns=patterns_for_target(10000,np.repeat(500.,n),np.repeat(1/n,n))
        self.assertLess(len(patterns),6*n+3)

    def test_zero_cost_solution_matches_analytic_two_asset_optimum(self):
        result=allocate(1000,np.zeros(2),[.08,.04],np.diag([.04,.04]),gamma=5,
                        upper=[1,1],fee=0,spread_bps=0,horizon=1)
        np.testing.assert_allclose(result['weights'],[.6,.4],atol=2e-6)
        self.assertAlmostEqual(result['utility_before'],0)

    def test_cost_dominance_produces_hold(self):
        result=allocate(1000,np.array([500.,500.]),[.06,.059],np.eye(2)*.04,gamma=10,
            upper=[.65,.65],fee=100,spread_bps=100,horizon=1/12)
        self.assertEqual(result['decision'],'HOLD')
        self.assertEqual(result['orders'],[])
        self.assertEqual(result['cost'],0)
        self.assertAlmostEqual(result['utility_gain'],0)

    def test_sell_buy_and_path_cash_nonnegative(self):
        held=np.array([900.,100.])
        result=allocate(1000,held,[.01,.12],np.eye(2)*.04,gamma=3,upper=[.65,.65],fee=1,spread_bps=10)
        self.assertEqual({o['side'] for o in result['orders']},{'BUY','SELL'})
        self.assertEqual(result['orders'][0]['side'],'SELL')
        cash=0.
        for o in result['orders']:
            if o['side']=='SELL': self.assertLessEqual(o['midpoint_value'],held[o['asset_index']]+1e-8)
            cash+=o['cash_flow'];self.assertGreaterEqual(cash,-1e-8)
        self.assertAlmostEqual(cash,0,places=7)

    def test_profile_budget_is_enforced_and_stocks_only_prudent_is_infeasible(self):
        profile=load_profile(ROOT/'config/risk_profiles.json','prudente')
        assets=[{'exposure':'us_equity','product_type':'ETF'},
                {'exposure':'gold','product_type':'ETC'},
                {'exposure':'eurozone_government_bonds','product_type':'ETF'}]
        upper,A,b=risk_constraints(assets,profile,.65)
        result=allocate(1000,np.zeros(3),[.2,.1,.02],np.diag([.04,.05,.01]),gamma=30,
                        upper=upper,group_matrix=A,group_caps=b,fee=1,spread_bps=10)
        self.assertTrue(np.all(A@result['weights']<=b+1e-8))
        self.assertLessEqual(result['weights'][1],.1+1e-8)
        upper,A,b=risk_constraints(assets[:1],profile,.65)
        with self.assertRaisesRegex(ValueError,'cannot satisfy'):
            allocate(1000,[0],[.2],[[.04]],gamma=30,upper=upper,group_matrix=A,group_caps=b,fee=1,spread_bps=10)

    def test_insufficient_capital_invalid_values_and_no_short(self):
        for equity,fee in [(1,10),(0,1),(-1,1)]:
            with self.assertRaises(ValueError):
                allocate(equity,np.zeros(2),[.1,.05],np.eye(2),gamma=10,upper=[.65,.65],fee=fee,spread_bps=10)
        with self.assertRaises(ValueError):
            allocate(1000,[-1,0],[.1,.05],np.eye(2),gamma=10,upper=[.65,.65],fee=1,spread_bps=10)

    def test_inflation_enters_real_utility_without_double_expense_deduction(self):
        result=allocate(1000,np.zeros(1),[.05],[[0]],gamma=10,upper=[1],fee=0,spread_bps=0,horizon=1,inflation=.02)
        self.assertAlmostEqual(result['horizon_expected_return_after_costs'],1.05/1.02-1)
        self.assertAlmostEqual(result['utility_before'],1/1.02-1)

    def test_higher_gamma_reduces_estimated_risk_for_identical_universe(self):
        cov=np.diag([.09,.01])
        low=allocate(1000,np.zeros(2),[.12,.03],cov,gamma=3,upper=[1,1],fee=0,spread_bps=0)
        high=allocate(1000,np.zeros(2),[.12,.03],cov,gamma=30,upper=[1,1],fee=0,spread_bps=0)
        self.assertLess(high['weights']@cov@high['weights'],low['weights']@cov@low['weights'])

    def test_deterministic_repeat(self):
        kwargs=dict(gamma=10,upper=np.repeat(.65,5),fee=1,spread_bps=10)
        first=allocate(1000,np.zeros(5),np.arange(5)*.02,np.eye(5)*.03,**kwargs)
        second=allocate(1000,np.zeros(5),np.arange(5)*.02,np.eye(5)*.03,**kwargs)
        np.testing.assert_array_equal(first['weights'],second['weights'])
        self.assertEqual(first['orders'],second['orders'])
        self.assertEqual(first['search'],second['search'])

if __name__=='__main__':unittest.main()

class PersonalizedPipelineTests(unittest.TestCase):
    def setUp(self):
        from src.data_collection.etf_universe_pipeline import load_catalog
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        wanted={'IE00B5BMR087','IE00B53SZB19','JE00B1VS3770','LU0290355717'}
        catalog=load_catalog(ROOT/'config/investment_catalog.json')
        catalog['assets']=[dict(a,enabled=True) for a in catalog['assets'] if a['isin'] in wanted]  # synthetic fixture, not a live admissibility claim
        self.catalog=self.root/'catalog.json';self.catalog.write_text(json.dumps(catalog))
        self.raw={};rng=np.random.default_rng(2026)
        for a in catalog['assets']:
            day=date(2020,1,1);rows=[];price=100.
            from datetime import timedelta
            while day<date(2026,11,5):
                if day.weekday()<5:
                    price*=1+.0002+rng.normal(0,.004)
                    rows.append({'date':str(day),'close':price,'dividend':0,'split_ratio':0})
                day+=timedelta(days=1)
            path=self.root/f"{a['provider_symbol']}_2020-01-01_2026-11-05.json"
            path.write_text(json.dumps({'symbol':a['provider_symbol'],'start':'2020-01-01','end':'2026-11-05',
                'retrieved_on':'2026-11-05','provider':'synthetic unit-test fixture','bars':rows}))
            self.raw[a['isin']]=path
        self.vintages=self.root/'macro.csv';self.vintages.write_text('fixture')
        self.manifest=self.root/'manifest.json';self.manifest.write_text('fixture')

    def tearDown(self): self.tmp.cleanup()

    def invoke(self,**changes):
        from src.portfolio.personalized_allocation import propose
        def calibration(panel,cutoff,**kwargs):
            from src.portfolio.real_data_walk_forward import shift
            from datetime import timedelta
            month=date(2020,2,1);signals=[]
            while month<cutoff:
                signals.append({'decision_month':str(month)[:7],'observation_month':str(shift(month,-1))[:7],
                   'latest_input_available_on':str(month-timedelta(days=1)),'probabilities':[1.]})
                month=shift(month,1)
            return {'status':'ok','decision_month':str(cutoff)[:7],'information_before':str(cutoff),
              'historical_signals':signals,'regime_probabilities':[1.],'regime_scope':'unit-test','selected_model':'test'}
        kwargs=dict(catalog_path=self.catalog,profiles_path=ROOT/'config/risk_profiles.json',profile_name='bilanciato',
            as_of=date(2026,11,5),cache=self.root,cache_start=date(2020,1,1),cache_end=date(2026,11,5),
            vintages=self.vintages,feature_manifest=self.manifest,
            exposures=['USA','oro','bond eurozona'],choices={'oro':'JE00B1VS3770'},capital=10000,fee=1,spread_bps=10)
        kwargs.update(changes)
        with patch('src.portfolio.personalized_allocation.read_feature_manifest',return_value=('growth',)),\
             patch('src.portfolio.personalized_allocation.read_vintages',return_value=[]),\
             patch('src.portfolio.personalized_allocation.VintagePanel',return_value=object()),\
             patch('src.portfolio.personalized_allocation.calibrate',side_effect=calibration):
            return propose(**kwargs)

    def test_end_to_end_override_profile_and_before_cutoff_estimates(self):
        report=self.invoke(choices={'USA':'IE00B53SZB19','oro':'JE00B1VS3770'})
        self.assertEqual(report['status'],'ok')
        usa=next(r for r in report['selection']['preferences'] if r['exposure']=='us_equity')
        self.assertIn('IE00B53SZB19',usa['selected_asset'])
        self.assertEqual(usa['selection_origin'],'user_override')
        self.assertTrue(report['selection']['ready_for_estimation'])
        self.assertEqual(report['cash_after'],0)
        self.assertLess(report['quote_date'],'2026-11-05')
        self.assertTrue(all(p['latest_return_available_on']<'2026-11-01' for p in report['model']['moments']['paired_months']))
        self.assertLessEqual(report['risk_exposure_after']['equity'],.75+1e-8)

    def test_future_changes_do_not_change_portfolio_or_recommendation(self):
        before=self.invoke()
        for path in self.raw.values():
            payload=json.loads(path.read_text())
            payload['bars'].append({'date':'2026-12-01','close':1e9,'dividend':100,'split_ratio':10})
            path.write_text(json.dumps(payload))
        after=self.invoke()
        self.assertEqual(before['portfolio'],after['portfolio'])
        self.assertEqual(before['recommendations'],after['recommendations'])
        self.assertEqual(before['allocation'],after['allocation'])

    def test_ineligible_explicit_choice_is_not_replaced(self):
        path=self.raw['IE00B53SZB19'];payload=json.loads(path.read_text())
        payload['bars'][20]['dividend']=1;path.write_text(json.dumps(payload))
        result=self.invoke(choices={'USA':'IE00B53SZB19'})
        self.assertEqual(result['status'],'blocked')
        self.assertIn('no automatic replacement',result['reason'])

    def test_incompatible_profile_does_not_add_bonds_silently(self):
        result=self.invoke(profile_name='prudente',exposures=['USA'],choices={})
        self.assertEqual(result['status'],'blocked')
        self.assertEqual(result['requested_exposures'],['us_equity'])

    def test_missing_macro_blocks_and_invalid_cost_rejected(self):
        with self.assertRaises(ValueError): self.invoke(fee=-1)
        with patch('src.portfolio.personalized_allocation.estimate',return_value={'status':'unavailable','reason':'not enough data'}):
            result=self.invoke()
        self.assertEqual(result['status'],'blocked')

    def test_malformed_holdings_are_rejected(self):
        with self.assertRaises(ValueError):
            self.invoke(holdings={'currency':'EUR','cash':100,'positions':[]})

    def test_same_input_reproduces_full_json(self):
        first=self.invoke();second=self.invoke()
        self.assertEqual(json.dumps(first,sort_keys=True),json.dumps(second,sort_keys=True))

    def test_exact_universe_allows_two_funds_in_same_category_and_no_extra_funds(self):
        selected=['IE00B5BMR087','IE00B53SZB19','LU0290355717']
        result=self.invoke(asset_ids=selected,exposures=None,choices={})
        self.assertEqual(result['status'],'ok')
        self.assertEqual([a[:12] for a in result['selection']['selected_assets']],selected)
        self.assertEqual({a['asset_id'][:12] for a in result['portfolio']},set(selected))
        self.assertEqual({a[:12] for a in result['source']['candidate_assets']},set(selected))
        self.assertEqual(len([a for a in result['portfolio'] if a['exposure']=='us_equity']),2)
        self.assertEqual(result,self.invoke(asset_ids=selected,exposures=None,choices={}))

    def test_exact_failed_fund_never_replaced_even_with_eligible_same_category(self):
        path=self.raw['IE00B53SZB19'];payload=json.loads(path.read_text());payload['bars'][20]['dividend']=1
        path.write_text(json.dumps(payload))
        result=self.invoke(asset_ids=['IE00B5BMR087','IE00B53SZB19','LU0290355717'],exposures=None,choices={})
        self.assertEqual(result['status'],'blocked');self.assertIn('no automatic replacement',result['reason'])

    def test_exact_empty_duplicate_unknown_and_mixed_selection_rejected(self):
        for selected in ([],['IE00B5BMR087']*2,['UNKNOWN']):
            with self.assertRaises(ValueError):self.invoke(asset_ids=selected,exposures=None,choices={})
        with self.assertRaises(ValueError):self.invoke(asset_ids=['IE00B5BMR087'])
