import copy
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
