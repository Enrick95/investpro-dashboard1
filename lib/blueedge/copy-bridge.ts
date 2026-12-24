import { createHmac, randomUUID } from 'node:crypto';
import { createClient, type SupabaseClient } from '@supabase/supabase-js';
import { BridgeError } from '@/lib/blueedge/journal-bridge';

type Obj=Record<string,unknown>;
type Master={id:string;label:string;provider_master_id:string};
type ProviderMaster={id:string;name?:string;subscribed:boolean;lots:number;mode:'fixed'|'mirror'|null};
type ProviderStatus={connected:boolean;paused:boolean;masters:ProviderMaster[]};
type Link={member_id:string;source_user_id:string;receiver_id:string;provider_user_id:string;platform:string;login:string;server:string;last_request_id:string;connected:boolean};
type Observation={isConnected:boolean;isPaused:boolean;subscribed:boolean;lots:number|null;lotMode:string|null;observedAt:string};
type Operation={member_id:string;request_id:string;fingerprint:string;master_id:string;provider_master_id:string;lots:number|string;state:string;lease_token:string;needs_connect:boolean;error_code:string;observation:Observation|null;reconcile_after:string};
type Snapshot={link:Link;operation:Operation};
type Dependencies={db:()=>SupabaseClient;provider:typeof copyPartnerCall};
const UUID=/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/;
const STATES=['prepared','connecting','connected','subscribing','confirmed','failed','uncertain','review_required'];
const LINK_COLUMNS='member_id,source_user_id,receiver_id,provider_user_id,platform,login,server,last_request_id,connected';
const OP_COLUMNS='member_id,request_id,fingerprint,master_id,provider_master_id,lots,state,lease_token,needs_connect,error_code,observation,reconcile_after';
const unavailable=()=>new BridgeError(503,'COPY_UNAVAILABLE','La connexion à la copie est momentanément indisponible.');
const invalid=()=>new BridgeError(400,'INVALID_REQUEST','La demande de copie est invalide.');
const obj=(v:unknown):v is Obj=>!!v&&typeof v==='object'&&!Array.isArray(v);
// The dashboard uses upper-case GUIDs, the partner API can return either case.
const sourceId=(id:string)=>UUID.test(id.toLowerCase())?id.toUpperCase():id;
const text=(v:unknown,max:number):v is string=>typeof v==='string'&&v.length>0&&v.length<=max&&!/[\x00-\x1f\x7f]/.test(v);
function exact(value:Obj,required:string[],optional:string[]=[]){if(required.some(k=>!Object.hasOwn(value,k))||Object.keys(value).some(k=>!required.includes(k)&&!optional.includes(k)))throw invalid();}
function configured(){return /^[a-f0-9]{64}$/.test(process.env.BLUEEDGE_BRIDGE_SECRET??'')&&text(process.env.STH_PARTNER_LICENSE,4096);}
function maxLots(){const value=Number(process.env.STH_MAX_LOTS??'0.10');if(!Number.isFinite(value)||value<=0||value>100)throw unavailable();return value;}
function database(){
 const url=process.env.NEXT_PUBLIC_SUPABASE_URL??'',key=process.env.SUPABASE_SERVICE_ROLE_KEY??'';
 if(!/^https:\/\/[a-z0-9]{20}\.supabase\.co$/.test(url)||!key||key.startsWith('sb_publishable_'))throw unavailable();
 return createClient(url,key,{auth:{persistSession:false,autoRefreshToken:false},global:{fetch:(input,init)=>fetch(input,{...init,redirect:'error',signal:AbortSignal.timeout(10000)})}});
}
function sql(error:{message?:string}|null){
 if(!error)return;
 const messages:Record<string,string>={blueedge_copy_busy:'Une autre demande est en cours. Vérifiez le statut avant de continuer.',blueedge_copy_unresolved:'Une opération reste à vérifier par l’équipe.',blueedge_copy_identity:'Ce compte de copie doit être vérifié avant tout changement.',blueedge_request_conflict:'Cette référence correspond à une autre demande.',blueedge_copy_master:'Ce compte maître n’est plus disponible.',blueedge_copy_lease_expired:'Le délai de cette demande est écoulé. Vérifiez le statut.',blueedge_not_ready:'L’identité du membre doit être vérifiée.'};
 const message=messages[error.message??''];if(message)throw new BridgeError(409,(error.message??'').toUpperCase(),message);throw unavailable();
}
export class CopyProviderError extends Error {constructor(public readonly code:string,public readonly uncertain:boolean){super(code);}}
export class CopyBeforeIntentError extends BridgeError {
 constructor(public readonly memberId:string,public readonly sourceUserId:string,public readonly requestId:string){super(409,'COPY_BUSY','Une autre demande est en cours. Aucune activation n’a été envoyée pour cette demande.');}
}


