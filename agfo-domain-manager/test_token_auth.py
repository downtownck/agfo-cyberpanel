import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import panel_setup
import token_auth as auth


class TokenAuthTest(unittest.TestCase):
    def test_generates_once_preserving_password_and_all_settings(self):
        old = {'salt': 'abc', 'password_hash': 'hash', 'allow_ips': ['192.0.2.0/24'],
               'unknown_setting': {'keep': 1}}
        new = auth.ensure_auth(old)
        self.assertNotIn('auth', old)
        self.assertTrue(auth.valid_token(new, new['auth']['login_token']))
        self.assertEqual(auth.ensure_auth(new), new)
        for key, value in old.items():
            self.assertEqual(new[key], value)

    def test_disabled_auth_keeps_token_and_password(self):
        cfg = {'auth': {'token_login': False, 'login_token': 'z' * 43},
               'salt': 'old', 'password_hash': 'unchanged'}
        self.assertEqual(auth.ensure_auth(cfg), cfg)
        self.assertFalse(auth.valid_token(cfg, 'z' * 43))

    def test_rejects_wrong_malformed_and_ambiguous_tokens(self):
        cfg = auth.ensure_auth({})
        token = cfg['auth']['login_token']
        for candidate in (None, '', [], True, token[:-1], 'x' * 500, token + '\n'):
            self.assertFalse(auth.valid_token(cfg, candidate))
        self.assertEqual(auth.query_token('/?token=' + token), token)
        self.assertEqual(auth.query_token('/?token=' + token + '&token=' + token), '')
        self.assertEqual(auth.query_token('/?token='), '')
        self.assertIsNone(auth.query_token('/?utm_source=test'))

    def test_invalid_existing_config_does_not_silently_rotate(self):
        for settings in ({'auth': None}, {'auth': {'token_login': 'false'}},
                         {'auth': {'login_token': 'short'}}):
            with self.assertRaises(ValueError):
                auth.ensure_auth(settings)

    def test_url_hygiene(self):
        cfg = auth.ensure_auth({'public_url': 'https://panel.example.test:8825/?utm_source=test', 'port': 8825})
        self.assertEqual(auth.menu_url(cfg), 'https://panel.example.test:8825/?token=' + cfg['auth']['login_token'])
        cfg['auth']['token_login'] = False
        self.assertEqual(auth.menu_url(cfg), 'https://panel.example.test:8825/')
        for url in ('http://host:8825/', 'https://user:pw@host:8825/', 'https://host :8825/',
                    'https://host:8825/wrong', 'https://host:9000/'):
            with self.assertRaises(ValueError):
                auth.public_url({'public_url': url, 'port': 8825})

    def test_configure_keeps_existing_password_and_recovery_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cfg = {'salt': 'a' * 32, 'password_hash': 'prior-hash', 'allow_ips': [],
                   'tailscale_enabled': False}
            (root / 'panel-config.json').write_text(json.dumps(cfg))
            recovery = root / 'panel-initial-password'
            recovery.write_text('prior-private-password\n')
            with patch.object(panel_setup, 'ROOT', root), patch.dict(os.environ, {}, clear=True), \
                    patch.object(panel_setup, 'tls', return_value=('cert', 'key', 'panel.example.test', '192.0.2.10')), \
                    patch('builtins.print'):
                panel_setup.configure()
                first = json.loads((root / 'panel-config.json').read_text())
                panel_setup.configure()
            second = json.loads((root / 'panel-config.json').read_text())
            self.assertEqual(first, second)
            self.assertEqual(first['password_hash'], cfg['password_hash'])
            self.assertEqual(first['salt'], cfg['salt'])
            self.assertFalse(first['tailscale_enabled'])
            self.assertEqual(recovery.read_text(), 'prior-private-password\n')
            self.assertEqual((root / 'panel-config.json').stat().st_mode & 0o777, 0o600)


if __name__ == '__main__':
    unittest.main()
