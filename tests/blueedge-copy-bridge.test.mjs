import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import ts from 'typescript';
const member='a'.repeat(24),source='11111111-1111-4111-8111-111111111111',provider='22222222-2222-4222-8222-222222222222',receiver='33333333-3333-4333-8333-333333333333',requestId='44444444-4444-4444-8444-444444444444',proof='55555555-5555-4555-8555-555555555555';
const master={id:'blueedge-main',label:'Blue Edge · Compte principal',provider_master_id:'APPROVED'};
const input={action:'activate',memberId:member,sourceUserId:source,requestId,masterId:master.id,platform:'MT5',login:'123456',server:'Broker-Live',password:'only-test-password',lots:0.03,consent:true};
const status=(connected=false,subscribed=false,extra={})=>({connected,paused:false,masters:[{id:'APPROVED',subscribed,lots:0.03,mode:subscribed?'fixed':null}],...extra});
const plain=x=>JSON.parse(JSON.stringify(x));
class BridgeError extends Error{constructor(status,code,message){super(message);this.status=status;this.code=code;}}
function compile(file,modules,env,network=()=>{throw Error('NETWORK_FORBIDDEN');},clock=Date,abortSignal=AbortSignal){
 const module={exports:{}};vm.runInNewContext(ts.transpileModule(fs.readFileSync(new URL('../'+file,import.meta.url),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,esModuleInterop:true}}).outputText,{module,exports:module.exports,Buffer,Request,Response,Headers,TextDecoder,AbortSignal:abortSignal,Date:clock,process:{env},fetch:network,console:{log(){throw Error('NO_LOGGING');},error(){throw Error('NO_LOGGING');}},require(name){assert(Object.hasOwn(modules,name),name);return modules[name];}});return module.exports;
}
function fixture(options={}){
 const state={links:[],ops:[],calls:[],rpc:[],masters:[master],creates:[],releases:0};
 class Query{
  constructor(table){this.table=table;this.filters=[];}
  order(){return this;}limit(){return this;}select(){return this;}eq(k,v){this.filters.push([k,v]);return this;}update(value){this.patch=value;return this;}
  execute(){let rows=this.table==='blueedge_copy_masters'?[options.direct??{...master,enabled:true,owner_id:proof}]:this.table==='blueedge_journal_members'?[{member_id:member,source_user_id:source,identity_proof:proof}]:this.table==='blueedge_copy_links'?state.links:this.table==='blueedge_copy_operations'?state.ops:this.table==='copier_receivers'?[...state.links.map(l=>({id:l.receiver_id,user_id:l.source_user_id,...l})),...(options.reference?[{user_id:proof,status:'connected',provider_user_id:receiver}]:[])]:[];
   rows=rows.filter(r=>this.filters.every(([k,v])=>r[k]===v));if(this.patch&&['blueedge_copy_masters','blueedge_copy_operations'].includes(this.table))for(const row of rows)Object.assign(row,this.patch);return {data:plain(rows),error:null};}
  async maybeSingle(){const r=this.execute();return {...r,data:r.data[0]??null};}then(a,b){return Promise.resolve(this.execute()).then(a,b);}
 }
 const db={from:t=>new Query(t),auth:{admin:{async getUserById(id){return {data:{user:{id,email:'blueedge-'+member+'@members.fxblueedge.invalid',email_confirmed_at:null,banned_until:'2126-01-01T00:00:00Z',app_metadata:{source:'blueedge_bridge',blueedge_member_id:member,blueedge_identity_proof:proof}}},error:null};},async createUser(x){state.creates.push(x);throw Error('UNEXPECTED_AUTH_CREATE');}}},async rpc(name,p){state.rpc.push({name,p});
  if(name==='blueedge_copy_catalog')return {data:state.masters,error:null};
  if(name==='blueedge_journal_reserve')return {data:{member_id:member,source_user_id:source,identity_proof:proof},error:null};
  if(name==='investpro_sth_release_lock'){state.releases++;return {data:null,error:null};}
  if(name==='blueedge_copy_begin'){
   let link=state.links[0],op=state.ops.find(x=>x.request_id===p.p_request);
   if(op&&op.fingerprint!==p.p_fingerprint)return {data:null,error:{message:'blueedge_request_conflict'}};
   if(op&&op.state!=='connected')return {data:plain({link,operation:op,execute:false}),error:null};
   if(!link){link={member_id:member,source_user_id:source,receiver_id:receiver,provider_user_id:provider,platform:'MT5',login:'123456',server:'Broker-Live',last_request_id:p.p_request,connected:false};state.links.push(link);}
   if(!op){op={member_id:member,request_id:p.p_request,fingerprint:p.p_fingerprint,master_id:p.p_master,provider_master_id:'APPROVED',lots:p.p_lots,state:'prepared',lease_token:p.p_token,needs_connect:!link.connected,error_code:'',observation:null,reconcile_after:new Date(Date.now()+130000).toISOString()};state.ops.push(op);}else{Object.assign(op,{state:'prepared',needs_connect:false,lease_token:p.p_token});}
   return {data:plain({link,operation:op,execute:true}),error:null};
  }
  assert.equal(name,'blueedge_copy_transition');const op=state.ops.find(x=>x.request_id===p.p_request),link=state.links[0];assert.equal(op.state,p.p_expected);Object.assign(op,{state:p.p_state,error_code:p.p_code});if(p.p_observation){op.observation=p.p_observation;link.connected=p.p_observation.isConnected;}return {data:plain({link,operation:op}),error:null};
 }};
 const env={BLUEEDGE_BRIDGE_SECRET:'12'.repeat(32),STH_PARTNER_LICENSE:'TEST-PARTNER-LICENSE',...options.env};
 const api=compile('lib/blueedge/copy-bridge.ts',{'node:crypto':crypto,'@supabase/supabase-js':{createClient:()=>db},'@/lib/blueedge/journal-bridge':{BridgeError}},env,options.network,options.clock,options.abortSignal);
 const providerCall=async(endpoint,id,payload)=>{state.calls.push({endpoint,id,payload});if(options.provider)return options.provider(endpoint,id,payload,api,state);return endpoint==='get-user-status'?status():endpoint==='connect-customer-copier'?status(true):status(true,true);};
 return {...api,db,state,bridge:new api.CopyBridge({db:()=>db,provider:providerCall})};
}

