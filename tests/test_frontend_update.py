"""Shared background updates must not unblock proposals after a failed acquisition."""
import fcntl
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from src.operations import frontend_update as job


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.out=job.folder(self.root);self.out.mkdir(parents=True)
        self.gate=self.out.parent/'readiness.json'
        self.gate.write_text(json.dumps({'ready_for_frontend_planning':True,'status':'ready_for_planning'}))

    def test_start_fixed_command_immediate_block_and_duplicate_reuse(self):
        process=Mock(pid=321);process.poll.return_value=None
        with patch.object(job.subprocess,'Popen',return_value=process) as launch:
            first=job.start(self.root);second=job.start(self.root)
            self.assertEqual(first,second);self.assertEqual(launch.call_count,1)
            self.assertFalse(json.loads(self.gate.read_text())['ready_for_frontend_planning'])
            command=launch.call_args.args[0]
            self.assertEqual(command[1:4],['-u','-m','src.operations.frontend_update'])
            self.assertNotIn('shell',launch.call_args.kwargs)

    def cloud(self):
        (self.root/'cloud_manifest.json').write_text('{}')
        (self.root/'config').mkdir()
        python=self.root/'market-python';python.touch()
        (self.root/'config/frontend_update.json').write_text(json.dumps({'market_python':str(python)}))

    def test_missing_cloud_secret_preserves_ready_data_and_never_launches(self):
        self.cloud();original=self.gate.read_bytes()
        with patch.dict(job.os.environ,{},clear=True),patch.object(job.subprocess,'Popen') as launch:
            with self.assertRaisesRegex(ValueError,'non è ancora configurato'):job.start(self.root)
            launch.assert_not_called()
        self.assertEqual(self.gate.read_bytes(),original)

    def test_invalid_cloud_connection_preserves_data_and_hides_credentials(self):
        self.cloud();original=self.gate.read_bytes()
        with patch.dict(job.os.environ,{'FRED_API_KEY':'private-fixture'}),patch.object(job.requests,'get',side_effect=job.requests.ConnectionError('api_key=private-fixture')),patch.object(job.subprocess,'Popen') as launch:
            with self.assertRaises(ValueError) as error:job.start(self.root)
            self.assertNotIn('private-fixture',str(error.exception));launch.assert_not_called()
        self.assertEqual(self.gate.read_bytes(),original)

    def test_cloud_preflight_allows_verified_connection(self):
        self.cloud();response=Mock(status_code=200);response.json.return_value={'seriess':[{'id':'CPIAUCSL'}]}
        process=Mock(pid=321);process.poll.return_value=None
        with patch.dict(job.os.environ,{'FRED_API_KEY':'private-fixture'}),patch.object(job.requests,'get',return_value=response),patch.object(job.subprocess,'Popen',return_value=process):
            self.assertEqual(job.start(self.root)['status'],'queued')

    def seed(self):
        job.write(self.root,{'id':'a'*32,'status':'queued','pid':999999})

    def test_running_lock_prevents_a_second_process(self):
        self.seed()
        with (self.out/'update.lock').open('a') as lock,patch.object(job.subprocess,'Popen') as launch,patch.object(job,'alive',return_value=True):
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertEqual(job.start(self.root)['id'],'a'*32);launch.assert_not_called()

    def test_success_only_after_validation_with_phase_updates(self):
        self.seed();phases=[]
        def prepare(**kw):
            self.assertTrue(kw['refresh'])
            for phase in ('broker','kid','holdings','market_macro','validation'):
                kw['progress'](phase);phases.append(job.read(self.root)['phase'])
            return {'ready_for_frontend_planning':True,'generated_at':'2026-12-15T12:00:00Z','assets':[]}
        job.worker('a'*32,self.root,prepare_fn=prepare)
        state=job.status(self.root);self.assertEqual(state['status'],'succeeded')
        self.assertEqual(phases[-1],'validation');self.assertIn('verificati',state['message'])

    def test_provider_failure_never_exposes_secrets_or_leaves_ready_gate(self):
        self.seed()
        def fail(**kw):kw['progress']('kid');raise ValueError('https://provider.test?api_key=SECRET')
        with patch('traceback.print_exc'):job.worker('a'*32,self.root,prepare_fn=fail)
        state=job.status(self.root);self.assertEqual(state['status'],'failed')
        self.assertNotIn('SECRET',json.dumps(state));self.assertIn('KID',state['message'])
        self.assertFalse(json.loads(self.gate.read_text())['ready_for_frontend_planning'])

    def test_remaining_invalid_assets_and_wrong_job_token(self):
        self.seed();prepare=Mock(return_value={'ready_for_frontend_planning':False,'assets':[{'ticker':'BAD','blocking_reasons':['KID_NON_VERIFICATO']}]})
        job.worker('wrong',self.root,prepare_fn=prepare);prepare.assert_not_called()
        job.worker('a'*32,self.root,prepare_fn=prepare)
        state=job.status(self.root);self.assertEqual(state['status'],'failed')
        self.assertEqual(state['problems'][0]['ticker'],'BAD')

    def test_dead_process_is_reported_as_interrupted(self):
        self.seed()
        with patch.object(job,'alive',return_value=False):self.assertEqual(job.status(self.root)['status'],'failed')


if __name__=='__main__':unittest.main()
