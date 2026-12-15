import { createHmac, randomBytes, timingSafeEqual } from 'node:crypto';
import { createClient, type SupabaseClient } from '@supabase/supabase-js';
import { seal, type Broker } from '@/lib/metasync/hosted';
import { serverCatalog } from '@/lib/metasync/server-catalog';
import { HOSTED_SYNC_STALE_MS } from '@/lib/metasync/hosted-freshness';

const MEMBER = /^[a-f0-9]{24}$/;
const UUID = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/;
const TRADE_COLUMNS = 'id,user_id,account_id,symbol,direction,entry_price,stop_loss,take_profit,trade_date,result_amount,result_r,status,source_status,outcome_source,automatic_be,sync_connection_id,sync_external_id,updated_at';
const CONNECTION_COLUMNS = 'id,user_id,account_id,login,server,platform,currency,revoked,last_sync,observed_at';
const HOSTED_COLUMNS = 'id,user_id,connection_id,broker_id,active,status,generation,capital_reference,capital_method,funding_summary,equity,floating_pnl,open_positions,metrics_observed_at';
type RecordValue = Record<string, unknown>;
type Mapping = {member_id:string;source_user_id:string;identity_proof:string;identity_ready:boolean;hosted_id:string|null;connection_id:string|null;account_id:number|null;last_request_id:string|null};
type Dependencies = {db:()=>SupabaseClient;catalog:()=>Promise<Broker[]>;seal:(password:string,owner:string)=>string;pending:(broker:Broker)=>boolean};

export class BridgeError extends Error {
  constructor(public readonly status:number, public readonly code:string, message:string) { super(message); }
}
const unavailable = () => new BridgeError(503,'BRIDGE_UNAVAILABLE','La synchronisation est momentanément indisponible. Réessayez plus tard.');
function bridgeDatabase() {
  const url=process.env.NEXT_PUBLIC_SUPABASE_URL??'',key=process.env.SUPABASE_SERVICE_ROLE_KEY??'';
  if(!/^https:\/\/[a-z0-9]{20}\.supabase\.co$/.test(url)||!key||key.startsWith('sb_publishable_'))throw unavailable();
  const deadline=Date.now()+45000;
  return createClient(url,key,{auth:{persistSession:false,autoRefreshToken:false},global:{fetch:async(input,init)=>{
    const remaining=deadline-Date.now();if(remaining<=0)throw unavailable();
    const signals=[AbortSignal.timeout(Math.min(10000,remaining))];if(init?.signal)signals.push(init.signal);
    return fetch(input,{...init,redirect:'error',signal:AbortSignal.any(signals)});
  }}});
}
function invalid():never { throw new BridgeError(400,'INVALID_REQUEST','La demande de synchronisation est invalide.'); }
function record(value:unknown):value is RecordValue { return !!value && typeof value==='object' && !Array.isArray(value); }
function exact(value:RecordValue, keys:string[], optional:string[] = []) {
  if(keys.some(key=>!Object.hasOwn(value,key)) || Object.keys(value).some(key=>!keys.includes(key)&&!optional.includes(key))) invalid();
}
function text(value:unknown,max:number):value is string { return typeof value==='string' && value.length>0 && value.length<=max && !/[\x00-\x1f\x7f]/.test(value); }
function number(value:unknown):number|null { return typeof value==='number' && Number.isFinite(value) && Math.abs(value)<1e12 ? value : null; }
function stamp(value:unknown):string|null { return typeof value==='string' && value.length<=40 && Number.isFinite(Date.parse(value)) ? value : null; }
function scope(input:RecordValue) {
  if(typeof input.memberId!=='string'||!MEMBER.test(input.memberId)||typeof input.sourceUserId!=='string'||!UUID.test(input.sourceUserId)) invalid();
  return {memberId:input.memberId,sourceUserId:input.sourceUserId};
}
function configuredSecret() {
  const value=process.env.BLUEEDGE_BRIDGE_SECRET??'';
  return /^[a-f0-9]{64}$/.test(value) ? value : null;
}
export function authorizeBridge(req:Request) {
  const secret=configuredSecret();
  if(process.env.VERCEL_ENV==='preview'||!secret) throw unavailable();
  const authorization=req.headers.get('authorization')??'';
  const expected=Buffer.from('Bearer '+secret);
  const supplied=Buffer.from(authorization);
  if(supplied.length!==expected.length||!timingSafeEqual(supplied,expected)) throw new BridgeError(401,'UNAUTHORIZED','Accès refusé.');
  // This route is server-to-server only. Browser requests do not receive CORS.
  if(req.headers.has('origin')||req.headers.get('sec-fetch-site')==='cross-site') throw new BridgeError(403,'SERVER_ONLY','Accès serveur uniquement.');
}

