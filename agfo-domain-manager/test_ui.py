import json,tempfile,threading,unittest,urllib.request,urllib.error
from pathlib import Path
from http.server import ThreadingHTTPServer
from transfer_ui import Handler
class UI(unittest.TestCase):
    def test_transfer_api(self):
        with tempfile.TemporaryDirectory() as d:
            s=ThreadingHTTPServer(('127.0.0.1',0),Handler);s.work=Path(d)/'work';s.busy=threading.Lock();t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            base='http://127.0.0.1:'+str(s.server_port); token='a'*32
            def post(path,origin,confirm=''):
                return urllib.request.urlopen(urllib.request.Request(base+path,data=json.dumps({'csv':'domain,server,source,token\nsource.test,netcup,https://source.test,'+token+'\n','confirm':confirm}).encode(),headers={'Content-Type':'application/json','Origin':origin}),timeout=5)
            try:
                with urllib.request.urlopen(base+'/') as r:self.assertIn('Toplu aktarım'.encode('utf-8'),r.read())
                with post('/transfer/plan',base) as r:self.assertNotIn(token.encode(),r.read())
                with self.assertRaises(urllib.error.HTTPError) as e:post('/transfer/plan','https://evil.test')
                self.assertEqual(e.exception.code,403)
                with self.assertRaises(urllib.error.HTTPError) as e:post('/transfer/export',base)
                self.assertEqual(e.exception.code,400)
                with urllib.request.urlopen(base+'/transfer/status') as r:self.assertEqual(json.load(r)['rows'],[])
            finally:s.shutdown();s.server_close();t.join()
if __name__=='__main__':unittest.main()
