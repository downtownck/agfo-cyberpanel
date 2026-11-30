import contextlib
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import mail_dns as m


NAME = 'parked.tld'
CFG = {'role': 'netcup', 'peer': '192.0.2.2', 'key': '/test/key',
       'primary_ip': '192.0.2.1', 'secondary_ip': '192.0.2.2'}
AUTHORITY = {'parent': 'tld', 'nameservers': sorted(m.dns.NS), 'dnssec': False}


def record(rid, kind, content, owner=NAME, ttl=300, priority=0, disabled=0):
    return dict(id=rid, domain_id=7, name=m._hex(owner), type=m._hex(kind),
                content=m._hex(content), ttl=ttl, prio=priority,
                disabled=disabled, ordername=None, auth=1)


def state():
    return {'domain': NAME,
            'zone': {'id': 7, 'name': m._hex(NAME), 'type': m._hex('NATIVE'), 'master': None},
            'metadata': [], 'has_keys_table': True, 'key_count': 0,
            'records': [
                record(1, 'SOA', 'ns1.agfocert.net hostmaster.agfocert.net 10 10800 3600 1209600 300'),
                record(2, 'NS', 'ns1.agfocert.net'), record(3, 'NS', 'ns2.agfocert.net'),
                record(4, 'A', '192.0.2.77'),
                record(5, 'TXT', '"site-verification=preserve-me"', ttl=600),
                record(6, 'TXT', '"v=DKIM1; k=rsa; p=LONG" "KEY"', owner='default._domainkey.' + NAME),
                record(7, 'TXT', '"v=spf1 " "include:mail.tld -all"', ttl=600),
                record(8, 'MX', 'mail.tld', ttl=3600, priority=10),
                record(9, 'TXT', '"v=DMARC1; p=none"', owner='_dmarc.' + NAME),
                record(10, 'TXT', '"v=spf1 +all"', ttl=600, disabled=1)]}


def prepared(before):
    changes = m._changes(before)
    deleted = {r['id'] for c in changes for r in c['_before']}
    inserted = [c['_after'] for c in changes]
    ids = list(range(101, 101 + len(inserted)))
    soa = m._new_soa(before, 10)
    return changes, deleted, inserted, ids, m._after_state(before, deleted, inserted, ids, soa)


