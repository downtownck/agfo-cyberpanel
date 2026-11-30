import json,ssl,tempfile,threading,unittest,urllib.request,urllib.error,subprocess
from pathlib import Path
from unittest.mock import patch
import panel,panel_setup,panel_ops

class PanelTest(unittest.TestCase):
 def test_https_auth_csrf_jobs(self):
  with tempfile.TemporaryDirectory() as d,patch.object(panel,'ROOT',Path(d)),patch.object(panel_ops,'both',return_value={'netcup':{'rows':[]},'hetzner':{'rows':[]}}):
   cert,key=Path(d)/'cert.pem',Path(d)/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-keyout',str(key),'-out',str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
   pw='local-test-password';salt='a'*32;cfg={'salt':salt,'password_hash':panel.password_hash(pw,salt),'hosts':[],'allow_ips':[]}
   s=panel.Server(('127.0.0.1',0),panel.Handler,cfg);base='https://127.0.0.1:'+str(s.server_port);cfg['hosts']=[base.split('//')[1]];ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key);s.socket=ctx.wrap_socket(s.socket,server_side=True);t=threading.Thread(target=s.serve_forever,daemon=True);t.start();client=ssl._create_unverified_context()
   def get(path,cookie=''):return urllib.request.urlopen(urllib.request.Request(base+path,headers={'Cookie':cookie}),context=client,timeout=5)
   def post(path,data,cookie='',csrf='',origin=None):return urllib.request.urlopen(urllib.request.Request(base+path,data=json.dumps(data).encode(),headers={'Content-Type':'application/json','Origin':origin or base,'Cookie':cookie,'X-CSRF-Token':csrf}),context=client,timeout=5)
   try:
    with get('/?utm_source=test') as r:self.assertIn(b'login',r.read())
    with self.assertRaises(urllib.error.HTTPError) as e:get('/inventory')
    self.assertEqual(e.exception.code,401)
    with self.assertRaises(urllib.error.HTTPError) as e:post('/login',{'password':'bad'})
    self.assertEqual(e.exception.code,401)
    with post('/login',{'password':pw}) as r:cookie=r.headers['Set-Cookie'].split(';')[0]
    with get('/?utm_source=test',cookie) as r:
     page=r.read();self.assertIn(b'data-tab="transfer"',page);self.assertIn('Toplu aktarım'.encode('utf-8'),page);self.assertEqual(page.count(b'data-quick='),8)
    with get('/inventory',cookie) as r:self.assertIn('netcup',json.load(r))
    csrf=next(iter(s.sessions.values()))['csrf']
    with self.assertRaises(urllib.error.HTTPError) as e:post('/plan',{'domains':'test.example.test'},cookie,'wrong')
    self.assertEqual(e.exception.code,403)
    with self.assertRaises(urllib.error.HTTPError) as e:post('/plan',{'domains':'test.example.test'},cookie,csrf,'https://evil.test')
    self.assertEqual(e.exception.code,403)
    with post('/plan',{'domains':'test.example.test','mode':'park','host':'netcup'},cookie,csrf) as r:items=json.load(r)
    with self.assertRaises(urllib.error.HTTPError) as e:post('/apply',{'items':items},cookie,csrf)
    self.assertEqual(e.exception.code,400)
    with patch.object(panel_ops,'local_role',return_value='netcup'),patch.object(panel_ops,'dispatch',return_value=[{'domain':'test.example.test','ok':True}]):
     with post('/apply',{'items':items,'confirm':'APPLY-WEB'},cookie,csrf) as r:self.assertEqual(r.status,202)
     import time
     for _ in range(50):
      with get('/jobs',cookie) as r:job=json.load(r)
      if not job['busy']:break
      time.sleep(.02)
     self.assertEqual(job['state'],'completed')
    with post('/transfer/plan',{'csv':'domain,server,source,token\nsource.test,netcup,https://source.test,'+'a'*32+'\n'},cookie,csrf) as r:self.assertNotIn(b'a'*32,r.read())
   finally:s.shutdown();s.server_close();t.join()
 def test_menu_preserves_other_links(self):
  src='<ul><li class="x"><a href="/package-runner/">Package Runner</a></li><li><a href="/other/">Other</a></li></ul>'
  new=panel_setup.menu_text(src,'https://host.test:8825/');self.assertEqual(panel_setup.strip_menu(new),src);self.assertEqual(panel_setup.menu_text(new,'https://host.test:8825/'),new)
 def test_menu_ambiguous_fails(self):
  with self.assertRaises(ValueError):panel_setup.menu_text('<a href="/package-runner/">Runner</a>','https://host.test:8825/')
 def test_plan_rejects_protected_and_unsupported(self):
  with self.assertRaises(ValueError):panel_ops.validated([{'domain':'agfo.app','mode':'park','host':'netcup'}],'netcup')
  with self.assertRaises(ValueError):panel_ops.validated([{'domain':'site.test','mode':'delete','host':'netcup'}],'netcup')

class InventoryModeTest(unittest.TestCase):
 def test_mode_only_for_verified_managed_files(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)/'public_html';root.mkdir();(root/'index.html').write_text('park')
   sp=Path(d)/'site.json';vhost=Path(d)/'vhost.conf';vhost.touch()
   from web_executor import regular_files
   sp.write_text(json.dumps({'domain':'example.test','mode':'park','files':regular_files(root)}))
   with patch.object(panel_ops.web,'state_path',return_value=sp),patch.object(panel_ops.web,'owned_paths',return_value=(root,vhost)):
    self.assertEqual(panel_ops.managed_mode('example.test'),'park')
    (root/'index.html').write_text('changed')
    self.assertIsNone(panel_ops.managed_mode('example.test'))
    sp.write_text('[]');self.assertIsNone(panel_ops.managed_mode('example.test'))