test('catalog exposes only approved public aliases and rejects every unconsented/invalid mutation',async()=>{
 const f=fixture();assert.deepEqual(plain(await f.bridge.handle({action:'catalog'})),{configured:true,maxLots:0.1,masters:[{id:master.id,label:master.label}]});assert.equal(f.state.calls.length,0);
 for(const extra of [{consent:false},{lots:0},{lots:0.2},{masterId:'FOREIGN'},{login:'1e5'},{platform:'MT4',login:'9999999999'},{password:'x'.repeat(129)},{unexpected:true}]){await assert.rejects(f.bridge.handle({...input,...extra}));assert.equal(f.state.calls.length,0);}
});
test('first fixed-lot activation records intent then connects a separate receiver and joins only the approved master',async()=>{
 const f=fixture();const result=await f.bridge.handle(input);
 assert.equal(result.connection.state,'active');assert.equal(result.operation.state,'confirmed');assert.equal(result.connection.requestId,requestId);
 assert.deepEqual(f.state.calls.map(c=>c.endpoint),['get-user-status','connect-customer-copier','join-master-account']);
 assert(f.state.calls.every(c=>c.id===provider&&c.id!==source));
 assert.deepEqual(plain(f.state.calls[1].payload),{MetatraderLogin:123456,MetatraderPassword:input.password,MetatraderServer:'Broker-Live',IsMT4:false,Lots:0.03,LotMode:'fixed'});
 assert.deepEqual(plain(f.state.calls[2].payload),{MasterAccounts:[{id:'APPROVED',lots:0.03,lotMode:'fixed'}]});
 assert.equal(f.state.releases,1);assert(!JSON.stringify(result).includes(provider));assert(!JSON.stringify(result).includes(input.password));
 assert.deepEqual(f.state.rpc.filter(x=>x.name==='blueedge_copy_transition').map(x=>x.p.p_state),['connecting','connected','subscribing','confirmed']);
 await f.bridge.handle(input);assert.equal(f.state.calls.length,3);await assert.rejects(f.bridge.handle({...input,lots:0.04}),e=>e.code==='BLUEEDGE_REQUEST_CONFLICT');
});
test('unknown connection is never replayed; after positive delayed status an explicit same request may only join',async()=>{
 let connected=false;const f=fixture({provider(endpoint,id,payload,api){if(endpoint==='connect-customer-copier')throw new api.CopyProviderError('UNKNOWN_RESULT',true);if(endpoint==='get-user-status')return status(connected);return status(true,true);}});
 let result=await f.bridge.handle(input);assert.equal(result.operation.state,'uncertain');assert.equal(f.state.releases,0);
 await f.bridge.handle(input);assert.equal(f.state.calls.filter(c=>c.endpoint==='connect-customer-copier').length,1);
 f.state.ops[0].reconcile_after=new Date(Date.now()-1000).toISOString();connected=true;
 result=await f.bridge.handle({action:'status',memberId:member,sourceUserId:source,requestId});assert.equal(result.operation.canContinue,true);
 result=await f.bridge.handle(input);assert.equal(result.connection.state,'active');assert.equal(f.state.calls.filter(c=>c.endpoint==='connect-customer-copier').length,1);assert.equal(f.state.calls.filter(c=>c.endpoint==='join-master-account').length,1);
});
test('unknown join with no matching subscription remains quarantined instead of replaying join',async()=>{
 let connected=false;const f=fixture({provider(endpoint,id,payload,api){if(endpoint==='get-user-status')return status(connected);if(endpoint==='connect-customer-copier'){connected=true;return status(true);}throw new api.CopyProviderError('UNKNOWN_RESULT',true);}});
 await f.bridge.handle(input);f.state.ops[0].reconcile_after=new Date(Date.now()-1000).toISOString();
 const result=await f.bridge.handle({action:'status',memberId:member,sourceUserId:source,requestId});assert.equal(result.operation.state,'review_required');assert.equal(result.operation.canContinue,false);
 await f.bridge.handle(input);assert.equal(f.state.calls.filter(c=>c.endpoint==='join-master-account').length,1);
});
test('a foreign subscription, ambiguous initial catalogue or pre-existing provider identity prevents connection',async()=>{
 for(const before of [status(false,false,{masters:[{id:'APPROVED',subscribed:false,lots:0.01,mode:null},{id:'OTHER',subscribed:true,lots:0.01,mode:'fixed'}]}),status(false,false,{masters:[{id:'APPROVED',subscribed:false,lots:0.01,mode:null},{id:'OTHER',subscribed:false,lots:0.01,mode:null}]}),status(true)]){
  const f=fixture({provider:()=>before});const result=await f.bridge.handle(input);assert(['failed','review_required'].includes(result.operation.state));assert.deepEqual(f.state.calls.map(c=>c.endpoint),['get-user-status']);
 }
});
test('status checks member/source binding and current approved master, and never writes to provider',async()=>{
 const f=fixture();await f.bridge.handle(input);const before=f.state.calls.length;
 assert.equal((await f.bridge.handle({action:'status',memberId:'b'.repeat(24),sourceUserId:source})).connection,null);assert.equal(f.state.calls.length,before);
 await assert.rejects(f.bridge.handle({action:'status',memberId:member,sourceUserId:source,requestId:proof}),e=>e.code==='REQUEST_CHANGED');
 f.state.masters=[];const result=await f.bridge.handle({action:'status',memberId:member,sourceUserId:source});assert.equal(result.connection.state,'review_required');assert.equal(f.state.calls.at(-1).endpoint,'get-user-status');
});
test('provider transport fixes destination, refuses callback/redirect behavior and sanitizes business errors',async()=>{
 let captured;const f=fixture({network:async(url,init)=>{captured={url,init};return Response.json({isTradingAccountConnected:true,isPaused:false,masterAccountsList:[{id:'APPROVED',userIsSubscribed:true,lots:0.03,lotMode:'fixed'}],errorMessage:''});}});
 const result=await f.copyPartnerCall('get-user-status',provider,{UserID:'forged',PartnerLicense:'forged'},Date.now()+10000);assert.equal(result.connected,true);assert.equal(captured.url,'https://socialtradehubapp.com/Partner/get-user-status');assert.equal(captured.init.redirect,'error');const body=JSON.parse(captured.init.body);assert.equal(body.UserID,provider);assert.equal(body.PartnerLicense,'TEST-PARTNER-LICENSE');assert(!Object.hasOwn(body,'CallbackUrl'));
 await assert.rejects(f.copyPartnerCall('disconnect',provider,{},Date.now()+10000),e=>e.code==='NOT_CONFIGURED');
 const error=fixture({network:async()=>Response.json({errorMessage:'Invalid Partner License secret-diagnostic'})});await assert.rejects(error.copyPartnerCall('get-user-status',provider,{},Date.now()+10000),e=>e.code==='LICENCE'&&!e.message.includes('secret-diagnostic'));
 const malformed=fixture({network:async()=>Response.json({status:'processing'})});await assert.rejects(malformed.copyPartnerCall('get-user-status',provider,{},Date.now()+10000),e=>e.uncertain);
});


