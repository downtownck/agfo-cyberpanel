"""Two-server installer orchestration and local TLS identity checks."""
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import dns_timer
import panel_setup
import upgrade_dashboard


APP_SOURCE = Path(__file__).parent


class MailPanelIdentity(unittest.TestCase):
    def test_each_role_uses_its_own_address_and_certificate_name(self):
        for role, hostname in (('netcup', 'agfocert.net'), ('hetzner', 'agfo.app')):
            with self.subTest(role=role):
                calls = []
                def lookup(argv, **kwargs):
                    calls.append(argv)
                    if argv[:2] == ['ip', '-j']:
                        return json.dumps([{'addr_info': [{'local': '192.0.2.10'}]}])
                    if argv[0] == 'dig':
                        return '192.0.2.10\n'
                    raise AssertionError(argv)
                certificate = {'subjectAltName': [('DNS', 'other.example.test'), ('DNS', hostname)]}
                with patch.object(panel_setup.mail_config, 'settings', return_value={
                        'role': role, 'server_ipv4': '192.0.2.10'}), \
                        patch.object(panel_setup.subprocess, 'check_output', side_effect=lookup), \
                        patch.object(panel_setup.Path, 'glob', return_value=[]), \
                        patch.object(panel_setup.ssl, 'SSLContext', return_value=Mock()), \
                        patch.object(panel_setup.ssl._ssl, '_test_decode_cert', return_value=certificate):
                    cert, key, name, address = panel_setup.tls()
                self.assertEqual(name, hostname)
                self.assertEqual(address, '192.0.2.10')
                self.assertTrue(cert.endswith('cert.pem'))
                self.assertTrue(key.endswith('key.pem'))
                self.assertFalse(any('ns1.agfocert.net' in argv for argv in calls))

    def test_hetzner_fallback_looks_up_ns2_and_rejects_nonlocal_address(self):
        calls = []
        def lookup(argv, **kwargs):
            calls.append(argv)
            if argv[0] == 'ip':
                return json.dumps([{'addr_info': [{'local': '192.0.2.10'}]}])
            return '192.0.2.11\n'
        with patch.object(panel_setup.mail_config, 'settings', return_value={
                'role': 'hetzner', 'server_ipv4': ''}), \
                patch.object(panel_setup.subprocess, 'check_output', side_effect=lookup), \
                patch.object(panel_setup.Path, 'glob', return_value=[]), \
                self.assertRaisesRegex(RuntimeError, 'not uniquely local'):
            panel_setup.tls()
        self.assertTrue(any('ns2.agfocert.net' in argv for argv in calls))
        self.assertFalse(any('ns1.agfocert.net' in argv for argv in calls))


