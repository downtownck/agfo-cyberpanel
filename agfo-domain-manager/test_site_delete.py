"""Safe deactivate/reactivate/delete on a temporary site tree."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import site_delete as sd


class SiteDeleteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home = base / 'home'
        root = self.home / 'ornek-site.com.tr' / 'public_html'
        (root / 'wp-content').mkdir(parents=True)
        (root / 'index.php').write_text('<?php')
        (root / '.well-known').mkdir()
        self.root = root
        self.patches = [mock.patch.object(sd, 'HOME', self.home), mock.patch.object(sd, 'ARCHIVES', base / 'arch'),
                        mock.patch.object(sd, 'VHOSTS', base / 'vhosts'), mock.patch('os.chown'),
                        mock.patch.object(sd, 'databases', return_value=[]), mock.patch.object(sd, 'mailboxes', return_value=[]),
                        mock.patch.object(sd, '_zones', return_value={})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_protected_refused(self):
        with self.assertRaises(sd.Blocked):
            sd.preview('agfocert.com')

    def test_deactivate_and_reactivate_round_trip(self):
        r = sd.deactivate('ornek-site.com.tr')
        self.assertTrue(r['ok'])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['.well-known', 'index.html'])
        self.assertIn(sd.MARK, (self.root / 'index.html').read_text())
        self.assertFalse(sd.preview('ornek-site.com.tr')['active'])
        sd.reactivate('ornek-site.com.tr')
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['.well-known', 'index.php', 'wp-content'])

    def test_delete_requires_typed_domain(self):
        with mock.patch.object(sd.web, 'command') as command:
            with self.assertRaises(sd.Blocked):
                sd.delete('ornek-site.com.tr', 'yanlis.com')
            command.assert_not_called()

    def test_delete_backs_up_before_cyberpanel(self):
        order = []

        def command(argv, timeout=90):
            order.append('cyberpanel')
            self.assertTrue(any((Path(self.tmp.name) / 'arch' / 'ornek-site.com.tr').rglob('files.tar.gz')))
            import shutil
            shutil.rmtree(str(self.home / 'ornek-site.com.tr'))
            return '{"success": 1, "errorMessage": "None"}'

        with mock.patch.object(sd.web, 'command', side_effect=command):
            r = sd.delete('ornek-site.com.tr', 'ornek-site.com.tr')
        self.assertTrue(r['ok'])
        self.assertEqual(order, ['cyberpanel'])
        self.assertTrue(Path(r['backup'], 'files.tar.gz').is_file())

    def test_delete_stops_when_databases_unreadable(self):
        with mock.patch.object(sd, 'databases', return_value=None), mock.patch.object(sd.web, 'command') as command:
            with self.assertRaises(sd.Blocked):
                sd.delete('ornek-site.com.tr', 'ornek-site.com.tr')
            command.assert_not_called()


if __name__ == '__main__':
    unittest.main()
