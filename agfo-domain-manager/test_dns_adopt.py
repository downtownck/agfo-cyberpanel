"""Existing-domain adoption: zone parsing, merge and validation."""
import unittest
from unittest import mock

import dns_adopt as a

ZONE = '''$ORIGIN ornek-alan.com.tr.
$TTL 3600
@ IN A 192.0.2.10
@ 300 IN MX 0 mailserver.purelymail.com.
@ IN TXT "v=spf1 include:_spf.purelymail.com ~all" ; yorum
@ IN TXT "google-site-verification=abc;def"
www IN A 192.0.2.10
_dmarc IN CNAME dmarcroot.purelymail.com.
@ IN NS hydrogen.ns.hetzner.com.
@ IN SOA hydrogen.ns.hetzner.com. dns.hetzner.com. (
  2026 86400 10800 3600000 3600 )
'''


class AdoptTests(unittest.TestCase):
    def test_bind_parse_keeps_txt_and_skips_ns_soa(self):
        rows = a.parse_bind(ZONE, 'ornek-alan.com.tr')
        kinds = sorted({r['type'] for r in rows})
        self.assertEqual(kinds, ['A', 'CNAME', 'MX', 'TXT'])
        txt = [r['content'] for r in rows if r['type'] == 'TXT']
        self.assertIn('"google-site-verification=abc;def"', txt)
        self.assertEqual([r['ttl'] for r in rows if r['type'] == 'MX'], [300])

    def test_merge_flags_conflict_and_prefers_live(self):
        bind = [{'owner': '@', 'type': 'A', 'ttl': 3600, 'content': '192.0.2.10', 'source': 'bind'}]
        live = [{'owner': '@', 'type': 'A', 'ttl': 3600, 'content': '192.0.2.11', 'source': 'live'}]
        rows = a.merge(bind, live)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]['conflict'])
        self.assertEqual(rows[0]['content'], '192.0.2.11')

    def test_validation_rejects_cname_conflict_and_apex_cname(self):
        with self.assertRaises(a.Blocked):
            a._validate_rows('ornek-alan.com.tr', [{'owner': 'www', 'type': 'CNAME', 'content': 'x.example.'},
                                                   {'owner': 'www', 'type': 'A', 'content': '192.0.2.1'}])
        with self.assertRaises(a.Blocked):
            a._validate_rows('ornek-alan.com.tr', [{'owner': '@', 'type': 'CNAME', 'content': 'x.example.'}])
        with self.assertRaises(a.Blocked):
            a._validate_rows('ornek-alan.com.tr', [{'owner': '@', 'type': 'NS', 'content': 'x.example.'}])

    def test_create_primary_refuses_existing_zone(self):
        with mock.patch.object(a.dns, 'zones', return_value={'ornek-alan.com.tr': {'kind': 'NATIVE', 'master': ''}}), \
                mock.patch.object(a.dns, 'call') as call:
            with self.assertRaises(a.Blocked):
                a.create_primary('ornek-alan.com.tr', [{'owner': '@', 'type': 'A', 'content': '192.0.2.1'}], '100.64.0.2')
            call.assert_not_called()

    def test_create_primary_writes_ns_pair_and_transition_ttl(self):
        calls = []
        with mock.patch.object(a.dns, 'zones', return_value={}), \
                mock.patch.object(a.dns, 'source_check', side_effect=lambda x: x), \
                mock.patch.object(a.dns, 'call', side_effect=lambda argv, timeout=15: calls.append(argv) or ''), \
                mock.patch.object(a.dns, 'snapshot', return_value={'ns': sorted(a.dns.NS), 'serial': 5}):
            r = a.create_primary('ornek-alan.com.tr', [{'owner': '@', 'type': 'MX', 'content': '0 mailserver.purelymail.com.'}], '100.64.0.2')
        self.assertEqual(r['serial'], 5)
        self.assertIn(['pdnsutil', 'replace-rrset', 'ornek-alan.com.tr', '@', 'NS', '3600', 'ns1.agfocert.net.', 'ns2.agfocert.net.'], calls)
        self.assertIn(['pdnsutil', 'replace-rrset', 'ornek-alan.com.tr', '@', 'MX', '300', '0 mailserver.purelymail.com.'], calls)
        self.assertIn(['pdnsutil', 'set-kind', 'ornek-alan.com.tr', 'MASTER'], calls)

    def test_protected_domain_refused(self):
        with self.assertRaises(a.Blocked):
            a.create_primary('agfocert.com', [], '100.64.0.2')


