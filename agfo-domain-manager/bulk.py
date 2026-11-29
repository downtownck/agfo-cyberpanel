#!/usr/bin/env python3
"""Per-domain CSV planning. Output is accepted by web_executor.py; no writes."""
import argparse
import csv
import io
import json
from pathlib import Path
from domain_manager import plan

def parse(content):
    rows=list(csv.DictReader(io.StringIO(content)))
    if not 1<=len(rows)<=100: raise ValueError('1–100 rows required')
    valid=[];errors=[];seen=set()
    def boolean(value,default):
        if value in (None,''):return default
        if value.lower() not in ('true','false','1','0','yes','no'):raise ValueError('Invalid boolean')
        return value.lower() in ('true','1','yes')
    for i,row in enumerate(rows,2):
        try:
            item=plan(row['domain'],row.get('mode') or 'park',row.get('server') or 'hetzner',row.get('target') or '',int(row.get('status') or 301),boolean(row.get('mail'),False),boolean(row.get('ssl'),True),row.get('php') or '8.4',row.get('title') or '',row.get('body') or '',row.get('mail_profile') or 'preserve')
            if item['domain'] in seen:raise ValueError('Duplicate domain')
            seen.add(item['domain']);valid.append(item)
        except (ValueError,KeyError,AttributeError,TypeError) as exc:errors.append({'line':i,'error':str(exc)})
    return {'valid':valid,'errors':errors}
if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('csv');a.add_argument('--output');p=a.parse_args(); result=parse(Path(p.csv).read_text(encoding='utf-8-sig'))
    if p.output:
        with open(p.output,'x',encoding='utf8') as f:json.dump(result['valid'],f,indent=2,ensure_ascii=False)
    print(json.dumps(result,indent=2,ensure_ascii=False))