test('a connected intermediate stage is never shown active, and pause disables continuation',async()=>{
 let connected=false,paused=false;
 const f=fixture({provider(endpoint){if(endpoint==='get-user-status')return status(connected,connected,{paused});connected=true;return status(true,true);}});
 await f.bridge.handle(input);f.state.ops[0].state='connected';
 const dto=await f.bridge.handle({action:'status',memberId:member,sourceUserId:source});
 assert.equal(dto.connection.state,'connected');assert.equal(dto.operation.canContinue,true);
 paused=true;const suspended=await f.bridge.handle({action:'status',memberId:member,sourceUserId:source});assert.equal(suspended.operation.canContinue,false);
});


test('legacy status without lotMode remains readable but never proves fixed-mode activation',async()=>{
 const f=fixture({network:async()=>Response.json({isTradingAccountConnected:true,isPaused:false,masterAccountsList:[{id:'APPROVED',userIsSubscribed:true,lots:0.03}],errorMessage:''})});
 const value=await f.copyPartnerCall('get-user-status',provider,{},Date.now()+10000);assert.equal(value.masters[0].mode,null);
 const flow=fixture({provider(endpoint){if(endpoint==='get-user-status')return status();if(endpoint==='connect-customer-copier')return status(true);return value;}});
 const result=await flow.bridge.handle(input);assert.equal(result.operation.state,'review_required');assert.equal(result.connection.state,'review_required');
});