class HetznerNewZoneTests(unittest.TestCase):
    def test_new_hetzner_site_gets_netcup_primary_and_secondary(self):
        import panel_ops
        with mock.patch.object(panel_ops.dns, 'call', return_value='198.51.100.7'), \
                mock.patch.object(panel_ops, 'config', return_value={'peer': '100.64.0.2', 'key': '/k'}), \
                mock.patch.object(panel_ops.dns, 'ssh', return_value={'role': 'hetzner', 'tail': '100.64.0.2'}), \
                mock.patch.object(panel_ops.dns, 'tail_ip', return_value='100.64.0.1'), \
                mock.patch.object(a, 'create_primary', return_value={'serial': 7}) as create, \
                mock.patch.object(panel_ops, 'remote', return_value={'backup': '/b'}) as remote:
            r = panel_ops.hetzner_new_zone('ornek-alan.com.tr', no_mail=True)
        self.assertEqual(r['status'], 'netcup-primary-hetzner-secondary')
        rows = create.call_args[0][1]
        self.assertIn({'owner': '@', 'type': 'A', 'content': '198.51.100.7'}, rows)
        self.assertIn({'owner': '@', 'type': 'MX', 'content': '0 .'}, rows)
        remote.assert_called_once_with('adopt-secondary', {'domain': 'ornek-alan.com.tr', 'primary': '100.64.0.1'})


if __name__ == '__main__':
    unittest.main()


class ToSecondaryTests(unittest.TestCase):
    def run_with(self, kind, fail_on=None):
        import tempfile
        from pathlib import Path
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        state = {'kind': kind, 'master': ''}; calls = []
        def call(args, timeout=15, **k):
            calls.append(args)
            if fail_on and args[:2] == ['pdnsutil', fail_on]: raise a.Blocked('command failed: pdnsutil')
            if args[1:2] == ['set-kind']: state['kind'] = {'secondary': 'SLAVE', 'primary': 'MASTER', 'native': 'NATIVE'}[args[3]]
            if args[1:2] == ['change-secondary-zone-primary']: state['master'] = args[3]
            return 'zone'
        with mock.patch.object(a, 'BACKUPS', Path(tmp.name)), mock.patch.object(a.dns, 'call', call), \
             mock.patch.object(a.dns, 'zones', lambda: {'ckara.net': dict(state)}), \
             mock.patch.object(a.dns, 'source_check', lambda ip: ip):
            try: return a.to_secondary('ckara.net', '100.78.30.37'), calls, state
            except a.Blocked: return None, calls, state

    def test_native_zone_becomes_secondary_with_pdns45_command(self):
        r, calls, state = self.run_with('NATIVE')
        self.assertTrue(r['backup'])
        self.assertIn(['pdnsutil', 'change-secondary-zone-primary', 'ckara.net', '100.78.30.37'], calls)
        self.assertNotIn('set-master', [c[1] for c in calls if c[0] == 'pdnsutil'])
        self.assertEqual(state, {'kind': 'SLAVE', 'master': '100.78.30.37'})

    def test_failed_primary_change_restores_kind(self):
        r, calls, state = self.run_with('NATIVE', fail_on='change-secondary-zone-primary')
        self.assertIsNone(r)
        self.assertEqual(state['kind'], 'NATIVE')