/** Fixed destination and request format from https://socialtradehub.com/partners/. */
const CATALOG_ATTEMPT_MS=15000;
const CATALOG_BUDGET_MS=25000;
export async function copyPartnerCall(endpoint:string,user:string,payload:Obj,deadline:number,purpose?:'catalog'):Promise<ProviderStatus>{
 if(endpoint==='set-paused'&&(payload.Paused!==true||Object.keys(payload).length!==1))throw new CopyProviderError('NOT_CONFIGURED',false);
 if(!['get-user-status','connect-customer-copier','join-master-account','set-paused'].includes(endpoint)||!UUID.test(user)||!configured())throw new CopyProviderError('NOT_CONFIGURED',false);
 const catalogRead=endpoint==='get-user-status'&&purpose==='catalog';
 const timeout=Math.min(catalogRead?CATALOG_ATTEMPT_MS:endpoint==='get-user-status'?10000:endpoint==='connect-customer-copier'?45000:30000,deadline-Date.now());
 if(timeout<1000)throw new CopyProviderError('DEADLINE',false);
 const signal=AbortSignal.timeout(timeout);
 try{
  const response=await fetch('https://socialtradehubapp.com/Partner/'+endpoint,{method:'POST',redirect:'error',cache:'no-store',headers:{'Content-Type':'application/json','Accept':'application/json'},
   body:JSON.stringify({...payload,UserID:user,PartnerLicense:process.env.STH_PARTNER_LICENSE}),signal});
  if(catalogRead&&[408,502,503,504].includes(response.status))throw new CopyProviderError('CATALOG_TRANSIENT',true);
  if(!response.ok||!/^application\/json(?:;|$)/i.test(response.headers.get('content-type')??''))throw new CopyProviderError('UNKNOWN_RESULT',true);
  const reader=response.body?.getReader();if(!reader)throw new CopyProviderError('UNKNOWN_RESULT',true);
  const chunks:Uint8Array[]=[];let size=0;
  for(;;){const {done,value}=await reader.read();if(done)break;size+=value.length;if(size>65536){await reader.cancel();throw new CopyProviderError('UNKNOWN_RESULT',true);}chunks.push(value);}
  const body:unknown=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(Buffer.concat(chunks)));
  if(!obj(body)||typeof body.errorMessage!=='string')throw new CopyProviderError('UNKNOWN_RESULT',true);
  if(body.errorMessage){const e=body.errorMessage.toLowerCase();throw new CopyProviderError(e.includes('busy')?'BUSY':e.includes('license')||e.includes('wrong service')?'LICENCE':e.includes('maximum limit')?'CAPACITY':e.includes('server not found')?'SERVER':'PROVIDER_REJECTED',false);}
  if(typeof body.isTradingAccountConnected!=='boolean'||typeof body.isPaused!=='boolean'||!Array.isArray(body.masterAccountsList)||body.masterAccountsList.length>500)throw new CopyProviderError('UNKNOWN_RESULT',true);
  const seen=new Set<string>();const masters:ProviderMaster[]=body.masterAccountsList.map((m:unknown)=>{
   if(!obj(m)||!text(m.id,200)||seen.has(sourceId(m.id))||typeof m.userIsSubscribed!=='boolean'||!['fixed','mirror',null,undefined].includes(m.lotMode as string|null|undefined))throw new CopyProviderError('UNKNOWN_RESULT',true);
   const lots=typeof m.lots==='number'?m.lots:typeof m.lots==='string'&&/^\d+(?:\.\d+)?$/.test(m.lots)?Number(m.lots):NaN;
   if(!Number.isFinite(lots)||lots<0||lots>1000000)throw new CopyProviderError('UNKNOWN_RESULT',true);seen.add(sourceId(m.id));
   return {id:sourceId(m.id),...(text(m.name,200)?{name:m.name}:{}),subscribed:m.userIsSubscribed,lots,mode:(m.lotMode??null) as ProviderMaster['mode']};
  });return {connected:body.isTradingAccountConnected,paused:body.isPaused,masters};
 }catch(error){
  if(error instanceof CopyProviderError)throw error;
  if(catalogRead&&(signal.aborted||(obj(error)&&error.name==='TimeoutError')))throw new CopyProviderError('CATALOG_TRANSIENT',true);
  throw new CopyProviderError('UNKNOWN_RESULT',true);
 }
}