test('only a definite rolled-back busy with no ledger grants before-intent proof; transport errors and existing intents do not',async()=>{
 const busy=fixture();const original=busy.db.rpc;busy.db.rpc=async(name,p)=>name==='blueedge_copy_begin'?{data:null,error:{message:'blueedge_copy_busy'}}:original(name,p);
 await assert.rejects(busy.bridge.handle(input),e=>e instanceof busy.CopyBeforeIntentError&&e.memberId===member&&e.sourceUserId===source&&e.requestId===requestId);assert.equal(busy.state.calls.length,0);
 const ambiguous=fixture();const previous=ambiguous.db.rpc;ambiguous.db.rpc=async(name,p)=>{if(name==='blueedge_copy_begin')throw Error('HTTP response lost');return previous(name,p);};
 await assert.rejects(ambiguous.bridge.handle(input),e=>!(e instanceof ambiguous.CopyBeforeIntentError));assert.equal(ambiguous.state.calls.length,0);
 const existing=fixture();await existing.bridge.handle(input);existing.state.ops[0].state='connected';const existingRpc=existing.db.rpc;
 existing.db.rpc=async(name,p)=>name==='blueedge_copy_begin'?{data:null,error:{message:'blueedge_copy_busy'}}:existingRpc(name,p);
 await assert.rejects(existing.bridge.handle(input),e=>!(e instanceof existing.CopyBeforeIntentError)&&e.code==='BLUEEDGE_COPY_BUSY');assert.equal(existing.state.calls.length,3);
});

test('a ledger appearing during the busy proof read prevents absence confirmation',async()=>{
 const f=fixture();const original=f.db.rpc;
 f.db.rpc=async(name,p)=>{if(name!=='blueedge_copy_begin')return original(name,p);await original(name,p);return {data:null,error:{message:'blueedge_copy_busy'}};};
 await assert.rejects(f.bridge.handle(input),e=>!(e instanceof f.CopyBeforeIntentError));assert.equal(f.state.calls.length,0);
});

