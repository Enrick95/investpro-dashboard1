-- SQL candidate for a separate reviewed migration; does not execute provider calls.
begin;
create table public.blueedge_copy_masters (
 id text primary key check(id ~ '^[a-z0-9-]{1,60}$'), label text not null check(length(label) between 1 and 120),
 owner_id uuid not null references auth.users(id), request_id uuid not null,
 provider_master_id text not null unique, enabled boolean not null default true
);
create table public.blueedge_copy_links (
 member_id text primary key references public.blueedge_journal_members(member_id),
 source_user_id uuid not null unique references auth.users(id),
 receiver_id uuid not null unique references public.copier_receivers(id),
 provider_user_id uuid not null unique check(provider_user_id<>source_user_id),
 platform text not null check(platform in ('MT4','MT5')), login text not null, server text not null,
 last_request_id uuid, connected boolean not null default false,
 created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create table public.blueedge_copy_operations (
 member_id text not null references public.blueedge_copy_links(member_id), request_id uuid not null,
 fingerprint text not null check(fingerprint ~ '^[a-f0-9]{64}$'), master_id text not null references public.blueedge_copy_masters(id),
 provider_master_id text not null, lots numeric not null check(lots>0 and lots<=100),
 state text not null check(state in ('prepared','connecting','connected','subscribing','confirmed','failed','uncertain','review_required')),
 lease_token uuid not null, needs_connect boolean not null,
 error_code text not null default '', observation jsonb,
 reconcile_after timestamptz not null default (now()+interval '130 seconds'),
 created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
 primary key(member_id,request_id)
);
create index blueedge_copy_unresolved on public.blueedge_copy_operations(state) where state in ('prepared','connecting','subscribing','uncertain','review_required');
alter table public.blueedge_copy_masters enable row level security;
alter table public.blueedge_copy_links enable row level security;
alter table public.blueedge_copy_operations enable row level security;
revoke all on public.blueedge_copy_masters,public.blueedge_copy_links,public.blueedge_copy_operations from public,anon,authenticated;
grant select on public.blueedge_copy_masters to service_role;
grant select,insert,update on public.blueedge_copy_links,public.blueedge_copy_operations to service_role;

create function public.blueedge_copy_catalog()
returns table(id text,label text,provider_master_id text) language sql security invoker set search_path='' as $f$
 select m.id,m.label,m.provider_master_id from public.blueedge_copy_masters m
 join public.copier_master_ownership o on o.provider_master_id=m.provider_master_id and o.user_id=m.owner_id and o.request_id=m.request_id
 join public.copier_account_requests r on r.id=m.request_id and r.user_id=m.owner_id and r.status='activated'
 where m.enabled and not exists(select 1 from public.copier_master_removal_requests rm where rm.user_id=m.owner_id and rm.provider_master_id=m.provider_master_id and rm.status in ('pending','processing','completed'))
 order by m.id;
$f$;

create function public.blueedge_copy_begin(p_member text,p_source uuid,p_request uuid,p_fingerprint text,p_master text,p_lots numeric,p_platform text,p_login text,p_server text,p_token uuid)
returns jsonb language plpgsql security invoker set search_path='' as $f$
declare l public.blueedge_copy_links%rowtype; op public.blueedge_copy_operations%rowtype;
 master text; receiver uuid; provider uuid; resume boolean:=false;
begin
 if p_member is null or p_member !~ '^[a-f0-9]{24}$' or p_source is null or p_request is null or p_token is null
 or p_fingerprint is null or p_fingerprint !~ '^[a-f0-9]{64}$' or p_lots is null or p_lots<=0 or p_lots>100
 or p_platform is null or p_platform not in ('MT4','MT5') or p_login is null or p_login !~ '^[0-9]{1,10}$' or p_login::bigint<=0
 or (p_platform='MT4' and p_login::bigint>2147483647) or p_server is null or length(p_server) not between 1 and 120 or p_server ~ '[[:cntrl:]]'
 then raise exception 'blueedge_copy_invalid'; end if;
 -- Serialize all bridge intents before taking the existing shared licence lease.
 perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('blueedge:copy:license',0));
 if not exists(select 1 from public.blueedge_journal_members where member_id=p_member and source_user_id=p_source and identity_ready)
 then raise exception 'blueedge_not_ready'; end if;
 select * into l from public.blueedge_copy_links where member_id=p_member for update;
 if found and (l.source_user_id<>p_source or l.platform<>p_platform or l.login<>p_login or l.server<>p_server)
 then raise exception 'blueedge_copy_identity'; end if;
 if l.member_id is not null and not exists(select 1 from public.copier_receivers r where r.id=l.receiver_id and r.user_id=p_source and r.provider_user_id=l.provider_user_id and r.platform=l.platform and r.login=l.login and r.server=l.server) then raise exception 'blueedge_copy_identity'; end if;
 select * into op from public.blueedge_copy_operations where member_id=p_member and request_id=p_request for update;
 if found then
  if op.fingerprint<>p_fingerprint or l.last_request_id<>p_request then raise exception 'blueedge_request_conflict'; end if;
  if op.state<>'connected' then return pg_catalog.jsonb_build_object('execute',false,'operation',to_jsonb(op),'link',to_jsonb(l)); end if;
  resume:=true;
 end if;
 if l.last_request_id is not null and l.last_request_id<>p_request and exists(select 1 from public.blueedge_copy_operations where member_id=p_member and request_id=l.last_request_id and state not in ('confirmed','failed')) then raise exception 'blueedge_copy_unresolved'; end if;
 if exists(select 1 from public.blueedge_copy_operations where state in ('prepared','connecting','subscribing','uncertain','review_required'))
 then raise exception 'blueedge_copy_unresolved'; end if;
 select c.provider_master_id into master from public.blueedge_copy_catalog() c where c.id=p_master;
 if master is null then raise exception 'blueedge_copy_master'; end if;
 if not public.investpro_sth_acquire_lock(p_token) then raise exception 'blueedge_copy_busy'; end if;
 if l.member_id is null then
  if exists(select 1 from public.copier_receivers where user_id=p_source) then raise exception 'blueedge_copy_identity'; end if;
  provider:=gen_random_uuid();
  insert into public.copier_receivers(user_id,provider_user_id,alias,platform,login,server,status,is_primary,config)
   values(p_source,provider,'Blue Edge',p_platform,p_login,p_server,'error',false,'{"source":"blueedge_bridge","risk_mode":"fixed"}') returning id into receiver;
  insert into public.blueedge_copy_links(member_id,source_user_id,receiver_id,provider_user_id,platform,login,server)
   values(p_member,p_source,receiver,provider,p_platform,p_login,p_server) returning * into l;
 end if;
 if resume then
  update public.blueedge_copy_operations set state='prepared',lease_token=p_token,needs_connect=false,error_code='',reconcile_after=now()+interval '130 seconds',updated_at=now()
   where member_id=p_member and request_id=p_request returning * into op;
 else
  insert into public.blueedge_copy_operations(member_id,request_id,fingerprint,master_id,provider_master_id,lots,state,lease_token,needs_connect)
   values(p_member,p_request,p_fingerprint,p_master,master,p_lots,'prepared',p_token,not l.connected) returning * into op;
 end if;
 update public.blueedge_copy_links set last_request_id=p_request,updated_at=now() where member_id=p_member returning * into l;
 return pg_catalog.jsonb_build_object('execute',true,'operation',to_jsonb(op),'link',to_jsonb(l));
