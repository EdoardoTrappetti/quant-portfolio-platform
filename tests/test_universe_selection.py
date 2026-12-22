import copy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from src.data_collection.etf_universe_pipeline import asset_id,digest,load_catalog,run
from src.portfolio.universe_selection import build_selection,candidates,resolve

ROOT=Path(__file__).resolve().parents[1]
# Freeze the old catalogue for tests of legacy explicit-choice and distribution semantics.
CATALOG=ROOT/'config/investment_catalog_research_v1.json'

class UniverseChoiceTests(unittest.TestCase):
    def setUp(self):
        self.catalog=load_catalog(CATALOG)
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()

    def test_requested_categories_and_primary_identity_checks(self):
        self.assertGreaterEqual(len(self.catalog['assets']),25)
        for query in ['USA','Europa','AI','Pharma','energetico','Italia','Giappone','mercati emergenti',
                      'bond Italia','bond USA','bond Germania','oro','argento','OIL','rame']:
            self.assertTrue(candidates(self.catalog,query),query)
        self.assertEqual(resolve(self.catalog,'Azioni America'),'us_equity')
        self.assertNotEqual(resolve(self.catalog,'energia'),resolve(self.catalog,'petrolio'))
        self.assertNotEqual(resolve(self.catalog,'Italia'),resolve(self.catalog,'bond Italia'))
        for query in ('bond','materie prime','qualsiasi cosa'):
            with self.assertRaises(ValueError): resolve(self.catalog,query)

    def test_user_choice_overrides_model_without_adding_unwanted_exposures(self):
        plan=build_selection(CATALOG,['USA','Oro'],choices={'USA':'IE00B53SZB19'},
                             recommendations={'USA':'IE00B5BMR087'})
        user=plan['preferences'][0]
        self.assertEqual(user['selection_origin'],'user_override')
        self.assertIn('IE00B53SZB19',user['selected_asset'])
        self.assertIn('IE00B5BMR087',user['suggested_asset'])
        self.assertEqual(len(plan['selected_assets']),2)
        self.assertEqual(plan['selection_status'],'selection_valid')
        self.assertFalse(plan['ready_for_estimation'])

    def test_wrong_category_unknown_fund_and_duplicate_requests_rejected(self):
        for exposures,choices in [(['USA'],{'USA':'IE00B4ND3602'}),(['USA'],{'USA':'FAKE'}),
              (['USA','america'],{}),(['USA'],{'Europa':'IE00B4K48X80'})]:
            with self.assertRaises(ValueError):build_selection(CATALOG,exposures,choices)

    def test_etcs_not_mislabeled_and_futures_not_spot(self):
        for exposure,replication in [('oro','physical_metal'),('argento','physical_metal'),
                                     ('petrolio','futures_index'),('rame','futures_index')]:
            a=candidates(self.catalog,exposure)[0]
            self.assertEqual(a['product_type'],'ETC')
            self.assertEqual(a['distribution_policy'],'NoIncome')
            self.assertEqual(a['replication'],replication)
        self.assertEqual(candidates(self.catalog,'Pharma')[0]['exposure'],'pharma_equity')

    def test_italy_bond_policy_change_blocks_history_not_replaced(self):
        plan=build_selection(CATALOG,['bond Italia'])
        self.assertEqual(plan['selection_status'],'blocked')
        self.assertIn('LU1598691050',plan['selected_assets'][0])
        self.assertEqual(plan['errors'][0]['code'],'distribution_history_requires_ledger')

    def test_failed_data_choice_is_kept_and_never_switched_to_suggestion(self):
        chosen=next(a for a in self.catalog['assets'] if a['isin']=='IE00B53SZB19')
        path=self.root/'audit.json'
        path.write_text(json.dumps({'catalog_sha256':digest(CATALOG),'ready_for_research':False,
            'selected_assets':[], 'assets':[{'asset_id':asset_id(chosen),'selection_status':'excluded','evaluation_status':'blocked'}]}))
        plan=build_selection(CATALOG,['USA'],{'USA':chosen['isin']},audit_path=path)
        self.assertEqual(plan['selected_assets'],[asset_id(chosen)])
        self.assertEqual(plan['selection_status'],'blocked')
        self.assertFalse(plan['ready_for_estimation'])

    def test_joint_audit_required_for_exact_chosen_cohort(self):
        a=candidates(self.catalog,'USA')[0];b=candidates(self.catalog,'oro')[0]
        path=self.root/'audit.json'
        report={'catalog_sha256':digest(CATALOG),'ready_for_research':True,
            'selected_assets':[asset_id(a),asset_id(b)],'assets':[
              {'asset_id':asset_id(x),'selection_status':'eligible','evaluation_status':'pass'} for x in (a,b)]}
        path.write_text(json.dumps(report))
        self.assertFalse(build_selection(CATALOG,['USA'],audit_path=path)['ready_for_estimation'])
        self.assertTrue(build_selection(CATALOG,['USA','oro'],audit_path=path)['ready_for_estimation'])
        report['catalog_sha256']='other';path.write_text(json.dumps(report))
        with self.assertRaises(ValueError): build_selection(CATALOG,['USA'],audit_path=path)

    def test_pipeline_downloads_only_user_cohort_not_entire_catalogue(self):
        from test_etf_universe_pipeline import prices
        plan=build_selection(CATALOG,['USA','oro'])
        fetcher=Mock(return_value=prices())
        result=run(CATALOG,start=date(2018,1,1),end=date(2022,4,8),cutoff=date(2022,1,1),
           evaluation_end=date(2022,4,1),cache=self.root/'cache',output=self.root/'out',
           requested_assets=plan['selected_assets'],fetcher=fetcher)
        self.assertEqual(fetcher.call_count,2)
        self.assertEqual(set(result['selected_assets']),set(plan['selected_assets']))
        self.assertTrue(result['ready_for_research'])

    def test_invalid_explicit_user_choice_blocks_entire_export(self):
        from test_etf_universe_pipeline import prices
        plan=build_selection(CATALOG,['USA','bond Italia'])
        result=run(CATALOG,start=date(2018,1,1),end=date(2022,4,8),cutoff=date(2022,1,1),
           evaluation_end=date(2022,4,1),cache=self.root/'cache',output=self.root/'out',
           requested_assets=plan['selected_assets'],fetcher=lambda *_:prices())
        self.assertFalse(result['ready_for_research'])
        self.assertIn('explicit_user_choice_not_admissible',result['joint_errors'])
        provenance=json.loads((self.root/'out/market_provenance.json').read_text())
        self.assertEqual(provenance['sources'],[])
        self.assertEqual(result['request']['requested_assets'],plan['selected_assets'])

    def test_etf_cannot_claim_noincome_and_leveraged_products_rejected(self):
        for kind in ('ETF_NoIncome','leveraged','ETC_missing_replication'):
            c=copy.deepcopy(self.catalog)
            if kind=='ETF_NoIncome': c['assets'][0]['distribution_policy']='NoIncome'
            if kind=='leveraged': c['assets'][0]['leverage']=3
            if kind=='ETC_missing_replication':
                c['assets'][-1].pop('replication')
            path=self.root/'bad.json';path.write_text(json.dumps(c))
            with self.assertRaises(ValueError): load_catalog(path)

if __name__=='__main__':unittest.main()
