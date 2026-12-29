import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import package_archive
import upgrade_queue as queue


def release_source(source):
    files = {
        'install.sh': b'#!/bin/bash\nAPP_VERSION=0.8.10\n',
        'uninstall.sh': b'#!/bin/bash\nexit 0\n',
        'VERSION': b'0.8.10\n',
        'panel.py': b'# panel fixture\n',
        'dns_sync.py': b'# DNS worker fixture\n',
        'upgrade_queue.py': b'# queue fixture; never executed by these tests\n',
        'upgrade_dashboard.py': b'# transactional upgrade fixture\n',
        'package_archive.py': b'# archive fixture\n',
        'dns_timer.py': b'# timer fixture\n',
        'menu_integration.py': b'# menu fixture\n',
        'token_auth.py': b'# token fixture\n',
        'examples/domains.csv': b'domain,mode\nexample.test,park\n',
    }
    for name in queue.REQUIRED:
        if name not in files:
            files[name]=b'{}\n' if name.endswith('.json') else b'# verified mail fixture\n'
    rows = []
    for name, content in files.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        rows.append({'path': name, 'mode': 0o755 if name.endswith('.sh') else 0o644,
                     'sha256': hashlib.sha256(content).hexdigest()})
    manifest = {'slug': 'agfo-domain-manager', 'version': '0.8.10',
                'date': '2026-11-30', 'files': rows}
    (source / 'release.json').write_text(json.dumps(manifest, indent=2))
    return files, manifest


