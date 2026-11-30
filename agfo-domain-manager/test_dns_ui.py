"""Execute the shipped panel JavaScript against controlled browser responses."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path


SCRIPT = r'''
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync(process.argv[1],'utf8');
const source=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const scenario=process.argv[2];
const OLD='2026-11-30T00:00:00.000001+00:00',NEW='2026-11-30T00:00:01.000001+00:00';
class Element {
 constructor(tag='div'){this.tagName=tag;this.children=[];this._text='';this.disabled=false;this.hidden=false;this.value='';this.dataset={};this.attributes={};this.classList={toggle(){}}}
 set textContent(value){this._text=String(value??'');this.children=[]}
 get textContent(){return this._text+this.children.map(x=>x.textContent===undefined?String(x):x.textContent).join('')}
 append(...values){this.children.push(...values)}
 replaceChildren(...values){this._text='';this.children=[...values]}
 setAttribute(key,value){this.attributes[key]=String(value)}
 addEventListener(){}
 focus(){}
 contains(value){return value===this||this.children.includes(value)}
}
function response(value,status=200){return {ok:status>=200&&status<300,status,json:async()=>value}}
function job(state='queued',extra={}){return {job_id:'aabbccddeeff',state,queue_count:state==='queued'?1:0,created_at:OLD,updated_at:OLD,message:'',events:[],...extra}}
function report(current=null,extra={}){return {at:OLD,rows:[],health:'ok',errors:0,warnings:0,job:current,...extra}}
function completed(){return report(job('completed',{message:'3 bölge eşleşik',finished_at:NEW,report_at:NEW,result:{matched:3,errors:0,warnings:0}}),{at:NEW,rows:['one.invalid','two.invalid','three.invalid'].map(domain=>({domain,primary_serial:2,secondary_serial:2,status:'in-sync'}))})}
function deferred(){let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject}}
async function flush(){for(let n=0;n<30;n++)await Promise.resolve()}
function app(initial=report()){
 const nodes={};for(const match of html.matchAll(/\bid="([^"]+)"/g)){const node=new Element();node.id=match[1];nodes[node.id]=node}
 for(const name of ['actions','dns','transfer','jobs'])nodes[name].hidden=true;
 Object.assign(nodes.mode,{value:'park'});Object.assign(nodes.host,{value:'netcup'});Object.assign(nodes.roleFilter,{value:'all'});Object.assign(nodes.mailProfile,{value:'preserve'});
 const navigation=['inventory','actions','dns','transfer','jobs'].map(name=>{const node=new Element('button');node.dataset.tab=name;return node});
 const quick=[...html.matchAll(/data-quick="([^"]+)"/g)].map(match=>{const node=new Element('button');node.dataset.quick=match[1];return node});
 const document={getElementById:id=>{assert.ok(nodes[id],'Unknown DOM id '+id);return nodes[id]},createElement:tag=>new Element(tag),querySelector:()=>({content:'csrf-placeholder'}),querySelectorAll:selector=>selector==='.tab'?['inventory','actions','dns','transfer','jobs'].map(id=>nodes[id]):selector==='nav button'?navigation:selector==='[data-quick]'?quick:[],addEventListener(){}};
 const calls=[],timers=new Map(),intervals=[];let next=1,status=initial,post=response({accepted:true,job:job()}),history={name:'Existing web job',state:'completed',dns_jobs:[]};
 let statusHandler=null,postHandler=null,confirmValue=true;
 const fetch=async(path,options={})=>{calls.push({path,options});if(path==='/inventory')return response({netcup:{rows:[]},hetzner:{rows:[]}});if(path==='/access')return response({});if(path==='/dns/status')return statusHandler?statusHandler(path,options):response(status);if(path==='/dns/sync')return postHandler?postHandler(path,options):post;if(path==='/jobs')return response(history);throw Error('Unexpected API '+path)};
 const context={document,Node:Element,fetch,AbortController,Set,JSON,Number,Error,Promise,console,confirm:()=>confirmValue,setTimeout:(fn,ms)=>{const id=next++;timers.set(id,{fn,ms});return id},clearTimeout:id=>timers.delete(id),setInterval:(fn,ms)=>{intervals.push({fn,ms});return intervals.length},clearInterval(){}};
 vm.createContext(context);vm.runInContext(source,context,{filename:'panel.html'});
 return {nodes,calls,timers,context,async ready(){await flush()},status(value){status=value;statusHandler=null},onStatus(fn){statusHandler=fn},post(value){post=value;postHandler=null},onPost(fn){postHandler=fn},history(value){history=value},confirm(value){confirmValue=value},async click(){await nodes.dnsSync.onclick();await flush()},async refresh(){await nodes.dnsRefresh.onclick();await flush()},async poll(){const entry=[...timers].sort((a,b)=>a[1].ms-b[1].ms)[0];assert.ok(entry,'Expected a pending status poll');assert.ok(entry[1].ms<12000,'Only a request timeout is pending');timers.delete(entry[0]);await entry[1].fn();await flush()},requestCount(){return calls.filter(x=>x.path==='/dns/sync').length}};
}

async function run(){
 if(scenario==='duplicate'){
  const a=app();await a.ready();const pending=deferred();a.onPost(()=>pending.promise);a.status(report(job()));
  const first=a.nodes.dnsSync.onclick();assert.equal(a.nodes.dnsSync.disabled,true);assert.equal(a.nodes.dnsSync.textContent,'Çalışıyor…');
  await a.nodes.dnsSync.onclick();assert.equal(a.requestCount(),1);
  const call=a.calls.find(x=>x.path==='/dns/sync');assert.equal(call.options.method,'POST');assert.equal(JSON.parse(call.options.body).confirm,'SYNC');assert.equal(call.options.headers['X-CSRF-Token'],'csrf-placeholder');
  pending.resolve(response({accepted:true,job:job()}));await first;assert.equal(a.nodes.dnsSync.textContent,'Kuyrukta…');assert.match(a.nodes.dnsMessage.textContent,/Kuyrukta, sırada 1 iş/);
 }else if(scenario==='complete'){
  const a=app();await a.ready();a.status(report(job()));await a.click();
  a.status(report(job('running',{message:'Önbellek temizleniyor'})));await a.poll();assert.equal(a.nodes.dnsSync.textContent,'Çalışıyor…');assert.match(a.nodes.dnsMessage.textContent,/Önbellek/);
  const events=['purge','notify','retrieve','soa_compare'].map((step,index)=>({domain:'one.invalid',step,state:'completed',message:'Adım '+index,at:NEW}));
  a.history({name:'Existing web job',state:'completed',dns_jobs:[job('completed',{message:'3 bölge eşleşik',finished_at:NEW,events})]});
  a.status(completed());await a.poll();assert.equal(a.nodes.dnsSync.disabled,false);assert.equal(a.nodes.dnsSync.textContent,'Şimdi senkronize et');assert.match(a.nodes.dnsMessage.textContent,/3 bölge eşleşik/);assert.match(a.nodes.dnsAt.textContent,new RegExp(NEW.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')));assert.equal(a.nodes.dnsRows.children.length,3);
  for(const label of ['Önbelleği temizle','Bildirim gönder','Hetzner’a aktar','SOA karşılaştır'])assert.ok(a.nodes.dnsJobHistory.textContent.includes(label));assert.ok(a.nodes.jobData.textContent.includes('Existing web job'));assert.equal(a.timers.size,0);
 }else if(scenario==='failed'){
  const a=app();await a.ready();a.status(report(job()));await a.click();
  a.status(report(job('failed',{message:'Hetzner aktarımı başarısız',error:'Aktarım doğrulanamadı',report_at:NEW}),{at:NEW,health:'error',errors:1,message:'Hetzner aktarımı başarısız'}));await a.poll();assert.equal(a.nodes.dnsSync.disabled,false);assert.match(a.nodes.dnsMessage.textContent,/Hetzner aktarımı başarısız/);assert.equal(a.nodes.dnsMessage.className,'err');assert.ok(a.nodes.dnsAt.textContent.startsWith(NEW));
 }else if(scenario==='rejected'){
  const a=app();await a.ready();a.post(response({error:'Giriş gerekli'},403));await a.click();assert.equal(a.nodes.dnsSync.disabled,false);assert.match(a.nodes.dnsMessage.textContent,/Giriş gerekli/);assert.equal(a.timers.size,0);
 }else if(scenario==='transient'){
  const a=app(report(job('running')));await a.ready();assert.equal(a.nodes.dnsSync.disabled,true);
  a.onStatus(async()=>{throw Error('Bağlantı kesildi')});await a.poll();assert.equal(a.nodes.dnsSync.disabled,true);assert.equal(a.nodes.dnsSync.textContent,'Durum alınamıyor');assert.match(a.nodes.dnsMessage.textContent,/Yeniden kontrol ediliyor/);
  a.status(completed());await a.poll();assert.equal(a.nodes.dnsSync.disabled,false);assert.match(a.nodes.dnsMessage.textContent,/3 bölge eşleşik/);
 }else if(scenario==='malformed'){
  const a=app(report(job('running')));await a.ready();a.onStatus(async()=>({ok:true,status:200,json:async()=>{throw Error('invalid JSON')}}));
  for(let i=0;i<5;i++)await a.poll();assert.equal(a.nodes.dnsSync.disabled,true);assert.equal(a.nodes.dnsSync.textContent,'Durum alınamıyor');assert.match(a.nodes.dnsMessage.textContent,/işin tamamlandığı doğrulanmadı/);assert.equal(a.timers.size,0);
  a.status(completed());await a.refresh();assert.equal(a.nodes.dnsSync.disabled,false);
 }else if(scenario==='reload'){
  const a=app(report(job('queued',{message:'Önceki DNS işlemi bekleniyor'})));await a.ready();assert.equal(a.requestCount(),0);assert.equal(a.nodes.dnsSync.disabled,true);assert.equal(a.nodes.dnsSync.textContent,'Kuyrukta…');assert.match(a.nodes.dnsMessage.textContent,/sırada 1 iş/);assert.ok(a.timers.size>0);
 }else if(scenario==='stale'){
  const a=app();await a.ready();const held=deferred();a.onStatus(()=>held.promise);const old=a.context.refreshDns();await flush();
  const start=a.nodes.dnsSync.onclick();await flush();assert.equal(a.nodes.dnsSync.disabled,true);held.resolve(response(report(job('completed',{job_id:'old-job',message:'Eski sonuç'}))));await old;await start;
  assert.equal(a.nodes.dnsSync.disabled,true);assert.equal(a.nodes.dnsSync.textContent,'Kuyrukta…');assert.ok(!a.nodes.dnsMessage.textContent.includes('Eski sonuç'));
  a.status(completed());await a.poll();assert.equal(a.nodes.dnsSync.disabled,false);
 }else if(scenario==='ambiguous'){
  const a=app();await a.ready();a.onPost(async()=>{throw Error('Yanıt alınamadı')});await a.click();assert.equal(a.nodes.dnsSync.disabled,true);assert.equal(a.requestCount(),1);assert.match(a.nodes.dnsMessage.textContent,/tekrar gönderilmeyecek/);
  a.status(report(job('running')));await a.poll();assert.equal(a.requestCount(),1);a.status(completed());await a.poll();assert.equal(a.nodes.dnsSync.disabled,false);
 }else throw Error('Unknown scenario');
 process.stdout.write(JSON.stringify({scenario,ok:true})+'\n');
}
run().catch(error=>{process.stdout.write(String(error.stack||error)+'\n');process.exitCode=1});
'''


class DnsButtonBehavior(unittest.TestCase):
    def execute(self, scenario):
        node = shutil.which('node')
        self.assertIsNotNone(node, 'Node is required to verify shipped JavaScript behavior')
        result = subprocess.run(
            [node, '-e', SCRIPT, str(Path(__file__).with_name('panel.html')), scenario],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=10, shell=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)['ok'])

    def test_immediate_disabled_button_prevents_duplicate_submission(self):
        self.execute('duplicate')

    def test_queue_running_completion_refresh_report_table_and_history(self):
        self.execute('complete')

    def test_failed_job_shows_message_and_new_report_timestamp(self):
        self.execute('failed')

    def test_rejected_request_releases_button_with_error(self):
        self.execute('rejected')

    def test_transient_status_failure_recovers_without_duplicate_job(self):
        self.execute('transient')

    def test_invalid_responses_end_spinner_and_allow_manual_status_recovery(self):
        self.execute('malformed')

    def test_reload_recovers_existing_queued_job_without_posting(self):
        self.execute('reload')

    def test_old_status_response_cannot_overwrite_new_job_state(self):
        self.execute('stale')

    def test_lost_submission_response_recovers_by_status_without_reposting(self):
        self.execute('ambiguous')


if __name__ == '__main__':
    unittest.main()
