# Blue Edge journal bridge

This adds a server-to-server adapter to the existing InvestPro hosted collector. Existing member APIs, worker handlers and provider configuration are unchanged. The SQL in `tools/blueedge/journal-bridge.sql` is a reviewed candidate, **not an applied migration**. No live account has been created or connected during development.

## Configuration and identity

Set a new random 32-byte secret encoded as 64 lowercase hexadecimal characters in `BLUEEDGE_BRIDGE_SECRET` on both servers. Keep it private; do not send it to the browser. Existing `NEXT_PUBLIC_SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `METASYNC_HOSTED_ENCRYPTION_KEY`, `METASYNC_HOSTED_WORKER_TOKEN` and broker catalogue configuration stay on InvestPro. Blue Edge never needs their values. Preview deployments and unconfigured bridge authentication are refused.

Blue Edge must assign and persist a random UUIDv4 per member, independent of email. The bridge reserves this source UUID against the 24-character member ID before using the official Supabase Auth Admin API. A source already holding InvestPro trading data cannot be adopted. Existing Auth users must match the reservation's random server-only proof, source marker and member ID; unrelated users are never altered or linked by email.

The technical Auth user has no supplied login password, an unconfirmed address under `members.fxblueedge.invalid`, a 100-year ban and proof in server-controlled `app_metadata`. No invitation or confirmation-email API is called. The existing production Auth insert trigger was inspected read-only: it creates a free `profiles` row with zero XP; username is nullable and profiles has no non-internal triggers. The bridge does not change this trigger.

## HTTP contract

All operations use **POST `/api/blueedge/journal`**, including reads. Send `Content-Type: application/json` and `Authorization: Bearer <secret>`. Do not forward browser cookies or `Origin`. The body is limited to 8 KiB. Responses are private/no-store. Errors return `{ "code": "FIXED_CODE", "error": "safe message" }`; upstream details are never logged or returned.

- Catalogue: `{ "action": "catalog" }`. Returns `{ configured: true, brokers: [{ id, label, platform, server, pending }] }`. Platform is `MT4` or `MT5`. A pending entry still needs installation on the hosting PC; a catalogue entry is not proof of available capacity or a successful connection. The current Blue Edge UI may restrict selection to installed entries.
- Connect: `{ action: "connect", memberId, sourceUserId, requestId, brokerId, login, password, currency, accountType, syncConsent: true, credentialMode, tradingPasswordConsent? }`. UUID fields must be UUIDv4; memberId is 24 lowercase hexadecimal characters. Currency is three uppercase letters; accountType is `real`, `demo` or `prop`. credentialMode is `investor` or `trading`; the latter requires separate `tradingPasswordConsent: true`. Returns `{ memberId, sourceUserId, requestId, replayed, connection, pendingBrokerInstall }`.
- Status: `{ action: "status", memberId, sourceUserId, requestId? }`. Returns `{ memberId, sourceUserId, connection }`; when a requestId is supplied, also returns that queried `requestId` and `requestStatus: "confirmed" | "not_found"` based on the exact ledger row.
- History: `{ action: "history", memberId, sourceUserId, offset?: 0, limit?: 500 }`. Limit is 1–500; offset 0–10,000. Returns `{ memberId, sourceUserId, connection, trades, offset, nextOffset, truncated }`. The page is checked again for connection ownership/revocation after reading. Trade rows retain original whitelisted `trading_journal_effective` fields, including `user_id`, `account_id`, `sync_connection_id`, `sync_external_id`. The caller should independently check scope before normalization.

`connection` is null until a hosted job has committed. Otherwise it includes `hostedId`, `connectionId`, numeric `accountId`, **last committed** `requestId`, uppercase `platform`, `login`, `server`, `currency`, `active`, `status`, `providerStatus`, `lastSyncedAt`, `observedAt` and `metrics`. The request ID in connection is never taken from a status request. `metrics` contains balance, balanceObservedAt, equity, capitalReference, capitalMethod, floatingPnl, openPositionsCount, observedAt and `openPositionDetailsAvailable: false`. Missing values remain null. No broker snapshot means balance is unknown, not zero. Freshness follows InvestPro's 15-minute hosted threshold.

For Blue Edge's existing normalizer, use `source.id = connection.connectionId` with the returned platform/currency/login/server. Closed MT4 broker dates remain dates; missing exit prices, volumes and live-position details are not invented. This bridge does not enhance the worker's payload. History pagination must surface `truncated` to the member when the 10,000-row cap is reached.

## Transaction and retry behavior

`blueedge_journal_reserve` creates only a private mapping reservation. `blueedge_journal_connect` runs the existing hosted pairing helper and records IDs plus a request ledger in one transaction. The wrapper overwrites the helper's default `allow_trading_password=true` with the explicit consent value before committing. Anonymous/authenticated roles cannot execute these functions or read their tables; RLS is enabled and access is service-role-only. The wrapper is SECURITY INVOKER.

Persist requestId and the exact operation on Blue Edge before calling connect. An explicit retry uses the **same request UUID and unchanged payload**. An identical committed request returns replayed=true without rotating credentials/generation; a changed payload with that UUID is rejected. Payload fingerprints use HMAC, not a bare password hash. `requestStatus=not_found` is **not proof of failure**: a transaction may still be committing. Retain uncertainty and do not silently create a new request ID. Confirmed means hosted registration committed; only a fresh broker snapshot confirms synchronization.

An active connection cannot be replaced with a different login/server/platform/currency. There is deliberately no disconnect endpoint in this change. Reconnecting the same account with new credentials is a separate explicit request subject to the existing 30-second rate limit. No trading order or copy subscription is created. SocialTradeHub remains a separate integration.

## Verification

`node --test tests/blueedge-journal-bridge.test.mjs tests/blueedge-journal-database.test.mjs` verifies server authentication, scope boundaries, blocked technical identities, uncertain Auth creation, request reconciliation, RLS/grants, atomic rollback, principal-password consent and replay protection. API/provider calls are mocked; PostgreSQL tests run in local PGlite. The baseline fixture contains only reviewed hosted function definitions, no data or credentials. `tsc --noEmit` and targeted ESLint pass. This repository has no package lock; dependencies were installed locally without changing package.json. PGlite is a test-only local dependency, not used by the endpoint.
