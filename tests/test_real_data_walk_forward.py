import copy
from datetime import date,timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from src.models.adaptive_regime_engine import VintagePanel,calibrate,demo_vintages,next_month
from src.models.regime_conditional_estimates import ReturnPanel
from src.portfolio.continuous_cost_allocation import allocate,weight_grid
from src.portfolio.real_data_walk_forward import aligned_returns,run_research,load_closes


class ContinuousCostTests(unittest.TestCase):
    def test_buy_sell_cash_and_cap_are_self_financing(self):
        decision=allocate(1000,[800,200],[.02,.15],np.diag([.02,.02]),gamma=10,cap=.65,
                          fee=1,spread_bps=10,targets=weight_grid(2,.65))
        self.assertEqual({o['side'] for o in decision['orders']},{'BUY','SELL'})
        self.assertAlmostEqual(sum(decision['values'])+decision['cost'],1000,places=7)
        self.assertLessEqual(max(decision['weights']),.65+1e-10)
        cash=0
        for order in decision['orders']:
            cash+=order['cash_flow']
            self.assertGreaterEqual(cash,-1e-7)
        self.assertAlmostEqual(cash,0,places=7)
        self.assertEqual(decision['commission'],2)
        self.assertFalse(decision['search']['continuous_optimality_guaranteed'])

    def test_costs_can_make_hold_best_and_insufficient_capital_is_explicit(self):
        args=dict(gamma=10,cap=.65,fee=50,spread_bps=10,targets=weight_grid(2,.65))
        decision=allocate(1000,[500,500],[.1,.10001],np.diag([.01,.01]),**args)
        self.assertEqual(decision['decision'],'HOLD')
        self.assertEqual(decision['cost'],0)
        with self.assertRaisesRegex(ValueError,'cannot finance'):
            allocate(.5,[0,0],[.1,.1],np.diag([.01,.01]),**args)

    def test_missing_model_holds_or_repairs_cap_without_inventing_estimates(self):
        args=dict(gamma=10,cap=.65,fee=1,spread_bps=10,targets=weight_grid(2,.65),stale=True)
        held=allocate(1000,[600,400],None,None,**args)
        self.assertEqual(held['reason'],'macro_unavailable_hold')
        repaired=allocate(1000,[900,100],None,None,**args)
        self.assertEqual(repaired['reason'],'macro_unavailable_constraint_repair')
        self.assertLessEqual(max(repaired['weights']),.65+1e-10)
        with self.assertRaisesRegex(ValueError,'initial'):
            allocate(1000,[0,0],None,None,**args)

    def test_no_cost_solution_matches_analytic_two_asset_optimum(self):
        decision=allocate(1000,[0,0],[.08,.04],np.diag([.04,.01]),gamma=2,cap=1,
                          fee=0,spread_bps=0,targets=weight_grid(2,1))
        # Analytic mean-variance solution is 60%/40% for these moments and gamma.
        np.testing.assert_allclose(decision['weights'],[.6,.4],atol=1e-10)

    def test_general_three_asset_budget_and_infeasible_cap(self):
        result=allocate(1000,[0,0,0],[.05,.06,.07],np.eye(3)*.02,gamma=2,cap=.4,
                        fee=1,spread_bps=10,targets=weight_grid(3,.4,.1))
        self.assertAlmostEqual(sum(result['values'])+result['cost'],1000,places=7)
        self.assertTrue(np.all(result['weights']<=.4+1e-10))
        with self.assertRaises(ValueError): weight_grid(2,.4)


