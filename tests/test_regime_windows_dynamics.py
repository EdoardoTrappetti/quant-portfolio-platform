import copy
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest

import numpy as np

from src.models.adaptive_regime_engine import (
    Candidate, Vintage, VintagePanel, calibrate, demo_vintages, fit_candidate,
    month_start, next_month, predict, window_history,
)
from src.models.regime_dynamics import apply_markov, transition_matrix
from src.models.regime_scoring import ShrunkGaussianClassifier
from src.models.regime_conditional_estimates import ReturnPanel, ReturnVintage, estimate
from src.models.regime_window_comparison import compare
from src.portfolio.performance_periods import annual_blocks
from src.portfolio.macro_portfolio_integration import select_estimate


class RegimeWindowTests(unittest.TestCase):
    features=('growth','inflation','stress')
    cutoff=date(2025,11,1)

    def test_calendar_window_expanding_and_sample_start(self):
        days=[]; day=date(2000,1,1)
        while day<self.cutoff:
            days.append(day); day=next_month(day)
        rolling=window_history(days,days[-1],120,'rolling')
        expanding=window_history(days,days[-1],120,'expanding')
        self.assertEqual(len(rolling),120)
        self.assertGreater(len(expanding),len(rolling))
        self.assertEqual(expanding[0],days[0])
        self.assertNotIn(days[-1],expanding)
        self.assertEqual(window_history(days,days[-1],120,'expanding',date(2020,1,1))[0],date(2020,1,1))
        gapped=[day for day in days if day.year!=2020]
        self.assertLess(len(window_history(gapped,days[-1],120,'rolling')),120)

    def test_actual_calibrations_expand_but_rolling_is_bounded(self):
        panel=VintagePanel(demo_vintages(),self.features)
        rolling=calibrate(panel,self.cutoff,window='rolling',spaces=('PCA',))
        expanding=calibrate(panel,self.cutoff,window='expanding',spaces=('PCA',))
        self.assertEqual(rolling['status'],'ok'); self.assertEqual(expanding['status'],'ok')
        self.assertLessEqual(rolling['history_observations'],120)
        self.assertGreater(expanding['history_observations'],rolling['history_observations'])
        self.assertLess(expanding['history_observation_start'],rolling['history_observation_start'])
        for result in (rolling,expanding):
            eligible=[row for row in result['candidate_results'] if row['status'] in ('eligible','selected')]
            best=sorted(eligible,key=lambda row:(-row['validation_score'],row['clusters'],row['space']!='RAW'))[0]
            self.assertEqual(result['selected_model'],best['model'])
            self.assertTrue(all(row['score_metric']=='macro_predictive_log_density' for row in eligible))

    def test_persistent_validation_is_admitted(self):
        rng=np.random.default_rng(14)
        rows=[]; day=date(2011,1,1)
        for i in range(178):
            value=(0 if i<100 else 8)+float(rng.normal(scale=.1))
            rows.append(Vintage(day,'X',next_month(day)+timedelta(days=2),value))
            day=next_month(day)
        panel=VintagePanel(rows,['X'])
        result=calibrate(panel,self.cutoff,candidates=(2,),spaces=('RAW',))
        self.assertEqual(result['status'],'ok')
        self.assertEqual(result['candidate_results'][0]['validation_regimes_observed'],1)
        legacy=calibrate(panel,self.cutoff,candidates=(2,),spaces=('RAW',),selection='silhouette')
        self.assertEqual(legacy['status'],'unavailable')

    def test_singleton_regime_is_finite_and_regularized(self):
        rng=np.random.default_rng(4)
        values=np.vstack([rng.normal(scale=.1,size=(48,2)),[[100,100]]])
        model=fit_candidate(values,Candidate('PCA',2),2)
        self.assertEqual(min(np.bincount(model[3])),1)
        self.assertEqual(type(model[2]).__name__,'ShrunkGaussianClassifier')
        posterior=predict(model,[[100,100],[0,0]])
        self.assertTrue(np.isfinite(posterior).all())
        np.testing.assert_allclose(posterior.sum(axis=1),1)
        self.assertLess(min(model[2].strengths_),.1)
        with self.assertRaisesRegex(ValueError,'fewer than three'):
            fit_candidate(values,Candidate('PCA',2),2,allow_rare=False)

    def test_future_revision_cannot_change_either_window_or_markov(self):
        rows=list(demo_vintages())
        future=Vintage(date(2023,1,1),'growth',self.cutoff,999)
        for window in ('rolling','expanding'):
            before=calibrate(VintagePanel(rows,self.features),self.cutoff,window=window,regime_dynamics='markov')
            after=calibrate(VintagePanel(rows+[future],self.features),self.cutoff,window=window,regime_dynamics='markov')
            self.assertEqual(before,after)
            self.assertEqual(before['markov']['allocation_uses'],'filtered_current_decision_probabilities')

    def test_stale_signal_stays_unavailable(self):
        panel=VintagePanel(demo_vintages(),self.features)
        result=calibrate(panel,date(2027,1,1))
        self.assertEqual(result['status'],'unavailable')
        self.assertIn('stale',result['reason'])

    def test_staleness_policy_also_applies_to_historical_markov_and_etf_signals(self):
        amended={}
        for row in demo_vintages():
            if row.feature=='inflation' and date(2024,8,1)<=row.month<=date(2025,1,1):
                row=Vintage(row.month,row.feature,max(row.available_on,date(2025,4,30)),row.value)
            amended[row.month,row.feature,row.available_on]=row
        result=calibrate(VintagePanel(amended.values(),self.features),self.cutoff,regime_dynamics='markov')
        self.assertEqual(result['status'],'ok')
        self.assertNotIn('2025-01',[row['decision_month'] for row in result['historical_signals']])
        for row in result['historical_signals']:
            decision=month_start(row['decision_month']); observation=month_start(row['observation_month'])
            self.assertLessEqual((decision.year-observation.year)*12+decision.month-observation.month,3)

    def test_backtest_receives_expanding_markov_and_emits_period_statistics(self):
        from src.portfolio.adaptive_walk_forward import demo
        with tempfile.TemporaryDirectory() as directory:
            result=demo(Path(directory),date(2025,10,1),date(2025,12,1),
                        window='expanding',regime_dynamics='markov',candidates=(1,))
        self.assertEqual(result['window'],'expanding')
        self.assertEqual(result['regime_dynamics'],'markov')
        for row in result['calibrations']:
            self.assertEqual(row['macro']['regime_probabilities'],[1.0])
            self.assertEqual(row['macro']['markov']['transition_matrix'],[[1.0]])
        for strategy in result['strategies'].values():
            self.assertEqual(strategy['annual_periods'][0]['months'],3)
            self.assertFalse(strategy['annual_periods'][0]['complete_twelve_months'])

    def test_one_regime_estimates_flow_through_portfolio_interface(self):
        calibration=calibrate(VintagePanel(demo_vintages(),self.features),self.cutoff,candidates=(1,))
        self.assertEqual(calibration['regime_probabilities'],[1.0])
        rows=[]
        for signal in calibration['historical_signals']:
            month=month_start(signal['decision_month'])
            rows.append(ReturnVintage(month,'ETF',next_month(month)+timedelta(days=1),.01))
        result=estimate(calibration,ReturnPanel(rows,['ETF']))
        self.assertEqual(result['status'],'ok')
        self.assertAlmostEqual(result['annual_expected_returns']['ETF'],.12)
        report={'currency':'EUR','returns_basis':'net_of_ongoing_costs','calibrations':[result]}
        _,ids,_,_=select_estimate(report,str(self.cutoff),'EUR')
        self.assertEqual(ids,['ETF'])

    def test_future_returns_do_not_change_window_comparison(self):
        panel=VintagePanel(demo_vintages(),self.features)
        from src.models.regime_conditional_estimates import demo_returns
        rows=list(demo_returns(['ETF']))
        base=compare(panel,ReturnPanel(rows,['ETF']),self.cutoff,self.cutoff,spaces=('PCA',))
        revised=compare(panel,ReturnPanel(rows+[ReturnVintage(date(2023,1,1),'ETF',self.cutoff,.9)],['ETF']),
                        self.cutoff,self.cutoff,spaces=('PCA',))
        self.assertEqual(base,revised)


