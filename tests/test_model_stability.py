import copy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from src.validation.model_stability import weight_distance,independent_ledger,training_sample,verify_inputs,case_run,bootstrap_stability
from src.portfolio.profile_walk_forward import run_case
from src.portfolio.personalized_allocation import load_profile
from src.portfolio.real_data_walk_forward import shift
from src.data_collection.etf_universe_pipeline import digest

ROOT=Path(__file__).resolve().parents[1]


class RobustnessTests(unittest.TestCase):
    def fixture(self):
        months=[date(2024,m,1) for m in (1,2,3,4)]
        record={'status':'ok','mu':[.08,.03],'cov':[[.04,0],[0,.01]],'latest_return_available_on':'2023-12-31'}
        return {'ids':['A','B'],'assets':[{'exposure':'us_equity','product_type':'ETF'},{'exposure':'eurozone_government_bonds','product_type':'ETF'}],
                'prices':{d:np.array([100.+i*2,100.+i]) for i,d in enumerate(months)},'boundaries':{d:d for d in months},
                'start':months[0],'end':months[-2],'forecasts':{str(d)[:7]:{'rolling_markov':copy.deepcopy(record)} for d in months[:-1]}}

    def test_independent_ledger_reconstructs_orders_and_rejects_tampered_wealth(self):
        prepared=self.fixture();profile=load_profile(ROOT/'config/risk_profiles.json','bilanciato')
        case=run_case(prepared,profile,strategy='rolling_markov')
        check=independent_ledger(case,prepared);self.assertEqual(check['status'],'pass');self.assertLess(check['max_wealth_error_eur'],1e-6)
        case['daily'][1]['value']+=10
        self.assertIn('wealth_mismatch',independent_ledger(case,prepared)['issues'])

    def test_independent_checks_catch_training_leak_and_negative_cash(self):
        prepared=self.fixture();profile=load_profile(ROOT/'config/risk_profiles.json','bilanciato')
        case=run_case(prepared,profile,strategy='rolling_markov')
        case['decisions'][0]['latest_training_return_available_on']='2024-01-01'
        case['decisions'][0]['orders'][0]['cash_flow']-=100
        issues=independent_ledger(case,prepared)['issues']
        self.assertIn('future_training_return',issues);self.assertIn('negative_path_cash',issues)

    def test_weight_changes_use_one_way_distance_and_exact_month_asset_alignment(self):
        left={'decisions':[{'month':'2024-01','weights_after':{'A':.6,'B':.4}}]}
        right={'decisions':[{'month':'2024-01','weights_after':{'A':.7,'B':.3}}]}
        self.assertAlmostEqual(weight_distance(left,right)['mean_one_way_weight_change'],.1)
        right['decisions'][0]['month']='2024-02'
        with self.assertRaises(ValueError):weight_distance(left,right)
        right['decisions'][0]['month']='2024-01';right['decisions'][0]['weights_after']={'A':.7,'C':.3}
        with self.assertRaises(ValueError):weight_distance(left,right)

    def test_bootstrap_training_ignores_future_prices_and_same_day_available_returns(self):
        days=[shift(date(2019,1,1),i) for i in range(65)]
        prepared={'ids':['A','B'],'prices':{d:np.array([100.+i,90.+i]) for i,d in enumerate(days)},'boundaries':{d:d for d in days}}
        cutoff=date(2023,1,1);before=training_sample(prepared,cutoff)
        # Return ending on cutoff is only available the next day, so 47, not 48, observations.
        self.assertEqual(len(before),47)
        prepared['prices']={d:v if d<cutoff else v*100 for d,v in prepared['prices'].items()}
        np.testing.assert_array_equal(before,training_sample(prepared,cutoff))

    def test_shocks_reset_to_the_same_account_and_record_failed_draws(self):
        prepared=self.fixture();profile=load_profile(ROOT/'config/risk_profiles.json','bilanciato')
        case=run_case(prepared,profile,strategy='rolling_markov')
        spec={'capital':10000,'fee':1,'spread_bps':10,'cap':.65,'horizon':5,'seed':7,'bootstrap_draws':2,'bootstrap_recent_months':3,'bootstrap_block_months':3}
        known=np.random.default_rng(42).normal(.005,.02,(36,2))
        with patch('src.validation.model_stability.training_sample',return_value=known),patch('src.validation.model_stability.allocate',return_value={'weights':np.array([.5,.5])}) as allocation:
            first=bootstrap_stability(case,prepared,profile,spec)
            self.assertEqual(first['draws'],6);self.assertEqual(first['blocked_draws'],0)
            calls=allocation.call_args_list
            for i in range(0,6,2):
                self.assertEqual(calls[i].args[0],calls[i+1].args[0])
                np.testing.assert_array_equal(calls[i].args[1],calls[i+1].args[1])
            second=bootstrap_stability(case,prepared,profile,spec)
            self.assertEqual(first,second)
        with patch('src.validation.model_stability.training_sample',return_value=known),patch('src.validation.model_stability.allocate',side_effect=ValueError('failed shock')):
            bad=bootstrap_stability(case,prepared,profile,spec)
            self.assertEqual(bad['blocked_draws'],6);self.assertEqual(bad['status'],'unavailable')

    def test_frozen_sources_cannot_be_silently_refreshed(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'data.json';path.write_text('{}');spec={'input_sha256':{str(path):digest(path)}}
            verify_inputs(spec);path.write_text('{"changed":true}')
            with self.assertRaises(ValueError):verify_inputs(spec)

    def test_case_cache_repeats_results_and_rejects_changed_parameters(self):
        p=self.fixture();p['source']={'fixture':True};profile=load_profile(ROOT/'config/risk_profiles.json','bilanciato')
        spec={'capital':10000,'fee':1,'spread_bps':10,'cap':.65,'horizon':5}
        with tempfile.TemporaryDirectory() as temp:
            a=case_run(p,profile,spec,temp,'same');path=Path(temp)/'cases/same.json';stamp=path.stat().st_mtime_ns
            b=case_run(p,profile,spec,temp,'same');self.assertEqual(a,b);self.assertEqual(path.stat().st_mtime_ns,stamp)
            case_run(p,profile,spec,temp,'same',fee=5)
            self.assertNotEqual(path.stat().st_mtime_ns,stamp)
            self.assertEqual(json.loads(path.read_text())['case']['fee'],5)


if __name__=='__main__':unittest.main()
