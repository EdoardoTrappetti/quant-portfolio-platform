import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.operations.cloud_bundle import export, digest
from src.operations.monthly_refresh import create, publish, manifest_files, REPORT
import test_cloud_deployment as cloud_tests


class MonthlyTests(unittest.TestCase):
    def setUp(self):
        # Reuse a realistic, credential-free source fixture and portable SQLite copy.
        self.fixture = cloud_tests.CloudTests('test_relocation_checks_hashes_before_editing_paths')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.write('deployment/monthly-data.yml', 'name: Monthly\non: workflow_dispatch\n')
        self.root = self.fixture.base / 'cloud'
        export(self.fixture.root, output=self.root)
        self.output = self.fixture.base / 'new-release'
        self.env = patch.dict(os.environ, {'FRED_API_KEY': 'test-credential-not-for-publication'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def complete(self, command, *, cwd, **kwargs):
        gate = json.loads(json.dumps(self.fixture.gate))
        gate.update(generated_at='2026-12-22T22:00:00+00:00', assets=[])
        gate['input_sha256'] = {name: digest(cwd / name) for name in gate['input_sha256']}
        path = cwd / 'data/processed/frontend_ready/readiness.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(gate))
        return subprocess.CompletedProcess(command, 0)

    def assert_original_unchanged(self):
        self.assertEqual(self.before, {str(p.relative_to(self.root)): p.read_bytes()
                                     for p in self.root.rglob('*') if p.is_file()})

    def test_verified_snapshot_is_portable_and_original_is_unchanged(self):
        report = create(self.root, output=self.output, executor=self.complete)
        self.assertEqual(report['status'], 'verified')
        self.assertFalse(report['contains_customer_accounts'])
        self.assertTrue((self.output / REPORT).is_file())
        self.assertIn(REPORT, manifest_files(self.output)['files'])
        self.assertIn('.github/workflows/monthly-data.yml', manifest_files(self.output)['files'])
        self.assert_original_unchanged()

    def test_provider_failure_never_exports_or_changes_previous_snapshot(self):
        with self.assertRaisesRegex(ValueError, 'invariato'):
            create(self.root, output=self.output, executor=lambda *a, **k: subprocess.CompletedProcess(a, 2))
        self.assertFalse(self.output.exists())
        self.assert_original_unchanged()

    def test_zero_exit_with_blocked_gate_still_does_not_publish(self):
        def blocked(command, **kwargs):
            self.complete(command, **kwargs)
            p = kwargs['cwd'] / 'data/processed/frontend_ready/readiness.json'
            gate = json.loads(p.read_text()); gate['ready_for_frontend_planning'] = False
            p.write_text(json.dumps(gate))
            return subprocess.CompletedProcess(command, 0)
        with self.assertRaisesRegex(ValueError, 'non idonei'):
            create(self.root, output=self.output, executor=blocked)
        self.assertFalse(self.output.exists())
        self.assert_original_unchanged()

    def test_missing_secret_does_not_start_provider(self):
        with patch.dict(os.environ, {'FRED_API_KEY': ''}):
            with self.assertRaisesRegex(ValueError, 'FRED_API_KEY'):
                create(self.root, output=self.output, executor=lambda *a, **k: self.fail('Provider started'))
        self.assertFalse(self.output.exists())

    def test_secret_in_public_evidence_rejects_complete_release(self):
        def leaking(command, **kwargs):
            self.complete(command, **kwargs)
            cfg = kwargs['cwd'] / 'config/features.json'
            cfg.write_text(json.dumps({'accidental': os.environ['FRED_API_KEY']}))
            return subprocess.CompletedProcess(command, 0)
        with self.assertRaisesRegex(ValueError, 'Credenziale'):
            create(self.root, output=self.output, executor=leaking)
        self.assertFalse(self.output.exists())
        self.assert_original_unchanged()

    def test_changed_source_and_private_paths_rejected(self):
        (self.root / 'data/cache/prices.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'modificata'):
            create(self.root, output=self.output, executor=self.complete)
        (self.root / 'data/cache/prices.json').write_bytes(self.before['data/cache/prices.json'])
        data = json.loads((self.root / 'cloud_manifest.json').read_text())
        data['files']['../outside'] = {'sha256': 'x'}
        (self.root / 'cloud_manifest.json').write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            manifest_files(self.root)

    def test_publish_checks_head_and_never_stages_untracked_account(self):
        create(self.root, output=self.output, executor=self.complete)
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=self.root, text=True, stderr=subprocess.DEVNULL).strip()
        git('init', '-b', 'main'); git('config', 'user.name', 'Test'); git('config', 'user.email', 'test@example.invalid')
        git('add', '.'); git('commit', '-m', 'Initial snapshot')
        head = git('rev-parse', 'HEAD')
        account = self.root / 'account.json'; account.write_text('{"cash": 123}')
        with self.assertRaisesRegex(ValueError, 'Checkout cambiato'):
            publish(self.root, release=self.output, expected_head='wrong')
        result = publish(self.root, release=self.output, expected_head=head)
        self.assertEqual(result['status'], 'committed')
        self.assertNotIn('account.json', git('ls-files').splitlines())
        self.assertEqual(account.read_text(), '{"cash": 123}')

    def test_venv_interpreter_symlink_is_preserved(self):
        import sys
        python = self.fixture.base / 'provider/bin/python'
        python.parent.mkdir(parents=True)
        python.symlink_to(Path(sys.executable).resolve())
        calls = []
        def execute(command, **kwargs):
            calls.append(command)
            return self.complete(command, **kwargs)
        create(self.root, output=self.output, market_python=python, executor=execute)
        self.assertEqual(calls[0][calls[0].index('--market-python') + 1], str(python.absolute()))
        self.assertNotEqual(str(python.absolute()), str(python.resolve()))

    def test_push_refuses_unverified_or_public_destination_before_editing_sources(self):
        create(self.root, output=self.output, executor=self.complete)
        with patch.dict(os.environ, {'GITHUB_ACTIONS': '', 'GITHUB_EVENT_PATH': ''}):
            with self.assertRaisesRegex(ValueError, 'repository privato'):
                publish(self.root, release=self.output, expected_head='unused', push=True)
        self.assert_original_unchanged()


if __name__ == '__main__':
    unittest.main()
