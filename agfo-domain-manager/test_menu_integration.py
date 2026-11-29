import json
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import menu_integration as menu
from token_auth import ensure_auth


def config():
    return ensure_auth({'public_url': 'https://panel.example.test:8825/', 'port': 8825})


class MenuStructureTest(unittest.TestCase):
    def test_existing_div_and_anchor_are_preserved_without_token_leak(self):
        before = '<nav><a href="/other/">Other</a>'
        after = '<a href="/next/">Next</a></nav>'
        own = '<div class="nav-entry"><a class="menu-item" href="https://panel.example.test:8825/"><i class="fa fa-globe"></i> AGFO Domain Manager</a></div>'
        source = before + menu.START + '\n' + own + '\n' + menu.END + after
        cfg = config()
        result = menu.prepare_menu(source, cfg)
        self.assertTrue(result.startswith(before))
        self.assertTrue(result.endswith(after))
        self.assertIn('<div class="nav-entry">', result)
        self.assertIn('<i class="fa fa-globe">', result)
        self.assertNotIn(cfg['auth']['login_token'], result)
        self.assertIn(menu.URL_VARIABLE, result)
        self.assertEqual(menu.prepare_menu(result, cfg), result)

    def test_adopts_only_unique_existing_unmarked_anchor(self):
        left = '<div><a href="/else/">Else</a><div>'
        own = '<a class="entry" href="https://panel.example.test:8825/">AGFO Domain Manager</a>'
        right = '</div></div>'
        result = menu.prepare_menu(left + own + right)
        self.assertTrue(result.startswith(left))
        self.assertTrue(result.endswith(right))
        self.assertEqual(result.count(menu.START), 1)
        with self.assertRaises(ValueError):
            menu.prepare_menu(left + own + own + right)

    def test_actual_li_seed_and_direct_nav_seed(self):
        for source in ('<ul><li class="entry" id="runner"><a href="/package-runner/"><i></i> Package Runner</a></li><li>other</li></ul>',
                       '<nav><a class="menu-item" href="/package-runner/"><div><i></i></div><span>Package Runner</span></a><div>other</div></nav>'):
            result = menu.prepare_menu(source)
            self.assertEqual(menu.strip_menu(result), source)
            self.assertEqual(menu.prepare_menu(result), result)
            self.assertEqual(result.count('id="runner"'), source.count('id="runner"'))

    def test_ambiguous_unsafe_and_missing_structures_fail(self):
        cases = [
            '<a href="/package-runner/">Package Runner</a>',
            '<nav><a href="/package-runner/">Package Runner</a><a href="/package-runner/">Package Runner</a></nav>',
            menu.START + '<a href="/">one</a><a href="/">two</a>' + menu.END,
            menu.START + '<a onclick="bad()" href="/">AGFO Domain Manager</a>' + menu.END,
            menu.START + 'broken',
            menu.END + menu.START,
            '<nav><a href="/unrelated/">Else</a></nav>',
            '<ul><li><a href="/package-runner/">Package Runner</a><ul><li>Child</li></ul></li></ul>',
        ]
        for source in cases:
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    menu.prepare_menu(source)

    def test_worker_identity_accepts_exact_upstream_paths_and_effective_uid(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            for pid, exe, uid in (
                ('10', '/usr/local/CyberCP/bin/lswsgi', 1001),
                ('11', '/usr/local/lscp/fcgi-bin/lswsgi (deleted)', 0),
                ('12', '/usr/bin/python3', 0),
                ('13', '/usr/local/lscp/elsewhere/lswsgi-fake', 0),
                ('14', '/usr/local/CyberCP/bin/lswsgi', 2000),
                ('15', '/usr/local/CyberCP/bin/lswsgi', 3000),
            ):
                process = proc / pid; process.mkdir()
                (process / 'exe').symlink_to(exe)
                # Effective identity (second UID field), not real/saved UID.
                (process / 'status').write_text('Uid:\t0\t%d\t0\t0\nPPid:\t%d\n' % (uid, 1 if pid == '14' else 800))
                (process / 'cmdline').write_bytes(b'lswsgi\0-m\0/usr/local/CyberCP/CyberCP/wsgi.py\0' if pid != '15' else b'lswsgi\0unrelated-app\0')
            self.assertEqual(menu.worker_uids(proc, main_pid=800), {1001, 0})
            for pid in ('10', '11'):
                (proc / pid / 'exe').unlink()
            with self.assertRaises(ValueError):
                menu.worker_uids(proc, main_pid=800)

    def test_access_checks_do_not_widen_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'panel-config.json'
            path.write_text('{}')
            path.chmod(0o600)
            # Local test process is unprivileged; supply only root ownership
            # while retaining real mode bits and normal authorization checks.
            private_stat = types.SimpleNamespace(st_uid=0, st_mode=path.stat().st_mode)
            with patch.object(Path, 'lstat', return_value=private_stat), patch.object(menu, 'worker_uids', return_value={0}):
                self.assertEqual(menu.verify_worker_access(path), {'uids': [0], 'mirror_uid': None})
                self.assertEqual(menu.verify_worker_access(path, {0, 1000}), {'uids': [0, 1000], 'mirror_uid': 1000})
                with self.assertRaises(ValueError):
                    menu.verify_worker_access(path, {1000, 1001})
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                menu.verify_worker_access(path, {0})
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)

    def test_transaction_plan_new_package_and_stale_compare(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            app = base / 'baseTemplate'
            app.mkdir()
            template = app / 'index.html'
            template.write_text('<nav><a href="/package-runner/">Package Runner</a></nav>')
            root = base / 'state' / 'domain-manager'
            root.mkdir(parents=True)
            cfg_path = root / 'panel-config.json'
            cfg = config()
            cfg_path.write_text(json.dumps(cfg))
            cfg_path.chmod(0o600)
            tag = app / 'templatetags' / 'agfo_dm_menu.py'
            registry = base / 'state' / 'menu.d' / 'agfo-domain-manager.json'
            proof = {'compiled': True, 'admin_visible': True, 'nonadmin_hidden': True}
            with patch.object(menu, 'validate_live', return_value=proof), \
                    patch.object(menu, 'verify_worker_access', return_value={'uids': [0], 'mirror_uid': None}), \
                    patch.object(menu, 'MIRROR_PATH', base / 'domain-manager-menu' / 'access.json'):
                plan = menu.prepare_live(template, cfg_path, cfg, tag, registry)
            self.assertIn(str(tag.parent), plan['created_directories'])
            self.assertIn(str(tag.parent / '__init__.py'), plan['files'])
            self.assertFalse(tag.exists())
            self.assertNotIn(cfg['auth']['login_token'], repr(plan))
            original = template.read_text()
            template.write_text(original + '<!-- concurrent change -->')
            with self.assertRaises(ValueError):
                menu.apply_plan(plan)
            self.assertFalse(tag.exists())
            template.write_text(original)
            with patch.object(menu.os, 'fchown'):
                result = menu.apply_plan(plan)
            self.assertEqual(result['proof'], proof)
            self.assertEqual(tag.read_text(), menu.TAG_SOURCE)
            self.assertNotIn(cfg['auth']['login_token'], template.read_text())
            self.assertEqual(json.loads(registry.read_text())['auth_scope'], 'cyberpanel-admin')

    def test_nonroot_plan_uses_minimal_mirror_and_exact_directory_modes(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            app = base / 'baseTemplate'; app.mkdir()
            template = app / 'index.html'
            template.write_text('<nav><a href="/package-runner/">Package Runner</a></nav>')
            root = base / 'domain-manager'; root.mkdir(mode=0o700)
            cfg_path = root / 'panel-config.json'
            cfg = config(); cfg.update(password_hash='private-hash', salt='private-salt', allow_ips=['192.0.2.0/24'])
            cfg_path.write_text(json.dumps(cfg)); cfg_path.chmod(0o600)
            original = cfg_path.read_bytes()
            tag = app / 'templatetags' / 'agfo_dm_menu.py'
            registry = base / 'menu.d' / 'agfo-domain-manager.json'
            mirror = base / 'domain-manager-menu' / 'access.json'
            with patch.object(menu, 'validate_live', return_value={}), \
                    patch.object(menu, 'verify_worker_access', return_value={'uids': [0, 1001], 'mirror_uid': 1001}), \
                    patch.object(menu, 'MIRROR_PATH', mirror):
                plan = menu.prepare_live(template, cfg_path, cfg, tag, registry)
                entry = plan['files'][str(mirror)]
                projection = json.loads(entry['text'])
                self.assertEqual(set(projection), {'public_url', 'port', 'auth'})
                self.assertEqual(set(projection['auth']), {'token_login', 'login_token'})
                self.assertNotIn('private-hash', entry['text'])
                self.assertEqual((entry['uid'], entry['mode'], entry['before_uid']), (1001, 0o600, None))
                self.assertEqual(plan['directory_modes'][str(mirror.parent)], 0o711)
                self.assertIn(str(template), plan['observed_hashes'])
                old_mask = os.umask(0o077)
                try:
                    with patch.object(menu.os, 'fchown'):
                        menu.apply_plan(plan)
                finally:
                    os.umask(old_mask)
            self.assertEqual(mirror.parent.stat().st_mode & 0o777, 0o711)
            self.assertEqual(tag.parent.stat().st_mode & 0o777, 0o755)
            self.assertEqual(mirror.stat().st_mode & 0o777, 0o600)
            self.assertEqual(cfg_path.read_bytes(), original)
            self.assertEqual(root.stat().st_mode & 0o777, 0o700)

    def test_root_workers_reclaim_stale_nonroot_mirror_without_rotating_token(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory); mirror = base / 'access.json'; mirror.touch()
            cfg = config()
            with patch.object(menu, 'MIRROR_PATH', mirror), patch.object(menu, '_mirror_state', return_value=1001), \
                    patch.object(menu, 'verify_worker_access', return_value={'uids': [0], 'mirror_uid': None}), \
                    patch.object(menu, 'atomic_text') as write:
                result = menu.sync_mirror(cfg)
            self.assertTrue(result['ok'])
            args = write.call_args.args
            self.assertEqual(args[2:], (0o600, 0, 0))
            self.assertEqual(json.loads(args[1])['auth']['login_token'], cfg['auth']['login_token'])

    def test_root_plan_records_previous_owner_even_when_mirror_bytes_match(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory); app = base / 'baseTemplate'; app.mkdir()
            template = app / 'index.html'; template.write_text('<nav><a href="/package-runner/">Package Runner</a></nav>')
            state = base / 'domain-manager'; state.mkdir()
            cfg = config(); cfg_path = state / 'panel-config.json'
            cfg_path.write_text(json.dumps(cfg)); cfg_path.chmod(0o600)
            mirror = base / 'domain-manager-menu' / 'access.json'; mirror.parent.mkdir(mode=0o711)
            mirror.write_text(json.dumps(menu.mirror_config(cfg), indent=2) + '\n'); mirror.chmod(0o600)
            real_stat = Path.stat
            def old_worker_stat(path, *args, **kwargs):
                actual = real_stat(path, *args, **kwargs)
                if path != mirror:return actual
                fields = list(actual); fields[4] = 1001
                return os.stat_result(fields)
            with patch.object(menu, 'validate_live', return_value={}), \
                    patch.object(menu, 'verify_worker_access', return_value={'uids': [0], 'mirror_uid': None}), \
                    patch.object(menu, '_mirror_state', return_value=1001), patch.object(Path, 'stat', old_worker_stat), \
                    patch.object(menu, 'MIRROR_PATH', mirror):
                plan = menu.prepare_live(template, cfg_path, cfg, app / 'templatetags' / 'agfo_dm_menu.py', base / 'menu.d' / 'agfo-domain-manager.json')
            record = plan['files'][str(mirror)]
            self.assertEqual((record['before_uid'], record['uid'], record['mode']), (1001, 0, 0o600))
            self.assertEqual(record['before_sha256'], menu.file_hash(mirror))
            self.assertEqual(record['text'], mirror.read_text())

    def test_mirror_sync_failure_is_bounded_and_does_not_stop_panel(self):
        with tempfile.TemporaryDirectory() as directory:
            mirror = Path(directory) / 'access.json'; mirror.touch()
            with patch.object(menu, 'MIRROR_PATH', mirror), patch.object(menu, '_mirror_state', return_value=1001), \
                    patch.object(menu, 'verify_worker_access', side_effect=ValueError('sensitive config detail')):
                self.assertEqual(menu.sync_mirror(config()), {'ok': False, 'synced': False, 'reason': 'worker-or-mirror-validation-failed'})


class DynamicTagTest(unittest.TestCase):
    def load_tag(self, config_path, acl, effective_uid=0, mirror_path=None):
        library = types.SimpleNamespace(simple_tag=lambda **kw: (lambda function: function))
        template = types.SimpleNamespace(Library=lambda: library)
        django = types.ModuleType('django')
        django.template = template
        plogical = types.ModuleType('plogical')
        acl_module = types.ModuleType('plogical.acl')
        acl_module.ACLManager = types.SimpleNamespace(loadedACL=acl)
        module = types.ModuleType('test_agfo_dm_menu')
        with patch.dict('sys.modules', {'django': django, 'plogical': plogical, 'plogical.acl': acl_module}):
            exec(compile(menu.TAG_SOURCE, '<menu-tag-test>', 'exec'), module.__dict__)
        real_fstat = os.fstat
        # Test root-owned-file policy without requiring root in the dev runner.
        def root_stat(fd):
            actual = real_fstat(fd)
            return types.SimpleNamespace(st_uid=effective_uid, st_mode=actual.st_mode)
        module.os = types.SimpleNamespace(open=os.open, fdopen=os.fdopen, fstat=root_stat,
                                          O_RDONLY=os.O_RDONLY, O_NOFOLLOW=os.O_NOFOLLOW,
                                          geteuid=lambda: effective_uid, path=os.path,
                                          lstat=lambda p: types.SimpleNamespace(st_uid=0, st_mode=os.lstat(p).st_mode))
        module.CONFIG = str(config_path)
        if mirror_path is not None:module.MIRROR = str(mirror_path)
        return module

    def test_only_real_acl_admin_gets_url_even_when_ambient_admin_is_true(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg = config()
            path = Path(directory) / 'panel-config.json'
            path.write_text(json.dumps(cfg))
            path.chmod(0o600)
            tag = self.load_tag(path, lambda identity: {'admin': 1 if identity == 7 else 0})
            admin = types.SimpleNamespace(session={'userID': 7})
            user = types.SimpleNamespace(session={'userID': 8})
            self.assertIn(cfg['auth']['login_token'], tag.agfo_dm_menu_url({'request': admin}))
            self.assertEqual(tag.agfo_dm_menu_url({'request': user, 'admin': 1}), '')
            self.assertEqual(tag.agfo_dm_menu_url({'admin': 1}), '')
            self.assertEqual(tag.agfo_dm_menu_url({'request': types.SimpleNamespace(session={})}), '')
            self.assertEqual(tag.agfo_dm_menu_url({'request': types.SimpleNamespace(session={'userID': True})}), '')
            path.chmod(0o644)
            self.assertEqual(tag.agfo_dm_menu_url({'request': admin}), '')

    def test_disabled_token_is_password_fallback_for_admin_only(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg = config()
            cfg['auth']['token_login'] = False
            path = Path(directory) / 'config.json'
            path.write_text(json.dumps(cfg))
            path.chmod(0o600)
            tag = self.load_tag(path, lambda identity: {'admin': 1})
            admin = types.SimpleNamespace(session={'userID': '1'})
            self.assertEqual(tag.agfo_dm_menu_url({'request': admin}), cfg['public_url'])
            path.unlink()
            self.assertEqual(tag.agfo_dm_menu_url({'request': admin}), '')

    def test_nonroot_tag_uses_only_private_mirror_and_root_ignores_mirror(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cfg = config(); path = root / 'panel-config.json'
            path.write_text(json.dumps(cfg)); path.chmod(0o600)
            folder = root / 'domain-manager-menu'; folder.mkdir(mode=0o711)
            mirror = folder / 'access.json'
            alternate = config()
            mirror.write_text(json.dumps(menu.mirror_config(alternate))); mirror.chmod(0o600)
            admin = types.SimpleNamespace(session={'userID': 1})
            tag = self.load_tag(path, lambda identity: {'admin': 1}, effective_uid=1001, mirror_path=mirror)
            self.assertIn(alternate['auth']['login_token'], tag.agfo_dm_menu_url({'request': admin}))
            self.assertNotIn(cfg['auth']['login_token'], tag.agfo_dm_menu_url({'request': admin}))
            root_tag = self.load_tag(path, lambda identity: {'admin': 1}, mirror_path=mirror)
            self.assertIn(cfg['auth']['login_token'], root_tag.agfo_dm_menu_url({'request': admin}))
            mirror.chmod(0o644)
            self.assertEqual(tag.agfo_dm_menu_url({'request': admin}), '')
            mirror.chmod(0o600); folder.chmod(0o777)
            self.assertEqual(tag.agfo_dm_menu_url({'request': admin}), '')


class PanelMenuTransactionTest(unittest.TestCase):
    def test_queue_failure_can_restore_all_menu_files(self):
        import panel_setup
        import subprocess
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            state = base / 'state'; state.mkdir()
            template = base / 'index.html'; template.write_text('original template')
            tag = base / 'agfo_dm_menu.py'
            cfg_path = state / 'panel-config.json'; cfg_path.write_text(json.dumps(config()))
            plan = {'files': {
                str(template): {'text': 'changed template', 'mode': 0o644, 'uid': 0, 'gid': 0,
                                'before_sha256': menu.file_hash(template)},
                str(tag): {'text': menu.TAG_SOURCE, 'mode': 0o644, 'uid': 0, 'gid': 0,
                           'before_sha256': None}},
                    'created_directories': [], 'changed_paths': [str(template), str(tag)], 'proof': {}}
            with patch.object(panel_setup, 'ROOT', state), patch.object(panel_setup, 'MENU', template), \
                    patch.object(panel_setup, 'ROOT_UID', os.getuid()), patch.object(menu, 'TAG_PATH', tag), \
                    patch.object(menu, 'prepare_live', return_value=plan), patch.object(menu.os, 'fchown'), \
                    patch('builtins.print'):
                result = panel_setup.menu()
                self.assertTrue(Path(result['receipt']).parent.name.startswith('revision-'))
                self.assertEqual(json.loads(Path(result['receipt']).read_text())['status'], 'pending')
                self.assertTrue(tag.exists())
                with patch.object(panel_setup.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'systemd-run')):
                    with self.assertRaises(subprocess.CalledProcessError):
                        panel_setup.queue_menu()
                panel_setup.rollback_menu()
            self.assertEqual(template.read_text(), 'original template')
            self.assertFalse(tag.exists())
            self.assertEqual(json.loads((state / 'menu-status.json').read_text())['status'], 'rolled-back')

    def test_uninstall_defers_owned_initializer_cleanup_until_verified_reload(self):
        import panel_setup
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            state = base / 'domain-manager'; state.mkdir()
            installed = base / 'installed'; installed.mkdir()
            app = base / 'app'; app.mkdir(); (app / 'menu_reload.py').write_text('# copied helper\n')
            package = base / 'templatetags'; package.mkdir()
            tag = package / 'agfo_dm_menu.py'; tag.write_text(menu.TAG_SOURCE)
            init = package / '__init__.py'
            init.write_text('# Created by AGFO Domain Manager; do not remove if other tags use this package.\n')
            mirror = base / 'domain-manager-menu' / 'access.json'; mirror.parent.mkdir(mode=0o711)
            mirror.write_text(json.dumps(menu.mirror_config(config()))); mirror.chmod(0o600)
            source = '<nav><a href="/package-runner/">Package Runner</a></nav>'
            template = base / 'index.html'; template.write_text(menu.prepare_menu(source))
            (installed / 'agfo-domain-manager.json').write_text(json.dumps({
                'slug': 'agfo-domain-manager', 'files_added': [str(tag), str(init), str(mirror)],
                'directories_added': [str(package)]}))
            with patch.object(panel_setup, 'ROOT', state), patch.object(panel_setup, 'MENU', template), \
                    patch.object(panel_setup, 'APP', app), patch.object(panel_setup, 'ROOT_UID', os.getuid()), \
                    patch.object(menu, 'TAG_PATH', tag), patch.object(menu.os, 'fchown'), \
                    patch.object(menu, 'MIRROR_PATH', mirror), patch.object(menu, '_mirror_state', return_value=os.getuid()), \
                    patch.object(panel_setup.subprocess, 'run', return_value=types.SimpleNamespace(returncode=0)), \
                    patch('builtins.print'):
                result = panel_setup.remove_menu()
                receipt = json.loads(Path(result['receipt']).read_text())
                self.assertEqual(receipt['operation'], 'remove')
                self.assertIsNone(receipt['tag_after_sha256'])
                self.assertTrue(receipt['cleanup_package'])
                self.assertEqual(receipt['cleanup_init_sha256'], menu.file_hash(init))
                self.assertEqual(receipt['cleanup_mirror_sha256'], menu.file_hash(mirror))
                self.assertEqual(receipt['cleanup_mirror_uid'], os.getuid())
                # Re-running an interrupted uninstall is idempotent.
                again = panel_setup.remove_menu()
                self.assertEqual(again['receipt'], result['receipt'])
            self.assertEqual(template.read_text(), source)
            self.assertFalse(tag.exists())
            self.assertTrue(init.exists())
            self.assertTrue(mirror.exists())
            self.assertTrue(Path(result['reload_helper']).is_file())


if __name__ == '__main__':
    unittest.main()
