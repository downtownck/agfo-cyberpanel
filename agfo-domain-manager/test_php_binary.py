import os, tempfile, unittest
from pathlib import Path
import web_executor as w


class PhpBinary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.old = w.LSWS; w.LSWS = Path(self.tmp.name)
        b = w.LSWS / 'lsphp83' / 'bin'; b.mkdir(parents=True); (b / 'lsphp').write_text('#!/bin/sh\n'); os.chmod(str(b / 'lsphp'), 0o755)
        (w.LSWS / 'lsphp84' / 'bin').mkdir(parents=True)

    def tearDown(self):
        w.LSWS = self.old; self.tmp.cleanup()

    def test_installed(self):
        self.assertTrue(w.php_binary('8.3').endswith('lsphp83/bin/lsphp'))

    def test_folder_without_binary_blocks_before_create(self):
        with self.assertRaises(w.Blocked) as c: w.php_binary('8.4')
        self.assertIn('8.3', str(c.exception))
        called = []
        old = w.command; w.command = lambda *a, **k: called.append(a) or ''
        try:
            with self.assertRaises(w.Blocked): w.create_website('agfo-test-site.net', 'hetzner', '8.4')
        finally: w.command = old
        self.assertEqual(called, [])

    def test_bad_version(self):
        with self.assertRaises(w.Blocked): w.php_binary('8.4; rm')


class SameUrl(unittest.TestCase):
    def test_bare_origin_matches_curl_redirect_url(self):
        self.assertEqual(w.same_url('https://cemalkara.com'), w.same_url('https://cemalkara.com/'))
        self.assertNotEqual(w.same_url('https://cemalkara.com/a'), w.same_url('https://cemalkara.com/'))


if __name__ == '__main__':
    unittest.main()


class HeaderVersion(unittest.TestCase):
    def test_pages_carry_no_fixed_version(self):
        import re
        from pathlib import Path
        here = Path(__file__).parent
        for page in ('panel.html', 'ui.html'):
            text = (here / page).read_text()
            self.assertIn('__VERSION__', text)
            self.assertIsNone(re.search(r'<small>\d+\.\d+\.\d+', text))
