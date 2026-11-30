import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import dns_sync as d, domain_manager as dm, panel, panel_ops as ops, bulk, web_executor as web

class RevisionTests(unittest.TestCase):
    def snap(self,rows):
        return {'rrsets':d.rrset_summary(rows),'digest':d.record_digest(rows),'count':len(rows)}
    def test_ttl_only_and_content(self):
        a=[('x.test','A','192.0.2.1',60,0)]
        b=[('x.test','A','192.0.2.1',120,0)]
        r=d.comparison(self.snap(a),self.snap(b))['differences'][0]
        self.assertEqual(r['reason'],'ttl-only');self.assertEqual(r['ns1_only_records'][0]['rdata'],'192.0.2.1');self.assertEqual(r['ns2_only_records'][0]['ttl'],120)
        b=[('x.test','A','192.0.2.2',60,0)]
        self.assertEqual(d.comparison(self.snap(a),self.snap(b))['differences'][0]['reason'],'rdata-difference')
    def test_same_records_order(self):
        a=[('x.test','A','192.0.2.1',60,0),('x.test','A','192.0.2.2',60,0)]
        self.assertTrue(d.comparison(self.snap(a),self.snap(list(reversed(a))))['stored_records_match'])
    def test_warn_not_worker_failure(self):
        self.assertEqual(d.health([{'status':'pending-verification'}]),{'health':'warning','warnings':1,'errors':0})
        self.assertEqual(d.health([{'status':'blocked'}])['errors'],1)
        self.assertEqual(d.health([{'status':'authoritative-mismatch'}])['errors'],1)
        self.assertEqual(d.health([{'status':'secondary-soa-mismatch'}])['errors'],1)
    def test_authoritative_wire_and_ttl(self):
        a=';; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1\n;; flags: qr aa; QUERY: 1\nx.test. 60 IN A 192.0.2.1'
        b=a.replace(' 60 IN',' 120 IN')
        with patch.object(d,'call',side_effect=[a,b]):
            comp=d.probe_comparison({'differences':[{'owner':'x.test','type':'A'}]},'192.0.2.1','192.0.2.2')
            self.assertEqual(comp['wire_rdata_matched'],1);self.assertEqual(comp['wire_ttl_matched'],0)
        with patch.object(d,'call',return_value=a.replace('qr aa','qr ra')):
            with self.assertRaises(d.Blocked):d.wire_snapshot('192.0.2.1','x.test','A')
    def test_no_mail_requires_separate_dns_apply(self):
        item=dm.plan('x.test','park','netcup',mail_profile='no-mail');rr=[s for s in item['steps'] if s['action']=='no_mail_profile'][0]['records']
        self.assertEqual(rr[0],{'owner':'x.test','type':'MX','priority':0,'content':'.'});self.assertEqual(rr[1]['content'],'v=spf1 -all');self.assertIn('p=reject',rr[2]['content'])
        with self.assertRaises(ValueError):ops.validated([item],'netcup')
        with self.assertRaises(web.Blocked):web.apply_web(item,'netcup',True)
        with self.assertRaises(ValueError):dm.plan('x.test','wordpress','netcup',mail_profile='no-mail')
        self.assertEqual(bulk.parse('domain,mode,server,mail_profile\nx.test,park,netcup,no-mail\n')['valid'][0]['mail_profile'],'no-mail')
    def test_external_authority_separate_from_storage(self):
        with patch.object(ops,'dispatch',return_value=[{'domain':'agfocert.com','dns_type':'NATIVE'}]),patch.object(ops,'remote',return_value=[]),patch.object(ops,'config',return_value={}):
            row=ops.both()['netcup']['rows'][0]
            self.assertEqual(row['dns_type'],'NATIVE');self.assertEqual(row['dns_provider'],'Directnic');self.assertEqual(row['dns_authority'],'external')
    def test_two_listeners_share_state(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(panel,'ROOT',Path(tmp)):
            a=panel.Server(('127.0.0.1',0),panel.Handler,{});b=panel.Server(('127.0.0.2',0),panel.Handler,{},shared=a)
            try:
                self.assertIs(a.sessions,b.sessions);self.assertIs(a.attempts,b.attempts);self.assertIs(a.busy,b.busy);self.assertTrue(a.busy.acquire(False));self.assertFalse(b.busy.acquire(False));a.busy.release()
            finally:a.server_close();b.server_close()
    def test_dashboard_contract(self):
        s=Path(__file__).with_name('panel.html').read_text();self.assertEqual(s.count('data-quick='),8);self.assertNotIn('Hetzner DEV',s);self.assertIn('value="hetzner">Hetzner',s);self.assertIn('Netcup · Tek panel',s);self.assertIn('mail_profile',s);self.assertIn('ns1_only_records',s)
