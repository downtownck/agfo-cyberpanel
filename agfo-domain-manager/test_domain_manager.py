import unittest
from unittest.mock import patch
from domain_manager import batch, domain, domains, plan, render_page, target_url, inventory

class Tests(unittest.TestCase):
    def test_domains(self):
        self.assertEqual(domains('a.co, A.CO; b.com.tr'), ['a.co','b.com.tr'])
        self.assertEqual(domain('örnek.net'), 'xn--rnek-4qa.net')
        for value in ('-bad.net', 'http://a.co', 'a.co/../../etc', '127.0.0.1', 'a..com', '*.com'):
            with self.assertRaises(ValueError): domain(value)
    def test_redirect(self):
        for value in ('javascript:alert(1)', 'https://x.co\nX-Test: 1', 'https://user@x.co', 'https://x.co\\bad'):
            with self.assertRaises(ValueError): target_url(value)
        with self.assertRaises(ValueError): plan('a.co','forward','hetzner', 'https://www.a.co/')
        self.assertEqual(plan('a.co','forward','netcup','https://b.co/',302)['status'],302)
    def test_dns_roles(self):
        p=plan('a.co','park','hetzner')
        self.assertIn(('netcup','primary_dns'),[(x['host'],x['action']) for x in p['steps']])
        self.assertIn(('hetzner','secondary_dns'),[(x['host'],x['action']) for x in p['steps']])
        self.assertEqual(p['execution'],'plan_only')
    def test_delete_not_automatic(self):
        p=plan('a.co','delete','hetzner')
        self.assertIn('Blocked',p['steps'][-1]['detail'])
        self.assertEqual(p['execution'],'plan_only')
    def test_modes(self):
        for mode in ('park','site','wordpress','mail','ssl','delete','default'):
            self.assertEqual(batch({'domains':'a.co b.co','host':'netcup','mode':mode})[0]['mode'],mode)
    def test_html_escape(self):
        s=render_page(plan('a.co','default','netcup',title='<script>',body='<img onerror=bad>'))
        self.assertIn('&lt;script&gt;',s)
        self.assertNotIn('<img onerror',s)
    @patch('domain_manager.dns',return_value=['mock'])
    def test_inventory(self, mock):
        i=inventory('a.co','192.0.2.1','192.0.2.2')
        self.assertEqual(i['servers']['primary']['SOA'],['mock'])
        self.assertEqual(i['servers']['secondary']['MX'],['mock'])

if __name__=='__main__': unittest.main()