end $f$;

create function public.blueedge_copy_transition(p_member text,p_source uuid,p_request uuid,p_token uuid,p_expected text,p_state text,p_code text,p_observation jsonb)
returns jsonb language plpgsql security invoker set search_path='' as $f$
declare op public.blueedge_copy_operations%rowtype; l public.blueedge_copy_links%rowtype;
begin
 if p_state not in ('connecting','connected','subscribing','confirmed','failed','uncertain','review_required') or p_code is null or length(p_code)>80
 or (p_observation is not null and (jsonb_typeof(p_observation)<>'object' or length(p_observation::text)>1000)) then raise exception 'blueedge_copy_invalid'; end if;
 select * into l from public.blueedge_copy_links where member_id=p_member and source_user_id=p_source for update;
 if not found or l.last_request_id<>p_request then raise exception 'blueedge_copy_identity'; end if;
 select * into op from public.blueedge_copy_operations where member_id=p_member and request_id=p_request for update;
 if not found or op.lease_token<>p_token or op.state<>p_expected then raise exception 'blueedge_request_conflict'; end if;
 if p_state in ('connecting','subscribing','confirmed') and not exists(select 1 from public.blueedge_copy_catalog() c where c.id=op.master_id and c.provider_master_id=op.provider_master_id) then raise exception 'blueedge_copy_master'; end if;
 if p_state in ('connecting','subscribing') and not exists(select 1 from public.investpro_sth_lock where id=true and token=p_token and expires_at>now()+interval '45 seconds') then raise exception 'blueedge_copy_lease_expired'; end if;
 if not ((p_expected='prepared' and p_state in ('connecting','subscribing','failed','review_required'))
 or (p_expected='connecting' and p_state in ('connected','failed','uncertain','review_required'))
 or (p_expected='connected' and p_state in ('subscribing','failed','review_required'))
 or (p_expected='subscribing' and p_state in ('confirmed','failed','uncertain','review_required'))
 or (p_expected in ('prepared','connecting','subscribing','uncertain') and now()>=op.reconcile_after and p_state in ('connected','confirmed','failed','review_required')))
 then raise exception 'blueedge_copy_invalid'; end if;
 update public.blueedge_copy_operations set state=p_state,error_code=p_code,observation=coalesce(p_observation,observation),updated_at=now()
 where member_id=p_member and request_id=p_request returning * into op;
 if p_observation is not null then
  update public.blueedge_copy_links set connected=coalesce((p_observation->>'isConnected')::boolean,connected),updated_at=now() where member_id=p_member returning * into l;
  update public.copier_receivers set status=case when l.connected then 'connected' else 'error' end,updated_at=now(),last_connected_at=case when l.connected then now() else last_connected_at end
   where id=l.receiver_id and user_id=p_source and provider_user_id=l.provider_user_id;
 end if;
 return pg_catalog.jsonb_build_object('operation',to_jsonb(op),'link',to_jsonb(l));
end $f$;
revoke all on function public.blueedge_copy_catalog() from public,anon,authenticated;
revoke all on function public.blueedge_copy_begin(text,uuid,uuid,text,text,numeric,text,text,text,uuid) from public,anon,authenticated;
revoke all on function public.blueedge_copy_transition(text,uuid,uuid,uuid,text,text,text,jsonb) from public,anon,authenticated;
grant execute on function public.blueedge_copy_catalog() to service_role;
grant execute on function public.blueedge_copy_begin(text,uuid,uuid,text,text,numeric,text,text,text,uuid) to service_role;
grant execute on function public.blueedge_copy_transition(text,uuid,uuid,uuid,text,text,text,jsonb) to service_role;
-- Populate the approved catalogue separately through the private production
-- administration channel. No real owner/provider identifiers belong in source.
notify pgrst,'reload schema';
commit;
