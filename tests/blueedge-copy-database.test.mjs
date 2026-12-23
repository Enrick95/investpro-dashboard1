import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {PGlite} from '@electric-sql/pglite';
const sql=readFileSync(new URL('../tools/blueedge/copy-bridge.sql',import.meta.url),'utf8');
const member='a'.repeat(24),source='11111111-1111-4111-8111-111111111111',request='22222222-2222-4222-8222-222222222222',token='33333333-3333-4333-8333-333333333333';
const owner='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',ownerRequest='bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',providerMaster='TEST-MASTER';
async function setup(){const db=new PGlite();await db.exec(`
create role anon nologin;create role authenticated nologin;create role service_role nologin bypassrls;
create schema auth;create table auth.users(id uuid primary key);insert into auth.users values('${owner}'),('${source}');
grant usage on schema public,auth to service_role;grant select on auth.users to service_role;
create table public.blueedge_journal_members(member_id text primary key,source_user_id uuid unique,identity_ready boolean not null);
insert into public.blueedge_journal_members values('${member}','${source}',true);
create table public.copier_receivers(id uuid primary key default gen_random_uuid(),user_id uuid not null references auth.users(id),provider_user_id uuid not null unique,alias text,platform text,login text,server text,status text check(status in ('connected','paused','error')),is_primary boolean,config jsonb,last_connected_at timestamptz,updated_at timestamptz default now(),unique(user_id,platform,login,server));
create table public.copier_master_ownership(provider_master_id text primary key,user_id uuid,request_id uuid);
create table public.copier_account_requests(id uuid primary key,user_id uuid,status text);
create table public.copier_master_removal_requests(user_id uuid,provider_master_id text,status text);
insert into public.copier_master_ownership values('${providerMaster}','${owner}','${ownerRequest}');
insert into public.copier_account_requests values('${ownerRequest}','${owner}','activated');
create table public.investpro_sth_lock(id boolean primary key check(id),token uuid,expires_at timestamptz);insert into public.investpro_sth_lock values(true,null,null);
create function public.investpro_sth_acquire_lock(p_token uuid) returns boolean language plpgsql security definer set search_path='public' as $$ begin update investpro_sth_lock set token=p_token,expires_at=now()+interval '120 seconds' where id=true and (expires_at is null or expires_at<now());return found;end $$;
create function public.investpro_sth_release_lock(p_token uuid) returns void language sql security definer set search_path='public' as $$ update investpro_sth_lock set token=null,expires_at=null where id=true and token=p_token $$;
grant select,insert,update on public.blueedge_journal_members,public.copier_receivers,public.copier_master_ownership,public.copier_account_requests,public.copier_master_removal_requests,public.investpro_sth_lock to service_role;
`);await db.exec(sql);await db.query('insert into public.blueedge_copy_masters values($1,$2,$3,$4,$5,true)',['blueedge-main','Blue Edge',owner,ownerRequest,providerMaster]);return db;}
async function as(db,role,action){await db.exec('begin;set local role '+role);try{const result=await action();await db.exec('commit');return result;}catch(e){await db.exec('rollback');throw e;}}
const args=(extra={})=>({...{member,source,request,fingerprint:'a'.repeat(64),master:'blueedge-main',lots:0.03,platform:'MT5',login:'123456',server:'Broker-Live',token},...extra});
const begin=(db,extra={})=>as(db,'service_role',()=>db.query('select public.blueedge_copy_begin($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) as result',Object.values(args(extra))));
const transition=(db,expected,state,observation=null,code='')=>as(db,'service_role',()=>db.query('select public.blueedge_copy_transition($1,$2,$3,$4,$5,$6,$7,$8) as result',[member,source,request,token,expected,state,code,observation]));
const connected={isConnected:true,isPaused:false,subscribed:false,lots:0.03,lotMode:null,observedAt:'2026-12-15T00:00:00Z'};

