import copy
import fcntl
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import primary_dns as primary
import web_executor as web
import restore
from domain_manager import plan


class FreshZoneTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        os.chmod(self.root, 0o700)
        self.name = 'park.example.test'
        self.cfg = {'role': 'netcup', 'peer': '192.0.2.2', 'key': '/private/key', 'auto_acl': True}
        self.write_config()
        self.zone = None
        self.created_kind = 'NATIVE'
        self.snapshot = {'digest': 'a' * 64, 'serial': 123, 'ns': sorted(primary.dns.NS),
                         'signed': False, 'meta': {'OTHER-SETTING': ['retained'],
                                                   'ALLOW-AXFR-FROM': ['192.0.2.9'],
                                                   'ALSO-NOTIFY': ['192.0.2.9:5353']}}
        self.initial = copy.deepcopy(self.snapshot)
        self.calls = []
        self.creates = 0
        self.fail_once = None
        self.after_call = None
        self.running = 'primary=yes\ngmysql-password=never-print-this\n'
        self.served_serial = 123
        self.peer = {'role': 'hetzner', 'tail': '100.64.0.2'}
        self.start(patch.object(primary.dns, 'ROOT', self.root))
        self.start(patch.object(primary, '_require_root'))
        self.start(patch.object(primary, '_local_identity', return_value='100.64.0.1'))
        self.ssh = self.start(patch.object(primary.dns, 'ssh', side_effect=lambda *a: copy.deepcopy(self.peer)))
        self.start(patch.object(primary.dns, 'zones', side_effect=self.zones))
        self.start(patch.object(primary.dns, 'snapshot', side_effect=lambda n: copy.deepcopy(self.snapshot)))
        self.start(patch.object(primary.dns, 'call', side_effect=self.call))

    def start(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def write_config(self):
        path = self.root / 'config.json'
        path.write_text(json.dumps(self.cfg))
        os.chmod(path, 0o600)

    def zones(self):
        return {self.name: dict(self.zone)} if self.zone else {}

    def create(self):
        self.calls.append(('site-created', self.name))
        self.creates += 1
        self.zone = {'kind': self.created_kind, 'master': ''}

    def call(self, args):
        args = tuple(args)
        self.calls.append(args)
        if args == self.fail_once:
            self.fail_once = None
            raise primary.dns.Blocked('Injected command failure')
        if args == ('pdns_control', 'current-config', 'diff'):
            return self.running
        if args[0] == 'dig':
            return (';; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1\n;; flags: qr aa; QUERY: 1\n' +
                    self.name + '. 300 IN SOA ns1.agfocert.net. hostmaster.agfocert.net. ' +
                    str(self.served_serial) + ' 10800 3600 1209600 300\n')
        if args[:2] == ('pdnsutil', 'add-meta'):
            self.snapshot['meta'].setdefault(args[3], []).append(args[4])
        elif args[:2] == ('pdnsutil', 'set-meta'):
            self.snapshot['meta'][args[3]] = list(args[4:])
        elif args[:2] == ('pdnsutil', 'set-kind'):
            self.zone['kind'] = args[3].upper()
        elif args[:2] not in (('pdns_control', 'purge'), ('pdns_control', 'notify'), ('pdns_control', 'rediscover')):
            raise AssertionError('Unexpected command: ' + repr(args))
        if self.after_call:
            self.after_call(args)
        return ''

    def run_create(self):
        return primary.create_site(self.name, 'netcup', self.create)

    def test_new_zone_becomes_primary_and_notification_follows_purge(self):
        result = self.run_create()
        self.assertEqual(self.zone, {'kind': 'PRIMARY', 'master': ''})
        self.assertEqual(result['status'], 'primary-notified')
        self.assertFalse(result['replication_verified'])
        self.assertFalse(result['records_changed'])
        self.assertEqual(self.snapshot['digest'], self.initial['digest'])
        self.assertEqual(self.snapshot['ns'], self.initial['ns'])
        self.assertEqual(self.snapshot['meta']['OTHER-SETTING'], ['retained'])
        for key in ('ALLOW-AXFR-FROM', 'ALSO-NOTIFY'):
            self.assertEqual(self.snapshot['meta'][key], self.initial['meta'][key] + ['100.64.0.2'])
        self.assertEqual(self.calls[-3], ('pdns_control', 'purge', self.name + '$'))
        self.assertEqual(self.calls[-2][:4], ('dig', '@100.64.0.1', self.name, 'SOA'))
        self.assertEqual(self.calls[-1], ('pdns_control', 'notify', self.name))
        self.assertTrue(result['primary_configured'])
        self.assertTrue(result['notification_queued'])
        kind_index = self.calls.index(('pdnsutil', 'set-kind', self.name, 'primary'))
        self.assertEqual(self.calls[kind_index - 1], ('pdns_control', 'purge', self.name + '$'))
        saved = Path(result['backup'])
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(saved.read_text())['zone']['kind'], 'NATIVE')

    def test_existing_zone_is_never_retyped_or_created_over(self):
        self.zone = {'kind': 'NATIVE', 'master': ''}
        with self.assertRaisesRegex(primary.Blocked, 'Existing local DNS zone'):
            self.run_create()
        self.assertEqual(self.creates, 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.snapshot, self.initial)

    def test_preflight_is_read_only(self):
        context = primary.preflight_new_zone(self.name, 'netcup')
        self.assertTrue(context['managed'])
        self.assertEqual(self.creates, 0)
        self.assertEqual(self.calls, [('pdns_control', 'current-config', 'diff')])
        self.assertFalse((self.root / 'backups').exists())

    def test_running_primary_disabled_blocks_before_website_creation(self):
        for value in ('', '# primary=yes\n', 'primary=no\n', 'master=no\n', 'primary=yes\nprimary=no\n'):
            self.running = value
            with self.assertRaisesRegex(primary.Blocked, 'primary mode'):
                self.run_create()
        self.assertEqual(self.creates, 0)
        self.assertTrue(all(c == ('pdns_control', 'current-config', 'diff') for c in self.calls))

    def test_legacy_master_setting_supported_without_exposing_other_configuration(self):
        self.running = 'master=yes\ngmysql-password=never-print-this\n'
        context = primary.preflight_new_zone(self.name, 'netcup')
        self.assertTrue(context['managed'])
        self.assertNotIn('never-print-this', json.dumps(context))

    def test_wrong_peer_role_or_tailscale_address_blocks_before_creation(self):
        for peer in ({'role': 'netcup', 'tail': '100.64.0.2'},
                     {'role': 'hetzner', 'tail': '192.0.2.2'},
                     {'role': 'hetzner', 'tail': '100.64.0.1'}):
            self.peer = peer
            with self.assertRaises(primary.Blocked):
                self.run_create()
        self.assertEqual(self.creates, 0)

    def test_directnic_zone_stays_native_and_unnotified(self):
        self.name = 'agfocert.com'
        result = self.run_create()
        self.assertEqual(result['status'], 'external-authority')
        self.assertEqual(self.zone['kind'], 'NATIVE')
        self.ssh.assert_not_called()
        self.assertEqual(self.calls, [('site-created', self.name)])
        self.assertEqual(self.snapshot, self.initial)

    def test_configured_external_zone_stays_untouched(self):
        self.cfg['external_dns'] = {self.name: 'Existing external provider'}
        self.write_config()
        self.assertEqual(self.run_create()['status'], 'external-authority')
        self.assertEqual(self.calls, [('site-created', self.name)])

    def test_hetzner_hosting_does_not_create_another_primary(self):
        result = primary.create_site(self.name, 'hetzner', self.create)
        self.assertEqual(result['status'], 'hosting-only')
        self.assertEqual(self.zone['kind'], 'NATIVE')
        self.assertEqual(self.calls, [('site-created', self.name)])

    def test_unexpected_apex_ns_does_not_rewrite_records(self):
        self.snapshot['ns'] = ['ns1.external.test', 'ns2.external.test']
        with self.assertRaisesRegex(primary.Blocked, 'AGFO apex NS pair'):
            self.run_create()
        self.assertEqual(self.creates, 1)
        self.assertEqual(self.zone['kind'], 'NATIVE')
        self.assertFalse(any(c[0] == 'pdnsutil' for c in self.calls))
        self.assertEqual(self.snapshot['ns'], ['ns1.external.test', 'ns2.external.test'])

    def test_secondary_zone_created_unexpectedly_is_not_promoted(self):
        self.created_kind = 'SECONDARY'
        with self.assertRaisesRegex(primary.Blocked, 'expected local zone'):
            self.run_create()
        self.assertEqual(self.zone['kind'], 'SECONDARY')
        self.assertFalse(any(c[0] == 'pdnsutil' for c in self.calls))

    def test_dnssec_zone_is_retained_for_review(self):
        self.snapshot['signed'] = True
        with self.assertRaisesRegex(primary.Blocked, 'no DNSSEC'):
            self.run_create()
        self.assertFalse(any(c[0] == 'pdnsutil' for c in self.calls))

    def test_tsig_zone_is_retained_for_review(self):
        self.snapshot['meta']['TSIG-ALLOW-AXFR'] = ['existing-tsig']
        with self.assertRaisesRegex(primary.Blocked, 'TSIG zone'):
            self.run_create()
        self.assertFalse(any(c[0] == 'pdnsutil' for c in self.calls))

    def test_database_metadata_order_does_not_cause_false_rollback(self):
        self.snapshot['meta']['ALSO-NOTIFY'] = ['192.0.2.12', '192.0.2.11']
        def reorder(args):
            for key in ('ALLOW-AXFR-FROM', 'ALSO-NOTIFY'):
                self.snapshot['meta'][key].reverse()
        self.after_call = reorder
        result = self.run_create()
        self.assertEqual(result['status'], 'primary-notified')
        self.assertEqual(sorted(self.snapshot['meta']['ALSO-NOTIFY']),
                         ['100.64.0.2', '192.0.2.11', '192.0.2.12'])

    def test_existing_notify_and_exact_cidr_acl_are_not_duplicated(self):
        self.snapshot['meta']['ALLOW-AXFR-FROM'].append('100.64.0.2/32')
        self.snapshot['meta']['ALSO-NOTIFY'].append('100.64.0.2:53')
        self.created_kind = 'MASTER'
        self.run_create()
        self.assertFalse(any(c[0] == 'pdnsutil' for c in self.calls))
        self.assertEqual(self.zone['kind'], 'MASTER')

    def test_auto_acl_disabled_is_preserved(self):
        self.cfg['auto_acl'] = False
        self.write_config()
        with self.assertRaisesRegex(primary.Blocked, 'auto_acl is disabled'):
            self.run_create()
        self.assertFalse(any(c[0] == 'pdnsutil' for c in self.calls))
        self.assertEqual(self.zone['kind'], 'NATIVE')

    def test_metadata_command_failure_retains_before_backup_and_reports_partial_state(self):
        self.fail_once = ('pdnsutil', 'add-meta', self.name, 'ALSO-NOTIFY', '100.64.0.2')
        with self.assertRaisesRegex(primary.Blocked, 'settings retained for review; backup:'):
            self.run_create()
        self.assertEqual(self.zone['kind'], 'NATIVE')
        self.assertIn('100.64.0.2', self.snapshot['meta']['ALLOW-AXFR-FROM'])
        self.assertEqual(self.snapshot['meta']['ALSO-NOTIFY'], self.initial['meta']['ALSO-NOTIFY'])
        backup = next((self.root / 'backups').glob('*-primary-*.json'))
        self.assertEqual(json.loads(backup.read_text())['metadata'], primary._metadata(self.initial))
        self.assertNotIn(('pdns_control', 'notify', self.name), self.calls)
        self.assertFalse(any(c[:2] == ('pdnsutil', 'set-meta') for c in self.calls))

    def test_publication_purge_failure_retains_primary_and_never_sends_notify(self):
        self.created_kind = 'MASTER'  # Reach the shared final purge without an earlier promotion purge.
        self.fail_once = ('pdns_control', 'purge', self.name + '$')
        result = self.run_create()
        self.assertEqual(result['status'], 'primary-notification-pending')
        self.assertTrue(result['primary_configured'])
        self.assertFalse(result['notification_queued'])
        self.assertFalse(result['replication_verified'])
        self.assertEqual(self.zone['kind'], 'MASTER')
        self.assertIn('100.64.0.2', self.snapshot['meta']['ALSO-NOTIFY'])
        self.assertNotIn(('pdns_control', 'notify', self.name), self.calls)

    def test_notify_command_failure_retains_valid_primary_with_pending_result(self):
        self.fail_once = ('pdns_control', 'notify', self.name)
        result = self.run_create()
        self.assertEqual(result['status'], 'primary-notification-pending')
        self.assertTrue(result['primary_configured'])
        self.assertFalse(result['notification_queued'])
        self.assertEqual(self.creates, 1)
        self.assertEqual(self.zone['kind'], 'PRIMARY')
        self.assertIn('100.64.0.2', self.snapshot['meta']['ALSO-NOTIFY'])

    def test_stale_authoritative_serial_blocks_notify_but_retains_settings(self):
        self.served_serial = 122
        result = self.run_create()
        self.assertEqual(result['status'], 'primary-notification-pending')
        self.assertIn('SOA differs', result['warning'])
        self.assertEqual(self.zone['kind'], 'PRIMARY')
        self.assertNotIn(('pdns_control', 'notify', self.name), self.calls)

    def test_external_record_change_blocks_rollback_over_live_changes(self):
        def change(args):
            if args[:2] == ('pdnsutil', 'set-kind'):
                self.snapshot['digest'] = 'b' * 64
        self.after_call = change
        with self.assertRaisesRegex(primary.Blocked, 'settings retained for review'):
            self.run_create()
        self.assertEqual(self.snapshot['digest'], 'b' * 64)
        self.assertNotIn(('pdns_control', 'notify', self.name), self.calls)
        self.assertFalse(any(c[:2] == ('pdnsutil', 'set-meta') for c in self.calls))

    def test_external_metadata_addition_is_never_erased_by_failure_handling(self):
        def change(args):
            if args[:2] == ('pdnsutil', 'add-meta'):
                self.snapshot['meta']['ALSO-NOTIFY'].append('192.0.2.77')
        self.after_call = change
        with self.assertRaisesRegex(primary.Blocked, 'settings retained for review'):
            self.run_create()
        self.assertIn('192.0.2.77', self.snapshot['meta']['ALSO-NOTIFY'])
        self.assertFalse(any(c[:2] == ('pdnsutil', 'set-meta') for c in self.calls))

    def test_dns_lock_covers_create_and_configuration(self):
        locked = []
        original_create = self.create
        def create():
            with (self.root / 'dns.lock').open('a') as competing:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(competing, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked.append(True)
            original_create()
        self.create = create
        self.run_create()
        self.assertEqual(locked, [True])
        with (self.root / 'dns.lock').open('a') as released:
            fcntl.flock(released, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_existing_operation_prevents_partial_new_site(self):
        with (self.root / 'dns.lock').open('a') as competing:
            os.chmod(self.root / 'dns.lock', 0o600)
            fcntl.flock(competing, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(primary.Blocked, 'no website created'):
                self.run_create()
        self.assertEqual(self.creates, 0)

    def test_unsafe_config_is_rejected_before_site_creation(self):
        os.chmod(self.root / 'config.json', 0o644)
        with self.assertRaisesRegex(primary.Blocked, 'Unsafe private'):
            self.run_create()
        self.assertEqual(self.creates, 0)

    def web_files(self):
        home = self.root / 'homes'
        vhosts = self.root / 'vhosts'
        for folder in (home, vhosts, self.root / 'sites', self.root / 'backups'):
            folder.mkdir(mode=0o700, exist_ok=True)
        self.start(patch.object(web, 'STATE', self.root))
        self.start(patch.object(web, 'HOME', home))
        self.start(patch.object(web, 'VHOSTS', vhosts))
        self.start(patch.object(web, 'vhost_owner', return_value=(os.geteuid(), os.getegid())))
        self.start(patch.object(web, 'check_http'))
        # The service is root in production. Keep the real temp-file writes,
        # fsync/replace, backup and digest paths while omitting test chown.
        self.start(patch.object(web.os, 'fchown'))

        def write_site():
            target = home / self.name / 'public_html'
            target.mkdir(parents=True)
            (target / 'index.html').write_text('CyberPanel initial index')
            vdir = vhosts / self.name
            vdir.mkdir(parents=True)
            (vdir / 'vhost.conf').write_text('extUser fixture\nextGroup fixture\n')
            return target

        def command(args, timeout=90):
            if args == ['pdnsutil', 'list-all-zones']:
                return self.name if self.zone else ''
            if args[:2] == ['cyberpanel', 'createWebsite']:
                self.create()
                write_site()
                return '{"success":1,"errorMessage":"None"}'
            raise AssertionError('Unexpected website command: ' + repr(args))
        self.start(patch.object(web, 'command', side_effect=command))
        return write_site

    def test_real_fresh_web_flow_configures_primary_before_publishing_site(self):
        self.web_files()
        result = web.apply_web(plan(self.name, 'park', 'netcup'), 'netcup', True)
        self.assertTrue(result['ok'])
        self.assertEqual(result['dns_setup']['status'], 'primary-notified')
        self.assertEqual(self.creates, 1)
        self.assertEqual(self.zone['kind'], 'PRIMARY')
        self.assertIn('AGFO DOMAIN MANAGEMENT', (web.HOME / self.name / 'public_html' / 'index.html').read_text())
        self.assertEqual(json.loads(web.state_path(self.name).read_text())['domain'], self.name)
        self.assertLess(self.calls.index(('pdns_control', 'current-config', 'diff')),
                        self.calls.index(('site-created', self.name)))

    def test_real_web_flow_primary_disabled_never_calls_cyberpanel(self):
        self.web_files()
        self.running = 'primary=no'
        with self.assertRaisesRegex(web.Blocked, 'primary mode'):
            web.apply_web(plan(self.name, 'park', 'netcup'), 'netcup', True)
        self.assertEqual(self.creates, 0)
        self.assertFalse((web.HOME / self.name).exists())

    def test_real_existing_web_update_does_not_touch_dns(self):
        write_site = self.web_files()
        root = write_site()
        web.state_path(self.name).write_text(json.dumps({'domain': self.name, 'host': 'netcup',
                                                        'files': web.regular_files(root)}))
        self.zone = {'kind': 'NATIVE', 'master': ''}
        with patch.object(web, 'create_website') as creation:
            result = web.apply_web(plan(self.name, 'park', 'netcup'), 'netcup', True)
        self.assertTrue(result['ok'])
        creation.assert_not_called()
        self.ssh.assert_not_called()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.snapshot, self.initial)
        self.assertNotIn('dns_setup', result)

    def test_real_hetzner_web_flow_preserves_hosting_only_behavior(self):
        self.web_files()
        result = web.apply_web(plan(self.name, 'park', 'hetzner'), 'hetzner', True)
        self.assertTrue(result['ok'])
        self.assertEqual(result['dns_setup']['status'], 'hosting-only')
        self.assertEqual(self.zone['kind'], 'NATIVE')
        self.ssh.assert_not_called()
        self.assertEqual(self.calls, [('site-created', self.name)])

    def restore_to_creation(self):
        self.web_files()
        self.start(patch.object(restore, 'verify_bundle', return_value={'files': 1, 'tables': 1, 'packs': 1}))
        self.start(patch.object(restore.shutil, 'which', side_effect=lambda name: '/fixture/' + name))
        wp = Mock()
        wp.resolve.return_value = wp
        wp.stat.return_value = Mock(st_uid=0, st_mode=0o755)
        php = Mock()
        php.is_file.return_value = True
        real_path = restore.Path
        def path(value):
            if value == '/fixture/wp':
                return wp
            if str(value).startswith('/usr/local/lsws/lsphp'):
                return php
            return real_path(value)
        self.start(patch.object(restore, 'Path', side_effect=path))
        self.start(patch.object(restore.os, 'access', return_value=True))
        self.start(patch.object(restore, 'command', return_value=''))
        # Stop at the first filesystem-restore step. All preceding production
        # preflight, createWebsite and primary setup code runs normally.
        owned = self.start(patch.object(restore, 'owned_paths', side_effect=RuntimeError('stop after creation')))
        bundle = {'domain': self.name, 'server': 'netcup', 'manifest': {'php_version': '8.4.1'}}
        return bundle, owned

    def test_real_restore_flow_uses_same_fresh_primary_setup(self):
        bundle, owned = self.restore_to_creation()
        with self.assertRaisesRegex(RuntimeError, 'stop after creation'):
            restore.restore(self.root, bundle, 'netcup')
        owned.assert_called_once_with(self.name)
        self.assertEqual(self.creates, 1)
        self.assertEqual(self.zone['kind'], 'PRIMARY')
        self.assertEqual(self.calls[-1], ('pdns_control', 'notify', self.name))

    def test_real_restore_flow_stops_before_creation_on_dns_preflight_failure(self):
        bundle, owned = self.restore_to_creation()
        self.running = 'primary=no'
        with self.assertRaisesRegex(web.Blocked, 'primary mode'):
            restore.restore(self.root, bundle, 'netcup')
        owned.assert_not_called()
        self.assertEqual(self.creates, 0)


if __name__ == '__main__':
    unittest.main()


class CyberPanelDefaultNsTests(unittest.TestCase):
    def test_own_pair_replaced_with_agfo_pair(self):
        import primary_dns as p
        calls = []
        snaps = [{'serial': 2026113001, 'ns': ['ns1.agfocert.net', 'ns2.agfocert.net'], 'signed': False}]
        with patch.object(p.dns, "call", lambda a, *x, **k: calls.append(a) or ''), \
             patch.object(p.dns, "snapshot", lambda n: snaps[0]):
            r = p._adopt_cyberpanel_defaults('agfocert.tr', {'serial': 1, 'ns': ['ns1.agfocert.tr', 'ns2.agfocert.tr'], 'signed': False})
        self.assertTrue(p.dns.eligible(r))
        self.assertEqual(calls[1], ['pdnsutil', 'replace-rrset', 'agfocert.tr', '@', 'NS', '3600', 'ns1.agfocert.net.', 'ns2.agfocert.net.'])

    def test_foreign_or_signed_zone_untouched(self):
        import primary_dns as p
        with patch.object(p.dns, "call", side_effect=AssertionError('no change')):
            s = {'serial': 1, 'ns': ['ns1.other.net', 'ns2.other.net'], 'signed': False}
            self.assertIs(p._adopt_cyberpanel_defaults('agfocert.tr', s), s)
            s = {'serial': 1, 'ns': ['ns1.agfocert.tr', 'ns2.agfocert.tr'], 'signed': True}
            self.assertIs(p._adopt_cyberpanel_defaults('agfocert.tr', s), s)
