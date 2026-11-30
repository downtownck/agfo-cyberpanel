#!/usr/bin/env python3
"""AGFO Domain Manager: primary-driven, narrowly scoped DNS reconciliation."""
import argparse
from collections import defaultdict, Counter
import datetime
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path
from domain_manager import domain

ROOT=Path('/var/lib/agfo/domain-manager')
NS={'ns1.agfocert.net','ns2.agfocert.net'}
EXTERNAL_DNS={'agfocert.com':'Directnic'}
RETRY_SECONDS=900
DNSSEC={'DNSKEY','RRSIG','NSEC','NSEC3','NSEC3PARAM','CDNSKEY','CDS'}
class Blocked(Exception): pass
class NotificationPending(Blocked): pass

def call(args, timeout=15, env=None, payload=None):
    try:
        p=subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout, env=env, input=payload, shell=False)
    except (OSError,subprocess.TimeoutExpired): raise Blocked('command unavailable or timeout: '+Path(args[0]).name)
    if p.returncode:
        if Path(args[0]).name=='ssh':
            # Only expose known non-secret SSH error classes or our own safe peer errors.
            err=p.stderr or ''
            for reason in ('Host key verification failed','Permission denied','Connection refused','Connection timed out','No route to host','REMOTE HOST IDENTIFICATION HAS CHANGED'):
                if reason.lower() in err.lower(): raise Blocked('SSH: '+reason)
            for line in err.splitlines():
                if line.startswith('DNS peer blocked: '): raise Blocked(line[:240])
            raise Blocked('SSH peer command failed (exit '+str(p.returncode)+')')
        raise Blocked('command failed: '+Path(args[0]).name)
    # MySQL batch output is TSV; trailing tabs encode empty final columns.
    return p.stdout.rstrip("\r\n")

def db(sql):
    args=['mysql','--no-defaults','-uroot','--batch','--skip-column-names','--raw','cyberpanel','-e',sql]
    env=os.environ.copy(); env.pop('MYSQL_PWD',None)
    try: return call(args,env=env)
    except Blocked:
        p=Path('/etc/cyberpanel/mysqlPassword')
        if not p.is_file(): raise Blocked('CyberPanel DB credentials unavailable')
        env['MYSQL_PWD']=p.read_text().splitlines()[0].strip()
        return call(args,env=env)

def atom(s): return s.strip().rstrip('.').lower()
def unhex(s): return bytes.fromhex(s).decode('utf-8')

def sync_event(progress, name, step, state, message):
    """Send bounded operation details; never include command/configuration values."""
    if progress is not None:
        progress({'domain':name,'step':step,'state':state,'message':message[:300]})

def sync_step(progress, name, step, started, completed, operation):
    sync_event(progress,name,step,'running',started)
    try:
        result=operation()
    except (Blocked,OSError,ValueError,KeyError,IndexError) as exc:
        detail=str(exc) if isinstance(exc,Blocked) else type(exc).__name__
        sync_event(progress,name,step,'failed',detail)
        raise
    sync_event(progress,name,step,'completed',completed)
    return result

def publish_zone(name, primary=None, expected_serial=None, progress=None):
    """Clear this zone's cached answers before queueing a primary NOTIFY.

    A successful NOTIFY only acknowledges the queue. Callers must still
    verify the secondary separately and must provision primary mode/kind.
    If purge fails, never announce potentially stale primary answers.
    """
    name=domain(name)
    if primary is not None or expected_serial is not None:
        if primary is None or type(expected_serial) is not int or not 0<=expected_serial<=4294967295:
            raise Blocked('Primary notification verification arguments are incomplete')
        primary=str(ipaddress.IPv4Address(primary))
    sync_step(progress,name,'purge','Birincil önbelleği temizleniyor.',
              'Birincil önbelleği temizlendi.',lambda:call(['pdns_control','purge',name+'$']))
    if primary is not None and soa(primary,name)!=expected_serial:
        sync_event(progress,name,'notify','skipped','Birincil SOA doğrulanamadığı için bildirim gönderilmedi.')
        raise Blocked('Primary authoritative SOA differs after cache purge; notification not sent')
    try:
        sync_step(progress,name,'notify','Hetzner için bildirim gönderiliyor.',
                  'Bildirim PowerDNS kuyruğuna alındı.',lambda:call(['pdns_control','notify',name]))
    except Blocked as exc:
        raise NotificationPending('NOTIFY could not be queued after cache purge') from exc