test('copy tables and all RPCs are inaccessible to anonymous/member roles; catalogue tracks actual activated owner',async()=>{
 const db=await setup();try{
  for(const role of ['anon','authenticated']){await assert.rejects(as(db,role,()=>db.query('select * from public.blueedge_copy_catalog()')),e=>e.code==='42501');for(const table of ['blueedge_copy_masters','blueedge_copy_links','blueedge_copy_operations'])await assert.rejects(as(db,role,()=>db.query('select * from public.'+table)),e=>e.code==='42501');}
  assert.equal((await as(db,'service_role',()=>db.query('select * from public.blueedge_copy_catalog()'))).rows.length,1);
  await db.exec("update public.copier_account_requests set status='pending'");assert.equal((await db.query('select * from public.blueedge_copy_catalog()')).rows.length,0);
  await db.exec("update public.copier_account_requests set status='activated'");await db.query('insert into public.copier_master_removal_requests values($1,$2,$3)',[owner,providerMaster,'processing']);assert.equal((await db.query('select * from public.blueedge_copy_catalog()')).rows.length,0);
 }finally{await db.close();}
});
test('intent and separate receiver identity are atomic, exact retry does not execute, changed input conflicts',async()=>{
 const db=await setup();try{
  const first=(await begin(db)).rows[0].result;assert.equal(first.execute,true);assert.equal(first.operation.state,'prepared');assert.notEqual(first.link.provider_user_id,source);assert.equal(first.link.connected,false);
  const replay=(await begin(db)).rows[0].result;assert.equal(replay.execute,false);assert.equal(replay.link.provider_user_id,first.link.provider_user_id);
  await assert.rejects(begin(db,{fingerprint:'b'.repeat(64)}),/blueedge_request_conflict/);
  await assert.rejects(begin(db,{source:owner}),/blueedge_not_ready/);
  assert.equal((await db.query('select count(*)::int as n from public.copier_receivers')).rows[0].n,1);
 }finally{await db.close();}
});
test('shared licence lease and durable ambiguity block all new operations even after lease expiry',async()=>{
 const db=await setup();try{
  await db.query('update public.investpro_sth_lock set token=$1,expires_at=now()+interval \'120 seconds\'',[owner]);await assert.rejects(begin(db),/blueedge_copy_busy/);assert.equal((await db.query('select count(*)::int as n from public.blueedge_copy_operations')).rows[0].n,0);
  await db.exec('update public.investpro_sth_lock set expires_at=null');await begin(db);await transition(db,'prepared','connecting');await transition(db,'connecting','uncertain',null,'CONNECT_UNKNOWN_RESULT');
  await db.exec("update public.investpro_sth_lock set expires_at=now()-interval '1 second'");await assert.rejects(begin(db,{request:owner,fingerprint:'b'.repeat(64)}),/blueedge_copy_unresolved/);
  const replay=(await begin(db)).rows[0].result;assert.equal(replay.execute,false);assert.equal(replay.operation.state,'uncertain');
 }finally{await db.close();}
});
test('transitions reject stale phases and expired lease; delayed reconciliation can authorize only explicit join continuation',async()=>{
 const db=await setup();try{
  await begin(db);await transition(db,'prepared','connecting');await assert.rejects(transition(db,'prepared','connecting'),/blueedge_request_conflict/);await transition(db,'connecting','uncertain',null,'CONNECT_UNKNOWN_RESULT');
  await assert.rejects(transition(db,'uncertain','connected',connected),/blueedge_copy_invalid/);
  await db.exec("update public.blueedge_copy_operations set reconcile_after=now()-interval '1 second';update public.investpro_sth_lock set expires_at=now()-interval '1 second'");await transition(db,'uncertain','connected',connected);
  await assert.rejects(begin(db,{request:owner,fingerprint:'b'.repeat(64)}),/blueedge_copy_unresolved/);
  const resumed=(await begin(db)).rows[0].result;assert.equal(resumed.execute,true);assert.equal(resumed.operation.needs_connect,false);
  await db.exec("update public.investpro_sth_lock set expires_at=now()+interval '10 seconds'");await assert.rejects(transition(db,'prepared','subscribing'),/blueedge_copy_lease_expired/);
 }finally{await db.close();}
});
test('confirmed activation preserves request proof; receiver identity drift blocks further mutations',async()=>{
 const db=await setup();try{
  await begin(db);await transition(db,'prepared','connecting');await transition(db,'connecting','connected',connected);await transition(db,'connected','subscribing');await transition(db,'subscribing','confirmed',{...connected,subscribed:true,lotMode:'fixed'});
  assert.equal((await begin(db)).rows[0].result.execute,false);assert.equal((await db.query('select connected from public.blueedge_copy_links')).rows[0].connected,true);
  await db.exec("update public.copier_receivers set server='Different-Server'");await assert.rejects(begin(db),/blueedge_copy_identity/);
 }finally{await db.close();}
});