class MailReview(unittest.TestCase):
    def test_exact_scope_preserves_verification_dkim_disabled_and_web(self):
        before = state()
        changes, deleted, inserted, ids, after = prepared(before)
        self.assertEqual(deleted, {7, 8, 9})
        self.assertEqual([c['purpose'] for c in changes], ['mx', 'spf', 'dmarc'])
        self.assertEqual([r for r in before['records'] if r['id'] in (4, 5, 6, 10)],
                         [r for r in after['records'] if r['id'] in (4, 5, 6, 10)])
        self.assertEqual(m._display(inserted[0]), {'content': '.', 'ttl': 3600, 'priority': 0})
        self.assertEqual(m._display(inserted[1])['content'], 'v=spf1 -all')
        self.assertEqual(m._display(inserted[1])['ttl'], 600)
        self.assertEqual(m._display(inserted[2])['content'], m.DMARC)

    def test_chunked_and_escaped_policy_is_classified_without_trimming_payload(self):
        r = record(7, 'TXT', r'"v=spf1\032" "-all"')
        self.assertEqual(m._purpose(r, NAME), 'spf')
        self.assertEqual(m._purpose(record(12, 'TXT', '"a v=spf1 -all"'), NAME), None)
        self.assertEqual(m._purpose(record(12, 'TXT', '"v=spf123 -all"'), NAME), None)

    def test_existing_policy_with_different_chunking_is_idempotent(self):
        after = prepared(state())[-1]
        for r in after['records']:
            if m._purpose(r, NAME) == 'spf': r['content'] = m._hex('"v=spf1 " "-all"')
        self.assertEqual(m._changes(after), [])

    def test_preview_has_real_old_and_new_values_and_no_write(self):
        before = state()
        with patch.object(m, '_inspect', return_value=(CFG, before, 10, AUTHORITY)), \
                patch.object(m, '_transaction') as execute, patch.object(m.dns, 'write_json') as write:
            plan = m.preview(NAME)
        self.assertEqual(plan['changes'][0]['before'][0]['content'], 'mail.tld')
        self.assertEqual(plan['changes'][0]['after'][0]['content'], '.')
        self.assertEqual(plan['changes'][1]['before'][0]['content'], 'v=spf1 include:mail.tld -all')
        self.assertEqual(plan['fingerprint'], m._fingerprint(before))
        self.assertNotIn('preserve-me', json.dumps(plan))
        self.assertFalse(any(k.startswith('_') for c in plan['changes'] for k in c))
        execute.assert_not_called(); write.assert_not_called()

    def test_all_existing_mail_rrs_are_in_review(self):
        before = state()
        before['records'].extend([record(11, 'MX', 'mail2.tld', ttl=3600, priority=20),
                                  record(12, 'TXT', '"v=spf1 +all"', ttl=600)])
        changes = m._changes(before)
        self.assertEqual(len(changes[0]['before']), 2)
        self.assertEqual(len(changes[1]['before']), 2)

    def test_non_dmarc_txt_is_preserved(self):
        before = state()
        before['records'].append(record(11, 'TXT', '"unrelated=value"', owner='_dmarc.' + NAME))
        changes, deleted, _, _, after = prepared(before)
        self.assertNotIn(11, deleted)
        self.assertIn(before['records'][-1], after['records'])

    def test_mixed_apex_txt_ttls_block_without_touching_verification_record(self):
        before = state(); before['records'][4]['ttl'] = 900
        with self.assertRaisesRegex(m.Blocked, 'Mixed TTLs'): m._changes(before)

    def test_signed_and_alias_zones_block(self):
        for row in (record(11, 'DNSKEY', 'key'),
                    record(11, 'CNAME', 'mail-provider.tld', owner='_dmarc.' + NAME),
                    record(11, 'NS', 'mail-provider.tld', owner='_dmarc.' + NAME)):
            before = state(); before['records'].append(row)
            with self.assertRaises(m.Blocked): m._state_checks(before)
        before = state(); before['metadata'].append({'id': 1, 'kind': m._hex('SOA-EDIT'), 'content': m._hex('INCEPTION-INCREMENT')})
        with self.assertRaises(m.Blocked): m._state_checks(before)

    def test_serial_wrap(self):
        self.assertEqual(m._new_soa(state(), 4294967295).split()[2], '0')


