import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mail_remote
import mail_template
import mailboxes


class MailboxTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = Path(self.temporary.name)
        self.keytable = base / 'KeyTable'
        self.signing = base / 'SigningTable'
        self.keytable.write_text('s1._domainkey.example.test example.test:s1:/k\n')
        self.signing.write_text('*@example.test s1._domainkey.example.test\n')
        self.accounts = ['info@example.test']
        self.calls = []
        self.clobber = False
        self.reject = False
        patches = [
            patch.object(mailboxes.mail_config, 'signer_settings',
                         return_value={'keytable': str(self.keytable), 'signingtable': str(self.signing)}),
            patch.object(mail_template, 'command', side_effect=self.command),
            patch.object(mail_template, 'cyberpanel_domain',
                         side_effect=lambda name: {'registered': True, 'accounts': list(self.accounts)}),
            patch.object(mail_template, 'mailbox_list', side_effect=lambda name: list(self.accounts)),
            patch.object(mailboxes, 'VMAIL', base / 'vmail'),
            patch.object(mailboxes.subprocess, 'run'),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def command(self, argv, timeout):
        self.calls.append(argv)
        if self.clobber:
            self.keytable.write_text('default._domainkey.example.test example.test:default:/other\n')
        if self.reject:
            return json.dumps({'success': 1, 'errorMessage': 'This account already exists!'})
        if argv[1] == 'createEmail':
            self.accounts.append(argv[5] + '@example.test')
        if argv[1] == 'deleteEmail':
            self.accounts.remove(argv[3])
        return json.dumps({'success': 1, 'errorMessage': 'None'})

    def test_purelymail_webmail_passes_the_password_on_stdin(self):
        config = Path(self.temporary.name) / 'webmail.json'
        config.write_text(json.dumps({'url': 'https://webmail.test/', 'sso_script': '/s.php', 'user': 'web', 'php': '/php'}))
        mailboxes.subprocess.run.return_value.returncode = 0
        mailboxes.subprocess.run.return_value.stdout = 'ab' * 20
        with patch.object(mailboxes, 'WEBMAIL_CONFIG', config):
            result = mailboxes.run({'op': 'webmail-purelymail', 'email': 'x@outside.test', 'password': 'gizli', 'domain': '1'})
            with self.assertRaises(mail_template.MailError):
                mailboxes.run({'op': 'webmail-purelymail', 'email': 'x@outside.test'})
        argv, options = mailboxes.subprocess.run.call_args
        self.assertEqual(argv[0][-2:], ['x@outside.test', '--dis'])
        self.assertNotIn('gizli', ' '.join(argv[0]))
        self.assertEqual(json.loads(options['input']), {'password': 'gizli', 'domain': True})
        self.assertTrue(result['url'].endswith('?sso&hash=' + 'ab' * 20))

    def test_all_lists_every_domain(self):
        def db(sql):
            return 'a@one.test\nb@two.test\n' if 'e_users' in sql else 'two.test\none.test\n'
        with patch.object(mailboxes.dns_sync, 'db', side_effect=db):
            result = mailboxes.run({'op': 'all'})
        self.assertEqual([r['email'] for r in result['accounts']], ['a@one.test', 'b@two.test'])
        self.assertEqual(result['domains'], ['one.test', 'two.test'])

    def test_list_reports_accounts(self):
        result = mailboxes.run({'op': 'list', 'domain': 'Example.Test'})
        self.assertEqual(result['accounts'], [{'email': 'info@example.test', 'size': 0}])

    def test_list_reports_own_mail_name_only_when_ready(self):
        path = Path(self.temporary.name) / 'own.json'
        with patch.object(mailboxes, 'OWN_NAMES', path):
            self.assertIsNone(mailboxes.run({'op': 'list', 'domain': 'example.test'})['mail_host'])
            path.write_text('{"own": ["example.test"]}')
            self.assertEqual(mailboxes.run({'op': 'list', 'domain': 'example.test'})['mail_host'], 'mail.example.test')

    def test_probe_refuses_unknown_mailbox(self):
        with self.assertRaises(mail_template.MailError):
            mailboxes.run({'op': 'probe', 'email': 'yok@example.test'})
        mailboxes.subprocess.run.assert_not_called()

    def test_create_generates_password_once(self):
        result = mailboxes.run({'op': 'create', 'email': 'satis@example.test', 'confirm': 'CREATE-MAILBOX'})
        self.assertTrue(result['generated'])
        self.assertGreaterEqual(len(result['password']), 20)
        self.assertIn('satis@example.test', self.accounts)

    def test_typed_password_is_checked(self):
        with self.assertRaises(mail_template.MailError):
            mailboxes.run({'op': 'create', 'email': 'satis@example.test', 'password': 'kısa şifre', 'confirm': 'CREATE-MAILBOX'})
        result = mailboxes.run({'op': 'create', 'email': 'satis@example.test', 'password': 'Uzun-Sifre-2026', 'confirm': 'CREATE-MAILBOX'})
        self.assertFalse(result['generated'])
        self.assertEqual(result['password'], 'Uzun-Sifre-2026')

    def test_dash_leading_password_passed_as_one_argument(self):
        result = mailboxes.run({'op': 'create', 'email': 'satis@example.test', 'password': '-Uzun-Sifre-2026', 'confirm': 'CREATE-MAILBOX'})
        argv = self.calls[-1]
        self.assertIn('--password=-Uzun-Sifre-2026', argv)
        self.assertNotIn('--password', argv)
        self.assertEqual(result['password'], '-Uzun-Sifre-2026')

    def test_confirmation_required(self):
        with self.assertRaises(mail_template.MailError):
            mailboxes.run({'op': 'delete', 'email': 'info@example.test'})
        self.assertEqual(self.calls, [])

    def test_bad_local_part_rejected(self):
        for value in ('a b@example.test', '-x@example.test', 'a..b@example.test', 'x@y@example.test'):
            with self.assertRaises(mail_template.MailError):
                mailboxes.run({'op': 'create', 'email': value, 'confirm': 'CREATE-MAILBOX'})

    def test_cyberpanel_error_is_reported(self):
        self.reject = True
        with self.assertRaises(mail_template.MailError):
            mailboxes.run({'op': 'create', 'email': 'satis@example.test', 'confirm': 'CREATE-MAILBOX'})

    def test_signer_tables_restored_when_cyberpanel_rewrites_them(self):
        before = self.keytable.read_text()
        self.clobber = True
        result = mailboxes.run({'op': 'password', 'email': 'info@example.test', 'confirm': 'CHANGE-MAILBOX-PASSWORD'})
        self.assertEqual(self.keytable.read_text(), before)
        self.assertEqual(result['signer_restored'], ['KeyTable'])

    def test_delete_keeps_maildir_path_and_removes_account(self):
        result = mailboxes.run({'op': 'delete', 'email': 'info@example.test', 'confirm': 'DELETE-MAILBOX'})
        self.assertNotIn('info@example.test', self.accounts)
        self.assertTrue(result['maildir_kept'].endswith('/example.test/info'))

    def test_unknown_address_not_changed(self):
        with self.assertRaises(mail_template.MailError):
            mailboxes.run({'op': 'password', 'email': 'yok@example.test', 'confirm': 'CHANGE-MAILBOX-PASSWORD'})


class WebmailLinkTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.cfg = Path(self.temporary.name) / 'webmail.json'
        self.cfg.write_text(json.dumps({'url': 'https://webmail.example.test/', 'sso_script': '/x/agfo-sso.php', 'user': 'site', 'php': '/usr/bin/php'}))
        for item in (patch.object(mailboxes, 'WEBMAIL_CONFIG', self.cfg),
                     patch.object(mail_template, 'mailbox_list', return_value=['info@example.test'])):
            item.start()
            self.addCleanup(item.stop)

    def run_with(self, stdout, code=0):
        done = type('R', (), {'stdout': stdout, 'returncode': code})()
        with patch.object(mailboxes.subprocess, 'run', return_value=done) as run:
            return mailboxes.run({'op': 'webmail', 'email': 'info@example.test'}), run

    def test_link_built_from_hash(self):
        result, run = self.run_with('a' * 40 + '\n')
        self.assertEqual(result['url'], 'https://webmail.example.test/?sso&hash=' + 'a' * 40)
        self.assertEqual(run.call_args[0][0][:4], ['runuser', '-u', 'site', '--'])

    def test_bad_output_rejected(self):
        with self.assertRaises(mail_template.MailError):
            self.run_with('<html>error</html>')

    def test_unknown_address_rejected(self):
        with self.assertRaises(mail_template.MailError):
            mailboxes.run({'op': 'webmail', 'email': 'yok@example.test'})

    def test_missing_config_reported(self):
        self.cfg.unlink()
        with self.assertRaises(mail_template.MailError):
            mailboxes.run({'op': 'webmail', 'email': 'info@example.test'})


class RemoteSecretRules(unittest.TestCase):
    def test_mailbox_payload_may_carry_password_only_for_mailbox(self):
        with patch.object(mail_remote, 'sources', return_value={'mail_remote.py': '# x\n'}):
            mail_remote.payload('mailbox', {'op': 'create', 'password': 'Uzun-Sifre-2026'})
            with self.assertRaises(mail_remote.RemoteError):
                mail_remote.payload('inspect', {'password': 'x'})

    def test_mailboxes_module_is_shipped(self):
        self.assertIn('mailboxes', mail_remote.MODULES)


if __name__ == '__main__':
    unittest.main()
