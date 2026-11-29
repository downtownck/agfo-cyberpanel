import csv,hashlib,io,json,os,stat,tempfile,unittest,zipfile
from pathlib import Path
from transfer import *
from restore import config

M={'plugin':'1.0.1','multisite':False,'zip':True,'home_url':'https://source.test','site_url':'https://source.test','wp_version':'6.9','php_version':'8.4.1','prefix':'wp_','tables':[{'name':'wp_'+x} for x in ('options','users','posts')]}
ROW={'domain':'source.test','server':'netcup','source':'https://source.test','token':'a'*32}
class Fake:
    def fetch(self,route,params=None,file=None,checksum=False):
        if route=='manifest': return M
        if route=='files/plan': return {'plan':'abcdef123456','files':1,'packs':[{'n':0,'files':1,'bytes':3}]}
        if route=='files/pack':
            with zipfile.ZipFile(file,'w') as z: z.writestr('wp-content/test.txt',b'abc')
        else: file.write_bytes(b'SELECT 1;')
        return {'sha256':file_sha(file),'next':'end'}
class TransferTests(unittest.TestCase):
    def test_csv(self):
        text='domain,server,source,token\nsource.test,netcup,https://source.test,'+'a'*32+'\n'
        self.assertEqual(parse_csv(text),[ROW]); self.assertRaises(TransferError,parse_csv,text+text.splitlines()[1]+'\n')
    def test_source(self):
        for u in ('http://source.test','https://evil.test','https://source.test/?a=1','https://source.test:8443'):
            with self.assertRaises(TransferError): source_url(u,'source.test')
    def test_bundle_resume(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/'site'; b=export(ROW,folder,Fake()); self.assertEqual(verify_bundle(folder,b),{'files':1,'tables':3,'packs':1})
            self.assertEqual(export(ROW,folder,None),b)
            self.assertNotIn(ROW['token'],(folder/'bundle.json').read_text()); (folder/'sql-wp_options-00000.sql').write_bytes(b'corrupt')
            self.assertRaises(TransferError,verify_bundle,folder,b)
    def test_bad_zip(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'p.zip'
            for n in ('../bad','wp-content/../../bad','wp-config.php','wp-content/../evil'):
                with zipfile.ZipFile(p,'w') as z: z.writestr(n,'bad')
                self.assertRaises(TransferError,inspect_pack,p)
            with zipfile.ZipFile(p,'w') as z:
                zi=zipfile.ZipInfo('wp-content/link'); zi.create_system=3; zi.external_attr=(stat.S_IFLNK|0o777)<<16; z.writestr(zi,'/etc/passwd')
            self.assertRaises(TransferError,inspect_pack,p)
    def test_queue(self):
        with tempfile.TemporaryDirectory() as d:
            b=Batch(Path(d)/'queue'); b.run([ROW],lambda r,f: export(r,f,Fake())); self.assertEqual(b.status()[0]['state'],'exported')
            b.run([ROW],lambda r,f: export(r,f,Fake())); self.assertEqual(b.status()[0]['state'],'exported')
            self.assertNotIn(ROW['token'],(b.folder/'jobs.sqlite').read_bytes().decode('latin1'))
    def test_config(self):
        c=config(dict(M,constants={'EVIL':'something','WP_DEBUG':True}),'db','db','abc').decode(); self.assertNotIn('EVIL',c); self.assertIn("define('WP_DEBUG', false)",c)
    def test_multisite(self):
        with self.assertRaises(TransferError): validate_manifest(dict(M,multisite=True),'source.test')
    def test_missing_pack(self):
        class Bad(Fake):
            def fetch(self,route,*args,**kwargs):
                if route=='files/plan': return {'plan':'abcdef123456','files':2,'packs':[{'n':0,'files':2,'bytes':3}]}
                return super().fetch(route,*args,**kwargs)
        with tempfile.TemporaryDirectory() as d:
            self.assertRaises(TransferError,export,ROW,Path(d)/'site',Bad()); self.assertFalse((Path(d)/'site/bundle.json').exists())
if __name__=='__main__':unittest.main()