export async function readBridgeBody(req:Request):Promise<RecordValue> {
  if(!/^application\/json(?:\s*;\s*charset=utf-8)?$/i.test(req.headers.get('content-type')??'')) invalid();
  const reader=req.body?.getReader();if(!reader)invalid();
  let length=0;const chunks:Uint8Array[]=[];
  for(;;){const {done,value}=await reader.read();if(done)break;length+=value.length;
    if(length>8192){await reader.cancel();throw new BridgeError(413,'REQUEST_TOO_LARGE','Demande trop volumineuse.');}chunks.push(value);}
  let value:unknown;try{value=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(Buffer.concat(chunks)));}catch{invalid();}
  if(!record(value))invalid();return value;
}

function sqlError(error:{message?:string}|null) {
  if(!error)return;
  const messages:Record<string,[number,string]>={
    blueedge_identity_conflict:[409,'Cette identité source ne peut pas être associée à ce membre.'],
    blueedge_request_conflict:[409,'Cette demande correspond à un autre compte ou à une autre saisie.'],
    blueedge_account_change:[409,'Déconnectez la synchronisation précédente avant de changer de compte.'],
    blueedge_not_ready:[409,'L’identité de synchronisation n’est pas encore vérifiée.'],
    'too frequent':[429,'Une connexion vient déjà d’être demandée. Patientez quelques instants.'],
    'global limit':[503,'Le collecteur a atteint sa capacité. L’équipe doit vérifier la disponibilité.'],
    limit:[409,'La limite de connexions est atteinte.'],
  };
  const key=error.message??'';const known=messages[key];
  if(known)throw new BridgeError(known[0],key.toUpperCase().replaceAll(' ','_'),known[1]);
  throw unavailable();
}

/** Keep worker template IDs unchanged. Ambiguous IDs must never select an arbitrary server. */
export function canonicalBrokerCatalog(rows:Broker[]):Broker[] {
  const kept=new Map<string,Broker>(),conflicts=new Set<string>();
  for(const row of rows) {
    if(!row||!text(row.id,60)||!(/^[a-z0-9-]+$/.test(row.id))||!text(row.label,180)||!text(row.server,120)
      ||!['MT4','MT5'].includes(row.platform)||row.server!==row.server.trim())throw unavailable();
    const previous=kept.get(row.id);
    if(previous&&(previous.platform!==row.platform||previous.server!==row.server))conflicts.add(row.id);
    else if(!previous)kept.set(row.id,{...row});
  }
  return [...kept.values()].filter(row=>!conflicts.has(row.id));
}

/** An ID alone is not proof of installation: it must identify this exact server/platform. */
export function bridgeBrokerPending(broker:Broker):boolean {
  let configured:unknown;
  try { configured=JSON.parse(process.env.METASYNC_HOSTED_BROKERS??'[]'); } catch { return true; }
  if(!Array.isArray(configured))return true;
  const matching=configured.filter(row=>record(row)&&row.id===broker.id);
  return !matching.length||matching.some(row=>row.platform!==broker.platform||row.server!==broker.server);
}

export class JournalBridge {
  constructor(private readonly deps:Dependencies={db:bridgeDatabase,catalog:serverCatalog,seal,pending:bridgeBrokerPending}) {}

  private async catalog():Promise<Broker[]> { return canonicalBrokerCatalog(await this.deps.catalog()); }

  private async mapping(db:SupabaseClient,memberId:string,sourceUserId:string):Promise<Mapping|null> {
    const {data,error}=await db.from('blueedge_journal_members').select('member_id,source_user_id,identity_proof,identity_ready,hosted_id,connection_id,account_id,last_request_id').eq('member_id',memberId).eq('source_user_id',sourceUserId).maybeSingle();
    sqlError(error);return data as Mapping|null;
  }

