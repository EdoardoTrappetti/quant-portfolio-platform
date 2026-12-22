import hashlib
import json
from pathlib import Path
import os
import sqlite3
import tempfile
import unittest
from src.operations.cloud_bundle import export, rebase, PLACEHOLDER
from src.operations.cloud_runtime import initialize


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.root=self.base/'source';self.root.mkdir()
        def write(name,value):
            p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text(value if isinstance(value,str) else json.dumps(value));return p
        self.write=write
        self.cfg={'cache':'data/cache','vintages':'data/macro.csv','feature_manifest':'config/features.json','holdings_directory':'data/holdings'}
        write('config/investment_workflow_frontend.json',self.cfg)
        write('config/features.json',{})
        write('config/frontend_update.json',{'market_python':'/Users/example/python'})
        self.input=write('data/cache/prices.json',{'path':str(self.root/'data/cache/prices.json'),'observed_at':'2020-01-01'})
        write('data/macro.csv','observation_month,value\n2020-01,1\n')
        self.pdf=write('data/brokers/official_universe/doc.pdf','official-source')
        sha=hashlib.sha256(self.pdf.read_bytes()).hexdigest()
        self.pdf.rename(self.pdf.with_name(sha+'.pdf'));self.pdf=self.pdf.with_name(sha+'.pdf')
        os.utime(self.pdf,(1234567890,1234567890))
        write('data/brokers/official_universe/it_universe.json',{'sha256':sha,'observed_at':'2009-02-13'})
        db=self.root/'data/etf/catalog_metadata.sqlite';db.parent.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(db) as conn:conn.execute('CREATE TABLE costs (value REAL)')
        self.gate={'ready_for_frontend_planning':True,'input_sha256':{'data/cache/prices.json':hashlib.sha256(self.input.read_bytes()).hexdigest()}}
        write('data/processed/frontend_ready/readiness.json',self.gate)
        for p in ('app_cloud.py','requirements.txt','requirements-cloud-market.txt','src/example.py'):
            write(p,'# fixture\n')
        write('.streamlit/config.toml','[server]\naddress = "127.0.0.1"\n')
        write('.env','SECRET=do-not-export')
        write('.local_share/ngrok.yml','secret-token')
        write('data/processed/frontend_ready/api_runs/account.json','private-account')

    def test_export_excludes_private_data_and_relocates_verified_sources(self):
        out=self.base/'cloud'
        result=export(self.root,output=out)
        self.assertFalse(result['uploaded'])
        for p in ('.env','.local_share','data/processed/frontend_ready/api_runs'):
            self.assertFalse((out/p).exists())
        self.assertIn(PLACEHOLDER,(out/'data/cache/prices.json').read_text())
        initialize(out)
        data=json.loads((out/'data/cache/prices.json').read_text())
        self.assertEqual(data['path'],str(out.resolve()/'data/cache/prices.json'))
        self.assertEqual(data['observed_at'],'2020-01-01')
        copied=out/self.pdf.relative_to(self.root)
        self.assertEqual(copied.stat().st_mtime,1234567890)
        # Initialization is idempotent and must not overwrite live updates.
        copied.touch();new_time=copied.stat().st_mtime;initialize(out)
        self.assertEqual(copied.stat().st_mtime,new_time)

    def test_changed_source_blocks_export(self):
        self.input.write_text('{}')
        with self.assertRaisesRegex(ValueError,'Fonte cambiata'):export(self.root,output=self.base/'cloud')
        self.assertFalse((self.base/'cloud').exists())

    def test_customer_path_in_gate_is_rejected(self):
        name='data/processed/frontend_ready/api_runs/account.json'
        self.gate['input_sha256'][name]=hashlib.sha256((self.root/name).read_bytes()).hexdigest()
        self.write('data/processed/frontend_ready/readiness.json',self.gate)
        with self.assertRaisesRegex(ValueError,'privata'):export(self.root,output=self.base/'cloud')

    def test_source_bundle_cannot_overwrite_existing_directory(self):
        with self.assertRaises(ValueError):export(self.root,output=self.root)
        out=self.base/'cloud';out.mkdir()
        with self.assertRaises(ValueError):export(self.root,output=out)

    def test_relocation_checks_hashes_before_editing_paths(self):
        out=self.base/'cloud';export(self.root,output=out)
        (out/'data/cache/prices.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'modificata'):initialize(out)
        self.assertFalse((out/'.cloud_runtime/seed.sha256').exists())

    def test_rebase_preserves_unrelated_strings_and_rewrites_path_keys(self):
        value={'/one/a':['/one/b','/one-other','https://source.example/one']}
        self.assertEqual(rebase(value,'/one','/two'),{'/two/a':['/two/b','/one-other','https://source.example/one']})


if __name__=='__main__':unittest.main()
