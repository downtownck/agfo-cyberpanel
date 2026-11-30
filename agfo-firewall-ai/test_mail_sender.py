"""Sender contract checks; no delivery or live configuration access."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'app'))
from mail_sender import DEFAULT_FROM, sender


class SenderChecks(unittest.TestCase):
    def test_empty_configuration_uses_owned_sender_without_hostname_lookup(self):
        with patch('socket.getfqdn', side_effect=AssertionError('Host lookup is forbidden')) as lookup:
            for cfg in (None, {}, {'from': ''}, {'from': '   '}, {'peers': {'from': ''}}):
                with self.subTest(cfg=cfg):
                    self.assertEqual(sender(cfg), (DEFAULT_FROM, 'agfo@agfocert.net'))
        lookup.assert_not_called()

    def test_general_sender_is_used_for_header_and_envelope(self):
        self.assertEqual(sender({'from': 'Bildirim <notify@example.invalid>'}),
                         ('Bildirim <notify@example.invalid>', 'notify@example.invalid'))

    def test_legacy_peer_sender_is_retained_without_config_mutation(self):
        cfg = {'peers': {'from': 'Peer <peer@example.invalid>', 'enabled': True}}
        before = copy.deepcopy(cfg)
        self.assertEqual(sender(cfg), ('Peer <peer@example.invalid>', 'peer@example.invalid'))
        self.assertEqual(cfg, before)

    def test_general_sender_has_priority_over_legacy_peer_setting(self):
        cfg = {'from': 'General <general@example.invalid>',
               'peers': {'from': 'Peer <peer@example.invalid>'}}
        self.assertEqual(sender(cfg), ('General <general@example.invalid>', 'general@example.invalid'))

    def test_bare_address_is_valid(self):
        self.assertEqual(sender({'from': 'notify@example.invalid'}),
                         ('notify@example.invalid', 'notify@example.invalid'))

    def test_multiple_mailboxes_and_header_injection_are_rejected(self):
        for value in ('a@example.invalid, b@example.invalid',
                      'a@example.invalid\nBcc: b@example.invalid',
                      'a@example.invalid\r\nBcc: b@example.invalid',
                      'Team: a@example.invalid;', 'missing-domain',
                      'a@', '@example.invalid', False, 17):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    sender({'from': value})

    def test_invalid_explicit_sender_does_not_silently_use_default(self):
        with self.assertRaises(ValueError):
            sender({'from': 'invalid', 'peers': {'from': 'peer@example.invalid'}})


if __name__ == '__main__':
    unittest.main()