  private async identity(db:SupabaseClient,memberId:string,sourceUserId:string) {
    const {data,error}=await db.rpc('blueedge_journal_reserve',{p_member:memberId,p_source:sourceUserId});sqlError(error);
    if(!record(data)||data.member_id!==memberId||data.source_user_id!==sourceUserId||typeof data.identity_proof!=='string'||!UUID.test(data.identity_proof))throw unavailable();
    const email='blueedge-'+memberId+'@members.fxblueedge.invalid';
    let response=await db.auth.admin.getUserById(sourceUserId);
    if(response.error) {
      if(response.error.status!==404)throw unavailable();
      // Stable reserved UUID makes creation reconcilable after an uncertain
      // response. No invitation, confirmation email or login password is sent.
      try { await db.auth.admin.createUser({id:sourceUserId,email,email_confirm:false,ban_duration:'876000h',
        app_metadata:{source:'blueedge_bridge',blueedge_member_id:memberId,blueedge_identity_proof:data.identity_proof}}); } catch { /* Reconcile exact identity below, never retry creation here. */ }
      response=await db.auth.admin.getUserById(sourceUserId);
    }
    const user=response.data?.user;
    const ban=user ? (user as unknown as RecordValue).banned_until : null;
    if(response.error||!user||user.id!==sourceUserId||user.email!==email||user.email_confirmed_at
      ||user.app_metadata?.source!=='blueedge_bridge'||user.app_metadata?.blueedge_member_id!==memberId
      ||user.app_metadata?.blueedge_identity_proof!==data.identity_proof||!stamp(ban)||Date.parse(ban as string)<Date.now()+86400000) {
      throw new BridgeError(409,'IDENTITY_UNCONFIRMED','L’identité technique doit être vérifiée. Aucun compte de trading n’a été connecté.');
    }
    const marked=await db.from('blueedge_journal_members').update({identity_ready:true}).eq('member_id',memberId).eq('source_user_id',sourceUserId).eq('identity_proof',data.identity_proof).select('member_id');
    sqlError(marked.error);if(!Array.isArray(marked.data)||marked.data.length!==1)throw unavailable();
  }

  private async readConnection(db:SupabaseClient,mapping:Mapping|null) {
    if(!mapping?.hosted_id||!mapping.connection_id||mapping.account_id===null)return null;
    const [{data:h,error:he},{data:c,error:ce},{data:a,error:ae}]=await Promise.all([
      db.from('investpro_mt_hosted').select(HOSTED_COLUMNS).eq('id',mapping.hosted_id).eq('user_id',mapping.source_user_id).eq('connection_id',mapping.connection_id).maybeSingle(),
      db.from('investpro_mt_connections').select(CONNECTION_COLUMNS).eq('id',mapping.connection_id).eq('user_id',mapping.source_user_id).eq('account_id',mapping.account_id).maybeSingle(),
      db.from('trading_accounts').select('id,user_id,current_balance').eq('id',mapping.account_id).eq('user_id',mapping.source_user_id).maybeSingle(),
    ]);sqlError(he);sqlError(ce);sqlError(ae);
    if(!h||!c||!a||a.id!==mapping.account_id||a.user_id!==mapping.source_user_id||h.id!==mapping.hosted_id||h.connection_id!==c.id||h.user_id!==mapping.source_user_id||c.user_id!==mapping.source_user_id||c.account_id!==mapping.account_id)throw unavailable();
    const active=h.active===true&&c.revoked===false;
    const observed=stamp(c.observed_at),synced=stamp(c.last_sync);
    const last=observed&&synced?Math.min(Date.parse(observed),Date.parse(synced)):NaN;
    const age=Date.now()-last;
    const providerStatus=['queued','connecting','running','connected','syncing','error','capacity','stopped','waiting'].includes(h.status)?h.status:'unknown';
    const status=!active?'stopped':['error','capacity'].includes(providerStatus)?providerStatus:
      !Number.isFinite(age)?'queued':age<0||age>HOSTED_SYNC_STALE_MS?'stale':'connected';
    return {hostedId:h.id,connectionId:c.id,accountId:c.account_id,requestId:mapping.last_request_id,platform:c.platform,login:c.login,server:c.server,currency:c.currency,
      active,status,providerStatus,lastSyncedAt:synced,observedAt:observed,
      metrics:{balance:observed?number(a.current_balance):null,balanceObservedAt:observed,equity:number(h.equity),capitalReference:number(h.capital_reference),capitalMethod:typeof h.capital_method==='string'?h.capital_method:null,
        floatingPnl:number(h.floating_pnl),openPositionsCount:Number.isSafeInteger(h.open_positions)&&h.open_positions>=0?h.open_positions:null,
        observedAt:stamp(h.metrics_observed_at),openPositionDetailsAvailable:false}};
  }

