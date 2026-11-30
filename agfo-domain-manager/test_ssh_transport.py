import copy
import contextlib
import io
import ipaddress
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import dns_sync
import mail_config
import panel_ops
import ssh_transport as transport


class TransportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.root.chmod(0o700)
        self.key = self.root / 'key'
        self.key.write_text('isolated fixture; never a working credential')
        self.key.chmod(0o600)
        self.peer = str(ipaddress.ip_address('100.64.0.0') + 17)
        self.machine = 'a' * 64
        self.config = {'role': 'netcup', 'peer': self.peer, 'key': str(self.key),
                       'remote_machine_id': self.machine, 'keep': {'unchanged': True}}
        self.save(self.config)
        for target, name, value in ((mail_config, 'ROOT_UID', os.geteuid()),
                                     (mail_config, 'server_role', Mock(return_value='netcup'))):
            mock = patch.object(target, name, value)
            mock.start(); self.addCleanup(mock.stop)

    def save(self, value):
        path = self.root / 'config.json'
        path.write_text(json.dumps(value)); path.chmod(0o600)

    def proof(self):
        return {'role': 'hetzner', 'machine': self.machine, 'tails': [self.peer]}

    def test_strict_tailscale_transport_and_no_remote_application_path(self):
        values = [subprocess.CompletedProcess([], 0, json.dumps(self.proof()), ''),
                  subprocess.CompletedProcess([], 0, '{"ok":true}', '')]
        with patch.object(transport.subprocess, 'run', side_effect=values) as run:
            self.assertEqual(transport.run_python('print(1)', 20, root=self.root), '{"ok":true}')
        self.assertEqual(run.call_count, 2)
        for args, kwargs in run.call_args_list:
            self.assertIn('StrictHostKeyChecking=yes', args[0])
            self.assertIn('UpdateHostKeys=no', args[0])
            self.assertIn('CheckHostIP=no', args[0])
            self.assertIn('BatchMode=yes', args[0])
            self.assertIn('root@' + self.peer, args[0])
            self.assertFalse(kwargs['shell'])
            self.assertNotIn('/opt/', ' '.join(args[0]))
        self.assertEqual(run.call_args.kwargs['input'], 'print(1)')

    def test_public_peer_is_never_connected(self):
        self.save(dict(self.config, peer='192.0.2.17'))
        with patch.object(transport.subprocess, 'run') as run, self.assertRaisesRegex(transport.TransportError, 'Tailscale'):
            transport.run_python('print(1)', 20, root=self.root)
        run.assert_not_called()

    def test_changed_machine_or_wrong_peer_stops_before_code(self):
        for proof in (dict(self.proof(), machine='b' * 64), dict(self.proof(), tails=[])):
            with self.subTest(proof=proof), patch.object(transport, '_invoke', return_value=json.dumps(proof)) as invoke:
                with self.assertRaises(transport.TransportError):
                    transport.run_python('UNREACHED', 20, root=self.root)
                invoke.assert_called_once_with(self.config, transport.IDENTITY_SOURCE, 35)

    def test_hetzner_cannot_be_central_caller(self):
        with patch.object(mail_config, 'server_role', return_value='hetzner'), \
             patch.object(transport, '_invoke') as invoke, self.assertRaises(transport.TransportError):
            transport.run_python('UNREACHED', 20, root=self.root)
        invoke.assert_not_called()

    def test_key_permissions_links_and_alias_are_rejected(self):
        self.key.chmod(0o644)
        with self.assertRaises(mail_config.ConfigError):
            transport.transport_fingerprint(root=self.root)
        self.key.chmod(0o600)
        linked = self.root / 'linked'
        linked.symlink_to(self.key)
        self.save(dict(self.config, key=str(linked)))
        with self.assertRaises(mail_config.ConfigError):
            transport.transport_fingerprint(root=self.root)
        self.save(dict(self.config, ssh_host_key_alias='alias -o Bad=option'))
        with self.assertRaises(transport.TransportError):
            transport.transport_fingerprint(root=self.root)

    def test_migration_uses_existing_public_host_key_alias_only_over_tailscale(self):
        previous = dict(self.config, peer='192.0.2.17')
        self.save(previous)
        inventory = {'Self': {'TailscaleIPs': []}, 'Peer': {'known': {
            'HostName': 'agfo-hetzner', 'TailscaleIPs': [self.peer]}}}
        writes = []
        def writer(path, data, mode):
            writes.append((path, data, mode))
            path.write_bytes(data); path.chmod(mode)
        with patch.object(mail_config, 'command', return_value=json.dumps(inventory)), \
             patch.object(transport, '_probe', return_value=self.proof()) as probe:
            self.assertTrue(transport.configure(root=self.root, writer=writer)['verified'])
        updated = json.loads((self.root / 'config.json').read_text())
        self.assertEqual(updated['peer'], self.peer)
        self.assertEqual(updated['ssh_host_key_alias'], '192.0.2.17')
        self.assertEqual(updated['keep'], previous['keep'])
        self.assertEqual(probe.call_args.args[0]['peer'], self.peer)
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0][2], 0o600)

    def test_unverified_or_silent_config_writer_never_reports_success(self):
        before = (self.root / 'config.json').read_bytes()
        with patch.object(transport, '_candidates', return_value=[self.peer]), \
             patch.object(transport, '_probe', side_effect=transport.TransportError('no proof')), \
             self.assertRaises(transport.TransportError):
            transport.configure(root=self.root)
        self.assertEqual((self.root / 'config.json').read_bytes(), before)
        with patch.object(transport, '_candidates', return_value=[self.peer]), \
             patch.object(transport, '_probe', return_value=self.proof()), \
             self.assertRaisesRegex(transport.TransportError, 'yazıldıktan'):
            transport.configure(root=self.root, writer=lambda *args: None)

    def test_tailnet_address_can_reuse_existing_ns2_host_key(self):
        before = (self.root / 'config.json').read_bytes()
        results = [transport._error('ssh-host-key-unknown'), self.proof()]
        with patch.object(transport, '_candidates', return_value=[self.peer]), \
             patch.object(transport, '_probe', side_effect=results) as probe:
            plan = transport.prepare(root=self.root)
            self.assertEqual((self.root / 'config.json').read_bytes(), before)
            transport.apply_prepared(plan, root=self.root)
        self.assertEqual([call.args[0]['ssh_host_key_alias'] for call in probe.call_args_list],
                         ['', 'ns2.agfocert.net'])
        self.assertEqual(json.loads((self.root / 'config.json').read_text())['ssh_host_key_alias'],
                         'ns2.agfocert.net')
        self.assertNotIn(self.peer, repr(plan))
        self.assertNotIn(str(self.key), repr(plan))

    def test_public_peer_can_reuse_already_known_tailscale_key(self):
        self.save(dict(self.config, peer='192.0.2.17'))
        results = [transport._error('ssh-host-key-unknown'), self.proof()]
        with patch.object(transport, '_candidates', return_value=[self.peer]), \
             patch.object(transport, '_probe', side_effect=results) as probe:
            transport.configure(root=self.root)
        self.assertEqual([call.args[0]['ssh_host_key_alias'] for call in probe.call_args_list],
                         ['192.0.2.17', ''])
        self.assertEqual({call.args[0]['peer'] for call in probe.call_args_list}, {self.peer})

    def test_explicit_alias_pin_does_not_try_other_known_names(self):
        self.save(dict(self.config, ssh_host_key_alias='pinned.example'))
        before = (self.root / 'config.json').read_bytes()
        with patch.object(transport, '_candidates', return_value=[self.peer]), \
             patch.object(transport, '_probe', side_effect=transport._error('ssh-host-key-unknown')) as probe:
            with self.assertRaises(transport.TransportError) as raised:
                transport.configure(root=self.root)
        self.assertEqual(raised.exception.code, 'ssh-host-key-unknown')
        probe.assert_called_once()
        self.assertEqual(probe.call_args.args[0]['ssh_host_key_alias'], 'pinned.example')
        self.assertEqual((self.root / 'config.json').read_bytes(), before)

    def test_alias_lookup_stops_on_changed_key_identity_auth_or_network_failure(self):
        before = (self.root / 'config.json').read_bytes()
        for code in ('ssh-host-key-changed', 'ssh-host-key-revoked', 'ssh-host-key-check',
                     'identity-changed', 'identity-tail', 'identity-dns', 'identity-machine',
                     'ssh-auth', 'ssh-timeout', 'ssh-refused', 'remote-python'):
            with self.subTest(code=code), \
                 patch.object(transport, '_candidates', return_value=[self.peer]), \
                 patch.object(transport, '_probe', side_effect=transport._error(code)) as probe:
                with self.assertRaises(transport.TransportError) as raised:
                    transport.configure(root=self.root)
                self.assertEqual(raised.exception.code, code)
                probe.assert_called_once()
                self.assertEqual((self.root / 'config.json').read_bytes(), before)

    def test_unknown_key_fallback_still_validates_actual_machine(self):
        changed = dict(self.proof(), machine='b' * 64)
        results = [transport._error('ssh-host-key-unknown'), json.dumps(changed)]
        before = (self.root / 'config.json').read_bytes()
        with patch.object(transport, '_candidates', return_value=[self.peer]), \
             patch.object(transport, '_invoke', side_effect=results) as invoke:
            with self.assertRaises(transport.TransportError) as raised:
                transport.configure(root=self.root)
        self.assertEqual(raised.exception.code, 'identity-changed')
        self.assertEqual(invoke.call_count, 2)
        self.assertEqual((self.root / 'config.json').read_bytes(), before)

    def test_realistic_ssh_failures_have_specific_sanitized_messages(self):
        samples = {
            'ssh-host-key-unknown': 'No ED25519 host key is known for secret-host and you have requested strict checking.\nHost key verification failed.',
            'ssh-host-key-changed': '@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @\nOffending ED25519 key in /private/path:3\nHost key verification failed.',
            'ssh-host-key-revoked': 'WARNING: REVOKED HOST KEY DETECTED!\nHost key verification failed.',
            'ssh-host-key-check': 'Host key verification failed.',
            'ssh-auth': 'root@secret-host: Permission denied (publickey).',
            'ssh-private-key': 'Load key /private/path: invalid format',
            'ssh-timeout': 'ssh: connect to host secret-host port 22: Connection timed out',
            'ssh-refused': 'ssh: connect to host secret-host port 22: Connection refused',
            'ssh-route': 'ssh: connect to host secret-host port 22: No route to host',
            'ssh-closed': 'Connection closed by secret-host port 22',
            'ssh-failure': 'unknown error with secret-token and /private/path',
        }
        for expected, stderr in samples.items():
            with self.subTest(expected=expected), \
                 patch.object(transport.subprocess, 'run', return_value=
                              subprocess.CompletedProcess([], 255, '', stderr)) as run:
                with self.assertRaises(transport.TransportError) as raised:
                    transport._probe(self.config)
                self.assertEqual(raised.exception.code, expected)
                self.assertIn('[' + expected + ']', str(raised.exception))
                for private in ('secret-host', 'secret-token', '/private/path'):
                    self.assertNotIn(private, str(raised.exception))
                self.assertEqual(run.call_args.kwargs['env']['LC_ALL'], 'C')
                self.assertIn('StrictHostKeyChecking=yes', run.call_args.args[0])

    def test_timeout_and_missing_ssh_binary_keep_distinct_diagnostics(self):
        for error, expected in ((subprocess.TimeoutExpired(['ssh'], 35), 'ssh-timeout'),
                                (FileNotFoundError('private-path'), 'ssh-unavailable')):
            with self.subTest(expected=expected), \
                 patch.object(transport.subprocess, 'run', side_effect=error):
                with self.assertRaises(transport.TransportError) as raised:
                    transport._probe(self.config)
                self.assertEqual(raised.exception.code, expected)
                self.assertNotIn('private-path', str(raised.exception))

    def test_remote_python_and_identity_errors_are_allowlisted(self):
        cases = [(127, '', 'python3: command not found', 'remote-python')]
        cases += [(1, json.dumps({'error': code}), '', code) for code in transport.IDENTITY_ERRORS]
        cases += [(1, '{"error":"private-detail"}', 'private-error', 'ssh-failure'),
                  (1, '{"error":[]}', '', 'ssh-failure')]
        for returncode, stdout, stderr, expected in cases:
            with self.subTest(expected=expected), \
                 patch.object(transport.subprocess, 'run', return_value=
                              subprocess.CompletedProcess([], returncode, stdout, stderr)):
                with self.assertRaises(transport.TransportError) as raised:
                    transport._probe(self.config)
                self.assertEqual(raised.exception.code, expected)
                self.assertNotIn('private-', str(raised.exception))

    def test_malformed_identity_response_is_reported_without_echo(self):
        for text in ('private credential output', '[]', 'null', '{"tails":17}'):
            with self.subTest(text=text), patch.object(transport, '_invoke', return_value=text):
                with self.assertRaises(transport.TransportError) as raised:
                    transport._probe(self.config)
                self.assertIn(raised.exception.code, ('identity-response', 'identity-tail'))
                self.assertNotIn('private credential output', str(raised.exception))

    def test_prepared_proof_rejects_changed_config_bytes_key_or_root(self):
        original = (self.root / 'config.json').read_bytes()
        original_key = self.key.read_bytes()
        for alteration in ('config', 'key', 'root'):
            with self.subTest(alteration=alteration):
                (self.root / 'config.json').write_bytes(original)
                self.key.write_bytes(original_key)
                with patch.object(transport, '_candidates', return_value=[self.peer]), \
                     patch.object(transport, '_probe', return_value=self.proof()):
                    plan = transport.prepare(root=self.root)
                root = self.root
                if alteration == 'config':
                    (self.root / 'config.json').write_bytes(original + b'\n')
                elif alteration == 'key':
                    self.key.write_text('changed private fixture')
                else:
                    root = self.root / 'other'
                writer = Mock()
                with self.assertRaises(transport.TransportError) as raised:
                    transport.apply_prepared(plan, root=root, writer=writer)
                self.assertEqual(raised.exception.code, 'config-changed')
                writer.assert_not_called()

    def test_prepare_detects_config_change_during_remote_verification(self):
        def probe(candidate):
            self.save(dict(self.config, keep={'changed': True}))
            return self.proof()
        with patch.object(transport, '_candidates', return_value=[self.peer]), \
             patch.object(transport, '_probe', side_effect=probe):
            with self.assertRaises(transport.TransportError) as raised:
                transport.prepare(root=self.root)
        self.assertEqual(raised.exception.code, 'config-changed')

    def test_identity_payload_reports_each_read_only_validation_stage(self):
        local = [{'addr_info': [{'family': 'inet', 'local': '192.0.2.17'},
                               {'family': 'inet', 'local': self.peer}]}]
        cases = [
            (0, json.dumps(local), '192.0.2.17\n', '192.0.2.18\n', 'a' * 32, None),
            (1000, json.dumps(local), '', '', 'a' * 32, 'identity-root'),
            (0, 'malformed', '', '', 'a' * 32, 'identity-addresses'),
            (0, json.dumps(local), '', '192.0.2.18\n', 'a' * 32, 'identity-dns'),
            (0, json.dumps(local), '192.0.2.19\n', '192.0.2.18\n', 'a' * 32, 'identity-role'),
            (0, json.dumps(local), '192.0.2.17\n', '192.0.2.18\n', 'invalid', 'identity-machine'),
        ]
        for uid, addresses, second, first, machine, expected in cases:
            with self.subTest(expected=expected):
                values = [subprocess.CompletedProcess([], 0, text, '')
                          for text in (addresses, second, first)]
                output = io.StringIO()
                with patch('os.geteuid', return_value=uid), \
                     patch('subprocess.run', side_effect=values) as run, \
                     patch('pathlib.Path.read_text', return_value=machine), \
                     contextlib.redirect_stdout(output):
                    if expected:
                        with self.assertRaises(SystemExit):
                            exec(transport.IDENTITY_SOURCE, {})
                    else:
                        exec(transport.IDENTITY_SOURCE, {})
                result = json.loads(output.getvalue())
                if expected:
                    self.assertEqual(result, {'error': expected})
                else:
                    self.assertEqual(result['role'], 'hetzner')
                    self.assertEqual(result['tails'], [self.peer])
                for call in run.call_args_list:
                    self.assertFalse(call.kwargs['shell'])
                    self.assertIn(call.args[0][0], ('ip', 'dig'))

    def test_self_or_ambiguous_tailnet_peer_rejected(self):
        for inventory in ({'Self': {'TailscaleIPs': [self.peer]}, 'Peer': {'x': {
                'HostName': 'agfo-hetzner', 'TailscaleIPs': [self.peer]}}},
                {'Self': {}, 'Peer': {'x': {'HostName': 'unrelated', 'TailscaleIPs': ['100.64.0.19']}}}):
            with patch.object(mail_config, 'command', return_value=json.dumps(inventory)), \
                 self.assertRaises(transport.TransportError):
                transport._candidates(self.config)

    def test_fingerprint_changes_with_peer_key_or_alias_without_exposing_secret(self):
        first = transport.transport_fingerprint(root=self.root)
        self.key.write_text('different isolated credential fixture')
        second = transport.transport_fingerprint(root=self.root)
        self.assertNotEqual(first, second)
        self.save(dict(self.config, ssh_host_key_alias='ns2.agfocert.net'))
        self.assertNotEqual(second, transport.transport_fingerprint(root=self.root))
        self.assertRegex(first, r'^[0-9a-f]{64}$')

    def test_dns_payload_reuses_transport_and_never_installs_peer(self):
        with patch.object(transport, 'run_python', return_value='{"role":"hetzner"}') as run:
            self.assertEqual(dns_sync.ssh(self.peer, self.key, 'identity')['role'], 'hetzner')
        code, limit = run.call_args.args
        compile(code, '<dns-peer>', 'exec')
        self.assertEqual(run.call_args.kwargs['arguments'], (self.peer, 'identity'))
        self.assertEqual(run.call_args.kwargs['peer'], self.peer)
        self.assertNotIn('/opt/agfo-domain-manager/dns_sync.py', code)

    def test_web_inventory_uses_same_verified_transport(self):
        with patch.object(panel_ops, 'local_role', return_value='netcup'), \
             patch.object(transport, 'run_python', return_value='[]') as run:
            self.assertEqual(panel_ops.remote('inventory'), [])
        compile(run.call_args.args[0], '<web-peer>', 'exec')


if __name__ == '__main__':
    unittest.main()
