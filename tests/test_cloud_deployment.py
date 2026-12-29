import hashlib
import json
from pathlib import Path
import os
import sqlite3
import tempfile
import subprocess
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

    def test_optional_public_inflation_archive_is_exported(self):
        name='data/processed/frontend_ready/purchasing_power.json'
        self.write(name,{'source':'https://ec.europa.eu/eurostat/','indices':[]})
        out=self.base/'cloud';export(self.root,output=out)
        manifest=json.loads((out/'cloud_manifest.json').read_text())
        self.assertIn(name,manifest['files'])
        self.assertEqual((out/name).read_bytes(),(self.root/name).read_bytes())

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

    def git(self,out,*args):
        return subprocess.check_output(['git',*args],cwd=out,stderr=subprocess.DEVNULL)

    def committed_bundle(self):
        out=self.base/'cloud';export(self.root,output=out)
        self.git(out,'init','--quiet')
        self.git(out,'config','user.name','Cloud fixture')
        self.git(out,'config','user.email','fixture@example.test')
        self.git(out,'add','.')
        self.git(out,'commit','--quiet','-m','Initial portable fixture')
        return out

    def next_deployment(self,out):
        path=out/'src/example.py';path.write_text('# revised interface fixture\n')
        manifest_path=out/'cloud_manifest.json';manifest=json.loads(manifest_path.read_text())
        manifest['files']['src/example.py']['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
        manifest['files']['src/example.py']['bytes']=path.stat().st_size
        manifest_path.write_text(json.dumps(manifest,indent=2)+'\n')
        self.git(out,'add','src/example.py','cloud_manifest.json')
        self.git(out,'commit','--quiet','-m','Next deployment')

    def test_warm_deployment_restores_committed_seed_without_fabricating_freshness(self):
        out=self.committed_bundle();initialize(out)
        with sqlite3.connect(out/'data/etf/catalog_metadata.sqlite') as conn:
            conn.execute('INSERT INTO costs VALUES (1)')
        self.next_deployment(out);initialize(out)
        data=json.loads((out/'data/cache/prices.json').read_text())
        self.assertEqual(data['path'],str(out.resolve()/'data/cache/prices.json'))
        self.assertEqual(data['observed_at'],'2020-01-01')
        with sqlite3.connect(out/'data/etf/catalog_metadata.sqlite') as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM costs').fetchone()[0],0)
        self.assertEqual((out/self.pdf.relative_to(self.root)).stat().st_mtime,1234567890)
        before=(out/'data/cache/prices.json').read_bytes();initialize(out)
        self.assertEqual((out/'data/cache/prices.json').read_bytes(),before)

    def test_warm_deployment_rejects_bad_code_before_restoring_any_seed(self):
        out=self.committed_bundle();initialize(out);self.next_deployment(out)
        original=(out/'config/frontend_update.json').read_bytes()
        (out/'src/example.py').write_text('# unverified code\n')
        with self.assertRaisesRegex(ValueError,'modificata'):initialize(out)
        self.assertEqual((out/'config/frontend_update.json').read_bytes(),original)

    def test_warm_deployment_requires_exact_committed_seed_hash(self):
        out=self.committed_bundle();initialize(out);self.next_deployment(out)
        manifest_path=out/'cloud_manifest.json';manifest=json.loads(manifest_path.read_text())
        manifest['files']['data/cache/prices.json']['sha256']='0'*64
        manifest_path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError,'modificata'):initialize(out)

    def test_warm_deployment_without_git_cannot_accept_modified_inputs(self):
        out=self.base/'cloud';export(self.root,output=out);initialize(out)
        manifest_path=out/'cloud_manifest.json';manifest=json.loads(manifest_path.read_text())
        manifest['extra_revision']='next';manifest_path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError,'modificata'):initialize(out)

    def test_rebase_preserves_unrelated_strings_and_rewrites_path_keys(self):
        value={'/one/a':['/one/b','/one-other','https://source.example/one']}
        self.assertEqual(rebase(value,'/one','/two'),{'/two/a':['/two/b','/one-other','https://source.example/one']})


if __name__=='__main__':unittest.main()
