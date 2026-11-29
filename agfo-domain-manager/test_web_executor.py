import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
from domain_manager import plan
from web_executor import cp_result, Blocked, files_for, regular_files, check_http

class WebTests(unittest.TestCase):
    def test_cp_result(self):
        self.assertEqual(cp_result('log\n{"success":1,"errorMessage":"None"}')['success'],1)
        for s in ('', '{"success":1,"errorMessage":"failed"}', '{"success":0}'):
            with self.assertRaises(Blocked): cp_result(s)
    def test_static(self):
        self.assertIn('AGFO DOMAIN MANAGEMENT',files_for(plan('a.co','park','hetzner'))['index.html'])
    def test_forward(self):
        p=plan('a.co','forward','netcup','https://b.co/',302)
        f=files_for(p)
        self.assertIn('true, 302',f['index.php'])
        self.assertIn('acme-challenge',f['.htaccess'])
        self.assertNotIn('https://b.co/',f['index.php'])
    def test_block_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/'index.html').write_text('ok')
            self.assertIn('index.html',regular_files(p))
            (p/'wp-config.php').write_text('secret')
            with self.assertRaises(Blocked): regular_files(p)
    @patch('web_executor.command', return_value='301\nhttps://b.co/')
    def test_forward_validation(self, cmd):
        check_http(plan('a.co','forward','netcup','https://b.co/'))
        self.assertEqual(cmd.call_count,2)
    @patch('web_executor.command', return_value='200\n')
    def test_forward_wrong_status(self, cmd):
        with self.assertRaises(Blocked): check_http(plan('a.co','forward','netcup','https://b.co/'))

if __name__=='__main__': unittest.main()
