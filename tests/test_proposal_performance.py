"""Saved proposals must never inherit an unrelated portfolio's history."""
import copy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from src.portfolio import proposal_performance as subject
from src.portfolio.real_data_walk_forward import shift
from src.portfolio.profile_walk_forward import prepare

A='IE00B5BMR087|XETRA|SXR8|EUR'
B='LU0290355717|XETRA|XGLE|EUR'
ID='a'*32


def raw_proposal():
    return {'status':'ok','as_of':'2026-12-10',
        'selection':{'selected_assets':[A,B]},
        'portfolio':[{'asset_id':A,'weight':1},{'asset_id':B,'weight':0}],
        'profile':{'name':'custom','gamma':23},'capital_before':2345,
        'max_weight':1,'horizon_years':7,'annual_inflation_assumption':.02,
        'scenario':{'fixed_fee_per_order':2,'full_bid_ask_spread_bps':17},
        'model':{'window':'expanding','dynamics':'independent','macro':{'training_months':120}},
        'strategy_settings':{'components':4,'min_months':36}}


class ProposalHistoryTests(unittest.TestCase):
    def test_definition_preserves_user_parameters_and_zero_weight_candidates(self):
        raw=raw_proposal();s=subject.definition(raw)
        self.assertEqual(s['assets'],[A,B]);self.assertEqual(s['capital'],2345)
        self.assertEqual(s['horizon_years'],7);self.assertEqual(s['profile']['gamma'],23)
        self.assertEqual(s['max_weight'],1);self.assertEqual(s['fee'],2)
        self.assertEqual(s['spread_bps'],17);self.assertEqual(s['inflation'],.02)
        self.assertEqual((s['window'],s['dynamics']),('expanding','independent'))
        self.assertEqual(s['components'],4)
        del raw['strategy_settings']
        self.assertEqual(subject.definition(raw)['components'],6)
        raw['selection']['selected_assets']=[A,A]
        with self.assertRaises(ValueError):subject.definition(raw)

    def history(self,months):
        bounds={shift(date(2020,1,1),i):shift(date(2020,1,1),i) for i in range(months)}
        prices={d:np.array([100+i,70+i]) for i,d in enumerate(bounds)}
        return prices,bounds

    def test_short_history_shortens_period_without_dropping_an_asset(self):
        prices,bounds=self.history(66)
        wanted,start,end=subject.eligible_period(prices,bounds,[A,B],'2025-06-10',36)
        self.assertEqual(wanted,date(2022,6,1))
        self.assertEqual(start,date(2023,2,1))
        self.assertEqual(end,date(2025,5,1))
        # Two instruments must not double the number of training months.
        with self.assertRaises(ValueError):
            prices,bounds=self.history(24)
            subject.eligible_period(prices,bounds,[A,B],'2025-06-10',36)

    def test_full_period_and_publication_cutoff(self):
        prices,bounds=self.history(90)
        wanted,start,end=subject.eligible_period(prices,bounds,[A,B],'2027-06-01',36)
        self.assertEqual(start,wanted)
        # June 1 close and June 2 return availability cannot be used on June 1.
        self.assertEqual(end,date(2027,4,1))

    def test_unknown_forecast_choices_fail_before_reading_sources(self):
        with self.assertRaises(ValueError):prepare(None,None,None,None,start=date(2024,1,1),end=date(2024,2,1),windows=('unknown',))
        with self.assertRaises(ValueError):prepare(None,None,None,None,start=date(2024,1,1),end=date(2024,2,1),dynamics_modes=('unknown',))

    def test_evaluation_binding_cache_invalidation_and_no_substitutions(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);folder=root/'data/processed/frontend_ready/api_runs'/ID
            folder.mkdir(parents=True);raw=raw_proposal();evidence={}
            for name in ('catalog','vintages','feature_manifest'):
                p=root/name;p.write_text(name)
                evidence[name]={'path':str(p),'sha256':subject.digest(p)}
            raw['input_evidence']=evidence;raw['catalog_sha256']=evidence['catalog']['sha256']
            sources={}
            for ident in (A,B):
                symbol=ident.split('|')[2];p=root/f'{symbol}_2020-01-01_2026-12-10.json'
                p.write_text(json.dumps({'start':'2020-01-01','end':'2026-12-10'}))
                sources[ident]={'cache':str(p),'cache_sha256':subject.digest(p),'symbol':symbol,'asset_id':ident}
            raw['source']={'price_sources':sources};rp=folder/'advanced.json';rp.write_text(json.dumps(raw))
            start=date(2024,1,1);end=date(2026,11,1)
            prepared={'boundaries':{start:start,shift(end,1):shift(end,1)},'source':{'fixture':True}}
            case={'complete_months':35,'decisions':[{'month':'2025-12','model_status':'unavailable'}]}
            with patch.object(subject,'code_fingerprint',return_value='engine'), \
                 patch.object(subject,'load_closes',return_value=([A,B],{}, {},{})), \
                 patch.object(subject,'eligible_period',return_value=(start,start,end)), \
                 patch.object(subject,'audit_market',return_value={'ready_for_research':True,'selected_assets':[A,B]}) as audit, \
                 patch.object(subject,'prepare',return_value=prepared) as train, \
                 patch.object(subject,'run_case',return_value=case) as run:
                result=subject.evaluate_proposal(ID,root=root)
                self.assertEqual(result['proposal_id'],ID)
                self.assertEqual(result['model_unavailable_months'],['2025-12'])
                kw=run.call_args.kwargs
                self.assertEqual((kw['capital'],kw['horizon'],kw['gamma'],kw['cap']),(2345,7,23,1))
                self.assertEqual(kw['inflation'],.02)
                self.assertEqual(train.call_args.kwargs['windows'],('expanding',))
                self.assertEqual(train.call_args.kwargs['dynamics_modes'],('independent',))
                target=folder/'strategy_performance.json';mtime=target.stat().st_mtime_ns
                self.assertEqual(subject.evaluate_proposal(ID,root=root),result)
                self.assertEqual(target.stat().st_mtime_ns,mtime);self.assertEqual(run.call_count,1)
                raw['capital_before']=6789;rp.write_text(json.dumps(raw))
                newer=subject.evaluate_proposal(ID,root=root)
                self.assertNotEqual(newer['binding_sha256'],result['binding_sha256'])
                self.assertEqual(run.call_args.kwargs['capital'],6789)
                audit.return_value={'ready_for_research':True,'selected_assets':[A]}
                raw['horizon_years']=8;rp.write_text(json.dumps(raw))
                with self.assertRaisesRegex(ValueError,'every selected instrument'):
                    subject.evaluate_proposal(ID,root=root)
                Path(sources[A]['cache']).write_text('tampered')
                with self.assertRaisesRegex(ValueError,'cache changed'):
                    subject.evaluate_proposal(ID,root=root)

    def test_storage_path_traversal_rejected(self):
        with self.assertRaises(ValueError):subject.evaluate_proposal('../secret')


if __name__=='__main__':unittest.main()
