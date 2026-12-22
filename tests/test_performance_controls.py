import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from src.dashboard.performance_controls import cap_command,recalculate_cap


def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()


class PerformanceControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        macro=self.root/'data/processed/expanded_macro/macro_selected_vintages.csv'
        manifest=macro.with_name('macro_feature_manifest.json')
        market=self.root/'data/processed/real_inputs/market_provenance.json';price=self.root/'prices.json'
        for path,value in [(macro,'macro data'),(manifest,'frozen manifest'),(price,'observed prices')]:
            path.parent.mkdir(parents=True,exist_ok=True);path.write_text(value)
        market.parent.mkdir(parents=True,exist_ok=True)
        market.write_text(json.dumps({'sources':[{'asset_id':'A','cache':'prices.json'}]}))
        self.report={'end':'2026-10-01','months':36,'capital':10000,'gamma':10,'max_weight':.65,
            'training_months':120,'currency':'EUR','search':{'weight_step':.01},
            'scenario':{'fixed_fee_per_order':1,'full_bid_ask_spread_bps':10},
            'source':{'fixed_assets':['A'],'macro_sha256':digest(macro),'manifest_sha256':digest(manifest),
                      'provenance_sha256':digest(market),'price_cache_sha256':{'A':digest(price)}},
            'cases':{'rolling_independent':{'calibrations':[{'macro':{'status':'ok','preprocessing':{'pca_components':6}}}]}}}
        self.baseline=self.root/'baseline.json';self.baseline.write_text(json.dumps(self.report))

    def tearDown(self): self.tmp.cleanup()

    def test_cap_removal_preserves_risk_costs_period_and_baseline(self):
        before=self.baseline.read_bytes();command,output=cap_command(self.report,self.baseline,1.0,self.root)
        self.assertEqual(command[command.index('--max-weight')+1],'1.0')
        for flag,value in [('--capital','10000'),('--gamma','10'),('--scenario-fee','1'),('--scenario-spread-bps','10'),('--end','2026-10'),('--months','36')]:
            self.assertEqual(command[command.index(flag)+1],value)
        self.assertNotEqual(output,self.baseline); self.assertEqual(self.baseline.read_bytes(),before)

    def test_custom_universe_manifest_is_used_instead_of_default(self):
        default=self.root/'data/processed/real_inputs/market_provenance.json'
        custom=self.root/'data/processed/presentation_inputs/market_provenance.json'
        custom.parent.mkdir(parents=True)
        custom.write_bytes(default.read_bytes())
        self.report['source_paths']={'market_provenance':str(custom)}
        default.write_text('different universe')
        command,_=cap_command(self.report,self.baseline,1,self.root)
        self.assertEqual(command[command.index('--market-provenance')+1],str(custom))

    def test_changed_price_source_is_rejected(self):
        (self.root/'prices.json').write_text('different prices')
        with self.assertRaisesRegex(ValueError,'prezzi'): cap_command(self.report,self.baseline,1,self.root)

    def test_invalid_weight_limit_is_rejected(self):
        for cap in (0,-1,1.01,float('nan')):
            with self.assertRaises(ValueError): cap_command(self.report,self.baseline,cap,self.root)

    def test_successful_recalculation_returns_verified_matching_result(self):
        def run(command,**kwargs):
            Path(command[command.index('--output')+1]).write_text(json.dumps({'max_weight':1.,'months':36}))
            return subprocess.CompletedProcess(command,0,'','')
        with patch('src.dashboard.performance_controls.subprocess.run',side_effect=run) as execute:
            output=recalculate_cap(self.baseline,1,self.root)
        self.assertTrue(output.exists()); self.assertNotEqual(output,self.baseline)
        self.assertEqual(execute.call_args.kwargs['cwd'],str(self.root))
        self.assertNotIn('shell',execute.call_args.kwargs)

    def test_failed_recalculation_preserves_original_report(self):
        before=self.baseline.read_bytes()
        with patch('src.dashboard.performance_controls.subprocess.run',return_value=subprocess.CompletedProcess([],2,'','insufficient capital')):
            with self.assertRaisesRegex(ValueError,'insufficient capital'): recalculate_cap(self.baseline,1,self.root)
        self.assertEqual(self.baseline.read_bytes(),before)


if __name__=='__main__':unittest.main()