class DurableUpgradeQueue(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'runner-temporary' / 'package'
        self.source.mkdir(parents=True)
        self.state = self.root / 'state'
        self.state.mkdir(mode=0o700)
        self.server = self.root / 'server.json'
        self.server.write_text('{"server":"netcup"}')
        self.server.chmod(0o600)
        self.files, self.manifest = release_source(self.source)
        self.active_state = 'active'
        self.launch_error = None
        self.clock = 0.0
        self.after_sleep = None
        self.commands = []
        self.stdout = io.StringIO()
        self.start(patch.object(queue, 'STATE', self.state))
        self.start(patch.object(queue.upgrade_dashboard.mail_config, 'SERVER', self.server))
        self.start(patch.object(queue.upgrade_dashboard.mail_config, 'ROOT_UID', os.geteuid()))
        self.start(patch.object(queue, 'ROOT_UID', os.geteuid()))
        self.start(patch.object(queue.upgrade_dashboard, 'VERSION', '0.8.10'))
        self.start(patch.object(queue, 'time', types.SimpleNamespace(
            monotonic=lambda: self.clock, sleep=self.tick)))
        self.service = self.start(patch.object(queue.subprocess, 'run', side_effect=self.command))
        self.start(contextlib.redirect_stdout(self.stdout))

    def tick(self, seconds):
        self.clock += seconds
        if self.after_sleep is not None:
            self.after_sleep()

    def start(self, manager):
        if hasattr(manager, 'start'):
            result = manager.start()
            self.addCleanup(manager.stop)
            return result
        result = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)
        return result

    def command(self, args, **kwargs):
        self.commands.append(args)
        if args[0] == 'systemd-run':
            if self.launch_error:
                raise self.launch_error
            return subprocess.CompletedProcess(args, 0, '', '')
        if args[:2] == ['systemctl', 'show']:
            return subprocess.CompletedProcess(args, 0,
                'LoadState=loaded\nActiveState=' + self.active_state + '\n', '')
        self.fail('Unexpected external command: ' + repr(args))

    def staged(self):
        directories = list(self.state.glob('revision-upgrade-*'))
        self.assertEqual(len(directories), 1)
        directory = directories[0]
        return directory, directory / 'payload', directory / 'job.json'

    def status(self):
        return json.loads((self.state / 'upgrade-status.json').read_text())

    def test_hetzner_submission_is_rejected_before_queue_files_or_launch(self):
        self.server.write_text('{"server":"hetzner"}')
        with self.assertRaisesRegex(RuntimeError,'yalnız Netcup'):
            queue.submit(self.source)
        self.assertEqual(list(self.state.iterdir()),[])
        self.assertEqual(self.commands,[])

    def test_hetzner_worker_does_not_modify_existing_queued_metadata(self):
        queue.submit(self.source)
        directory,candidate,job_path=self.staged()
        before={str(path):path.read_bytes() for path in self.state.rglob('*') if path.is_file()}
        self.server.write_text('{"server":"hetzner"}')
        self.commands.clear()
        with patch.object(queue,'__file__',str(candidate/'upgrade_queue.py')):
            with self.assertRaisesRegex(RuntimeError,'yalnız Netcup'):
                queue.run_job(job_path)
        after={str(path):path.read_bytes() for path in self.state.rglob('*') if path.is_file()}
        self.assertEqual(before,after)
        self.assertEqual(self.commands,[])

    def test_submit_copies_only_verified_payload_outside_runner_and_keeps_private_state(self):
        (self.source / 'unlisted-private.txt').write_text('must not be staged')
        result = queue.submit(self.source)
        directory, candidate, job_path = self.staged()
        self.assertEqual(result['state'], 'queued')
        self.assertFalse(result['already_queued'])
        self.assertEqual(self.status()['version'], '0.8.10')
        for path in (self.state, directory, candidate):
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        for path in (job_path, directory / 'status.json', self.state / 'upgrade-status.json'):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertFalse((candidate / 'unlisted-private.txt').exists())
        self.assertTrue((candidate / 'upgrade_queue.py').is_file())
        manifest, rows = package_archive.payload(candidate)
        self.assertEqual(manifest, self.manifest)
        self.assertEqual({row['path'] for row in rows}, set(self.files))
        for name, content in self.files.items():
            self.assertEqual((candidate / name).read_bytes(), content)
        job = json.loads(job_path.read_text())
        self.assertEqual(job['manifest_sha256'], hashlib.sha256((candidate / 'release.json').read_bytes()).hexdigest())
        launch = self.commands[0]
        self.assertEqual(launch[0], 'systemd-run')
        self.assertIn('--property=WorkingDirectory=' + str(candidate), launch)
        self.assertIn('--property=User=root', launch)
        self.assertEqual(launch[-5:], ['-B', '-u', str(candidate / 'upgrade_queue.py'), 'run', str(job_path)])
        shutil.rmtree(self.source.parent)
        self.assertEqual(package_archive.payload(candidate)[0]['version'], '0.8.10')
        self.assertIn('NOT installed yet', self.stdout.getvalue())
        self.assertIn('Read current status as root: /usr/bin/python3 -m json.tool ' + str(self.state / 'upgrade-status.json'), self.stdout.getvalue())
        self.assertEqual(self.clock, 5.0)

    def test_same_version_active_job_is_not_duplicated(self):
        first = queue.submit(self.source)
        second = queue.submit(self.source)
        self.assertTrue(second['already_queued'])
        self.assertEqual(second['job_id'], first['job_id'])
        self.staged()
        self.assertEqual(sum(args[0] == 'systemd-run' for args in self.commands), 1)

    def test_active_different_version_is_rejected_without_creating_job(self):
        queue._write(self.state / 'upgrade-status.json', {
            'job_id': '0123456789ab', 'version': '0.5.0', 'state': 'waiting-dns',
            'unit': 'agfo-domain-manager-upgrade-0123456789ab.service'})
        before = (self.state / 'upgrade-status.json').read_bytes()
        with self.assertRaisesRegex(RuntimeError, 'different upgrade version'):
            queue.submit(self.source)
        self.assertEqual((self.state / 'upgrade-status.json').read_bytes(), before)
        self.assertEqual(list(self.state.glob('revision-upgrade-*')), [])
        self.assertFalse(any(args[0] == 'systemd-run' for args in self.commands))

    def test_failed_launch_keeps_candidate_and_never_reports_installed(self):
        self.launch_error = subprocess.CalledProcessError(1, 'systemd-run')
        with self.assertRaisesRegex(RuntimeError, 'launch could not be confirmed'):
            queue.submit(self.source)
        directory, candidate, _ = self.staged()
        self.assertEqual(self.status()['state'], 'launch-unconfirmed')
        self.assertEqual(json.loads((directory / 'status.json').read_text())['state'], 'launch-unconfirmed')
        shutil.rmtree(self.source.parent)
        self.assertEqual(package_archive.payload(candidate)[0]['version'], '0.8.10')
        self.assertNotIn('NOT installed yet', self.stdout.getvalue())

    def test_lost_launch_acknowledgment_does_not_overwrite_worker_progress(self):
        def lost_ack(args, **kwargs):
            _, _, job_path = self.staged()
            job = json.loads(job_path.read_text())
            queue._report(job, 'waiting-dns', 'Existing DNS operation is still finishing.')
            raise subprocess.TimeoutExpired(args, 20)
        with patch.object(queue.subprocess, 'run', side_effect=lost_ack):
            with self.assertRaises(RuntimeError):
                queue.submit(self.source)
        directory, candidate, _ = self.staged()
        self.assertEqual(self.status()['state'], 'waiting-dns')
        self.assertEqual(json.loads((directory / 'status.json').read_text())['state'], 'waiting-dns')
        self.assertEqual(package_archive.payload(candidate)[0]['version'], '0.8.10')

    def test_detected_worker_failure_is_not_returned_as_queued_success(self):
        def acknowledged_failure(args, **kwargs):
            _, _, job_path = self.staged()
            job = json.loads(job_path.read_text())
            queue._report(job, 'failed', 'Live preflight failed.', error_type='RuntimeError')
            return subprocess.CompletedProcess(args, 0, '', '')
        with patch.object(queue.subprocess, 'run', side_effect=acknowledged_failure):
            with self.assertRaisesRegex(RuntimeError, '[Ff]ailed'):
                queue.submit(self.source)
        self.assertEqual(self.status()['state'], 'failed')
        self.assertNotIn('queued; NOT installed yet', self.stdout.getvalue())

    def test_failure_after_launch_is_observed_and_reported_without_full_wait(self):
        def fail_during_observation():
            if self.clock >= 1.0:
                _, _, job_path = self.staged()
                queue._report(json.loads(job_path.read_text()), 'failed', 'Timer validation failed.', error_type='RuntimeError')
                self.after_sleep = None
        self.after_sleep = fail_during_observation
        with self.assertRaisesRegex(RuntimeError, 'Timer validation failed'):
            queue.submit(self.source)
        self.assertEqual(self.clock, 1.0)
        self.assertEqual(self.status()['state'], 'failed')
        self.assertIn('Current phase: failed', self.stdout.getvalue())
        self.assertIn('Read current status as root:', self.stdout.getvalue())
        self.assertNotIn('NOT installed yet', self.stdout.getvalue())

    def test_observation_reports_actual_waiting_phase_and_returns_within_five_seconds(self):
        def waiting_during_observation():
            _, _, job_path = self.staged()
            queue._report(json.loads(job_path.read_text()), 'waiting-dns', 'Existing DNS operation is finishing.')
            self.after_sleep = None
        self.after_sleep = waiting_during_observation
        result = queue.submit(self.source)
        self.assertEqual(result['state'], 'waiting-dns')
        self.assertEqual(self.clock, 5.0)
        self.assertEqual(queue.WAIT_SECONDS, 1500)
        self.assertIn('Current phase: waiting-dns', self.stdout.getvalue())
        self.assertIn('is waiting-dns; NOT installed yet', self.stdout.getvalue())
        self.assertIn('continues after Runner closes', self.stdout.getvalue())

    def test_completion_during_observation_reports_menu_pending(self):
        def completed_during_observation():
            _, _, job_path = self.staged()
            queue._report(json.loads(job_path.read_text()), 'installed-menu-pending', 'Code installed; menu reload pending.')
            self.after_sleep = None
        self.after_sleep = completed_during_observation
        result = queue.submit(self.source)
        self.assertEqual(result['state'], 'installed-menu-pending')
        self.assertLess(self.clock, 5.0)
        self.assertIn('installed; menu reload pending', self.stdout.getvalue())
        self.assertNotIn('NOT installed yet', self.stdout.getvalue())

    def test_manifest_must_list_background_launcher(self):
        self.manifest['files'] = [row for row in self.manifest['files'] if row['path'] != 'upgrade_queue.py']
        (self.source / 'release.json').write_text(json.dumps(self.manifest))
        # An unlisted local file is not part of the verified copied payload.
        self.assertTrue((self.source / 'upgrade_queue.py').exists())
        with self.assertRaises((ValueError, RuntimeError)):
            queue.submit(self.source)
        self.assertFalse(any(args[0] == 'systemd-run' for args in self.commands))
        self.assertFalse((self.state / 'upgrade-status.json').exists())

    def test_payload_checksum_is_rechecked_after_copy(self):
        original = package_archive.payload
        def concurrent_change(path):
            checked = original(path)
            if Path(path) == self.source:
                (self.source / 'panel.py').write_bytes(b'# changed after validation\n')
            return checked
        with patch.object(package_archive, 'payload', side_effect=concurrent_change):
            with self.assertRaisesRegex(ValueError, 'checksum'):
                queue.submit(self.source)
        self.assertFalse(any(args[0] == 'systemd-run' for args in self.commands))
        self.assertFalse((self.state / 'upgrade-status.json').exists())

    def test_run_uses_staged_source_and_reports_progress_before_menu_pending(self):
        queue.submit(self.source)
        directory, candidate, job_path = self.staged()
        shutil.rmtree(self.source.parent)
        def apply(*, progress, wait_seconds):
            self.assertEqual(wait_seconds, 1500)
            self.assertEqual(self.status()['state'], 'starting')
            progress('waiting-dns', 'An existing DNS operation is finishing.')
            self.assertEqual(self.status()['state'], 'waiting-dns')
            self.assertEqual(json.loads((directory / 'status.json').read_text())['state'], 'waiting-dns')
        with patch.object(queue, '__file__', str(candidate / 'upgrade_queue.py')), \
                patch.object(queue.upgrade_dashboard, 'main', side_effect=apply) as upgrade:
            result = queue.run_job(job_path)
        upgrade.assert_called_once()
        self.assertEqual(result['state'], 'installed-menu-pending')
        self.assertEqual(result['menu_status_file'], str(self.state / 'menu-status.json'))
        self.assertEqual(self.status(), result)
        self.assertEqual(json.loads((directory / 'status.json').read_text()), result)

    def test_run_failure_is_reported_and_staged_evidence_is_retained(self):
        queue.submit(self.source)
        directory, candidate, job_path = self.staged()
        with patch.object(queue, '__file__', str(candidate / 'upgrade_queue.py')), \
                patch.object(queue.upgrade_dashboard, 'main', side_effect=RuntimeError('Timed out waiting for DNS operation')):
            with self.assertRaisesRegex(RuntimeError, 'Timed out'):
                queue.run_job(job_path)
        self.assertEqual(self.status()['state'], 'failed')
        self.assertEqual(self.status()['error_type'], 'RuntimeError')
        self.assertEqual(json.loads((directory / 'status.json').read_text()), self.status())
        self.assertEqual(package_archive.payload(candidate)[0]['version'], '0.8.10')

    def test_run_rejects_wrong_job_path_and_execution_directory(self):
        queue.submit(self.source)
        _, candidate, job_path = self.staged()
        alias = job_path.with_name('other-job.json')
        queue._write(alias, json.loads(job_path.read_text()))
        with patch.object(queue.upgrade_dashboard, 'main') as upgrade:
            with patch.object(queue, '__file__', str(candidate / 'upgrade_queue.py')):
                with self.assertRaisesRegex(ValueError, 'verified staged payload'):
                    queue.run_job(alias)
                self.assertEqual(self.status()['state'], 'queued')
            with patch.object(queue, '__file__', str(self.source / 'upgrade_queue.py')):
                with self.assertRaisesRegex(ValueError, 'verified staged payload'):
                    queue.run_job(job_path)
            upgrade.assert_not_called()
        self.assertEqual(self.status()['state'], 'failed')

    def test_safe_job_records_candidate_permission_failure_before_payload_validation(self):
        queue.submit(self.source)
        _, candidate, job_path = self.staged()
        candidate.chmod(0o755)
        with patch.object(queue, '__file__', str(candidate / 'upgrade_queue.py')), \
                patch.object(queue.upgrade_dashboard, 'main') as upgrade:
            with self.assertRaisesRegex(ValueError, 'private root-owned directory'):
                queue.run_job(job_path)
            upgrade.assert_not_called()
        self.assertEqual(self.status()['state'], 'failed')
        self.assertEqual(self.status()['error_type'], 'ValueError')

    def test_run_rejects_payload_tampering_before_upgrade(self):
        queue.submit(self.source)
        _, candidate, job_path = self.staged()
        (candidate / 'panel.py').write_bytes(b'# changed staged payload\n')
        with patch.object(queue, '__file__', str(candidate / 'upgrade_queue.py')), \
                patch.object(queue.upgrade_dashboard, 'main') as upgrade:
            with self.assertRaisesRegex(ValueError, 'checksum'):
                queue.run_job(job_path)
            upgrade.assert_not_called()
        self.assertEqual(self.status()['state'], 'failed')

    def test_run_pins_manifest_bytes_in_addition_to_payload_checksums(self):
        queue.submit(self.source)
        _, candidate, job_path = self.staged()
        manifest_path = candidate / 'release.json'
        value = json.loads(manifest_path.read_text())
        value['date'] = '2026-12-01'
        manifest_path.write_text(json.dumps(value))
        self.assertEqual(package_archive.payload(candidate)[0]['version'], '0.8.10')
        with patch.object(queue, '__file__', str(candidate / 'upgrade_queue.py')), \
                patch.object(queue.upgrade_dashboard, 'main') as upgrade:
            with self.assertRaisesRegex(ValueError, 'manifest changed'):
                queue.run_job(job_path)
            upgrade.assert_not_called()
        self.assertEqual(self.status()['state'], 'failed')


if __name__ == '__main__':
    unittest.main()