  async handle(input:RecordValue):Promise<RecordValue> {
    if(input.action==='catalog') {
      exact(input,['action']);
      const brokers=(await this.catalog()).map(b=>({id:b.id,label:b.label,platform:b.platform,server:b.server,pending:this.deps.pending(b)}));
      return {configured:true,brokers};
    }
    const {memberId,sourceUserId}=scope(input);const db=this.deps.db();
    if(input.action==='connect') {
      exact(input,['action','memberId','sourceUserId','requestId','brokerId','login','password','currency','accountType','syncConsent','credentialMode'],['tradingPasswordConsent']);
      if(typeof input.requestId!=='string'||!UUID.test(input.requestId)||!text(input.brokerId,60)||!text(input.login,10)||!/^\d+$/.test(input.login)||Number(input.login)<=0
        ||!text(input.password,128)||typeof input.currency!=='string'||!(/^[A-Z]{3}$/.test(input.currency))
        ||!['real','demo','prop'].includes(String(input.accountType))||input.syncConsent!==true||!['investor','trading'].includes(String(input.credentialMode))
        ||(input.credentialMode==='trading'&&input.tradingPasswordConsent!==true)
        ||(input.credentialMode==='investor'&&input.tradingPasswordConsent!==undefined&&input.tradingPasswordConsent!==false))invalid();
      const broker=(await this.catalog()).find(b=>b.id===input.brokerId);
      if(!broker||(broker.platform==='MT4'&&Number(input.login)>2147483647))invalid();
      if(!/^[a-f0-9]{64}$/.test(process.env.METASYNC_HOSTED_ENCRYPTION_KEY??'')||!/^[a-f0-9]{64}$/.test(process.env.METASYNC_HOSTED_WORKER_TOKEN??''))throw unavailable();
      const secret=configuredSecret();if(!secret)throw unavailable();
      const fingerprint=createHmac('sha256',Buffer.from(secret,'hex')).update('blueedge:journal:connect:v1\n').update(JSON.stringify([
        memberId,sourceUserId,input.requestId,broker.id,broker.platform,broker.server,input.login,input.password,input.currency,input.accountType,input.credentialMode,
      ])).digest('hex');
      await this.identity(db,memberId,sourceUserId);
      const {data,error}=await db.rpc('blueedge_journal_connect',{
        p_member:memberId,p_source:sourceUserId,p_request:input.requestId,p_fingerprint:fingerprint,
        p_platform:broker.platform,p_login:input.login,p_server:broker.server,p_currency:input.currency,p_type:input.accountType,p_broker:broker.id,
        p_secret:this.deps.seal(input.password,sourceUserId),p_hash:createHmac('sha256',randomBytes(32)).update(randomBytes(32)).digest('hex'),
        p_allow_trading:input.credentialMode==='trading',
      });sqlError(error);
      if(!record(data)||typeof data.hostedId!=='string')throw unavailable();
      const connection=await this.readConnection(db,await this.mapping(db,memberId,sourceUserId));
      return {memberId,sourceUserId,requestId:input.requestId,replayed:data.replayed===true,connection,pendingBrokerInstall:this.deps.pending(broker)};
    }
    if(input.action!=='status'&&input.action!=='history')invalid();
    exact(input,['action','memberId','sourceUserId'],input.action==='history'?['offset','limit']:['requestId']);
    if(input.requestId!==undefined&&(typeof input.requestId!=='string'||!UUID.test(input.requestId)))invalid();
    const mapping=await this.mapping(db,memberId,sourceUserId);
    const connection=await this.readConnection(db,mapping);
    if(input.action==='status') {
      if(input.requestId===undefined)return {memberId,sourceUserId,connection};
      let confirmed=false;
      if(mapping) {
        const {data,error}=await db.from('blueedge_journal_requests').select('request_id').eq('member_id',memberId).eq('request_id',input.requestId).maybeSingle();
        sqlError(error);confirmed=data?.request_id===input.requestId;
      }
      // not_found is not proof of failure: another transaction may still be
      // committing. A deliberate retry must retain the SAME request UUID.
      return {memberId,sourceUserId,connection,requestId:input.requestId,requestStatus:confirmed?'confirmed':'not_found'};
    }
    const offset=input.offset??0,limit=input.limit??500;
    if(!Number.isSafeInteger(offset)||Number(offset)<0||Number(offset)>10000||!Number.isSafeInteger(limit)||Number(limit)<1||Number(limit)>500)invalid();
    if(!connection||!connection.active)return {memberId,sourceUserId,connection,trades:[],offset,nextOffset:null,truncated:false};
    const {data,error}=await db.from('trading_journal_effective').select(TRADE_COLUMNS).eq('user_id',sourceUserId).eq('account_id',connection.accountId)
      .eq('sync_connection_id',connection.connectionId).order('trade_date',{ascending:false}).order('id',{ascending:false}).range(Number(offset),Number(offset)+Number(limit));
    sqlError(error);
    if(!Array.isArray(data)||data.length>Number(limit)+1||data.some(t=>t.user_id!==sourceUserId||t.account_id!==connection.accountId||t.sync_connection_id!==connection.connectionId))throw unavailable();
    // Revalidate the exact source binding and revocation after the page read.
    const current=await this.readConnection(db,await this.mapping(db,memberId,sourceUserId));
    if(!current?.active||current.connectionId!==connection.connectionId)throw new BridgeError(409,'CONNECTION_CHANGED','La connexion a changé pendant la lecture. Rechargez le journal.');
    const more=data.length>Number(limit);const next=Number(offset)+Number(limit);
    const trades=data.slice(0,Number(limit));
    return {memberId,sourceUserId,connection:current,trades,offset,nextOffset:more&&next<10000?next:null,truncated:more&&next>=10000};
  }
}
