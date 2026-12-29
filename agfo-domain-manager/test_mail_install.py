"""Netcup-only installer orchestration and local TLS identity checks."""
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
    def test_netcup_panel_uses_its_own_address_and_certificate_name(self):
        for role, hostname in (('netcup', 'agfocert.net'),):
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

    def test_netcup_fallback_looks_up_ns1_and_rejects_nonlocal_address(self):
        calls = []
        def lookup(argv, **kwargs):
            calls.append(argv)
            if argv[0] == 'ip':
                return json.dumps([{'addr_info': [{'local': '192.0.2.10'}]}])
            return '192.0.2.11\n'
        with patch.object(panel_setup.mail_config, 'settings', return_value={
                'role': 'netcup', 'server_ipv4': ''}), \
                patch.object(panel_setup.subprocess, 'check_output', side_effect=lookup), \
                patch.object(panel_setup.Path, 'glob', return_value=[]), \
                self.assertRaisesRegex(RuntimeError, 'not uniquely local'):
            panel_setup.tls()
        self.assertTrue(any('ns1.agfocert.net' in argv for argv in calls))
        self.assertFalse(any('ns2.agfocert.net' in argv for argv in calls))

    def test_hetzner_panel_identity_rejected_before_tls_or_configuration_change(self):
        with patch.object(panel_setup.mail_config,'settings',return_value={'role':'hetzner'}), \
                patch.object(panel_setup.subprocess,'check_output') as command, \
                patch.object(panel_setup,'atomic') as write:
            with self.assertRaisesRegex(RuntimeError,'yalnız Netcup'):
                panel_setup.tls()
            command.assert_not_called()
            write.assert_not_called()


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
            'VERSION': '0.8.11\n',
            'panel.py': '# isolated panel service fixture\n',
            'dns_sync.py': 'def zones():return {}\ndef tail_ip():return "verified"\n',
            'mail_config.py': config,
            'ssh_transport.py': "import os,sys\nfrom pathlib import Path\nassert sys.argv[1]=='configure'\nassert not Path(os.environ['FIXTURE_APP']).exists()\nif os.environ.get('FIXTURE_PEER_FAIL'): print('Eş sunucu kimliği doğrulanamadı'); sys.exit(1)\nwith open(os.environ['FIXTURE_EVENTS'],'a') as f:f.write('ssh-configure\\n')\n",
            'upgrade_queue.py': "import os\nwith open(os.environ['FIXTURE_EVENTS'],'a') as f:f.write('upgrade-submit\\n')\n",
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
            'version': '0.8.11', 'date': '2026-11-30', 'files': rows}))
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

    def test_fresh_netcup_install_copies_templates_and_installs_only_local_panel(self):
        for role in ('netcup',):
            with self.subTest(role=role), tempfile.TemporaryDirectory() as temporary:
                source, app, state, manifest, units, packages, events, env = self.fixture(Path(temporary), role)
                result = subprocess.run(['bash', str(source / 'install.sh')], text=True,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                    shell=False, timeout=20)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                installed = json.loads(manifest.read_text())
                self.assertEqual(installed['server'], role)
                self.assertEqual(installed['version'], '0.8.11')
                self.assertIn('agfo-domain-manager-dns.timer', installed['units'])
                self.assertEqual(installed['mail_interval_minutes'], 15)
                self.assertTrue((app / 'templates/mail/self-hosted.source.json').is_file())
                self.assertTrue((app / 'templates/mail/none.json').is_file())
                self.assertIn('mail_maintenance.py', (units / 'agfo-domain-manager-dns.service').read_text())
                self.assertIn('OnUnitInactiveSec=15min', (units / 'agfo-domain-manager-dns.timer').read_text())
                log = events.read_text()
                self.assertLess(log.index('ssh-configure'), log.index('mail-initialize'))
                self.assertLess(log.index('mail-initialize'), log.index('panel-install'))
                self.assertIn('systemctl enable --now agfo-domain-manager-dns.timer', log)
                self.assertNotIn('unexpected-adapter', log)
                self.assertTrue((packages / 'agfo-domain-manager/agfo-domain-manager-0.8.11.zip').is_file())


    def test_unverified_peer_stops_netcup_before_application_and_service_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            source,app,state,manifest,units,packages,events,env=self.fixture(Path(temporary),'netcup')
            env['FIXTURE_PEER_FAIL']='1'
            env.pop('AGFO_DM_PEER',None)
            result=subprocess.run(['bash',str(source/'install.sh')],text=True,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,shell=False,timeout=20)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('kimliği doğrulanamadı',result.stdout)
            for path in (app,manifest,packages):self.assertFalse(path.exists(),str(path))
            self.assertEqual(list(units.iterdir()),[])
            log=events.read_text()
            self.assertNotIn('systemctl stop',log)
            self.assertNotIn('systemctl enable',log)
            self.assertNotIn('panel-install',log)
            self.assertNotIn('peer',json.loads((state/'config.json').read_text()))

    def test_fresh_hetzner_install_has_no_files_services_or_port_mutations(self):
        with tempfile.TemporaryDirectory() as temporary:
            source,app,state,manifest,units,packages,events,env=self.fixture(Path(temporary),'hetzner')
            result=subprocess.run(['bash',str(source/'install.sh')],text=True,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,shell=False,timeout=20)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('yalnız Netcup',result.stdout)
            for path in (app,state,manifest,packages,events):self.assertFalse(path.exists(),str(path))
            self.assertEqual(list(units.iterdir()),[])

    def test_hetzner_managed_install_cannot_queue_upgrade_or_touch_existing_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            source,app,state,manifest,units,packages,events,env=self.fixture(Path(temporary),'hetzner')
            app.mkdir();state.mkdir();manifest.parent.mkdir()
            (app/'VERSION').write_text('0.6.0\n')
            (state/'panel-config.json').write_text('{"password_hash":"retained"}')
            manifest.write_text('{"slug":"agfo-domain-manager","server":"hetzner","version":"0.6.0"}')
            before={str(p):p.read_bytes() for parent in (app,state,manifest.parent) for p in parent.rglob('*') if p.is_file()}
            result=subprocess.run(['bash',str(source/'install.sh')],text=True,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,shell=False,timeout=20)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('yalnız Netcup',result.stdout)
            after={str(p):p.read_bytes() for parent in (app,state,manifest.parent) for p in parent.rglob('*') if p.is_file()}
            self.assertEqual(before,after)
            self.assertFalse(events.exists())
            self.assertEqual(list(units.iterdir()),[])
            self.assertFalse(packages.exists())

    def test_direct_hetzner_panel_installer_stops_before_port_or_service_commands(self):
        with tempfile.TemporaryDirectory() as temporary:
            source,app,state,manifest,units,packages,events,env=self.fixture(Path(temporary),'hetzner')
            app.mkdir()
            (app/'mail_config.py').write_bytes((source/'mail_config.py').read_bytes())
            installer=(APP_SOURCE/'install-panel.sh').read_text()
            installer=installer.replace('APP=/opt/agfo-domain-manager','APP='+shlex.quote(str(app)))
            path=source/'panel-guard.sh';path.write_text(installer)
            result=subprocess.run(['bash',str(path)],text=True,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,shell=False,timeout=20)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('yalnız Netcup',result.stdout)
            self.assertFalse(events.exists())
            self.assertFalse(state.exists())
            self.assertFalse(manifest.exists())


if __name__ == '__main__':
    unittest.main()
