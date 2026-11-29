import unittest
from dns_cluster import park_zone,verify,NS
class DNS(unittest.TestCase):
    def test_zone(self):
        s=park_zone('park.test','192.0.2.7',serial=2026112901);self.assertIn('@ IN MX 0 .',s);self.assertIn('@ IN A 192.0.2.7',s)
        with self.assertRaises(ValueError):park_zone('agfocert.net','192.0.2.7')
    def test_compare(self):
        def fake(server,name,kind):
            d={'SOA':['ns1.agfocert.net. hostmaster.agfocert.net. 1 1 1 1 1'],'NS':list(NS),'A':['192.0.2.7'],'AAAA':[],'MX':['0 .'],'TXT':['"v=spf1 -all"'],'CNAME':['park.test.']}
            return {'aa':True,'status':'NOERROR','records':[[name+'.',kind,i] for i in d[kind]]}
        self.assertTrue(verify('park.test','192.0.2.1','192.0.2.2','192.0.2.7',fake)['verified'])
        def bad(server,name,kind):
            r=fake(server,name,kind)
            if server=='192.0.2.2':r['aa']=False
            return r
        self.assertFalse(verify('park.test','192.0.2.1','192.0.2.2','192.0.2.7',bad)['verified'])
if __name__=='__main__':unittest.main()
