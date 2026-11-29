import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

import menu_reload as menu


class MenuReload(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name)
        self.state=root/'state';self.state.mkdir(mode=0o700)
        self.revision=self.state/'revision-test-050';self.revision.mkdir(mode=0o700)
        self.template=root/'templates/index.html';self.template.parent.mkdir()
        self.tag=root/'tags/agfo_dm_menu.py';self.tag.parent.mkdir()
        self.template.write_bytes(b'candidate template');self.template.chmod(0o644)
        self.tag.write_bytes(b'candidate tag');self.tag.chmod(0o644)
        self.before=self.revision/'menu-before.html';self.before.write_bytes(b'original template');self.before.chmod(0o640)
        self.receipt=self.revision/'menu-reload.json'
        self.data={'template':str(self.template),'template_before':str(self.before),
                   'template_after_sha256':menu.digest(self.template.read_bytes()),
                   'tag':str(self.tag),'tag_before':None,
                   'tag_after_sha256':menu.digest(self.tag.read_bytes()),'status':'pending'}
        self.write_receipt()
        for name,value in (('STATE',self.state),('TEMPLATE',self.template),('TAG',self.tag),('ROOT_UID',os.getuid())):
            p=patch.object(menu,name,value);p.start();self.addCleanup(p.stop)
        p=patch.object(menu.os,'geteuid',return_value=0);p.start();self.addCleanup(p.stop)

    def write_receipt(self):
        self.receipt.write_text(json.dumps(self.data));self.receipt.chmod(0o600)

    def result_file(self):
        return json.loads((self.state/'menu-status.json').read_text())

    def test_verified_restart_and_active_preserve_candidate(self):
        run=Mock(return_value=True)
        result=menu.process_receipt(self.receipt,run)
        self.assertTrue(result['ok']);self.assertEqual(result['status'],'verified')
        self.assertEqual(run.call_args_list[0].args,('systemctl','restart','lscpd'))
        self.assertEqual(run.call_args_list[1].args,('systemctl','is-active','--quiet','lscpd'))
        self.assertEqual(self.template.read_bytes(),b'candidate template')
        self.assertEqual(self.tag.read_bytes(),b'candidate tag')
        self.assertEqual(self.result_file(),result)
        self.assertEqual(stat.S_IMODE((self.state/'menu-status.json').stat().st_mode),0o600)
        self.assertEqual(json.loads(self.receipt.read_text())['status'],'verified')

    def test_failed_restart_restores_template_and_removes_only_new_tag(self):
        run=Mock(side_effect=[False,True,True])
        result=menu.process_receipt(self.receipt,run)
        self.assertFalse(result['ok']);self.assertEqual(result['status'],'rolled-back')
        self.assertEqual(self.template.read_bytes(),b'original template');self.assertFalse(self.tag.exists())
        self.assertEqual(stat.S_IMODE(self.template.stat().st_mode),0o640)
        self.assertEqual(self.template.stat().st_uid,self.before.stat().st_uid)
        self.assertEqual(self.template.stat().st_gid,self.before.stat().st_gid)
        self.assertTrue(result['previous_service_active'])

    def test_inactive_service_restores_existing_tag_with_metadata(self):
        old_tag=self.revision/'tag-before.py';old_tag.write_bytes(b'old tag');old_tag.chmod(0o600)
        self.data['tag_before']=str(old_tag);self.write_receipt()
        result=menu.process_receipt(self.receipt,Mock(side_effect=[True,False,True,True]))
        self.assertEqual(result['status'],'rolled-back')
        self.assertEqual(self.tag.read_bytes(),b'old tag');self.assertEqual(stat.S_IMODE(self.tag.stat().st_mode),0o600)

    def test_conflict_before_reload_never_restarts_or_changes_files(self):
        self.template.write_bytes(b'concurrent admin template')
        run=Mock()
        result=menu.process_receipt(self.receipt,run)
        run.assert_not_called();self.assertEqual(result['status'],'conflict')
        self.assertEqual(self.template.read_bytes(),b'concurrent admin template')
        self.assertEqual(self.tag.read_bytes(),b'candidate tag')

    def test_conflict_during_failed_restart_preserves_both_files(self):
        def run(*args):
            self.tag.write_bytes(b'concurrent admin tag')
            return False
        result=menu.process_receipt(self.receipt,run)
        self.assertEqual(result['status'],'conflict');self.assertEqual(result['rollback'],'skipped')
        self.assertEqual(self.tag.read_bytes(),b'concurrent admin tag')
        self.assertEqual(self.template.read_bytes(),b'candidate template')

    def test_timeout_rolls_back_without_publishing_exception_text(self):
        run=Mock(side_effect=[subprocess.TimeoutExpired('secret-bearing-command',40),True,True])
        result=menu.process_receipt(self.receipt,run)
        self.assertEqual(result['status'],'rolled-back')
        self.assertNotIn('secret-bearing',json.dumps(result))

    def test_second_restart_failure_is_not_reported_as_verified(self):
        result=menu.process_receipt(self.receipt,Mock(side_effect=[False,False]))
        self.assertEqual(result['status'],'failed');self.assertFalse(result['ok'])
        self.assertEqual(result['rollback'],'restored');self.assertFalse(result['previous_service_active'])

    def test_handled_receipt_does_not_repeat_restart(self):
        menu.process_receipt(self.receipt,Mock(return_value=True))
        run=Mock();result=menu.process_receipt(self.receipt,run)
        run.assert_not_called();self.assertTrue(result['already_handled'])

    def test_wrong_target_and_outside_backup_are_rejected(self):
        for field,value in (('template',str(self.tag)),('tag',str(self.template)),
                            ('template_before',str(self.state/'outside.html')),
                            ('template_after_sha256','not-a-digest')):
            original=self.data[field];self.data[field]=value;self.write_receipt()
            run=Mock()
            with self.subTest(field=field),self.assertRaises(menu.GuardError):menu.process_receipt(self.receipt,run)
            run.assert_not_called();self.data[field]=original

    def test_symlink_or_public_receipt_and_backup_rejected(self):
        self.receipt.chmod(0o644)
        with self.assertRaises(menu.GuardError):menu.process_receipt(self.receipt,Mock())
        self.receipt.chmod(0o600)
        other=self.revision/'other.html';other.write_bytes(b'old template')
        self.before.unlink();self.before.symlink_to(other)
        with self.assertRaises(menu.GuardError):menu.process_receipt(self.receipt,Mock())

    def test_wrong_owner_and_nonroot_execution_rejected(self):
        with patch.object(menu,'ROOT_UID',os.getuid()+1),self.assertRaises(menu.GuardError):
            menu.process_receipt(self.receipt,Mock())
        with patch.object(menu.os,'geteuid',return_value=1000),self.assertRaises(menu.GuardError):
            menu.process_receipt(self.receipt,Mock())

    def test_symlink_candidate_does_not_overwrite_link_target(self):
        untouched=self.tag.parent/'untouched.py';untouched.write_bytes(b'private unrelated file')
        self.tag.unlink();self.tag.symlink_to(untouched)
        run=Mock();result=menu.process_receipt(self.receipt,run)
        self.assertEqual(result['status'],'conflict');run.assert_not_called()
        self.assertEqual(untouched.read_bytes(),b'private unrelated file')

    def removal_receipt(self):
        before=self.revision/'tag-before.py';before.write_bytes(self.tag.read_bytes());before.chmod(0o640)
        self.tag.unlink()
        self.data.update(operation='remove',tag_before=str(before),tag_after_sha256=None)
        self.write_receipt()

    def test_removal_verifies_tag_absence_and_rolls_back_failed_reload(self):
        self.removal_receipt()
        result=menu.process_receipt(self.receipt,Mock(side_effect=[False,True,True]))
        self.assertEqual(result['status'],'rolled-back')
        self.assertEqual(self.template.read_bytes(),b'original template')
        self.assertEqual(self.tag.read_bytes(),b'candidate tag')
        self.assertEqual(stat.S_IMODE(self.tag.stat().st_mode),0o640)

    def test_successful_removal_keeps_tag_absent(self):
        self.removal_receipt()
        result=menu.process_receipt(self.receipt,Mock(return_value=True))
        self.assertTrue(result['ok']);self.assertFalse(self.tag.exists())

    def test_removal_rollback_never_overwrites_new_concurrent_tag(self):
        self.removal_receipt()
        def run(*args):
            self.tag.write_bytes(b'concurrent new tag')
            return False
        result=menu.process_receipt(self.receipt,run)
        self.assertEqual(result['status'],'conflict')
        self.assertEqual(self.tag.read_bytes(),b'concurrent new tag')
        self.assertEqual(self.template.read_bytes(),b'candidate template')

    def test_successful_removal_cleans_only_owned_package(self):
        self.removal_receipt()
        init=self.tag.parent/'__init__.py';init.write_bytes(b'')
        cache=self.tag.parent/'__pycache__';cache.mkdir()
        (cache/'agfo_dm_menu.cpython-38.pyc').write_bytes(b'own cache')
        (cache/'__init__.cpython-38.pyc').write_bytes(b'own init cache')
        self.data.update(cleanup_package=True,cleanup_init_sha256=menu.digest(b''));self.write_receipt()
        result=menu.process_receipt(self.receipt,Mock(return_value=True))
        self.assertEqual(result['cleanup'],'removed-owned-package');self.assertFalse(self.tag.parent.exists())

    def test_removal_cleanup_preserves_package_with_other_tags(self):
        self.removal_receipt()
        init=self.tag.parent/'__init__.py';init.write_bytes(b'')
        other=self.tag.parent/'other_tool.py';other.write_bytes(b'other tool')
        self.data.update(cleanup_package=True,cleanup_init_sha256=menu.digest(b''));self.write_receipt()
        result=menu.process_receipt(self.receipt,Mock(return_value=True))
        self.assertEqual(result['cleanup'],'retained-other-tags')
        self.assertTrue(init.exists());self.assertEqual(other.read_bytes(),b'other tool')

    def mirror_receipt(self):
        self.removal_receipt()
        mirror=Path(self.temp.name)/'domain-manager-menu/access.json'
        mirror.parent.mkdir();mirror.parent.chmod(0o711)
        mirror.write_bytes(b'{"test":"recorded credential projection"}');mirror.chmod(0o600)
        p=patch.object(menu,'MIRROR',mirror);p.start();self.addCleanup(p.stop)
        self.data.update(cleanup_mirror_sha256=menu.digest(mirror.read_bytes()),cleanup_mirror_uid=os.getuid())
        self.write_receipt()
        return mirror

    def test_successful_removal_cleans_only_recorded_private_mirror(self):
        mirror=self.mirror_receipt()
        result=menu.process_receipt(self.receipt,Mock(return_value=True))
        self.assertEqual(result['mirror_cleanup'],'removed-owned-mirror')
        self.assertFalse(mirror.exists());self.assertFalse(mirror.parent.exists())

    def test_mirror_is_kept_when_reload_rolls_back(self):
        mirror=self.mirror_receipt();before=mirror.read_bytes()
        result=menu.process_receipt(self.receipt,Mock(side_effect=[False,True,True]))
        self.assertEqual(result['status'],'rolled-back');self.assertEqual(mirror.read_bytes(),before)

    def test_mirror_cleanup_preserves_concurrent_content(self):
        mirror=self.mirror_receipt();mirror.write_bytes(b'concurrent new projection')
        result=menu.process_receipt(self.receipt,Mock(return_value=True))
        self.assertEqual(result['mirror_cleanup'],'retained-changed-mirror')
        self.assertEqual(mirror.read_bytes(),b'concurrent new projection')

    def test_mirror_owner_mode_or_parent_conflict_is_preserved(self):
        mirror=self.mirror_receipt();before=mirror.read_bytes()
        for conflict in ('owner','mode','parent'):
            self.data['cleanup_mirror_uid']=os.getuid();mirror.chmod(0o600);mirror.parent.chmod(0o711)
            if conflict=='owner':self.data['cleanup_mirror_uid']=os.getuid()+1
            if conflict=='mode':mirror.chmod(0o604)
            if conflict=='parent':mirror.parent.chmod(0o700)
            self.write_receipt()
            with self.subTest(conflict=conflict):
                result=menu.process_receipt(self.receipt,Mock(return_value=True))
                self.assertEqual(result['mirror_cleanup'],'retained-mirror-validation-conflict')
                self.assertEqual(mirror.read_bytes(),before)


if __name__=='__main__':
    unittest.main()
