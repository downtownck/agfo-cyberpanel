"""Publication contracts; no test contacts GitHub or changes a real release."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch


SPEC = importlib.util.spec_from_file_location('dm_release_publisher',
                                             Path(__file__).with_name('publish-domain-manager.py'))
publisher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publisher)


class PublicationTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.archive = self.root / ('agfo-domain-manager-' + publisher.VERSION + '.zip')
        self.payload = b'verified complete package bytes'
        self.archive.write_bytes(self.payload)
        self.digest = hashlib.sha256(self.payload).hexdigest()
        self.sha = 'a' * 40
        self.tag = 'v2026.11.30'
        self.manifest = {'version': publisher.VERSION, 'date': '2026-11-30'}
        self.remote_releases = []
        self.remote_payloads = {}
        self.uploaded = self.payload
        self.upload_size = len(self.payload)
        self.commands = []
        self.created = False
        self.published = False
        self.tags = []
        self.public_metadata = None
        self.environment = patch.dict(os.environ, {
            'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': publisher.REPOSITORY,
            'GITHUB_REF': 'refs/heads/' + publisher.BRANCH, 'GITHUB_SHA': self.sha,
            'GITHUB_STEP_SUMMARY': str(self.root / 'summary.md'),
        }, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.verify = patch.object(publisher, 'verify', return_value=(self.archive, self.digest, self.manifest))
        self.verify_mock = self.verify.start()
        self.addCleanup(self.verify.stop)
        self.gh = patch.object(publisher, 'gh', side_effect=self.command)
        self.gh_mock = self.gh.start()
        self.addCleanup(self.gh.stop)

    def release(self, tag=None, draft=False, target=None, title=None, extra_assets=None):
        tag = tag or self.tag
        url = 'https://github.com/' + publisher.REPOSITORY + '/releases/tag/' + tag
        asset = {'name': self.archive.name, 'size': len(self.payload),
                 'browser_download_url': 'https://github.com/' + publisher.REPOSITORY + '/releases/download/' + tag + '/' + self.archive.name}
        return {'tag_name': tag, 'name': title or publisher.TITLE, 'draft': draft,
                'target_commitish': target or self.sha, 'html_url': url,
                'assets': [asset] + list(extra_assets or [])}

    def command(self, *args):
        self.commands.append(args)
        if args[0] == 'api':
            endpoint = args[1]
            if '/releases?' in endpoint:
                return json.dumps(self.remote_releases)
            if '/releases/tags/' in endpoint:
                return json.dumps(self.public_metadata or self.release(tag=endpoint.rsplit('/', 1)[-1]))
            if '/git/matching-refs/tags/' in endpoint:
                return json.dumps([{'ref': 'refs/tags/' + tag} for tag in self.tags])
            if '/statuses/' in endpoint:
                self.assertTrue(endpoint.endswith('/' + self.sha))
                return '{}'
            self.fail('Unexpected GitHub endpoint: ' + endpoint)
        if args[:2] == ('release', 'create'):
            self.created = True
            self.assertIn('--draft', args)
            self.assertNotIn('--clobber', args)
            self.created_tag = args[2]
            return 'https://github.com/' + publisher.REPOSITORY + '/releases/tag/' + args[2]
        if args[:2] == ('release', 'view'):
            return json.dumps({'assets': [{'name': self.archive.name, 'size': self.upload_size}],
                               'url': 'https://github.com/' + publisher.REPOSITORY + '/releases/tag/untagged-fixture'})
        if args[:2] == ('release', 'download'):
            destination = Path(args[args.index('--dir') + 1])
            destination.mkdir(parents=True, exist_ok=True)
            value = self.remote_payloads.get(args[2], self.uploaded)
            (destination / self.archive.name).write_bytes(value)
            return ''
        if args[:2] == ('release', 'edit'):
            self.assertIn('--draft=false', args)
            self.published = True
            return ''
        self.fail('Unexpected GitHub command: ' + str(args))

    def test_wrong_branch_repository_or_non_actions_refuses_before_any_github_call(self):
        for key, value in (('GITHUB_REF', 'refs/heads/main'), ('GITHUB_REPOSITORY', 'other/repository'),
                           ('GITHUB_ACTIONS', 'false')):
            with self.subTest(field=key), patch.dict(os.environ, {key: value}):
                with self.assertRaises(RuntimeError):
                    publisher.publish()
        self.verify_mock.assert_not_called()
        self.gh_mock.assert_not_called()

    def test_invalid_commit_refuses_before_release_creation(self):
        for value in ('main', '', 'a' * 39, 'A' * 40):
            with self.subTest(commit=value), patch.dict(os.environ, {'GITHUB_SHA': value}):
                with self.assertRaises(RuntimeError):
                    publisher.publish()
        self.assertFalse(self.created)
        self.assertFalse(self.published)
        self.gh_mock.assert_not_called()

    def test_changed_existing_version_archive_is_never_replaced_or_published(self):
        self.remote_releases = [self.release(draft=True)]
        self.remote_payloads[self.tag] = b'different old archive bytes'
        with self.assertRaisesRegex(RuntimeError, 'baytları farklı'):
            publisher.publish()
        self.assertFalse(self.created)
        self.assertFalse(self.published)
        self.assertFalse(any('--clobber' in args for args in self.commands))

    def test_every_existing_archive_checked_before_reusing_first_match(self):
        first = self.release(tag='v2026.11.30')
        later = self.release(tag='v2026.11.30.2')
        self.remote_releases = [first, later]
        self.remote_payloads[first['tag_name']] = self.payload
        self.remote_payloads[later['tag_name']] = b'conflicting same-version archive'
        with self.assertRaisesRegex(RuntimeError, 'baytları farklı'):
            publisher.publish()
        self.assertFalse(self.created)
        self.assertFalse(self.published)
        self.assertEqual(sum(args[:2] == ('release', 'download') for args in self.commands), 2)

    def test_correct_published_archive_is_reused_without_release_mutation(self):
        self.remote_releases = [self.release()]
        publisher.publish()
        self.assertFalse(self.created)
        self.assertFalse(self.published)
        self.assertFalse(any(args[:2] in (('release', 'edit'), ('release', 'create')) for args in self.commands))
        self.assertIn(self.remote_releases[0]['assets'][0]['browser_download_url'], (self.root / 'summary.md').read_text())

    def test_draft_from_another_commit_title_or_extra_assets_is_not_published(self):
        candidates = [self.release(draft=True, target='b' * 40),
                      self.release(draft=True, title='Another product'),
                      self.release(draft=True, extra_assets=[{'name': 'other-product.zip', 'size': 1}])]
        for release in candidates:
            with self.subTest(release=release['name'], target=release['target_commitish']):
                self.remote_releases = [release]
                with self.assertRaises(RuntimeError):
                    publisher.publish()
                self.assertFalse(self.created)
                self.assertFalse(self.published)

    def test_owned_draft_download_is_verified_before_publication(self):
        self.remote_releases = [self.release(draft=True)]
        self.remote_releases[0]['html_url'] = 'https://github.com/' + publisher.REPOSITORY + '/releases/tag/untagged-fixture'
        publisher.publish()
        download = next(index for index, args in enumerate(self.commands) if args[:2] == ('release', 'download'))
        edit = next(index for index, args in enumerate(self.commands) if args[:2] == ('release', 'edit'))
        self.assertLess(download, edit)
        self.assertFalse(self.created)
        self.assertTrue(self.published)
        refresh = next(index for index, args in enumerate(self.commands)
                       if args[0] == 'api' and '/releases/tags/' in args[1])
        self.assertLess(edit, refresh)
        status = next(args for args in self.commands if args[0] == 'api' and '/statuses/' in args[1])
        self.assertIn('target_url=' + self.release()['html_url'], status)

    def test_new_release_targets_exact_branch_commit_and_upload_proof_precedes_publish(self):
        publisher.publish()
        create = next(args for args in self.commands if args[:2] == ('release', 'create'))
        self.assertEqual(create[create.index('--target') + 1], self.sha)
        self.assertEqual(create[3], str(self.archive))
        self.assertIn('--draft', create)
        phases = [args[1] for args in self.commands if args[0] == 'release']
        self.assertEqual(phases, ['create', 'view', 'download', 'edit'])
        self.assertTrue(self.published)
        self.assertFalse(any('push' in args or 'main' in args or '--clobber' in args for args in self.commands))
        status = next(args for args in self.commands if args[0] == 'api' and '/statuses/' in args[1])
        self.assertIn('state=success', status)

    def test_temporary_draft_url_never_becomes_published_status_or_delivery_url(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            publisher.publish()
        result = json.loads(output.getvalue())
        public = self.release()
        self.assertEqual(result['release_url'], public['html_url'])
        self.assertEqual(result['download_url'], public['assets'][0]['browser_download_url'])
        self.assertNotIn('untagged-', output.getvalue())
        status_index = next(index for index, args in enumerate(self.commands)
                            if args[0] == 'api' and '/statuses/' in args[1])
        refresh_index = next(index for index, args in enumerate(self.commands)
                             if args[0] == 'api' and '/releases/tags/' in args[1])
        edit_index = next(index for index, args in enumerate(self.commands) if args[:2] == ('release', 'edit'))
        self.assertLess(edit_index, refresh_index)
        self.assertLess(refresh_index, status_index)
        self.assertIn('target_url=' + public['html_url'], self.commands[status_index])

    def test_post_publication_metadata_must_be_public_tagged_and_have_expected_asset(self):
        wrong_tag = self.release(tag=self.tag + '.unexpected')
        wrong_asset = self.release()
        wrong_asset['assets'][0]['name'] = 'other.zip'
        temporary_url = self.release()
        temporary_url['html_url'] = 'https://github.com/' + publisher.REPOSITORY + '/releases/tag/untagged-fixture'
        for metadata in (self.release(draft=True), wrong_tag, wrong_asset, temporary_url):
            with self.subTest(metadata=metadata):
                self.public_metadata = metadata
                self.commands = []
                with self.assertRaises(RuntimeError):
                    publisher.publish()
                self.assertFalse(any(args[0] == 'api' and '/statuses/' in args[1] for args in self.commands))

    def test_upload_wrong_size_leaves_draft_unpublished(self):
        self.upload_size += 1
        with self.assertRaisesRegex(RuntimeError, 'taslak'):
            publisher.publish()
        self.assertTrue(self.created)
        self.assertFalse(self.published)
        self.assertFalse(any('/statuses/' in args[1] for args in self.commands if args[0] == 'api'))

    def test_upload_wrong_hash_with_same_size_leaves_draft_unpublished(self):
        self.uploaded = b'x' * len(self.payload)
        with self.assertRaisesRegex(RuntimeError, 'SHA-256'):
            publisher.publish()
        self.assertTrue(self.created)
        self.assertFalse(self.published)

    def test_existing_date_tag_is_not_moved(self):
        self.tags = [self.tag, self.tag + '.2']
        publisher.publish()
        self.assertEqual(self.created_tag, self.tag + '.3')
        self.assertFalse(any('delete' in args or '--force' in args for args in self.commands))


class LocalPackageVerificationTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        source = self.root / 'agfo-domain-manager'
        source.mkdir()
        (source / 'install.sh').write_text('APP_VERSION=' + publisher.VERSION + '\n')
        folder = self.root / 'packages' / 'agfo-domain-manager'
        folder.mkdir(parents=True)
        self.archive = folder / ('agfo-domain-manager-' + publisher.VERSION + '.zip')
        self.payload = b'reproducible source package'
        self.archive.write_bytes(self.payload)
        metadata = {'file': 'agfo-domain-manager/' + self.archive.name,
                    'sha256': hashlib.sha256(self.payload).hexdigest(), 'size': len(self.payload)}
        (self.root / 'packages' / 'index.json').write_text(json.dumps({'tools': {
            'agfo-domain-manager': {'versions': {publisher.VERSION: metadata}}}}))
        self.package = types.SimpleNamespace(
            payload=Mock(return_value=({'version': publisher.VERSION, 'date': '2026-11-30'}, [])),
            build=Mock(side_effect=lambda source, target: target.write_bytes(self.payload)))
        for patcher in (patch.object(publisher, 'ROOT', self.root),
                        patch.dict(sys.modules, {'package_archive': self.package}),
                        patch.object(sys, 'path', list(sys.path))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_exact_index_size_hash_and_reproducible_archive_pass(self):
        archive, digest, manifest = publisher.verify()
        self.assertEqual(archive, self.archive)
        self.assertEqual(digest, hashlib.sha256(self.payload).hexdigest())
        self.package.build.assert_called_once()

    def test_changed_archive_refuses_before_rebuilding_or_remote_calls(self):
        self.archive.write_bytes(b'changed archive')
        with patch.object(publisher, 'gh') as remote, self.assertRaisesRegex(RuntimeError, 'indeksi'):
            publisher.verify()
        self.package.build.assert_not_called()
        remote.assert_not_called()

    def test_source_that_cannot_reproduce_frozen_archive_is_rejected(self):
        self.package.build.side_effect = lambda source, target: target.write_bytes(b'changed source output')
        with self.assertRaisesRegex(RuntimeError, 'teslim ZIP'):
            publisher.verify()

    def test_mismatched_source_or_installer_version_is_rejected(self):
        self.package.payload.return_value = ({'version': '0.5.4', 'date': '2026-11-30'}, [])
        with self.assertRaisesRegex(RuntimeError, 'sürümü'):
            publisher.verify()
        self.package.payload.return_value = ({'version': publisher.VERSION, 'date': '2026-11-30'}, [])
        (self.root / 'agfo-domain-manager' / 'install.sh').write_text('APP_VERSION=0.5.4\n')
        with self.assertRaisesRegex(RuntimeError, 'Kurucu'):
            publisher.verify()

    def test_gh_wrapper_never_uses_shell_and_propagates_failed_commands(self):
        with patch.object(publisher.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'ok\n', '')) as command:
            self.assertEqual(publisher.gh('release', 'view', 'fixture'), 'ok')
            self.assertEqual(command.call_args.args[0], ['gh', 'release', 'view', 'fixture'])
            self.assertIs(command.call_args.kwargs['shell'], False)
        with patch.object(publisher.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'private diagnostic')):
            with self.assertRaises(RuntimeError) as error:
                publisher.gh('release', 'view', 'fixture')
            self.assertNotIn('private diagnostic', str(error.exception))


if __name__ == '__main__':
    unittest.main()
