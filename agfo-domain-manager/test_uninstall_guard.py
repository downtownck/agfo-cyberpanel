"""Removal must keep submission and maintenance excluded without stopping jobs."""
import contextlib
import fcntl
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import uninstall_guard as guard


REAL_RUN = subprocess.run
LOCK_NAMES = ('dns-job-submit.lock', 'dashboard-upgrade.lock', 'mail-job-submit.lock')
PROBE = '''
import fcntl,json,os,sys
from pathlib import Path
root=Path(sys.argv[1]);held=[]
for name in ('dns-job-submit.lock','dashboard-upgrade.lock','mail-job-submit.lock'):
    with (root/name).open('a') as handle:
        try:
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            held.append(False)
        except BlockingIOError:
            held.append(True)
inherited=[os.fstat(int(value)).st_ino for value in sys.argv[2:]]
print(json.dumps({'held':held,'inherited':inherited}))
'''


class RemovalGuardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / 'state'
        self.root.mkdir(mode=0o700)
        self.manifest = self.base / 'manifest.json'
        self.write(self.manifest, {'slug': 'agfo-domain-manager', 'server': 'netcup'})
        patcher = mock.patch.multiple(guard, ROOT=self.root, MANIFEST=self.manifest, ROOT_UID=os.geteuid())
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, path, value):
        path.write_text(json.dumps(value), encoding='utf-8')
        path.chmod(0o600)

    def current(self, state):
        directory = self.root / 'dns-jobs'
        directory.mkdir(mode=0o700, exist_ok=True)
        job_id = '0123456789abcdef'
        self.write(self.root / 'dns-current.json', {'job_id': job_id})
        path = directory / (job_id + '.json')
        self.write(path, {'job_id': job_id, 'unit': 'agfo-domain-manager-sync-' + job_id + '.service', 'state': state})
        return path

    @contextlib.contextmanager
    def held(self, name, mode=fcntl.LOCK_EX):
        path = self.root / name
        with path.open('a') as handle:
            path.chmod(0o600)
            fcntl.flock(handle, mode | fcntl.LOCK_NB)
            yield

    def invoke(self, arguments=None):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = guard.main(arguments)
        return code, output.getvalue()

    def probe(self):
        result = REAL_RUN([sys.executable, '-c', PROBE, str(self.root)],
                          shell=False, capture_output=True, text=True, check=True)
        return json.loads(result.stdout)['held']

    def test_absent_manifest_is_idempotent_without_creating_state(self):
        self.manifest.unlink()
        self.root.rmdir()
        with mock.patch.object(guard.subprocess, 'run') as run:
            code, output = self.invoke()
        self.assertEqual(code, 0)
        self.assertIn('No managed installation', output)
        self.assertFalse(self.root.exists())
        run.assert_not_called()

    def test_queued_and_running_jobs_refuse_removal_without_changing_job(self):
        for state in ('queued', 'running'):
            with self.subTest(state=state):
                path = self.current(state)
                before = path.read_bytes()
                with mock.patch.object(guard.subprocess, 'run') as run:
                    code, output = self.invoke()
                self.assertEqual(code, 1)
                self.assertIn('Çalışan işlem durdurulmadı', output)
                self.assertEqual(path.read_bytes(), before)
                self.assertTrue(self.manifest.exists())
                run.assert_not_called()

    def test_current_job_read_is_inside_submission_lock(self):
        self.current('queued')
        original = guard._read
        observations = []

        def read(path, private=True):
            if path == self.root / 'dns-current.json':
                observations.append(self.probe()[0])
            return original(path, private)

        with mock.patch.object(guard, '_read', side_effect=read), mock.patch.object(guard.subprocess, 'run') as run:
            code, _ = self.invoke()
        self.assertEqual(code, 1)
        self.assertEqual(observations, [True])
        run.assert_not_called()

    def test_locks_are_held_in_removal_child_and_released_after_exit(self):
        self.current('completed')
        observed = []

        def removal(command, **options):
            self.assertEqual(command, ['/bin/bash', '-s'])
            self.assertIs(options['shell'], False)
            self.assertEqual(options['input'], guard.REMOVAL_SCRIPT)
            descriptors = options['pass_fds']
            result = REAL_RUN(
                [sys.executable, '-c', PROBE, str(self.root)] + [str(fd) for fd in descriptors],
                shell=False, text=True, capture_output=True, check=True, pass_fds=descriptors,
            )
            observed.append(json.loads(result.stdout))
            return subprocess.CompletedProcess(command, 0)

        with mock.patch.object(guard.subprocess, 'run', side_effect=removal):
            code, _ = self.invoke()
        self.assertEqual(code, 0)
        self.assertEqual(observed[0]['held'], [True, True, True])
        self.assertEqual(len(observed[0]['inherited']), 3)
        self.assertEqual(self.probe(), [False, False, False])

    def test_terminal_jobs_allow_removal_and_preserve_exit_failure(self):
        for state in ('completed', 'completed-with-warnings', 'failed'):
            with self.subTest(state=state):
                self.current(state)
                with mock.patch.object(guard.subprocess, 'run', return_value=subprocess.CompletedProcess([], 7)) as run:
                    code, _ = self.invoke()
                self.assertEqual(code, 7)
                run.assert_called_once()
                self.assertEqual(self.probe(), [False, False, False])

    def test_submission_contention_refuses_before_removal(self):
        with self.held(LOCK_NAMES[0]), mock.patch.object(guard.subprocess, 'run') as run:
            code, output = self.invoke()
        self.assertEqual(code, 1)
        self.assertIn('DNS isteği kaydediliyor', output)
        run.assert_not_called()

    def test_mail_submission_and_active_jobs_block_both_server_removals(self):
        directory=self.root/'mail-jobs';directory.mkdir(mode=0o700)
        job_id='fedcba9876543210';path=directory/(job_id+'.json')
        for role in ('netcup','hetzner'):
            self.write(self.manifest,{'slug':'agfo-domain-manager','server':role})
            for state in ('queued','running'):
                with self.subTest(role=role,state=state):
                    self.write(path,{'job_id':job_id,'unit':'agfo-domain-manager-mail-'+job_id+'.service','state':state})
                    before=path.read_bytes()
                    with mock.patch.object(guard.subprocess,'run') as run:
                        code,output=self.invoke()
                    self.assertEqual(code,1);self.assertIn('Mail işi kuyrukta',output)
                    self.assertEqual(path.read_bytes(),before);run.assert_not_called()
        path.unlink()
        with self.held('mail-job-submit.lock'),mock.patch.object(guard.subprocess,'run') as run:
            code,output=self.invoke()
        self.assertEqual(code,1);self.assertIn('Mail isteği kaydediliyor',output)
        run.assert_not_called()

    def test_terminal_mail_records_are_retained_and_allow_hetzner_removal(self):
        self.write(self.manifest,{'slug':'agfo-domain-manager','server':'hetzner'})
        directory=self.root/'mail-jobs';directory.mkdir(mode=0o700)
        job_id='fedcba9876543210';path=directory/(job_id+'.json')
        for state in ('completed','completed-with-warnings','failed','interrupted','abandoned','rolled-back'):
            self.write(path,{'job_id':job_id,'unit':'agfo-domain-manager-mail-'+job_id+'.service','state':state})
            before=path.read_bytes()
            with mock.patch.object(guard.subprocess,'run',return_value=subprocess.CompletedProcess([],0)) as run:
                code,_=self.invoke()
            self.assertEqual(code,0);self.assertEqual(path.read_bytes(),before)
            run.assert_called_once()

    def test_shared_web_and_exclusive_upgrade_locks_both_block_removal(self):
        for mode in (fcntl.LOCK_SH, fcntl.LOCK_EX):
            with self.subTest(mode=mode):
                with self.held(LOCK_NAMES[1], mode), mock.patch.object(guard.subprocess, 'run') as run:
                    code, output = self.invoke()
                self.assertEqual(code, 1)
                self.assertIn('Yükseltme, web veya DNS işlemi çalışıyor', output)
                run.assert_not_called()

    def test_unreadable_or_unknown_job_refuses_without_raw_data(self):
        for state in ('unknown-state', ['invalid-state']):
            with self.subTest(state=state):
                self.current(state)
                with mock.patch.object(guard.subprocess, 'run') as run:
                    code, output = self.invoke()
                self.assertEqual(code, 1)
                self.assertIn('DNS iş durumu doğrulanamadı', output)
                self.assertNotIn(str(state), output)
                run.assert_not_called()
        (self.root / 'dns-current.json').write_text('{invalid-private-record', encoding='utf-8')
        with mock.patch.object(guard.subprocess, 'run') as run:
            code, output = self.invoke()
        self.assertEqual(code, 1)
        self.assertNotIn('invalid-private-record', output)
        run.assert_not_called()

    def test_unsafe_locks_and_private_state_refuse_removal(self):
        lock = self.root / LOCK_NAMES[0]
        for kind in ('symlink', 'public-mode', 'hardlink'):
            with self.subTest(kind=kind):
                if kind == 'symlink':
                    lock.symlink_to(self.manifest)
                elif kind == 'hardlink':
                    os.link(str(self.manifest), str(lock))
                else:
                    lock.write_text('')
                    lock.chmod(0o644)
                with mock.patch.object(guard.subprocess, 'run') as run:
                    code, _ = self.invoke()
                self.assertEqual(code, 1)
                run.assert_not_called()
                lock.unlink()
        self.root.chmod(0o755)
        with mock.patch.object(guard.subprocess, 'run') as run:
            code, _ = self.invoke()
        self.assertEqual(code, 1)
        run.assert_not_called()

    def test_role_root_and_argument_checks_cannot_skip_guard(self):
        with mock.patch.object(guard.subprocess, 'run') as run:
            self.assertEqual(self.invoke(['--remove-body'])[0], 1)
            with mock.patch.object(guard.os, 'geteuid', return_value=guard.ROOT_UID + 1):
                self.assertEqual(self.invoke()[0], 1)
            self.write(self.manifest, {'slug': 'another-tool', 'server': 'netcup'})
            self.assertEqual(self.invoke()[0], 1)
            self.write(self.manifest, {'slug': 'agfo-domain-manager', 'server': 'unknown'})
            self.assertEqual(self.invoke()[0], 1)
            run.assert_not_called()

    def test_menu_rollback_failure_still_stops_before_service_or_file_removal(self):
        app = self.base / 'app'
        app.mkdir()
        (app / 'panel_setup.py').write_text('import sys\nsys.exit(1)\n')
        commands = self.base / 'commands'
        commands.mkdir()
        # Run the retained root-only shell path in an isolated command fixture;
        # the production Python/root checks have their own rejection assertion.
        identity = commands / 'id'
        identity.write_text('#!/bin/sh\n[ "$1" = -u ] || exit 1\nprintf "0\\n"\n')
        identity.chmod(0o700)
        mutation = self.base / 'mutation'
        for name in ('systemctl', 'rm'):
            path = commands / name
            path.write_text('#!/bin/sh\nprintf called >> ' + shlex.quote(str(mutation)) + '\n')
            path.chmod(0o700)
        body = guard.REMOVAL_SCRIPT.replace('/opt/agfo-domain-manager', str(app)).replace(
            '/var/lib/agfo/installed/agfo-domain-manager.json', str(self.manifest))
        observed = []

        def removal(command, **options):
            env = dict(os.environ, PATH=str(commands) + os.pathsep + os.environ.get('PATH', ''))
            result = REAL_RUN(command, capture_output=True, env=env, **options)
            observed.append(result)
            return result

        with mock.patch.object(guard, 'REMOVAL_SCRIPT', body), mock.patch.object(guard.subprocess, 'run', side_effect=removal):
            code, _ = self.invoke()
        self.assertEqual(code, 1)
        self.assertIn('Menu removal blocked or rolled back; service removal was not started', observed[0].stdout)
        self.assertFalse(mutation.exists())
        self.assertTrue(self.manifest.exists())
        self.assertTrue(app.exists())
        self.assertEqual(self.probe(), [False, False, False])


if __name__ == '__main__':
    unittest.main()
