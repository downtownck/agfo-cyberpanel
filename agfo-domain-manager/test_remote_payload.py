"""Execute the SSH payload in an isolated Python process without installed AGFO code."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import panel_ops


class RemotePayloadTests(unittest.TestCase):
    def test_embedded_modules_support_fresh_hetzner_site_without_netcup_config(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            key = root / 'test-key'
            key.write_text('test fixture, never used for SSH')
            captured = {}

            # The local SSH-key check is not this test's subject; keep the
            # subprocess test usable by non-root developers as well.
            class TestKey:
                def is_file(self):
                    return True

                def stat(self):
                    return SimpleNamespace(st_uid=0, st_mode=0o600)

                def __str__(self):
                    return str(key)

            def paths(value):
                return TestKey() if str(value) == str(key) else Path(value)

            def capture(argv, **kwargs):
                captured.update(argv=argv, code=kwargs['input'])
                return subprocess.CompletedProcess(argv, 0, '[]', '')

            item = {'domain': 'remote-example.test', 'mode': 'park', 'host': 'hetzner'}
            with patch.object(panel_ops, 'config', return_value={'peer': '100.64.0.2', 'key': str(key)}), \
                    patch.object(panel_ops, 'Path', side_effect=paths), \
                    patch.object(panel_ops.subprocess, 'run', side_effect=capture):
                self.assertEqual(panel_ops.remote('apply', [item]), [])
            self.assertEqual(captured['argv'][0], 'ssh')

            # Fake only the three external commands needed by identity checking
            # and createWebsite. An isolated interpreter has no repository on
            # sys.path, and the generated module payload is left intact.
            commands = root / 'bin'
            commands.mkdir()
            logfile = root / 'commands.jsonl'
            for name in ('ip', 'dig', 'cyberpanel'):
                program = commands / name
                program.write_text(
                    '#!' + sys.executable + '\n'
                    'import json, os, sys\n'
                    'name = os.path.basename(sys.argv[0])\n'
                    'with open(os.environ["AGFO_TEST_COMMAND_LOG"], "a") as handle:\n'
                    '    handle.write(json.dumps([name] + sys.argv[1:]) + "\\n")\n'
                    'if name == "ip":\n'
                    '    print(json.dumps([{"addr_info": [{"local": "192.0.2.20"}]}]))\n'
                    'elif name == "dig":\n'
                    '    assert sys.argv[-2:] == ["ns2.agfocert.net", "A"]\n'
                    '    print("192.0.2.20")\n'
                    'else:\n'
                    '    assert sys.argv[1] == "createWebsite"\n'
                    '    print(json.dumps({"success": 1, "errorMessage": "None"}))\n'
                )
                program.chmod(0o700)

            harness = '''
primary = sys.modules['primary_dns']
def forbidden(*args, **kwargs):
    raise AssertionError('Hetzner creation attempted Netcup-only DNS setup')
primary._config = forbidden
primary.preflight_new_zone = forbidden
primary.configure_created_zone = forbidden
primary.dns.ROOT = __import__('pathlib').Path('no-installed-domain-manager')
def dispatch_creation(action, role, data):
    assert action == 'apply' and role == 'hetzner'
    m.check_role(role)
    checked = m.validated(data, role)
    return [m.web.create_website(item['domain'], role, item['php']) for item in checked]
m.dispatch = dispatch_creation
'''
            # Install a bounded dispatcher immediately before the original
            # dispatch call. This exercises the real validation and fresh-site
            # creation entry point without touching /home, vhosts or ownership.
            bootstrap = (
                'import ast\n'
                'tree = ast.parse(' + repr(captured['code']) + ')\n'
                'tree.body[-1:-1] = ast.parse(' + repr(harness) + ').body\n'
                'exec(compile(tree, "generated_remote_payload", "exec"))\n'
            )
            env = dict(os.environ, PATH=str(commands), AGFO_TEST_COMMAND_LOG=str(logfile))
            result = subprocess.run([sys.executable, '-I', '-B', '-'], input=bootstrap,
                                    text=True, capture_output=True, timeout=15, cwd=str(root), env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), [{'status': 'hosting-only', 'records_changed': False}])
            calls = [json.loads(line) for line in logfile.read_text().splitlines()]
            self.assertEqual([call[0] for call in calls], ['ip', 'dig', 'cyberpanel'])
            self.assertIn('remote-example.test', calls[-1])
            self.assertFalse((root / 'no-installed-domain-manager').exists())


if __name__ == '__main__':
    unittest.main()
