import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import test from 'node:test';
import ts from 'typescript';

const root=path.resolve(import.meta.dirname,'..');
const secret='12'.repeat(32),member='a'.repeat(24),source='11111111-1111-4111-8111-111111111111';
const proof='22222222-2222-4222-8222-222222222222',hosted='33333333-3333-4333-8333-333333333333',connection='44444444-4444-4444-8444-444444444444';
const requestId='55555555-5555-4555-8555-555555555555';
const broker={id:'broker-live',label:'Broker',platform:'MT5',server:'Broker-Live'};
const scope={memberId:member,sourceUserId:source};
const input={action:'connect',...scope,requestId,brokerId:broker.id,login:'123456',password:'only-a-test-password',currency:'USD',accountType:'demo',syncConsent:true,credentialMode:'investor'};
const plain=x=>JSON.parse(JSON.stringify(x));
function compile(file,modules,environment){
 const module={exports:{}};
 vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(root,file),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,esModuleInterop:true}}).outputText,{
  module,exports:module.exports,Buffer,Request,Response,Headers,TextDecoder,Date,AbortSignal,process:{env:environment},
  console:{log(){throw Error('NO_LOGGING');},error(){throw Error('NO_LOGGING');}},
  fetch(){throw Error('NETWORK_FORBIDDEN');},require(name){assert(Object.hasOwn(modules,name),name);return modules[name];},
 });return module.exports;
}
function fixture(options={}){
 const state={rows:{blueedge_journal_members:[],blueedge_journal_requests:[],investpro_mt_hosted:[],investpro_mt_connections:[],trading_accounts:[],trading_journal_effective:[]},calls:[],users:{},creates:[],queries:[]};
 class Query{
  constructor(table){this.table=table;this.filters=[];state.queries.push(this);}
  select(columns){this.columns=columns;return this;}
  eq(key,value){this.filters.push([key,value]);return this;}
  update(value){this.patch=value;return this;}
  order(){return this;}
  range(start,end){this.bounds=[start,end];return this;}
  execute(single=false){
   let rows=(state.rows[this.table]??[]).filter(row=>this.filters.every(([k,v])=>row[k]===v));
   if(this.patch)rows.forEach(row=>Object.assign(row,this.patch));
   if(this.bounds)rows=rows.slice(this.bounds[0],this.bounds[1]+1);
   if(options.foreignTrade&&this.table==='trading_journal_effective')rows=[{user_id:'foreign',account_id:7,sync_connection_id:connection}];
   if(options.revokeAfterHistory&&this.table==='trading_journal_effective')state.rows.investpro_mt_connections[0].revoked=true;
   return {data:single?rows[0]??null:rows,error:null};
  }
  async maybeSingle(){return this.execute(true);}
  then(resolve,reject){return Promise.resolve(this.execute()).then(resolve,reject);}
 }
 const db={from(table){return new Query(table);},auth:{admin:{
  async getUserById(id){if(options.authUnavailable)return {data:{user:null},error:{status:503,message:'SECRET'}};
   return state.users[id]?{data:{user:state.users[id]},error:null}:{data:{user:null},error:{status:404}};},
  async createUser(attributes){state.creates.push(attributes);if(!options.createUnconfirmed)state.users[attributes.id]={...attributes,email_confirmed_at:null,banned_until:'2126-01-01T00:00:00Z'};
   return options.ambiguousCreate?{data:{user:null},error:{status:503}}:{data:{user:state.users[attributes.id]},error:null};},
 }},async rpc(name,p){state.calls.push({name,p});
  if(name==='blueedge_journal_reserve'){
   if(!state.rows.blueedge_journal_members.length)state.rows.blueedge_journal_members.push({member_id:member,source_user_id:source,identity_proof:proof,identity_ready:false,hosted_id:null,connection_id:null,account_id:null,last_request_id:null});
   return {data:state.rows.blueedge_journal_members[0],error:null};
  }
  assert.equal(name,'blueedge_journal_connect');
  Object.assign(state.rows.blueedge_journal_members[0],{hosted_id:hosted,connection_id:connection,account_id:7,last_request_id:p.p_request});
  state.rows.blueedge_journal_requests.push({member_id:member,request_id:p.p_request});
  state.rows.trading_accounts=[{id:7,user_id:source,current_balance:1000}];
  state.rows.investpro_mt_hosted=[{id:hosted,user_id:source,connection_id:connection,active:true,status:'running',equity:1000,open_positions:null}];
  state.rows.investpro_mt_connections=[{id:connection,user_id:source,account_id:7,platform:'MT5',login:'123456',server:broker.server,currency:'USD',revoked:false,last_sync:new Date().toISOString(),observed_at:new Date().toISOString()}];
  return {data:{hostedId:hosted,replayed:false},error:null};
 }};
 const env={BLUEEDGE_BRIDGE_SECRET:secret,METASYNC_HOSTED_ENCRYPTION_KEY:'34'.repeat(32),METASYNC_HOSTED_WORKER_TOKEN:'56'.repeat(32),NEXT_PUBLIC_SUPABASE_URL:'https://abcdefghijklmnopqrst.supabase.co',SUPABASE_SERVICE_ROLE_KEY:'server-test-key',...options.env};
 const implementation=compile('lib/blueedge/journal-bridge.ts',{'node:crypto':crypto,'@supabase/supabase-js':{createClient:()=>db},'@/lib/metasync/hosted':{awaitingInstall:()=>false,seal:()=> 'sealed'},'@/lib/metasync/server-catalog':{serverCatalog:async()=>options.catalog??[broker]},'@/lib/metasync/hosted-freshness':{HOSTED_SYNC_STALE_MS:900000}},env);
 const bridge=new implementation.JournalBridge();
 const route=compile('app/api/blueedge/journal/route.ts',{'@/lib/blueedge/journal-bridge':implementation},env);
 return {state,bridge,...implementation,route};
}
function request(body,headers={}){return new Request('https://investprotrading.fr/api/blueedge/journal',{method:'POST',headers:{'content-type':'application/json',authorization:'Bearer '+secret,...headers},body:JSON.stringify(body)});}

