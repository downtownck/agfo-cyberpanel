"""Publication boundary: only a reviewed main commit under a date tag may ship."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('dm_release_gate', Path(__file__).with_name('publish-domain-manager.py'))
publisher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publisher)


class ReleaseGateTests(unittest.TestCase):
    def setUp(self):
        self.sha = 'a' * 40
        changes = {'GITHUB_REF': 'refs/tags/v2026.11.30',
                   'GITHUB_SHA': self.sha, 'GITHUB_REPOSITORY': 'downtownck/agfo-cyberpanel'}
        env = patch.dict(os.environ, changes, clear=True)
        env.start(); self.addCleanup(env.stop)

    def test_reviewed_main_commit_and_exact_date_tag_allowed(self):
        with patch.object(publisher, 'git', side_effect=[self.sha, self.sha, '']) as git:
            self.assertEqual(publisher.release_gate(), 'v2026.11.30')
        self.assertEqual(git.call_args.args, ('merge-base', '--is-ancestor', self.sha, 'refs/remotes/origin/main'))

    def test_second_date_tag_allowed(self):
        for suffix in ('.2', '.10', '.123'):
            with self.subTest(suffix=suffix), patch.dict(os.environ, GITHUB_REF='refs/tags/v2026.11.30' + suffix), \
                 patch.object(publisher, 'git', side_effect=[self.sha, self.sha, '']):
                self.assertTrue(publisher.release_gate().endswith(suffix))

    def test_feature_branch_and_non_date_or_invalid_tags_cannot_publish(self):
        for reference in ('refs/heads/main', 'refs/heads/fix/dm-0.6.1', 'refs/tags/v0.6.1',
                          'refs/tags/v2026.11.31', 'refs/tags/v2026.11.30.1', 'refs/tags/v2026.11.30-rc'):
            with self.subTest(reference=reference), patch.dict(os.environ, GITHUB_REF=reference), \
                 patch.object(publisher, 'git') as git, self.assertRaises((RuntimeError, ValueError)):
                publisher.release_gate()
            git.assert_not_called()

    def test_unmerged_source_commit_is_blocked(self):
        with patch.object(publisher, 'git', side_effect=[self.sha, self.sha, RuntimeError('not merged')]), \
             self.assertRaises(RuntimeError):
            publisher.release_gate()

    def test_checkout_or_tag_mismatch_is_blocked(self):
        for values in (['b' * 40], [self.sha, 'b' * 40]):
            with self.subTest(values=values), patch.object(publisher, 'git', side_effect=values), \
                 self.assertRaisesRegex(RuntimeError, 'eşleşmiyor'):
                publisher.release_gate()

    def test_wrong_repository_or_missing_commit_is_blocked(self):
        for change in ({'GITHUB_REPOSITORY': 'other/repo'}, {'GITHUB_SHA': ''}):
            with patch.dict(os.environ, change), patch.object(publisher, 'git') as git, self.assertRaises(RuntimeError):
                publisher.release_gate()
            git.assert_not_called()

    def test_old_publish_entry_cannot_perform_writes(self):
        with patch.object(publisher.subprocess, 'run') as run, self.assertRaisesRegex(RuntimeError, 'kaldırıldı'):
            publisher.main(['publish'])
        run.assert_not_called()

    def test_feature_workflow_is_validation_only_and_release_has_gate(self):
        root = Path(__file__).resolve().parent.parent
        feature = (root / '.github/workflows/domain-manager-release.yml').read_text()
        release = (root / '.github/workflows/release.yml').read_text()
        self.assertIn('contents: read', feature)
        for forbidden in ('contents: write', 'GH_TOKEN:', 'action-gh-release', '.py publish', '.py pending'):
            self.assertNotIn(forbidden, feature)
        self.assertIn('release-gate', release)
        self.assertLess(release.index('release-gate'), release.index('Paketleri üret'))
        self.assertIn('fetch-depth: 0', release)


if __name__ == '__main__':
    unittest.main()
