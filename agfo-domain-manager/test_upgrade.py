import contextlib
import fcntl
import hashlib
import io
import json
import os
import select
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import package_archive as archive
import upgrade_dashboard as upgrade


def release_source(folder):
    files={'install.sh':b'#!/bin/bash\nAPP_VERSION=0.8.11\n','uninstall.sh':b'#!/bin/bash\nexit 0\n',
           'VERSION':b'0.8.11\n','panel.py':b'# new panel\n','dns_sync.py':b'# new worker\n',
           'new_module.py':b'# new helper\n','examples/new.csv':b'domain,mode\nexample.test,park\n'}
    for name in ('self-hosted.json','none.json','self-hosted.source.json','none.source.json'):
        files['templates/mail/'+name]=(Path(__file__).parent/'templates/mail'/name).read_bytes()
    rows=[]
    for name,data in files.items():
        path=folder/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
        rows.append({'path':name,'mode':0o755 if name.endswith('.sh') else 0o644,
                     'sha256':hashlib.sha256(data).hexdigest()})
    manifest={'slug':'agfo-domain-manager','version':'0.8.11','date':'2026-11-30','files':rows}
    (folder/'release.json').write_text(json.dumps(manifest,indent=2))
    return files,manifest


@contextlib.contextmanager
def held_lock(path):
    """A real, independent process holds this descriptor until stdin releases it."""
    child=subprocess.Popen([sys.executable,'-u','-c',
        'import fcntl,os,sys; fd=os.open(sys.argv[1],os.O_CREAT|os.O_RDWR,0o600); '
        'fcntl.flock(fd,fcntl.LOCK_EX); print("locked",flush=True); sys.stdin.readline()',str(path)],
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    def release():
        if child.poll() is None:child.communicate('release\n',timeout=5)
    try:
        if not select.select([child.stdout],[],[],5)[0] or child.stdout.readline().strip()!='locked':
            raise AssertionError('Independent lock holder did not become ready')
        yield release
    finally:
        try:release()
        except subprocess.TimeoutExpired:child.kill();child.communicate()
        for stream in (child.stdin,child.stdout,child.stderr):stream.close()


class PackageArchive(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.source=self.root/'source';self.source.mkdir()
        self.files,self.manifest=release_source(self.source)

    def test_rebuilt_archive_is_exact_and_preserves_other_tool_index(self):
        first=self.root/'first.zip';second=self.root/'second.zip'
        metadata=archive.build(self.source,first)
        for name in self.files:os.utime(self.source/name,(1000000000,1000000000))
        archive.build(self.source,second)
        self.assertEqual(first.read_bytes(),second.read_bytes())
        with zipfile.ZipFile(first) as contents:
            self.assertEqual(set(contents.namelist()),set(self.files)|{'release.json'})
            self.assertTrue(all(i.compress_type==zipfile.ZIP_STORED for i in contents.infolist()))
            self.assertEqual(contents.read('install.sh'),self.files['install.sh'])
        target=self.root/'packages';target.mkdir()
        unrelated={'latest':'1.0.0','versions':{'1.0.0':{'file':'other/original.zip'}}}
        (target/'index.json').write_text(json.dumps({'tools':{'other':unrelated}}))
        kept=archive.retain(self.source,target)
        self.assertEqual(kept['sha256'],metadata['sha256'])
        self.assertEqual((target/'agfo-domain-manager/agfo-domain-manager-0.8.11.zip').read_bytes(),first.read_bytes())
        self.assertEqual(json.loads((target/'index.json').read_text())['tools']['other'],unrelated)

    def test_same_version_different_bytes_cannot_replace_archive(self):
        destination=self.root/'release.zip';archive.build(self.source,destination);before=destination.read_bytes()
        (self.source/'panel.py').write_bytes(b'# changed payload\n')
        self.manifest['files'][3]['sha256']=hashlib.sha256((self.source/'panel.py').read_bytes()).hexdigest()
        (self.source/'release.json').write_text(json.dumps(self.manifest))
        with self.assertRaisesRegex(ValueError,'Different ZIP'):archive.build(self.source,destination)
        self.assertEqual(destination.read_bytes(),before)

    def test_path_alias_and_symlink_payload_are_rejected(self):
        for name in ('./panel.py','examples//new.csv','../outside.py','/panel.py','x\\panel.py'):
            data=dict(self.manifest,files=[dict(row) for row in self.manifest['files']])
            data['files'][3]['path']=name;(self.source/'release.json').write_text(json.dumps(data))
            with self.subTest(path=name),self.assertRaises(ValueError):archive.payload(self.source)
        (self.source/'release.json').write_text(json.dumps(self.manifest))
        (self.source/'panel.py').unlink();(self.source/'panel.py').symlink_to(self.source/'dns_sync.py')
        with self.assertRaises(ValueError):archive.payload(self.source)

    def test_archive_symlinks_do_not_redirect_writes(self):
        target=self.root/'packages';target.mkdir();elsewhere=self.root/'elsewhere';elsewhere.mkdir()
        (target/'agfo-domain-manager').symlink_to(elsewhere,target_is_directory=True)
        with self.assertRaises(ValueError):archive.retain(self.source,target)
        self.assertEqual(list(elsewhere.iterdir()),[])
        (target/'agfo-domain-manager').unlink()
        original=self.root/'original-index.json';original.write_text('{"unchanged":true}')
        (target/'index.json').symlink_to(original)
        with self.assertRaises(ValueError):archive.retain(self.source,target)
        self.assertEqual(original.read_text(),'{"unchanged":true}')

    def test_source_change_after_validation_is_not_archived(self):
        original=archive.payload
        def validate(source):
            value=original(source);(self.source/'panel.py').write_bytes(b'# concurrent change\n');return value
        with patch.object(archive,'payload',side_effect=validate),self.assertRaisesRegex(ValueError,'changed while packaging'):
            archive.build(self.source,self.root/'candidate.zip')
        self.assertFalse((self.root/'candidate.zip').exists())


class ManagedUpgrade(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.source=self.root/'source';self.source.mkdir()
        self.files,_=release_source(self.source)
        self.app=self.root/'app';self.app.mkdir();(self.app/'examples').mkdir()
        self.state=self.root/'state';self.state.mkdir(mode=0o700)
        self.manifest=self.root/'installed.json'
        self.old_manifest={'slug':'agfo-domain-manager','version':'0.4.2','server':'netcup'}
        self.manifest.write_text(json.dumps(self.old_manifest))
        self.old_cfg={'port':8825,'public_url':'https://panel.example.test:8825/','bind':'192.0.2.1',
                      'salt':'test salt','password_hash':'test existing hash','auth':{'token_login':True,'login_token':'A'*43},
                      'allow_ips':['192.0.2.0/24']}
        self.cfg=self.state/'panel-config.json';self.cfg.write_text(json.dumps(self.old_cfg));self.cfg.chmod(0o600)
        self.peer_config=self.state/'config.json';self.peer_config.write_text('{"role":"netcup","key":"/root/.ssh/retained-fixture","custom":42}');self.peer_config.chmod(0o600)
        self.old_peer_config=self.peer_config.read_bytes()
        self.server=self.root/'server.json';self.server.write_text('{"server":"netcup"}');self.server.chmod(0o600)
        self.dns_service=self.root/'dns.service';self.old_service=b'[Service]\nExecStart=/usr/bin/python3 /opt/agfo-domain-manager/dns_sync.py sync\n';self.dns_service.write_bytes(self.old_service)
        self.timer=self.root/'dns.timer';self.old_timer=b'[Timer]\nOnBootSec=60s\nOnUnitInactiveSec=60s\n';self.timer.write_bytes(self.old_timer)
        self.template=self.root/'template.html';self.template.write_bytes(b'old menu');self.template.chmod(0o640)
        self.tag=self.root/'tag.py';self.registry=self.root/'menu.d/entry.json'
        self.plan={'files':{str(self.template):self.record(self.template,'new menu'),str(self.tag):self.record(self.tag,'new tag'),
                            str(self.registry):self.record(self.registry,'{}')},'created_directories':[str(self.registry.parent)]}
        self.old_files={'VERSION':b'0.4.2\n','panel.py':b'# old panel\n','dns_sync.py':b'# old worker\n','unrelated.txt':b'keep me'}
        for name,data in self.old_files.items():(self.app/name).write_bytes(data)
        self.events=[];self.panel_active=True;self.timer_active=True;self.reloads=[]
        for name,value in (('APP',self.app),('STATE',self.state),('MANIFEST',self.manifest),('MENU',self.template),
                           ('TIMER_PATH',self.timer),('DNS_PATH',self.dns_service),('__file__',str(self.source/'upgrade_dashboard.py')),('ROOT_UID',os.geteuid())):
            self.start(patch.object(upgrade,name,value))
        self.transport_prepare=self.start(patch.object(upgrade.ssh_transport,'prepare',side_effect=self.prepare_transport))
        self.transport=self.start(patch.object(upgrade.ssh_transport,'apply_prepared',side_effect=self.apply_transport))
        self.start(patch.object(upgrade.mail_config,'SERVER',self.server))
        self.start(patch.object(upgrade.mail_config,'ROOT_UID',os.geteuid()))
        self.start(patch.object(upgrade.mail_config,'OPENDKIM',self.root/'missing-opendkim.conf'))
        self.start(patch.object(upgrade.mail_config,'detect',side_effect=lambda root:dict(role=json.loads((self.state/'config.json').read_text())['role'],server_ipv4='192.0.2.1',mail_host='mail.example.test',dns_mode='auto',primary_ns='ns1.example.test',secondary_ns='ns2.example.test',notify_targets=[],warnings=[])))
        self.start(patch.object(upgrade.menu_integration,'TAG_PATH',self.tag))
        self.start(patch.object(upgrade.menu_integration,'prepare_live',return_value=self.plan))
        self.start(patch.object(upgrade,'run',side_effect=self.command))
        self.start(patch.object(upgrade,'active',side_effect=lambda unit:self.timer_active if unit==upgrade.TIMER else self.panel_active))
        self.start(patch.object(upgrade,'health',return_value=True))
        self.start(patch.object(upgrade.dns_timer,'FRAGMENT',str(self.timer)))
        retain=archive.retain
        self.keep=self.start(patch.object(upgrade.package_archive,'retain',side_effect=lambda source:retain(source,self.root/'packages')))

    def start(self,patcher):
        result=patcher.start();self.addCleanup(patcher.stop);return result

    def prepare_transport(self,root=None):
        self.assertEqual(root,self.state)
        self.assertTrue(self.panel_active)
        return {'before':self.peer_config.read_bytes()}

    def apply_transport(self,plan,root=None,writer=None):
        self.assertEqual(root,self.state)
        self.assertTrue(callable(writer))
        self.assertFalse(self.panel_active)
        self.assertEqual(self.peer_config.read_bytes(),plan['before'])
        value=json.loads(self.peer_config.read_text())
        value.update(peer='100.64.0.2',ssh_host_key_alias='ns2.example.test')
        writer(self.peer_config,(json.dumps(value)+'\n').encode(),0o600)
        return {'server':'hetzner','verified':True}

    def record(self,path,text):
        return {'text':text,'before_sha256':upgrade.digest(path),'mode':0o644,'uid':os.geteuid(),'gid':os.getegid()}

    def command(self,*args,**kwargs):
        self.events.append(args)
        if args[:3]==('systemctl','show','-p'):
            return '/usr/bin/python3 /opt/agfo-domain-manager/'+('panel.py' if args[-1]==upgrade.UNIT else 'dns_sync.py sync')
        if args[:2]==('systemctl','show'):
            return '\n'.join(['LoadState=loaded','FragmentPath='+str(self.timer),'Unit='+upgrade.DNS,
                'TimersMonotonic={ OnBootUSec=15min ; next_elapse=0 } { OnUnitInactiveUSec=15min ; next_elapse=1h }',
                'OnClockChange=no','OnTimezoneChange=no','AccuracyUSec=10s','RandomizedDelayUSec=0'])
        if args[:2]==('systemctl','daemon-reload'):self.reloads.append(self.timer.read_bytes())
        if args[:2] in (('systemctl','stop'),('systemctl','start')):
            if args[-1]==upgrade.UNIT:self.panel_active=args[1]=='start'
            if args[-1]==upgrade.TIMER:self.timer_active=args[1]=='start'
        return ''

    def execute(self,**kwargs):
        with contextlib.redirect_stdout(io.StringIO()):upgrade.main(**kwargs)

    def assert_locks_free(self):
        for name in ('dashboard-upgrade.lock','dns.lock'):
            with open(self.state/name,'a') as handle:
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)

    def assert_not_started(self):
        self.assertEqual(self.events,[])
        self.assert_restored()
        self.assertTrue(self.timer_active)
        self.assertEqual(list(self.state.glob('revision-*')),[])

    def assert_restored(self):
        for name,data in self.old_files.items():self.assertEqual((self.app/name).read_bytes(),data)
        self.assertEqual(json.loads(self.cfg.read_text()),self.old_cfg)
        self.assertEqual(self.peer_config.read_bytes(),self.old_peer_config)
        self.assertEqual(json.loads(self.manifest.read_text()),self.old_manifest)
        self.assertEqual(self.timer.read_bytes(),self.old_timer)
        self.assertEqual(self.dns_service.read_bytes(),self.old_service)
        self.assertFalse((self.state/'mail-settings.json').exists())
        self.assertFalse((self.app/'new_module.py').exists());self.assertFalse((self.app/'release.json').exists())
        self.assertTrue(self.panel_active)

    def test_full_payload_copied_credentials_preserved_and_reload_pending(self):
        self.execute()
        for name,data in self.files.items():
            if name=='templates/mail/self-hosted.json':
                rendered=json.loads((self.app/name).read_text())
                self.assertEqual(rendered['mx'][0]['target'],'mail.example.test.')
            elif name=='templates/mail/none.json':self.assertEqual(json.loads((self.app/name).read_text()),json.loads(data))
            else:self.assertEqual((self.app/name).read_bytes(),data)
        self.assertEqual((self.app/'release.json').read_bytes(),(self.source/'release.json').read_bytes())
        self.assertEqual(json.loads(self.cfg.read_text()),self.old_cfg)
        self.assertEqual((self.app/'unrelated.txt').read_bytes(),b'keep me')
        self.assertIn(b'OnUnitInactiveSec=15min',self.timer.read_bytes());self.assertTrue(self.timer_active)
        self.assertEqual(json.loads((self.state/'menu-status.json').read_text())['status'],'pending')
        self.assertEqual(len([e for e in self.events if e[0]=='systemd-run']),1)

    def test_verified_private_peer_migration_keeps_key_and_other_settings(self):
        self.execute()
        config=json.loads(self.peer_config.read_text())
        self.assertEqual(config['peer'],'100.64.0.2')
        self.assertEqual(config['key'],'/root/.ssh/retained-fixture')
        self.assertEqual(config['custom'],42)
        self.transport_prepare.assert_called_once_with(root=self.state)
        self.transport.assert_called_once()

    def test_unverified_peer_preserves_running_panel_and_payload_before_changes(self):
        self.transport_prepare.side_effect=RuntimeError('Eş sunucu kimliği doğrulanamadı')
        with self.assertRaisesRegex(RuntimeError,'kimliği doğrulanamadı'):
            self.execute()
        self.assert_restored()
        self.assertTrue(self.timer_active)
        self.assertEqual(list(self.state.glob('revision-*')),[])
        self.assertFalse(any(event[0]=='systemd-run' or event[:2] in
                             (('systemctl','stop'),('systemctl','start'),('systemctl','daemon-reload'))
                             for event in self.events))
        self.transport.assert_not_called()
        self.assert_locks_free()

    def test_060_upgrade_completes_after_read_only_peer_preflight(self):
        self.old_manifest['version']='0.6.0'
        self.manifest.write_text(json.dumps(self.old_manifest))
        (self.app/'VERSION').write_text('0.6.0\n')
        phases=[]
        self.execute(progress=lambda state,message:phases.append(state))
        self.assertEqual(phases,['preflight','checking-ssh','installing'])
        self.assertEqual((self.app/'VERSION').read_text(),'0.8.11\n')
        self.assertEqual(json.loads(self.manifest.read_text())['version'],'0.8.11')
        self.transport_prepare.assert_called_once()
        self.transport.assert_called_once()

    def test_peer_config_change_after_preflight_is_preserved_before_panel_stop(self):
        changed=b'{"role":"netcup","key":"/root/.ssh/retained-fixture","custom":43}'
        def progress(state,message):
            if state=='installing':self.peer_config.write_bytes(changed)
        with self.assertRaisesRegex(RuntimeError,'ön kontrolden sonra değişti'):
            self.execute(progress=progress)
        self.assertEqual(self.peer_config.read_bytes(),changed)
        self.old_peer_config=changed
        self.assert_restored()
        self.assertTrue(self.timer_active)
        self.assertFalse(any(event[:2]==('systemctl','stop') for event in self.events))
        self.transport.assert_not_called()
        self.assert_locks_free()

    def test_archive_failure_rolls_back_timer_config_menu_and_all_files(self):
        self.keep.side_effect=ValueError('archive unavailable')
        with self.assertRaisesRegex(ValueError,'archive unavailable'):self.execute()
        self.assert_restored();self.assertTrue(self.timer_active)
        self.assertEqual(self.template.read_bytes(),b'old menu');self.assertFalse(self.tag.exists())
        self.assertFalse(self.registry.parent.exists());self.assertEqual(self.reloads[-1],self.old_timer)
        self.assert_locks_free()

    def test_active_dns_process_finishes_then_upgrade_runs_without_interruption(self):
        waiting=threading.Event();states=[];errors=[]
        def progress(state,message):
            states.append(state)
            if state=='waiting-dns':waiting.set()
        def apply():
            try:self.execute(progress=progress,wait_seconds=5)
            except BaseException as exc:errors.append(exc)
        with held_lock(self.state/'dns.lock') as release:
            worker=threading.Thread(target=apply)
            worker.start()
            try:
                self.assertTrue(waiting.wait(3),'Updater did not wait for the live DNS operation')
                self.assert_not_started()
                with open(self.state/'dashboard-upgrade.lock','a') as handle:
                    with self.assertRaises(BlockingIOError):fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
                release()
            finally:
                release();worker.join(7)
        self.assertFalse(worker.is_alive());self.assertEqual(errors,[])
        self.assertEqual(states,['waiting-dns','preflight','checking-ssh','installing'])
        self.assertEqual((self.app/'VERSION').read_text(),'0.8.11\n')
        self.assertFalse(any(event[:2]==('systemctl','stop') and event[-1]==upgrade.DNS for event in self.events))
        self.assert_locks_free()

    def test_dns_wait_timeout_does_not_read_preflight_or_change_timer(self):
        with held_lock(self.state/'dns.lock'),patch.object(upgrade,'_upgrade_locked') as preflight:
            with self.assertRaisesRegex(RuntimeError,'Timed out waiting for DNS operation'):
                self.execute(wait_seconds=.03)
            preflight.assert_not_called()
            self.assert_not_started()
            with open(self.state/'dashboard-upgrade.lock','a') as handle:
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        self.assert_locks_free()

    def test_web_wait_timeout_does_not_open_dns_lock_or_read_preflight(self):
        with held_lock(self.state/'dashboard-upgrade.lock'),patch.object(upgrade,'_upgrade_locked') as preflight:
            with self.assertRaisesRegex(RuntimeError,'Timed out waiting for panel jobs'):
                self.execute(wait_seconds=.03)
            preflight.assert_not_called()
            self.assertFalse((self.state/'dns.lock').exists())
            self.assert_not_started()
        self.assert_locks_free()

    def test_progress_exception_releases_both_acquired_locks(self):
        def fail(state,message):raise RuntimeError('Progress destination unavailable')
        with self.assertRaisesRegex(RuntimeError,'Progress destination unavailable'):
            self.execute(progress=fail)
        self.assert_not_started();self.assert_locks_free()

    def test_both_locks_share_one_monotonic_deadline(self):
        waits=[]
        def acquire(handle,deadline,state,progress):
            waits.append((deadline,state))
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with patch.object(upgrade,'_wait_lock',side_effect=acquire),patch.object(upgrade,'_upgrade_locked') as apply:
            self.execute(wait_seconds=11)
            apply.assert_called_once()
        self.assertEqual([state for deadline,state in waits],['waiting-web','waiting-dns'])
        self.assertEqual(waits[0][0],waits[1][0]);self.assert_locks_free()

    def test_supported_versions_include_04x_05x_and_current_retry(self):
        for version in ('0.4.0','0.4.1','0.4.2','0.5.0','0.5.1','0.5.2','0.5.3','0.5.4','0.6.0','0.6.1','0.6.2','0.7.0','0.8.2','0.8.3','0.8.4','0.8.5','0.8.6','0.8.7','0.8.8','0.8.9','0.8.10','0.8.11'):
            with self.subTest(version=version):
                self.manifest.write_text(json.dumps(dict(self.old_manifest,version=version)))
                (self.app/'VERSION').write_text(version+'\n')
                with patch.object(upgrade.menu_integration,'prepare_live',side_effect=RuntimeError('reached menu preflight')):
                    with self.assertRaisesRegex(RuntimeError,'reached menu preflight'):self.execute()
                self.assert_locks_free()

    def test_inactive_timer_stays_inactive(self):
        self.timer_active=False;self.execute()
        self.assertFalse(self.timer_active)
        self.assertFalse(any(e[-1]==upgrade.TIMER and e[:2] in (('systemctl','start'),('systemctl','enable')) for e in self.events))

    def test_hetzner_upgrade_is_rejected_before_locks_or_service_mutations(self):
        self.manifest.write_text(json.dumps(dict(self.old_manifest,server='hetzner')))
        (self.state/'config.json').write_text('{"role":"hetzner"}')
        self.server.write_text('{"server":"hetzner"}')
        before={str(path):path.read_bytes() for folder in (self.app,self.state) for path in folder.rglob('*') if path.is_file()}
        with self.assertRaisesRegex(RuntimeError,'yalnız Netcup'):
            self.execute()
        after={str(path):path.read_bytes() for folder in (self.app,self.state) for path in folder.rglob('*') if path.is_file()}
        self.assertEqual(before,after)
        self.assertEqual(self.events,[])
        self.assertEqual(self.dns_service.read_bytes(),self.old_service)
        self.assertEqual(self.timer.read_bytes(),self.old_timer)
        self.assertEqual(json.loads(self.cfg.read_text()),self.old_cfg)
        self.assertFalse((self.state/'dashboard-upgrade.lock').exists())
        self.assertFalse((self.state/'dns.lock').exists())

    def test_existing_new_wrapper_is_accepted_and_candidate_templates_stay_immutable(self):
        original=self.command
        def command(*args,**kwargs):
            if args[:3]==('systemctl','show','-p') and args[-1]==upgrade.DNS:
                return '/usr/bin/python3 /opt/agfo-domain-manager/mail_maintenance.py'
            return original(*args,**kwargs)
        before=(self.source/'templates/mail/self-hosted.json').read_bytes()
        with patch.object(upgrade,'run',side_effect=command):self.execute()
        self.assertEqual((self.source/'templates/mail/self-hosted.json').read_bytes(),before)
        self.assertIn(b'{server_ipv4}',before)
        self.assertNotIn(b'{server_ipv4}',(self.app/'templates/mail/self-hosted.json').read_bytes())

    def test_mail_private_settings_and_new_identity_roll_back_with_templates(self):
        self.server.unlink()
        saved={'detected':{},'overrides':{'mail_host':'retained.example.test'},
               'domain_decisions':{'agfocert.com':{'mail_template':True}}}
        mail_settings=self.state/'mail-settings.json'
        mail_settings.write_text(json.dumps(saved));mail_settings.chmod(0o600)
        old=mail_settings.read_bytes()
        self.keep.side_effect=ValueError('archive unavailable')
        with patch.object(upgrade.mail_config,'server_role',return_value='netcup'):
            with self.assertRaisesRegex(ValueError,'archive unavailable'):self.execute()
        self.assertEqual(mail_settings.read_bytes(),old)
        self.assertFalse(self.server.exists())
        self.assertFalse((self.app/'templates').exists())
        self.assertEqual(self.dns_service.read_bytes(),self.old_service)

    def test_real_calendar_trigger_still_rolls_back_upgrade(self):
        command=self.command
        def with_calendar(*args,**kwargs):
            result=command(*args,**kwargs)
            if args[:2]==('systemctl','show') and 'TimersMonotonic=' in result:
                return result+'\nTimersCalendar={ OnCalendar=*-*-* *:*:00 ; next_elapse=0 }'
            return result
        with patch.object(upgrade,'run',side_effect=with_calendar),self.assertRaisesRegex(RuntimeError,'calendar schedule'):
            self.execute()
        self.assert_restored();self.assertTrue(self.timer_active)
        self.assertEqual(self.timer.read_bytes(),self.old_timer)

    def test_timer_restoration_releases_dns_but_keeps_dashboard_gate(self):
        retain=self.keep.side_effect
        checked=[]
        def command(*args,**kwargs):
            if args==('systemctl','start',upgrade.TIMER):
                with open(self.state/'dns.lock','a') as handle:
                    fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with open(self.state/'dashboard-upgrade.lock','a') as handle:
                    with self.assertRaises(BlockingIOError):fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
                checked.append(True)
            return self.command(*args,**kwargs)
        with patch.object(upgrade,'run',side_effect=command):
            for outcome in ('rollback','success'):
                with self.subTest(outcome=outcome):
                    self.keep.side_effect=ValueError('archive unavailable') if outcome=='rollback' else retain
                    if outcome=='rollback':
                        with self.assertRaisesRegex(ValueError,'archive unavailable'):self.execute()
                        self.assert_restored()
                    else:self.execute()
                    self.assertTrue(self.timer_active);self.assert_locks_free()
        self.assertEqual(len(checked),2)

    def test_unchanged_menu_and_tag_have_reload_receipt(self):
        self.tag.write_text('existing tag')
        self.plan['files'].pop(str(self.template));self.plan['files'].pop(str(self.tag))
        self.plan['observed_hashes']={str(path):upgrade.digest(path) for path in (self.template,self.tag)}
        self.execute()
        self.assertEqual(self.template.read_bytes(),b'old menu')
        self.assertEqual(self.tag.read_text(),'existing tag')
        receipt=json.loads(next(self.state.glob('revision-*/menu-reload.json')).read_text())
        self.assertEqual(Path(receipt['template_before']).read_bytes(),b'old menu')
        self.assertEqual(Path(receipt['tag_before']).read_text(),'existing tag')

    def test_new_directory_modes_survive_private_umask(self):
        parent=self.root/'private-parent'
        change=upgrade.Changes(self.root)
        prior=os.umask(0o077)
        try:change.directory(parent,0o711)
        finally:os.umask(prior)
        self.assertEqual(parent.stat().st_mode&0o777,0o711)

    def test_unchanged_menu_concurrent_edit_is_not_adopted_for_rollback(self):
        self.tag.write_text('existing tag')
        self.plan['files'].pop(str(self.template));self.plan['files'].pop(str(self.tag))
        self.plan['observed_hashes']={str(path):upgrade.digest(path) for path in (self.template,self.tag)}
        retain=self.keep.side_effect
        def changed(source):
            result=retain(source);self.template.write_bytes(b'concurrent admin menu');return result
        self.keep.side_effect=changed
        with self.assertRaisesRegex(RuntimeError,'Menu changed before deferred reload'):self.execute()
        self.assertEqual(self.template.read_bytes(),b'concurrent admin menu')
        self.assert_restored()

    def test_stale_menu_plan_cannot_overwrite_admin_change(self):
        original=upgrade.Changes.write
        def write(change,path,*args,**kwargs):
            result=original(change,path,*args,**kwargs)
            if Path(path)==self.app/'new_module.py':self.template.write_bytes(b'concurrent admin menu')
            return result
        with patch.object(upgrade.Changes,'write',new=write),self.assertRaisesRegex(RuntimeError,'Concurrent change prevented write'):
            self.execute()
        self.assert_restored();self.assertEqual(self.template.read_bytes(),b'concurrent admin menu')

    def test_rollback_conflict_does_not_leave_panel_stopped(self):
        def fail(source):
            (self.app/'panel.py').write_bytes(b'# concurrent code\n');raise ValueError('archive unavailable')
        self.keep.side_effect=fail
        with self.assertRaisesRegex(RuntimeError,'Concurrent changes prevented rollback'):self.execute()
        self.assertTrue(self.panel_active);self.assertTrue(self.timer_active)
        self.assertEqual((self.app/'panel.py').read_bytes(),b'# concurrent code\n')
        self.assertEqual(self.timer.read_bytes(),self.old_timer)

    def test_root_and_file_guards_remain_enforced(self):
        with patch.object(upgrade,'ROOT_UID',os.geteuid()+1),self.assertRaisesRegex(RuntimeError,'Root required'):self.execute()
        (self.app/'panel.py').chmod(0o666)
        with self.assertRaisesRegex(RuntimeError,'Unexpected managed file'):self.execute()
        self.assertEqual((self.app/'panel.py').read_bytes(),b'# old panel\n')


if __name__=='__main__':
    unittest.main()
