import contextlib
import fcntl
import io
import json
import os
import tempfile
import subprocess
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import mail_config
import mail_monitor as monitor
import mail_maintenance as maintenance
import mail_routing


class MailMonitorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name); self.root.chmod(0o700)
        value = {'role': 'netcup', 'dkim_supported': True,
                 'keytable': str(self.root / 'KeyTable'),
                 'pending_domains': ['agfocert.com', 'agfocert.es']}
        for target, name, replacement in ((mail_config, 'ROOT_UID', os.geteuid()),
                (mail_config, 'settings', Mock(return_value=value))):
            p = patch.object(target, name, replacement); p.start(); self.addCleanup(p.stop)

    def test_pending_domains_never_adopt_or_inspect_and_legacy_default_is_preserved(self):
        existing = {'domain': 'agfocert.net', 'profile': 'self-hosted', 'selector': 'default',
                    'monitor_only': True, 'updated_at': 10, 'checks': [],
                    'drift': {'ok': True, 'reason': 'Anahtar eşleşiyor'}, 'ready': True}
        with patch.object(monitor.mail_template, 'read_registry', return_value=[existing]), \
             patch.object(monitor.mail_template, 'adopt_existing', return_value=None, create=True) as adopt, \
             patch.object(monitor.mail_template, 'inspect_domain', return_value=existing) as inspect, \
             patch.object(monitor.mail_template, 'retire_expired', return_value=[], create=True):
            report = monitor.audit(self.root)
        rows = {row['domain']: row for row in report['domains']}
        for name in ('agfocert.com', 'agfocert.es'):
            self.assertEqual(rows[name]['status'], 'awaiting-decision')
            self.assertFalse(rows[name]['can_reapply'])
        self.assertEqual(rows['agfocert.net']['selector'], 'default')
        self.assertFalse(rows['agfocert.net']['ready'])
        self.assertEqual(rows['agfocert.net']['status'], 'monitored')
        inspect.assert_called_once_with('agfocert.net', root=self.root)
        adopt.assert_called_once_with('panlectic.info', root=self.root)

    def test_fresh_red_drift_replaces_old_green_key_card_and_survives_status_read(self):
        record = {'domain': 'mail.invalid', 'profile': 'self-hosted', 'updated_at': 10,
                  'selector': 's2026', 'checks': [{'name': 'dkim', 'ok': True}], 'ready': True}
        changed = dict(record, status='drift', drift={'ok': False, 'reason': 'DNS anahtarı değişti'})
        with patch.object(monitor, 'candidates', return_value=[]), \
             patch.object(monitor.mail_template, 'read_registry', return_value=[record]), \
             patch.object(monitor.mail_template, 'inspect_domain', return_value=changed), \
             patch.object(monitor.mail_template, 'retire_expired', return_value=[], create=True):
            report = monitor.audit(self.root)
            row = next(row for row in monitor.status(self.root) if row['domain'] == 'mail.invalid')
        self.assertEqual(report['drift_count'], 1)
        self.assertFalse(row['checks'][0]['ok'])
        self.assertEqual(row['status'], 'drift')

    def test_hetzner_unknown_signer_does_not_guess_or_write(self):
        value = {'role': 'hetzner', 'dkim_supported': False, 'pending_domains': [], 'signer': 'unknown'}
        with patch.object(mail_config, 'settings', return_value=value), \
             patch.object(monitor.mail_template, 'read_registry', return_value=[]), \
             patch.object(monitor.mail_template, 'adopt_existing', create=True) as adopt, \
             patch.object(monitor.mail_template, 'retire_expired', return_value=[], create=True):
            report = monitor.audit(self.root)
        self.assertEqual({r['domain'] for r in report['domains']}, {'agfo.dev', 'cemalkara.com'})
        self.assertTrue(all(not r['ready'] and not r['can_reapply'] for r in report['domains']))
        adopt.assert_not_called()

    def test_status_does_not_trigger_live_probes_or_retirement(self):
        with patch.object(monitor.mail_template, 'read_registry', return_value=[]), \
             patch.object(monitor.mail_template, 'inspect_domain') as inspect, \
             patch.object(monitor.mail_template, 'retire_expired', create=True) as retire:
            monitor.status(self.root)
        inspect.assert_not_called(); retire.assert_not_called()

    def test_matching_dkim_does_not_hide_another_failed_check(self):
        checks = [{'name': name, 'ok': name != 'spf'}
                  for name in ('spf', 'dkim', 'dmarc', 'mx', 'ptr', 'ns2')]
        row = monitor._checks({'domain': 'mail.invalid', 'status': 'ready', 'ready': True,
                               'checks': checks, 'drift': {'ok': True, 'reason': 'Anahtar doğru'}})
        self.assertFalse(row['ready'])
        self.assertEqual(row['status'], 'attention')

    def test_key_match_alone_cannot_replace_failed_actual_message_signature(self):
        checks = [{'name': name, 'ok': True}
                  for name in ('spf', 'dkim', 'dmarc', 'mx', 'ptr', 'ns2')]
        row = monitor._checks({'domain': 'mail.invalid', 'profile': 'self-hosted',
            'status': 'ready', 'ready': True, 'checks': checks,
            'local_signature': {'ok': False, 'reason': 'İleti imzası geçersiz'},
            'drift': {'ok': True, 'reason': 'Anahtar doğru'}})
        self.assertFalse(row['ready'])
        self.assertFalse(next(c for c in row['checks'] if c['name'] == 'dkim')['ok'])
        self.assertEqual(row['status'], 'attention')

    def test_failed_server_health_never_shows_ready_card(self):
        checks = [{'name': name, 'ok': True}
                  for name in ('spf', 'dkim', 'dmarc', 'mx', 'ptr', 'ns2')]
        row = monitor._checks({'domain': 'mail.invalid', 'profile': 'self-hosted',
            'status': 'ready', 'ready': True, 'checks': checks,
            'local_signature': {'ok': True}, 'health': {'ok': False},
            'drift': {'ok': True, 'reason': 'Anahtar doğru'}})
        self.assertFalse(row['ready']); self.assertEqual(row['status'], 'attention')

    def test_only_netcup_runs_central_audit_and_dns_reconciliation(self):
        with patch.object(maintenance.mail_jobs, 'recover', return_value=[]), \
             patch.object(mail_config, 'server_role', return_value='netcup'), \
             patch.object(mail_routing, 'audit', return_value={'domains': [], 'drift_count': 0, 'updated_at': 'now'}) as audit, \
             patch.object(maintenance.subprocess, 'run', return_value=Mock(returncode=0)) as run, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(maintenance.run(self.root), 0)
            audit.assert_called_once_with(root=self.root)
            self.assertEqual(run.call_count, 1)
        with patch.object(mail_config, 'server_role', return_value='hetzner'), \
             patch.object(maintenance.mail_jobs, 'recover') as recover, \
             self.assertRaises(mail_config.ConfigError):
            maintenance.run(self.root)
        recover.assert_not_called()

    def test_maintenance_skips_active_mail_operation_without_stopping_it(self):
        path = self.root / 'mail-worker.lock'; path.touch(mode=0o600)
        with path.open('a') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with patch.object(maintenance.mail_jobs, 'recover', return_value=[]), \
                 patch.object(mail_config, 'server_role', return_value='netcup'), \
                 patch.object(mail_routing, 'audit') as audit, \
                 patch.object(maintenance.subprocess, 'run') as run, \
                 contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(maintenance.run(self.root), 0)
            self.assertIn('atlandı', output.getvalue())
            audit.assert_not_called(); run.assert_not_called()

    def test_mail_report_precedes_stalled_dns_and_releases_dns_lock(self):
        events = []
        def audit(**kwargs):
            events.append('mail-audit')
            mail_config.write_json(self.root / 'mail-status.json', {'updated_at': 'fresh'})
            return {'domains': [], 'drift_count': 0, 'updated_at': 'fresh'}
        def stalled(*args, **kwargs):
            self.assertEqual(events, ['mail-audit'])
            with (self.root / 'dns.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            raise subprocess.TimeoutExpired(args[0], 1100)
        with patch.object(maintenance.mail_jobs, 'recover', return_value=[]), \
             patch.object(mail_config, 'server_role', return_value='netcup'), \
             patch.object(mail_routing, 'audit', side_effect=audit), \
             patch.object(maintenance.subprocess, 'run', side_effect=stalled), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(maintenance.run(self.root), 2)
        self.assertEqual(mail_config.read_json(self.root / 'mail-status.json')['updated_at'], 'fresh')
        self.assertIn('mail denetim raporu kaydedildi', output.getvalue())


if __name__ == '__main__': unittest.main()
