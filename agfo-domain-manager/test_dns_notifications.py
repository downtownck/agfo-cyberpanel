"""Notification ordering and legacy reconciliation behavior, without live DNS."""
import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import dns_sync as dns


NAME = 'example.tld'
PRIMARY = '100.64.0.1'
SECONDARY = '100.64.0.2'


class Publish(unittest.TestCase):
    def test_zone_cache_is_cleared_before_notification(self):
        with patch.object(dns, 'call', return_value='OK') as command:
            dns.publish_zone(NAME)
        self.assertEqual([c.args[0] for c in command.call_args_list], [
            ['pdns_control', 'purge', NAME + '$'],
            ['pdns_control', 'notify', NAME],
        ])

    def test_failed_purge_cannot_notify(self):
        with patch.object(dns, 'call', side_effect=dns.Blocked('purge failed')) as command:
            with self.assertRaisesRegex(dns.Blocked, 'purge failed'):
                dns.publish_zone(NAME)
        self.assertEqual(command.call_count, 1)
        self.assertEqual(command.call_args.args[0][1], 'purge')

    def test_invalid_domain_cannot_run_a_command(self):
        with patch.object(dns, 'call') as command:
            with self.assertRaises(ValueError):
                dns.publish_zone('example.tld; notify *')
        command.assert_not_called()

    def test_authoritative_serial_is_checked_after_purge_before_notify(self):
        events = []
        with patch.object(dns, 'call', side_effect=lambda args: events.append(args[1])), \
                patch.object(dns, 'soa', side_effect=lambda ip, name: (events.append('verify') or 10)):
            dns.publish_zone(NAME, primary=PRIMARY, expected_serial=10)
        self.assertEqual(events, ['purge', 'verify', 'notify'])

    def test_stale_primary_after_purge_is_not_notified(self):
        with patch.object(dns, 'call', return_value='OK') as command, \
                patch.object(dns, 'soa', return_value=9):
            with self.assertRaisesRegex(dns.Blocked, 'differs after cache purge'):
                dns.publish_zone(NAME, primary=PRIMARY, expected_serial=10)
        self.assertEqual([c.args[0][1] for c in command.call_args_list], ['purge'])

    def test_partial_verification_arguments_never_mutate(self):
        with patch.object(dns, 'call') as command:
            with self.assertRaises(dns.Blocked):
                dns.publish_zone(NAME, expected_serial=10)
        command.assert_not_called()