class MarkovTests(unittest.TestCase):
    @staticmethod
    def row(month,probability):
        return {'decision_month':f'2025-{month:02d}','probabilities':probability}

    def test_no_counts_and_rare_rows_borrow_prior(self):
        matrix=transition_matrix(np.zeros((2,2)),[.9,.1],5)
        np.testing.assert_allclose(matrix,[[.9,.1],[.9,.1]])
        self.assertTrue(np.all(matrix>0))
        with self.assertRaises(ValueError):
            transition_matrix(np.zeros((2,2)),[.5,.5],0)

    def test_counts_exclude_current_decision_and_skip_missing_months(self):
        history=[self.row(1,[1,0]),self.row(2,[1,0]),self.row(4,[0,1])]
        _,current,report=apply_markov(history,[.2,.8],'2025-05',[.5,.5])
        self.assertAlmostEqual(report['transition_pairs'],1)
        self.assertEqual(report['soft_transition_counts'],[[1,0],[0,0]])
        self.assertAlmostEqual(float(current.sum()),1)
        self.assertTrue(np.isfinite(current).all())
        with self.assertRaises(ValueError):
            apply_markov(history+[self.row(5,[0,1])],[.2,.8],'2025-05',[.5,.5])

    def test_later_history_cannot_change_earlier_filtered_records(self):
        history=[self.row(1,[.9,.1]),self.row(2,[.8,.2]),self.row(3,[.2,.8])]
        first,_,_=apply_markov(history[:2],[.5,.5],'2025-03',[.5,.5])
        second,_,_=apply_markov(history,[.5,.5],'2025-04',[.5,.5])
        self.assertEqual(first,second[:2])

    def test_state_permutation_changes_only_labels(self):
        history=[self.row(1,[.9,.1]),self.row(2,[.8,.2]),self.row(3,[.2,.8])]
        _,p,report=apply_markov(history,[.3,.7],'2025-04',[.6,.4])
        reversed_history=[{**r,'probabilities':r['probabilities'][::-1]} for r in history]
        _,other,other_report=apply_markov(reversed_history,[.7,.3],'2025-04',[.4,.6])
        np.testing.assert_allclose(p,other[::-1])
        np.testing.assert_allclose(report['transition_matrix'],np.asarray(other_report['transition_matrix'])[::-1,::-1])