export class CopyBridge{
 constructor(private readonly deps:Dependencies={db:database,provider:copyPartnerCall}){}
 private async identity(db:SupabaseClient,member:string,source:string){
  const reserved=await db.rpc('blueedge_journal_reserve',{p_member:member,p_source:source});sql(reserved.error);
  const proof=reserved.data?.identity_proof;if(reserved.data?.member_id!==member||reserved.data?.source_user_id!==source||typeof proof!=='string'||!UUID.test(proof))throw unavailable();
  const email='blueedge-'+member+'@members.fxblueedge.invalid';let response=await db.auth.admin.getUserById(source);
  if(response.error){if(response.error.status!==404)throw unavailable();try{await db.auth.admin.createUser({id:source,email,email_confirm:false,ban_duration:'876000h',app_metadata:{source:'blueedge_bridge',blueedge_member_id:member,blueedge_identity_proof:proof}});}catch{/* Reconcile the reserved identity, never repeat create here. */}response=await db.auth.admin.getUserById(source);}
  const user=response.data?.user,ban=(user as unknown as Obj|null)?.banned_until;
  if(response.error||!user||user.id!==source||user.email!==email||user.email_confirmed_at||user.app_metadata?.source!=='blueedge_bridge'||user.app_metadata?.blueedge_member_id!==member||user.app_metadata?.blueedge_identity_proof!==proof||typeof ban!=='string'||!Number.isFinite(Date.parse(ban))||Date.parse(ban)<Date.now()+86400000)throw new BridgeError(409,'IDENTITY_UNCONFIRMED','L’identité technique doit être vérifiée.');
  const marked=await db.from('blueedge_journal_members').update({identity_ready:true}).eq('member_id',member).eq('source_user_id',source).eq('identity_proof',proof).select('member_id');sql(marked.error);if(!Array.isArray(marked.data)||marked.data.length!==1)throw unavailable();
 }
 private async catalog(db:SupabaseClient):Promise<Master[]>{
  const result=await db.rpc('blueedge_copy_catalog');sql(result.error);
  if(!Array.isArray(result.data)||result.data.length>50)throw unavailable();const seen=new Set();
  return result.data.map((m:unknown)=>{if(!obj(m)||!text(m.id,60)||!text(m.label,120)||!text(m.provider_master_id,200)||seen.has(m.id))throw unavailable();seen.add(m.id);return m as Master;});
 }
 // The provider may return an empty catalogue for a brand new receiver.
 // Cross-check only the approved owner's connected receiver, never another
 // customer's accounts. No subscription or credential is sent by this probe.
 // Only probes an operator-declared source. No subscriber data, provider IDs or
 // account lists are exposed in the catalogue. A probe cannot place orders.
 private async readSourceCatalog(referenceId:string){
  // Only retry this read of the operator's catalogue. A member operation or
  // a provider mutation must never be replayed after an ambiguous response.
  const deadline=Date.now()+CATALOG_BUDGET_MS;
  const read=()=>this.deps.provider('get-user-status',referenceId,{},deadline,'catalog');
  try{return await read();}
  catch(error){
   if(!(error instanceof CopyProviderError)||error.code!=='CATALOG_TRANSIENT'||deadline-Date.now()<1000)throw error;
   return read();
  }
 }
 private async verifyDirect(db:SupabaseClient){
  const q=await db.from('blueedge_copy_masters').select('id,owner_id,provider_master_id,direct_name,verified_at,verification').eq('enabled',true);
  sql(q.error);
  for(const entry of q.data??[]){
   if(!entry.direct_name||!UUID.test(entry.owner_id)||!text(entry.provider_master_id,200))continue;
   if(Date.now()-Date.parse(entry.verified_at||'')<90000)continue;
   let verdict='no_reference';
   const ref=await db.from('copier_receivers').select('provider_user_id').eq('user_id',entry.owner_id).eq('status','connected')
    .order('last_connected_at',{ascending:false,nullsFirst:false}).limit(1).maybeSingle();
   sql(ref.error);
   if(ref.data&&UUID.test(ref.data.provider_user_id)){
    const live=await this.readSourceCatalog(ref.data.provider_user_id);
    const matches=live.masters.filter(m=>m.id===entry.provider_master_id);
    const byName=live.masters.filter(m=>m.name?.trim().toLowerCase()===entry.direct_name.trim().toLowerCase());
    // Connection is a property of the reference receiver. The source catalogue
    // belongs to the licence and is also returned for disconnected receivers.
    verdict=!live.connected&&!live.masters.length?'reference_offline':!matches.length?(byName.length?'id_mismatch':'source_absent'):
      (matches.length!==1||byName.length!==1||byName[0]!==matches[0])?'name_mismatch':
       'verified';
   }
   const result=await db.from('blueedge_copy_masters').update({verified_at:new Date().toISOString(),verification:verdict})
    .eq('id',entry.id).eq('enabled',true).eq('owner_id',entry.owner_id).eq('provider_master_id',entry.provider_master_id).eq('direct_name',entry.direct_name);
   sql(result.error);
  }
 }
 private async firstSource(db:SupabaseClient,master:Master,deadline:number):Promise<string>{
  const approved=await this.catalog(db);
  if(approved.length!==1||approved[0].id!==master.id||approved[0].provider_master_id!==master.provider_master_id)return 'INITIAL_ROUTING_UNCONFIRMED';
  const owner=await db.from('blueedge_copy_masters').select('owner_id').eq('id',master.id).eq('provider_master_id',master.provider_master_id).eq('enabled',true).maybeSingle();
  sql(owner.error);
  if(!owner.data||!UUID.test(owner.data.owner_id))return 'NO_REFERENCE';
  const reference=await db.from('copier_receivers').select('provider_user_id').eq('user_id',owner.data.owner_id).eq('status','connected')
   .order('last_connected_at',{ascending:false,nullsFirst:false}).limit(1).maybeSingle();
  sql(reference.error);
  if(!reference.data||!UUID.test(reference.data.provider_user_id))return 'NO_REFERENCE';
  const status=await this.deps.provider('get-user-status',reference.data.provider_user_id,{},deadline);
  if(!status.connected)return 'REFERENCE_OFFLINE';
  if(!status.masters.some(m=>m.id===master.provider_master_id))return 'MASTER_NOT_VISIBLE';
  if(status.masters.length!==1)return 'INITIAL_ROUTING_UNCONFIRMED';
  return 'SOURCE_VERIFIED';
 }
 private async checkInitial(db:SupabaseClient,master:Master,before:ProviderStatus,deadline:number){
  // The documented masterAccountsList is the whole licence, not a list of
  // subscriptions. A native source has separate operator and live proofs.
  // Never pick the first master, infer consent, or replace a prior subscription.
  if(master.id.startsWith('direct-')){
   const record=await db.from('blueedge_copy_masters').select('direct_name,verification,verified_at')
    .eq('id',master.id).eq('provider_master_id',master.provider_master_id).eq('enabled',true).maybeSingle();
   sql(record.error);
   const v=record.data;
   if(!v||v.verification!=='verified'||!text(v.direct_name,100)||!(Date.parse(v.verified_at)>Date.now()-600000))return 'INITIAL_ROUTING_UNCONFIRMED';
   const approved=await this.catalog(db);
   if(approved.length!==1||approved[0].id!==master.id||approved[0].provider_master_id!==master.provider_master_id)return 'INITIAL_ROUTING_UNCONFIRMED';
   if(before.connected||before.paused||before.masters.some(m=>m.subscribed))return 'EXISTING_PROVIDER_IDENTITY';
   if(before.masters.length){
    const hits=before.masters.filter(m=>m.name?.trim().toLowerCase()===v.direct_name.trim().toLowerCase());
    if(hits.length!==1||hits[0].id!==master.provider_master_id)return 'MASTER_NOT_VISIBLE';
   }
   return 'SOURCE_VERIFIED';
  }
  if(before.masters.length===0)return this.firstSource(db,master,deadline);
  if(!before.masters.some(m=>m.id===master.provider_master_id))return 'MASTER_NOT_VISIBLE';
  return before.masters.length===1?'SOURCE_VERIFIED':'INITIAL_ROUTING_UNCONFIRMED';
 }
 private snapshot(value:unknown,member:string,source:string):Snapshot{
  if(!obj(value)||!obj(value.link)||!obj(value.operation))throw unavailable();const l=value.link,o=value.operation;
  if(l.member_id!==member||l.source_user_id!==source||o.member_id!==member||l.last_request_id!==o.request_id
   ||!['receiver_id','provider_user_id'].every(k=>typeof l[k]==='string'&&UUID.test(l[k] as string))
   ||!['request_id','lease_token'].every(k=>typeof o[k]==='string'&&UUID.test(o[k] as string))||!STATES.includes(String(o.state))
   ||!text(o.provider_master_id,200)||!text(o.master_id,60)||!text(l.login,10)||!text(l.server,120)||!['MT4','MT5'].includes(String(l.platform))
   ||!Number.isFinite(Number(o.lots))||Number(o.lots)<=0||typeof o.reconcile_after!=='string'||!Number.isFinite(Date.parse(o.reconcile_after)))throw unavailable();
  return value as unknown as Snapshot;
 }
 private async read(db:SupabaseClient,member:string,source:string):Promise<Snapshot|null>{
  const l=await db.from('blueedge_copy_links').select(LINK_COLUMNS).eq('member_id',member).eq('source_user_id',source).maybeSingle();sql(l.error);if(!l.data)return null;
  const receiver=await db.from('copier_receivers').select('id').eq('id',l.data.receiver_id).eq('user_id',source).eq('provider_user_id',l.data.provider_user_id).eq('platform',l.data.platform).eq('login',l.data.login).eq('server',l.data.server).maybeSingle();sql(receiver.error);if(!receiver.data)throw unavailable();
  const o=await db.from('blueedge_copy_operations').select(OP_COLUMNS).eq('member_id',member).eq('request_id',l.data.last_request_id).maybeSingle();sql(o.error);
  return this.snapshot({link:l.data,operation:o.data},member,source);
 }
 private observation(status:ProviderStatus,op:Operation):Observation{
  const selected=status.masters.find(m=>m.id===op.provider_master_id);
  return {isConnected:status.connected,isPaused:status.paused,subscribed:selected?.subscribed===true,lots:selected?.lots??null,lotMode:selected?.mode??null,observedAt:new Date().toISOString()};
 }
 private matches(status:ProviderStatus,op:Operation){const m=status.masters.find(m=>m.id===op.provider_master_id);return status.connected&&!status.paused&&!!m?.subscribed&&m.mode==='fixed'&&Math.abs(m.lots-Number(op.lots))<1e-10&&!status.masters.some(x=>x.id!==op.provider_master_id&&x.subscribed);}
 private unexpected(status:ProviderStatus,op:Operation){return status.masters.some(x=>x.id!==op.provider_master_id&&x.subscribed);}
 // A fresh receiver must never be reported as following an unexpected source.
 // Attempt a protective pause only for this newly provisioned identity. Never
 // touch an existing receiver, perform a disconnect or retry a mutation here.
 private async protectFresh(s:Snapshot,current:ProviderStatus,deadline:number){
  if(!s.operation.needs_connect||!current.connected||current.paused||!this.unexpected(current,s.operation))return current;
  try{return await this.deps.provider('set-paused',s.link.provider_user_id,{Paused:true},deadline);}
  catch{return current;}
 }
 private async transition(db:SupabaseClient,s:Snapshot,state:string,code='',observation:Observation|null=null){
  const result=await db.rpc('blueedge_copy_transition',{p_member:s.link.member_id,p_source:s.link.source_user_id,p_request:s.operation.request_id,p_token:s.operation.lease_token,p_expected:s.operation.state,p_state:state,p_code:code,p_observation:observation});sql(result.error);
  return this.snapshot(result.data,s.link.member_id,s.link.source_user_id);
 }
 private dto(member:string,source:string,s:Snapshot|null,live?:ProviderStatus,masterAllowed=true){
  if(!s)return {memberId:member,sourceUserId:source,connection:null,operation:null};
  const op=s.operation,observed=live?this.observation(live,op):op.observation;
  const unresolved=['prepared','connecting','subscribing','uncertain'].includes(op.state);
  const active=op.state==='confirmed'&&!!observed?.isConnected&&!observed.isPaused&&observed.subscribed&&observed.lotMode==='fixed'&&Math.abs(Number(observed.lots)-Number(op.lots))<1e-10&&(!live||!this.unexpected(live,op));
  const state=op.state==='failed'&&op.needs_connect&&!observed?.isConnected&&!observed?.subscribed&&!observed?.isPaused&&!live?.masters.some(x=>x.subscribed)?'failed':!masterAllowed||live&&this.unexpected(live,op)?'review_required':unresolved?'uncertain':op.state==='review_required'?'review_required':op.state==='failed'?'failed':active?'active':observed?.isPaused?'paused':observed?.isConnected?'connected':'not_connected';
  return {memberId:member,sourceUserId:source,connection:{requestId:op.request_id,masterId:op.master_id,platform:s.link.platform,login:s.link.login,server:s.link.server,state,lots:Number(op.lots),isConnected:observed?.isConnected??false,isPaused:observed?.isPaused??false,observedAt:observed?.observedAt??null,reconcileAfter:unresolved?op.reconcile_after:null},
   operation:{requestId:op.request_id,state:op.state,canContinue:masterAllowed&&op.state==='connected'&&observed?.isConnected===true&&!observed.isPaused&&(!live||!this.unexpected(live,op)),errorCode:op.error_code||null}};
 }
 async handle(input:Obj):Promise<Obj>{
  if(!configured())throw unavailable();const db=this.deps.db();
  if(input.action==='catalog'){exact(input,['action']);await this.verifyDirect(db);const masters=await this.catalog(db);return {configured:true,maxLots:maxLots(),masters:masters.map(({id,label})=>({id,label}))};}
  if(typeof input.memberId!=='string'||!(/^[a-f0-9]{24}$/.test(input.memberId))||typeof input.sourceUserId!=='string'||!UUID.test(input.sourceUserId))throw invalid();
  const member=input.memberId,source=input.sourceUserId,deadline=Date.now()+100000;
  if(input.action==='status'){
   exact(input,['action','memberId','sourceUserId'],['requestId']);if(input.requestId!==undefined&&(typeof input.requestId!=='string'||!UUID.test(input.requestId)))throw invalid();
   let s=await this.read(db,member,source);if(!s)return this.dto(member,source,null);
   if(input.requestId!==undefined&&input.requestId!==s.operation.request_id)throw new BridgeError(409,'REQUEST_CHANGED','La demande courante a changé.');
   const live=await this.deps.provider('get-user-status',s.link.provider_user_id,{},deadline);
   const current=await this.read(db,member,source);if(!current||current.operation.request_id!==s.operation.request_id||current.link.provider_user_id!==s.link.provider_user_id)throw new BridgeError(409,'REQUEST_CHANGED','La demande courante a changé.');s=current;
   const allowed=(await this.catalog(db)).some(m=>m.id===s!.operation.master_id&&m.provider_master_id===s!.operation.provider_master_id);
   // Earlier versions quarantined a missing source as a foreign subscription
   // before any connect call. Reconcile only that precise preflight failure.
   // Terminal failure releases no trade: a new activation needs fresh consent.
   if(allowed&&s.operation.state==='review_required'&&s.operation.error_code==='UNEXPECTED_SUBSCRIPTION'
      &&s.operation.needs_connect&&!s.link.connected&&s.operation.observation?.isConnected===false
      &&s.operation.observation.subscribed===false&&s.operation.observation.lots===null
      &&!live.connected&&!live.paused&&!live.masters.some(m=>m.subscribed)){
    const probe=await this.checkInitial(db,{id:s.operation.master_id,provider_master_id:s.operation.provider_master_id,label:''},live,deadline);
    const code=probe==='SOURCE_VERIFIED'?'PREFLIGHT_RETRY':probe;
    const updated=await db.from('blueedge_copy_operations').update({state:'failed',error_code:code,updated_at:new Date().toISOString()})
     .eq('member_id',member).eq('request_id',s.operation.request_id).eq('lease_token',s.operation.lease_token)
     .eq('state','review_required').eq('error_code','UNEXPECTED_SUBSCRIPTION').eq('needs_connect',true).select('request_id');
    sql(updated.error);
    const checked=await this.read(db,member,source);
    if(!checked||checked.operation.request_id!==s.operation.request_id)throw unavailable();
    return this.dto(member,source,checked,live,allowed);
   }
   if(['prepared','connecting','subscribing','uncertain'].includes(s.operation.state)&&Date.now()>=Date.parse(s.operation.reconcile_after)){
    let next='review_required',code='RESULT_UNCONFIRMED';
    if(allowed&&!this.unexpected(live,s.operation)&&this.matches(live,s.operation)){next='confirmed';code='';}
    else if(allowed&&!this.unexpected(live,s.operation)&&live.connected&&!live.paused&&!live.masters.some(m=>m.subscribed)&&(s.operation.state==='connecting'||s.operation.state==='uncertain'&&s.operation.error_code.startsWith('CONNECT_'))){next='connected';code='';}
    else if(s.operation.state==='prepared'){next='failed';code='NOT_SENT';}
    s=await this.transition(db,s,next,code,this.observation(live,s.operation));
   }
   return this.dto(member,source,s,live,allowed);
  }
  if(input.action!=='activate')throw invalid();
  exact(input,['action','memberId','sourceUserId','requestId','masterId','platform','login','server','password','lots','consent']);
  if(typeof input.requestId!=='string'||!UUID.test(input.requestId)||!text(input.masterId,60)||!['MT4','MT5'].includes(String(input.platform))||!text(input.login,10)||!/^\d+$/.test(input.login)||Number(input.login)<=0
   ||(input.platform==='MT4'&&Number(input.login)>2147483647)||!text(input.server,120)||input.server.trim()!==input.server||!text(input.password,128)||typeof input.lots!=='number'||!Number.isFinite(input.lots)||input.lots<=0||input.lots>maxLots()||input.consent!==true)throw invalid();
  const master=(await this.catalog(db)).find(m=>m.id===input.masterId);if(!master)throw new BridgeError(409,'MASTER_UNAVAILABLE','Ce compte maître n’est plus disponible.');
  await this.identity(db,member,source);
  const fingerprint=createHmac('sha256',Buffer.from(process.env.BLUEEDGE_BRIDGE_SECRET!,'hex')).update('blueedge:copy:activate:v1\n').update(JSON.stringify([member,source,input.requestId,input.masterId,input.platform,input.login,input.server,input.password,input.lots])).digest('hex');
  const begin=await db.rpc('blueedge_copy_begin',{p_member:member,p_source:source,p_request:input.requestId,p_fingerprint:fingerprint,p_master:input.masterId,p_lots:input.lots,p_platform:input.platform,p_login:input.login,p_server:input.server,p_token:randomUUID()});
  if(begin.error?.message==='blueedge_copy_busy'){
   // This exact SQL exception rolls back begin before any provider mutation.
   // Never attach this proof to transport errors, timeouts, an existing intent
   // (including a continuation), or a merely absent status response.
   const prior=await db.from('blueedge_copy_operations').select('request_id').eq('member_id',member).eq('request_id',input.requestId).maybeSingle();
   sql(prior.error);if(!prior.data)throw new CopyBeforeIntentError(member,source,input.requestId);
  }
  sql(begin.error);
  let s=this.snapshot(begin.data,member,source);if(begin.data.execute!==true)return this.dto(member,source,s);
  let retainLease=false,attempted=false;
  try{
   const before=await this.deps.provider('get-user-status',s.link.provider_user_id,{},deadline);
   if(this.unexpected(before,s.operation)||(!s.operation.needs_connect&&!before.masters.some(m=>m.id===master.provider_master_id))){
    s=await this.transition(db,s,'review_required','UNEXPECTED_SUBSCRIPTION',this.observation(before,s.operation));retainLease=true;return this.dto(member,source,s,before);
   }
   if(s.operation.needs_connect){
    // Never connect a receiver already in use. Bind the only authorized source
    // using the documented complete subscription list; inspect both responses.
    if(before.connected||before.masters.some(m=>m.subscribed)){s=await this.transition(db,s,'review_required','EXISTING_PROVIDER_IDENTITY',this.observation(before,s.operation));retainLease=true;return this.dto(member,source,s,before);}
    if(before.paused){s=await this.transition(db,s,'failed','CONNECTION_UNAVAILABLE',this.observation(before,s.operation));return this.dto(member,source,s,before);}
    const verified=await this.checkInitial(db,master,before,deadline);
    if(verified!=='SOURCE_VERIFIED'){
     s=await this.transition(db,s,'failed',verified,this.observation(before,s.operation));return this.dto(member,source,s,before);
    }
    if(!(await this.catalog(db)).some(m=>m.id===master.id&&m.provider_master_id===master.provider_master_id))throw unavailable();
    s=await this.transition(db,s,'connecting');attempted=true;
    const connected=await this.deps.provider('connect-customer-copier',s.link.provider_user_id,{MetatraderLogin:Number(input.login),MetatraderPassword:input.password,MetatraderServer:input.server,IsMT4:input.platform==='MT4',Lots:input.lots,LotMode:'fixed'},deadline);
    if(!connected.connected||connected.paused||this.unexpected(connected,s.operation)||!connected.masters.some(m=>m.id===master.provider_master_id)){
     const checked=await this.protectFresh(s,connected,deadline);
     s=await this.transition(db,s,'review_required',this.unexpected(connected,s.operation)?(checked.paused?'FOREIGN_PAUSED':'FOREIGN_REVIEW'):'CONNECTION_UNCONFIRMED',this.observation(checked,s.operation));retainLease=true;return this.dto(member,source,s,checked);
    }
    s=await this.transition(db,s,'connected','',this.observation(connected,s.operation));attempted=false;
   }else if(!before.connected||before.paused){
    s=await this.transition(db,s,'failed','CONNECTION_UNAVAILABLE',this.observation(before,s.operation));return this.dto(member,source,s,before);
   }
   // Recheck the approved owner catalogue immediately before the subscription.
   if(!(await this.catalog(db)).some(m=>m.id===input.masterId&&m.provider_master_id===master.provider_master_id)){
    s=await this.transition(db,s,'review_required','MASTER_UNAVAILABLE');retainLease=true;return this.dto(member,source,s);
   }
   s=await this.transition(db,s,'subscribing');attempted=true;
   const joined=await this.deps.provider('join-master-account',s.link.provider_user_id,{MasterAccounts:[{id:master.provider_master_id,lots:input.lots,lotMode:'fixed'}]},deadline);
   if(!this.matches(joined,s.operation)){
    const checked=await this.protectFresh(s,joined,deadline);
    s=await this.transition(db,s,'review_required',this.unexpected(joined,s.operation)?(checked.paused?'FOREIGN_PAUSED':'FOREIGN_REVIEW'):'SUBSCRIPTION_UNCONFIRMED',this.observation(checked,s.operation));retainLease=true;return this.dto(member,source,s,checked);
   }
   s=await this.transition(db,s,'confirmed','',this.observation(joined,s.operation));return this.dto(member,source,s,joined);
  }catch(error){
   const uncertain=attempted&&(!(error instanceof CopyProviderError)||error.uncertain);
   retainLease=uncertain;
   // If persistence fails after a provider call, its earlier durable stage
   // remains unresolved. Never release/erase it or try the financial call again.
   try{s=await this.transition(db,s,uncertain?'uncertain':'failed',(s.operation.state==='connecting'?'CONNECT_':s.operation.state==='subscribing'?'JOIN_':'')+(error instanceof CopyProviderError?error.code:'RESULT_UNCONFIRMED'));}catch{retainLease=true;throw unavailable();}
   return this.dto(member,source,s);
  }finally{
   if(!retainLease){try{await db.rpc('investpro_sth_release_lock',{p_token:s.operation.lease_token});}catch{/* Expiry is bounded; never repeat provider mutation. */}}
  }
 }
}