test('empty first catalogue requires independent owner proof, then connects only on explicit activation',async()=>{
 const initial=status(false,false,{masters:[]});
 const f=fixture({reference:true,provider:(endpoint,id)=>endpoint==='get-user-status'?(id===receiver?status(true,true):initial):status(true,endpoint==='join-master-account')});
 const result=await f.bridge.handle(input);
 assert.equal(result.connection.state,'active');
 assert.deepEqual(f.state.calls.map(c=>[c.endpoint,c.id]),[['get-user-status',provider],['get-user-status',receiver],['connect-customer-copier',provider],['join-master-account',provider]]);
});
test('absent, foreign, offline or ambiguous reference never causes a connect or join',async()=>{
 const empty=status(false,false,{masters:[]});
 for(const ref of [null,status(false),status(true,false,{masters:[{id:'OTHER',subscribed:false}]}),status(true,false,{masters:[...status().masters,{id:'OTHER',subscribed:false}]})]){
  const f=fixture({reference:!!ref,provider:(_,id)=>id===receiver?ref:empty});
  const result=await f.bridge.handle(input);assert.equal(result.operation.state,'failed');
  assert(f.state.calls.every(c=>c.endpoint==='get-user-status'));
 }
});
test('status can release only a provably unsent legacy preflight and never activates it',async()=>{
 const empty=status(false,false,{masters:[]});
 let referenceOnline=false;
 const f=fixture({reference:true,provider:(_,id)=>id===receiver?status(referenceOnline,true):empty});
 await f.bridge.handle(input);
 referenceOnline=true;
 const op=f.state.ops[0];Object.assign(op,{state:'review_required',error_code:'UNEXPECTED_SUBSCRIPTION',observation:{isConnected:false,subscribed:false,lots:null}});
 for(const code of ['CONNECTION_UNCONFIRMED','SUBSCRIPTION_UNCONFIRMED','UNEXPECTED_SUBSCRIPTION']){
  op.error_code=code;const result=await f.bridge.handle({action:'status',memberId:member,sourceUserId:source,requestId});
  assert.equal(result.operation.state,code==='UNEXPECTED_SUBSCRIPTION'?'failed':'review_required');
 }
 assert.equal(op.error_code,'PREFLIGHT_RETRY');assert(f.state.calls.every(c=>c.endpoint==='get-user-status'));
});

test('operator source probe is read only at the partner and verifies both name and ID',async()=>{
 for(const [list,result] of [
  [[{id:'APPROVED',name:'source',subscribed:true}],'verified'],
  [[{id:'REPLACED',name:'Source',subscribed:true}],'id_mismatch'],
  [[{id:'APPROVED',name:'Wrong',subscribed:true}],'name_mismatch'],
  [[{id:'OTHER',name:'Other'}],'source_absent'],
  [[{id:'APPROVED',name:'Source'},{id:'UNKNOWN',name:'More'}],'verified']
 ]){
  const direct={...master,enabled:true,owner_id:proof,direct_name:'Source'};
  const f=fixture({direct,reference:true,provider:async()=>status(true,false,{masters:list})});
  const catalog=await f.bridge.handle({action:'catalog'});
  assert.equal(direct.verification,result);
  assert.deepEqual(f.state.calls.map(c=>c.endpoint),['get-user-status']);
  assert.ok(!JSON.stringify(catalog).includes('APPROVED'));
  await f.bridge.handle({action:'catalog'});
  assert.equal(f.state.calls.length,1);
 }
});

test('receiver availability and operator source availability are independent; the check never connects',async()=>{
 for(const [masters,expected] of [[[],'reference_offline'],[[{id:'APPROVED',name:'Source',subscribed:false}],'verified'],[[{id:'APPROVED',name:'Source'},{id:'x',name:'y'}],'verified']]){
  const direct={...master,enabled:true,owner_id:proof,direct_name:'Source'};
  const f=fixture({direct,reference:true,provider:async()=>status(false,false,{masters})});
  await f.bridge.handle({action:'catalog'});
  assert.equal(direct.verification,expected);
  assert.deepEqual(f.state.calls.map(c=>c.endpoint),['get-user-status']);
 }
});

test('native master on a shared licence uses only the approved id, never a sibling, and protects a new receiver on an anomalous reply',async()=>{
 for(const scenario of ['normal','wrong-name','foreign-before','foreign-after','empty-before','unapproved']){
  const direct={...master,id:'direct-test',enabled:true,owner_id:proof,direct_name:'Selected',verified_at:new Date().toISOString(),verification:scenario==='unapproved'?'unverified':'verified'};
  const f=fixture({direct,provider:async(ep,id,payload)=>{
   const first=ep==='get-user-status';
   const foreign=(first&&scenario==='foreign-before')||(!first&&scenario==='foreign-after');
   const masters=[{id:'OTHER',name:'Other',subscribed:foreign,lots:.01,mode:'fixed'},{id:'APPROVED',name:scenario==='wrong-name'?'Unexpected':'Selected',subscribed:ep==='join-master-account',lots:.03,mode:'fixed'}];
   return status(!first,false,{masters:scenario==='empty-before'&&first?[]:masters,paused:ep==='set-paused'});
  }});
  f.state.masters=[direct];
  const response=await f.bridge.handle({...input,masterId:direct.id});
  const calls=f.state.calls;
  if(['normal','empty-before'].includes(scenario)){
   assert.equal(response.connection.state,'active');
   assert.deepEqual(calls.map(c=>c.endpoint),['get-user-status','connect-customer-copier','join-master-account']);
   assert.deepEqual(plain(calls[2].payload.MasterAccounts),[{id:'APPROVED',lots:.03,lotMode:'fixed'}]);
  }else if(scenario==='foreign-after'){
   assert.deepEqual(calls.map(c=>c.endpoint),['get-user-status','connect-customer-copier','set-paused']);
   assert.deepEqual(plain(calls[2].payload),{Paused:true});
   assert.equal(response.connection.state,'review_required');
   assert.equal(response.operation.errorCode,'FOREIGN_PAUSED');
  }else{
   assert.deepEqual(calls.map(c=>c.endpoint),['get-user-status']);
   assert.notEqual(response.connection.state,'active');
  }
 }
});

