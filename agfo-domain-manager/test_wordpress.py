"""WordPress clean installation: planning, archive/rollback and secret handling."""
import os
import pwd
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import wordpress as wp


class WordPressTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home = base / 'home'
        self.vhosts = base / 'vhosts'
        self.lsws = base / 'lsws'
        self.state = base / 'state'
        root = self.home / 'ornek-site.com.tr' / 'public_html'
        root.mkdir(parents=True)
        (root / 'index.html').write_text('<h1>eski</h1>')
        (root / '.well-known').mkdir()
        (self.vhosts / 'ornek-site.com.tr').mkdir(parents=True)
        (self.vhosts / 'ornek-site.com.tr' / 'vhost.conf').write_text('extprocessor lsphp83 {\n path /usr/local/lsws/lsphp83/bin/lsphp\n}\n')
        php = self.lsws / 'lsphp83' / 'bin'
        php.mkdir(parents=True)
        (php / 'php').write_text('')
        wpcli = base / 'wp'
        wpcli.write_text('')
        me = pwd.getpwuid(os.getuid())
        self.fake_user = mock.Mock(pw_uid=1001 if os.getuid() == 0 else os.getuid(), pw_gid=os.getgid(), pw_name=me.pw_name)
        self.patches = [mock.patch.object(wp, 'HOME', self.home), mock.patch.object(wp, 'VHOSTS', self.vhosts),
                        mock.patch.object(wp, 'LSWS', self.lsws), mock.patch.object(wp, 'STATE', self.state),
                        mock.patch.object(wp, 'WP_CLI', str(wpcli)),
                        mock.patch.object(wp, '_owner', return_value=self.fake_user)]
        for p in self.patches:
            p.start()
        self.root = root

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_preview_lists_files_and_php(self):
        info = wp.preview('ornek-site.com.tr')
        self.assertEqual(info['php'], '8.3')
        self.assertEqual(info['existing_files'], ['index.html'])
        self.assertEqual(info['blockers'], [])

    def test_existing_wordpress_and_old_php_block(self):
        (self.root / 'wp-config.php').write_text('')
        self.assertIn('Bu sitede zaten WordPress var', wp.preview('ornek-site.com.tr')['blockers'])
        (self.root / 'wp-config.php').unlink()
        (self.vhosts / 'ornek-site.com.tr' / 'vhost.conf').write_text('lsphp74')
        self.assertTrue(any('çok eski' in b for b in wp.preview('ornek-site.com.tr')['blockers']))

    def _item(self, **extra):
        info = wp.preview('ornek-site.com.tr')
        item = {'domain': 'ornek-site.com.tr', 'title': 'Örnek', 'email': 'ops@ornek-site.com.tr', 'locale': 'tr_TR',
                'fingerprint': info['fingerprint'], 'archive': True}
        item.update(extra)
        return item

    def test_changed_site_and_unapproved_archive_are_refused(self):
        item = self._item()
        (self.root / 'new.txt').write_text('x')
        with self.assertRaises(wp.Blocked):
            wp.install(item)
        with self.assertRaises(wp.Blocked):
            wp.install(self._item(archive=False))

    def test_failure_rolls_back_database_and_restores_files(self):
        calls = []

        def command(argv, timeout=90):
            calls.append(argv)
            return '{"success": 1, "errorMessage": "None"}'

        def run_as(user, php, argv, root, name, stdin=None, timeout=600):
            if argv[0] == 'core' and argv[1] == 'download':
                (root / 'wp-includes').mkdir()
                (root / 'index.php').write_text('<?php')
                return ''
            if argv[0] == 'config' and argv[1] == 'create':
                raise wp.Blocked('wp config create başarısız: test')
            return ''

        with mock.patch.object(wp.web, 'command', side_effect=command), \
                mock.patch.object(wp, '_mysql_check'), mock.patch.object(wp, '_run_as', side_effect=run_as), \
                mock.patch('os.chown'):
            with self.assertRaises(wp.Blocked):
                wp.install(self._item())
        self.assertTrue(any(c[1] == 'deleteDatabase' for c in calls))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['.well-known', 'index.html'])
        self.assertEqual((self.root / 'index.html').read_text(), '<h1>eski</h1>')

    def test_success_returns_generated_admin_and_never_admin(self):
        seen = []

        def run_as(user, php, argv, root, name, stdin=None, timeout=600):
            seen.append((argv, stdin))
            if argv[:2] == ['core', 'download']:
                (root / 'wp-config.php').write_text('')
            return '' if argv[:2] != ['post', 'list'] else '1 2'

        with mock.patch.object(wp.web, 'command', return_value='{"success": 1, "errorMessage": "None"}'), \
                mock.patch.object(wp, '_mysql_check'), mock.patch.object(wp, '_run_as', side_effect=run_as), \
                mock.patch.object(wp, '_http_ok', return_value='200'), mock.patch('os.chown'), \
                mock.patch.object(wp.grp, 'getgrnam', side_effect=KeyError):
            r = wp.install(self._item())
        self.assertTrue(r['ok'])
        self.assertTrue(r['admin_user'].startswith('agfo-'))
        self.assertNotEqual(r['admin_user'], 'admin')
        password = r['credentials']['password']
        self.assertEqual(len(password), 24)
        # Passwords travel only on stdin, never in argv.
        self.assertFalse(any(password in ' '.join(a) for a, _ in seen))
        record = (self.state / 'ornek-site.com.tr.json').read_text()
        self.assertNotIn(password, record)
        self.assertTrue((self.home / 'ornek-site.com.tr' / '.agfo-dm-archive').is_dir())

    def test_invalid_email_rejected(self):
        with self.assertRaises(wp.Blocked):
            wp.install(self._item(email='not-an-email'))


if __name__ == '__main__':
    unittest.main()