class AuthorityChecks(unittest.TestCase):
    def test_protected_and_external_domain_never_resolve_or_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'config.json').write_text(json.dumps(CFG))
            with patch.object(m, 'ROOT', root), patch.object(m, '_resolve') as lookup:
                for name in ('agfocert.net', 'agfo.app', 'agfocert.com'):
                    with self.assertRaisesRegex(m.Blocked, 'Protected'): m._configuration(name)
                lookup.assert_not_called()

    def test_local_primary_identity_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'config.json').write_text(json.dumps(CFG))
            with patch.object(m, 'ROOT', root), \
                    patch.object(m, '_resolve', side_effect=[['192.0.2.1'], ['192.0.2.2']]), \
                    patch.object(m.dns, 'call', return_value='[{"addr_info":[{"local":"192.0.2.9"}]}]'):
                with self.assertRaisesRegex(m.Blocked, 'identity'): m._configuration(NAME)

    def test_tailscale_peer_accepted_only_when_it_proves_hetzner(self):
        cfg = dict(CFG, peer='agfo-hetzner')
        for identity, ok in (({'role': 'hetzner'}, True), ({'role': 'netcup'}, False)):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); (root / 'config.json').write_text(json.dumps(cfg))
                with patch.object(m, 'ROOT', root), \
                        patch.object(m, '_resolve', side_effect=[['192.0.2.1'], ['192.0.2.2']]), \
                        patch.object(m.dns, 'call', return_value='[{"addr_info":[{"local":"192.0.2.1"}]}]'), \
                        patch.object(m.dns, 'ssh', return_value=identity):
                    if ok: self.assertEqual(m._configuration(NAME)['secondary_ip'], '192.0.2.2')
                    else:
                        with self.assertRaisesRegex(m.Blocked, 'differs'): m._configuration(NAME)

    def parent_resolve(self, name, kind):
        return ['parent.tld'] if kind == 'NS' else ['192.0.2.53']

    def test_parent_referral_and_ds_absence_proven(self):
        queries = [({'qr'}, [(NAME, 'NS', n + '.') for n in m.dns.NS]),
                   ({'qr', 'aa'}, [('tld', 'SOA', 'parent.tld host.tld 1 2 3 4 5')])]
        with patch.object(m, '_resolve', side_effect=self.parent_resolve), patch.object(m, '_parent_query', side_effect=queries):
            self.assertEqual(m._delegation(NAME), AUTHORITY)

    def test_external_parent_referral_blocks_even_if_local_zone_matches(self):
        with patch.object(m, '_resolve', side_effect=self.parent_resolve), \
                patch.object(m, '_parent_query', return_value=({'qr'}, [(NAME, 'NS', 'external.tld.')])):
            with self.assertRaisesRegex(m.Blocked, 'Public parent delegation'): m._delegation(NAME)

    def test_public_ds_blocks_unsigned_local_copy(self):
        queries = [({'qr'}, [(NAME, 'NS', n + '.') for n in m.dns.NS]),
                   ({'qr', 'aa'}, [(NAME, 'DS', '123 8 2 AABB')])]
        with patch.object(m, '_resolve', side_effect=self.parent_resolve), patch.object(m, '_parent_query', side_effect=queries):
            with self.assertRaisesRegex(m.Blocked, 'DS/DNSSEC'): m._delegation(NAME)

    def test_parent_hosting_child_does_not_prove_delegation(self):
        with patch.object(m, '_resolve', side_effect=self.parent_resolve), \
                patch.object(m, '_parent_query', return_value=({'qr', 'aa'}, [(NAME, 'NS', n) for n in m.dns.NS])):
            with self.assertRaisesRegex(m.Blocked, 'child zone directly'): m._delegation(NAME)

    def test_myisam_backend_rejected(self):
        with patch.object(m.dns, 'db', return_value='domains\tInnoDB\nrecords\tMyISAM\ndomainmetadata\tInnoDB'):
            with self.assertRaisesRegex(m.Blocked, 'InnoDB'): m._schema()

    def test_wire_verification_includes_unrelated_txt_and_soa(self):
        before = state()
        def answer(ip, owner, kind):
            return 'NOERROR', list(m._wire_rows(before, owner, kind))
        with patch.object(m.dns, 'wire_snapshot', side_effect=answer):
            self.assertTrue(m._verify_wire(before, '192.0.2.1'))
        def missing_verification(ip, owner, kind):
            status, rows = answer(ip, owner, kind)
            if owner == NAME and kind == 'TXT': rows = rows[1:]
            return status, rows
        with patch.object(m.dns, 'wire_snapshot', side_effect=missing_verification):
            self.assertFalse(m._verify_wire(before, '192.0.2.1'))


