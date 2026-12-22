import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from src.operations import share_dashboard as share


class SharingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        (self.root/'.tools').mkdir();(self.root/'.tools/cloudflared').write_text('fixture');(self.root/'.tools/ngrok').write_text('fixture')

    def test_public_access_requires_explicit_opt_in(self):
        with patch.object(share,'spawn') as spawn:
            for emails in ([],['*@example.com'],['not-an-email']):
                with self.assertRaises(ValueError):share.start(self.root,emails=emails)
            spawn.assert_not_called()

    def test_protected_tunnel_reuses_local_app_without_owning_it(self):
        commands=[]
        def spawn(command,log,marker):
            commands.append(command)
            Path(log).write_text('https://protected-fixture.trycloudflare.com\nRegistered tunnel connection')
            return {'pid':12345,'marker':marker}
        with patch.object(share,'healthy',return_value=True),patch.object(share,'matches',side_effect=lambda item:bool(item)),patch.object(share,'spawn',side_effect=spawn):
            state=share.start(self.root,emails=['Alice@example.com','bob@example.com'])
            self.assertIsNone(state['app']);self.assertEqual(len(commands),1)
            self.assertEqual(commands[0][-4:],['--allowed-mail','alice@example.com','--allowed-mail','bob@example.com'])
            again=share.start(self.root,emails=['bob@example.com','alice@example.com'])
            self.assertEqual(state,again);self.assertEqual(len(commands),1)

    def test_explicit_public_tunnel_has_no_email_gate(self):
        def spawn(command,log,marker):
            self.assertNotIn('--allowed-mail',command)
            Path(log).write_text('https://public-fixture.trycloudflare.com\nRegistered tunnel connection')
            return {'pid':12345,'marker':marker}
        with patch.object(share,'healthy',return_value=True),patch.object(share,'matches',side_effect=lambda item:bool(item)),patch.object(share,'spawn',side_effect=spawn):
            state=share.start(self.root,public=True)
            self.assertTrue(state['public']);self.assertEqual(state['allowed_emails'],[])
        with self.assertRaises(ValueError):share.start(self.root,public=True,emails=['alice@example.com'])

    def ngrok_config(self, url=None):
        folder=self.root/'.local_share';folder.mkdir(exist_ok=True)
        share.write_private(folder/'ngrok.yml',{'version':'3','agent':{'authtoken':'fixture-secret'}})
        prefs={'provider':'ngrok'}
        if url:prefs['ngrok_url']=url
        share.write_private(folder/'settings.json',prefs)
        return folder

    def ngrok_spawn(self, commands):
        def spawn(command,log,marker):
            commands.append(command)
            Path(log).write_text(json.dumps({'msg':'started tunnel','url':'https://fixture.ngrok-free.app'})+'\n')
            return {'pid':12345,'marker':marker}
        return spawn

    def test_fixed_ngrok_url_survives_stop_and_restart(self):
        folder=self.ngrok_config();commands=[]
        with patch.object(share,'healthy',return_value=True),patch.object(share,'matches',side_effect=lambda item:bool(item)),patch.object(share,'spawn',side_effect=self.ngrok_spawn(commands)),patch.object(share.os,'killpg'):
            first=share.start(self.root,public=True)
            share.stop(self.root)
            self.assertEqual(share.status(self.root)['fixed_url'],first['url'])
            second=share.start(self.root,public=True)
            self.assertEqual(first['url'],second['url'])
            self.assertEqual(second['provider'],'ngrok')
            self.assertEqual(share.start(self.root,public=True),second)
        self.assertEqual(len(commands),2)
        self.assertTrue((folder/'ngrok.yml').exists())
        self.assertNotIn('fixture-secret',str(commands))
        self.assertIn('--inspect=false',commands[0])

    def test_ngrok_requires_public_and_config_before_stopping_existing_share(self):
        with patch.object(share,'terminate') as terminate,patch.object(share,'spawn') as spawn:
            with self.assertRaises(ValueError):share.start(self.root,public=True,provider='ngrok')
            with self.assertRaises(ValueError):share.start(self.root,emails=['a@example.com'],provider='ngrok')
            terminate.assert_not_called();spawn.assert_not_called()

    def test_changed_ngrok_domain_is_rejected_and_saved_address_preserved(self):
        folder=self.ngrok_config('https://original.ngrok-free.app')
        with patch.object(share,'healthy',return_value=True),patch.object(share,'matches',side_effect=lambda item:bool(item)),patch.object(share,'spawn',side_effect=self.ngrok_spawn([])),patch.object(share,'terminate') as terminate:
            with self.assertRaisesRegex(RuntimeError,'indirizzo diverso'):share.start(self.root,public=True)
            self.assertIsNone(share.load(folder)['tunnel'])
            self.assertEqual(share.read_json(folder/'settings.json')['ngrok_url'],'https://original.ngrok-free.app')
            terminate.assert_called_with({'pid':12345,'marker':str(self.root/'.tools/ngrok')})

    def test_setup_token_is_private_and_never_put_in_process_arguments(self):
        token='private-test-token'
        with patch.object(share.subprocess,'run') as run:
            run.return_value.returncode=0
            share.setup_ngrok(self.root,token=token)
            self.assertNotIn(token,str(run.call_args))
        folder=self.root/'.local_share'
        self.assertEqual((folder/'ngrok.yml').stat().st_mode & 0o777,0o600)
        self.assertEqual(folder.stat().st_mode & 0o777,0o700)
        self.assertNotIn(token,(folder/'settings.json').read_text())
        self.assertEqual(share.read_json(folder/'settings.json')['provider'],'ngrok')

    def test_failed_setup_restores_previous_config(self):
        folder=self.ngrok_config()
        original=share.read_json(folder/'ngrok.yml')
        with patch.object(share.subprocess,'run') as run:
            run.return_value.returncode=1
            with self.assertRaises(ValueError):share.setup_ngrok(self.root,token='invalid')
        self.assertEqual(share.read_json(folder/'ngrok.yml'),original)

    def test_ready_url_uses_only_ngrok_endpoint_start_events(self):
        self.assertIsNone(share.ready_url('ngrok',json.dumps({'msg':'documentation','url':'https://fixture.ngrok-free.app'})))
        self.assertIsNone(share.ready_url('ngrok',json.dumps({'msg':'started tunnel','url':'https://unexpected.example.com'})))
        self.assertEqual(share.ready_url('ngrok',json.dumps({'msg':'started tunnel','url':'https://fixture.ngrok-free.dev'})),'https://fixture.ngrok-free.dev')

    def test_failed_start_preserves_reused_owned_app(self):
        folder=self.ngrok_config()
        owned={'pid':22222,'marker':'owned-app'}
        share.save(folder,{'app':owned,'tunnel':None})
        with patch.object(share,'healthy',return_value=True),patch.object(share,'matches',side_effect=lambda item:bool(item)),patch.object(share,'spawn',side_effect=RuntimeError('offline')),patch.object(share,'terminate') as terminate:
            with self.assertRaises(RuntimeError):share.start(self.root,public=True)
        self.assertEqual(share.load(folder)['app'],owned)
        self.assertNotIn(unittest.mock.call(owned),terminate.call_args_list)

    def test_stop_cannot_kill_an_unrelated_reused_pid(self):
        with patch.object(share,'matches',return_value=False),patch.object(share.os,'killpg') as kill:
            share.terminate({'pid':1,'marker':'unrelated'})
            kill.assert_not_called()

    def test_stop_only_targets_owned_groups_and_clears_state(self):
        folder=self.root/'.local_share';folder.mkdir()
        share.save(folder,{'tunnel':{'pid':12345,'marker':'fixture'},'app':None})
        with patch.object(share,'matches',side_effect=lambda item:bool(item)),patch.object(share.os,'killpg') as kill:
            share.stop(self.root);kill.assert_called_once_with(12345,share.signal.SIGTERM)
        self.assertEqual(json.loads((folder/'state.json').read_text()),{})


if __name__=='__main__':unittest.main()