def txt_bytes(text):
    """Return the concatenated octets of ONE TXT RR, never of an RRset.

    PowerDNS SQL storage accepts plain text and quoted character-strings;
    AXFR/dig can quote and split the same value differently. Decode DNS
    escapes (not shell/Python escapes), retaining case and in-string spaces.
    RFC 6376 section 3.6.2.2 and RFC 7208 section 3.3 concatenate chunks
    without adding spaces. PowerDNS also permits a stored chunk over 255
    octets and splits it on the wire, so do not reject it here.

    An invalid/ambiguous presentation raises Blocked. Never guess by deleting
    every quote or collapsing whitespace, which could hide a real change.
    """
    if not isinstance(text, str): raise Blocked('invalid TXT presentation')
    whitespace=' \t\r\n'
    first=len(text)-len(text.lstrip(whitespace))
    quoted=first<len(text) and text[first]=='"'
    index=first if quoted else 0
    result=bytearray()

    def character(pos):
        char=text[pos]
        if char!='\\': return char.encode('utf-8'),pos+1
        pos+=1
        if pos==len(text): raise Blocked('invalid TXT escape')
        char=text[pos]
        if char in '0123456789':
            number=text[pos:pos+3]
            if len(number)!=3 or any(c not in '0123456789' for c in number) or int(number)>255:
                raise Blocked('invalid TXT decimal escape')
            return bytes([int(number)]),pos+3
        return char.encode('utf-8'),pos+1

    if not quoted:
        # An unquoted SQL field is one plain value: spaces are significant.
        while index<len(text):
            if text[index]=='"': raise Blocked('invalid TXT quote')
            value,index=character(index);result.extend(value)
        return bytes(result)

    while index<len(text):
        if text[index]!='"': raise Blocked('invalid TXT presentation')
        index+=1
        while index<len(text) and text[index]!='"':
            value,index=character(index);result.extend(value)
        if index==len(text): raise Blocked('unterminated TXT string')
        index+=1
        if index<len(text) and text[index] not in whitespace:
            raise Blocked('invalid TXT string separator')
        while index<len(text) and text[index] in whitespace:index+=1
    return bytes(result)

def canonical(kind, text):
    # Hex is an unambiguous, JSON-safe comparison value even for non-UTF8 TXT
    # octets. The same path is used for SQL snapshots and direct dig answers.
    if kind=='TXT': return 'txt:'+txt_bytes(text).hex()
    if kind in ('NS','CNAME','PTR','DNAME'): return atom(text)
    if kind=='SOA':
        p=text.split();
        if len(p)!=7 or not all(x.isdigit() for x in p[2:]): raise Blocked('invalid SOA')
        return ' '.join([atom(p[0]),atom(p[1])]+[str(int(x)) for x in p[2:]])
    if kind=='MX': return atom(text)
    if kind=='SRV':
        p=text.split(); return ' '.join(p[:-1]+[atom(p[-1])])
    if kind in ('A','AAAA'): return str(ipaddress.ip_address(text))
    return text

def zones():
    result={}
    for line in db('SELECT HEX(name),type,HEX(COALESCE(master,\'\')) FROM domains ORDER BY name').splitlines():
        x=line.split('\t')
        if len(x)!=3: raise Blocked('invalid DNS zone inventory row (expected 3 columns)')
        name=unhex(x[0]);
        try: name=domain(name)
        except ValueError: continue
        if name in result: raise Blocked('duplicate DNS zone')
        result[name]={'kind':x[1].upper(),'master':unhex(x[2])}
    return result

