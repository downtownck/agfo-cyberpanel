import unittest
from unittest.mock import patch

import dns_sync as d


class TXTNormalization(unittest.TestCase):
    def snapshot(self, name, txt_records, ttl=300):
        records=[
            (name,'SOA','ns1.agfocert.net hostmaster.agfocert.net 12 3600 600 604800 300'),
            (name,'NS','ns1.agfocert.net'),
            (name,'NS','ns2.agfocert.net'),
        ]+[(owner,'TXT',value) for owner,value in txt_records]
        rows='\n'.join('\t'.join([n.encode().hex(),kind,value.encode().hex(),str(ttl),'0'])
                       for n,kind,value in records)
        with patch.object(d,'db',side_effect=lambda sql: rows if sql.startswith('SELECT HEX(r.name)') else ''):
            return d.snapshot(name)

    def test_plain_quoted_and_split_long_dkim_equal(self):
        text='v=DKIM1; k=rsa; p='+'ABCdef0123456789+/'*30
        split=' '.join('"'+text[i:i+255]+'"' for i in range(0,len(text),255))
        for representation in (text,'"'+text+'"',split):
            with self.subTest(representation=representation[:35]):
                self.assertEqual(d.txt_bytes(representation),text.encode())
                self.assertEqual(d.canonical('TXT',representation),d.canonical('TXT',text))

    def test_presentation_spaces_are_not_added_to_value(self):
        self.assertEqual(d.txt_bytes('  "v=spf1 " \t "-all" \r\n'),b'v=spf1 -all')
        self.assertEqual(d.txt_bytes('"first" "second"'),b'firstsecond')
        self.assertEqual(d.txt_bytes('"" ""'),b'')

    def test_content_spaces_case_quotes_and_backslashes_preserved(self):
        self.assertEqual(d.txt_bytes('  plain text  '),b'  plain text  ')
        self.assertEqual(d.txt_bytes('"a  b"'),b'a  b')
        self.assertNotEqual(d.canonical('TXT','"a b"'),d.canonical('TXT','"ab"'))
        self.assertNotEqual(d.canonical('TXT','"ABC"'),d.canonical('TXT','"abc"'))
        self.assertEqual(d.txt_bytes(r'"a\"b\\c"'),b'a"b\\c')
        self.assertNotEqual(d.canonical('TXT',r'"a\"b"'),d.canonical('TXT','"ab"'))

    def test_dns_escapes_are_octets_not_python_escapes(self):
        self.assertEqual(d.txt_bytes(r'"\065\000\255\092\034"'),bytes([65,0,255,92,34]))
        self.assertEqual(d.txt_bytes(r'v=spf1\032-all'),b'v=spf1 -all')
        self.assertEqual(d.txt_bytes(r'"\n\t"'),b'nt')
        self.assertEqual(d.txt_bytes(r'"\0654"'),b'A4')
        self.assertEqual(d.txt_bytes(r'"\;\("'),b';(')

    def test_utf8_and_decimal_octets_are_equal(self):
        self.assertEqual(d.canonical('TXT','"ç"'),d.canonical('TXT',r'"\195\167"'))
        self.assertNotEqual(d.canonical('TXT','"ÿ"'),d.canonical('TXT',r'"\255"'))
        self.assertEqual(d.canonical('TXT',r'"\255"'),'txt:ff')

    def test_malformed_presentation_blocks_without_exposing_value(self):
        bad=['"private', '"private" trailing', 'unescaped"private', '"a""b"',
             'private\\', r'"\1"', r'"\12"', r'"\25x"', r'"\256"', r'"\999"']
        for text in bad:
            with self.subTest(text=text),self.assertRaises(d.Blocked) as cm:
                d.canonical('TXT',text)
            self.assertNotIn('private',str(cm.exception))

    def test_real_snapshot_detects_changed_data_and_ttl(self):
        a=self.snapshot('example.test',[('example.test','"v=spf1 -all"')])
        b=self.snapshot('example.test',[('example.test','"v=spf1 " "-all"')])
        self.assertTrue(d.comparison(a,b)['stored_records_match'])
        self.assertEqual(d.comparison(a,b)['differences'],[])
        c=self.snapshot('example.test',[('example.test','"v=spf1 ~all"')])
        self.assertEqual(d.comparison(a,c)['differences'][0]['reason'],'rdata-difference')
        b=self.snapshot('example.test',[('example.test','"v=spf1 " "-all"')],ttl=600)
        self.assertEqual({r['reason'] for r in d.comparison(a,b)['differences']},{'ttl-only'})

    def test_separate_records_not_concatenated_or_discarded(self):
        a=self.snapshot('example.test',[('example.test','"first"'),('example.test','"second"')])
        b=self.snapshot('example.test',[('example.test','"first" "second"')])
        self.assertFalse(d.comparison(a,b)['stored_records_match'])
        self.assertEqual(d.comparison(a,b)['differences'][0]['ns1_count'],2)
        c=self.snapshot('example.test',[('example.test','"firstsecond"'),('example.test','"first" "second"')])
        self.assertEqual(d.comparison(c,b)['differences'][0]['reason'],'duplicate-count')

    def test_authoritative_answers_use_same_normalization(self):
        header=';; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1\n;; flags: qr aa; QUERY: 1\n'
        a=header+'example.test. 300 IN TXT "v=spf1 -all"'
        b=header+'example.test. 300 IN TXT "v=spf1 " "-all"'
        with patch.object(d,'call',side_effect=[a,b]):
            result=d.probe_comparison({'differences':[{'owner':'example.test','type':'TXT'}]},'192.0.2.1','192.0.2.2')
        self.assertEqual(result['wire_rdata_matched'],1)
        self.assertEqual(result['wire_ttl_matched'],1)
        with patch.object(d,'call',return_value=header+'example.test. 300 IN TXT "invalid'):
            result=d.probe_comparison({'differences':[{'owner':'example.test','type':'TXT'}]},'192.0.2.1','192.0.2.2')
        self.assertEqual(result['wire_checked'],0)
        self.assertFalse(result['differences'][0]['wire']['verified'])

    def test_reported_owner_shapes_reconcile_without_transfer(self):
        # Synthetic values for exactly the six owner shapes reported by the
        # operator; no production key, token, or other TXT value is stored.
        records={
            'agfocert.net':[
                ('agfocert.net','v=spf1 -all'),
                ('_dmarc.agfocert.net','v=DMARC1; p=reject; sp=reject'),
                ('_domainkey.agfocert.net','o=-; t=s'),
                ('default._domainkey.agfocert.net','v=DKIM1; p='+'AbCd0123'*45)],
            'agfocert.es':[
                ('agfocert.es','v=spf1 -all'),
                ('dkim._domainkey.agfocert.es','v=DKIM1; p='+'AbCd0123'*45)]}
        primary={name:self.snapshot(name,rows) for name,rows in records.items()}
        secondary={name:self.snapshot(name,[(owner,' '.join('"'+value[i:i+100]+'"'
                    for i in range(0,len(value),100))) for owner,value in rows])
                   for name,rows in records.items()}
        for snap in secondary.values():snap.update(kind='secondary',served=12)
        def peer(_peer,_key,action,*args):
            if action=='identity':return {'role':'hetzner','tail':'100.64.0.2'}
            self.assertEqual(action,'peer-status')
            return secondary[args[0]]
        with patch.object(d,'tail_ip',return_value='100.64.0.1'), \
             patch.object(d,'zones',return_value={name:{'kind':'NATIVE'} for name in records}), \
             patch.object(d,'snapshot',side_effect=lambda name:primary[name]), \
             patch.object(d,'ssh',side_effect=peer),patch.object(d,'soa',return_value=12), \
             patch.object(d,'call') as command:
            result=d.run_sync({'peer':'192.0.2.2','key':'/unused'},apply=True)
        self.assertEqual([row['status'] for row in result['rows']],['in-sync','in-sync'])
        self.assertEqual(result['health'],'ok')
        command.assert_not_called()


if __name__=='__main__':
    unittest.main()
