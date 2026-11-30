import contextlib
import fcntl
import json
import os
import subprocess
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

import mail_jobs as jobs
import mail_config
import panel


class MailError(RuntimeError):
    pass


class PowerLoss(BaseException):
    pass


class MailJobsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.root.chmod(0o700)
        self.engine = types.SimpleNamespace(
            MailError=MailError,
            STEPS=('preflight', 'dkim_key', 'signer_tables', 'dns_records', 'mail_account',
                   'signer_recheck', 'propagation', 'local_signature', 'result'),
            execute_step=Mock(side_effect=self.execute), rollback=Mock(return_value={'ok': True}),
            health_check=Mock(return_value={'ok': True, 'checks': [], 'message': 'Sağlıklı'}),
            preview=Mock(side_effect=lambda request, root=None: self.plan(request.get('domain', 'mail.example.test'))))
        for mocker in (patch.object(jobs, 'ROOT_UID', os.geteuid()), patch.object(jobs, '_engine', return_value=self.engine),
                       patch.object(mail_config, 'server_role', return_value='netcup'),
                       patch.object(jobs, '_source_fingerprint', return_value='1' * 64),
                       patch.object(jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', ''))):
            mocker.start()
            self.addCleanup(mocker.stop)

    def plan(self, domain='mail.example.test'):
        return {'domain': domain, 'account': 'first@' + domain, 'profile': 'self-hosted', 'operation': 'apply',
                'fingerprint': __import__('hashlib').sha256(domain.encode()).hexdigest(), 'steps': list(self.engine.STEPS)}

    def queued(self, plans=None, request_id=None):
        with patch.object(jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            return jobs.submit(plans or [self.plan()], self.root, request_id=request_id)

    def execute(self, plan, step_id, state, root=None, checkpoint=None):
        state[step_id] = True
        checkpoint(state)
        return {'message': step_id + ' tamamlandı', 'ok': True,
                **({'checks': [{'name': 'DKIM', 'ok': True}]} if step_id == 'result' else {})}

    def raw(self, job):
        return jobs._job(self.root, job['job_id'])[1]

    @contextlib.contextmanager
    def held(self, name):
        with jobs._lock(self.root / name):
            yield

    def test_nine_ordered_durable_steps_and_locks(self):
        job = self.queued()[0]
        observed = []

        def execute(plan, step_id, state, root=None, checkpoint=None):
            for name in ('mail-worker.lock', 'dashboard-upgrade.lock', 'dns.lock', 'mail-signer.lock'):
                with self.assertRaises(BlockingIOError):
                    with jobs._lock(self.root / name, fcntl.LOCK_EX | fcntl.LOCK_NB):
                        pass
            raw = self.raw(job)
            self.assertEqual(raw['state'], 'running')
            self.assertEqual(next(step for step in raw['steps'] if step['id'] == step_id)['state'], 'running')
            observed.append(step_id)
            return self.execute(plan, step_id, state, root, checkpoint)

        self.engine.execute_step.side_effect = execute
        final = jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(final['state'], 'completed')
        self.assertEqual(observed, list(self.engine.STEPS))
        self.assertTrue(all(step['state'] == 'completed' for step in final['steps']))
        self.assertGreater(final['updated_at'], job['updated_at'])
        self.assertEqual(len(final['events']), 18)
        self.assertNotIn('execution', json.dumps(final))
        self.assertNotIn('plan', final)
        self.assertEqual(self.raw(job)['execution']['job_id'], job['job_id'])
        self.assertEqual((self.root / 'mail-jobs' / (job['job_id'] + '.json')).stat().st_mode & 0o777, 0o600)

    def test_failed_step_message_is_visible_and_completed_steps_not_repeated(self):
        job = self.queued()[0]
        calls = []

        def execute(plan, step_id, state, root=None, checkpoint=None):
            calls.append(step_id)
            if step_id == 'dns_records':
                state['dns_intent'] = 'saved'
                checkpoint(state)
                raise MailError('DNS yazımı doğrulanamadı')
            return self.execute(plan, step_id, state, root, checkpoint)

        self.engine.execute_step.side_effect = execute
        failed = jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(failed['state'], 'failed')
        self.assertEqual(failed['error'], 'DNS yazımı doğrulanamadı')
        self.assertTrue(failed['can_resume'])
        self.assertTrue(failed['can_rollback'])
        self.assertEqual(self.raw(job)['execution']['dns_intent'], 'saved')
        with patch.object(jobs, '_unit_state', return_value='missing'), \
                patch.object(jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            jobs.resume(job['job_id'], self.root)
        self.engine.execute_step.side_effect = self.execute
        self.engine.execute_step.reset_mock()
        final = jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(final['state'], 'completed')
        self.assertEqual([call.args[1] for call in self.engine.execute_step.call_args_list], list(self.engine.STEPS)[3:])
        self.assertEqual(calls, list(self.engine.STEPS)[:4])

    def test_unexpected_error_does_not_leak_private_diagnostic(self):
        job = self.queued()[0]
        self.engine.execute_step.side_effect = RuntimeError('private fixture material')
        final = jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(final['error'], 'Mail işlemi tamamlanamadı (RuntimeError)')
        self.assertNotIn('private fixture material', json.dumps(final))

    def test_duplicate_nonce_reuses_job_and_changed_plan_is_rejected(self):
        request_id = 'a' * 24
        first = self.queued(request_id=request_id)
        again = self.queued(request_id=request_id)
        self.assertEqual(first[0]['job_id'], again[0]['job_id'])
        self.assertTrue(again[0]['reused'])
        with self.assertRaisesRegex(jobs.JobError, 'başka bir mail planına'):
            self.queued([self.plan('other.example.test')], request_id=request_id)
        with self.assertRaisesRegex(jobs.JobError, 'zaten kuyrukta'):
            self.queued()

    def test_fifo_queue_count_and_sequential_execution(self):
        first, second = self.queued([self.plan(), self.plan('other.example.test')])
        self.assertEqual((first['queue_count'], second['queue_count']), (1, 2))
        results = []
        worker = threading.Thread(target=lambda: results.append(jobs.run_job(second['job_id'], self.root, wait_seconds=3)))
        worker.start()
        time.sleep(.05)
        self.engine.execute_step.assert_not_called()
        jobs.run_job(first['job_id'], self.root, wait_seconds=0)
        worker.join(4)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results[0]['state'], 'completed')
        domains = [call.args[0]['domain'] for call in self.engine.execute_step.call_args_list]
        self.assertEqual(domains, [first['domain']] * 9 + [second['domain']] * 9)

    def test_one_hundred_domains_start_only_one_worker_and_completion_dispatches_next(self):
        plans = [self.plan('mail' + str(index) + '.example.test') for index in range(100)]
        with patch.object(jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')) as launch:
            created = jobs.submit(plans, self.root)
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(sum(self.raw(job).get('dispatched', False) for job in created), 1)
            self.assertEqual(created[-1]['queue_count'], 100)
            jobs.run_job(created[0]['job_id'], self.root, wait_seconds=0)
            self.assertEqual(launch.call_count, 2)
            self.assertEqual(self.raw(created[1])['state'], 'queued')
            self.assertTrue(self.raw(created[1])['dispatched'])
            self.assertFalse(self.raw(created[-1])['dispatched'])

    def test_undispatched_queue_is_not_a_dead_worker_and_timer_recovers_head(self):
        first, second = self.queued([self.plan(), self.plan('next.example.test')])
        jobs._update(self.root, second['job_id'], launch_at='2000-01-01T00:00:00+00:00')
        with patch.object(jobs, '_unit_state', return_value='active') as states:
            jobs.observe(self.root)
            self.assertEqual(states.call_count, 0)
        self.assertEqual(jobs.get(second['job_id'], self.root)['state'], 'queued')
        jobs._update(self.root, first['job_id'], state='completed')
        with patch.object(jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')) as launch:
            recovered = jobs.recover(self.root)
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(recovered[0]['job_id'], second['job_id'])

    def test_failed_domain_pauses_only_remaining_same_batch(self):
        first, second = self.queued([self.plan(), self.plan('next.example.test')])
        other = self.queued([self.plan('separate.example.test')])[0]
        self.engine.execute_step.side_effect = MailError('DNS yazımı doğrulanamadı')
        jobs.run_job(first['job_id'], self.root, wait_seconds=0)
        paused = jobs.get(second['job_id'], self.root)
        self.assertEqual(paused['state'], 'interrupted')
        self.assertIn(first['domain'], paused['message'])
        self.assertIn('işleme başlanmadı', paused['message'])
        self.assertTrue(paused['can_resume'])
        self.assertEqual(jobs.get(other['job_id'], self.root)['state'], 'queued')
        self.engine.execute_step.side_effect = self.execute
        self.engine.execute_step.reset_mock()
        self.assertEqual(jobs.run_job(second['job_id'], self.root, wait_seconds=0)['state'], 'interrupted')
        self.engine.execute_step.assert_not_called()
        self.assertEqual(jobs.run_job(other['job_id'], self.root, wait_seconds=0)['state'], 'completed')

    def test_failed_health_check_warns_and_stops_remainder_without_replaying_mail(self):
        first, second = self.queued([self.plan(), self.plan('next.example.test')])
        self.engine.health_check.return_value = {'ok': False, 'checks': [{'service': 'lscpd', 'ok': False}],
                                                'message': 'Panel servisi doğrulanamadı'}
        final = jobs.run_job(first['job_id'], self.root, wait_seconds=0)
        self.assertEqual(final['state'], 'completed-with-warnings')
        self.assertFalse(final['result']['health']['ok'])
        self.assertFalse(final['result']['ready'])
        self.assertEqual(jobs.get(second['job_id'], self.root)['state'], 'interrupted')
        self.assertEqual(self.engine.execute_step.call_count, 9)

    def test_health_annotation_owns_result_and_survives_crash_before_checkpoint(self):
        record = {'domain': 'mail.example.test', 'selector': 's2026', 'account': 'first@mail.example.test',
                  'updated_at': 123, 'ready': True}
        engine = types.SimpleNamespace(read_registry=Mock(side_effect=lambda name, root=None: dict(record)),
                                       write_registry=Mock(side_effect=lambda value, root=None: record.update(value)))
        plan = {'domain': record['domain'], 'selector': record['selector'], 'account': record['account']}
        state = {'job_id': 'a' * 16, 'result': {'updated_at': 123, 'ready': True}}
        health = {'ok': False, 'message': 'Panel servisi çalışmıyor'}
        with self.assertRaises(PowerLoss):
            jobs._record_health(engine, plan, state, health, self.root, lambda value: (_ for _ in ()).throw(PowerLoss()))
        self.assertFalse(record['ready'])
        self.assertEqual(record['status'], 'attention')
        self.assertEqual(record['health'], health)
        jobs._record_health(engine, plan, state, {'ok': True}, self.root, lambda value: None)
        self.assertTrue(record['ready'])
        record['selector'] = 's2026b'
        engine.write_registry.reset_mock()
        with self.assertRaisesRegex(jobs.JobError, 'başka işlemde değişti'):
            jobs._record_health(engine, plan, state, health, self.root, lambda value: None)
        engine.write_registry.assert_not_called()

    def test_wait_timeout_never_stops_active_dns(self):
        job = self.queued()[0]
        with self.held('dns.lock'), patch.object(jobs.subprocess, 'run') as commands:
            failed = jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(failed['state'], 'failed')
        self.assertIn('çalışan işlem durdurulmadı', failed['error'])
        self.engine.execute_step.assert_not_called()
        commands.assert_not_called()

    def test_crash_checkpoint_resumes_running_step_without_repeating_key(self):
        job = self.queued()[0]

        def interrupted(plan, step_id, state, root=None, checkpoint=None):
            if step_id == 'signer_tables':
                state['signer_written'] = True
                checkpoint(state)
                raise PowerLoss()
            return self.execute(plan, step_id, state, root, checkpoint)

        self.engine.execute_step.side_effect = interrupted
        with self.assertRaises(PowerLoss):
            jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertTrue(self.raw(job)['execution']['signer_written'])
        with patch.object(jobs, '_unit_state', return_value='missing'), \
                patch.object(jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            recovered = jobs.recover(self.root)
        self.assertEqual(recovered[0]['recoveries'], 1)
        self.engine.execute_step.side_effect = self.execute
        self.engine.execute_step.reset_mock()
        final = jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(final['state'], 'completed')
        self.assertEqual([call.args[1] for call in self.engine.execute_step.call_args_list], list(self.engine.STEPS)[2:])

    def test_recovery_bounded_and_upgrade_change_prevents_mixed_code(self):
        job = self.queued()[0]
        jobs._update(self.root, job['job_id'], recoveries=jobs.MAX_RECOVERIES)
        with patch.object(jobs, '_unit_state', return_value='missing'):
            recovered = jobs.recover(self.root)
        self.assertEqual(recovered[0]['state'], 'interrupted')
        with patch.object(jobs, '_source_fingerprint', return_value='2' * 64), \
                patch.object(jobs, '_unit_state', return_value='missing'), \
                patch.object(jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            jobs.resume(job['job_id'], self.root)
            failed = jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertIn('Mail yazılımı değişti', failed['error'])
        self.engine.execute_step.assert_not_called()

    def test_active_manual_worker_is_not_restarted_by_recovery(self):
        job = self.queued()[0]
        with self.held('mail-jobs/' + job['job_id'] + '.lock'), \
                patch.object(jobs, '_unit_state', return_value='missing'), patch.object(jobs, '_launch') as launch:
            self.assertEqual(jobs.recover(self.root), [])
            launch.assert_not_called()

    def test_recovery_cannot_resurrect_job_finishing_during_unit_query(self):
        job = self.queued()[0]

        def query(unit):
            jobs._update(self.root, job['job_id'], state='completed', result={'ok': True})
            return 'missing'

        with patch.object(jobs, '_unit_state', side_effect=query), patch.object(jobs, '_launch') as launch:
            self.assertEqual(jobs.recover(self.root), [])
            launch.assert_not_called()
        self.assertEqual(jobs.get(job['job_id'], self.root)['state'], 'completed')

    def test_status_observation_reports_dead_worker_without_executing(self):
        job = self.queued()[0]
        jobs._update(self.root, job['job_id'], launch_at='2000-01-01T00:00:00+00:00')
        with patch.object(jobs, '_unit_state', return_value='missing'), patch.object(jobs, '_launch') as launch:
            jobs.observe(self.root)
            launch.assert_not_called()
        self.assertEqual(jobs.get(job['job_id'], self.root)['state'], 'interrupted')
        self.engine.execute_step.assert_not_called()

    def test_plaintext_secret_rejected_from_plan_and_checkpoint(self):
        plan = self.plan()
        plan['password'] = 'fixture-only'
        with self.assertRaisesRegex(jobs.JobError, 'Gizli hesap bilgisi'):
            self.queued([plan])
        job = self.queued()[0]
        self.engine.execute_step.side_effect = lambda plan, step, state, root=None, checkpoint=None: checkpoint({'password': 'fixture-only'})
        final = jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(final['state'], 'failed')
        self.assertNotIn('fixture-only', json.dumps(self.raw(job)))

    def test_credentials_returned_once_only_after_account_step(self):
        job = self.queued()[0]
        secret_dir = self.root / 'mail-secrets'
        secret_dir.mkdir(mode=0o700)
        jobs._write(secret_dir / (job['job_id'] + '.json'), {'account': job['account'], 'password': 'fixture-only'})
        with self.assertRaisesRegex(jobs.JobError, 'gösterilmemiş'):
            jobs.credentials(job['job_id'], self.root)
        jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertTrue(jobs.get(job['job_id'], self.root)['credential_available'])
        self.assertNotIn('fixture-only', json.dumps(jobs.history(self.root)))
        self.assertEqual(jobs.credentials(job['job_id'], self.root)['password'], 'fixture-only')
        self.assertFalse(jobs.get(job['job_id'], self.root)['credential_available'])
        with self.assertRaisesRegex(jobs.JobError, 'gösterilmemiş'):
            jobs.credentials(job['job_id'], self.root)

    def test_rollback_and_abandon_only_after_worker_stops(self):
        job = self.queued()[0]
        with self.assertRaisesRegex(jobs.JobError, 'çalışan işlem durdurulmadı'):
            jobs.abandon(job['job_id'], self.root)
        self.engine.execute_step.side_effect = MailError('Uygulama durdu')
        jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        with patch.object(jobs, '_unit_state', return_value='active'):
            with self.assertRaisesRegex(jobs.JobError, 'henüz kapanmadı'):
                jobs.rollback(job['job_id'], self.root)
        with patch.object(jobs, '_unit_state', return_value='missing'), \
                patch.object(jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            jobs.rollback(job['job_id'], self.root)
        final = jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(final['state'], 'rolled-back')
        self.engine.rollback.assert_called_once()
        other = self.queued([self.plan('other.example.test')])[0]
        jobs.run_job(other['job_id'], self.root, wait_seconds=0)
        with patch.object(jobs, '_unit_state', return_value='missing'):
            self.assertEqual(jobs.abandon(other['job_id'], self.root)['state'], 'abandoned')

    def test_rollback_blocked_by_concurrent_changes_is_never_reported_success(self):
        job = self.queued()[0]
        self.engine.execute_step.side_effect = MailError('Uygulama durdu')
        jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        with patch.object(jobs, '_unit_state', return_value='missing'), \
                patch.object(jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            jobs.rollback(job['job_id'], self.root)
        self.engine.rollback.return_value = {'ok': False, 'state': 'rollback-blocked',
                                             'message': 'Başka değişiklikler korundu', 'errors': ['DNS değişmiş']}
        final = jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(final['state'], 'failed')
        self.assertEqual(final['result']['errors'], ['DNS değişmiş'])
        self.assertTrue(final['can_resume'])
        self.assertEqual(final['steps'][-1]['state'], 'failed')

    def test_warning_resume_reruns_validation_without_key_dns_account_mutations(self):
        job = self.queued()[0]

        def warning(plan, step_id, state, root=None, checkpoint=None):
            result = self.execute(plan, step_id, state, root, checkpoint)
            if step_id == 'result':
                result['checks'] = [{'name': 'DKIM', 'ok': False}]
            return result

        self.engine.execute_step.side_effect = warning
        final = jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(final['state'], 'completed-with-warnings')
        with patch.object(jobs, '_unit_state', return_value='missing'), \
                patch.object(jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            jobs.resume(job['job_id'], self.root)
        self.engine.execute_step.reset_mock()
        self.engine.execute_step.side_effect = self.execute
        self.assertEqual(jobs.run_job(job['job_id'], self.root, wait_seconds=0)['state'], 'completed')
        self.assertEqual([call.args[1] for call in self.engine.execute_step.call_args_list], list(self.engine.STEPS)[6:])

    def test_launch_failure_and_lost_acknowledgement_are_truthful(self):
        with patch.object(jobs.subprocess, 'run', side_effect=FileNotFoundError('systemd-run')):
            failed = jobs.submit([self.plan()], self.root)[0]
        self.assertEqual(failed['state'], 'interrupted')
        with patch.object(jobs.subprocess, 'run', side_effect=subprocess.TimeoutExpired('systemd-run', 15)), \
                patch.object(jobs, '_unit_state', return_value='active'):
            queued = jobs.submit([self.plan('other.example.test')], self.root)[0]
        self.assertEqual(queued['state'], 'queued')
        self.assertFalse(self.raw(queued)['launch_pending'])

    def test_lost_launch_acknowledgement_cannot_overwrite_completed_result(self):
        def launch(*args, **kwargs):
            active = jobs._all(self.root)[0]
            jobs._update(self.root, active['job_id'], state='completed', result={'ready': True}, message='Tamamlandı')
            raise subprocess.TimeoutExpired('systemd-run', 15)

        with patch.object(jobs.subprocess, 'run', side_effect=launch), patch.object(jobs, '_unit_state', return_value='missing'):
            completed = jobs.submit([self.plan()], self.root)[0]
        self.assertEqual(completed['state'], 'completed')
        self.assertEqual(completed['message'], 'Tamamlandı')

    def test_finished_job_cannot_execute_twice(self):
        job = self.queued()[0]
        jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.engine.execute_step.reset_mock()
        self.assertEqual(jobs.run_job(job['job_id'], self.root, wait_seconds=0)['state'], 'completed')
        self.engine.execute_step.assert_not_called()

    def test_invalid_paths_and_public_permissions_rejected(self):
        job = self.queued()[0]
        with self.assertRaises(jobs.JobError):
            jobs.get('../config', self.root)
        file = self.root / 'mail-jobs' / (job['job_id'] + '.json')
        file.chmod(0o644)
        with self.assertRaisesRegex(jobs.JobError, 'izinleri'):
            jobs.get(job['job_id'], self.root)

    def test_bulk_parser_exact_two_columns_and_no_duplicate_domains(self):
        plans = jobs.preview({'csv': 'one.example.test,first\n\ntwo.example.test,second', 'profile': 'self-hosted'}, self.root)
        self.assertEqual([plan['domain'] for plan in plans], ['one.example.test', 'two.example.test'])
        with self.assertRaisesRegex(jobs.JobError, 'alan_adı,hesap'):
            jobs.preview({'csv': 'one.example.test'}, self.root)
        with self.assertRaisesRegex(jobs.JobError, 'birden fazla'):
            jobs.preview({'csv': 'one.example.test,first\none.example.test,second'}, self.root)
        self.engine.preview.side_effect = MailError('DNS bölgesi doğrulanamadı')
        with self.assertRaisesRegex(jobs.JobError, 'DNS bölgesi doğrulanamadı'):
            jobs.preview({'domain': 'one.example.test'}, self.root)

    def test_selected_server_survives_bulk_plan_and_public_job(self):
        def preview(request, root=None):
            return dict(self.plan(request['domain']), server=request['server'])
        self.engine.preview.side_effect = preview
        plans = jobs.preview({'csv': 'one.example.test,first', 'server': 'hetzner'}, self.root)
        self.assertEqual(plans[0]['server'], 'hetzner')
        job = self.queued(plans)[0]
        self.assertEqual(job['server'], 'hetzner')
        self.assertEqual(jobs.history(self.root)[0]['server'], 'hetzner')
        with self.assertRaisesRegex(jobs.JobError, 'sunucusu'):
            jobs.preview({'domain': 'one.example.test', 'server': 'unverified'}, self.root)

    def test_same_domain_on_distinct_servers_is_not_wrongly_reused(self):
        netcup = dict(self.plan(), server='netcup')
        hetzner = dict(self.plan(), server='hetzner')
        jobs_created = self.queued([netcup, hetzner])
        self.assertEqual([job['server'] for job in jobs_created], ['netcup', 'hetzner'])
        self.assertNotEqual(jobs_created[0]['job_id'], jobs_created[1]['job_id'])
        with self.assertRaisesRegex(jobs.JobError, 'zaten kuyrukta'):
            self.queued([hetzner])

    def test_request_nonce_cannot_change_server_even_if_fingerprint_is_reused(self):
        nonce = 'fixture_server_nonce'
        self.queued([dict(self.plan(), server='netcup')], request_id=nonce)
        with self.assertRaisesRegex(jobs.JobError, 'başka bir mail planına'):
            self.queued([dict(self.plan(), server='hetzner')], request_id=nonce)

    def test_same_domain_other_account_secret_is_never_delivered(self):
        job = self.queued()[0]
        jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        folder = self.root / 'mail-secrets'
        folder.mkdir(mode=0o700)
        path = folder / (job['job_id'] + '.json')
        jobs._write(path, {'account': 'someone-else@' + job['domain'], 'password': 'fixture-private-value'})
        self.assertFalse(jobs.get(job['job_id'], self.root)['credential_available'])
        with self.assertRaises(jobs.JobError):
            jobs.credentials(job['job_id'], self.root)
        self.assertTrue(path.exists())

    def test_status_keeps_remote_availability_and_server_scoped_history(self):
        self.engine.ROUTED = True
        self.engine.status = Mock(return_value={'settings': {}, 'domains': [],
                                               'servers': {'hetzner': {'available': False, 'error': 'Erişilemiyor'}}})
        job = self.queued([dict(self.plan(), server='hetzner')])[0]
        result = jobs.status(self.root)
        self.assertFalse(result['servers']['hetzner']['available'])
        self.assertEqual(result['jobs'][0]['server'], 'hetzner')
        self.assertEqual(result['jobs'][0]['job_id'], job['job_id'])

    def test_resume_advances_verification_epoch_without_discarding_remote_receipt(self):
        job = self.queued([dict(self.plan(), server='hetzner')])[0]
        remote_state = {'job_id': job['job_id'], 'key_created': True}
        jobs._update(self.root, job['job_id'], state='failed',
                     execution={'job_id': job['job_id'], 'remote_state': remote_state})
        with patch.object(jobs, '_unit_state', return_value='missing'):
            jobs.resume(job['job_id'], self.root)
        self.assertEqual(self.raw(job)['execution']['verification_epoch'], 1)
        self.assertEqual(self.raw(job)['execution']['remote_state'], remote_state)

    def test_routed_health_hook_receives_reviewed_server(self):
        hook = Mock()
        engine = types.SimpleNamespace(ROUTED=True, record_health=hook)
        plan = dict(self.plan(), server='hetzner')
        checkpoint = Mock()
        jobs._record_health(engine, plan, {'job_id': 'a' * 16}, {'ok': True}, self.root, checkpoint)
        hook.assert_called_once_with(plan, {'job_id': 'a' * 16}, {'ok': True},
                                     root=self.root, checkpoint=checkpoint)


class MailPanelApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.root.chmod(0o700)
        self.root_patch = patch.object(panel, 'ROOT', self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.uid_patch = patch.object(jobs, 'ROOT_UID', os.geteuid())
        self.uid_patch.start()
        self.addCleanup(self.uid_patch.stop)
        role_patch = patch.object(mail_config, 'server_role', return_value='netcup')
        role_patch.start()
        self.addCleanup(role_patch.stop)
        cfg = {'hosts': [], 'allow_ips': []}
        self.server = panel.Server(('127.0.0.1', 0), panel.Handler, cfg)
        host = '127.0.0.1:' + str(self.server.server_port)
        cfg['hosts'] = [host]
        self.base = 'http://' + host
        self.origin = 'https://' + host
        self.server.sessions['fixture-session'] = {'expiry': time.time() + 600, 'ip': '127.0.0.1', 'csrf': 'fixture-csrf'}
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        self.plan = {'domain': 'mail.example.test', 'account': 'first@mail.example.test', 'profile': 'self-hosted',
                     'fingerprint': 'a' * 64, 'steps': [], 'settings': {'private': 'internal-config'},
                     '_snapshot': {'private': 'internal-snapshot'}}

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, path, data=None, auth=True, csrf=True):
        headers = {'Origin': self.origin}
        if auth:
            headers['Cookie'] = 'agfodm=fixture-session'
        if csrf:
            headers['X-CSRF-Token'] = 'fixture-csrf'
        if data is not None:
            headers['Content-Type'] = 'application/json'
        request = urllib.request.Request(self.base + path, data=json.dumps(data).encode() if data is not None else None, headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())

    def test_authenticated_plan_session_review_apply_nonce_and_history(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/mail/status', auth=False)
        self.assertEqual(error.exception.code, 401)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/mail/plan', {'domain': 'mail.example.test'}, csrf=False)
        self.assertEqual(error.exception.code, 403)
        with patch.object(jobs, 'preview', return_value=[self.plan]):
            code, review = self.request('/mail/plan', {'domain': 'mail.example.test'})
        self.assertEqual(code, 200)
        visible = review['plans'][0]
        self.assertNotIn('settings', visible)
        self.assertNotIn('_snapshot', visible)
        data = {'reviews': [visible['review_id']], 'confirm': 'APPLY-MAIL-TEMPLATE', 'request_id': 'z' * 24}
        job = {'job_id': 'f' * 16, 'state': 'queued', 'request_id': data['request_id']}
        with patch.object(jobs, 'submit', return_value=[job]) as submit, patch.object(jobs, 'get', return_value=job):
            self.assertEqual(self.request('/mail/apply', data)[0], 202)
            self.assertEqual(self.request('/mail/apply', data)[0], 202)
            submit.assert_called_once()
            self.assertEqual(submit.call_args.args[0], [self.plan])
        with patch.object(jobs, 'history', return_value=[job]):
            self.assertEqual(self.request('/jobs')[1]['mail_jobs'], [job])

    def test_expired_review_or_missing_confirm_cannot_launch(self):
        with patch.object(jobs, 'preview', return_value=[self.plan]):
            review = self.request('/mail/plan', {'domain': 'mail.example.test'})[1]['plans'][0]
        with patch.object(jobs, 'submit') as submit:
            with self.assertRaises(urllib.error.HTTPError):
                self.request('/mail/apply', {'reviews': [review['review_id']]})
            self.server.sessions['fixture-session']['mail_reviews'][review['review_id']]['expiry'] = 0
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request('/mail/apply', {'reviews': [review['review_id']], 'confirm': 'APPLY-MAIL-TEMPLATE'})
            self.assertEqual(error.exception.code, 400)
            submit.assert_not_called()

    def test_recovery_and_credentials_require_explicit_action(self):
        for action, confirmation in (('resume', 'RESUME-MAIL-TEMPLATE'), ('rollback', 'ROLLBACK-MAIL-TEMPLATE'),
                                     ('abandon', 'ABANDON-MAIL-TEMPLATE')):
            with patch.object(jobs, action, return_value={'state': 'queued'}) as handler:
                with self.assertRaises(urllib.error.HTTPError):
                    self.request('/mail/' + action, {'job_id': 'a' * 16})
                self.request('/mail/' + action, {'job_id': 'a' * 16, 'confirm': confirmation})
                handler.assert_called_once_with('a' * 16, self.root)
        with patch.object(jobs, 'credentials', return_value={'account': 'first@mail.example.test', 'password': 'fixture-only'}) as handler:
            with self.assertRaises(urllib.error.HTTPError):
                self.request('/mail/credentials', {'job_id': 'a' * 16})
            value = self.request('/mail/credentials', {'job_id': 'a' * 16, 'confirm': 'SHOW-MAIL-CREDENTIAL'})[1]
            self.assertEqual(value['password'], 'fixture-only')
            handler.assert_called_once()

    def test_expected_mail_error_is_returned_to_user(self):
        with patch.object(jobs, 'preview', side_effect=jobs.JobError('Alan adı kullanıcı kararı bekliyor')):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request('/mail/plan', {'domain': 'mail.example.test'})
            self.assertEqual(error.exception.code, 409)
            self.assertEqual(json.loads(error.exception.read())['error'], 'Alan adı kullanıcı kararı bekliyor')

    def test_hetzner_panel_routes_existing_web_apply_to_local_role(self):
        item = panel.batch({'domains': 'web.example.test', 'host': 'hetzner', 'mode': 'park', 'ssl': False})
        with patch.object(panel.ops, 'local_role', return_value='hetzner'), \
                patch.object(panel.ops, 'dispatch', return_value=[{'domain': 'web.example.test', 'ok': True}]) as local, \
                patch.object(panel.ops, 'remote') as remote:
            self.assertEqual(self.request('/apply', {'items': item, 'confirm': 'APPLY-WEB'})[0], 202)
            for unused in range(50):
                value = self.request('/jobs')[1]
                if not value['busy']:
                    break
                time.sleep(.01)
            self.assertEqual(value['state'], 'completed')
            self.assertEqual(local.call_args.args[:2], ('apply', 'hetzner'))
            remote.assert_not_called()

    def test_hetzner_manual_dns_request_explains_primary_requirement(self):
        config = self.root / 'config.json'
        config.write_text(json.dumps({'role': 'hetzner'}))
        config.chmod(0o600)
        with patch.object(panel.dns_jobs, 'ROOT_UID', os.geteuid()), patch.object(panel.dns_jobs.subprocess, 'run') as launch:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request('/dns/sync', {'confirm': 'SYNC'})
            message = json.loads(error.exception.read())['error']
            self.assertIn('Netcup', message)
            launch.assert_not_called()

    def test_settings_wait_for_mail_and_dns_ownership(self):
        requested = {'mail_host': 'smtp.example.test'}
        save = Mock(return_value=requested)
        engine = types.SimpleNamespace(save_settings=save)
        with patch.object(jobs, '_engine', return_value=engine):
            with jobs._lock(self.root / 'dns.lock'):
                with self.assertRaises(urllib.error.HTTPError) as error:
                    self.request('/mail/settings', {'settings': requested})
                self.assertEqual(error.exception.code, 409)
                self.assertIn('Çalışan iş', json.loads(error.exception.read())['error'])
                save.assert_not_called()
            self.assertEqual(self.request('/mail/settings', {'settings': requested})[1]['settings'], requested)
            save.assert_called_once_with(requested, root=self.root, server='netcup')

    def test_remote_settings_target_and_review_payload_are_preserved(self):
        settings = {'mail_host': 'smtp.example.test'}
        engine = types.SimpleNamespace(save_settings=Mock(return_value=settings))
        with patch.object(jobs, '_engine', return_value=engine):
            code, value = self.request('/mail/settings', {'server': 'hetzner', 'settings': settings})
            self.assertEqual(code, 200)
            self.assertEqual(value['server'], 'hetzner')
            engine.save_settings.assert_called_once_with(settings, root=self.root, server='hetzner')
            with self.assertRaises(urllib.error.HTTPError) as failed:
                self.request('/mail/settings', {'server': 'unverified', 'settings': settings})
            self.assertEqual(failed.exception.code, 400)
        plan = dict(self.plan, server='hetzner', remote_plan={'private': 'internal'}, dns_plan={'private': 'dns'})
        with patch.object(jobs, 'preview', return_value=[plan]):
            visible = self.request('/mail/plan', {'server': 'hetzner', 'domain': plan['domain']})[1]['plans'][0]
        self.assertEqual(visible['server'], 'hetzner')
        self.assertNotIn('remote_plan', visible)
        self.assertNotIn('dns_plan', visible)

    def test_remote_settings_failure_is_an_explained_conflict(self):
        engine = types.SimpleNamespace(MailError=MailError,
                                       save_settings=Mock(side_effect=MailError('Hetzner bağlantısı doğrulanamadı')))
        with patch.object(jobs, '_engine', return_value=engine):
            with self.assertRaises(urllib.error.HTTPError) as failed:
                self.request('/mail/settings', {'server': 'hetzner', 'settings': {}})
        self.assertEqual(failed.exception.code, 409)
        self.assertIn('Hetzner bağlantısı', json.loads(failed.exception.read())['error'])


class MailCentralBoundaryTest(unittest.TestCase):
    def test_peer_cannot_start_or_mutate_central_queue_from_any_entrypoint(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(mail_config, 'server_role', return_value='hetzner'), \
                    patch.object(jobs, 'ROOT_UID', os.geteuid()), \
                    patch.object(jobs, '_prepare') as prepare, \
                    patch.object(jobs, '_dispatch_next') as dispatch:
                calls = (lambda: jobs.submit([], root), lambda: jobs.run_job('a' * 16, root),
                         lambda: jobs._run_job('a' * 16, root), lambda: jobs.resume('a' * 16, root),
                         lambda: jobs.rollback('a' * 16, root), lambda: jobs.abandon('a' * 16, root),
                         lambda: jobs.recover(root), lambda: jobs.observe(root),
                         lambda: jobs.credentials('a' * 16, root))
                for index, call in enumerate(calls):
                    with self.subTest(entrypoint=index), self.assertRaisesRegex(jobs.JobError, 'Netcup'):
                        call()
                prepare.assert_not_called()
                dispatch.assert_not_called()
                self.assertEqual(list(root.iterdir()), [])

    def test_peer_panel_guard_precedes_menu_threads_and_listener(self):
        with patch.object(mail_config, 'server_role', return_value='hetzner'), \
                patch.object(panel.threading, 'Thread') as thread, \
                patch.object(panel.menu_integration, 'sync_mirror') as menu, \
                patch.object(panel, 'Server') as server:
            with self.assertRaisesRegex(jobs.JobError, 'Netcup'):
                panel.serve({})
        thread.assert_not_called()
        menu.assert_not_called()
        server.assert_not_called()


class MailJobEngineIntegrationTest(unittest.TestCase):
    def test_real_engine_checkpoint_result_and_credentials_contract(self):
        # Reuse the external-command fixture, while retaining the actual plan,
        # executor, queue persistence and credential handoff implementations.
        from test_mail_template import MailTemplateTests
        fixture = MailTemplateTests(methodName='test_full_flow_preserves_verification_txt_and_command_order')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        owner = patch.object(jobs, 'ROOT_UID', os.geteuid())
        owner.start()
        self.addCleanup(owner.stop)
        role_patch = patch.object(mail_config, 'server_role', return_value='netcup')
        role_patch.start()
        self.addCleanup(role_patch.stop)
        import mail_template
        engine_patch = patch.object(jobs, '_engine', return_value=mail_template)
        engine_patch.start()
        self.addCleanup(engine_patch.stop)
        with patch.object(jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')), \
                patch.object(jobs._engine(), 'health_check', return_value={'ok': True, 'checks': []}):
            plan = jobs.preview({'domain': fixture.name, 'account': fixture.account, 'profile': 'self-hosted'}, fixture.root)[0]
            queued = jobs.submit([plan], fixture.root)[0]
            final = jobs.run_job(queued['job_id'], fixture.root, wait_seconds=0)
        self.assertEqual(final['state'], 'completed', final.get('error'))
        self.assertEqual([step['state'] for step in final['steps']], ['completed'] * 9)
        self.assertEqual(len(final['result']['checks']), 6)
        self.assertTrue(final['result']['ready'])
        self.assertEqual(fixture.counters, {'genkey': 1, 'createEmail': 1, 'sendmail': 1})
        self.assertTrue(final['credential_available'])
        registry = jobs._engine().read_registry(fixture.name, root=fixture.root)
        self.assertTrue(registry['health']['ok'])
        self.assertEqual(registry['health_job_id'], queued['job_id'])
        credential = jobs.credentials(queued['job_id'], fixture.root)
        self.assertEqual(credential['account'], fixture.account)
        self.assertNotIn(credential['password'], json.dumps(jobs.history(fixture.root)))
        self.assertFalse(jobs.get(queued['job_id'], fixture.root)['credential_available'])


if __name__ == '__main__':
    unittest.main()
