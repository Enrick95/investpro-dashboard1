# Blue Edge fixed-lot copy bridge

Private server-to-server `POST /api/blueedge/copy`, protected by the same `BLUEEDGE_BRIDGE_SECRET` as the journal route. No cookies, browser origins, public CORS, callbacks or caller-controlled URLs. The Partner licence remains on InvestPro. Existing InvestPro copy handlers are unchanged.

Official contract reviewed: https://socialtradehub.com/partners/ (15 December 2026). `connect-customer-copier` starts the copier; `join-master-account` replaces the complete desired master list. Pausing still propagates changes to existing trades. Percentage sizing is not exposed by this API and is deliberately absent from this bridge.

## Deployment prerequisites

1. Apply the **separate** reviewed candidate `tools/blueedge/copy-bridge.sql` after the journal migration. It creates service-only/RLS tables and invoker functions; no provider call occurs during migration.
2. Existing `STH_PARTNER_LICENSE`, Supabase server credentials and bridge shared secret must be configured privately. `STH_MAX_LOTS` is reused, default `0.10`.
3. Populate the initially empty catalogue privately with alias `blueedge-main` and the verified owner/master/request. Production identifiers are deliberately excluded from this repository. Every catalogue read and mutation verifies current ownership, request `activated`, enabled allowlist and absence of pending/processing/completed removal. It never gives members ownership of that master.
4. Copy and journal **must share one persistent `sourceUserId` per Blue Edge member**. If the journal already has it, use that UUID; if copy allocates it first, journal must reuse it. Identity provisioning reserves the same journal mapping and uses the official Auth Admin API to reconcile a banned, proof-bound technical identity. No email or invitation is sent.

## Requests

Headers: `Content-Type: application/json`, `Authorization: Bearer <secret>`. Maximum body 8192 bytes. Fields are exact; unknown fields fail validation. Mutations need a fresh UUIDv4 `requestId` per explicit member decision and a stored identical payload on continuation.

- `{action:"catalog"}` → `{configured:true,maxLots,masters:[{id,label}]}`. Only public aliases are returned.
- `{action:"activate",memberId,sourceUserId,requestId,masterId,platform,login,server,password,lots,consent:true}`. Platform MT4/MT5; login 1–10 digits, positive (MT4 ≤2147483647); exact server ≤120 characters; password ≤128 UTF-16 code units; lots finite, positive, ≤maxLots. The password is transmitted only for this operation, never stored in bridge tables or returned.
- `{action:"status",memberId,sourceUserId,requestId?}` reads provider status and may reconcile its own durable operation. It never sends connect/join/pause/disconnect.

Both scoped operations return:

```text
{
 memberId, sourceUserId,
 connection: null | {
  requestId, masterId, platform, login, server,
  state: active | connected | uncertain | failed | review_required | paused | not_connected,
  lots, isConnected, isPaused, observedAt, reconcileAfter
 },
 operation: null | {
  requestId,
  state: prepared | connecting | connected | subscribing | confirmed | failed | uncertain | review_required,
  canContinue: boolean,
  errorCode: string | null
 }
}
```

HTTP 400/409/503 failures are sanitized `{code,error}`. The sole definite pre-intent exception is a PostgreSQL `blueedge_copy_busy` rollback followed by verification that the exact request ledger is absent: HTTP 409 additionally includes `beforeIntent:true,memberId,sourceUserId,requestId`. This handler then terminates without a financial call. The gateway may mark that exact local intent failed and require a new explicit click; an existing intent, timeout, transport failure or merely absent status never carries this marker. A known provider rejection returns HTTP 200 with operation `failed`; an ambiguous financial result returns operation `uncertain`. No raw upstream error, licence, provider-user UUID or private master identifier is returned. The UI must require `operation.state=confirmed`, `connection.state=active` and fresh observation before showing active copy.

## First connection and source routing

A new separate provider UUID is generated inside the atomic receiver/intent reservation; it is never the owner UUID or the source Auth UUID. A shared existing InvestPro licence lease is acquired before work. Before connecting, a read-only status call verifies that this provider identity is unused and that its available source list contains **only the selected approved master**. The official document does not specify initial subscriptions during connect, so a multi-source licence is rejected with `INITIAL_ROUTING_UNCONFIRMED` **before** sending credentials or connecting. This is a material rollout prerequisite, not a claim that connect would automatically subscribe every available master.

After a confirmed connection, join receives exactly `MasterAccounts:[{id:approvedMaster,lots,lotMode:"fixed"}]`. The entire provider response is checked: connected, not paused, selected master subscribed with the exact fixed lot amount, no other subscription. Unapproved subscriptions or unexpected state enter review. No compensating unsubscribe/disconnect is attempted.

## Idempotence and recovery

The shared lease lasts 120 seconds; durable operation quarantine outlives it. Provider deadlines are 10 seconds for reads, 45 seconds for connect, 30 seconds for join; route limit 120 seconds, whole operation budget 100 seconds. Before any financial send, SQL records the phase and verifies enough shared lease remains. The Python gateway should allow 110 seconds and must not automatically retry.

A repeated identical request never repeats connect. After a lost connect response, a deliberate status read after 130 seconds can confirm either exact active subscription or a connected account without subscriptions. Only the latter produces `canContinue=true`; the user can then resend the **same request UUID and identical payload**, and the bridge sends join only. A lost join is confirmed only by exact positive provider evidence; otherwise it stays in review and is not resent. A crash before any financial phase can be marked `NOT_SENT` after that window.

A new request cannot bypass an unresolved operation. Unknown account identity, changed receiver binding, stale request, licence contention or removed owner approval fails closed. A database write failure after a provider call preserves the earlier durable phase. Known failed requests can be replaced only by a new explicit decision after the UI reconciles state.

Percentage-risk selection is a local Blue Edge admin request with the text **“Demande en attente, copie non activée”**. It must not call `activate`, because connecting with a temporary fixed lot would already start the copier.

## Offline verification

`node --test tests/blueedge-copy-bridge.test.mjs tests/blueedge-copy-database.test.mjs`

Tests use an isolated fake transport and local PostgreSQL/PGlite only. No real trading account, Partner mutation, message or notification is created by the suite.