class PerformancePeriodTests(unittest.TestCase):
    def test_twelve_month_blocks_and_partial_tail_are_out_of_sample(self):
        history=[{'date':str(date(2023+i//12,i%12+1,1)),'value':100*1.01**(i+1)} for i in range(25)]
        reports=annual_blocks(100,history,'2022-12-01')
        self.assertEqual([r['months'] for r in reports],[12,12,1])
        self.assertEqual([r['complete_twelve_months'] for r in reports],[True,True,False])
        self.assertAlmostEqual(reports[0]['total_net_return'],1.01**12-1)
        self.assertAlmostEqual(reports[1]['total_net_return'],1.01**12-1)
        self.assertEqual(reports[0],annual_blocks(100,history[:12],'2022-12-01')[0])
        self.assertEqual(reports[0]['maximum_drawdown_monthly'],0)

    def test_drawdown_includes_initial_equity(self):
        reports=annual_blocks(100,[{'date':'2025-02-01','value':90},{'date':'2025-03-01','value':99}],'2025-01-01')
        self.assertAlmostEqual(reports[0]['maximum_drawdown_monthly'],.1)
        self.assertAlmostEqual(reports[0]['total_net_return'],-.01)
        self.assertFalse(reports[0]['complete_twelve_months'])


if __name__=='__main__': unittest.main()