class ReconcileNotifications(unittest.TestCase):
    @contextlib.contextmanager
    def environment(self, kind='PRIMARY', failure=None, already_equal=False, name=NAME):
        snap = {'serial': 10, 'digest': 'a' * 64, 'count': 3, 'rrsets': [],
                'ns': sorted(dns.NS), 'signed': False,
                'meta': {'ALLOW-AXFR-FROM': [SECONDARY], 'ALSO-NOTIFY': [SECONDARY]}}
        secondary = dict(snap, kind='secondary', served=10)
        events = []

        def peer(_peer, _key, action, *args):
            if action == 'identity':
                return {'role': 'hetzner', 'tail': SECONDARY}
            if action == 'peer-status':
                return secondary if already_equal else {'kind': 'missing'}
            self.assertEqual(action, 'peer-apply')
            events.append('transfer')
            if failure == 'retrieve':
                raise dns.Blocked('secondary retrieval failed')
            return secondary

        def command(args, **kwargs):
            events.append(args[1])
            if args[1] == failure:
                raise dns.Blocked(failure + ' failed')
            return 'OK'

        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(dns, 'ROOT', Path(tmp)))
            stack.enter_context(patch.object(dns, 'tail_ip', return_value=PRIMARY))
            stack.enter_context(patch.object(dns, 'zones', return_value={name: {'kind': kind, 'master': ''}}))
            stack.enter_context(patch.object(dns, 'snapshot', return_value=snap))
            stack.enter_context(patch.object(dns, 'soa', return_value=10))
            stack.enter_context(patch.object(dns, 'ssh', side_effect=peer))
            stack.enter_context(patch.object(dns, 'call', side_effect=command))
            yield events

    def run_sync(self, apply=True, **kwargs):
        return dns.run_sync({'peer': '192.0.2.2', 'key': '/unused', 'auto_acl': False}, apply=apply, **kwargs)

    def test_primary_purges_then_notifies_and_still_verifies_transfer(self):
        for kind in ('PRIMARY', 'MASTER'):
            with self.subTest(kind=kind), self.environment(kind=kind) as events:
                result = self.run_sync()
                self.assertEqual(events, ['purge', 'notify', 'transfer'])
                self.assertEqual(result['rows'][0]['status'], 'in-sync')

    def test_native_zone_keeps_explicit_transfer_without_conversion(self):
        with self.environment(kind='NATIVE') as events:
            result = self.run_sync()
        self.assertEqual(events, ['purge', 'transfer'])
        self.assertEqual(result['rows'][0]['status'], 'in-sync')

    def test_plan_performs_no_cache_metadata_or_notification_changes(self):
        with self.environment() as events:
            result = self.run_sync(apply=False)
        self.assertEqual(events, [])
        self.assertEqual(result['rows'][0]['status'], 'create')

    def test_equal_zone_does_not_generate_repeated_notifications(self):
        with self.environment(already_equal=True) as events:
            result = self.run_sync()
        self.assertEqual(events, [])
        self.assertEqual(result['rows'][0]['status'], 'in-sync')

    def test_failed_purge_stops_notification_and_transfer(self):
        with self.environment(failure='purge') as events:
            result = self.run_sync()
        self.assertEqual(events, ['purge'])
        self.assertEqual(result['rows'][0]['status'], 'blocked')

    def test_notify_failure_is_visible_and_preserves_explicit_transfer(self):
        with self.environment(failure='notify') as events:
            result = self.run_sync()
        self.assertEqual(events, ['purge', 'notify', 'transfer'])
        self.assertEqual(result['rows'][0]['status'], 'in-sync')
        self.assertFalse(result['rows'][0]['notification_queued'])
        self.assertIn('NOTIFY could not be queued', result['rows'][0]['notification_warning'])
        self.assertEqual(result['health'], 'warning')
        self.assertEqual(result['errors'], 0)

    def test_external_authority_never_notifies_or_changes_metadata(self):
        with self.environment(name='agfocert.com') as events:
            result = self.run_sync()
        self.assertEqual(events, [])
        self.assertEqual(result['rows'][0]['status'], 'excluded')

    def test_manual_refresh_runs_all_phases_even_when_already_equal(self):
        history = []
        with self.environment(already_equal=True) as events:
            result = self.run_sync(force=True, progress=history.append)
        self.assertEqual(events, ['purge', 'notify', 'transfer'])
        self.assertEqual(result['rows'][0]['status'], 'in-sync')
        self.assertEqual([(e['step'], e['state']) for e in history], [
            (step, state) for step in ('purge', 'notify', 'retrieve', 'soa_compare')
            for state in ('running', 'completed')])
        self.assertTrue(all(e['domain'] == NAME and e['message'] for e in history))

    def test_manual_purge_failure_records_error_and_skipped_downstream_steps(self):
        history = []
        with self.environment(already_equal=True, failure='purge') as events:
            result = self.run_sync(force=True, progress=history.append)
        self.assertEqual(events, ['purge'])
        self.assertEqual(result['health'], 'error')
        self.assertIn(('purge', 'failed'), [(e['step'], e['state']) for e in history])
        self.assertEqual([e['step'] for e in history if e['state'] == 'skipped'],
                         ['notify', 'retrieve', 'soa_compare'])

    def test_manual_notification_failure_records_warning_and_successful_retrieval(self):
        history = []
        with self.environment(already_equal=True, failure='notify') as events:
            result = self.run_sync(force=True, progress=history.append)
        self.assertEqual(events, ['purge', 'notify', 'transfer'])
        self.assertEqual(result['health'], 'warning')
        outcomes = {e['step']: e['state'] for e in history}
        self.assertEqual(outcomes['notify'], 'failed')
        self.assertEqual(outcomes['retrieve'], 'completed')
        self.assertEqual(outcomes['soa_compare'], 'completed')

    def test_manual_retrieval_failure_is_visible_and_never_claims_comparison_success(self):
        history = []
        with self.environment(already_equal=True, failure='retrieve') as events:
            result = self.run_sync(force=True, progress=history.append)
        self.assertEqual(result['health'], 'error')
        self.assertEqual(result['rows'][0]['reason'], 'secondary retrieval failed')
        outcomes = {e['step']: e['state'] for e in history}
        self.assertEqual(outcomes['retrieve'], 'failed')
        self.assertEqual(outcomes['soa_compare'], 'skipped')

    def test_manual_external_zone_is_excluded_without_command_execution(self):
        history = []
        with self.environment(name='agfocert.com') as events:
            result = self.run_sync(force=True, progress=history.append)
        self.assertEqual(events, [])
        self.assertEqual(result['rows'][0]['status'], 'excluded')
        self.assertEqual([e['state'] for e in history], ['skipped'] * 4)

    def test_force_without_apply_is_rejected_before_any_dns_lookup(self):
        with patch.object(dns, 'tail_ip') as query:
            with self.assertRaises(dns.Blocked):
                self.run_sync(apply=False, force=True)
        query.assert_not_called()


if __name__ == '__main__':
    unittest.main()
