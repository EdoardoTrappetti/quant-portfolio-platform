import json
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest
from src.operations.project_backup import create,verify,excluded


class ProjectBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.root=self.base/'project';self.root.mkdir()
        self.output=self.base/'backup'
        self.secret='local-private-fixture-value'
        (self.root/'.env').write_text('FRED_API_KEY='+self.secret)
        (self.root/'data').mkdir();(self.root/'src').mkdir()
        (self.root/'src/main.py').write_text('print("fixture")\n')
        (self.root/'data/backtest.json').write_text(json.dumps({'return':.05,'source':'https://example.test?api_key='+self.secret}))

    def test_roundtrip_excludes_credentials_and_redacts_values(self):
        for name in ('.local_share','.venv','.git'):
            folder=self.root/name;folder.mkdir();(folder/'secret.txt').write_text(self.secret)
        r=create(self.root,output=self.output)
        self.assertTrue(r['verified']);self.assertEqual(r['redacted_files'],1)
        with tarfile.open(r['archive']) as archive:
            names=archive.getnames()
            self.assertNotIn('.env',names)
            self.assertFalse(any(x.startswith(('.local_share/','.venv/','.git/')) for x in names))
            value=archive.extractfile('data/backtest.json').read()
            self.assertNotIn(self.secret.encode(),value);self.assertIn(b'[REDACTED]',value)
            self.assertEqual(json.loads(value)['return'],.05)
        self.assertEqual(Path(r['archive']).stat().st_mode & 0o777,0o600)
        self.assertTrue(verify(r['archive'],r['manifest'])['verified'])

    def test_sqlite_snapshot_includes_committed_wal_pages(self):
        db=self.root/'data/test.sqlite'
        with sqlite3.connect(db) as conn:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('CREATE TABLE results (value INTEGER)')
            conn.execute('INSERT INTO results VALUES (42)');conn.commit()
            r=create(self.root,output=self.output)
        with tarfile.open(r['archive']) as archive:
            content=archive.extractfile('data/test.sqlite').read()
            self.assertFalse(any(x.endswith(('-wal','-shm')) for x in archive.getnames()))
        copy=self.base/'restored.sqlite';copy.write_bytes(content)
        with sqlite3.connect(copy) as conn:
            self.assertEqual(conn.execute('SELECT value FROM results').fetchone(),(42,))
            self.assertEqual(conn.execute('PRAGMA quick_check').fetchone(),('ok',))

    def test_corrupted_archive_fails_verification(self):
        r=create(self.root,output=self.output)
        p=Path(r['archive']);p.write_bytes(p.read_bytes()+b'corruption')
        with self.assertRaisesRegex(ValueError,'Checksum'):verify(p,r['manifest'])

    def test_binary_with_credential_is_excluded_without_corruption(self):
        (self.root/'data/test.pdf').write_bytes(b'%PDF-fixture '+self.secret.encode())
        r=create(self.root,output=self.output)
        self.assertEqual(r['excluded_binary_files'],1)
        with tarfile.open(r['archive']) as archive:self.assertNotIn('data/test.pdf',archive.getnames())

    def test_never_overwrites_or_writes_inside_project(self):
        with self.assertRaises(ValueError):create(self.root,output=self.root/'backup')
        self.output.mkdir()
        with self.assertRaises(FileExistsError):create(self.root,output=self.output)

    def test_explicit_external_macro_input_is_included(self):
        original=self.base/'macro.csv';original.write_text('date,value\n2020-01,1\n')
        r=create(self.root,output=self.output,extra_inputs=[original])
        with tarfile.open(r['archive']) as archive:
            self.assertEqual(archive.extractfile('external_inputs/01/macro.csv').read(),original.read_bytes())
        m=json.loads(Path(r['manifest']).read_text())
        self.assertEqual(m['external_sources'][0]['source'],str(original.resolve()))

    def test_transient_and_credential_file_filters(self):
        for name in ('.env','.env.local','.streamlit/secrets.toml','data/database.sqlite-wal','.DS_Store','data/worker.lock','key.pem'):
            self.assertTrue(excluded(name),name)
        for name in ('data/results.csv','tests/test_example.py','.env.example'):
            self.assertFalse(excluded(name),name)


if __name__=='__main__':unittest.main()
