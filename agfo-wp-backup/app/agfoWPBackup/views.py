from pathlib import Path
from datetime import datetime
import json, re, subprocess, uuid
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render, redirect
from plogical.acl import ACLManager

BACKUPS=Path('/var/backups/agfo-wordpress')
LOGS=Path('/var/lib/agfo-wpbackup/logs')
JOBS=Path('/var/lib/agfo-wpbackup/jobs')
HELPER='/usr/local/sbin/agfo-wpbackupctl'
COMPONENTS=[('files','Files'),('database','Database')]

def is_admin(request):
    uid=request.session.get('userID')
    if not uid: return False
    try:
        acl=ACLManager.loadedACL(uid)
        return bool(acl and int(acl.get('admin',0))==1)
    except Exception: return False

def valid_domain(v): return bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9]',v or ''))
def valid_id(v): return bool(re.fullmatch(r'[0-9]{8}-[0-9]{6}-[a-f0-9]{8}',v or ''))

def helper_sites():
    try:
        r=subprocess.run(['sudo','-n',HELPER,'list-sites'],capture_output=True,text=True,timeout=20)
        if r.returncode!=0: return [],(r.stdout+r.stderr).strip()
        return json.loads(r.stdout or '[]'),''
    except Exception as exc: return [],str(exc)

def manifest(path):
    try: return json.loads((path/'manifest.json').read_text())
    except Exception: return None

def human_size(n):
    v=float(n)
    for u in ['B','KB','MB','GB','TB']:
        if v<1024 or u=='TB': return f'{v:.1f} {u}'
        v/=1024

def dir_size(path):
    total=0
    try:
        for p in path.rglob('*'):
            if p.is_file(): total+=p.stat().st_size
    except Exception: pass
    return total

def job_info(domain,bid):
    safe=domain.replace('.','_'); out=[]
    for op in ('backup','restore'):
        log=LOGS/f'{op}-{safe}-{bid}.log'; ex=JOBS/f'{op}-{safe}-{bid}.exit'
        if not log.exists() and not ex.exists(): continue
        status='Running'; code=None
        if ex.exists():
            code=ex.read_text().strip(); status='Completed' if code=='0' else 'Failed'
        raw=log.read_text(errors='replace') if log.exists() else ''  # PROGRESS_PATCH
        cps=[int(x) for x in re.findall(r'PROGRESS (\d+)',raw)]
        tm=re.search(r'PROGRESS_TOTAL (\d+)',raw); pct=None; info=''
        if status=='Running' and tm and int(tm.group(1))>0 and cps:
            done=cps[-1]*10240; tot=int(tm.group(1)); pct=min(99,int(done*100/tot)); info=human_size(done)+' / '+human_size(tot)
        text='\n'.join(l for l in raw.splitlines() if 'PROGRESS' not in l)[-30000:]
        out.append({'op':op,'status':status,'code':code,'log':text,'percent':pct,'info':info})
    return out

def list_backups(domain):
    base=BACKUPS/domain; out=[]
    if not base.exists(): return out
    for p in sorted([x for x in base.iterdir() if x.is_dir()],reverse=True):
        if not valid_id(p.name): continue
        m=manifest(p)
        if m: out.append({'id':p.name,'manifest':m,'size':human_size(dir_size(p))})
    return out

def dashboard(request):
    if not is_admin(request): return HttpResponseForbidden('Administrator access required.')
    sites,error=helper_sites()
    for s in sites: s['backup_count']=len(list_backups(s['domain']))
    return render(request,'agfoWPBackup/dashboard.html',{'sites':sites,'error':error,'admin':1})

def site_detail(request,domain):
    if not is_admin(request): return HttpResponseForbidden('Administrator access required.')
    if not valid_domain(domain): return HttpResponse('Invalid domain',status=400)
    sites,_=helper_sites(); site=next((x for x in sites if x.get('domain')==domain),None)
    if not site: return HttpResponse('WordPress site not found',status=404)
    return render(request,'agfoWPBackup/site.html',{'site':site,'backups':list_backups(domain),'components':COMPONENTS,'admin':1})

def create_backup(request,domain):
    if not is_admin(request): return HttpResponseForbidden('Administrator access required.')
    if request.method!='POST': return HttpResponse('POST required',status=405)
    if not valid_domain(domain): return HttpResponse('Invalid domain',status=400)
    allowed={x[0] for x in COMPONENTS}; selected=[x for x in request.POST.getlist('components') if x in allowed]
    if not selected: return HttpResponse('Select at least one component',status=400)
    bid=datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]
    r=subprocess.run(['sudo','-n',HELPER,'queue-backup',domain,bid,','.join(selected)],capture_output=True,text=True,timeout=20)
    if r.returncode!=0: return HttpResponse(r.stdout+r.stderr,status=500,content_type='text/plain')
    return redirect(f'/wp-backup/site/{domain}/backup/{bid}/')

def backup_detail(request,domain,backup_id):
    if not is_admin(request): return HttpResponseForbidden('Administrator access required.')
    if not valid_domain(domain) or not valid_id(backup_id): return HttpResponse('Invalid request',status=400)
    p=BACKUPS/domain/backup_id
    return render(request,'agfoWPBackup/detail.html',{'domain':domain,'backup_id':backup_id,'manifest':manifest(p),'jobs':job_info(domain,backup_id),'components':COMPONENTS,'admin':1})

def restore_backup(request,domain,backup_id):
    if not is_admin(request): return HttpResponseForbidden('Administrator access required.')
    if request.method!='POST': return HttpResponse('POST required',status=405)
    if not valid_domain(domain) or not valid_id(backup_id): return HttpResponse('Invalid request',status=400)
    if request.POST.get('confirm')!='RESTORE': return HttpResponse('Type RESTORE',status=400)
    m=manifest(BACKUPS/domain/backup_id)
    if not m: return HttpResponse('Backup not found',status=404)
    available=set(m.get('components',[])); allowed={x[0] for x in COMPONENTS}; selected=[x for x in request.POST.getlist('components') if x in allowed and x in available]
    if not selected: return HttpResponse('Select at least one available component',status=400)
    r=subprocess.run(['sudo','-n',HELPER,'queue-restore',domain,backup_id,','.join(selected)],capture_output=True,text=True,timeout=20)
    if r.returncode!=0: return HttpResponse(r.stdout+r.stderr,status=500,content_type='text/plain')
    return redirect(f'/wp-backup/site/{domain}/backup/{backup_id}/')
