"""Behavioral checks for the shipped Mail UI with controlled API responses."""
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
const NOW='2026-11-30T12:00:00+00:00';
const STEP_IDS=['preflight','dkim','signer','dns','account','signer_recheck','propagation','local_test','result'];
class Element{
 constructor(tag='div'){this.tagName=tag;this.children=[];this._text='';this.value='';this.disabled=false;this.hidden=false;this.dataset={};this.attributes={};this.classList={toggle(){}};this.readOnly=false;this.selected=false}
 set textContent(value){this._text=String(value??'');this.children=[]}
 get textContent(){return this._text+this.children.map(value=>value.textContent===undefined?String(value):value.textContent).join('')}
 append(...values){this.children.push(...values)}
 replaceChildren(...values){this._text='';this.children=[...values]}
 setAttribute(key,value){this.attributes[key]=String(value)}
 addEventListener(){}
 focus(){this.focused=true}
 select(){this.selected=true}
 contains(value){return value===this||this.children.includes(value)}
}
function response(value,status=200){return {ok:status>=200&&status<300,status,json:async()=>value}}
function checks(ok=true){return ['spf','dkim','dmarc','mx','ptr','ns2'].map(name=>({name,ok,reason:name+' doğrulandı'}))}
function job(state='queued',extra={}){return {job_id:'0123456789abcdef',domain:'mail.example.invalid',account:'first@mail.example.invalid',server:'netcup',profile:'self-hosted',operation:'apply',state,queue_count:1,message:'',updated_at:NOW,steps:STEP_IDS.map(id=>({id,state:'pending'})),...extra}}
function report(extra={}){return {settings:{role:'netcup',server_ipv4:'',mail_host:'mail.example.invalid',dns_mode:'auto',primary_ns:'ns1.example.invalid',secondary_ns:'ns2.example.invalid',notify_targets:[]},domains:[],jobs:[],checked_at:NOW,...extra}}
function plan(extra={}){return {domain:'mail.example.invalid',account:'first@mail.example.invalid',server:'netcup',profile:'self-hosted',operation:'apply',selector:'s2026',dns_mode:'local-primary',steps:STEP_IDS.map(id=>({id})),warnings:[],records:[],review_id:'valid-review',executable:true,...extra}}
function deferred(){let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject}}
async function flush(){for(let n=0;n<40;n++)await Promise.resolve()}
function descendants(root){return root.children.flatMap(child=>child instanceof Element?[child,...descendants(child)]:[])}
function buttons(root,label){return descendants(root).filter(value=>value.tagName==='button'&&value.textContent===label)}
function app(initial=report()){
 const nodes={};for(const match of html.matchAll(/\bid="([^"]+)"/g)){const element=new Element();element.id=match[1];nodes[element.id]=element}
 for(const id of ['actions','mail','dns','transfer','jobs','mailCredential'])nodes[id].hidden=true;
 for(const [id,value] of [['mode','park'],['host','netcup'],['roleFilter','all'],['mailProfile','preserve'],['mailTemplateProfile','self-hosted'],['mailDnsMode','auto'],['mailSettingsServer','netcup']])nodes[id].value=value;
 const navigation=['inventory','actions','mail','dns','transfer','jobs'].map(id=>{const element=new Element('button');element.dataset.tab=id;return element});
 const quick=[...html.matchAll(/data-quick="([^"]+)"/g)].map(match=>{const element=new Element('button');element.dataset.quick=match[1];return element});
 const document={getElementById:id=>{assert.ok(nodes[id],'Unknown DOM id '+id);return nodes[id]},createElement:tag=>new Element(tag),querySelector:()=>({content:'csrf-fixture'}),querySelectorAll:selector=>selector==='.tab'?['inventory','actions','mail','dns','transfer','jobs'].map(id=>nodes[id]):selector==='nav button'?navigation:selector==='[data-quick]'?quick:[],addEventListener(){}};
 let status=initial,confirmValue=true,next=1,clipboard='';const calls=[],timers=new Map(),handlers={};
 const fetch=async(path,options={})=>{calls.push({path,options,data:options.body?JSON.parse(options.body):null});if(handlers[path])return handlers[path](options);if(path==='/inventory')return response({netcup:{rows:[]},hetzner:{rows:[]}});if(path==='/access')return response({});if(path==='/dns/status')return response({rows:[],job:null});if(path==='/jobs')return response({name:'Retained web job',dns_jobs:[],mail_jobs:status.jobs});if(path==='/mail/status')return response(status);if(path==='/mail/plan')return response({plans:[plan()]});if(path==='/mail/apply')return response({accepted:true,jobs:[job('queued',{request_id:JSON.parse(options.body).request_id})]});if(['/mail/resume','/mail/rollback','/mail/abandon'].includes(path))return response({accepted:true,job:job(path.endsWith('abandon')?'abandoned':'queued')});if(path==='/mail/credentials')return response({account:'first@mail.example.invalid',password:'private-generated-value'});if(path==='/mail/settings')return response({settings:JSON.parse(options.body).settings});throw Error('Unexpected API '+path)};
 const context={document,Node:Element,fetch,AbortController,Set,JSON,Number,Error,Promise,console,navigator:{clipboard:{writeText:async value=>{clipboard=value}}},confirm:()=>confirmValue,setTimeout:(fn,ms)=>{const id=next++;timers.set(id,{fn,ms});return id},clearTimeout:id=>timers.delete(id),setInterval:()=>1,clearInterval(){}};
 vm.createContext(context);vm.runInContext(source,context,{filename:'panel.html'});
 return {nodes,calls,timers,context,quick,async ready(){await flush()},status(value){status=value},handler(path,fn){handlers[path]=fn},confirm(value){confirmValue=value},clipboard:()=>clipboard,find:(id,label)=>buttons(nodes[id],label),async open(){context.openMail('mail.example.invalid');await flush()},async plan(){nodes.mailDomain.value='mail.example.invalid';nodes.mailAccount.value='first';await nodes.mailForm.onsubmit({preventDefault(){}});await flush()},async refresh(){await nodes.mailRefresh.onclick();await flush()},async poll(){const entry=[...timers].sort((a,b)=>a[1].ms-b[1].ms)[0];assert.ok(entry,'Expected status poll');assert.ok(entry[1].ms<12000,'Only a request timeout remains');timers.delete(entry[0]);await entry[1].fn();await flush()},count(path){return calls.filter(call=>call.path===path).length}};
}
async function run(){
 if(scenario==='form'){
  const a=app();await a.ready();assert.equal(a.quick.length,8);await a.open();assert.equal(a.nodes.mail.hidden,false);assert.equal(a.nodes.mailServer.textContent,'Sunucu otomatik');await a.plan();
  const call=a.calls.find(call=>call.path==='/mail/plan');assert.deepEqual(call.data,{domain:'mail.example.invalid',account:'first',profile:'self-hosted',operation:'apply',server:'auto'});assert.equal(call.options.headers['X-CSRF-Token'],'csrf-fixture');assert.equal(a.nodes.mailApply.disabled,false);
  for(const label of ['Ön kontrol','DKIM anahtarı','İmzalayıcı tabloları','DNS kayıtları','Mail hesabı','Yeniden imza kontrolü','Yayılım kontrolü','Yerel imza denemesi','Sonuç kartı'])assert.ok(a.nodes.mailPlanRows.textContent.includes(label));
  a.nodes.mailDomain.value='other.invalid';a.nodes.mailDomain.oninput();assert.equal(a.nodes.mailApply.disabled,true);await a.nodes.mailApply.onclick();assert.equal(a.count('/mail/apply'),0);
 }else if(scenario==='bulk_none'){
  const a=app();await a.ready();await a.open();a.nodes.mailTemplateProfile.value='none';a.nodes.mailTemplateProfile.onchange();assert.equal(a.nodes.mailAccount.disabled,true);assert.equal(a.nodes.mailAccount.required,false);a.nodes.mailBulkCsv.value='one.invalid,first\ntwo.invalid,second';await a.nodes.mailBulkPlan.onclick();
  assert.deepEqual(a.calls.find(call=>call.path==='/mail/plan').data,{csv:'one.invalid,first\ntwo.invalid,second',profile:'none',server:'auto'});
 }else if(scenario==='duplicate'){
  const a=app();await a.ready();await a.plan();const pending=deferred();a.handler('/mail/apply',()=>pending.promise);const first=a.nodes.mailApply.onclick();assert.equal(a.nodes.mailApply.disabled,true);assert.equal(a.nodes.mailApply.textContent,'Çalışıyor…');await a.nodes.mailApply.onclick();assert.equal(a.count('/mail/apply'),1);
  const call=a.calls.find(call=>call.path==='/mail/apply');assert.equal(call.data.confirm,'APPLY-MAIL-TEMPLATE');assert.deepEqual(call.data.reviews,['valid-review']);assert.match(call.data.request_id,/^[a-zA-Z0-9_-]{16,128}$/);
  const current=job('queued',{request_id:call.data.request_id,queue_count:2});a.status(report({jobs:[current]}));pending.resolve(response({accepted:true,jobs:[current]}));await first;await a.poll();assert.match(a.nodes.mailMessage.textContent,/Kuyrukta, sırada 2 iş/);assert.equal(a.nodes.mailApply.disabled,true);
 }else if(scenario==='external_checks'){
  const key='A'.repeat(240)+'B'.repeat(240)+'TAIL';const records=[{owner:'s2026._domainkey.mail.example.invalid',type:'TXT',ttl:3600,content:'"v=DKIM1; k=rsa; " "p='+key+'"'}];const good=job('completed',{message:'Doğrulama tamamlandı',steps:STEP_IDS.map(id=>({id,state:'completed',message:'Doğrulandı'})),result:{checks:checks(),ready:true,records,dns_mode:'external'}});
  const a=app(report({jobs:[good],domains:[{domain:good.domain,profile:'self-hosted',dns_mode:'external',selector:'s2026',status:'healthy',checks:checks(),external_records:records}]}));await a.ready();await a.open();for(const label of ['SPF','DKIM','DMARC','MX','PTR','ns2'])assert.ok(a.nodes.mailDomains.textContent.includes('✓ '+label));assert.ok(a.nodes.mailJobRows.textContent.includes('Hazır. İlk günlerde Gmail'));assert.ok(a.nodes.mailDomains.textContent.includes('Harici DNS'));
  await a.find('mailDomains','Kayıtları kopyala')[0].onclick();assert.ok(a.clipboard().endsWith(key+'"'));assert.ok(a.clipboard().includes('s2026._domainkey'));
  good.result.checks=checks(false);a.status(report({jobs:[good]}));await a.refresh();assert.ok(!a.nodes.mailJobRows.textContent.includes('Hazır. İlk günlerde Gmail'));assert.ok(a.nodes.mailJobRows.textContent.includes('✗ DKIM'));
 }else if(scenario==='drift_decision'){
  const a=app(report({domains:[{domain:'adopted.invalid',profile:'self-hosted',account:'first@adopted.invalid',selector:'s2026',status:'drift',checks:checks(false)},{domain:'pending.invalid',profile:'self-hosted',status:'awaiting-decision',checks:[],reason:'Kullanıcı kararı bekleniyor'}]}));await a.ready();await a.open();assert.equal(a.find('mailDomains','Şablonu yeniden uygula').length,1);assert.equal(a.find('mailDomains','Anahtarı yenile').length,1);assert.ok(a.nodes.mailDomains.children[0].className.includes('mail-drift'));
  await a.find('mailDomains','Şablonu yeniden uygula')[0].onclick();assert.equal(a.calls.filter(call=>call.path==='/mail/plan').at(-1).data.operation,'reapply');await a.find('mailDomains','Anahtarı yenile')[0].onclick();assert.equal(a.calls.filter(call=>call.path==='/mail/plan').at(-1).data.operation,'rotate');assert.equal(a.count('/mail/apply'),0);
 }else if(scenario==='unsupported'){
  const a=app(report({domains:[{domain:'one.invalid',status:'signer-review',reason:'İmzalayıcı incelemesi gerekli',checks:[],can_reapply:false,can_rotate:false},{domain:'two.invalid',status:'unmanaged',reason:'Kayıt yok',checks:[],can_reapply:false,can_rotate:false},{domain:'three.invalid',status:'monitored',profile:'self-hosted',checks:checks(),can_reapply:true,can_rotate:false,ready:false}]}));await a.ready();await a.open();assert.equal(a.find('mailDomains','Şablonu yeniden uygula').length,1);assert.equal(a.find('mailDomains','Anahtarı yenile').length,0);assert.ok(a.nodes.mailDomains.textContent.includes('Denetleniyor'));assert.ok(a.nodes.mailDomains.textContent.includes('İmzalayıcı incelemesi gerekli'));
 }else if(scenario==='warning_health'){
  const current=job('completed-with-warnings',{can_resume:true,can_rollback:true,can_abandon:true,result:{checks:checks(),ready:false,health:{ok:false,message:'Sunucu sağlık denetimi başarısız',checks:[{service:'pdns',ok:false,reason:'Yanıt alınamadı'}]}}});const a=app(report({jobs:[current]}));await a.ready();await a.open();assert.equal(a.find('mailJobRows','Devam et').length,1);assert.ok(a.nodes.mailJobRows.textContent.includes('pdns · Yanıt alınamadı'));assert.ok(!a.nodes.mailJobRows.textContent.includes('Hazır. İlk günlerde Gmail'));
 }else if(scenario==='local_records'){
  const a=app();await a.ready();a.handler('/mail/plan',()=>response({plans:[plan({external_records:[],records:[{owner:'mail.example.invalid',type:'TXT',content:'v=spf1 -all',ttl:3600}]})]}));await a.plan();const records=descendants(a.nodes.mailPlanRows).filter(value=>value.tagName==='textarea');assert.equal(records.length,1);assert.ok(records[0].value.includes('v=spf1 -all'));
 }else if(scenario==='recovery'){
  const current=job('interrupted',{can_resume:true,can_rollback:true,can_abandon:true,error:'İmza doğrulanamadı'});const a=app(report({jobs:[current]}));await a.ready();await a.open();assert.ok(a.nodes.mailJobRows.textContent.includes('İmza doğrulanamadı'));for(const [label,path,confirm] of [['Devam et','resume','RESUME-MAIL-TEMPLATE'],['Geri al','rollback','ROLLBACK-MAIL-TEMPLATE'],['Terk et','abandon','ABANDON-MAIL-TEMPLATE']]){await a.find('mailJobRows',label)[0].onclick();const call=a.calls.filter(call=>call.path==='/mail/'+path).at(-1);assert.equal(call.data.confirm,confirm);assert.equal(call.data.job_id,current.job_id)}
 }else if(scenario==='credential'){
  const a=app(report({jobs:[job('completed',{credential_available:true})]}));await a.ready();await a.open();assert.ok(!a.nodes.mailJobRows.textContent.includes('private-generated-value'));await a.find('mailJobRows','Hesap şifresini göster')[0].onclick();assert.equal(a.nodes.mailPassword.value,'private-generated-value');assert.equal(a.nodes.mailCredential.hidden,false);assert.equal(a.count('/mail/credentials'),1);await a.nodes.mailPasswordCopy.onclick();assert.equal(a.clipboard(),'private-generated-value');a.context.tab('inventory');assert.equal(a.nodes.mailPassword.value,'');assert.equal(a.nodes.mailCredential.hidden,true);
 }else if(scenario==='settings'){
  const a=app();await a.ready();await a.open();await a.plan();a.nodes.mailHost.value='edited.example.invalid';a.nodes.mailNotifyTargets.value='one.example.invalid\ntwo.example.invalid';a.nodes.mailSettingsForm.oninput();assert.equal(a.nodes.mailApply.disabled,true);await a.refresh();assert.equal(a.nodes.mailHost.value,'edited.example.invalid');await a.nodes.mailSettingsForm.onsubmit({preventDefault(){}});const call=a.calls.find(call=>call.path==='/mail/settings');assert.equal(call.data.settings.mail_host,'edited.example.invalid');assert.deepEqual(call.data.settings.notify_targets,['one.example.invalid','two.example.invalid']);assert.equal(a.nodes.mailSettingsSave.disabled,false);
 }else if(scenario==='server_context'){
  const a=app();await a.ready();a.handler('/mail/plan',options=>response({plans:[plan({server:JSON.parse(options.body).server==='auto'?'netcup':JSON.parse(options.body).server})]}));a.context.openAction('mail','same.example.invalid','hetzner');await flush();assert.equal(a.nodes.mailServer.textContent,'Hetzner');a.nodes.mailAccount.value='first';await a.nodes.mailForm.onsubmit({preventDefault(){}});assert.equal(a.calls.filter(call=>call.path==='/mail/plan').at(-1).data.server,'hetzner');assert.ok(a.nodes.mailPlanRows.textContent.includes('Hetzner'));a.nodes.mailDomain.value='different.example.invalid';a.nodes.mailDomain.oninput();assert.equal(a.nodes.mailApply.disabled,true);await a.nodes.mailForm.onsubmit({preventDefault(){}});assert.equal(a.calls.filter(call=>call.path==='/mail/plan').at(-1).data.server,'auto');a.context.openAction('mail','same.example.invalid','hetzner');await flush();a.nodes.mailBulkCsv.value='one.invalid,first';await a.nodes.mailBulkPlan.onclick();assert.equal(a.calls.filter(call=>call.path==='/mail/plan').at(-1).data.server,'auto');a.context.openMail();await flush();assert.equal(a.nodes.mailServer.textContent,'Sunucu otomatik');
 }else if(scenario==='server_cards'){
  const domain='same.example.invalid';const rows=['netcup','hetzner'].map(server=>({domain,server,profile:'self-hosted',account:'first@'+domain,status:'drift',checks:checks(false),can_reapply:true,can_rotate:true}));const a=app(report({domains:rows,jobs:[job('running',{domain,server:'netcup'}),job('completed',{job_id:'fedcba9876543210',domain,server:'hetzner'})]}));await a.ready();await a.open();const reapply=a.find('mailDomains','Şablonu yeniden uygula');assert.equal(reapply.length,2);assert.equal(reapply[0].disabled,true);assert.equal(reapply[1].disabled,false);await reapply[1].onclick();assert.equal(a.calls.filter(call=>call.path==='/mail/plan').at(-1).data.server,'hetzner');assert.ok(a.nodes.mailJobRows.textContent.includes('Hetzner'));assert.ok(a.nodes.mailJobRows.textContent.includes('Netcup'));
 }else if(scenario==='server_settings'){
  const netcup=report().settings,hetzner={...netcup,role:'hetzner',mail_host:'mail.remote.invalid'};const a=app(report({servers:{netcup:{settings:netcup},hetzner:{settings:hetzner}}}));await a.ready();await a.open();a.nodes.mailHost.value='local-edited.invalid';a.nodes.mailSettingsForm.oninput();a.nodes.mailSettingsServer.value='hetzner';a.nodes.mailSettingsServer.onchange();assert.equal(a.nodes.mailHost.value,'mail.remote.invalid');a.nodes.mailHost.value='remote-edited.invalid';a.nodes.mailSettingsForm.oninput();await a.refresh();assert.equal(a.nodes.mailHost.value,'remote-edited.invalid');a.nodes.mailSettingsServer.value='netcup';a.nodes.mailSettingsServer.onchange();assert.equal(a.nodes.mailHost.value,'local-edited.invalid');a.nodes.mailSettingsServer.value='hetzner';a.nodes.mailSettingsServer.onchange();assert.equal(a.nodes.mailHost.value,'remote-edited.invalid');await a.nodes.mailSettingsForm.onsubmit({preventDefault(){}});const call=a.calls.find(call=>call.path==='/mail/settings');assert.equal(call.data.server,'hetzner');assert.equal(call.data.settings.mail_host,'remote-edited.invalid');a.nodes.mailSettingsServer.value='netcup';a.nodes.mailSettingsServer.onchange();assert.equal(a.nodes.mailHost.value,'local-edited.invalid');
 }else if(scenario==='server_unavailable'){
  const a=app(report({servers:{hetzner:{error:'Eş sunucuya ulaşılamadı'}}}));await a.ready();await a.open();a.nodes.mailSettingsServer.value='hetzner';a.nodes.mailSettingsServer.onchange();assert.equal(a.nodes.mailSettingsSave.disabled,true);assert.equal(a.nodes.mailSettingsMessage.textContent,'Eş sunucuya ulaşılamadı');await a.nodes.mailSettingsForm.onsubmit({preventDefault(){}});assert.equal(a.count('/mail/settings'),0);
 }else if(scenario==='ambiguous'){
  const a=app();await a.ready();await a.plan();a.handler('/mail/apply',async()=>{throw Error('Yanıt alınamadı')});await a.nodes.mailApply.onclick();assert.equal(a.nodes.mailApply.disabled,true);assert.match(a.nodes.mailMessage.textContent,/tekrar gönderilmeyecek/);const call=a.calls.find(call=>call.path==='/mail/apply');a.status(report({jobs:[job('running',{request_id:call.data.request_id,message:'Anahtar hazır'})]}));await a.poll();assert.equal(a.count('/mail/apply'),1);assert.ok(a.nodes.mailJobRows.textContent.includes('Anahtar hazır'));
 }else if(scenario==='stale_plan'){
  const a=app();await a.ready();const pending=deferred();a.handler('/mail/plan',()=>pending.promise);const first=a.plan();await flush();a.nodes.mailDomain.value='new.invalid';a.nodes.mailDomain.oninput();pending.resolve(response({plans:[plan()]}));await first;assert.equal(a.nodes.mailApply.disabled,true);assert.equal(a.nodes.mailPlanRows.textContent,'');
 }else if(scenario==='rejected'){
  const a=app();await a.ready();await a.plan();a.handler('/mail/apply',()=>response({error:'Planın süresi doldu'},400));await a.nodes.mailApply.onclick();assert.equal(a.nodes.mailApply.disabled,false);assert.equal(a.nodes.mailMessage.textContent,'Planın süresi doldu');
 }else if(scenario==='history'){
  const a=app(report({jobs:[job('completed',{message:'Mail hazır',result:{checks:checks()}})]}));await a.ready();await a.context.refreshJob();assert.ok(a.nodes.mailJobHistory.textContent.includes('Mail hazır'));assert.ok(a.nodes.jobData.textContent.includes('Retained web job'));assert.ok(!a.nodes.jobData.textContent.includes('mail_jobs'));
 }else throw Error('Unknown scenario');
 process.stdout.write(JSON.stringify({scenario,ok:true})+'\n');
}
run().catch(error=>{process.stdout.write(String(error.stack||error)+'\n');process.exitCode=1});
'''


class MailUIBehavior(unittest.TestCase):
    def execute(self, scenario):
        executable = shutil.which('node')
        self.assertIsNotNone(executable, 'Node is required to verify shipped JavaScript behavior')
        result = subprocess.run(
            [executable, '-e', SCRIPT, str(Path(__file__).with_name('panel.html')), scenario],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10,
            shell=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)['ok'])

    def test_only_three_add_fields_and_review_invalidates_on_edit(self):
        source = Path(__file__).with_name('panel.html').read_text()
        form = source.split('<form id="mailForm"', 1)[1].split('</form>', 1)[0]
        self.assertEqual(form.count('<input '), 2)
        self.assertEqual(form.count('<select '), 1)
        self.assertNotIn('<p', form)
        self.execute('form')

    def test_bulk_uses_selected_profile_and_no_mail_disables_account(self):
        self.execute('bulk_none')

    def test_apply_disables_immediately_deduplicates_and_reports_queue_position(self):
        self.execute('duplicate')

    def test_external_records_copy_full_key_and_ready_requires_all_six_checks(self):
        self.execute('external_checks')

    def test_drift_actions_plan_and_pending_decision_has_no_apply_buttons(self):
        self.execute('drift_decision')

    def test_unsupported_signer_and_unmanaged_cards_have_no_mutation_actions(self):
        self.execute('unsupported')

    def test_warning_jobs_offer_recovery_and_render_failed_health_evidence(self):
        self.execute('warning_health')

    def test_empty_external_record_list_does_not_hide_local_plan_records(self):
        self.execute('local_records')

    def test_recovery_buttons_call_their_approved_endpoints(self):
        self.execute('recovery')

    def test_credential_is_requested_once_and_cleared_on_tab_change(self):
        self.execute('credential')

    def test_settings_keep_unsaved_edits_and_invalidate_prior_plan(self):
        self.execute('settings')

    def test_inventory_mail_preserves_server_and_domain_edit_returns_to_auto(self):
        self.execute('server_context')

    def test_cards_and_jobs_identify_server_and_only_block_the_matching_target(self):
        self.execute('server_cards')

    def test_settings_target_preserves_separate_unsaved_server_values(self):
        self.execute('server_settings')

    def test_remote_settings_cannot_submit_when_peer_is_unavailable(self):
        self.execute('server_unavailable')

    def test_lost_apply_response_observes_request_id_without_resubmitting(self):
        self.execute('ambiguous')

    def test_stale_plan_response_cannot_approve_changed_domain(self):
        self.execute('stale_plan')

    def test_rejected_apply_displays_server_message(self):
        self.execute('rejected')

    def test_mail_history_preserves_web_and_dns_history(self):
        self.execute('history')


if __name__ == '__main__':
    unittest.main()