def snapshot(name):
    name=domain(name); where="d.name='"+name+"'"
    rows=[]; names=set(); serial=None; signed=False
    sql='SELECT HEX(r.name),r.type,HEX(r.content),r.ttl,COALESCE(r.prio,0) FROM records r JOIN domains d ON r.domain_id=d.id WHERE '+where+' AND COALESCE(r.disabled,0)=0 AND r.type IS NOT NULL AND r.type<>\'\''
    for line in db(sql).splitlines():
        n,t,v,ttl,prio=line.split('\t'); n=atom(unhex(n)); t=t.upper()
        if not t: continue
        v=canonical(t,unhex(v))
        if t in DNSSEC: signed=True
        if t=='NS' and n==name: names.add(v)
        if t=='SOA' and n==name:
            if serial is not None: raise Blocked('multiple apex SOA records')
            serial=int(v.split()[2]);
            if not 0<=serial<=4294967295: raise Blocked('invalid serial')
        rows.append((n,t,v,int(ttl),int(prio) if t in ('MX','SRV') else 0))
    meta={}
    for line in db('SELECT m.kind,HEX(m.content) FROM domainmetadata m JOIN domains d ON m.domain_id=d.id WHERE '+where).splitlines():
        k,v=line.split('\t'); meta.setdefault(k,[]).append(unhex(v))
    if 'PRESIGNED' in meta or 'NSEC3PARAM' in meta: signed=True
    if db("SHOW TABLES LIKE 'cryptokeys'"):
        if db('SELECT k.id FROM cryptokeys k JOIN domains d ON k.domain_id=d.id WHERE '+where+' LIMIT 1'): signed=True
    return {'serial':serial,'ns':sorted(names),'digest':record_digest(rows),'count':len(rows),'rrsets':rrset_summary(rows),'signed':signed,'meta':meta}

def record_digest(rows):
    return hashlib.sha256(json.dumps(sorted(rows),ensure_ascii=False).encode()).hexdigest()

def record_view(row, copies):
    # A/AAAA and named DNS RDATA can be shown directly. TXT/unknown RDATA can
    # include private verification values in a local zone: use a fingerprint.
    _,kind,value,ttl,prio=row
    public_types={'A','AAAA','NS','CNAME','PTR','DNAME','MX','SRV','SOA','CAA'}
    return {'rdata':value if kind in public_types else 'sha256:'+hashlib.sha256(value.encode()).hexdigest(),
            'ttl':ttl,'priority':prio,'copies':copies}

def rrset_summary(rows):
    groups=defaultdict(list)
    for row in rows: groups[(row[0],row[1])].append(row)
    return [{'owner':owner,'type':kind,'count':len(items),'unique':len(set(items)),
             'ttls':sorted(set(r[3] for r in items)), 'digest':record_digest(items),
             'unique_digest':record_digest(set(items)),
             'rdata_digest':record_digest(set((r[0],r[1],r[2],r[4]) for r in items)),
             'rdata_counts_digest':record_digest((r[0],r[1],r[2],r[4]) for r in items),
             'records':[record_view(r,c) for r,c in sorted(Counter(items).items())]}
            for (owner,kind),items in sorted(groups.items())]

def record_delta(x,y):
    left={(r['rdata'],r['ttl'],r['priority']):r for r in (x or {}).get('records',[])}
    right={(r['rdata'],r['ttl'],r['priority']):r for r in (y or {}).get('records',[])}
    def only(a,b):
        out=[]
        for k,r in sorted(a.items()):
            n=r['copies']-b.get(k,{}).get('copies',0)
            if n>0:out.append(dict(r,copies=n))
        return out
    return only(left,right),only(right,left)

def comparison(a,b):
    left={(r['owner'],r['type']):r for r in a.get('rrsets',[])}
    right={(r['owner'],r['type']):r for r in b.get('rrsets',[])}
    diffs=[]
    for key in sorted(left.keys()|right.keys()):
        x,y=left.get(key),right.get(key)
        if x and y and x['digest']==y['digest']: continue
        reason=('only-on-ns1' if y is None else 'only-on-ns2' if x is None else
                'duplicate-count' if x['unique_digest']==y['unique_digest'] else
                ('ttl-only' if x.get('rdata_counts_digest')==y.get('rdata_counts_digest') else 'ttl-and-duplicate-count') if x.get('rdata_digest') and x['rdata_digest']==y.get('rdata_digest') else 'rdata-difference')
        l,r=record_delta(x,y)
        diffs.append({'owner':key[0],'type':key[1],'reason':reason,
                      'ns1_count':x['count'] if x else 0,'ns2_count':y['count'] if y else 0,
                      'ns1_ttls':x['ttls'] if x else [],'ns2_ttls':y['ttls'] if y else [],
                      'ns1_only_records':l,'ns2_only_records':r})
    return {'stored_records_match':a.get('digest')==b.get('digest') and b.get('digest') is not None,
            'ns1_record_count':a.get('count'),'ns2_record_count':b.get('count'),
            'ns2_tail_serial':b.get('served'),'different_rrsets':len(diffs),'differences':diffs}

