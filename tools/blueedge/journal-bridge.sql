-- Reviewed SQL candidate; not an applied migration. Supabase CLI is unavailable
-- in this authoring environment. Apply only after production schema review.
begin;

create table public.blueedge_journal_members (
 member_id text primary key check(member_id ~ '^[a-f0-9]{24}$'),
 source_user_id uuid not null unique,
 identity_proof uuid not null default gen_random_uuid(),
 identity_ready boolean not null default false,
 hosted_id uuid unique references public.investpro_mt_hosted(id),
 connection_id uuid unique references public.investpro_mt_connections(id),
 account_id bigint unique references public.trading_accounts(id),
 last_request_id uuid,
 created_at timestamptz not null default now(),
 updated_at timestamptz not null default now()
);
-- No auth FK on this reservation: the official Auth Admin API creates the
-- banned technical user AFTER reservation, before the existing hosted RPC.
create table public.blueedge_journal_requests (
 member_id text not null references public.blueedge_journal_members(member_id),
 request_id uuid not null,
 fingerprint text not null check(fingerprint ~ '^[a-f0-9]{64}$'),
 result jsonb not null,
 created_at timestamptz not null default now(),
 primary key(member_id,request_id)
);
alter table public.blueedge_journal_members enable row level security;
alter table public.blueedge_journal_requests enable row level security;
revoke all on public.blueedge_journal_members,public.blueedge_journal_requests from public,anon,authenticated;
grant select,insert,update on public.blueedge_journal_members to service_role;
grant select,insert on public.blueedge_journal_requests to service_role;

create function public.blueedge_journal_reserve(p_member text,p_source uuid)
returns jsonb language plpgsql security invoker set search_path='' as $function$
declare m public.blueedge_journal_members%rowtype;
begin
 if p_member is null or p_member !~ '^[a-f0-9]{24}$' or p_source is null then raise exception 'blueedge_identity_conflict'; end if;
 perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('blueedge:member:'||p_member,0));
 select * into m from public.blueedge_journal_members where member_id=p_member for update;
 if found then
  if m.source_user_id<>p_source then raise exception 'blueedge_identity_conflict'; end if;
 else
  if exists(select 1 from public.blueedge_journal_members where source_user_id=p_source)
   or exists(select 1 from public.trading_accounts where user_id=p_source)
   or exists(select 1 from public.investpro_mt_connections where user_id=p_source)
   or exists(select 1 from public.investpro_mt_hosted where user_id=p_source)
   or exists(select 1 from public.copier_receivers where user_id=p_source)
  then raise exception 'blueedge_identity_conflict'; end if;
  insert into public.blueedge_journal_members(member_id,source_user_id) values(p_member,p_source) returning * into m;
 end if;
 return pg_catalog.jsonb_build_object('member_id',m.member_id,'source_user_id',m.source_user_id,'identity_proof',m.identity_proof);
end $function$;

create function public.blueedge_journal_connect(
 p_member text,p_source uuid,p_request uuid,p_fingerprint text,
 p_platform text,p_login text,p_server text,p_currency text,p_type text,p_broker text,p_secret text,p_hash text,p_allow_trading boolean
) returns jsonb language plpgsql security invoker set search_path='' as $function$
declare m public.blueedge_journal_members%rowtype; previous public.blueedge_journal_requests%rowtype;
 h public.investpro_mt_hosted%rowtype; c public.investpro_mt_connections%rowtype; result jsonb; hosted uuid;
