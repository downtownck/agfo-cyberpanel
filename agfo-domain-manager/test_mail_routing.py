import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import mail_routing as routing


class MailRoutingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'state'
        self.root.mkdir(mode=0o700)
        self.name = 'mail.example.test'
        self.account = 'first@' + self.name
        self.job_id = 'a' * 16
        self.clock = 5000.0
        self.events = []
        self.settings = {'role': 'netcup', 'pending_domains': [], 'dkim_supported': True}
        self.remote_settings = {'role': 'hetzner', 'mail_host': 'mail.hetzner.example.test',
                                'server_ipv4': '198.51.100.25', 'dkim_supported': True}
        self.capability = {'server': 'hetzner', 'supported': True, 'checked_at': 10,
                           'signer': 'opendkim', 'keytable': '/etc/opendkim/KeyTable'}
        self.inventory = {'server': 'hetzner', 'domains': [
            {'domain': self.name, 'registered': True, 'mailbox_count': 0, 'signer_present': False}]}
        self.local_inventory = {'domain': self.name, 'registered': False,
                                'mailbox_count': 0, 'signer_present': False}
        self.checks = [{'name': name, 'ok': True, 'reason': 'doğrulandı'}
                       for name in ('spf', 'dkim', 'dmarc', 'mx', 'ptr', 'ns2')]
        self.old_rr = {'owner': 's2025._domainkey.' + self.name, 'type': 'TXT',
                       'ttl': 3600, 'content': '"v=DKIM1; p=OLD"'}
        self.records = [{'owner': self.name, 'type': 'MX', 'ttl': 3600,
                         'content': '10 mail.hetzner.example.test.'}]
        self.remote_plan = {'domain': self.name, 'account': self.account, 'profile': 'self-hosted',
                            'operation': 'apply', 'selector': 's2026', 'fingerprint': 'remote-fingerprint',
                            'dns_mode': 'external', 'dns_zone': self.name,
                            'verification_servers': ['ns1.example.test', 'ns2.example.test'],
                            'records': copy.deepcopy(self.records), 'external_records': copy.deepcopy(self.records),
                            'settings': copy.deepcopy(self.remote_settings), 'warnings': [],
                            'steps': [{'id': step, 'label': step} for step in routing.STEPS],
                            'snapshot': {'registry': {}, 'zone': {'records': []}}}
        self.dns_plan = {'domain': self.name, 'kind': 'primary-mail-dns', 'profile': 'self-hosted',
                         'dns_mode': 'local-primary', 'dns_zone': self.name,
                         'verification_servers': ['ns1.example.test', 'ns2.example.test'],
                         'records': copy.deepcopy(self.records), 'external_records': [],
                         'fingerprint': 'primary-fingerprint', 'warnings': [],
                         'snapshot': {'zone': {'records': [copy.deepcopy(self.old_rr)]}}}
        self.remote_state = {'job_id': self.job_id}
        self.remote_record = {'domain': self.name, 'account': self.account, 'selector': 's2026',
                              'public_key': 'isolated-public-key', 'profile': 'self-hosted',
                              'dns_mode': 'external', 'dns_zone': self.name,
                              'checks': copy.deepcopy(self.checks), 'ready': True, 'status': 'ready',
                              'managed': True, 'monitor_only': False, 'can_reapply': True,
                              'updated_at': self.clock - 10, 'checked_at': self.clock - 10,
                              'local_signature': {'ok': True}, 'drift': {'ok': True, 'reason': 'eşleşiyor'},
                              'retired_keys': [{'selector': 's2025', 'delete_after': 1,
                                               'records': [], 'dns_mode': 'external'}]}
        self.remote_health = {'ok': True, 'checks': [{'name': 'postfix', 'ok': True}]}
        self.central_health = {'ok': True, 'checks': [{'name': 'pdns', 'ok': True}]}
        self.audit_report = {'domains': [copy.deepcopy(self.remote_record)], 'retirement': [],
                             'updated_at': '2026-01-01T00:00:00+00:00'}
        self.local_rows = []
        self.secret = {'account': self.account, 'password': 'isolated-private-passphrase-123'}
        self.secret['receipt'] = routing._hash(dict(self.secret, job_id=self.job_id))
        self.acked = False
        self.ack_failures = 0
        self.patcher(routing.mail_config, 'ROOT_UID', os.geteuid())
        self.patcher(routing.mail_config, 'server_role', return_value='netcup')
        self.patcher(routing.mail_config, 'settings', side_effect=lambda *a, **k: copy.deepcopy(self.settings))
        self.patcher(routing.mail_config, 'public_settings', side_effect=lambda *a, **k: copy.deepcopy(self.settings))
        self.patcher(routing, '_local_inventory', side_effect=lambda *a, **k: copy.deepcopy(self.local_inventory))
        self.patcher(routing.ssh_transport, 'transport_fingerprint', return_value='transport-fingerprint')
        self.patcher(routing.time, 'time', side_effect=lambda: self.clock)
        self.rpc = self.patcher(routing.mail_remote, 'call', side_effect=self.remote_call)
        self.primary_preview = self.patcher(routing.engine, 'preview_primary_dns',
                                             side_effect=lambda *a, **k: copy.deepcopy(self.dns_plan))
        self.primary_validate = self.patcher(routing.engine, 'validate_primary_dns', return_value={'ok': True})
        self.primary_execute = self.patcher(routing.engine, 'execute_primary_dns', side_effect=self.execute_dns)
        self.primary_verify = self.patcher(routing.engine, 'verify_primary_dns', side_effect=self.verify_dns)
        self.primary_rollback = self.patcher(routing.engine, 'rollback_primary_dns', return_value={'ok': True, 'state': 'rolled-back'})
        self.local_health = self.patcher(routing.engine, 'health_check', side_effect=lambda *a, **k: copy.deepcopy(self.central_health))
        self.patcher(routing.mail_monitor, 'status', side_effect=lambda **k: copy.deepcopy(self.local_rows))
        self.patcher(routing.mail_monitor, 'audit', return_value={'domains': [], 'retirement': []})

    def patcher(self, obj, name, *args, **kwargs):
        patcher = patch.object(obj, name, *args, **kwargs)
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def plan(self, **values):
        data = {'domain': self.name, 'account': self.account, 'profile': 'self-hosted', 'server': 'hetzner'}
        data.update(values)
        return routing.preview(data, root=self.root)

    def remote_call(self, action, data=None, root=None, **kwargs):
        data = data or {}
        self.events.append('rpc:' + action + (':' + data.get('step_id', '') if action == 'step' else ''))
        if action == 'capabilities':
            value = copy.deepcopy(self.capability)
            value['checked_at'] = self.clock
            return value
        if action == 'inventory':
            return copy.deepcopy(self.inventory)
        if action == 'config':
            return copy.deepcopy(self.remote_settings)
        if action == 'preview':
            return copy.deepcopy(self.remote_plan)
        if action == 'health':
            return copy.deepcopy(self.remote_health)
        if action == 'audit':
            return copy.deepcopy(self.audit_report)
        if action == 'inspect':
            return copy.deepcopy(self.remote_record)
        if action == 'step':
            step = data['step_id']
            result = {'ok': True, 'state': 'completed', 'message': step}
            if step == 'dkim_key':
                self.remote_state['public_key'] = 'isolated-public-key'
            if step == 'mail_account':
                self.remote_state['account_created'] = True
                result['credential_available'] = True
            if step == 'result':
                self.remote_state.update(copy.deepcopy(data.get('central', {})))
                result.update(domain=self.name, checks=copy.deepcopy(self.checks), ready=True,
                              updated_at=self.clock, records=copy.deepcopy(data['central']['records']))
                self.remote_state['result'] = copy.deepcopy(result)
                self.remote_record['updated_at'] = self.clock
            return {'state': copy.deepcopy(self.remote_state), 'result': result}
        if action == 'rollback':
            return {'state': copy.deepcopy(self.remote_state), 'result': {'ok': True, 'state': 'rolled-back'}}
        if action == 'credential':
            if data['operation'] == 'read':
                if self.acked:
                    raise routing.mail_remote.RemoteError('already delivered')
                return copy.deepcopy(self.secret)
            # This assertion checks the actual on-disk cache before remote deletion.
            paths = [self.root / 'mail-secrets' / (self.job_id + suffix)
                     for suffix in ('.json', '.delivered.json')]
            files = [path for path in paths if path.exists()]
            self.assertTrue(files, 'remote ACK preceded local private persistence')
            cached = json.loads(files[0].read_text())
            self.assertEqual(cached, self.secret)
            self.assertEqual(files[0].stat().st_mode & 0o777, 0o600)
            self.assertEqual(data['receipt'], self.secret['receipt'])
            self.acked = True
            if self.ack_failures:
                self.ack_failures -= 1
                raise routing.mail_remote.RemoteError('lost ACK response')
            return {'acknowledged': True}
        raise AssertionError('unexpected RPC action: ' + action)

    def execute_dns(self, plan, key, state, root=None, checkpoint=None):
        self.events.append('dns:write')
        self.assertEqual(key, 'isolated-public-key')
        state.update(public_key=key, records=copy.deepcopy(self.records), external_records=[], dns_published=True)
        if checkpoint:
            checkpoint(state)
        return {'ok': True, 'state': 'completed', 'records': copy.deepcopy(self.records)}

    def verify_dns(self, plan, key, state, root=None, checkpoint=None):
        self.events.append('dns:verify')
        state.update(propagation=[{'server': 'ns1', 'dkim': True}, {'server': 'ns2', 'dkim': True}],
                     ns2={'ok': True, 'reason': 'eşleşiyor'}, records=copy.deepcopy(self.records))
        if checkpoint:
            checkpoint(state)
        return {'ok': True, 'state': 'completed', 'ns2': copy.deepcopy(state['ns2'])}

    def mirrored(self):
        record = copy.deepcopy(self.remote_record)
        record.update(server='hetzner', dns_server='netcup', dns_mode='local-primary',
                      dns_plan=copy.deepcopy(self.dns_plan), records=copy.deepcopy(self.records),
                      verification_servers=['ns1.example.test', 'ns2.example.test'])
        record['retired_keys'][0].update(records=[copy.deepcopy(self.old_rr)], dns_mode='local-primary')
        routing.write_registry(record, root=self.root)
        return record

    def test_local_target_uses_original_engine_only(self):
        local = dict(self.remote_plan, dns_mode='local-primary')
        with patch.object(routing.engine, 'preview', return_value=local) as preview, \
                patch.object(routing.engine, 'execute_step', return_value={'ok': True}) as step:
            plan = self.plan(server='netcup')
            state = {'job_id': self.job_id}
            routing.execute_step(plan, 'dkim_key', state, root=self.root)
        self.assertEqual(plan['server'], 'netcup')
        self.assertNotIn('server', preview.call_args[0][0])
        step.assert_called_once_with(plan, 'dkim_key', state, root=self.root, checkpoint=None)
        self.rpc.assert_not_called()

    def test_full_remote_flow_routes_dns_locally_and_signer_remotely(self):
        plan = self.plan()
        state = {'job_id': self.job_id}
        saved = []
        for step in routing.STEPS:
            result = routing.execute_step(plan, step, state, root=self.root,
                                          checkpoint=lambda value: saved.append(copy.deepcopy(value)))
        self.assertTrue(result['ready'])
        self.primary_execute.assert_called_once()
        self.primary_verify.assert_called_once()
        remote_steps = [call[0][1]['step_id'] for call in self.rpc.call_args_list if call[0][0] == 'step']
        self.assertEqual(remote_steps, [step for step in routing.STEPS if step != 'propagation'])
        self.assertLess(self.events.index('rpc:step:dns_records'), self.events.index('dns:write'))
        self.assertLess(self.events.index('dns:write'), self.events.index('rpc:step:mail_account'))
        final_call = next(call for call in reversed(self.rpc.call_args_list) if call[0][0] == 'step')
        self.assertTrue(final_call[0][1]['central']['ns2']['ok'])
        self.assertNotIn(self.secret['password'], json.dumps(saved))
        self.assertTrue(state['central_dns_state']['dns_published'])
        self.assertEqual(state['remote_state']['public_key'], 'isolated-public-key')

    def test_auto_prefers_existing_mail_owner_over_other_registration(self):
        self.local_inventory['registered'] = True
        self.inventory['domains'][0]['mailbox_count'] = 3
        self.assertEqual(routing.resolve_server({'domain': self.name}, self.root), 'hetzner')

    def test_auto_ambiguous_or_missing_domains_fail_closed(self):
        self.local_inventory['registered'] = True
        with self.assertRaisesRegex(routing.MailError, 'belirsiz'):
            self.plan(server='auto')
        self.local_inventory['registered'] = False
        self.inventory['domains'][0]['registered'] = False
        with self.assertRaisesRegex(routing.MailError, 'bulunamadı'):
            self.plan(server='auto')

    def test_auto_two_existing_mail_owners_never_guesses(self):
        self.local_inventory['signer_present'] = True
        self.inventory['domains'][0]['mailbox_count'] = 2
        with self.assertRaisesRegex(routing.MailError, 'belirsiz'):
            self.plan(server='auto')

    def test_no_mail_auto_uses_primary_without_remote_inventory(self):
        self.assertEqual(routing.resolve_server({'domain': self.name, 'profile': 'none'}, self.root), 'netcup')
        self.rpc.assert_not_called()

    def test_pending_domain_blocks_before_any_remote_call(self):
        self.settings['pending_domains'] = [self.name]
        for server in ('auto', 'netcup', 'hetzner'):
            with self.subTest(server=server), self.assertRaisesRegex(routing.MailError, 'kararını bekliyor'):
                self.plan(server=server)
        self.rpc.assert_not_called()
        self.primary_preview.assert_not_called()

    def test_primary_protected_domain_error_is_not_bypassed(self):
        self.primary_preview.side_effect = routing.MailError('Sunucu kimliği alan adında Mail yok profili uygulanamaz')
        with self.assertRaisesRegex(routing.MailError, 'Sunucu kimliği'):
            self.plan(profile='none', account='')
        self.primary_execute.assert_not_called()
        self.assertFalse(any(call[0][0] == 'step' for call in self.rpc.call_args_list))

    def test_a8_unsupported_signer_stops_before_remote_preview(self):
        self.capability.update(supported=False, reason='İmzalayıcı yapısı incelenmeli')
        with self.assertRaisesRegex(routing.MailError, 'incelenmeli'):
            self.plan()
        self.assertFalse(any(call[0][0] == 'preview' for call in self.rpc.call_args_list))

    def test_preflight_rejects_stale_primary_before_remote_mutation(self):
        plan = self.plan()
        self.primary_validate.side_effect = routing.MailError('DNS planı değişti')
        with self.assertRaisesRegex(routing.MailError, 'DNS planı'):
            routing.execute_step(plan, 'preflight', {'job_id': self.job_id}, root=self.root)
        self.assertFalse(any(call[0][0] == 'step' for call in self.rpc.call_args_list))

    def test_changed_transport_or_signer_capability_stops_remote_effects(self):
        plan = self.plan()
        self.capability['keytable'] = '/different/KeyTable'
        with self.assertRaisesRegex(routing.MailError, 'imzalayıcı yapısı'):
            routing.execute_step(plan, 'dkim_key', {'job_id': self.job_id}, root=self.root)
        with patch.object(routing.ssh_transport, 'transport_fingerprint', return_value='changed'):
            with self.assertRaisesRegex(routing.MailError, 'bağlantı kimliği'):
                routing.execute_step(plan, 'dkim_key', {'job_id': self.job_id}, root=self.root)
        self.assertFalse(any(call[0][0] == 'step' for call in self.rpc.call_args_list))

    def test_lost_reply_checkpoints_owned_remote_state_and_retry_uses_journal(self):
        plan = self.plan()
        state = {'job_id': self.job_id}
        saved = []
        recovered = {'job_id': self.job_id, 'public_key': 'isolated-public-key', 'key_created': True}
        with patch.object(routing.mail_remote, 'call', side_effect=routing.mail_remote.RemoteError('reply lost', recovered)):
            with self.assertRaises(routing.mail_remote.RemoteError):
                routing._remote_step(plan, 'dkim_key', state, self.root,
                                     lambda value: saved.append(copy.deepcopy(value)))
        self.assertEqual(saved[-1]['remote_state'], recovered)
        reply = {'state': recovered, 'result': {'ok': True}, 'replayed': True}
        with patch.object(routing.mail_remote, 'call', return_value=reply) as rpc:
            routing._remote_step(plan, 'dkim_key', state, self.root, None)
        self.assertNotIn('state', rpc.call_args[0][1])
        self.assertEqual(state['remote_state']['public_key'], 'isolated-public-key')

    def test_foreign_job_error_checkpoint_cannot_replace_current_state(self):
        plan = self.plan()
        state = {'job_id': self.job_id, 'remote_state': {'job_id': self.job_id, 'key_created': True}}
        original = copy.deepcopy(state)
        checkpoint = Mock()
        error = routing.mail_remote.RemoteError('wrong job', {'job_id': 'b' * 16, 'key_created': False})
        with patch.object(routing.mail_remote, 'call', side_effect=error):
            with self.assertRaisesRegex(routing.MailError, 'başka bir işe'):
                routing._remote_step(plan, 'dkim_key', state, self.root, checkpoint)
        self.assertEqual(state, original)
        checkpoint.assert_not_called()

    def test_credentials_are_durable_before_ack_and_ack_retry_never_rereads(self):
        plan = self.plan()
        state = {'job_id': self.job_id, 'remote_state': {'account_created': True}}
        self.ack_failures = 1
        with self.assertRaises(routing.mail_remote.RemoteError):
            routing._credentials(plan, state, self.root)
        routing._credentials(plan, state, self.root)
        operations = [call[0][1]['operation'] for call in self.rpc.call_args_list if call[0][0] == 'credential']
        self.assertEqual(operations, ['read', 'ack', 'ack'])
        self.assertNotIn(self.secret['password'], json.dumps(state))

    def test_bad_cached_or_delivered_credential_receipt_never_acknowledges(self):
        plan = self.plan()
        state = {'job_id': self.job_id, 'remote_state': {'account_created': True}}
        for suffix in ('.json', '.delivered.json'):
            with self.subTest(suffix=suffix):
                path = self.root / 'mail-secrets' / (self.job_id + suffix)
                routing.engine._write_json(path, dict(self.secret, password='different-private-passphrase'))
                self.rpc.reset_mock()
                with self.assertRaisesRegex(routing.MailError, 'bütünlüğü'):
                    routing._credentials(plan, state, self.root)
                self.rpc.assert_not_called()
                path.unlink()

    def test_invalid_new_credential_receipt_never_caches_or_acks(self):
        plan = self.plan()
        state = {'job_id': self.job_id, 'remote_state': {'account_created': True}}
        self.secret['receipt'] = '0' * 64
        with self.assertRaisesRegex(routing.MailError, 'bütünlüğü'):
            routing._credentials(plan, state, self.root)
        self.assertFalse((self.root / 'mail-secrets' / (self.job_id + '.json')).exists())
        operations = [call[0][1]['operation'] for call in self.rpc.call_args_list if call[0][0] == 'credential']
        self.assertEqual(operations, ['read'])

    def test_delivered_credential_recovery_only_repeats_verified_ack(self):
        plan = self.plan()
        state = {'job_id': self.job_id, 'remote_state': {'account_created': True}}
        routing.engine._write_json(self.root / 'mail-secrets' / (self.job_id + '.delivered.json'), self.secret)
        routing._credentials(plan, state, self.root)
        operations = [call[0][1]['operation'] for call in self.rpc.call_args_list if call[0][0] == 'credential']
        self.assertEqual(operations, ['ack'])

    def test_mirror_has_separate_owner_and_preserves_retirement_dns_snapshot(self):
        plan = self.plan()
        local = {'domain': self.name, 'selector': 'local-only', 'server': 'netcup'}
        routing.engine.write_registry(local, root=self.root)
        state = {'job_id': self.job_id}
        for step in routing.STEPS:
            routing.execute_step(plan, step, state, root=self.root)
        remote = routing.read_registry(self.name, root=self.root, server='hetzner')
        self.assertEqual(routing.engine.read_registry(self.name, root=self.root), local)
        self.assertEqual(remote['dns_mode'], 'local-primary')
        self.assertEqual(remote['retired_keys'][0]['records'], [self.old_rr])
        self.assertEqual(remote['retired_keys'][0]['dns_mode'], 'local-primary')
        self.assertIn('dns_plan', remote)

    def test_stale_or_unavailable_remote_card_is_red_with_visible_reason(self):
        record = self.mirrored()
        record['updated_at'] = 1
        routing.write_registry(record, root=self.root)
        status = routing.status(root=self.root)
        row = next(row for row in status['domains'] if row['server'] == 'hetzner')
        self.assertFalse(row['ready'])
        self.assertIn('güncel değil', row['warnings'][0])
        routing._store(self.root / 'mail-hetzner-status.json', {'checked_at': self.clock, 'error': 'SSH bağlantısı yok', 'domains': []})
        row = routing.status(root=self.root)['domains'][0]
        self.assertFalse(row['ready'])
        self.assertIn('SSH bağlantısı yok', row['warnings'])

    def test_new_completion_supersedes_old_server_error_without_hiding_other_old_rows(self):
        record = self.mirrored()
        record['updated_at'] = self.clock
        routing.write_registry(record, root=self.root)
        routing._store(self.root / 'mail-hetzner-status.json', {'checked_at': self.clock - 20, 'error': 'old SSH error', 'domains': []})
        routing._store(self.root / 'mail-hetzner-settings.json', {'updated_at': self.clock - 30, 'settings': self.remote_settings})
        status = routing.status(root=self.root)
        self.assertTrue(status['domains'][0]['ready'])
        self.assertTrue(status['servers']['hetzner']['available'])
        self.assertEqual(status['servers']['hetzner']['error'], '')

    def test_pending_policy_overrides_cached_remote_green_card(self):
        self.mirrored()
        self.settings['pending_domains'] = [self.name]
        row = routing.status(root=self.root)['domains'][0]
        self.assertEqual(row['status'], 'awaiting-decision')
        self.assertFalse(row['ready'])
        self.assertFalse(row['can_reapply'])
        self.assertFalse(row['can_rotate'])

    def test_health_requires_both_hosts_and_has_prefixed_checks(self):
        plan = self.plan()
        self.remote_health['ok'] = False
        self.remote_health['checks'][0]['ok'] = False
        result = routing.health_check(plan, root=self.root)
        self.assertFalse(result['ok'])
        self.assertEqual([check['name'] for check in result['checks']], ['Netcup · pdns', 'Hetzner · postfix'])
        self.assertEqual(self.local_health.call_args[0][0]['profile'], 'none')
        self.assertEqual(self.local_health.call_args[0][0]['dns_mode'], 'local-primary')
        self.remote_health['ok'] = True
        self.central_health['ok'] = False
        self.assertFalse(routing.health_check(plan, root=self.root)['ok'])

    def test_audit_sparse_failure_preserves_owned_snapshot_account_and_retired_rows(self):
        saved = self.mirrored()
        self.audit_report['domains'] = [{'domain': self.name, 'status': 'drift', 'ready': False,
                                         'reason': 'Anahtar okunamadı', 'checks': [], 'checked_at': self.clock}]
        with patch.object(routing.engine, 'retire_primary_dns', side_effect=AssertionError('unproven signer')):
            result = routing.audit(root=self.root)
        current = routing.read_registry(self.name, root=self.root, server='hetzner')
        for key in ('dns_plan', 'retired_keys', 'account', 'selector', 'public_key', 'records', 'verification_servers'):
            self.assertEqual(current[key], saved[key], key)
        self.assertFalse(current['ready'])
        self.assertIn('Anahtar okunamadı', current['warnings'])
        self.assertFalse(result['domains'][0]['ready'])

    def test_audit_uses_fresh_remote_inspector_for_central_retirement(self):
        saved = self.mirrored()
        self.audit_report['domains'][0]['checked_at'] = self.clock
        observed = []
        def retire(record, inspector, root=None, **kwargs):
            observed.append(inspector(record['domain']))
            updated = copy.deepcopy(record)
            updated['retired_keys'][0]['removed_at'] = self.clock
            return {'record': updated, 'results': [{'domain': self.name, 'state': 'removed'}]}
        with patch.object(routing.engine, 'retire_primary_dns', side_effect=retire) as retirement:
            result = routing.audit(root=self.root)
        retirement.assert_called_once()
        self.assertEqual(observed[0]['public_key'], saved['public_key'])
        self.assertEqual(result['retirement'][0]['state'], 'removed')
        current = routing.read_registry(self.name, root=self.root, server='hetzner')
        self.assertEqual(current['retired_keys'][0]['removed_at'], self.clock)
        self.assertEqual(current['dns_plan'], saved['dns_plan'])
        self.assertFalse((self.root / 'mail-domains' / (self.name + '.json')).exists())

    def test_remote_audit_error_preserves_mirror_and_shows_unavailable(self):
        saved = self.mirrored()
        original = self.remote_call
        def offline(action, *args, **kwargs):
            if action == 'audit':
                raise routing.mail_remote.RemoteError('SSH erişilemiyor')
            return original(action, *args, **kwargs)
        with patch.object(routing.mail_remote, 'call', side_effect=offline):
            result = routing.audit(root=self.root)
        current = routing.read_registry(self.name, root=self.root, server='hetzner')
        self.assertEqual(current, saved)
        self.assertFalse(result['domains'][0]['ready'])
        self.assertIn('SSH erişilemiyor', result['domains'][0]['warnings'])

    def test_rollback_pending_replication_never_claims_success(self):
        plan = self.plan()
        self.primary_rollback.return_value = {'ok': False, 'state': 'rollback-pending', 'pending': True}
        state = {'job_id': self.job_id}
        result = routing.rollback(plan, state, root=self.root)
        self.assertFalse(result['ok'])
        self.assertTrue(result['pending'])
        self.assertNotIn('doğrulandı', result['message'])

    def none_mirror(self):
        saved = self.mirrored()
        records = [{'owner': self.name, 'type': 'MX', 'ttl': 3600, 'content': '0 .'},
                   {'owner': self.name, 'type': 'TXT', 'ttl': 3600, 'content': '"v=spf1 -all"'},
                   {'owner': '_dmarc.' + self.name, 'type': 'TXT', 'ttl': 3600,
                    'content': '"v=DMARC1; p=reject"'}]
        saved.update(profile='none', account='', selector='', public_key='', records=records)
        saved['dns_plan'].update(profile='none', selector='', records=copy.deepcopy(records))
        routing.write_registry(saved, root=self.root)
        self.audit_report['domains'] = [copy.deepcopy(saved)]
        self.audit_report['domains'][0].pop('dns_plan')
        self.audit_report['domains'][0]['dns_mode'] = 'external'
        self.audit_report['domains'][0]['checked_at'] = self.clock
        values = [{'server': name, 'spf': True, 'dkim': True, 'dmarc': True, 'mx': True, 'serial': 12}
                  for name in ('ns1', 'ns2', 'google', 'cloudflare')]
        return saved, values

    def test_remote_none_profile_is_green_only_after_fresh_central_dns_match(self):
        saved, values = self.none_mirror()
        with patch.object(routing.engine, 'verify_records', return_value=values) as verify, \
                patch.object(routing.engine, 'retire_primary_dns', side_effect=AssertionError('none cannot retire')):
            result = routing.audit(root=self.root)
        verify.assert_called_once_with(saved['dns_plan'], {'records': saved['records'], 'public_key': ''})
        row = result['domains'][0]
        self.assertTrue(row['ready'])
        self.assertEqual(row['status'], 'ready')
        self.assertTrue(all(check['ok'] for check in row['checks']))
        self.assertFalse(row.get('drift'))
        self.assertEqual(result['retirement'], [])

    def test_remote_none_dns_mismatch_is_red_and_fresh_match_recovers(self):
        saved, values = self.none_mirror()
        stale = copy.deepcopy(values)
        stale[1]['serial'] = 11
        stale[2]['spf'] = False
        with patch.object(routing.engine, 'verify_records', side_effect=[stale, values]), \
                patch.object(routing.engine, 'retire_primary_dns', side_effect=AssertionError('none cannot retire')):
            first = routing.audit(root=self.root)['domains'][0]
            self.assertFalse(first['ready'])
            self.assertFalse(next(check['ok'] for check in first['checks'] if check['name'] == 'spf'))
            self.assertFalse(next(check['ok'] for check in first['checks'] if check['name'] == 'ns2'))
            self.assertTrue(next(check['ok'] for check in first['checks'] if check['name'] == 'dkim'))
            self.assertIn('Mail yok DNS kayıtları henüz eşleşmiyor', first['warnings'])
            second = routing.audit(root=self.root)['domains'][0]
        self.assertTrue(second['ready'])
        self.assertNotIn('Mail yok DNS kayıtları henüz eşleşmiyor', second.get('warnings', []))

    def test_remote_none_sparse_error_cannot_borrow_saved_identity_as_proof(self):
        saved, values = self.none_mirror()
        self.audit_report['domains'] = [{'domain': self.name, 'status': 'drift', 'ready': False,
                                         'reason': 'Uzak kayıt okunamadı', 'checks': []}]
        with patch.object(routing.engine, 'verify_records', side_effect=AssertionError('sparse row cannot verify')), \
                patch.object(routing.engine, 'retire_primary_dns', side_effect=AssertionError('none cannot retire')):
            result = routing.audit(root=self.root)
        self.assertFalse(result['domains'][0]['ready'])
        current = routing.read_registry(self.name, root=self.root, server='hetzner')
        self.assertEqual(current['dns_plan'], saved['dns_plan'])
        self.assertEqual(current['records'], saved['records'])
        self.assertEqual(current['retired_keys'], saved['retired_keys'])

    def test_remote_none_dns_read_failure_is_red_without_retirement(self):
        self.none_mirror()
        with patch.object(routing.engine, 'verify_records', side_effect=routing.MailError('DNS okunamadı')), \
                patch.object(routing.engine, 'retire_primary_dns', side_effect=AssertionError('none cannot retire')):
            result = routing.audit(root=self.root)
        row = result['domains'][0]
        self.assertFalse(row['ready'])
        self.assertFalse(next(check['ok'] for check in row['checks'] if check['name'] == 'ns2'))

    def test_milter_drift_with_same_key_never_green_or_retires_old_key(self):
        saved = self.mirrored()
        self.capability.update(supported=False, reason='Yerel gönderim imzalayıcıya bağlanmıyor')
        with patch.object(routing.engine, 'retire_primary_dns', side_effect=AssertionError('unsupported signer cannot retire')) as retire:
            result = routing.audit(root=self.root)
        row = result['domains'][0]
        self.assertFalse(row['ready'])
        self.assertEqual(row['status'], 'signer-review')
        self.assertFalse(row['can_reapply'])
        self.assertFalse(row['can_rotate'])
        self.assertIn(self.capability['reason'], row['warnings'])
        self.assertFalse(next(check['ok'] for check in row['checks'] if check['name'] == 'dkim'))
        current = routing.read_registry(self.name, root=self.root, server='hetzner')
        self.assertEqual(current['public_key'], saved['public_key'])
        self.assertEqual(current['retired_keys'], saved['retired_keys'])
        self.assertEqual(current['dns_plan'], saved['dns_plan'])
        retire.assert_not_called()

    def test_unsupported_newly_adopted_signer_is_review_even_without_mirror(self):
        self.capability.update(supported=False, reason='İmzalayıcı soketi eşleşmiyor')
        self.audit_report['domains'][0].update(monitor_only=True, managed=False, status='monitored')
        with patch.object(routing.engine, 'retire_primary_dns', side_effect=AssertionError('unsupported signer cannot retire')):
            row = routing.audit(root=self.root)['domains'][0]
        self.assertFalse(row['ready'])
        self.assertEqual(row['status'], 'signer-review')
        self.assertFalse(row['can_reapply'])
        self.assertFalse(row['can_rotate'])
        self.assertIn(self.capability['reason'], row['warnings'])

    def test_null_mx_remains_independent_of_unsupported_milter(self):
        self.none_mirror()
        self.capability.update(supported=False, reason='İmzalayıcı soketi eşleşmiyor')
        values = [{'server': name, 'spf': True, 'dkim': True, 'dmarc': True, 'mx': True, 'serial': 12}
                  for name in ('ns1', 'ns2', 'google', 'cloudflare')]
        with patch.object(routing.engine, 'verify_records', return_value=values), \
                patch.object(routing.engine, 'retire_primary_dns', side_effect=AssertionError('none cannot retire')):
            row = routing.audit(root=self.root)['domains'][0]
        self.assertTrue(row['ready'])
        self.assertEqual(row['status'], 'ready')
        self.assertNotIn(self.capability['reason'], row.get('warnings', []))


if __name__ == '__main__':
    unittest.main()