def wire_snapshot(ip,owner,kind):
    # Authoritative response, not a recursive or cached resolver answer.
    # Owner/type are constrained before passing them to dig.
    if not re.fullmatch(r'[a-z0-9_*][a-z0-9_.*-]{0,252}',owner) or not re.fullmatch(r'[A-Z][A-Z0-9]{0,15}',kind):
        raise Blocked('unsupported wire query')
    ip=str(ipaddress.IPv4Address(ip))
    out=call(['dig','@'+ip,'-q',owner,'-t',kind,'+norecurse','+time=2','+tries=1','+noall','+comments','+answer'],timeout=5)
    flags=re.search(r'flags:([^;]*);',out); status=re.search(r'status: ([A-Z]+)',out)
    if not flags or 'aa' not in flags.group(1).split() or 'tc' in flags.group(1).split() or not status or status.group(1) not in ('NOERROR','NXDOMAIN'):
        raise Blocked('non-authoritative or incomplete DNS answer')
    data=[]
    for line in out.splitlines():
        if not line.strip() or line.startswith(';'): continue
        p=line.split(None,4)
        if len(p)!=5 or p[2]!='IN' or not p[1].isdigit():raise Blocked('unsupported DNS answer format')
        name,t,content=atom(p[0]),p[3].upper(),p[4]
        if t=='MX':
            v=content.split(); content=v[0]+' '+atom(v[1]) if len(v)==2 else content
        else:content=canonical(t,content)
        data.append((name,t,content,int(p[1])))
    return status.group(1),data

def probe_comparison(comp,primary,secondary,limit=20):
    checked=matched=ttl_matches=0
    for diff in comp['differences'][:limit]:
        try:
            a,ar=wire_snapshot(primary,diff['owner'],diff['type']); b,br=wire_snapshot(secondary,diff['owner'],diff['type'])
            same=a==b and sorted(set(r[:3] for r in ar))==sorted(set(r[:3] for r in br))
            ttl_same=same and sorted(set(ar))==sorted(set(br))
            diff['wire']={'ns1_status':a,'ns2_status':b,'rdata_equal':same,'ttl_equal':ttl_same,'ns1_ttls':sorted(set(r[3] for r in ar)),'ns2_ttls':sorted(set(r[3] for r in br))}
            checked+=1;matched+=int(same);ttl_matches+=int(ttl_same)
        except (Blocked,ValueError,IndexError):diff['wire']={'verified':False,'reason':'Authoritative comparison unavailable'}
    comp.update(wire_checked=checked,wire_rdata_matched=matched,wire_ttl_matched=ttl_matches,wire_total=len(comp['differences']),wire_scope='NS1 Tailscale / NS2 public; differing RRsets only')
    return comp

def mismatch_fingerprint(a,b):
    return hashlib.sha256(json.dumps([a.get('digest'),b.get('digest'),b.get('served')]).encode()).hexdigest()

def health(rows):
    warnings=sum(r['status']=='pending-verification' or bool(r.get('notification_warning')) for r in rows)
    errors=sum(r['status'] not in ('excluded','in-sync','create','retrieve','pending-verification') for r in rows)
    return {'health':'error' if errors else 'warning' if warnings else 'ok','warnings':warnings,'errors':errors}

def public(s): return {k:v for k,v in s.items() if k!='meta'}
def tail_ip():
    ip=str(ipaddress.IPv4Address(call(['tailscale','ip','-4']).splitlines()[0]));
    if ipaddress.IPv4Address(ip) not in ipaddress.IPv4Network('100.64.0.0/10'): raise Blocked('unexpected Tailscale IP')
    return ip

def serial_cmp(a,b):
    diff=(a-b)%2**32
    return 0 if diff==0 else (1 if diff<2**31 else -1)

