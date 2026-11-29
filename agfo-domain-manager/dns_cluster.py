#!/usr/bin/env python3
"""Two-authority DNS plan/verification (read only, no implicit zone writes)."""
import argparse
import ipaddress
import json
import re
import subprocess
import time
from pathlib import Path
from domain_manager import domain

NS=('ns1.agfocert.net.','ns2.agfocert.net.')
PROTECTED={'agfocert.net','agfo.app','ns1.agfocert.net','ns2.agfocert.net'}

def park_zone(name, ip, ttl=300, serial=None):
    name=domain(name); ip=ipaddress.ip_address(ip)
    if name in PROTECTED: raise ValueError('Protected domain')
    if ip.version!=4 or not 60<=ttl<=86400: raise ValueError('IPv4 and TTL 60–86400 required')
    serial=int(time.time()) if serial is None else int(serial)
    if not 1<=serial<=4294967295: raise ValueError('Invalid SOA serial')
    return '\n'.join(['$ORIGIN '+name+'.','$TTL '+str(ttl),
        '@ IN SOA '+NS[0]+' hostmaster.agfocert.net. '+str(serial)+' 10800 3600 1209600 300',
        '@ IN NS '+NS[0],'@ IN NS '+NS[1],'@ IN A '+str(ip),'www IN CNAME '+name+'.',
        '@ IN MX 0 .','@ IN TXT "v=spf1 -all"','_dmarc IN TXT "v=DMARC1; p=reject"'])+'\n'

def query(server,name,kind):
    server=str(ipaddress.ip_address(server)); name=domain(name)
    if kind not in ('SOA','NS','A','AAAA','MX','TXT','CNAME'): raise ValueError('Unknown DNS query')
    p=subprocess.run(['dig','@'+server,name,kind,'+norecurse','+time=3','+tries=1','+noall','+comments','+answer'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=8)
    if p.returncode: return {'aa':False,'status':'QUERY_ERROR','records':[]}
    status=re.search(r'status:\s*([A-Z]+)',p.stdout)
    flags=re.search(r'flags:\s*([^;]+);',p.stdout)
    records=[]
    for line in p.stdout.splitlines():
        if line.startswith(';') or not line.strip():continue
        fields=line.split(None,4)
        if len(fields)==5 and fields[2]=='IN':records.append([fields[0].lower(),fields[3],fields[4]])
    return {'aa':bool(flags and 'aa' in flags.group(1).split()),'status':status.group(1) if status else 'UNKNOWN','records':sorted(records)}

def verify(name, primary, secondary, target, getter=query):
    name=domain(name); target=str(ipaddress.ip_address(target)); rows=[]
    for host,kind in [(name,'SOA'),(name,'NS'),(name,'A'),(name,'AAAA'),(name,'MX'),(name,'TXT'),('www.'+name,'CNAME')]:
        left=getter(primary,host,kind);right=getter(secondary,host,kind)
        ok=left['aa'] and right['aa'] and left['status']==right['status']=='NOERROR' and left['records']==right['records']
        if kind=='SOA':ok=ok and any(x[1]=='SOA' for x in left['records'])
        if kind=='NS':ok=ok and {x[2].lower() for x in left['records'] if x[1]=='NS'}==set(NS)
        if kind=='A' and host==name:ok=ok and {x[2] for x in left['records'] if x[1]=='A'}=={target}
        if kind=='CNAME':ok=ok and {x[2].lower() for x in left['records'] if x[1]=='CNAME'}=={name+'.'}
        if kind=='AAAA':ok=ok and not left['records'] # This preview config supports IPv4 only.
        rows.append({'name':host,'type':kind,'primary':left,'secondary':right,'match':bool(ok)})
    return {'domain':name,'checks':rows,'verified':all(x['match'] for x in rows),'scope':'authority only; registrar delegation and recursive cache not checked'}

def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='action',required=True)
    a=sub.add_parser('park-zone');a.add_argument('domain');a.add_argument('--target',required=True);a.add_argument('--confirm',required=True)
    b=sub.add_parser('verify');b.add_argument('domain');b.add_argument('--primary',required=True);b.add_argument('--secondary',required=True);b.add_argument('--target',required=True)
    args=p.parse_args()
    if args.action=='park-zone':
        if args.confirm!='NO-MAIL-PREVIEW':raise SystemExit('Confirm unused mail only for BIND preview')
        print(park_zone(args.domain,args.target),end='')
    else: print(json.dumps(verify(args.domain,args.primary,args.secondary,args.target),indent=2))
if __name__=='__main__':main()