class FreshInstallerFlow(unittest.TestCase):
    """Run the actual shell installer against isolated service/CLI adapters."""
    def fixture(self, base, role):
        source = base / 'source'; source.mkdir()
        app = base / 'app'
        state = base / 'state'
        installed = base / 'installed'
        units = base / 'units'; units.mkdir()
        packages = base / 'packages'
        manifest = installed / 'agfo-domain-manager.json'
        events = base / 'events'
        commands = base / 'commands'; commands.mkdir()
        installer = (APP_SOURCE / 'install.sh').read_text()
        for before, after in (
            ('APP=/opt/agfo-domain-manager', 'APP=' + shlex.quote(str(app))),
            ('STATE=/var/lib/agfo/domain-manager', 'STATE=' + shlex.quote(str(state))),
            ('MANIFEST=/var/lib/agfo/installed/agfo-domain-manager.json', 'MANIFEST=' + shlex.quote(str(manifest))),
            ('/etc/systemd/system', str(units)),
            ('/var/lib/agfo/installed', str(installed)),
            ('/opt/.agfo-domain-manager-', str(base / '.agfo-domain-manager-')),
        ):
            installer = installer.replace(before, after)
        config = ("import os,sys\nfrom pathlib import Path\n"
                  "if sys.argv[1]=='role': print(os.environ['FIXTURE_ROLE'])\n"
                  "elif sys.argv[1]=='initialize':\n"
                  " assert Path(__file__).parent==Path(os.environ['FIXTURE_APP'])\n"
                  " with open(os.environ['FIXTURE_EVENTS'],'a') as f:f.write('mail-initialize\\n')\n")
        timer = ("import sys\n"
                 "if sys.argv[1]=='render': print(" + repr(dns_timer.render_timer()) + ",end='')\n")
        panel = ("#!/bin/bash\nset -euo pipefail\n"
                 "[ \"$(cd -- \"$(dirname -- \"$0\")\" && pwd)\" = \"$FIXTURE_APP\" ]\n"
                 "printf 'panel-install\\n' >> \"$FIXTURE_EVENTS\"\n")
        archive = (APP_SOURCE / 'package_archive.py').read_text().replace(
            "Path('/var/lib/agfo/packages')", 'Path(' + repr(str(packages)) + ')')
        payload = {
            'install.sh': installer,
            'install-panel.sh': panel,
            'uninstall.sh': '#!/bin/bash\nexit 0\n',
            'preflight.sh': '#!/bin/bash\nexit 0\n',
            'VERSION': '0.6.0\n',
            'panel.py': '# isolated panel service fixture\n',
            'dns_sync.py': 'def zones():return {}\ndef tail_ip():return "verified"\n',
            'mail_config.py': config,
            'mail_maintenance.py': '# isolated maintenance service fixture\n',
            'upgrade_dashboard.py': 'def render_service():return ' + repr(upgrade_dashboard.render_service()) + '\n',
            'dns_timer.py': timer,
            'package_archive.py': archive,
            'templates/mail/self-hosted.json': '{"id":"self-hosted"}\n',
            'templates/mail/none.json': '{"id":"none"}\n',
            'templates/mail/self-hosted.source.json': '{"id":"self-hosted"}\n',
            'templates/mail/none.source.json': '{"id":"none"}\n',
            'docs/mail.md': 'Mail fixture\n',
            'examples/mail.csv': 'mail.example.test,first\n',
        }
        rows = []
        for name, content in payload.items():
            path = source / name; path.parent.mkdir(parents=True, exist_ok=True)
            data = content.encode('utf-8'); path.write_bytes(data)
            rows.append({'path': name, 'mode': 0o755 if name.endswith('.sh') else 0o644,
                         'sha256': hashlib.sha256(data).hexdigest()})
        (source / 'release.json').write_text(json.dumps({'slug': 'agfo-domain-manager',
            'version': '0.6.0', 'date': '2026-11-30', 'files': rows}))
        (commands / 'python3').symlink_to(sys.executable)
        scripts = {
            'id': '#!/bin/sh\nprintf "0\\n"\n',
            'systemctl': '#!/bin/sh\nprintf "systemctl %s\\n" "$*" >> "$FIXTURE_EVENTS"\n'
                         '[ "$1" != is-active ] || [ "$3" != agfo-domain-manager-panel.service ] || exit 3\nexit 0\n',
            'systemd-analyze': '#!/bin/sh\nprintf "unit-verify\\n" >> "$FIXTURE_EVENTS"\n',
            'dig': '#!/bin/sh\nprintf "192.0.2.2\\n"\n',
        }
        for name in ('mysql', 'pdnsutil', 'pdns_control', 'tailscale', 'ssh'):
            scripts[name] = '#!/bin/sh\nprintf "unexpected-adapter %s\\n" "$0" >> "$FIXTURE_EVENTS"\nexit 0\n'
        for name, script in scripts.items():
            path = commands / name; path.write_text(script); path.chmod(0o755)
        env = dict(os.environ, PATH=str(commands) + os.pathsep + os.environ.get('PATH', ''),
                   FIXTURE_ROLE=role, FIXTURE_APP=str(app), FIXTURE_EVENTS=str(events))
        return source, app, state, manifest, units, packages, events, env

    def test_fresh_install_copies_nested_templates_and_installs_panel_on_both_roles(self):
        for role in ('netcup', 'hetzner'):
            with self.subTest(role=role), tempfile.TemporaryDirectory() as temporary:
                source, app, state, manifest, units, packages, events, env = self.fixture(Path(temporary), role)
                result = subprocess.run(['bash', str(source / 'install.sh')], text=True,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                    shell=False, timeout=20)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                installed = json.loads(manifest.read_text())
                self.assertEqual(installed['server'], role)
                self.assertEqual(installed['version'], '0.6.0')
                self.assertIn('agfo-domain-manager-dns.timer', installed['units'])
                self.assertEqual(installed['mail_interval_minutes'], 15)
                self.assertTrue((app / 'templates/mail/self-hosted.source.json').is_file())
                self.assertTrue((app / 'templates/mail/none.json').is_file())
                self.assertIn('mail_maintenance.py', (units / 'agfo-domain-manager-dns.service').read_text())
                self.assertIn('OnUnitInactiveSec=15min', (units / 'agfo-domain-manager-dns.timer').read_text())
                log = events.read_text()
                self.assertLess(log.index('mail-initialize'), log.index('panel-install'))
                self.assertIn('systemctl enable --now agfo-domain-manager-dns.timer', log)
                self.assertNotIn('unexpected-adapter', log)
                self.assertTrue((packages / 'agfo-domain-manager/agfo-domain-manager-0.6.0.zip').is_file())


if __name__ == '__main__':
    unittest.main()
