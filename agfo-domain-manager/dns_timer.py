#!/usr/bin/env python3
"""Render and verify this tool's 15-minute DNS timer; never modify systemd."""
import json
import os
import re
import subprocess
import sys

UNIT='agfo-domain-manager-dns.timer'
SERVICE='agfo-domain-manager-dns.service'
FRAGMENT='/etc/systemd/system/'+UNIT


def render_timer():
    return '''[Unit]
Description=AGFO Domain Manager DNS reconciliation timer
[Timer]
OnBootSec=15min
OnUnitInactiveSec=15min
AccuracySec=10s
RandomizedDelaySec=0
Unit=agfo-domain-manager-dns.service
[Install]
WantedBy=timers.target
'''


def _run(*argv):
    env=dict(os.environ,LC_ALL='C',SYSTEMD_COLORS='0')
    return subprocess.run(argv,check=True,capture_output=True,text=True,
                          timeout=10,env=env).stdout


def _duration_is(value,seconds):
    # systemctl's human timespan and raw microsecond renderings only. This
    # verifier intentionally is not a general systemd time expression parser.
    accepted={str(seconds)+'s',str(seconds*1000000)+'us',str(seconds*1000000)}
    if seconds==900:accepted.add('15min')
    if seconds==0:accepted.add('0')
    return value.strip() in accepted


def verify_schedule(run=None):
    """Check PID 1's loaded schedule after the caller's daemon-reload.

    Drop-ins can add timers instead of replacing the main file's timers, so
    checking the written file is insufficient. Reject conflicting effective
    settings; leave the caller responsible for its transaction and rollback.
    Timer active/enabled state is intentionally separate: upgrades preserve it.
    """
    runner=run or _run
    props=('LoadState','FragmentPath','Unit','TimersMonotonic','TimersCalendar',
           'OnClockChange','OnTimezoneChange','AccuracyUSec','RandomizedDelayUSec')
    output=runner('systemctl','show',UNIT,'--no-pager','--all',
                  '--property='+','.join(props))
    values={key:[] for key in props}
    for line in output.splitlines():
        if not line.strip():continue
        key,separator,value=line.partition('=')
        if not separator or key not in values:
            raise RuntimeError('Unexpected systemd timer property output')
        values[key].append(value)

    def one(key):
        if len(values[key])!=1:
            raise RuntimeError('Missing or repeated systemd timer property: '+key)
        return values[key][0]

    if one('LoadState')!='loaded' or one('FragmentPath')!=FRAGMENT or one('Unit')!=SERVICE:
        raise RuntimeError('Unexpected loaded DNS timer or target service')
    # systemctl's special a(sst) printer emits one line per calendar entry.
    # An empty array emits NO line, even with --all (systemd v255). Absence
    # here is valid; scalar identity/timing properties remain mandatory.
    calendars=[value.strip() for value in values['TimersCalendar'] if value.strip()]
    if calendars:
        raise RuntimeError('DNS timer has an unexpected calendar schedule: '+ '; '.join(calendars)[:200])
    if one('OnClockChange')!='no' or one('OnTimezoneChange')!='no':
        raise RuntimeError('DNS timer has unexpected clock-change triggers')
    if not _duration_is(one('AccuracyUSec'),10) or not _duration_is(one('RandomizedDelayUSec'),0):
        raise RuntimeError('DNS timer delay/accuracy differs from the managed schedule')

    # systemctl versions print array entries either on one property line or
    # on repeated property lines. Read the documented timer-base names from
    # each entry; do not infer the interval from next_elapse or a countdown.
    raw=' '.join(values['TimersMonotonic'])
    pattern=re.compile(r'\{\s*(On[A-Za-z]+USec)\s*=\s*([^;{}]+?)\s*;\s*next_elapse\s*=\s*[^{}]*?\s*\}')
    entries=pattern.findall(raw)
    if pattern.sub('',raw).strip() or len(entries)!=2:
        raise RuntimeError('DNS timer has an unexpected monotonic schedule')
    if {key for key,_ in entries}!={'OnBootUSec','OnUnitInactiveUSec'} or any(not _duration_is(value,900) for _,value in entries):
        raise RuntimeError('DNS timer is not configured for 15 minutes; inspect timer drop-ins')
    return {'unit':UNIT,'service':SERVICE,'on_boot_seconds':900,'interval_seconds':900}


if __name__=='__main__':
    if sys.argv[1:]==['render']:
        sys.stdout.write(render_timer())
    elif sys.argv[1:]==['verify']:
        print(json.dumps(verify_schedule()))
    else:
        raise SystemExit('Usage: dns_timer.py render|verify')
