import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

import mail_remote as rpc


class PowerLoss(BaseException):
    pass


class MailRemoteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'ssh-mail'
        self.root.mkdir(mode=0o700)
        self.job_id = '1234567890abcdef'
        self.plan = {'domain': 'mail.example.test', 'account': 'first@mail.example.test',
                     'profile': 'self-hosted', 'fingerprint': 'a' * 64,
                     'settings': {'role': 'hetzner', 'dns_mode': 'external'},
                     'dns_mode': 'external', 'snapshot': {'zone': {'mode': 'external'}}}
        for mocker in (patch.object(rpc, 'ROOT_UID', os.geteuid()),
                       patch.object(rpc.mail_config, 'server_role', return_value='hetzner'),
                       patch.object(rpc, '_guard_signer')):
            mocker.start()
            self.addCleanup(mocker.stop)

    def request(self, action, data=None, source=None):
        return {'protocol': 1, 'target': 'hetzner', 'action': action,
                'source_fingerprint': source or 'b' * 64, 'data': data or {}}

    def step(self, name='preflight', **kwargs):
        data = {'job_id': self.job_id, 'plan': self.plan, 'step_id': name,
                'state': {'job_id': self.job_id}}
        data.update(kwargs)
        return rpc.worker(self.request('step', data), root=self.root)

    def execute(self, plan, step, state, root=None, checkpoint=None):
        state['preflight_done'] = True
        checkpoint(state)
        return {'ok': True, 'message': 'Tamamlandı', 'step': step}

    def receipt(self):
        return rpc._read(self.root / 'receipts' / (self.job_id + '.json'))

    def test_replay_after_lost_response_does_not_execute_twice(self):
        with patch.object(rpc.mail_template, 'execute_step', side_effect=self.execute) as execute:
            first = self.step()
            second = self.step()
        self.assertTrue(first['ok'], first)
        self.assertTrue(second['result']['replayed'])
        self.assertEqual(first['result']['result'], second['result']['result'])
        execute.assert_called_once()
        self.assertEqual((self.root / 'receipts' / (self.job_id + '.json')).stat().st_mode & 0o777, 0o600)

    def test_failed_receipt_readback_blocks_native_side_effect(self):
        with patch.object(rpc, '_read', return_value={'unexpected': 'different disk content'}), \
                patch.object(rpc.mail_template, 'execute_step') as execute:
            result = self.step()
        self.assertFalse(result['ok'])
        self.assertIn('yeniden okunarak', result['error'])
        execute.assert_not_called()

    def test_crash_checkpoint_overrides_stale_central_state(self):
        attempts = []
        def crash(plan, step, state, root=None, checkpoint=None):
            if not state.get('key_created'):
                attempts.append('key')
                state['key_created'] = True
                state['public_key'] = 'fixture-public-value'
                checkpoint(state)
                raise PowerLoss()
            self.assertEqual(state['public_key'], 'fixture-public-value')
            return {'ok': True}
        with patch.object(rpc.mail_template, 'execute_step', side_effect=crash):
            with self.assertRaises(PowerLoss):
                self.step('dkim_key')
            resumed = self.step('dkim_key', state={'job_id': self.job_id, 'key_created': False})
        self.assertTrue(resumed['ok'], resumed)
        self.assertEqual(attempts, ['key'])
        self.assertTrue(resumed['result']['state']['key_created'])

    def test_checkpoint_precedes_failure_and_error_contains_safe_state(self):
        def fail(plan, step, state, root=None, checkpoint=None):
            state['signer_restart_required'] = True
            checkpoint(state)
            raise rpc.mail_template.MailError('İmzalayıcı yeniden başlatılamadı')
        with patch.object(rpc.mail_template, 'execute_step', side_effect=fail):
            result = self.step('signer_tables')
        self.assertFalse(result['ok'])
        self.assertIn('İmzalayıcı', result['error'])
        self.assertTrue(result['state']['signer_restart_required'])
        self.assertEqual(self.receipt()['steps']['signer_tables']['state'], 'failed')

    def test_job_cannot_be_reused_for_another_plan_or_code(self):
        with patch.object(rpc.mail_template, 'execute_step', side_effect=self.execute) as execute:
            self.assertTrue(self.step()['ok'])
            self.plan['account'] = 'different@mail.example.test'
            self.assertFalse(self.step()['ok'])
            self.plan['account'] = 'first@mail.example.test'
            data = {'job_id': self.job_id, 'plan': self.plan, 'step_id': 'dkim_key'}
            changed = rpc.worker(self.request('step', data, source='c' * 64), root=self.root)
        self.assertFalse(changed['ok'])
        execute.assert_called_once()

    def test_secondary_dns_write_plan_rejected_before_engine(self):
        self.plan['dns_mode'] = 'local-primary'
        with patch.object(rpc.mail_template, 'execute_step') as execute:
            result = self.step('dns_records')
        self.assertFalse(result['ok'])
        self.assertIn('DNS yetkisi', result['error'])
        execute.assert_not_called()

    def test_unsupported_command_action_and_wrong_role_never_run(self):
        with patch.object(rpc.mail_template, 'execute_step') as execute:
            invalid = rpc.worker(self.request('command', {'argv': ['arbitrary']}), root=self.root)
            with patch.object(rpc.mail_config, 'server_role', return_value='netcup'):
                wrong = self.step()
        self.assertFalse(invalid['ok'])
        self.assertFalse(wrong['ok'])
        execute.assert_not_called()
        self.assertFalse((self.root / 'receipts').exists())

    def test_remote_config_is_effectively_external_without_mutating_saved_override(self):
        saved = {'role': 'hetzner', 'dns_mode': 'local-primary'}
        original = Mock(return_value=saved)
        def audit(root=None, retire=True):
            self.assertFalse(retire)
            self.assertEqual(rpc.mail_config.settings(root=root)['dns_mode'], 'external')
            return {'domains': []}
        with patch.object(rpc.mail_config, 'settings', original), \
                patch.object(rpc.mail_monitor, 'audit', side_effect=audit):
            result = rpc.worker(self.request('audit'), root=self.root)
            self.assertIs(rpc.mail_config.settings, original)
        self.assertTrue(result['ok'], result)
        self.assertEqual(saved['dns_mode'], 'local-primary')

    def test_only_central_dns_evidence_can_merge_into_result(self):
        with patch.object(rpc.mail_template, 'execute_step', side_effect=self.execute):
            self.step()
            denied = self.step('result', central={'key_created': False})
            allowed = self.step('result', central={'propagation': [{'dkim': True}],
                                                  'ns2': {'ok': True}, 'records': []})
        self.assertFalse(denied['ok'])
        self.assertTrue(allowed['ok'], allowed)
        self.assertEqual(allowed['result']['state']['ns2'], {'ok': True})

    def test_verification_epoch_rechecks_but_mutating_step_deduplicates(self):
        with patch.object(rpc.mail_template, 'execute_step', side_effect=self.execute) as execute:
            self.step('dkim_key')
            self.step('dkim_key', epoch=1)
            self.step('local_signature')
            self.step('local_signature')
            self.step('local_signature', epoch=1)
        self.assertEqual([call.args[1] for call in execute.call_args_list],
                         ['dkim_key', 'local_signature', 'local_signature'])

    def test_rollback_receipt_is_idempotent_and_blocks_reapply(self):
        with patch.object(rpc.mail_template, 'execute_step', side_effect=self.execute):
            self.step()
        with patch.object(rpc.mail_template, 'rollback', return_value={'ok': True}) as rollback:
            data = {'job_id': self.job_id, 'plan': self.plan}
            first = rpc.worker(self.request('rollback', data), root=self.root)
            repeated = rpc.worker(self.request('rollback', data), root=self.root)
        self.assertTrue(first['ok'])
        self.assertTrue(repeated['result']['replayed'])
        rollback.assert_called_once()
        self.assertFalse(self.step('dkim_key')['ok'])

    def test_credentials_retry_until_ack_but_never_enter_public_journal(self):
        with patch.object(rpc.mail_template, 'execute_step', side_effect=self.execute):
            self.step()
        path = self.root / 'receipts' / (self.job_id + '.json')
        record = self.receipt()
        record['state']['account_created'] = True
        rpc._write(path, record)
        folder = self.root / 'mail-secrets'
        folder.mkdir(mode=0o700)
        secret = {'account': self.plan['account'], 'password': 'fixture-password-private-only'}
        rpc._write(folder / (self.job_id + '.json'), secret)
        first = rpc.worker(self.request('credential', {'job_id': self.job_id}), root=self.root)
        repeated = rpc.worker(self.request('credential', {'job_id': self.job_id}), root=self.root)
        self.assertEqual(first['result'], repeated['result'])
        self.assertNotIn(secret['password'], path.read_text())
        wrong = rpc.worker(self.request('credential', {'job_id': self.job_id, 'operation': 'ack',
                                                       'receipt': '0' * 64}), root=self.root)
        self.assertFalse(wrong['ok'])
        ack = {'job_id': self.job_id, 'operation': 'ack', 'receipt': first['result']['receipt']}
        self.assertTrue(rpc.worker(self.request('credential', ack), root=self.root)['ok'])
        self.assertTrue(rpc.worker(self.request('credential', ack), root=self.root)['ok'])
        self.assertFalse((folder / (self.job_id + '.json')).exists())
        self.assertFalse(rpc.worker(self.request('credential', {'job_id': self.job_id}), root=self.root)['ok'])

    def test_credential_for_different_account_on_same_domain_is_rejected(self):
        with patch.object(rpc.mail_template, 'execute_step', side_effect=self.execute):
            self.step()
        path = self.root / 'receipts' / (self.job_id + '.json')
        record = self.receipt()
        record['state']['account_created'] = True
        rpc._write(path, record)
        folder = self.root / 'mail-secrets'
        folder.mkdir(mode=0o700)
        rpc._write(folder / (self.job_id + '.json'),
                   {'account': 'someone-else@mail.example.test', 'password': 'fixture-private-value'})
        result = rpc.worker(self.request('credential', {'job_id': self.job_id}), root=self.root)
        self.assertFalse(result['ok'])
        self.assertNotIn('fixture-private-value', json.dumps(result))

    def test_secret_values_and_symlinked_receipts_rejected(self):
        with patch.object(rpc.mail_template, 'execute_step') as execute:
            result = self.step(state={'password': 'must-not-be-logged'})
            folder = self.root / 'receipts'
            folder.mkdir(mode=0o700)
            outsider = self.root / 'outside.json'
            rpc._write(outsider, {'unrelated': True})
            (folder / (self.job_id + '.json')).symlink_to(outsider)
            linked = self.step()
        self.assertFalse(result['ok'])
        self.assertNotIn('must-not-be-logged', json.dumps(result))
        self.assertFalse(linked['ok'])
        execute.assert_not_called()

    def test_source_payload_uses_ephemeral_directory_and_cleans_after_worker(self):
        fake = ('from pathlib import Path\n'
                'def worker(request):\n'
                ' print("diagnostic must not corrupt JSON")\n'
                ' return {"ok":True,"result":{"folder":str(Path(__file__).parent),"action":request["action"]}}\n')
        with patch.object(rpc, 'sources', return_value={'mail_remote.py': fake}):
            source = rpc.payload('capabilities')
        result = subprocess.run([sys.executable, '-B', '-'], input=source, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        decoded = json.loads(result.stdout)
        self.assertTrue(decoded['temporary_sources_cleaned'])
        self.assertFalse(Path(decoded['result']['folder']).exists())
        self.assertNotIn('diagnostic', result.stdout)

    def test_canonical_templates_and_source_manifest_are_bounded(self):
        files = rpc.sources()
        self.assertEqual(files['templates/mail/self-hosted.json'], files['templates/mail/self-hosted.source.json'])
        self.assertIn('{server_ipv4}', files['templates/mail/self-hosted.json'])
        self.assertEqual(set(files), {name + '.py' for name in rpc.MODULES} |
                         {'templates/mail/' + profile + suffix for profile in ('self-hosted', 'none')
                          for suffix in ('.json', '.source.json')})
        with self.assertRaises(rpc.RemoteError):
            rpc.payload('shell')

    def test_client_preserves_safe_checkpoint_from_remote_failure(self):
        transport = types.SimpleNamespace(run_python=Mock(return_value=json.dumps({
            'ok': False, 'error': 'İmza doğrulanamadı', 'state': {'job_id': self.job_id, 'key_created': True}})))
        with patch.dict(sys.modules, {'ssh_transport': transport}), patch.object(rpc, 'payload', return_value='bounded-source'):
            with self.assertRaises(rpc.RemoteError) as failed:
                rpc.call('step', {}, root=self.root)
        self.assertTrue(failed.exception.state['key_created'])
        transport.run_python.assert_called_once_with('bounded-source', timeout=240, root=self.root)


class MailCapabilitiesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.root.chmod(0o700)
        self.config = self.root / 'opendkim.conf'
        self.config.write_text('Socket inet:8891@localhost\n', encoding='utf-8')
        self.config.chmod(0o600)
        self.settings = {'role': 'hetzner', 'dns_mode': 'external', 'signer': 'opendkim',
                         'dkim_supported': True, 'keytable': '/etc/opendkim/KeyTable',
                         'signingtable': '/etc/opendkim/SigningTable', 'key_root': '/etc/opendkim/keys'}
        self.values = {'smtpd_milters': 'inet:localhost:8891', 'non_smtpd_milters': '$smtpd_milters',
                       'queue_directory': '/var/spool/postfix'}
        def command(argv, timeout=10):
            if argv[0] == 'postconf':
                return self.values[argv[-1]]
            if argv == ['systemctl', 'is-active', 'opendkim']:
                return 'active'
            raise AssertionError(argv)
        for mocker in (patch.object(rpc, 'ROOT_UID', os.geteuid()),
                       patch.object(rpc.mail_config, 'ROOT_UID', os.geteuid()),
                       patch.object(rpc.mail_config, 'OPENDKIM', self.config),
                       patch.object(rpc.mail_config, 'settings', side_effect=lambda **kw: copy.deepcopy(self.settings)),
                       patch.object(rpc.mail_config, 'command', side_effect=command),
                       patch.object(rpc.mail_config, 'server_role', return_value='hetzner'),
                       patch.object(rpc.shutil, 'which', side_effect=lambda name: '/usr/sbin/' + name)):
            mocker.start()
            self.addCleanup(mocker.stop)

    def test_milter_route_and_active_signer_are_actual_supported_evidence(self):
        value = rpc._capabilities(self.root)
        self.assertTrue(value['supported'], value)
        self.assertTrue(value['local_milter_match'])
        self.assertTrue(value['opendkim_active'])
        self.assertTrue(rpc.HASH.fullmatch(value['milter_fingerprint']))
        self.assertNotIn('localhost', json.dumps(value))
        self.values['non_smtpd_milters'] = ''
        changed = rpc._capabilities(self.root)
        self.assertFalse(changed['supported'])
        self.assertIn('Yerel gönderimin', changed['reason'])
        self.assertNotEqual(value['milter_fingerprint'], changed['milter_fingerprint'])

    def test_unix_chroot_milter_route_matches_actual_queue_directory(self):
        self.config.write_text('Socket local:/var/spool/postfix/opendkim/opendkim.sock\n')
        self.values['non_smtpd_milters'] = 'unix:/opendkim/opendkim.sock'
        self.assertTrue(rpc._capabilities(self.root)['supported'])
        self.values['queue_directory'] = '/unrelated'
        self.assertFalse(rpc._capabilities(self.root)['supported'])

    def test_cached_preflight_cannot_bypass_changed_actual_signer(self):
        plan = {'domain': 'mail.example.test', 'profile': 'self-hosted', 'fingerprint': 'a' * 64,
                'settings': copy.deepcopy(self.settings), 'dns_mode': 'external',
                'snapshot': {'zone': {'mode': 'external'}}}
        request = {'protocol': 1, 'target': 'hetzner', 'source_fingerprint': 'b' * 64,
                   'action': 'step', 'data': {'job_id': 'a' * 16, 'plan': plan, 'step_id': 'preflight'}}
        with patch.object(rpc.mail_template, 'execute_step', return_value={'ok': True}) as execute:
            first = rpc.worker(request, root=self.root)
            self.assertTrue(first['ok'], first)
            self.settings['dkim_supported'] = False
            repeated = rpc.worker(request, root=self.root)
        self.assertFalse(repeated['ok'])
        execute.assert_called_once()

    def test_missing_tool_blocks_writes_and_changed_table_path_invalidates_plan(self):
        with patch.object(rpc.shutil, 'which', return_value=None):
            value = rpc._capabilities(self.root)
        self.assertFalse(value['supported'])
        self.assertIn('araçları eksik', value['reason'])
        plan = {'profile': 'self-hosted', 'settings': copy.deepcopy(self.settings)}
        self.settings['keytable'] = '/etc/opendkim/ChangedTable'
        with self.assertRaisesRegex(rpc.RemoteError, 'yeni plan'):
            rpc._guard_signer(plan, self.root)


if __name__ == '__main__':
    unittest.main()
