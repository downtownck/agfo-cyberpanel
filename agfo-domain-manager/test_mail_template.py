import base64
import copy
import json
import os
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

import mail_template as mail



def _fake_abs(zone, owner):
    # pdnsutil 4.x: rrset names are relative to the zone, '@' is the apex
    return zone if owner == '@' else owner + '.' + zone

class MailTemplateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.root = self.base / 'state'
        self.root.mkdir(mode=0o700)
        self.keys = self.base / 'keys'
        self.keys.mkdir(mode=0o750)
        self.name = 'mail.example.test'
        self.account = 'first@' + self.name
        self.keytable = self.base / 'KeyTable'
        self.signingtable = self.base / 'SigningTable'
        self.keytable.write_text('other._domainkey.other.test other.test:other:/keys/other.private\n')
        self.signingtable.write_text('*@other.test other._domainkey.other.test\n')
        self.relay = self.base / 'relay_by_sender'
        self.settings = {'role': 'netcup', 'server_ipv4': '192.0.2.25', 'mail_host': 'smtp.example.test',
                         'primary_ns': 'ns1.example.test', 'secondary_ns': 'ns2.example.test',
                         'notify_targets': ['100.64.0.2'], 'key_root': str(self.keys),
                         'keytable': str(self.keytable), 'signingtable': str(self.signingtable),
                         'relay_by_sender': str(self.relay), 'dkim_supported': True,
                         'external_domains': {}, 'pending_domains': [], 'dns_mode': 'auto'}
        self.template = {'id': 'self-hosted', 'mx': [{'host': '@', 'prio': 10, 'target': '{mail_host}.'}],
                         'spf': 'v=spf1 a mx ip4:{server_ipv4} ~all',
                         'dmarc': 'v=DMARC1; p=none; adkim=r; aspf=r',
                         'dkim': {'bits': 2048, 'selector': 's{yyyy}', 'ttl': 3600}, 'ttl': 3600}
        self.none = {'id': 'none', 'mx': [{'host': '@', 'prio': 0, 'target': '.'}],
                     'spf': 'v=spf1 -all', 'dmarc': 'v=DMARC1; p=reject; sp=reject; adkim=s; aspf=s', 'ttl': 3600}
        self.key = base64.b64encode(b'K' * 294).decode()
        self.otherkey = self.key[:-12] + base64.b64encode(b'DIFFERENT').decode()
        self.rows = [self.rr(self.name, 'SOA', 'ns1.example.test. hostmaster.example.test. 10 3600 900 604800 300'),
                     self.rr(self.name, 'NS', 'ns1.example.test.'), self.rr(self.name, 'NS', 'ns2.example.test.'),
                     self.rr(self.name, 'TXT', '"google-site-verification=preserve-me"'),
                     self.rr(self.name, 'TXT', '"v=spf1 -all"')]
        self.kind = 'NATIVE'
        self.metadata = {'ALSO-NOTIFY': ['100.64.0.3']}
        self.accounts = []
        self.calls = []
        self.counters = {'genkey': 0, 'createEmail': 0, 'sendmail': 0}
        self.cp_error = False
        self.break_signer = False
        self.dns_bad_key = False
        self.local_bad_signature = False
        self.failure = None
        self.silent_noop = None
        self.sent_message = ''
        self.start(patch.object(mail.mail_config, 'settings', side_effect=lambda **k: copy.deepcopy(self.settings)))
        self.start(patch.object(mail.mail_config, 'template', side_effect=lambda profile, **k: copy.deepcopy(self.none if profile == 'none' else self.template)))
        self.start(patch.object(mail, 'command', side_effect=self.command))
        self.start(patch.object(mail.dns_sync, 'zones', side_effect=lambda: {self.name: {'kind': self.kind, 'master': 'primary' if self.kind == 'SLAVE' else ''}}))
        self.start(patch.object(mail.dns_sync, 'snapshot', side_effect=lambda n: {'meta': copy.deepcopy(self.metadata), 'signed': False}))
        self.start(patch.object(mail.dns_sync, 'db', return_value=''))
        self.start(patch.object(mail.pwd, 'getpwnam', return_value=types.SimpleNamespace(pw_uid=os.geteuid())))
        self.start(patch.object(mail.grp, 'getgrnam', return_value=types.SimpleNamespace(gr_gid=os.getegid())))
        self.start(patch.object(mail, 'PROPAGATION_SECONDS', 0))
        self.start(patch.object(mail, 'DELIVERY_SECONDS', 0))

    def start(self, patcher):
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def rr(self, owner, kind, content, ttl=3600):
        return {'owner': owner, 'type': kind, 'ttl': ttl, 'content': content}

    def command(self, argv, timeout=20, input_text=None):
        self.calls.append(list(argv))
        if self.failure and argv[:len(self.failure)] == self.failure:
            self.failure = None
            raise mail.MailError('Injected command failure')
        if self.silent_noop and argv[:len(self.silent_noop)] == self.silent_noop:
            return ''
        if argv[:2] == ['cyberpanel', 'listWebsitesJson']:
            return json.dumps([{'domain': self.name}])
        if argv[:2] == ['cyberpanel', 'listEmailsJson']:
            return json.dumps(json.dumps([{'email': value} for value in self.accounts]))
        if argv[:2] == ['cyberpanel', 'createEmail']:
            self.counters['createEmail'] += 1
            if self.cp_error:
                return json.dumps({'success': 1, 'errorMessage': 'account refused'})
            # argparse reads a separate '-...' value as an option: require the '=' form
            self.assertFalse('--password' in argv)
            self.assertTrue(any(item.startswith('--password=') for item in argv))
            self.accounts.append(argv[argv.index('--userName') + 1] + '@' + self.name)
            if self.break_signer:
                self.keytable.write_text('default._domainkey.' + self.name + ' ' + self.name + ':default:/unknown/default.private\n')
                self.signingtable.write_text('*@' + self.name + ' default._domainkey.' + self.name + '\n')
            return json.dumps({'success': 1, 'errorMessage': 'None'})
        if argv[0] == 'dig':
            name, kind = argv[-2:]
            if kind == 'PTR':
                return self.settings['mail_host'] + '.\n'
            rows = [row['content'] for row in self.rows if row['owner'] == name and row['type'] == kind]
            if kind == 'TXT' and '._domainkey.' in name and self.dns_bad_key and rows:
                return mail.dkim_value(self.otherkey)
            return '\n'.join(rows)
        if argv[:2] == ['pdnsutil', 'list-zone']:
            return '\n'.join(row['owner'] + '. ' + str(row['ttl']) + ' IN ' + row['type'] + ' ' + row['content'] for row in self.rows)
        if argv[:2] == ['pdns_control', 'current-config']:
            return 'primary=yes\ngmysql-password=hidden-secret\n'
        if argv[:2] == ['pdnsutil', 'replace-rrset']:
            owner, kind, ttl = argv[3:6]
            owner = _fake_abs(argv[2], owner)
            self.rows = [row for row in self.rows if (row['owner'], row['type']) != (owner, kind)]
            self.rows.extend(self.rr(owner, kind, value, int(ttl)) for value in argv[6:])
            return ''
        if argv[:2] == ['pdnsutil', 'delete-rrset']:
            owner, kind = argv[3:5]
            owner = _fake_abs(argv[2], owner)
            self.rows = [row for row in self.rows if (row['owner'], row['type']) != (owner, kind)]
            return ''
        if argv[:2] == ['pdnsutil', 'set-kind']:
            self.kind = argv[-1].upper()
            return ''
        if argv[:2] == ['pdnsutil', 'add-meta']:
            self.metadata.setdefault(argv[3], []).append(argv[4])
            return ''
        if argv[:2] == ['pdnsutil', 'set-meta']:
            self.metadata[argv[3]] = argv[4:]
            return ''
        if argv[:2] == ['pdnsutil', 'increase-serial']:
            for row in self.rows:
                if row['owner'] == argv[2] and row['type'] == 'SOA':
                    fields = row['content'].split()
                    fields[2] = str((int(fields[2]) + 1) % (2 ** 32))
                    row['content'] = ' '.join(fields)
            return ''
        if argv[0] == 'opendkim-genkey':
            self.counters['genkey'] += 1
            folder = Path(argv[argv.index('-D') + 1])
            selector = argv[argv.index('-s') + 1]
            (folder / (selector + '.private')).write_text('private fixture')
            (folder / (selector + '.txt')).write_text(mail.dkim_value(self.key))
            return ''
        if argv[:2] == ['openssl', 'pkey']:
            return '-----BEGIN PUBLIC KEY-----\n' + self.key + '\n-----END PUBLIC KEY-----\n'
        if argv[0] == '/usr/sbin/sendmail':
            self.counters['sendmail'] += 1
            self.sent_message = input_text
            return ''
        if argv[0] == 'doveadm':
            if not self.sent_message:
                return '[]'
            selector = 'wrong' if self.local_bad_signature else mail.signer_info(self.name, self.settings)['selector']
            message = 'DKIM-Signature: v=1; d=' + self.name + '; s=' + selector + '; b=example;\n' + self.sent_message
            return json.dumps([{'text': message}])
        if argv[0] == 'opendkim-testmsg' or argv[:2] == ['systemctl', 'restart'] or argv[0] == 'pdns_control':
            return ''
        if argv[:2] == ['systemctl', 'show']:
            return 'loaded\n' if argv[2] == 'lsws.service' else 'not-found\n'
        if argv[:2] == ['systemctl', 'is-active']:
            return ''
        raise AssertionError('Unexpected command ' + str(argv[:2]))

    def plan(self, **kwargs):
        data = {'domain': self.name, 'account': self.account, 'profile': 'self-hosted', 'operation': 'apply'}
        data.update(kwargs)
        return mail.preview(data, self.root)

    def execute(self, plan, end='result', state=None):
        state = state or {'job_id': '1' * 16}
        results = []
        for step in mail.STEPS:
            results.append(mail.execute_step(plan, step, state, self.root))
            if step == end:
                break
        return state, results

    def test_plan_reads_only_and_contains_nine_steps(self):
        plan = self.plan()
        self.assertEqual([row['id'] for row in plan['steps']], list(mail.STEPS))
        self.assertFalse(any(call[0] in ('opendkim-genkey', 'systemctl', '/usr/sbin/sendmail') for call in self.calls))
        self.assertFalse(any(call[:2] in (['pdnsutil', 'replace-rrset'], ['cyberpanel', 'createEmail']) for call in self.calls))
        self.assertFalse((self.root / 'mail-domains').exists())
        self.assertNotIn('hidden-secret', json.dumps(plan))

    def test_full_flow_preserves_verification_txt_and_command_order(self):
        state, results = self.execute(self.plan())
        apex = [mail._txt(row['content']) for row in self.rows if row['owner'] == self.name and row['type'] == 'TXT']
        self.assertIn('google-site-verification=preserve-me', apex)
        self.assertIn('v=spf1 a mx ip4:192.0.2.25 ~all', apex)
        self.assertEqual(self.kind, 'PRIMARY')
        self.assertEqual(self.metadata['ALSO-NOTIFY'], ['100.64.0.3', '100.64.0.2'])
        publish = [call[:2] for call in self.calls if call[:2] in (['pdnsutil', 'increase-serial'], ['pdns_control', 'purge'], ['pdns_control', 'notify'])]
        self.assertEqual(publish[-3:], [['pdnsutil', 'increase-serial'], ['pdns_control', 'purge'], ['pdns_control', 'notify']])
        self.assertTrue(results[-1]['ready'])
        self.assertEqual(self.counters, {'genkey': 1, 'createEmail': 1, 'sendmail': 1})
        self.assertTrue(all(row['ok'] for row in results[-1]['checks']))
        self.assertIn('other.test', self.keytable.read_text())
        self.assertIn('other.test', self.signingtable.read_text())
        secret = json.loads((self.root / 'mail-secrets' / ('1' * 16 + '.json')).read_text())
        self.assertNotIn(secret['password'], json.dumps(state))
        self.assertEqual((self.keys / self.name / (state['selector'] + '.private')).stat().st_mode & 0o777, 0o600)

    def test_same_year_rotation_starts_b_never_default(self):
        self.assertEqual(mail._next_selector({'s2026'}, 2026), 's2026b')
        self.assertEqual(mail._next_selector({'s2026', 's2026b'}, 2026), 's2026c')
        self.assertEqual(mail._next_selector(set(), 2026), 's2026')

    def test_reapply_twice_retains_key_no_duplicate_dns(self):
        self.execute(self.plan())
        for value in ('2', '3'):
            plan = self.plan(operation='reapply')
            self.execute(plan, state={'job_id': value * 16})
        self.assertEqual(self.counters['genkey'], 1)
        self.assertEqual(self.counters['createEmail'], 1)
        self.assertEqual(len(self.rows), len({json.dumps(row, sort_keys=True) for row in self.rows}))

    def test_second_account_repair_resets_no_keys(self):
        self.execute(self.plan())
        selector = mail.read_registry(self.name, self.root)['selector']
        self.break_signer = True
        plan = self.plan(account='second')
        state, results = self.execute(plan, state={'job_id': '2' * 16})
        self.assertEqual(mail.signer_info(self.name, self.settings)['selector'], selector)
        self.assertTrue(results[5]['repaired'])
        self.assertEqual(self.counters['genkey'], 1)
        self.assertIn('CyberPanel sonrası imzalayıcı satırları onarıldı', state['warnings'])

    def test_cli_success_one_with_error_message_fails(self):
        self.cp_error = True
        with self.assertRaisesRegex(mail.MailError, 'errorMessage'):
            self.execute(self.plan())
        self.assertEqual(self.accounts, [])
        self.assertEqual(self.counters['sendmail'], 0)

    def test_external_zone_never_writes_dns(self):
        self.settings['external_domains'] = {self.name: 'Provider'}
        plan = self.plan()
        original = copy.deepcopy(self.rows)
        state, results = self.execute(plan)
        self.assertEqual(plan['dns_mode'], 'external')
        self.assertEqual(self.rows, original)
        self.assertEqual(self.kind, 'NATIVE')
        self.assertFalse(any(call[0] in ('pdnsutil', 'pdns_control') for call in self.calls))
        self.assertTrue(results[-1]['external_records'])
        self.assertFalse(results[-1]['ready'])
        self.assertTrue(any(call[0] == 'dig' for call in self.calls))

    def test_secondary_treated_external_never_promoted(self):
        self.kind = 'SLAVE'
        plan = self.plan()
        self.execute(plan)
        self.assertEqual(self.kind, 'SLAVE')
        self.assertEqual(plan['dns_mode'], 'external')
        self.assertFalse(any(call[:2] == ['pdnsutil', 'set-kind'] for call in self.calls))

    def test_changed_fingerprint_blocks_all_effects(self):
        plan = self.plan()
        self.rows.append(self.rr(self.name, 'TXT', '"new-verification"'))
        with self.assertRaisesRegex(mail.MailError, 'yeniden planlayın'):
            self.execute(plan)
        self.assertEqual(self.counters['genkey'], 0)

    def test_full_public_key_compared_not_prefix(self):
        state, results = self.execute(self.plan(), end='signer_recheck')
        plan = self.plan(operation='reapply')
        self.dns_bad_key = True
        values = mail.verify_records(plan, state)
        self.assertEqual(self.key[:20], self.otherkey[:20])
        self.assertTrue(all(not row['dkim'] for row in values))

    def test_local_signature_requires_actual_message_correct_selector(self):
        self.local_bad_signature = True
        state, results = self.execute(self.plan())
        dkim = next(row for row in results[-1]['checks'] if row['name'] == 'dkim')
        self.assertFalse(dkim['ok'])
        self.assertFalse(results[-1]['ready'])
        self.assertFalse(any(call[0] == 'opendkim-testmsg' for call in self.calls))
        self.assertTrue(any(call[0] == 'doveadm' and 'Message-ID' in call for call in self.calls))

    def test_mail_none_keeps_accounts_keys_signer_and_other_txt(self):
        self.accounts = [self.account]
        original = self.keytable.read_text(), self.signingtable.read_text()
        state, results = self.execute(self.plan(profile='none', account=''))
        self.assertEqual(self.accounts, [self.account])
        self.assertEqual((self.keytable.read_text(), self.signingtable.read_text()), original)
        self.assertEqual(self.counters, {'genkey': 0, 'createEmail': 0, 'sendmail': 0})
        self.assertTrue(any(row['type'] == 'MX' and row['content'] == '0 .' for row in self.rows))
        self.assertTrue(results[-1]['ready'])

    def test_pending_domain_blocks_before_system_reads(self):
        self.settings['pending_domains'] = [self.name]
        with self.assertRaisesRegex(mail.MailError, 'kararını bekliyor'):
            self.plan()
        self.assertEqual(self.calls, [])

    def test_ptr_warning_does_not_stop_provisioning(self):
        query = mail.query
        def fail_ptr(name, kind, server):
            if kind == 'PTR':
                raise mail.MailError('PTR unavailable')
            return query(name, kind, server)
        with patch.object(mail, 'query', side_effect=fail_ptr):
            state, results = self.execute(self.plan())
        self.assertFalse(state['ptr']['ok'])
        self.assertEqual(self.counters['createEmail'], 1)
        self.assertFalse(results[-1]['ready'])

    def test_txt_chunks_255_octets_max_and_exact_reassembly(self):
        logical = 'v=DKIM1; k=rsa; p=' + self.key
        text = mail.txt_chunks(logical)
        self.assertEqual(mail._txt(text), logical)
        for part in __import__('re').findall(r'"([^"]*)"', text):
            self.assertLessEqual(len(part.encode()), 255)
        unicode_text = 'ç' * 300
        self.assertEqual(mail._txt(mail.txt_chunks(unicode_text)), unicode_text)

    def test_purge_failure_never_notifies_and_can_resume(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='signer_tables')
        self.failure = ['pdns_control', 'purge']
        with self.assertRaises(mail.MailError):
            mail.execute_step(plan, 'dns_records', state, self.root)
        self.assertFalse(any(call[:2] == ['pdns_control', 'notify'] for call in self.calls))
        mail.execute_step(plan, 'dns_records', state, self.root)
        self.assertTrue(state['dns_published'])
        self.assertEqual(len(self.rows), len({json.dumps(row, sort_keys=True) for row in self.rows}))

    def test_key_step_resume_does_not_generate_again(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='dkim_key')
        mail.execute_step(plan, 'dkim_key', state, self.root)
        self.assertEqual(self.counters['genkey'], 1)

    def test_key_folder_group_readable_under_strict_umask(self):
        old = os.umask(0o077)
        try:
            plan = self.plan()
            self.execute(plan, end='dkim_key')
        finally:
            os.umask(old)
        self.assertEqual(os.stat(str(self.keys / self.name)).st_mode & 0o777, 0o750)

    def test_existing_0700_key_folder_is_repaired(self):
        (self.keys / self.name).mkdir(mode=0o700)
        os.chmod(str(self.keys / self.name), 0o700)
        plan = self.plan()
        self.execute(plan, end='dkim_key')
        self.assertEqual(os.stat(str(self.keys / self.name)).st_mode & 0o750, 0o750)

    def test_existing_default_adopted_without_rotating(self):
        folder = self.keys / self.name
        folder.mkdir()
        private = folder / 'default.private'
        private.write_text('existing private')
        self.keytable.write_text('default._domainkey.' + self.name + ' ' + self.name + ':default:' + str(private) + '\n')
        self.signingtable.write_text('*@' + self.name + ' default._domainkey.' + self.name + '\n')
        self.rows.append(self.rr('default._domainkey.' + self.name, 'TXT', mail.dkim_value(self.key)))
        adopted = mail.adopt_existing(self.name, self.root)
        self.assertEqual(adopted['selector'], 'default')
        self.assertTrue(adopted['monitor_only'])
        self.execute(self.plan())
        self.assertEqual(self.counters['genkey'], 0)
        self.assertEqual(mail.signer_info(self.name, self.settings)['selector'], 'default')

    def test_rotation_retains_old_dns_seven_days(self):
        self.execute(self.plan())
        original = mail.read_registry(self.name, self.root)['selector']
        self.execute(self.plan(operation='rotate'), state={'job_id': '2' * 16})
        registry = mail.read_registry(self.name, self.root)
        self.assertNotEqual(registry['selector'], original)
        self.assertTrue(any(row['owner'] == original + '._domainkey.' + self.name for row in self.rows))
        entry = registry['retired_keys'][0]
        self.assertEqual(mail.retire_expired(self.root, entry['delete_after'] - 1), [])
        removed = mail.retire_expired(self.root, entry['delete_after'] + 1)
        self.assertEqual(removed[0]['state'], 'removed')
        self.assertFalse(any(row['owner'] == original + '._domainkey.' + self.name for row in self.rows))

    def test_retired_external_key_has_manual_instruction_no_dns_calls(self):
        record = {'domain': self.name, 'selector': 's2026b', 'dns_mode': 'external',
                  'retired_keys': [{'selector': 's2026', 'delete_after': 1, 'dns_mode': 'external'}]}
        mail.write_registry(record, self.root)
        result = mail.retire_expired(self.root, 2)
        self.assertEqual(result[0]['state'], 'manual')
        self.assertEqual(self.calls, [])

    def test_rollback_restores_actual_dns_and_signer_preserves_mailbox(self):
        original_rows = copy.deepcopy(self.rows)
        original_key = self.keytable.read_text()
        original_signing = self.signingtable.read_text()
        original_metadata = copy.deepcopy(self.metadata)
        plan = self.plan()
        state, unused = self.execute(plan)
        result = mail.rollback(plan, state, self.root)
        self.assertTrue(result['ok'])
        self.assertEqual(sorted((row for row in self.rows if row['type'] != 'SOA'), key=json.dumps),
                         sorted((row for row in original_rows if row['type'] != 'SOA'), key=json.dumps))
        self.assertEqual(mail.dns_sync.serial_cmp(mail._serial(self.rows, self.name),
                                                  mail._serial(original_rows, self.name)), 1)
        self.assertEqual(self.keytable.read_text(), original_key)
        self.assertEqual(self.signingtable.read_text(), original_signing)
        self.assertEqual(self.kind, 'NATIVE')
        self.assertEqual(self.metadata, original_metadata)
        self.assertIn(self.account, self.accounts)
        self.assertTrue(result['warnings'])

    def test_rollback_does_not_overwrite_later_dns_edit(self):
        plan = self.plan()
        state, unused = self.execute(plan)
        self.rows = [row for row in self.rows if not (row['owner'] == self.name and row['type'] == 'MX')]
        self.rows.append(self.rr(self.name, 'MX', '10 elsewhere.test.'))
        result = mail.rollback(plan, state, self.root)
        self.assertFalse(result['ok'])
        self.assertTrue(any(row['content'] == '10 elsewhere.test.' for row in self.rows))

    def test_signer_restart_failure_resumes_before_next_step(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='dkim_key')
        self.failure = ['systemctl', 'restart']
        with self.assertRaises(mail.MailError):
            mail.execute_step(plan, 'signer_tables', state, self.root)
        self.assertTrue(state['signer_restart_required'])
        mail.execute_step(plan, 'signer_tables', state, self.root)
        self.assertFalse(state['signer_restart_required'])

    def test_account_checkpoint_never_exposes_password(self):
        snapshots = []
        plan = self.plan()
        state, unused = self.execute(plan, end='dns_records')
        mail.execute_step(plan, 'mail_account', state, self.root, checkpoint=lambda value: snapshots.append(copy.deepcopy(value)))
        secret = json.loads((self.root / 'mail-secrets' / ('1' * 16 + '.json')).read_text())
        self.assertNotIn(secret['password'], json.dumps(snapshots))

    def test_mailbox_address_cannot_escape_domain_or_be_shell_argument(self):
        for value in ('-x', 'a@wrong.test', 'a\nBcc:x', '../bad', 'a..b'):
            with self.assertRaises((mail.MailError, ValueError)):
                self.plan(account=value)

    def test_invalid_server_defaults_block_before_any_mutation(self):
        for field in ('server_ipv4', 'mail_host'):
            original = self.settings[field]
            self.settings[field] = ''
            with self.assertRaisesRegex(mail.MailError, 'IPv4'):
                self.plan()
            self.settings[field] = original
        self.assertEqual(self.calls, [])

    def test_parent_zone_used_for_child_mail_domain(self):
        parent = 'example.test'
        for row in self.rows:
            if row['owner'] == self.name and row['type'] in ('SOA', 'NS'):
                row['owner'] = parent
        with patch.object(mail.dns_sync, 'zones', side_effect=lambda: {parent: {'kind': self.kind, 'master': ''}}):
            plan = self.plan()
            state, results = self.execute(plan)
        self.assertEqual(plan['dns_zone'], parent)
        self.assertTrue(results[-1]['ready'])
        writes = [call for call in self.calls if call[:2] == ['pdnsutil', 'replace-rrset']]
        self.assertTrue(writes)
        self.assertTrue(all(call[2] == parent for call in writes))
        rel = self.name[:-len(parent) - 1]  # pdnsutil names are relative to the zone
        self.assertTrue(all(call[3] == rel or call[3].endswith('.' + rel) for call in writes))
        self.assertFalse(any(call[:2] == ['cyberpanel', 'createWebsite'] for call in self.calls))

    def test_delegated_child_does_not_write_parent_zone(self):
        parent = 'example.test'
        for row in self.rows:
            if row['owner'] == self.name and row['type'] in ('SOA', 'NS'):
                row['owner'] = parent
        self.rows.append(self.rr(self.name, 'NS', 'outside.example.test.'))
        with patch.object(mail.dns_sync, 'zones', return_value={parent: {'kind': 'MASTER', 'master': ''}}):
            plan = self.plan()
            self.execute(plan)
        self.assertEqual(plan['dns_mode'], 'external')
        self.assertFalse(any(call[:2] == ['pdnsutil', 'replace-rrset'] for call in self.calls))

    def test_signer_restart_intent_survives_crash_after_table_replace(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='dkim_key')
        persisted = []
        original = mail._atomic_text
        crashed = [False]
        def crash_after_replace(path, *args, **kwargs):
            original(path, *args, **kwargs)
            if Path(path) == self.signingtable and not crashed[0]:
                crashed[0] = True
                raise RuntimeError('process ended after replace')
        with patch.object(mail, '_atomic_text', side_effect=crash_after_replace):
            with self.assertRaises(RuntimeError):
                mail.execute_step(plan, 'signer_tables', state, self.root,
                                  checkpoint=lambda value: persisted.append(copy.deepcopy(value)))
        restarted = persisted[-1]
        self.assertTrue(restarted['signer_restart_required'])
        self.assertEqual(mail.signer_info(self.name, self.settings)['selector'], plan['selector'])
        mail.execute_step(plan, 'signer_tables', restarted, self.root)
        self.assertFalse(restarted['signer_restart_required'])
        self.assertIn(['systemctl', 'restart', 'opendkim'], self.calls)

    def test_world_writable_signer_file_refused(self):
        self.keytable.chmod(0o666)
        with self.assertRaisesRegex(mail.MailError, 'yazılabilir'):
            self.plan()

    def test_same_selector_changed_actual_key_path_marks_drift(self):
        self.execute(self.plan())
        record = mail.read_registry(self.name, self.root)
        alternate = self.keys / self.name / 'other.private'
        alternate.write_text('different private')
        self.keytable.write_text(record['selector'] + '._domainkey.' + self.name + ' ' + self.name + ':' + record['selector'] + ':' + str(alternate) + '\n')
        original = mail.public_key_from_private
        def public_key(path):
            return self.otherkey if Path(path) == alternate else original(path)
        with patch.object(mail, 'public_key_from_private', side_effect=public_key):
            status = mail.inspect_domain(self.name, self.root)
        self.assertFalse(status['ready'])

    def test_no_dns_write_when_alias_conflicts(self):
        self.rows.append(self.rr('_dmarc.' + self.name, 'CNAME', 'outside.example.test.'))
        plan = self.plan()
        state, unused = self.execute(plan, end='signer_tables')
        with self.assertRaisesRegex(mail.MailError, 'CNAME'):
            mail.execute_step(plan, 'dns_records', state, self.root)
        self.assertFalse(any(call[:2] == ['pdnsutil', 'replace-rrset'] for call in self.calls))

    def test_retired_key_purge_failure_resumes_notification(self):
        self.execute(self.plan())
        self.execute(self.plan(operation='rotate'), state={'job_id': '2' * 16})
        record = mail.read_registry(self.name, self.root)
        when = record['retired_keys'][0]['delete_after'] + 1
        self.failure = ['pdns_control', 'purge']
        first = mail.retire_expired(self.root, when)
        self.assertEqual(first[0]['state'], 'warning')
        self.assertFalse(mail.read_registry(self.name, self.root)['retired_keys'][0].get('removed_at'))
        self.calls = []
        mail.retire_expired(self.root, when + 1)
        self.assertTrue(mail.read_registry(self.name, self.root)['retired_keys'][0].get('removed_at'))
        self.assertIn(['pdns_control', 'notify', self.name], self.calls)

    def test_health_gate_checks_services_without_mutations(self):
        result = mail.health_check({'profile': 'self-hosted', 'dns_mode': 'local-primary'}, self.root)
        self.assertTrue(result['ok'])
        self.assertEqual({row['name'] for row in result['checks']},
                         {'lscpd.service', 'lsws.service', 'pdns.service', 'opendkim.service', 'dovecot.service', 'postfix.service'})
        self.assertTrue(all(call[0] == 'systemctl' and call[1] in ('show', 'is-active') for call in self.calls))

    def test_health_gate_does_not_guess_unknown_web_service(self):
        with patch.object(mail, 'command', return_value='not-found\n'):
            result = mail.health_check({'profile': 'none', 'dns_mode': 'external'}, self.root)
        self.assertFalse(result['ok'])
        self.assertTrue(any(row['name'] == 'ols' and not row['ok'] for row in result['checks']))

    def test_public_dns_new_selector_conflict_allocates_next(self):
        original = mail.query
        queried = []
        def answer(name, kind, server):
            if '._domainkey.' in name:
                queried.append(name)
                if len(queried) == 1:
                    return [mail.dkim_value(self.key)]
            return original(name, kind, server)
        with patch.object(mail, 'query', side_effect=answer):
            plan = self.plan()
        self.assertTrue(plan['selector'].endswith('b'))

    def test_rollback_signer_restart_intent_survives_crash(self):
        plan = self.plan()
        state, unused = self.execute(plan)
        original = mail._atomic_text
        persisted = []
        def crash(path, *args, **kwargs):
            original(path, *args, **kwargs)
            if Path(path) == self.signingtable:
                raise RuntimeError('interrupted after rollback table replacement')
        with patch.object(mail, '_atomic_text', side_effect=crash):
            with self.assertRaises(RuntimeError):
                mail.rollback(plan, state, self.root, checkpoint=lambda value: persisted.append(copy.deepcopy(value)))
        restored = persisted[-1]
        self.assertTrue(restored['rollback_signer_restart_required'])
        self.calls = []
        result = mail.rollback(plan, restored, self.root)
        self.assertTrue(result['ok'])
        self.assertIn(['systemctl', 'restart', 'opendkim'], self.calls)

    def test_adopted_record_becomes_managed_after_full_verification(self):
        self.execute(self.plan())
        record = mail.read_registry(self.name, self.root)
        record.update(monitor_only=True, managed=False)
        mail.write_registry(record, self.root)
        self.execute(self.plan(operation='reapply'), state={'job_id': '2' * 16})
        record = mail.read_registry(self.name, self.root)
        self.assertFalse(record['monitor_only'])
        self.assertTrue(record['managed'])
        self.assertTrue(record['can_reapply'])

    def test_old_key_not_deleted_without_successful_actual_signature(self):
        self.execute(self.plan())
        self.local_bad_signature = True
        self.execute(self.plan(operation='rotate'), state={'job_id': '2' * 16})
        record = mail.read_registry(self.name, self.root)
        entry = record['retired_keys'][0]
        result = mail.retire_expired(self.root, entry['delete_after'] + 1)
        self.assertEqual(result[0]['state'], 'warning')
        self.assertTrue(any(row['owner'] == entry['selector'] + '._domainkey.' + self.name for row in self.rows))

    def test_sibling_records_and_serial_do_not_stale_mail_plan(self):
        plan = self.plan()
        self.rows.append(self.rr('sibling.' + self.name, 'A', '192.0.2.99'))
        for row in self.rows:
            if row['type'] == 'SOA':
                row['content'] = row['content'].replace(' 10 ', ' 11 ')
        self.kind = 'PRIMARY'
        self.metadata['ALSO-NOTIFY'].append('100.64.0.2')
        state, results = self.execute(plan)
        self.assertTrue(results[-1]['ready'])
        self.assertFalse(state.get('zone_kind_changed'))
        self.assertEqual(state.get('notify_added'), [])

    def test_signer_edit_after_preflight_blocks_before_any_table_write(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='dkim_key')
        self.signingtable.write_text('*@' + self.name + ' changed._domainkey.' + self.name + '\n')
        original_keytable = self.keytable.read_text()
        with self.assertRaisesRegex(mail.MailError, 'Onaydan sonra'):
            mail.execute_step(plan, 'signer_tables', state, self.root)
        self.assertEqual(self.keytable.read_text(), original_keytable)
        self.assertIn('changed._domainkey', self.signingtable.read_text())

    def test_affected_dns_edit_after_preflight_blocks_before_any_dns_write(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='signer_tables')
        self.rows.append(self.rr(self.name, 'TXT', '"a-new-verification"'))
        with self.assertRaisesRegex(mail.MailError, 'Onaydan sonra'):
            mail.execute_step(plan, 'dns_records', state, self.root)
        self.assertFalse(any(call[:2] == ['pdnsutil', 'replace-rrset'] for call in self.calls))

    def test_account_inventory_error_never_creates_mailbox(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='dns_records')
        self.failure = ['cyberpanel', 'listEmailsJson']
        with patch.object(mail.dns_sync, 'db', side_effect=mail.dns_sync.Blocked('db unavailable')):
            with self.assertRaisesRegex(mail.MailError, 'envanteri'):
                mail.execute_step(plan, 'mail_account', state, self.root)
        self.assertEqual(self.counters['createEmail'], 0)

    def test_native_first_mail_domain_cli_zero_requires_proven_absence(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='dns_records')
        self.failure = ['cyberpanel', 'listEmailsJson']
        with patch.object(mail.dns_sync, 'db', return_value='') as database:
            result = mail.execute_step(plan, 'mail_account', state, self.root)
        self.assertTrue(result['created'])
        self.assertTrue(any('e_domains' in call.args[0] for call in database.call_args_list))

    def test_new_selector_race_does_not_overwrite_foreign_key(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='preflight')
        private = self.keys / self.name / (plan['selector'] + '.private')
        def foreign_key(source, destination, **kwargs):
            Path(destination).write_text('independent key must stay')
            raise FileExistsError('already exists')
        with patch.object(mail.os, 'link', side_effect=foreign_key):
            with self.assertRaisesRegex(mail.MailError, 'mevcut anahtar korunuyor'):
                mail.execute_step(plan, 'dkim_key', state, self.root)
        self.assertEqual(private.read_text(), 'independent key must stay')
        with self.assertRaisesRegex(mail.MailError, 'bağımsız bir anahtar'):
            mail.execute_step(plan, 'dkim_key', state, self.root)
        self.assertEqual(private.read_text(), 'independent key must stay')

    def test_retirement_rechecks_actual_authority_before_deletion(self):
        self.execute(self.plan())
        self.execute(self.plan(operation='rotate'), state={'job_id': '2' * 16})
        record = mail.read_registry(self.name, self.root)
        entry = record['retired_keys'][0]
        with patch.object(mail, 'zone_state', return_value={'mode': 'external', 'zone': self.name}):
            result = mail.retire_expired(self.root, entry['delete_after'] + 1)
        self.assertEqual(result[0]['state'], 'warning')
        self.assertTrue(any(row['owner'] == entry['selector'] + '._domainkey.' + self.name for row in self.rows))

    def test_no_mail_profile_refuses_server_identity(self):
        self.settings['mail_host'] = self.name
        with self.assertRaisesRegex(mail.MailError, 'Sunucu kimliği'):
            self.plan(profile='none', account='')
        self.assertEqual(self.calls, [])

    def test_external_provider_authorities_used_for_verification(self):
        self.settings['external_domains'] = {self.name: 'Provider'}
        original = mail.query
        def dns(name, kind, server):
            if kind == 'NS':
                return ['ns1.provider.test.', 'ns2.provider.test.']
            if server in ('ns1.example.test', 'ns2.example.test'):
                raise mail.MailError('stale local zone')
            return original(name, kind, server)
        with patch.object(mail, 'query', side_effect=dns):
            plan = self.plan()
            state, unused = self.execute(plan, end='signer_recheck')
            # Simulate the operator publishing the copyable list externally.
            desired = state['records']
            owners = {(row['owner'], row['type']) for row in desired}
            self.rows = [row for row in self.rows if (row['owner'], row['type']) not in owners] + copy.deepcopy(desired)
            mail.execute_step(plan, 'propagation', state, self.root)
            mail.execute_step(plan, 'local_signature', state, self.root)
            result = mail.execute_step(plan, 'result', state, self.root)
        self.assertEqual(plan['verification_servers'], ['ns1.provider.test', 'ns2.provider.test'])
        self.assertTrue(result['ready'])
        self.assertIn('Harici DNS ikinci', next(row for row in result['checks'] if row['name'] == 'ns2')['reason'])
        self.assertFalse(any(call[0] in ('pdnsutil', 'pdns_control') for call in self.calls))

    def test_external_missing_second_authority_is_explicit(self):
        self.settings['external_domains'] = {self.name: 'Provider'}
        original = mail.query
        def dns(name, kind, server):
            return ['ns1.provider.test.'] if kind == 'NS' else original(name, kind, server)
        with patch.object(mail, 'query', side_effect=dns):
            plan = self.plan()
            state, results = self.execute(plan)
        self.assertEqual(plan['verification_servers'], ['ns1.provider.test', None])
        self.assertIn('ikinci yetkili sunucu bulunamadı', state['ns2']['reason'])
        self.assertFalse(results[-1]['ready'])

    def test_key_commit_crash_after_exclusive_link_recovers_same_key(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='preflight')
        saved = []
        original = mail.os.link
        def crash(source, destination, **kwargs):
            original(source, destination, **kwargs)
            raise RuntimeError('ended after exclusive link before unlink')
        with patch.object(mail.os, 'link', side_effect=crash):
            with self.assertRaises(RuntimeError):
                mail.execute_step(plan, 'dkim_key', state, self.root,
                                  checkpoint=lambda value: saved.append(copy.deepcopy(value)))
        state = saved[-1]
        self.assertTrue(state.get('generated_public_key'))
        result = mail.execute_step(plan, 'dkim_key', state, self.root)
        self.assertTrue(result['ok'])
        self.assertEqual(self.counters['genkey'], 1)
        private = self.keys / self.name / (plan['selector'] + '.private')
        self.assertEqual(private.stat().st_nlink, 1)
        self.assertFalse((private.parent / ('.agfo-' + state['job_id'])).exists())

    def test_signature_proof_cannot_be_satisfied_by_another_domain_signature(self):
        raw = ('DKIM-Signature: v=1; d=other.test; s=other; b=another;\r\n'
               'DKIM-Signature: v=1; d=mail.example.test;\r\n\ts=s2026; b=wanted;\r\n'
               'From: first@mail.example.test\r\nSubject: unchanged  spaces\r\n\r\n'
               'Body with  spaces\r\n')
        result = mail._expected_signature_input(raw, self.name, 's2026')
        self.assertNotIn('d=other.test', result)
        self.assertIn('d=mail.example.test;\r\n\ts=s2026', result)
        self.assertTrue(result.endswith('Body with  spaces\r\n'))
        self.assertIn('Subject: unchanged  spaces\r\n\r\n', result)

    def test_primary_kind_noop_exit_zero_is_not_success(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='signer_tables')
        self.silent_noop = ['pdnsutil', 'set-kind']
        with self.assertRaisesRegex(mail.MailError, 'bölge türü'):
            mail.execute_step(plan, 'dns_records', state, self.root)
        self.assertFalse(state.get('dns_published'))
        self.assertNotIn(['pdns_control', 'notify', self.name], self.calls)

    def test_notify_metadata_noop_exit_zero_is_not_success(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='signer_tables')
        self.silent_noop = ['pdnsutil', 'add-meta']
        with self.assertRaisesRegex(mail.MailError, 'bildirim hedefi'):
            mail.execute_step(plan, 'dns_records', state, self.root)
        self.assertNotIn('100.64.0.2', self.metadata['ALSO-NOTIFY'])
        self.assertFalse(state.get('dns_published'))

    def test_serial_noop_never_purges_or_notifies(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='signer_tables')
        self.silent_noop = ['pdnsutil', 'increase-serial']
        with self.assertRaisesRegex(mail.MailError, 'seri artışı'):
            mail.execute_step(plan, 'dns_records', state, self.root)
        self.assertNotIn(['pdns_control', 'purge', self.name + '$'], self.calls)
        self.assertNotIn(['pdns_control', 'notify', self.name], self.calls)

    def test_signer_write_is_read_back_before_restart(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='dkim_key')
        atomic = mail._atomic_text
        def no_keytable(path, *args, **kwargs):
            if Path(path) != self.keytable:
                return atomic(path, *args, **kwargs)
        with patch.object(mail, '_atomic_text', side_effect=no_keytable):
            with self.assertRaisesRegex(mail.MailError, 'yazımdan sonra'):
                mail.execute_step(plan, 'signer_tables', state, self.root)
        self.assertNotIn(['systemctl', 'restart', 'opendkim'], self.calls)

    def test_rollback_noop_dns_restore_is_not_marked_done(self):
        plan = self.plan()
        state, unused = self.execute(plan)
        self.silent_noop = ['pdnsutil', 'replace-rrset', self.name, '@', 'TXT']
        result = mail.rollback(plan, state, self.root)
        self.assertFalse(result['ok'])
        self.assertEqual(result['state'], 'rollback-blocked')
        self.assertNotIn(self.name + ' TXT', state['rollback_done'])
        self.assertTrue(any('okunarak' in value for value in result['errors']))

    def test_rollback_waits_for_secondary_and_resumes_without_serial_regression(self):
        plan = self.plan()
        state, unused = self.execute(plan)
        original = mail.query
        def stale(owner, kind, server, **kwargs):
            if server == self.settings['secondary_ns'] and kind == 'SOA':
                return ['ns1.example.test. hostmaster.example.test. 1 3600 900 604800 300']
            return original(owner, kind, server, **kwargs)
        with patch.object(mail, 'query', side_effect=stale):
            first = mail.rollback(plan, state, self.root)
        self.assertEqual(first['state'], 'rollback-pending')
        self.assertFalse(first['ok'])
        self.assertTrue(mail.read_registry(self.name, self.root))
        serial = mail._serial(self.rows, self.name)
        second = mail.rollback(plan, state, self.root)
        self.assertTrue(second['ok'])
        self.assertEqual(mail._serial(self.rows, self.name), serial)
        self.assertFalse(mail.read_registry(self.name, self.root))

    def test_retirement_noop_delete_never_marks_removed(self):
        self.execute(self.plan())
        self.execute(self.plan(operation='rotate'), state={'job_id': '2' * 16})
        record = mail.read_registry(self.name, self.root)
        entry = record['retired_keys'][0]
        self.silent_noop = ['pdnsutil', 'delete-rrset']
        self.calls = []
        result = mail.retire_expired(self.root, entry['delete_after'] + 1)
        self.assertEqual(result[0]['state'], 'warning')
        self.assertFalse(mail.read_registry(self.name, self.root)['retired_keys'][0].get('removed_at'))
        self.assertFalse(any(call[:2] == ['pdnsutil', 'increase-serial'] for call in self.calls))

    def test_retirement_waits_for_secondary_key_absence(self):
        self.execute(self.plan())
        self.execute(self.plan(operation='rotate'), state={'job_id': '2' * 16})
        record = mail.read_registry(self.name, self.root)
        entry = record['retired_keys'][0]
        owner = entry['selector'] + '._domainkey.' + self.name
        original = mail.query
        def old_key(name, kind, server, **kwargs):
            if name == owner and server == self.settings['secondary_ns']:
                return [row['content'] for row in entry['records']]
            return original(name, kind, server, **kwargs)
        with patch.object(mail, 'query', side_effect=old_key):
            first = mail.retire_expired(self.root, entry['delete_after'] + 1)
        self.assertEqual(first[0]['state'], 'pending')
        self.assertFalse(mail.read_registry(self.name, self.root)['retired_keys'][0].get('removed_at'))
        second = mail.retire_expired(self.root, entry['delete_after'] + 2)
        self.assertEqual(second[0]['state'], 'removed')

    def test_sixty_second_deadline_retrieves_then_rechecks_full_records(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='signer_recheck')
        current = mail.verify_records(plan, state)
        stale = copy.deepcopy(current)
        stale[1]['serial'] = 1
        with patch.object(mail, 'PROPAGATION_SECONDS', 60), \
                patch.object(mail.time, 'monotonic', side_effect=[0, 60, 60]), \
                patch.object(mail, 'verify_records', side_effect=[stale, current]) as probes, \
                patch.object(mail, 'retrieve_secondary', return_value={'ok': True, 'message': 'aktarıldı'}) as retrieve:
            result = mail.execute_step(plan, 'propagation', state, self.root)
        retrieve.assert_called_once_with(plan, root=self.root)
        self.assertEqual(probes.call_count, 2)
        self.assertEqual(probes.call_args_list[0][0][2], 60)
        self.assertEqual(probes.call_args_list[1][0][2], 120)
        self.assertTrue(result['ns2']['ok'])
        self.assertEqual(result['retrieval']['state'], 'completed')

    def test_retrieve_failure_keeps_warning_and_reprobes(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='signer_recheck')
        stale = mail.verify_records(plan, state)
        stale[1]['serial'] = 1
        with patch.object(mail, 'verify_records', return_value=stale) as probes, \
                patch.object(mail, 'retrieve_secondary', side_effect=mail.MailError('SSH doğrulanamadı')):
            result = mail.execute_step(plan, 'propagation', state, self.root)
        self.assertEqual(probes.call_count, 2)
        self.assertFalse(result['ns2']['ok'])
        self.assertEqual(result['state'], 'warning')
        self.assertIn('SSH', result['ns2']['reason'])

    def test_external_propagation_never_calls_retrieve(self):
        self.settings['external_domains'][self.name] = 'Provider'
        with patch.object(mail, 'retrieve_secondary', side_effect=AssertionError('external mutation')) as retrieve:
            self.execute(self.plan())
        retrieve.assert_not_called()

    def test_retrieve_refuses_missing_secondary_without_creating_one(self):
        import primary_dns
        plan = self.plan()
        mail._write_json(self.root / 'config.json', {'role': 'netcup', 'peer': '192.0.2.2', 'key': '/private/ssh-key'})
        snapshot = {'meta': {}, 'signed': False, 'ns': mail.dns_sync.NS, 'serial': 10, 'digest': 'a' * 64}
        responses = [{'role': 'hetzner', 'tail': '100.64.0.2'}, {'kind': 'missing'}]
        with patch.object(primary_dns, '_local_identity', return_value='100.64.0.1'), \
                patch.object(mail.dns_sync, 'source_check', return_value='100.64.0.2'), \
                patch.object(mail.dns_sync, 'snapshot', return_value=snapshot), \
                patch.object(mail.dns_sync, 'ssh', side_effect=responses) as ssh:
            with self.assertRaisesRegex(mail.MailError, 'mevcut ve doğru'):
                mail.retrieve_secondary(plan, self.root)
        self.assertEqual([call[0][2] for call in ssh.call_args_list], ['identity', 'peer-status'])

    def remote_plan(self):
        return {'domain': self.name, 'profile': 'self-hosted', 'operation': 'apply', 'selector': 's2026',
                'template': copy.deepcopy(self.template), 'existing_public_key': '',
                'settings': {'role': 'hetzner', 'server_ipv4': '198.51.100.25', 'mail_host': 'mail.hetzner.example.test'}}

    def test_central_primary_dns_uses_remote_public_settings_without_local_mail(self):
        self.settings['dkim_supported'] = False
        with patch.object(mail, 'cyberpanel_domain', side_effect=AssertionError('local account lookup')), \
                patch.object(mail, 'signer_info', side_effect=AssertionError('local signer lookup')):
            plan = mail.preview_primary_dns(self.remote_plan(), self.root)
            state = {'job_id': '3' * 16}
            result = mail.execute_primary_dns(plan, self.key, state, self.root)
            verified = mail.verify_primary_dns(plan, self.key, state, self.root)
        self.assertTrue(result['ok'])
        self.assertTrue(verified['ns2']['ok'])
        self.assertEqual(self.counters, {'genkey': 0, 'createEmail': 0, 'sendmail': 0})
        apex = [mail._txt(row['content']) for row in self.rows if row['owner'] == self.name and row['type'] == 'TXT']
        self.assertIn('v=spf1 a mx ip4:198.51.100.25 ~all', apex)
        self.assertIn('google-site-verification=preserve-me', apex)
        self.assertEqual(next(row['content'] for row in self.rows if row['type'] == 'MX'),
                         '10 mail.hetzner.example.test.')
        self.assertEqual(plan['settings']['notify_targets'], self.settings['notify_targets'])

    def test_central_dns_fingerprint_rejects_affected_edit_but_allows_sibling(self):
        plan = mail.preview_primary_dns(self.remote_plan(), self.root)
        self.rows.append(self.rr('unrelated.' + self.name, 'A', '192.0.2.99'))
        self.assertTrue(mail.validate_primary_dns(plan, self.root)['ok'])
        self.rows.append(self.rr(self.name, 'TXT', '"additional-verification"'))
        with self.assertRaisesRegex(mail.MailError, 'durum değişti'):
            mail.execute_primary_dns(plan, self.key, {'job_id': '3' * 16}, self.root)
        self.assertFalse(any(call[:2] == ['pdnsutil', 'replace-rrset'] for call in self.calls))

    def test_central_external_dns_stays_read_only_and_key_is_bound(self):
        self.settings['external_domains'][self.name] = 'Provider'
        plan = mail.preview_primary_dns(self.remote_plan(), self.root)
        state = {'job_id': '3' * 16}
        result = mail.execute_primary_dns(plan, self.key, state, self.root)
        self.assertEqual(result['dns_writes'], 0)
        self.assertTrue(result['external_records'])
        self.assertFalse(any(call[0] == 'pdns_control' or call[:2] == ['pdnsutil', 'replace-rrset'] for call in self.calls))
        with self.assertRaisesRegex(mail.MailError, 'farklı bir DKIM'):
            mail.execute_primary_dns(plan, self.otherkey, state, self.root)

    def test_central_dns_rollback_restores_without_touching_local_signer(self):
        original = copy.deepcopy(self.rows)
        keytable = self.keytable.read_text()
        plan = mail.preview_primary_dns(self.remote_plan(), self.root)
        state = {'job_id': '3' * 16}
        mail.execute_primary_dns(plan, self.key, state, self.root)
        result = mail.rollback_primary_dns(plan, state, self.root)
        self.assertTrue(result['ok'])
        self.assertEqual([row for row in self.rows if row['type'] != 'SOA'],
                         [row for row in original if row['type'] != 'SOA'])
        self.assertEqual(self.keytable.read_text(), keytable)
        self.assertEqual(self.accounts, [])

    def test_central_retirement_requires_fresh_remote_key_proof(self):
        self.execute(self.plan())
        self.execute(self.plan(operation='rotate'), state={'job_id': '2' * 16})
        record = mail.read_registry(self.name, self.root)
        record.update(server='hetzner', dns_server='netcup')
        inspector = unittest.mock.Mock(return_value=dict(record, ready=False))
        first = mail.retire_primary_dns(record, inspector, record['retired_keys'][0]['delete_after'] + 1, self.root)
        self.assertEqual(first['results'][0]['state'], 'warning')
        self.assertFalse(first['record']['retired_keys'][0].get('removed_at'))
        inspector.return_value = dict(record, ready=True)
        second = mail.retire_primary_dns(record, inspector, record['retired_keys'][0]['delete_after'] + 2, self.root)
        self.assertEqual(second['results'][0]['state'], 'removed')
        self.assertTrue(second['record']['retired_keys'][0]['removed_at'])
        self.assertEqual(inspector.call_count, 2)
        self.assertFalse(mail.read_registry(self.name, self.root)['retired_keys'][0].get('removed_at'))
        mirrored = json.loads((self.root / 'mail-remote-registry' / 'hetzner' / (self.name + '.json')).read_text())
        self.assertTrue(mirrored['retired_keys'][0]['removed_at'])

    def test_account_created_before_lost_reply_recovers_private_credential(self):
        plan = self.plan()
        state, unused = self.execute(plan, end='dns_records')
        original = self.command
        snapshots = []
        def lost_reply(argv, *args, **kwargs):
            result = original(argv, *args, **kwargs)
            if argv[:2] == ['cyberpanel', 'createEmail']:
                raise RuntimeError('response lost after account creation')
            return result
        with patch.object(mail, 'command', side_effect=lost_reply):
            with self.assertRaises(RuntimeError):
                mail.execute_step(plan, 'mail_account', state, self.root,
                                  checkpoint=lambda value: snapshots.append(copy.deepcopy(value)))
        state = snapshots[-1]
        self.assertTrue(state['account_creation_started'])
        self.assertFalse(state.get('account_created'))
        result = mail.execute_step(plan, 'mail_account', state, self.root)
        self.assertTrue(state['account_created'])
        self.assertTrue(result['credential_available'])
        self.assertEqual(self.counters['createEmail'], 1)


if __name__ == '__main__':
    unittest.main()