test('catalogue retries only the operator read within 25 seconds and still verifies the exact source',async()=>{
 for(const outcome of ['verified','id_mismatch','timeout']){
  let now=Date.now();
  const clock=class extends Date{static now(){return now;}};
  const direct={...master,enabled:true,owner_id:proof,direct_name:'Source'};
  const waits=[];
  const f=fixture({direct,reference:true,clock,abortSignal:{timeout:ms=>({ms,aborted:false})},network:async(url,init)=>{
   assert.equal(url,'https://socialtradehubapp.com/Partner/get-user-status');
   assert.deepEqual(JSON.parse(init.body),{UserID:receiver,PartnerLicense:'TEST-PARTNER-LICENSE'});
   waits.push(init.signal.ms);
   if(waits.length===1||outcome==='timeout'){
    now+=init.signal.ms;init.signal.aborted=true;throw Error('timeout');
   }
   const id=outcome==='verified'?'APPROVED':'REPLACED';
   return Response.json({isTradingAccountConnected:true,isPaused:false,masterAccountsList:[{id,name:'Source',userIsSubscribed:true,lots:0.03}],errorMessage:''});
  }});
  const bridge=new f.CopyBridge({db:()=>f.db,provider:f.copyPartnerCall});
  const result=bridge.handle({action:'catalog'});
  if(outcome==='timeout'){
   await assert.rejects(result,e=>e.code==='CATALOG_TRANSIENT');
   assert.equal(direct.verified_at,undefined);
   assert.equal(direct.verification,undefined);
  }else{
   await result;assert.equal(direct.verification,outcome);
  }
  assert.deepEqual(waits,[15000,10000]);
  assert.equal(f.state.ops.length,0);
 }
});

test('only transient catalogue failures get a second read, never refusals or malformed data',async()=>{
 for(const [reply,code,attempts] of [
  [()=>new Response(null,{status:504}),'CATALOG_TRANSIENT',2],
  [()=>new Response(null,{status:403}),'UNKNOWN_RESULT',1],
  [()=>Response.json({errorMessage:'Invalid Partner License'}),'LICENCE',1],
  [()=>Response.json({errorMessage:''}),'UNKNOWN_RESULT',1],
 ]){
  let count=0;
  const direct={...master,enabled:true,owner_id:proof,direct_name:'Source'};
  const f=fixture({direct,reference:true,network:async()=>{count++;return reply();}});
  const bridge=new f.CopyBridge({db:()=>f.db,provider:f.copyPartnerCall});
  await assert.rejects(bridge.handle({action:'catalog'}),e=>e.code===code);
  assert.equal(count,attempts);
  assert.equal(direct.verified_at,undefined);
  assert.equal(f.state.ops.length,0);
 }
});

test('ordinary reads and trading writes keep their time limits and are never classified as catalogue retries',async()=>{
 const waits=[];
 const f=fixture({abortSignal:{timeout:ms=>({ms})},network:async(url,init)=>{
  waits.push(init.signal.ms);throw new DOMException('timeout','TimeoutError');
 }});
 for(const endpoint of ['get-user-status','connect-customer-copier','join-master-account','set-paused']){
  const payload=endpoint==='set-paused'?{Paused:true}:{};
  await assert.rejects(f.copyPartnerCall(endpoint,provider,payload,Date.now()+60000),e=>e.code==='UNKNOWN_RESULT'&&e.uncertain);
 }
 assert.deepEqual(waits,[10000,45000,30000,30000]);
});
