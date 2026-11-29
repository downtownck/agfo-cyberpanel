import unittest
import subprocess
from unittest.mock import patch
import dns_sync as d

def state(serial=10,digest='a',ns=None,kind='secondary',served=10,signed=False):
    return dict(serial=serial,digest=digest,ns=sorted(d.NS if ns is None else ns),signed=signed,kind=kind,served=served)
class Sync(unittest.TestCase):
    def test_matching(self): self.assertEqual(d.decision(state(),state()),'in-sync')
    def test_same_serial_changed_data(self): self.assertEqual(d.decision(state(),state(digest='b')),'retrieve')
    def test_missing(self): self.assertEqual(d.decision(state(),{'kind':'missing'}),'create')
    def test_conflict(self): self.assertEqual(d.decision(state(),{'kind':'conflict'}),'conflict')
    def test_other_primary(self): self.assertEqual(d.decision(state(),{'kind':'other-primary'}),'other-primary')
    def test_ahead(self): self.assertEqual(d.decision(state(),state(serial=11)),'secondary-ahead')
    def test_signed(self): self.assertEqual(d.decision(state(signed=True),state()),'excluded')
    def test_not_agfo(self): self.assertEqual(d.decision(state(ns={'ns1.agfocert.net'}),state()),'excluded')
    def test_serial_wrap(self): self.assertEqual(d.serial_cmp(1,4294967295),1)
    def test_soa_normalization(self): self.assertEqual(d.canonical('SOA','NS1.EXAMPLE. HOST.EXAMPLE. 001 2 3 4 5'),'ns1.example host.example 1 2 3 4 5')
    def test_axfr_refusal(self):
        with patch.object(d,'call',return_value='; Transfer failed.'):
            with self.assertRaises(d.Blocked): d.axfr('100.64.0.1','site.tld',10)
    def test_axfr_complete(self):
        s='site.tld. 300 IN SOA ns1.agfocert.net. hostmaster.agfocert.net. 10 2 3 4 5'
        out='\n'.join([s,'site.tld. 300 IN NS ns1.agfocert.net.','site.tld. 300 IN NS ns2.agfocert.net.',s])
        with patch.object(d,'call',return_value=out): self.assertTrue(d.axfr('100.64.0.1','site.tld',10))

class MysqlOutput(unittest.TestCase):
    def test_native_empty_master_last_row(self):
        output='61612e746c64\tSLAVE\t3130302e36342e302e31\n7a7a2e746c64\tNATIVE\t\n'
        with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess([],0,output,'')):
            self.assertEqual(d.zones(),{'aa.tld':{'kind':'SLAVE','master':'100.64.0.1'},'zz.tld':{'kind':'NATIVE','master':''}})
    def test_single_native_zone_empty_master(self):
        with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'6578616d706c652e746c64\tNATIVE\t\n','')):
            self.assertEqual(d.zones()['example.tld']['master'],'')
    def test_empty_inventory(self):
        with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'','')):
            self.assertEqual(d.zones(),{})
    def test_empty_metadata_column(self):
        with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'EMPTY\t\n','')):
            self.assertEqual(d.db('test').split('\t'),['EMPTY',''])
    def test_malformed_inventory_fails_closed(self):
        with patch.object(d,'db',return_value='6578616d706c652e746c64\tNATIVE'):
            with self.assertRaisesRegex(d.Blocked,'expected 3 columns'): d.zones()

class NetcupOnly(unittest.TestCase):
    def test_peer_payload_without_remote_install(self):
        import tempfile, os, json, sys
        from pathlib import Path
        if os.geteuid()!=0: self.skipTest('peer deliberately requires root')
        with tempfile.TemporaryDirectory() as tmp:
            binpath=Path(tmp)
            scripts={
                'ip': 'printf \'[{"addr_info":[{"local":"192.0.2.2"}]}]\\n\'\n',
                'dig': 'case "$*" in *ns2.agfocert.net*) echo 192.0.2.2;; *ns1.agfocert.net*) echo 192.0.2.1;; *) exit 2;; esac\n',
                'mysql': 'exit 0\n',
                'tailscale': 'echo 100.64.0.2\n',
            }
            for name, script in scripts.items():
                f=binpath/name; f.write_text('#!/bin/sh\n'+script); f.chmod(0o700)
            env=dict(os.environ,PATH=tmp+':'+os.environ['PATH'])
            cmd=[sys.executable,'-B','-','192.0.2.2','identity']
            p=subprocess.run(cmd,input=d.peer_payload(),cwd=tmp,env=env,text=True,capture_output=True)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(json.loads(p.stdout),{'role':'hetzner','tail':'100.64.0.2'})
            cmd[-2]='192.0.2.1'
            p=subprocess.run(cmd,input=d.peer_payload(),cwd=tmp,env=env,text=True,capture_output=True)
            self.assertEqual(p.returncode,1)
            self.assertIn('not the verified NS2',p.stderr)
    def test_ssh_transmits_payload_and_strict_host_check(self):
        from pathlib import Path
        import tempfile, os
        if os.geteuid()!=0: self.skipTest('key deliberately requires root ownership')
        with tempfile.TemporaryDirectory() as tmp:
            key=Path(tmp)/'key'; key.write_text('test'); key.chmod(0o600)
            with patch.object(d,'call',return_value='{"role":"hetzner"}') as c:
                self.assertEqual(d.ssh('192.0.2.2',str(key),'identity')['role'],'hetzner')
                self.assertIn('StrictHostKeyChecking=yes',c.call_args.args[0]); self.assertIn('/usr/bin/python3 -B - ',c.call_args.args[0][-1])
                self.assertNotIn('/opt/agfo-domain-manager/dns_sync.py',c.call_args.args[0][-1])
                compile(c.call_args.kwargs['payload'],'<remote>','exec')
    def test_ssh_error_class(self):
        with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess([],255,'','Host key verification failed.')):
            with self.assertRaisesRegex(d.Blocked,'Host key verification failed'): d.call(['ssh'])

class Comparison(unittest.TestCase):
    def test_differences_are_scoped_and_do_not_expose_rdata(self):
        a=[('example.tld','TXT','private-value',300,0),('example.tld','A','192.0.2.1',300,0)]
        b=[('example.tld','TXT','private-value',600,0),('example.tld','A','192.0.2.1',300,0)]
        def snapshot(rows): return dict(rrsets=d.rrset_summary(rows),digest=d.record_digest(rows),count=len(rows),served=12)
        result=d.comparison(snapshot(a),snapshot(b))
        self.assertFalse(result['stored_records_match'])
        self.assertEqual(result['different_rrsets'],1)
        self.assertEqual(result['differences'][0]['type'],'TXT')
        self.assertNotIn('private-value',str(result))
    def test_duplicate_count_and_missing(self):
        r=('example.tld','A','192.0.2.1',300,0)
        a=dict(rrsets=d.rrset_summary([r,r]),digest=d.record_digest([r,r]))
        b=dict(rrsets=d.rrset_summary([r]),digest=d.record_digest([r]))
        self.assertEqual(d.comparison(a,b)['differences'][0]['reason'],'duplicate-count')
        self.assertEqual(d.comparison(a,{'rrsets':[]})['differences'][0]['reason'],'only-on-ns1')
    def test_installer_does_not_run_full_plan_synchronously(self):
        from pathlib import Path
        script=Path(__file__).with_name('install.sh').read_text()
        self.assertNotIn('"$APP/dns_sync.py" plan',script)
        self.assertIn('systemctl start --no-block "$UNIT.service"',script)
