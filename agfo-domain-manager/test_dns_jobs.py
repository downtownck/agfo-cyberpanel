import contextlib
import fcntl
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import dns_jobs
import dns_sync


class ManualDnsJobs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.uid = patch.object(dns_jobs, 'ROOT_UID', os.geteuid())
        self.uid.start()
        self.addCleanup(self.uid.stop)
        self.write('config.json', {'role': 'netcup'})
        self.write('dns-status.json', {'at': '2000-01-01T00:00:00+00:00', 'rows': []})

    def write(self, name, data):
        path = self.root / name
        path.write_text(json.dumps(data))
        path.chmod(0o600)

    def read(self, name):
        return json.loads((self.root / name).read_text())

    def queued(self):
        with patch.object(dns_jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)):
            return dns_jobs.submit(self.root)

    @staticmethod
    def report():
        return {'rows': [{'domain': name, 'status': 'in-sync'} for name in
                         ('one.example.invalid', 'two.example.invalid', 'three.example.invalid')],
                'health': 'ok', 'warnings': 0, 'errors': 0}

    @contextlib.contextmanager
    def held(self, name):
        path = self.root / name
        handle = os.fdopen(os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600), 'a')
        with handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield handle

    def test_success_commits_fresh_report_before_terminal_job_and_records_steps(self):
        job = self.queued()
        previous = self.read('dns-status.json')['at']
        seen = []
        original_write = dns_jobs._write

        def writing(path, value):
            if path.name == job['job_id'] + '.json' and value.get('state') == 'completed':
                self.assertEqual(self.read('dns-status.json')['at'], value['report_at'])
                seen.append('report-already-committed')
            return original_write(path, value)

        def sync(cfg, apply=False, progress=None, force=False):
            self.assertEqual(cfg['role'], 'netcup')
            self.assertTrue(apply)
            self.assertTrue(force)
            active = dns_jobs.current(self.root, recover=False)
            self.assertEqual((active['state'], active['queue_count']), ('running', 0))
            for step in ('purge', 'notify', 'retrieve', 'soa_compare'):
                progress({'domain': 'one.example.invalid', 'step': step,
                          'state': 'completed', 'message': step + ' tamamlandı'})
            for name in ('dashboard-upgrade.lock', 'dns.lock'):
                with (self.root / name).open('a') as handle:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return self.report()

        with patch.object(dns_jobs, '_write', side_effect=writing), patch.object(dns_sync, 'run_sync', side_effect=sync):
            final = dns_jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        report = self.read('dns-status.json')
        self.assertEqual(final['state'], 'completed')
        self.assertEqual(final['message'], '3 bölge eşleşik')
        self.assertEqual(final['result']['matched'], 3)
        self.assertEqual(report['job_id'], job['job_id'])
        self.assertGreater(dns_jobs._instant(report['at']), dns_jobs._instant(previous))
        self.assertGreater(dns_jobs._instant(report['at']), dns_jobs._instant(job['requested_at']))
        self.assertEqual([event['step'] for event in final['events']], ['purge', 'notify', 'retrieve', 'soa_compare'])
        self.assertEqual(seen, ['report-already-committed'])
        for name in ('dashboard-upgrade.lock', 'dns.lock'):
            with self.held(name):
                pass

    def test_failed_engine_returns_safe_error_and_advances_report(self):
        job = self.queued()
        before = self.read('dns-status.json')['at']
        with patch.object(dns_sync, 'run_sync', side_effect=dns_sync.Blocked('Bölge kapsamı doğrulanamadı')):
            final = dns_jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        report = self.read('dns-status.json')
        self.assertEqual(final['state'], 'failed')
        self.assertEqual(final['error'], 'Bölge kapsamı doğrulanamadı')
        self.assertEqual(report['error'], final['error'])
        self.assertEqual(report['errors'], 1)
        self.assertGreater(dns_jobs._instant(report['at']), dns_jobs._instant(before))
        with self.held('dashboard-upgrade.lock'), self.held('dns.lock'):
            pass

    def test_unexpected_error_does_not_echo_command_or_configuration(self):
        job = self.queued()
        with patch.object(dns_sync, 'run_sync', side_effect=RuntimeError('private fixture credential')):
            final = dns_jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(final['error'], 'DNS işlemi tamamlanamadı (RuntimeError)')
        self.assertNotIn('private fixture credential', json.dumps(final))

    def test_duplicate_request_reuses_one_active_job(self):
        with patch.object(dns_jobs.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as launch, \
                patch.object(dns_jobs, '_unit_state', return_value='active'):
            first = dns_jobs.submit(self.root)
            second = dns_jobs.submit(self.root)
        self.assertEqual(second['job_id'], first['job_id'])
        self.assertTrue(second['reused'])
        self.assertEqual(second['queue_count'], 1)
        self.assertEqual(launch.call_count, 1)
        command, options = launch.call_args
        self.assertEqual(command[0][0], 'systemd-run')
        self.assertIn('--unit=' + first['unit'], command[0])
        self.assertIn('--property=RuntimeMaxSec=45min', command[0])
        self.assertFalse(options['shell'])

    def test_queue_waits_for_upgrade_and_dns_locks_then_runs(self):
        for lock_name in ('dashboard-upgrade.lock', 'dns.lock'):
            with self.subTest(lock=lock_name):
                job = self.queued()
                outcomes = []
                with patch.object(dns_sync, 'run_sync', return_value=self.report()) as engine:
                    with self.held(lock_name):
                        worker = threading.Thread(target=lambda: outcomes.append(
                            dns_jobs.run_job(job['job_id'], self.root, wait_seconds=3)))
                        worker.start()
                        self.addCleanup(worker.join, 4)
                        for _ in range(100):
                            waiting = dns_jobs.current(self.root, recover=False)
                            if 'bekleniyor' in waiting['message']:
                                break
                            time.sleep(.01)
                        self.assertEqual(waiting['state'], 'queued')
                        self.assertEqual(waiting['queue_count'], 1)
                        self.assertIn('bekleniyor', waiting['message'])
                        engine.assert_not_called()
                    worker.join(4)
                    self.assertFalse(worker.is_alive())
                    self.assertEqual(outcomes[0]['state'], 'completed')
                    engine.assert_called_once()

    def test_wait_timeout_reports_failure_without_stopping_existing_operation(self):
        job = self.queued()
        with self.held('dns.lock'), patch.object(dns_sync, 'run_sync') as engine, \
                patch.object(dns_jobs.subprocess, 'run') as commands:
            failed = dns_jobs.run_job(job['job_id'], self.root, wait_seconds=0)
            self.assertEqual(failed['state'], 'failed')
            self.assertIn('bekleme süresini aştı', failed['message'])
            self.assertIn('çalışan işlem durdurulmadı', failed['message'])
            engine.assert_not_called()
            commands.assert_not_called()
        self.assertEqual(self.read('dns-status.json')['job_id'], job['job_id'])

    def test_upgrade_replacing_engine_while_queued_cannot_run_mixed_source(self):
        for changed_name in ('dns_sync.py', 'domain_manager.py'):
            with self.subTest(changed=changed_name):
                directory = self.root / 'engine-source'
                directory.mkdir(exist_ok=True)
                sources = tuple(directory / name for name in ('dns_sync.py', 'domain_manager.py'))
                for path in sources:
                    path.write_text('# source before upgrade\n')
                job = self.queued()
                outcomes = []
                with patch.object(dns_jobs, '_ENGINE_FILES', sources):
                    imported = dns_jobs._engine_signature()
                    with patch.object(dns_jobs, '_IMPORTED_ENGINE_SIGNATURE', imported), \
                            patch.object(dns_sync, 'run_sync') as engine:
                        with self.held('dashboard-upgrade.lock'):
                            worker = threading.Thread(target=lambda: outcomes.append(
                                dns_jobs.run_job(job['job_id'], self.root, wait_seconds=3)))
                            worker.start()
                            self.addCleanup(worker.join, 4)
                            for _ in range(100):
                                waiting = dns_jobs.current(self.root, recover=False)
                                if 'bekleniyor' in waiting['message']:
                                    break
                                time.sleep(.01)
                            self.assertEqual(waiting['state'], 'queued')
                            self.assertIn('bekleniyor', waiting['message'])
                            (directory / changed_name).write_text('# source after upgrade\n')
                        worker.join(4)
                        self.assertFalse(worker.is_alive())
                        engine.assert_not_called()
                self.assertEqual(outcomes[0]['state'], 'failed')
                self.assertIn('yazılımı bekleme sırasında değişti', outcomes[0]['message'])
                self.assertIn('yeniden başlatın', outcomes[0]['message'])
                report = self.read('dns-status.json')
                self.assertEqual(report['job_id'], job['job_id'])
                self.assertGreater(dns_jobs._instant(report['at']), dns_jobs._instant(job['requested_at']))
                with self.held('dashboard-upgrade.lock'), self.held('dns.lock'):
                    pass

    def test_dead_worker_becomes_explicit_failure_with_fresh_report(self):
        job = self.queued()
        before = self.read('dns-status.json')['at']
        with patch.object(dns_jobs, '_unit_state', return_value='missing'):
            failed = dns_jobs.current(self.root)
        self.assertEqual(failed['state'], 'failed')
        self.assertEqual(failed['queue_count'], 0)
        self.assertIn('sonuç yazmadan', failed['error'])
        self.assertEqual(failed['job_id'], job['job_id'])
        self.assertGreater(dns_jobs._instant(self.read('dns-status.json')['at']), dns_jobs._instant(before))

    def test_worker_finishing_before_launch_response_stays_terminal(self):
        def launch(*args, **kwargs):
            job = dns_jobs.current(self.root, recover=False)
            dns_jobs.run_job(job['job_id'], self.root, wait_seconds=0)
            return subprocess.CompletedProcess(args[0], 0)

        with patch.object(dns_jobs.subprocess, 'run', side_effect=launch), \
                patch.object(dns_sync, 'run_sync', return_value=self.report()):
            job = dns_jobs.submit(self.root)
        self.assertEqual(job['state'], 'completed')
        self.assertEqual(job['queue_count'], 0)
        self.assertEqual(job['report_at'], self.read('dns-status.json')['at'])

    def test_missing_launcher_fails_and_does_not_leave_queued_request(self):
        with patch.object(dns_jobs.subprocess, 'run', side_effect=FileNotFoundError('systemd-run')):
            with self.assertRaisesRegex(dns_jobs.JobError, 'başlatılamadı'):
                dns_jobs.submit(self.root)
        failed = dns_jobs.current(self.root)
        self.assertEqual(failed['state'], 'failed')
        self.assertEqual(self.read('dns-status.json')['errors'], 1)

    def test_lost_launch_acknowledgement_does_not_duplicate_running_worker(self):
        with patch.object(dns_jobs.subprocess, 'run', side_effect=subprocess.TimeoutExpired('systemd-run', 15)) as launch, \
                patch.object(dns_jobs, '_unit_state', return_value='active'):
            job = dns_jobs.submit(self.root)
            duplicate = dns_jobs.submit(self.root)
        self.assertEqual(job['state'], 'queued')
        self.assertEqual(duplicate['job_id'], job['job_id'])
        self.assertEqual(launch.call_count, 1)

    def test_unknown_launch_state_is_preserved_until_it_can_be_verified(self):
        with patch.object(dns_jobs.subprocess, 'run', side_effect=subprocess.TimeoutExpired('systemd-run', 15)) as launch, \
                patch.object(dns_jobs, '_unit_state', side_effect=dns_jobs.JobError('Geçici servis sorgusu hatası')):
            job = dns_jobs.submit(self.root)
            duplicate = dns_jobs.submit(self.root)
        self.assertEqual(job['state'], 'queued')
        self.assertTrue(job['launch_pending'])
        self.assertIn('doğrulanamadı', job['message'])
        self.assertEqual(duplicate['job_id'], job['job_id'])
        self.assertEqual(launch.call_count, 1)

    def test_completed_request_cannot_execute_again(self):
        job = self.queued()
        with patch.object(dns_sync, 'run_sync', return_value=self.report()) as engine:
            first = dns_jobs.run_job(job['job_id'], self.root, wait_seconds=0)
            second = dns_jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertEqual(first, second)
        engine.assert_called_once()

    def test_terminal_report_remains_new_when_wall_clock_is_behind_previous_report(self):
        job = self.queued()
        future = '2099-01-01T00:00:00.000000+00:00'
        self.write('dns-status.json', {'at': future, 'rows': []})
        with patch.object(dns_sync, 'run_sync', return_value=self.report()):
            final = dns_jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        self.assertGreater(dns_jobs._instant(final['report_at']), dns_jobs._instant(future))

    def test_history_retains_finished_jobs_and_bounds_events(self):
        job = self.queued()
        with patch.object(dns_jobs, 'EVENT_LIMIT', 3):
            for step in ('zone', 'purge', 'notify', 'retrieve', 'soa_compare'):
                dns_jobs._event(self.root, job['job_id'], {'domain': 'one.example.invalid',
                                'step': step, 'state': 'completed', 'message': 'Tamamlandı'})
        with patch.object(dns_sync, 'run_sync', return_value=self.report()):
            dns_jobs.run_job(job['job_id'], self.root, wait_seconds=0)
        second = self.queued()
        with patch.object(dns_jobs, '_unit_state', return_value='active'):
            history = dns_jobs.history(self.root)
        self.assertEqual([item['job_id'] for item in history], [second['job_id'], job['job_id']])
        self.assertEqual(history[1]['events_omitted'], 2)
        self.assertEqual([entry['step'] for entry in history[1]['events']], ['notify', 'retrieve', 'soa_compare'])

    def test_config_role_and_private_paths_are_checked_before_launch(self):
        self.write('config.json', {'role': 'hetzner'})
        with patch.object(dns_jobs.subprocess, 'run') as launch:
            with self.assertRaisesRegex(dns_jobs.JobError, 'Netcup'):
                dns_jobs.submit(self.root)
            launch.assert_not_called()
        self.write('config.json', {'role': 'netcup'})
        target = self.root / 'unrelated.json'
        self.write(target.name, {})
        (self.root / 'dns-current.json').symlink_to(target)
        with patch.object(dns_jobs.subprocess, 'run') as launch:
            with self.assertRaises(dns_jobs.JobError):
                dns_jobs.submit(self.root)
            launch.assert_not_called()
        self.assertEqual(self.read(target.name), {})

    def test_systemd_missing_unit_is_recognized_even_with_nonzero_exit(self):
        result = subprocess.CompletedProcess([], 1, stdout='LoadState=not-found\nActiveState=inactive\n')
        with patch.object(dns_jobs.subprocess, 'run', return_value=result) as command:
            self.assertEqual(dns_jobs._unit_state('agfo-domain-manager-sync-' + 'a' * 16 + '.service'), 'missing')
        self.assertFalse(command.call_args.kwargs['shell'])


if __name__ == '__main__':
    unittest.main()