test('bridge rejects absent credentials, foreign browser origins, previews and malformed/oversize bodies before DB work',async()=>{
 for(const [options,headers,status] of [[{}, {authorization:'Bearer wrong'},401],[{}, {origin:'https://fxblueedge.com'},403],[{env:{VERCEL_ENV:'preview'}},{},503],[{env:{BLUEEDGE_BRIDGE_SECRET:''}},{},503]]){
  const f=fixture(options),response=await f.route.POST(request({action:'catalog'},headers));assert.equal(response.status,status);assert.equal(f.state.calls.length,0);
 }
 const f=fixture();assert.equal((await f.route.POST(request({action:'catalog',unused:'x'.repeat(9000)}))).status,413);
 assert.equal((await f.route.POST(request({action:'catalog'},{'content-type':'text/plain'}))).status,400);
 assert.equal(f.state.calls.length,0);
});

test('catalog requires no Auth creation; connection creates only a banned proof-bound technical identity',async()=>{
 const f=fixture();assert.equal((await f.bridge.handle({action:'catalog'})).brokers.length,1);assert.equal(f.state.creates.length,0);
 const result=await f.bridge.handle(input);
 assert.equal(result.connection.requestId,requestId);assert.equal(result.connection.status,'connected');assert.equal(result.connection.metrics.openPositionsCount,null);assert.equal(result.connection.metrics.openPositionDetailsAvailable,false);
 assert.equal(f.state.creates.length,1);const identity=f.state.creates[0];assert.equal(identity.id,source);assert.equal(identity.email_confirm,false);assert.equal(identity.ban_duration,'876000h');assert(!Object.hasOwn(identity,'password'));
 assert.deepEqual(plain(identity.app_metadata),{source:'blueedge_bridge',blueedge_member_id:member,blueedge_identity_proof:proof});
 const call=f.state.calls.find(x=>x.name==='blueedge_journal_connect');assert.equal(call.p.p_allow_trading,false);assert.equal(call.p.p_secret,'sealed');assert.equal(call.p.p_source,source);
 assert(!JSON.stringify(result).includes(input.password));assert(!JSON.stringify(result).includes(proof));
});

test('trading password needs separate explicit consent and invalid requests never provision',async()=>{
 for(const change of [{credentialMode:'trading'},{syncConsent:false},{brokerId:'https://attacker.invalid'},{login:'1e6'},{requestId:'bad'},{extra:'unexpected'}]){
  const f=fixture();await assert.rejects(f.bridge.handle({...input,...change}),e=>e.status===400);assert.equal(f.state.calls.length,0);
 }
 const f=fixture();await f.bridge.handle({...input,credentialMode:'trading',tradingPasswordConsent:true});assert.equal(f.state.calls.at(-1).p.p_allow_trading,true);
});

test('an unrelated existing Auth user is never reused, modified or granted a hosted job',async()=>{
 const f=fixture();f.state.users[source]={id:source,email:'real@example.invalid',app_metadata:{},banned_until:'2126-01-01T00:00:00Z'};
 await assert.rejects(f.bridge.handle(input),e=>e.code==='IDENTITY_UNCONFIRMED');assert.equal(f.state.creates.length,0);assert(!f.state.calls.some(c=>c.name==='blueedge_journal_connect'));
});

test('uncertain Auth create reconciles exact reserved UUID, while auth outage never triggers creation',async()=>{
 const f=fixture({ambiguousCreate:true});await f.bridge.handle(input);assert.equal(f.state.creates.length,1);
 const missing=fixture({ambiguousCreate:true,createUnconfirmed:true});await assert.rejects(missing.bridge.handle(input),e=>e.code==='IDENTITY_UNCONFIRMED');assert.equal(missing.state.creates.length,1);assert(!missing.state.calls.some(c=>c.name==='blueedge_journal_connect'));
 const outage=fixture({authUnavailable:true});await assert.rejects(outage.bridge.handle(input),e=>e.status===503);assert.equal(outage.state.creates.length,0);
});