def eligible(s): return s['serial'] is not None and set(s['ns'])==NS and not s['signed']

def soa(ip,name):
    out=call(['dig','@'+ip,name,'SOA','+norecurse','+time=2','+tries=1','+noall','+comments','+answer'])
    if not re.search(r'flags:[^;]*\baa\b',out) or 'status: NOERROR' not in out: return None
    for l in out.splitlines():
        p=l.split()
        if len(p)==11 and atom(p[0])==name and p[3]=='SOA': return int(p[6])
    return None

def axfr(primary,name,expected):
    out=call(['dig','@'+primary,name,'AXFR','+tcp','+time=5','+tries=1','+noall','+answer'],timeout=25)
    rr=[l.split(None,4) for l in out.splitlines() if l.strip() and not l.startswith(';')]
    if len(rr)<3 or any(len(x)!=5 for x in rr): raise Blocked('AXFR refused or incomplete')
    first,last=rr[0],rr[-1]
    if first[3]!='SOA' or last[3]!='SOA' or first!=last or atom(first[0])!=name or int(first[4].split()[2])!=expected: raise Blocked('AXFR SOA mismatch')
    ns={atom(x[4]) for x in rr if atom(x[0])==name and x[3]=='NS'}
    if ns!=NS: raise Blocked('AXFR NS mismatch')
    return True

def source_check(primary):
    ip=str(ipaddress.IPv4Address(primary));
    if ipaddress.IPv4Address(ip) not in ipaddress.IPv4Network('100.64.0.0/10') or ip==tail_ip(): raise Blocked('invalid primary peer')
    return ip

def remote_status(name, primary):
    primary=source_check(primary); name=domain(name); z=zones().get(name)
    if z is None: return {'kind':'missing'}
    if z['kind'] not in ('SLAVE','SECONDARY'): return {'kind':'conflict'}
    if primary not in re.split(r'[,;\s]+',z['master']): return {'kind':'other-primary'}
    s=snapshot(name); return dict(public(s),kind='secondary',served=soa(tail_ip(),name))

def remote_apply(name,primary,expected,digest):
    primary=source_check(primary); name=domain(name); expected=int(expected)
    if not re.fullmatch(r'[0-9a-f]{64}',digest) or not 0<=expected<=4294967295: raise Blocked('invalid serial')
    s=remote_status(name,primary)
    if s['kind'] not in ('missing','secondary'): raise Blocked('secondary conflict; no changes')
    if s.get('signed'): raise Blocked('signed zone excluded')
    if s.get('serial') is not None and serial_cmp(expected,s['serial'])<0: raise Blocked('secondary serial ahead or ambiguous')
    axfr(primary,name,expected) # Read-only precondition before any secondary mutation.
    if s['kind']=='missing':
        call(['pdnsutil','create-secondary-zone',name,primary])
        if remote_status(name,primary)['kind']!='secondary': raise Blocked('secondary creation not verified')
        call(['pdns_control','rediscover'])
    call(['pdns_control','retrieve',name,primary]);
    for _ in range(6):
        time.sleep(2); call(['pdns_control','purge',name+'$']); s=remote_status(name,primary)
        if s.get('served')==expected and s.get('serial')==expected and s.get('digest')==digest: return s
    return s