class TransactionSafety(unittest.TestCase):
    def test_guard_locks_and_covers_entire_zone_metadata_keys_and_binary_content(self):
        before = state(); changes, deleted, inserted, _, _ = prepared(before)
        sql = m._transaction_sql(before, deleted, inserted, m._new_soa(before, 10))
        self.assertIn('SERIALIZABLE', sql)
        for table in ('records', 'domainmetadata', 'cryptokeys'):
            self.assertIn('FROM ' + table + ' WHERE domain_id=7 FOR UPDATE', sql)
        self.assertIn('BINARY `content` <=>', sql)
        self.assertIn('BINARY `name` <=>', sql)
        self.assertIn('`id` <=> 5', sql)  # includes untouched verification TXT in CAS
        self.assertIn('(SELECT COUNT(*) FROM records WHERE domain_id=7)=10', sql)
        for statement in sql.split(';'):
            if statement.strip().startswith(('DELETE', 'INSERT', 'UPDATE')):
                self.assertIn('@agfo_mail_ok=1', statement)
        self.assertNotIn('DROP ', sql)
        self.assertNotIn('site-verification', sql)  # values are hex, not injectable SQL

    def test_raw_content_cannot_inject_sql(self):
        row = record(99, 'TXT', "x'); DELETE FROM domains; --")
        guard = m._row_guard(row, m.RECORD_FIELDS)
        self.assertNotIn('DELETE', guard)
        self.assertIn(m._hex("x'); DELETE FROM domains; --"), guard)

    def test_transaction_not_retried_after_lost_commit_response(self):
        with patch.object(m.dns, 'call', side_effect=['1', m.Blocked('command timeout')]) as command:
            with self.assertRaises(m.Blocked): m._transaction('COMMIT;')
        self.assertEqual(command.call_count, 2)
        self.assertEqual(command.call_args_list[0].kwargs['payload'], 'SELECT 1;')
        self.assertEqual(command.call_args_list[1].kwargs['payload'], 'COMMIT;')
        self.assertIn('--skip-reconnect', command.call_args_list[1].args[0])

    def test_cas_output_is_parsed_only_after_commit(self):
        with patch.object(m.dns, 'call', side_effect=['1', '1\n2\nAGFO-MAIL-CAS:1:101:102:103']):
            self.assertEqual(m._transaction('sql'), (True, [101, 102, 103]))
        with patch.object(m.dns, 'call', side_effect=['1', 'AGFO-MAIL-CAS:0:0:0:0']):
            self.assertEqual(m._transaction('sql'), (False, [0, 0, 0]))