class RealPriceWalkForwardTests(unittest.TestCase):
    @staticmethod
    def market():
        prices={}; boundaries={}; day=date(2011,1,1)
        for i in range(181):
            value=np.array([100*(1.006**i),100*(1.003**i)])
            prices[day]=value; boundaries[day]=day
            prices[day+timedelta(days=10)]=value*np.array([.99,1.002])
            day=next_month(day)
        return prices,boundaries

    def run_case(self,*,end=date(2025,11,1),prices=None):
        original,boundaries=self.market()
        prices=original if prices is None else prices
        assets=['A','B']
        return run_research(VintagePanel(demo_vintages(),('growth','inflation','stress')),
            ReturnPanel(aligned_returns(prices,boundaries,assets),assets),prices,boundaries,assets,
            start=date(2025,10,1),end=end,capital=1000,gamma=10,cap=.65,fee=1,spread_bps=10,step=.05)

    def test_returns_enter_sample_only_after_period_is_completed_and_available(self):
        report=self.run_case()
        for name,case in report['cases'].items():
            self.assertEqual(case['complete_months'],2)
            if not case['calibrations']: continue
            self.assertEqual([r['latest_training_return_month'] for r in case['calibrations']],['2025-08','2025-09'])
            for record in case['calibrations']:
                cutoff=record['signal_cutoff']
                self.assertTrue(all(row['latest_return_available_on']<cutoff for row in record['estimates']['paired_months']))
                self.assertTrue(all(row['latest_input_available_on']<cutoff for row in record['estimates']['paired_months']))
                if name.startswith('rolling'):
                    self.assertLessEqual(record['macro']['history_observations'],120)
                else:
                    self.assertGreater(record['macro']['history_observations'],120)
            for decision in case['decisions']:
                self.assertEqual(decision['cash'],0)
                self.assertAlmostEqual(sum(decision['weights_after'].values()),1)
                self.assertTrue(all(0<=value<=.65+1e-10 for value in decision['weights_after'].values()))

    def test_future_price_change_cannot_change_past_decisions(self):
        first=self.run_case()
        prices,_=self.market()
        prices[date(2025,11,11)]=prices[date(2025,11,11)]*np.array([1.8,.6])
        second=self.run_case(prices=prices)
        for name in first['cases']:
            self.assertEqual(first['cases'][name]['decisions'],second['cases'][name]['decisions'])
            self.assertNotEqual(first['cases'][name]['maximum_drawdown_daily'],second['cases'][name]['maximum_drawdown_daily'])

    def test_unavailable_month_is_not_removed_from_realized_performance(self):
        def unavailable(panel,cutoff,**kwargs):
            if cutoff==date(2025,11,1):
                return {'decision_month':'2025-11','information_before':'2025-11-01','status':'unavailable','reason':'stale'}
            return calibrate(panel,cutoff,**kwargs)
        with patch('src.portfolio.real_data_walk_forward.calibrate',side_effect=unavailable):
            report=self.run_case()
        for name,case in report['cases'].items():
            self.assertEqual(len(case['monthly']),2)
            self.assertEqual(len(case['decisions']),2)
            if case['calibrations']:
                self.assertEqual(case['unavailable_model_months'],['2025-11'])
                self.assertIn(case['decisions'][-1]['reason'],('macro_unavailable_hold','macro_unavailable_constraint_repair'))

    def test_same_input_gives_identical_report(self):
        self.assertEqual(self.run_case(),self.run_case())

    def test_three_years_have_36_decisions_and_three_annual_blocks(self):
        prices,boundaries=self.market(); assets=['A','B']
        result=run_research(VintagePanel(demo_vintages(),('growth','inflation','stress')),
            ReturnPanel(aligned_returns(prices,boundaries,assets),assets),prices,boundaries,assets,
            start=date(2023,1,1),end=date(2025,12,1),capital=1000,step=.1)
        for case in result['cases'].values():
            self.assertEqual(len(case['decisions']),36)
            self.assertEqual(len(case['monthly']),36)
            self.assertEqual(len(case['annual_periods']),3)
            self.assertTrue(all(row['complete_twelve_months'] for row in case['annual_periods']))
            self.assertEqual(case['daily'][-1]['date'],'2026-01-01')
            self.assertTrue(np.isfinite(case['total_net_return']))
        self.assertEqual(result['cases']['equal_weight_buy_and_hold']['order_count'],2)

    def test_partial_inception_month_is_explicit_but_later_missing_boundary_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            bars=[{'date':'2020-01-20','close':100},{'date':'2020-02-03','close':101},
                  {'date':'2020-03-02','close':102}]
            (root/'prices.json').write_text(json.dumps({'symbol':'A','bars':bars}))
            provenance=root/'source.json'
            provenance.write_text(json.dumps({'sources':[{'asset_id':'ISIN|EX|A|EUR','symbol':'A','cache':'prices.json'}]}))
            _,_,boundaries,source=load_closes(provenance,root)
            self.assertEqual(source['excluded_initial_partial_month'],'2020-01')
            self.assertEqual(min(boundaries),date(2020,2,1))
            bars[1]['date']='2020-02-20'
            (root/'prices.json').write_text(json.dumps({'symbol':'A','bars':bars}))
            with self.assertRaisesRegex(ValueError,'boundary'):
                load_closes(provenance,root)


if __name__=='__main__': unittest.main()