def peer_entry(peer, action, *args):
    """Stateless secondary worker. No installation or config required on NS2."""
    if os.geteuid()!=0: raise Blocked('peer requires root')
    peer=str(ipaddress.IPv4Address(peer))
    local={a['local'] for i in json.loads(call(['ip','-j','-4','addr'])) for a in i.get('addr_info',[])}
    ns2=call(['dig','+short','+time=3','+tries=1','ns2.agfocert.net','A']).splitlines()
    ns1=call(['dig','+short','+time=3','+tries=1','ns1.agfocert.net','A']).splitlines()
    if peer not in local or not set(ns2).intersection(local) or set(ns1).intersection(local):
        raise Blocked('peer is not the verified NS2 server')
    if action=='identity' and not args:
        zones()  # Verify existing DB access and schema before enabling timer.
        return {'role':'hetzner','tail':tail_ip()}
    if action=='peer-status' and len(args)==2: return remote_status(*args)
    if action=='peer-apply' and len(args)==4:
        fd=os.open('/run/lock/agfo-domain-manager-dns-peer.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return remote_apply(*args)
    raise Blocked('invalid peer action or arguments')

def peer_payload():
    # Send only the installed, trusted local source modules over verified SSH.
    # Loading under a non-main name prevents the regular CLI from running.
    folder=Path(__file__).resolve().parent
    domain_code=(folder/'domain_manager.py').read_text(encoding='utf-8')
    dns_code=(folder/'dns_sync.py').read_text(encoding='utf-8')
    return ("import sys, types, json, os\n"
            "os.umask(0o077)\n"
            "for name, source in (('domain_manager', " + repr(domain_code) + "), ('agfo_dns_peer', " + repr(dns_code) + ")):\n"
            "    mod=types.ModuleType(name); sys.modules[name]=mod\n"
            "    exec(compile(source, name, 'exec'), mod.__dict__)\n"
            "try:\n"
            "    print(json.dumps(mod.peer_entry(*sys.argv[1:])))\n"
            "except (mod.Blocked, OSError, ValueError, KeyError, IndexError) as e:\n"
            "    print('DNS peer blocked: '+(str(e) if isinstance(e,mod.Blocked) else type(e).__name__),file=sys.stderr); sys.exit(1)\n")

def ssh(peer,key,action,*args):
    # Imported only on the Netcup caller; the stateless peer payload needs no
    # transport module or persistent application on Hetzner.
    import ssh_transport
    peer=str(ipaddress.IPv4Address(peer)); key=Path(key)
    if action not in ('identity','peer-status','peer-apply'): raise Blocked('invalid peer action')
    try:
        out=ssh_transport.run_python(peer_payload(),100,root=ROOT,
                                     arguments=(peer,action)+args,peer=peer,key=key)
    except ssh_transport.TransportError as exc:
        raise Blocked(str(exc)[:300]) from exc
    except (ValueError,OSError) as exc:
        raise Blocked('Hetzner Tailscale SSH bağlantısı doğrulanamadı') from exc
    try: return json.loads(out)
    except ValueError: raise Blocked('invalid peer response')

def write_json(path,obj,mode=0o600):
    path=Path(path); tmp=path.with_suffix('.tmp');
    fd=os.open(str(tmp),os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,'w') as f: json.dump(obj,f,ensure_ascii=False,indent=2); f.write('\n')
    os.chmod(tmp,mode); os.replace(tmp,path)

def decision(a,b):
    if not eligible(a): return 'excluded'
    if b['kind'] not in ('missing','secondary'): return b['kind']
    if b.get('signed'): return 'signed-secondary'
    if b.get('serial') is not None and serial_cmp(a['serial'],b['serial'])<0: return 'secondary-ahead'
    if b.get('digest')==a['digest'] and b.get('served')==a['serial']: return 'in-sync'
    return 'create' if b['kind']=='missing' else 'retrieve'

def run_sync(cfg,apply=False,progress=None,force=False):
    if force and not apply:
        raise Blocked('Forced reconciliation requires the explicit apply operation')
    primary=tail_ip(); peer=cfg['peer']; key=cfg['key']; local=zones(); remote=ssh(peer,key,'identity')
    if remote.get('role')!='hetzner' or remote.get('tail')==primary: raise Blocked('wrong peer role')
    peer_tail=source_check(remote['tail']); results=[]
    previous={}
    if apply:
        try: previous={r['domain']:r for r in json.loads((ROOT/'dns-status.json').read_text()).get('rows',[])}
        except (OSError,ValueError,KeyError,TypeError): pass
    external=dict(EXTERNAL_DNS); external.update(cfg.get('external_dns',{}))
    for name,z in local.items():
        if z['kind'] not in ('NATIVE','MASTER','PRIMARY'): continue
        row={'domain':name}; results.append(row)
        step_results=set();running_steps=set()
        def zone_progress(event):
            if event['state']=='running':running_steps.add(event['step'])
            if event['state'] in ('completed','failed','skipped'):
                step_results.add(event['step']);running_steps.discard(event['step'])
            if progress is not None:progress(event)
        try:
            if name in external:
                row.update(status='excluded',reason='External authority: '+str(external[name]),local_zone_type=z['kind']); continue
            a=snapshot(name); row['primary_serial']=a['serial'];
            if not eligible(a):
                row['status']='excluded'; row['reason']='missing SOA' if a['serial'] is None else 'DNSSEC zone' if a['signed'] else 'apex NS pair differs'; row['apex_ns']=a['ns']; continue
            b=ssh(peer,key,'peer-status',name,primary); row['secondary_serial']=b.get('serial'); action=decision(a,b); row['status']=action
            if action=='in-sync' and not force:
                row['public_secondary_ok']=soa(peer,name)==a['serial']
                if not row['public_secondary_ok']: row['status']='public-ns2-check-failed'
                continue
            previously_equal=action=='in-sync'
            if previously_equal and force:action='retrieve';row['status']=action
            if action=='retrieve' and not previously_equal: row['comparison']=comparison(a,b)
            if action not in ('create','retrieve') or not apply: continue
            if action=='retrieve' and not force:
                fingerprint=mismatch_fingerprint(a,b); old=previous.get(name,{})
                if old.get('mismatch_fingerprint')==fingerprint and time.time()-old.get('last_attempt',0)<RETRY_SECONDS:
                    row.update(status='pending-verification',reason='Stored records differ; retry cooldown (15 min)',mismatch_fingerprint=fingerprint,last_attempt=old['last_attempt'])
                    continue
            if soa(primary,name)!=a['serial']:
                sync_step(zone_progress,name,'purge','Birincil önbelleği temizleniyor.',
                          'Birincil önbelleği temizlendi.',lambda:call(['pdns_control','purge',name+'$']))
                if soa(primary,name)!=a['serial']: raise Blocked('primary not authoritative or cache stale')
            meta=a['meta']; allowed=meta.get('ALLOW-AXFR-FROM',[])
            if meta.get('TSIG-ALLOW-AXFR'): raise Blocked('TSIG zone requires manual review')
            if peer_tail not in allowed and peer_tail+'/32' not in allowed:
                if not cfg.get('auto_acl',False): raise Blocked('AXFR permission missing; auto_acl disabled')
                # Append only a single exact peer; retain all other ACLs. Save prior values.
                log=ROOT/'acl-history.jsonl'
                with log.open('a') as f: f.write(json.dumps({'domain':name,'before':allowed,'added':peer_tail,'at':time.time()})+'\n')
                call(['pdnsutil','add-meta',name,'ALLOW-AXFR-FROM',peer_tail]);
                if peer_tail not in snapshot(name)['meta'].get('ALLOW-AXFR-FROM',[]): raise Blocked('AXFR permission not verified')
            latest=snapshot(name)
            if latest['digest']!=a['digest']: raise Blocked('primary changed during reconciliation; retry')
            # Purge even for equal SOA serials; CyberPanel can edit records
            # without bumping it. PRIMARY/MASTER zones can also notify. Legacy
            # NATIVE zones retain explicit AXFR reconciliation, without being
            # silently converted or reported as notification-capable.
            if z['kind'] in ('PRIMARY','MASTER'):
                try:
                    publish_zone(name,primary=primary,expected_serial=a['serial'],progress=zone_progress)
                    row['notification_queued']=True
                except NotificationPending:
                    # Publication is an acceleration, not a dependency of the
                    # existing explicit transfer path. A failed purge or SOA
                    # check still blocks; only a queue failure can fall back.
                    row.update(notification_queued=False,
                               notification_warning='NOTIFY could not be queued; explicit transfer reconciliation used',
                               reason='Notification unavailable; explicit transfer verification follows')
            else:
                sync_step(zone_progress,name,'purge','Birincil önbelleği temizleniyor.',
                          'Birincil önbelleği temizlendi.',lambda:call(['pdns_control','purge',name+'$']))
                sync_event(zone_progress,name,'notify','skipped','Mevcut NATIVE bölge doğrudan aktarım ile eşitlenecek.')
            b=sync_step(zone_progress,name,'retrieve','Hetzner üzerinde bölge aktarımı çalışıyor.',
                        'Hetzner aktarım isteği tamamlandı.',
                        lambda:ssh(peer,key,'peer-apply',name,primary,a['serial'],a['digest']))
            row['secondary_serial']=b.get('serial')
            sync_event(zone_progress,name,'soa_compare','running','NS1 ve NS2 seri numaraları ve kayıtları karşılaştırılıyor.')
            final=snapshot(name)
            if final['digest']==a['digest'] and b.get('digest')==a['digest'] and b.get('served')==a['serial']:
                row.pop('comparison',None); row['status']='in-sync' if soa(peer,name)==a['serial'] else 'public-ns2-check-failed'
                if row['status']=='in-sync' and row.get('notification_warning'):
                    row['reason']='NOTIFY unavailable; explicit transfer and NS2 verification completed'
            else:
                row['status']='pending-verification'; row['comparison']=comparison(final,b)
                row['reason']='primary changed during transfer' if final['digest']!=a['digest'] else 'stored records differ' if b.get('digest')!=a['digest'] else 'secondary authoritative SOA differs'
                row.update(mismatch_fingerprint=mismatch_fingerprint(final,b),last_attempt=time.time())
            sync_event(zone_progress,name,'soa_compare','completed' if row['status']=='in-sync' else 'failed',
                       'NS1 ve NS2 eşleşiyor.' if row['status']=='in-sync' else row.get('reason','Yetkili NS2 SOA doğrulaması başarısız.'))
        except (Blocked,ValueError,IndexError,KeyError) as e:
            row['status']='blocked'; row['reason']=str(e) if isinstance(e,Blocked) else 'invalid data or unsupported record'
            sync_event(zone_progress,name,'zone','failed',row['reason'])
        finally:
            if apply and progress is not None:
                for step in ('purge','notify','retrieve','soa_compare'):
                    if step not in step_results:
                        sync_event(zone_progress,name,step,'failed' if step in running_steps else 'skipped',
                                   row.get('reason','Bu işlem için adım çalıştırılmadı.'))
    for row in results:
        if row.get('comparison'):
            c=probe_comparison(row['comparison'],primary,peer)
            if c['wire_checked']>c['wire_rdata_matched']:
                row['status']='authoritative-mismatch';row['reason']='Confirmed difference in direct authoritative answers'
            elif row['status']=='pending-verification' and c.get('ns2_tail_serial')!=row.get('primary_serial'):
                row['status']='secondary-soa-mismatch';row['reason']='Secondary authoritative SOA differs'
    return {'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'apply':apply,'rows':results,**health(results)}

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('action',choices=['identity','peer-status','peer-apply','plan','sync','status']); p.add_argument('args',nargs='*'); a=p.parse_args()
    if os.geteuid()!=0: raise Blocked('root required')
    if a.action=='status': print((ROOT/'dns-status.json').read_text()); return
    cfg=json.loads((ROOT/'config.json').read_text()); role=cfg['role']
    if a.action=='identity': print(json.dumps({'role':role,'tail':tail_ip()})); return
    if a.action.startswith('peer-'):
        if role!='hetzner': raise Blocked('peer action requires Hetzner')
        if a.action=='peer-status' and len(a.args)==2: out=remote_status(*a.args)
        elif a.action=='peer-apply' and len(a.args)==4:
            with (ROOT/'peer.lock').open('a') as f:
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB); out=remote_apply(*a.args)
        else: raise Blocked('invalid peer arguments')
        print(json.dumps(out)); return
    if role!='netcup': raise Blocked('primary operation requires Netcup')
    with (ROOT/'dns.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        result=run_sync(cfg,a.action=='sync'); write_json(ROOT/'dns-status.json',result,0o600)
        # Persist the complete details privately, emit only status summary to journal.
        print(json.dumps(result if a.action=='plan' else {**result,'rows':[{k:v for k,v in r.items() if k not in ('comparison','mismatch_fingerprint')} for r in result['rows']]},indent=2))
        if result['errors']: sys.exit(2)
if __name__=='__main__':
    os.umask(0o077)
    try: main()
    except (Blocked,OSError,ValueError,KeyError) as e:
        print('DNS Sync blocked: '+(str(e) if isinstance(e,Blocked) else type(e).__name__),file=sys.stderr); sys.exit(1)
