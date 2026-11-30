import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import mail_config as config


class MailConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'state'
        self.root.mkdir(mode=0o700)
        self.server = self.base / 'server.json'
        self.opendkim = self.base / 'opendkim.conf'
        self.app = self.base / 'app'
        shutil.copytree(config.APP / 'templates', self.app / 'templates')
        for name, value in (('ROOT_UID', os.geteuid()), ('ROOT', self.root),
                            ('SERVER', self.server), ('OPENDKIM', self.opendkim),
                            ('APP', self.app)):
            p = patch.object(config, name, value)
            p.start(); self.addCleanup(p.stop)
        self.write(self.server, {'server': 'netcup'})

    def write(self, path, value):
        path.write_text(json.dumps(value)); path.chmod(0o600)

    def detected(self, **changes):
        value = {'role': 'netcup', 'server_ipv4': '192.0.2.10',
                 'mail_host': 'mail.example.test', 'dns_mode': 'auto',
                 'primary_ns': 'ns1.example.test', 'secondary_ns': 'ns2.example.test',
                 'notify_targets': [], 'external_domains': {}, 'warnings': []}
        value.update(changes)
        return value

    def test_shared_identity_is_authoritative_and_role_conflict_fails(self):
        self.assertEqual(config.server_role(), 'netcup')
        self.write(self.root / 'config.json', {'role': 'hetzner'})
        with self.assertRaisesRegex(config.ConfigError, 'uyuşmuyor'):
            config.server_role()

    def test_ambiguous_shared_identity_is_rejected(self):
        self.write(self.server, {'server': 'netcup', 'provider': 'hetzner'})
        with self.assertRaises(config.ConfigError): config.server_role()

    def test_discovery_without_shared_file_verifies_local_ns_role(self):
        self.server.unlink()
        run = Mock(side_effect=[json.dumps([{'addr_info': [
            {'family': 'inet', 'local': '192.0.2.2'}]}]), '192.0.2.1', '192.0.2.2'])
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(config.server_role(run=run), 'hetzner')

    def test_detected_host_uses_postfix_and_private_route_is_not_public_ip(self):
        def run(argv):
            if argv[:2] == ['ip', '-4']: return 'default via 10.0.0.1 src 10.0.0.2'
            if argv[0] == 'postconf': return 'mail.actual.test'
            if argv[0] == 'tailscale': return '{}'
            if argv[0] == 'pdnsutil': return 'ALSO-NOTIFY = 100.64.0.2'
            self.fail(str(argv))
        value = config.detect(run=run)
        self.assertEqual(value['server_ipv4'], '')
        self.assertEqual(value['mail_host'], 'mail.actual.test')
        self.assertEqual(value['notify_targets'], ['100.64.0.2'])
        self.assertTrue(value['warnings'])

    def test_plain_file_signer_is_discovered_but_remote_and_include_are_not_guessed(self):
        key = self.base / 'KeyTable'; sign = self.base / 'SigningTable'
        key.write_text(''); sign.write_text('')
        self.opendkim.write_text('KeyTable file:'+str(key)+'\nSigningTable refile:'+str(sign)+'\n')
        value = config.signer_settings()
        self.assertTrue(value['dkim_supported'])
        self.assertEqual(value['signingtable'], str(sign))
        self.opendkim.write_text('KeyTable ldap://directory\nSigningTable file:'+str(sign)+'\n')
        self.assertFalse(config.signer_settings()['dkim_supported'])
        self.opendkim.write_text('Include /etc/other.conf\n')
        self.assertFalse(config.signer_settings()['dkim_supported'])

    def test_settings_edit_retains_private_decisions_and_current_template_values(self):
        self.write(self.root / 'mail-settings.json', {'detected': self.detected(),
                   'domain_decisions': {'agfocert.com': {'mail_template': True}},
                   'overrides': {'primary_ns': 'ns1.original.test'}})
        result = config.save_settings({'mail_host': 'new.example.test',
                                      'server_ipv4': '192.0.2.20'})
        self.assertEqual(result['mail_host'], 'new.example.test')
        self.assertNotIn('agfocert.com', result['pending_domains'])
        self.assertIn('agfocert.es', result['pending_domains'])
        value = config.template('self-hosted')
        self.assertEqual(value['mx'][0]['target'], 'new.example.test.')
        self.assertIn('192.0.2.20', value['spf'])
        self.assertEqual(value['dkim']['selector'], 's{yyyy}')
        self.assertEqual(config.settings()['primary_ns'], 'ns1.original.test')
        self.assertEqual((self.root / 'mail-settings.json').stat().st_mode & 0o777, 0o600)
        config.save_settings({'mail_host': 'again.example.test'})
        self.assertEqual(config.template('self-hosted')['mx'][0]['target'], 'again.example.test.')

    def test_missing_signer_table_is_rejected_before_any_mail_plan(self):
        key = self.base / 'KeyTable'; sign = self.base / 'SigningTable'
        self.opendkim.write_text('KeyTable file:'+str(key)+'\nSigningTable refile:'+str(sign)+'\n')
        for missing in (key, sign):
            with self.subTest(missing=missing.name):
                key.write_text(''); sign.write_text(''); missing.unlink()
                result = config.signer_settings()
                self.assertFalse(result['dkim_supported'])
                self.assertEqual(result['signer'], 'opendkim-needs-review')

    def test_settings_cannot_enable_pending_domain_or_inject_files_or_commands(self):
        for edits in ({'pending_domains': []}, {'keytable': '/tmp/evil'},
                      {'mail_host': 'good.test\nBad: header'}, {'notify_targets': ['192.0.2.1']},
                      {'server_ipv4': '127.0.0.1'}, {'dns_mode': 'secondary'}):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                config.save_settings(edits)

    def test_symlink_private_settings_and_template_cannot_redirect_writes(self):
        victim = self.base / 'victim'; victim.write_text('{}'); victim.chmod(0o600)
        (self.root / 'mail-settings.json').symlink_to(victim)
        with self.assertRaises(config.ConfigError): config.settings()
        self.assertEqual(victim.read_text(), '{}')

    def test_none_template_preserves_no_mail_semantics(self):
        self.write(self.root / 'mail-settings.json', {'detected': self.detected()})
        value = config.template('none')
        self.assertEqual(value['mx'], [{'host': '@', 'prio': 0, 'target': '.'}])
        self.assertEqual(value['spf'], 'v=spf1 -all')
        self.assertIn('p=reject', value['dmarc'])
        self.assertIsNone(value['dkim'])


if __name__ == '__main__': unittest.main()