begin
 if p_member is null or p_member !~ '^[a-f0-9]{24}$' or p_source is null or p_request is null
  or p_fingerprint is null or p_fingerprint !~ '^[a-f0-9]{64}$'
  or p_platform is null or p_platform not in ('MT4','MT5') or p_login is null or p_login !~ '^[0-9]{1,10}$' or p_login::bigint<=0
  or (p_platform='MT4' and p_login::bigint>2147483647)
  or p_server is null or length(p_server) not between 1 and 120 or p_server ~ '[[:cntrl:]]'
  or p_currency is null or p_currency !~ '^[A-Z]{3}$' or p_type is null or p_type not in ('real','demo','prop')
  or p_broker is null or p_broker !~ '^[a-z0-9-]{1,60}$'
  or p_secret is null or length(p_secret) not between 40 and 1024 or p_secret !~ '^[A-Za-z0-9+/=]+$'
  or p_hash is null or p_hash !~ '^[a-f0-9]{64}$' or p_allow_trading is null
 then raise exception 'blueedge_invalid_request'; end if;
 perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('blueedge:member:'||p_member,0));
 select * into m from public.blueedge_journal_members where member_id=p_member and source_user_id=p_source for update;
 if not found or not m.identity_ready then raise exception 'blueedge_not_ready'; end if;
 select * into previous from public.blueedge_journal_requests where member_id=p_member and request_id=p_request;
 if found then
  if previous.fingerprint<>p_fingerprint then raise exception 'blueedge_request_conflict'; end if;
  return previous.result||pg_catalog.jsonb_build_object('replayed',true);
 end if;
 if m.hosted_id is not null then
  select * into h from public.investpro_mt_hosted where id=m.hosted_id and user_id=p_source for update;
  select * into c from public.investpro_mt_connections where id=m.connection_id and user_id=p_source and account_id=m.account_id for update;
  if h.id is null or c.id is null or h.connection_id<>c.id then raise exception 'blueedge_identity_conflict'; end if;
  -- Account replacement is separate from reconnecting its credentials. Never
  -- silently leave a previous live collector running under the same member.
  if h.active and (c.platform<>p_platform or c.login<>p_login or c.server<>p_server or c.currency<>p_currency) then raise exception 'blueedge_account_change'; end if;
 elsif exists(select 1 from public.trading_accounts where user_id=p_source)
    or exists(select 1 from public.investpro_mt_connections where user_id=p_source)
    or exists(select 1 from public.investpro_mt_hosted where user_id=p_source)
 then raise exception 'blueedge_identity_conflict'; end if;
 hosted:=public.investpro_hosted_pair_auto(p_source,p_platform,p_login,p_server,p_currency,p_type,p_broker,p_secret,p_hash);
 select * into h from public.investpro_mt_hosted where id=hosted and user_id=p_source for update;
 select * into c from public.investpro_mt_connections where id=h.connection_id and user_id=p_source for update;
 if h.id is null or c.id is null or c.platform<>p_platform or c.login<>p_login or c.server<>p_server or c.currency<>p_currency then raise exception 'blueedge_identity_conflict'; end if;
 -- The underlying helper enables trading passwords by default. Override in
 -- this SAME transaction so the worker never sees an unconsented permission.
 update public.investpro_mt_hosted set allow_trading_password=p_allow_trading where id=h.id and user_id=p_source;
 update public.blueedge_journal_members set hosted_id=h.id,connection_id=c.id,account_id=c.account_id,last_request_id=p_request,updated_at=now() where member_id=p_member;
 result:=pg_catalog.jsonb_build_object('hostedId',h.id,'connectionId',c.id,'accountId',c.account_id,'requestId',p_request,'replayed',false);
 insert into public.blueedge_journal_requests(member_id,request_id,fingerprint,result) values(p_member,p_request,p_fingerprint,result);
 return result;
end $function$;

revoke all on function public.blueedge_journal_reserve(text,uuid) from public,anon,authenticated;
revoke all on function public.blueedge_journal_connect(text,uuid,uuid,text,text,text,text,text,text,text,text,text,boolean) from public,anon,authenticated;
grant execute on function public.blueedge_journal_reserve(text,uuid) to service_role;
grant execute on function public.blueedge_journal_connect(text,uuid,uuid,text,text,text,text,text,text,text,text,text,boolean) to service_role;
notify pgrst,'reload schema';
commit;