test('status is scoped to the member/source pair and never invents freshness',async()=>{
 const f=fixture();await f.bridge.handle(input);
 assert.equal((await f.bridge.handle({action:'status',memberId:'b'.repeat(24),sourceUserId:source})).connection,null);
 f.state.rows.investpro_mt_connections[0].observed_at=new Date(Date.now()-901000).toISOString();
 assert.equal((await f.bridge.handle({action:'status',...scope})).connection.status,'stale');
 f.state.rows.investpro_mt_connections[0].revoked=true;assert.equal((await f.bridge.handle({action:'status',...scope})).connection.status,'stopped');
});

test('status reads an exact durable request without echoing unconfirmed input as evidence',async()=>{
 const f=fixture();await f.bridge.handle(input);
 const confirmed=await f.bridge.handle({action:'status',...scope,requestId});assert.equal(confirmed.requestStatus,'confirmed');assert.equal(confirmed.connection.requestId,requestId);
 const unknown='66666666-6666-4666-8666-666666666666';const pending=await f.bridge.handle({action:'status',...scope,requestId:unknown});assert.equal(pending.requestStatus,'not_found');assert.equal(pending.requestId,unknown);assert.equal(pending.connection.requestId,requestId);
 const other=await f.bridge.handle({action:'status',memberId:'b'.repeat(24),sourceUserId:source,requestId});assert.equal(other.requestStatus,'not_found');
});

test('history retains original schema and validates owner/account/connection before and after read',async()=>{
 const f=fixture();await f.bridge.handle(input);
 const rows=[1,2].map(id=>({id,user_id:source,account_id:7,sync_connection_id:connection,sync_external_id:'mt5:'+id,symbol:'EURUSD',result_amount:10,trade_date:'2026-12-01'}));
 f.state.rows.trading_journal_effective=rows;
 const result=await f.bridge.handle({action:'history',...scope,limit:1});assert.deepEqual(plain(result.trades),[rows[0]]);assert.equal(result.nextOffset,1);
 const query=f.state.queries.find(x=>x.table==='trading_journal_effective');assert.deepEqual(query.filters,[['user_id',source],['account_id',7],['sync_connection_id',connection]]);assert(!query.columns.includes('secret'));
 for(const option of ['foreignTrade','revokeAfterHistory']){
  const f=fixture({[option]:true});await f.bridge.handle(input);await assert.rejects(f.bridge.handle({action:'history',...scope}));
 }
});

test('route never exposes unexpected exception details',async()=>{
 const f=fixture();f.bridge.handle=()=>{throw Error('private password');};
 const route=compile('app/api/blueedge/journal/route.ts',{'@/lib/blueedge/journal-bridge':{...f,JournalBridge:class{async handle(){throw Error('private password');}}}},{});
 const response=await route.POST(request({action:'catalog'}));assert.equal(response.status,503);assert(!JSON.stringify(await response.json()).includes('private password'));
});


test('catalog collapses identical IDs, excludes conflicting IDs and connect uses the exact same catalogue',async()=>{
 const duplicate={...broker,label:'Broker display alias'};
 const conflict={id:'fallback-mt5-pu-prime-10',label:'PU Prime',platform:'MT5',server:'PUPrime-Live 2'};
 const rows=[broker,duplicate,conflict,{...conflict,server:'PUPrime-Live 10'}];
 const f=fixture({catalog:rows});
 const result=await f.bridge.handle({action:'catalog'});
 assert.deepEqual(plain(result.brokers).map(x=>x.id),[broker.id]);
 await assert.rejects(f.bridge.handle({...input,brokerId:conflict.id}),e=>e.status===400);
 assert.equal(f.state.creates.length,0);assert.equal(f.state.calls.length,0);
 await f.bridge.handle(input);
 const call=f.state.calls.find(x=>x.name==='blueedge_journal_connect');
 assert.equal(call.p.p_broker,broker.id);assert.equal(call.p.p_server,broker.server);
 const reverse=fixture({catalog:[...rows].reverse()});
 assert.deepEqual(plain((await reverse.bridge.handle({action:'catalog'})).brokers).map(x=>x.id),[broker.id]);
 const platform=fixture({catalog:[broker,{...broker,platform:'MT4'}]});
 assert.equal((await platform.bridge.handle({action:'catalog'})).brokers.length,0);
});

test('ready installation requires exact template ID, platform and server; no implicit special-case green status',async()=>{
 for(const [templates,pending] of [[[],true],[[broker],false],[[{...broker,server:'Wrong-Server'}],true],[[{...broker,platform:'MT4'}],true],[[broker,{...broker,server:'Wrong-Server'}],true],[[broker,{...broker}],false]]){
  const f=fixture({env:{METASYNC_HOSTED_BROKERS:JSON.stringify(templates)}});
  assert.equal((await f.bridge.handle({action:'catalog'})).brokers[0].pending,pending);
 }
 const f=fixture({env:{METASYNC_HOSTED_BROKERS:'broken'}});
 assert.equal(f.bridgeBrokerPending({id:'bullwaves-mt5-live',label:'Bullwaves',platform:'MT5',server:'BullWaves-LIVE'}),true);
});
