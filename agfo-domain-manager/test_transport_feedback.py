import ipaddress
import unittest
from pathlib import Path
from unittest.mock import patch

import dns_sync
import panel_ops
import ssh_transport


class TransportFeedback(unittest.TestCase):
    def operations(self):
        peer = str(ipaddress.ip_address('100.64.0.0') + 17)
        return (lambda: dns_sync.ssh(peer, Path('/unused/private-key'), 'identity'),
                lambda: panel_ops.remote('inventory'))

    def test_dns_and_inventory_preserve_classified_ssh_failure(self):
        for operation in self.operations():
            with self.subTest(operation=operation), \
                    patch.object(panel_ops, 'local_role', return_value='netcup'), \
                    patch.object(ssh_transport, 'run_python',
                                 side_effect=ssh_transport._error('ssh-host-key-changed')):
                with self.assertRaises((dns_sync.Blocked, panel_ops.web.Blocked)) as caught:
                    operation()
                self.assertIn('[ssh-host-key-changed]', str(caught.exception))
                self.assertIn('kayıtla uyuşmuyor', str(caught.exception))

    def test_unclassified_failure_does_not_leak_private_details(self):
        private = 'private configuration content must stay hidden'
        for operation in self.operations():
            with self.subTest(operation=operation), \
                    patch.object(panel_ops, 'local_role', return_value='netcup'), \
                    patch.object(ssh_transport, 'run_python', side_effect=ValueError(private)):
                with self.assertRaises((dns_sync.Blocked, panel_ops.web.Blocked)) as caught:
                    operation()
                self.assertNotIn(private, str(caught.exception))


if __name__ == '__main__':
    unittest.main()
