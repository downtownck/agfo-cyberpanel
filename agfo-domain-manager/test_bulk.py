import unittest
from bulk import parse
class Bulk(unittest.TestCase):
    def test_mixed(self):
        r=parse('domain,server,mode,target\npark.test,hetzner,park,\nredirect.test,netcup,forward,https://site.test/\ninvalid,netcup,park,\npark.test,netcup,park,\n');self.assertEqual(len(r['valid']),2);self.assertEqual(len(r['errors']),2)
        self.assertEqual(r['valid'][1]['forward'],'https://site.test/')
if __name__=='__main__':unittest.main()