class ApplyFlow(unittest.TestCase):
    def test_busy_sync_lock_is_a_clear_block_before_inspection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (root / 'dns.lock').open('a') as held:
                m.fcntl.flock(held, m.fcntl.LOCK_EX | m.fcntl.LOCK_NB)
                with patch.object(m, 'ROOT', root), patch.object(m, '_inspect') as inspect:
                    with self.assertRaisesRegex(m.Blocked, 'DNS Sync or another DNS change'):
                        m.apply(NAME, '0' * 64, 'APPLY-NO-MAIL')
                    inspect.assert_not_called()

    @contextlib.contextmanager
    def env(self, transaction=None, read=None, wire=True, ssh=None):
        before = state(); changes, deleted, inserted, ids, after = prepared(before)
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root = Path(tmp)
            stack.enter_context(patch.object(m, 'ROOT', root))
            stack.enter_context(patch.object(m, '_inspect', return_value=(CFG, before, 10, AUTHORITY)))
            tx = stack.enter_context(patch.object(m, '_transaction', **(transaction or {'return_value': (True, ids)})))
            stack.enter_context(patch.object(m, '_read_state', return_value=after if read is None else read))
            verify = stack.enter_context(patch.object(m, '_verify_wire', **({'return_value': wire} if isinstance(wire, bool) else {'side_effect': wire})))
            calls = stack.enter_context(patch.object(m.dns, 'call', return_value='OK'))
            stack.enter_context(patch.object(m.dns, 'snapshot', return_value={'serial': 11, 'digest': 'a' * 64}))
            stack.enter_context(patch.object(m.dns, 'tail_ip', return_value='100.64.0.1'))
            remote = stack.enter_context(patch.object(m.dns, 'ssh', **(ssh or {'return_value': {}})))
            yield root, before, after, tx, calls, remote, verify

    def test_apply_backup_then_commit_verify_both_and_preserve_other_records(self):
        with self.env() as (root, before, after, tx, calls, remote, verify):
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertTrue(result['ok']); self.assertTrue(result['verified'])
            self.assertEqual(result['status'], 'applied-and-verified')
            backup = Path(result['backup'])
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            stored = json.loads(backup.read_text())
            self.assertEqual(stored['before'], before)
            self.assertEqual(stored['result']['status'], 'applied-and-verified')
            self.assertEqual(tx.call_count, 1)
            self.assertEqual(remote.call_args.args[2:4], ('peer-apply', NAME))
            self.assertIn(['pdns_control', 'purge', NAME + '$'], [c.args[0] for c in calls.call_args_list])
            self.assertEqual(verify.call_count, 3)

    def test_stale_fingerprint_blocks_before_backup_and_write(self):
        with self.env() as (root, before, after, tx, calls, remote, verify):
            with self.assertRaisesRegex(m.Blocked, 'changed since review'):
                m.apply(NAME, '0' * 64, 'APPLY-NO-MAIL')
            tx.assert_not_called()
            self.assertFalse((root / 'mail-dns-backups').exists())

    def test_missing_confirmation_never_inspects_or_writes(self):
        with patch.object(m, '_inspect') as inspect:
            with self.assertRaises(m.Blocked): m.apply(NAME, '0' * 64, 'YES')
            inspect.assert_not_called()

    def test_atomic_compare_swap_rejects_race_with_no_cache_or_peer_action(self):
        with self.env(transaction={'return_value': (False, [0, 0, 0])}) as (root, before, after, tx, calls, remote, verify):
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertEqual(result['status'], 'stale-plan'); self.assertFalse(result['applied'])
            calls.assert_not_called(); remote.assert_not_called(); verify.assert_not_called()

    def test_secondary_failure_reports_pending_not_completed_verification(self):
        with self.env(ssh={'side_effect': m.Blocked('SSH unavailable')}) as (root, before, after, tx, calls, remote, verify):
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertTrue(result['ok']); self.assertTrue(result['applied'])
            self.assertFalse(result['verified']); self.assertTrue(result['primary_verified'])
            self.assertEqual(result['status'], 'applied-pending-replication')
            self.assertEqual(tx.call_count, 1)

    def test_failed_primary_verify_rolls_back_only_own_state_and_advances_serial(self):
        tx_outcomes = [(True, [101, 102, 103]), (True, [7, 8, 9])]
        with self.env(transaction={'side_effect': tx_outcomes}, wire=[False, True]) as (root, before, after, tx, calls, remote, verify):
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertEqual(result['status'], 'rolled-back'); self.assertFalse(result['applied'])
            self.assertTrue(result['rollback_verified'])
            self.assertEqual(verify.call_args.args[0]['records'][0]['content'], m._hex(m._new_soa(before, 11)))
            remote.assert_not_called()

    def test_committed_no_mail_change_purges_and_verifies_before_notify(self):
        with self.env() as (root, before, after, tx, calls, remote, verify):
            events = []
            tx.side_effect = lambda sql: (events.append('commit') or (True, [101, 102, 103]))
            calls.side_effect = lambda args, **kwargs: (events.append(args[1]) or 'OK')
            verify.side_effect = lambda state, ip: (events.append('verify:' + ip) or True)
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertTrue(result['verified'])
            self.assertEqual(events[:4], ['commit', 'purge', 'verify:' + CFG['primary_ip'], 'notify'])

    def test_rollback_purges_restored_state_before_notify(self):
        outcomes = iter([(True, [101, 102, 103]), (True, [7, 8, 9])])
        answers = iter([False, True])
        with self.env() as (root, before, after, tx, calls, remote, verify):
            events = []
            tx.side_effect = lambda sql: (events.append('commit') or next(outcomes))
            calls.side_effect = lambda args, **kwargs: (events.append(args[1]) or 'OK')
            verify.side_effect = lambda state, ip: (events.append('verify') or next(answers))
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertEqual(result['status'], 'rolled-back')
            self.assertEqual(events, ['commit', 'purge', 'verify', 'commit', 'purge', 'verify', 'notify'])

    def test_unverified_rollback_cannot_announce_stale_answers(self):
        outcomes = [(True, [101, 102, 103]), (True, [7, 8, 9])]
        with self.env(transaction={'side_effect': outcomes}, wire=False) as (root, before, after, tx, calls, remote, verify):
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertEqual(result['status'], 'rolled-back')
            self.assertFalse(result['rollback_verified'])
            self.assertEqual([c.args[0][1] for c in calls.call_args_list], ['purge', 'purge'])

    def test_failed_purge_never_notifies_even_after_rollback(self):
        outcomes = [(True, [101, 102, 103]), (True, [7, 8, 9])]
        with self.env(transaction={'side_effect': outcomes}) as (root, before, after, tx, calls, remote, verify):
            calls.side_effect = m.Blocked('purge failed')
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertEqual(result['status'], 'rolled-back')
            self.assertFalse(result['rollback_verified'])
            self.assertEqual([c.args[0][1] for c in calls.call_args_list], ['purge', 'purge'])
            remote.assert_not_called()

    def test_notification_failure_preserves_verified_committed_dns(self):
        with self.env() as (root, before, after, tx, calls, remote, verify):
            def command(args, **kwargs):
                if args[1] == 'notify':
                    raise m.Blocked('notify failed')
                return 'OK'
            calls.side_effect = command
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertTrue(result['applied'])
            self.assertTrue(result['primary_verified'])
            self.assertFalse(result['verified'])
            self.assertEqual(result['status'], 'applied-pending-replication')
            self.assertEqual(tx.call_count, 1)
            remote.assert_not_called()

    def test_rollback_refuses_concurrent_edit(self):
        changed = prepared(state())[-1]; changed['records'][3]['content'] = m._hex('192.0.2.99')
        with self.env(transaction={'side_effect': [(True, [101, 102, 103]), (False, [0, 0, 0])]}, read=changed) as (root, before, after, tx, calls, remote, verify):
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertEqual(result['status'], 'rollback-blocked'); self.assertTrue(result['applied'])
            self.assertFalse(result['ok']); remote.assert_not_called()
            self.assertIn(m._hex('192.0.2.77'), tx.call_args.args[0])
            self.assertNotIn(m._hex('192.0.2.99'), tx.call_args.args[0])

    def test_uncertain_commit_is_not_retried_or_claimed_reverted(self):
        with self.env(transaction={'side_effect': m.Blocked('lost connection')}) as (root, before, after, tx, calls, remote, verify):
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertEqual(result['status'], 'apply-outcome-unknown')
            self.assertIsNone(result['applied']); self.assertEqual(tx.call_count, 1)
            calls.assert_not_called(); remote.assert_not_called()

    def test_uncertain_rollback_is_not_claimed_applied_or_restored(self):
        with self.env(transaction={'side_effect': [(True, [101, 102, 103]), m.Blocked('connection lost')]}, wire=False) as (root, before, after, tx, calls, remote, verify):
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertEqual(result['status'], 'rollback-blocked')
            self.assertIsNone(result['applied']); self.assertEqual(tx.call_count, 2)

    def test_primary_changed_during_replication_requires_review(self):
        with self.env(wire=[True, True, False]) as (root, before, after, tx, calls, remote, verify):
            result = m.apply(NAME, m._fingerprint(before), 'APPLY-NO-MAIL')
            self.assertEqual(result['status'], 'applied-needs-review')
            self.assertFalse(result['ok']); self.assertFalse(result['primary_verified'])

    def test_already_configured_requires_secondary_check_for_verified_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            after = prepared(state())[-1]
            with patch.object(m, 'ROOT', Path(tmp)), \
                    patch.object(m, '_inspect', return_value=(CFG, after, 11, AUTHORITY)), \
                    patch.object(m, '_verify_wire', return_value=False), \
                    patch.object(m, '_transaction') as tx:
                result = m.apply(NAME, m._fingerprint(after), 'APPLY-NO-MAIL')
                self.assertFalse(result['verified']); self.assertFalse(result['applied'])
                self.assertEqual(result['status'], 'already-configured-pending-replication')
                tx.assert_not_called()


if __name__ == '__main__':
    unittest.main()
