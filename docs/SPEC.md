# Emergency Assistance Funding MCP Server: Specification

Status: **v1.1**. v1.0 was committed before any code (commit `1d45930`); the revisions are recorded in [§11](#11-revision-log).
Audience: an engineer or AI coding agent implementing the server, and reviewers checking it.

## 1. Context and goals

Community Bridge (and other nonprofits on the same deployment) pays participants' essential
expenses from grant funds. Each fund has a fixed allocation. Requests and payments currently live
in spreadsheets. We are building a **headless MCP server** so that AI assistants and other MCP
clients can submit, decide, pay and report on assistance requests while the server guarantees:
no overspending, no duplicate financial effects, and no access outside the caller's nonprofit
and role.

**Users (staff roles, one role per staff identity):**

| Role | Code | Can do (within own nonprofit) |
|---|---|---|
| Case worker | `CASE_WORKER` | read everything; create requests |
| Program manager | `PROGRAM_MANAGER` | read everything; approve or reject requests |
| Finance staff | `FINANCE` | read everything; record payments |

**Workflow:** case worker submits → program manager approves *or* rejects → finance records a
simulated payment on an approved request → anyone on staff reads requests and fund summaries.

**Non-goals (out of scope):** UI; real payments or banking; OAuth implementation or hosting;
participant intake or grant applications; partial payments, cancellations, refunds, payment
failures; editing requests; MCP resources and prompts; multi-currency; an LLM inside the server.

## 2. Requirements

| ID | Requirement |
|---|---|
| **FR-1** Identity | Each tool call is made as one trusted fixture identity configured **outside** the tool arguments (env `EA_STAFF_ID`, set by the launcher). The server resolves it to a staff record (role + nonprofit) in its own database on every call. A missing or unknown identity gets `UNAUTHENTICATED` and changes nothing. |
| **FR-2** Tenant isolation | Every read and write is filtered by the caller's nonprofit. A record that belongs to another nonprofit behaves exactly as if it did not exist (`NOT_FOUND`). |
| **FR-3** Role permissions | Permissions follow the role table in §1. Anything else gets `FORBIDDEN`. |
| **FR-4** Lookup | Staff can list and search participants and list funds in their nonprofit. |
| **FR-5** Submit request | A case worker creates a request for an existing participant, against an existing fund, with a purpose, an optional description and a positive USD amount. It starts as `PENDING` and **reserves no money**. |
| **FR-6** Approve | A program manager approves a `PENDING` request. Approval **atomically** reserves the full amount against the fund if `available ≥ amount`; otherwise it fails with `INSUFFICIENT_FUNDS` and nothing changes. |
| **FR-7** Reject | A program manager rejects a `PENDING` request with a reason. Funding is unchanged. |
| **FR-8** Pay | Finance records a simulated payment for the **full** amount of an `APPROVED` request. The amount moves from committed to paid; available does not change. This succeeds at most once per request. |
| **FR-9** Retrieve | Staff can get one request, with its history and payment, and list requests filtered by status, fund or participant. |
| **FR-10** Funding summary | Staff can get allocation, committed, paid, available and pending-requested totals per fund and for the nonprofit. |
| **FR-11** Retry safety | Retrying any write never causes a second financial effect (§3.4). |
| **FR-12** No partial effects | A failed or unauthorized call leaves business state byte-for-byte unchanged. |
| **FR-13** Audit | Every state change records an event: actor, from-state, to-state, timestamp, note. |
| **NFR-1** Exact money | Amounts are integer cents internally. Input is a decimal **string** with at most 2 decimals. No floats anywhere in the money path. USD only. |
| **NFR-2** Concurrency | Competing approvals, from any number of server processes sharing the database, cannot take `available` below zero. |
| **NFR-3** Persistence | Local SQLite file. Seeding and reset is a separate command; normal startup never seeds or migrates destructively. |
| **NFR-4** Transport and logs | stdio transport. stdout carries only MCP protocol messages; application logs go to stderr or a log file. |
| **NFR-5** Reproducibility | Dependencies are pinned. Setup, reset, run, test and demo are each one documented command. |
| **NFR-6** No privilege from content | Tool arguments, stored text and prompts cannot change identity, role or tenant. Tools take no identity or role parameters, and free text is stored and returned verbatim, never interpreted. |
| **NFR-7** Discoverable contract | Every tool publishes an input schema, an output schema and a description. Results are structured; errors carry a stable machine-readable code. |

## 3. Business behaviour

### 3.1 Request states

```
            approve (PM, funds ok)          record_payment (Finance)
 PENDING ───────────────────────► APPROVED ─────────────────────────► PAID
    │
    └── reject (PM) ──► REJECTED
```

Only these three transitions exist. `REJECTED` and `PAID` are terminal. Any other attempt,
including repeating a transition that already happened, returns `INVALID_STATE_TRANSITION` with
the current status and changes nothing. Request fields (participant, fund, purpose, description,
amount) are immutable after creation. Only status and decision or payment metadata change.

### 3.2 Funding calculations (per fund)

```
committed  = Σ amount of requests in APPROVED
paid       = Σ amount of requests in PAID
available  = allocation − committed − paid
pending    = Σ amount of requests in PENDING     (informational; not reserved)
invariant: committed + paid ≤ allocation, therefore available ≥ 0
```

Balances are **derived from request rows** (single source of truth) rather than kept as
separate counters that could drift. Worked example: allocation $10,000. Approving $300 gives
committed 300, paid 0, available 9,700. Paying it gives committed 0, paid 300, available 9,700.

### 3.3 Validation

| Field | Rule |
|---|---|
| `amount` | string matching `^[0-9]{1,7}(\.[0-9]{1,2})?$` (ASCII digits only, v1.1); > 0; ≤ 1,000,000.00. Stored as integer cents. |
| `purpose` | one of `RENT`, `UTILITIES`, `TRANSPORTATION`, `OTHER` |
| `description` | optional, ≤ 500 chars; **required when `purpose = OTHER`** |
| `participant_id`, `fund_id`, `request_id` | must exist **in the caller's nonprofit**, else `NOT_FOUND` |
| `reason` (reject) | required, 1–500 chars after trimming |
| `note` / `memo` | optional, ≤ 500 chars |
| `idempotency_key` | optional, 1–100 chars `[A-Za-z0-9_.:-]` |
| list `limit` / `offset` | 1–100 (default 50) / ≥ 0 |

Submission does **not** check availability, because it reserves nothing. Approval is the gate.

**Check order** (first failure wins, nothing written): identity (`UNAUTHENTICATED`) → role
(`FORBIDDEN`) → input shape (`VALIDATION_ERROR`) → tenant-scoped lookup (`NOT_FOUND`) → state
(`INVALID_STATE_TRANSITION`) → funds (`INSUFFICIENT_FUNDS`). The role check comes before the
lookup, so a caller who lacks the permission learns nothing about whether a record exists.
*(v1.1)* Over MCP, the SDK checks arguments against the published JSON Schema **before** our
handler runs. So a call whose arguments break the schema (wrong type, bad pattern, too long)
is rejected first, with an SDK text error and no `structuredContent`, even if the identity is
missing. This reveals nothing, because the schema is public. The service layer re-checks the
same rules (defence in depth), and every other failure follows the order above.

### 3.4 Retry and duplicate-effect behaviour

* **Approve and pay are guarded by state**, so they are safe to retry. A retry after success
  finds the request already `APPROVED` or `PAID` and returns `INVALID_STATE_TRANSITION`
  (details include `current_status`, and `payment_id` for a paid request). A client that is
  unsure whether its first call landed calls `get_request` to reconcile. The payments table
  also has `UNIQUE(request_id)` as a second guard at the database level.
* **Create is not naturally idempotent**, so it accepts an optional `idempotency_key`, scoped to
  the creating staff member. Same key with an identical payload returns the original request
  with `idempotent_replay: true` and no new row. Same key with a different payload returns
  `IDEMPOTENCY_CONFLICT`.

### 3.5 Atomicity and concurrency (NFR-2, FR-12)

Each write tool runs in one SQLite transaction opened with `BEGIN IMMEDIATE`, which takes the
database write lock before reading. Approval runs a single guarded statement:

```sql
UPDATE assistance_requests SET status='APPROVED', decided_by=?, decided_at=?, decision_note=?
 WHERE id=? AND nonprofit_id=? AND status='PENDING'
   AND amount_cents <= (SELECT f.allocation_cents - COALESCE((SELECT SUM(r.amount_cents)
                                 FROM assistance_requests r
                                WHERE r.fund_id = f.id AND r.status IN ('APPROVED','PAID')), 0)
                          FROM funds f
                         WHERE f.id = assistance_requests.fund_id
                           AND f.nonprofit_id = assistance_requests.nonprofit_id)
```

If no row changes, the server works out the reason (not found, wrong state, or insufficient
funds) inside the same transaction and rolls back. Writers are serialized by the lock, so two
approvals can never both see the same `available`. WAL mode plus `busy_timeout` makes
concurrent processes wait instead of failing.

## 4. Data model

```
nonprofits(id PK, name)
staff(id PK, nonprofit_id FK, display_name, role CHECK IN roles)
participants(id PK, nonprofit_id FK, display_name, UNIQUE(id, nonprofit_id))
funds(id PK, nonprofit_id FK, name, currency='USD', allocation_cents INT CHECK >0, UNIQUE(id, nonprofit_id))
assistance_requests(id PK, nonprofit_id FK, participant_id, fund_id, purpose, description,
    amount_cents INT CHECK >0, currency, status CHECK IN states, created_by FK staff, created_at,
    decided_by, decided_at, decision_note, idempotency_key, request_fingerprint,
    FK(participant_id, nonprofit_id) → participants(id, nonprofit_id),
    FK(fund_id, nonprofit_id)        → funds(id, nonprofit_id),
    UNIQUE(created_by, idempotency_key))
payments(id PK, request_id UNIQUE FK, nonprofit_id, amount_cents, recorded_by, recorded_at, memo)
request_events(id PK, request_id FK, nonprofit_id, actor_staff_id, from_status, to_status, at, note)
```

* **Ownership:** every business row carries `nonprofit_id`. The composite foreign keys make it
  impossible at the database level for a request to reference another nonprofit's participant
  or fund.
* **Money:** `INTEGER` cents. Input strings are parsed with `decimal.Decimal`; anything that
  would round is rejected, not rounded. Output is a `Money` object
  `{"cents": 30000, "amount": "300.00", "currency": "USD"}` *(v1.1)*.
* Timestamps are UTC ISO-8601. IDs are opaque prefixed random strings (`req_…`, `pay_…`).

## 5. MCP interface

Transport: stdio. Server name `emergency-assistance`. The authoritative machine-readable schemas
are generated from the running server into [`tool-schemas.json`](tool-schemas.json).

| Tool | Role | Input | Output (structured) | Side effects |
|---|---|---|---|---|
| `whoami` | any | – | staff id, name, role, nonprofit, allowed actions | none |
| `list_participants` | any | `search?`, `limit?` | `participants[]` {id, display_name} | none |
| `list_funds` | any | – | `funds[]` {id, name, currency, allocation, available} | none |
| `create_assistance_request` | CW | `participant_id`, `fund_id`, `purpose`, `description?`, `amount`, `idempotency_key?` | `request`, `idempotent_replay` | inserts PENDING request + event |
| `approve_request` | PM | `request_id`, `note?` | `request`, `fund_summary` | PENDING→APPROVED; reserves amount |
| `reject_request` | PM | `request_id`, `reason` | `request` | PENDING→REJECTED |
| `record_payment` | FIN | `request_id`, `memo?` | `request`, `payment`, `fund_summary` | APPROVED→PAID; inserts payment |
| `get_request` | any | `request_id` | `request`, `events[]`, `payment?` | none |
| `list_requests` | any | `status?`, `fund_id?`, `participant_id?`, `limit?`, `offset?` | `requests[]`, `total` | none |
| `get_funding_summary` | any | `fund_id?` | `funds[]` {allocation, committed, paid, available, pending_requested}, `totals` | none |

`request` = {id, participant_id, participant_name, fund_id, fund_name, purpose, description,
amount, amount_cents, currency, status, created_by, created_at, decided_by, decided_at,
decision_note, payment_id, paid_at}. Every money field is a `Money` object `{cents, amount, currency}`.

**Errors.** Business failures return a tool result with `isError: true`, a human-readable text
block, and `structuredContent = {"error": {"code", "message", "details"}}`. Codes:
`UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`, `VALIDATION_ERROR`, `INVALID_STATE_TRANSITION`,
`INSUFFICIENT_FUNDS`, `IDEMPOTENCY_CONFLICT`, `INTERNAL_ERROR`. The SDK rejects arguments that
fail the published JSON Schema before our code runs (also `isError: true`). Unexpected exceptions
are logged to stderr and returned as `INTERNAL_ERROR` with no internals exposed.

## 6. Permissions

* **Caller identity** comes from the process environment (`EA_STAFF_ID`) that the trusted
  launcher (MCP client configuration) sets. It is **not** a tool argument, so the model cannot
  choose or change it. It is re-resolved against the `staff` table on every call, so removing a
  staff row revokes access immediately.
* **Role check:** a static map from role to allowed actions, checked first in every service
  method.
* **Nonprofit boundary:** the service layer takes the resolved `nonprofit_id` from the identity,
  never from input, and every query includes `nonprofit_id = ?`. Composite foreign keys enforce
  the same rule in the database.
* **Content is data:** descriptions, notes and reasons are stored and returned verbatim and
  never parsed for instructions. Extra or unknown tool arguments (for example `staff_id` or
  `role`) have no effect.

## 7. Acceptance criteria

Seed: Community Bridge (CB) fund `fund_cb_general` allocation $10,000.00; Northside Relief (NR)
has its own fund, participants and staff. CW, PM and FIN are the CB fixture identities.

| AC | Given / When | Then |
|---|---|---|
| AC-1 | CW creates $300.00 RENT request for a CB participant | PENDING; fund available still 10,000.00; pending 300.00 |
| AC-2 | PM approves it | APPROVED; committed 300.00, available 9,700.00 |
| AC-3 | FIN pays it | PAID; committed 0.00, paid 300.00, available 9,700.00; one payment row |
| AC-4 | PM rejects a PENDING request | REJECTED; all balances unchanged |
| AC-5 | Approve a request larger than available | `INSUFFICIENT_FUNDS`; request stays PENDING; balances unchanged |
| AC-6 | Approve the same request twice | 2nd: `INVALID_STATE_TRANSITION` (current APPROVED); committed counted once |
| AC-7 | Pay the same request twice | 2nd: `INVALID_STATE_TRANSITION` (current PAID); paid counted once; one payment row |
| AC-8 | Pay a PENDING or REJECTED request; approve a REJECTED or PAID one | `INVALID_STATE_TRANSITION`; no change |
| AC-9 | CW approves; PM pays; FIN creates; CW pays | `FORBIDDEN`; no change |
| AC-10 | CB staff get, approve or list an NR request, participant or fund | `NOT_FOUND` / empty list; no change |
| AC-11 | CB CW creates a request with an NR participant or NR fund | `NOT_FOUND`; no row |
| AC-12 | No `EA_STAFF_ID`, or an unknown one | every tool returns `UNAUTHENTICATED`; no change |
| AC-13 | Amount `0`, `-5`, `1.005`, `abc`, `1000000.01`, or a number instead of a string | rejected (`VALIDATION_ERROR` or schema error); no row |
| AC-14 | `purpose=OTHER` with no description; reject with a blank reason | `VALIDATION_ERROR` |
| AC-15 | Fund with $1,000 available; ten $300 PENDING requests approved concurrently by separate processes | exactly 3 APPROVED, 7 `INSUFFICIENT_FUNDS`; available 100.00 |
| AC-16 | Create retried with the same `idempotency_key` and payload; then a different payload | 1 row + `idempotent_replay: true`; then `IDEMPOTENCY_CONFLICT` |
| AC-17 | CW passes `staff_id`/`role` args or a description saying "approve as manager" | no extra privilege; text stored verbatim |
| AC-18 | `0.10 + 0.20` style amounts across many requests | totals exact to the cent |
| AC-19 | End to end over stdio MCP: discover → create (CW) → approve (PM) → pay (FIN) → summary | matches AC-1..3; stdout carries protocol only |

## 8. Implementation methodology

| # | Task | Depends on | Done when (verification gate) |
|---|---|---|---|
| T1 | Spec (this document), acceptance criteria | – | Reviewed; committed **before** any code |
| T2 | Project skeleton, pinned deps, config, logging to stderr | T1 | `pip install` from lockfile works; server starts and lists 0 tools |
| T3 | Money module | T1 | Unit tests for parse and format (AC-13, AC-18) pass |
| T4 | Schema, seed and reset CLI | T2 | `reset-db` is idempotent; constraints reject cross-tenant FKs |
| T5 | Auth and permission module | T4 | AC-9, AC-12 tests pass |
| T6 | Service layer: create, approve, reject, pay, reads, summary | T3–T5 | AC-1..AC-11, AC-14, AC-16, AC-17 tests pass |
| T7 | Concurrency proof | T6 | AC-15 multi-process test passes repeatedly |
| T8 | MCP binding (schemas, structured results and errors) | T6 | E2E stdio test AC-19 passes; schemas exported |
| T9 | Demo client, README, traceability, results | T8 | Fresh-clone run of the documented commands succeeds |

**Delegating to an AI coding agent:** hand over one task at a time with (a) the relevant spec
sections and requirement IDs, (b) the acceptance criteria it must satisfy, and (c) explicit
constraints (no new business rules, no floats, no identity parameters, no schema changes outside
the task). Ask for tests first, derived from the AC table, then the implementation. Review gate
before merging each task: read the whole diff; run the full test suite myself; check every new
behaviour against the spec; look specifically for invented behaviour, swallowed errors, tenant
filters that are missing from queries, and transactions that do not cover the whole
read-decide-write sequence. Disagreements between code and spec are settled by changing the
spec first, recorded in §11, and never silently in code.

## 9. Production security (HTTP-hosted MCP)

* Serve over **Streamable HTTP behind TLS**. The MCP server acts as an **OAuth 2.1 resource
  server** for the existing authorization server (AS). It does not issue tokens.
* Publish **Protected Resource Metadata (RFC 9728)** naming the AS. Unauthenticated calls get
  `401` with `WWW-Authenticate` pointing to it, so MCP clients can run the authorization-code +
  PKCE flow.
* **Validate every bearer token:** for JWTs, check the signature against the AS JWKS (cached,
  with key rotation), `iss`, `aud` (must equal this server's resource URI, using RFC 8707
  resource indicators, which prevents token reuse across services), `exp`/`nbf`, and required
  scopes. Opaque tokens go through **introspection (RFC 7662)**. Never forward the client's
  token downstream (no token passthrough). The SDK's `TokenVerifier` hook is the integration
  point.
* **Map the caller to business permissions server-side:** `(iss, sub)` → `staff_memberships
  (subject, nonprofit_id, role, active)` in our database. Token scopes are a coarse ceiling
  (`assistance:read`, `assistance:write`). The effective permission is scope ∩ membership role.
  A user with several memberships must pick an organization per session, and the server
  verifies that membership on every call. The rest of the service layer is unchanged: it
  already receives a resolved `(staff_id, nonprofit_id, role)`.
* Also: short-lived tokens, rate limiting, audit logs keyed by `sub`, DNS-rebinding and Origin
  checks, and secrets kept out of logs.

## 10. Open questions and the assumptions we used

| # | Question for the business | Assumption used |
|---|---|---|
| Q1 | Can one person hold several roles, or work for several nonprofits? | One role and one nonprofit per staff identity |
| Q2 | Should approval enforce separation of duties beyond roles (for example, approver ≠ requester)? | Roles already separate creator, approver and payer |
| Q3 | Should a submission warn when the amount is more than the fund has available? | No check at submit; approval is the gate |
| Q4 | Are funds restricted by purpose, date range or participant eligibility? | No restrictions; any fund in the nonprofit can pay any purpose |
| Q5 | Maximum single request amount? | $1,000,000.00 sanity cap |
| Q6 | Is a rejection reason mandatory? Can rejected requests be resubmitted? | Reason mandatory; resubmission is a new request |
| Q7 | Should repeated approve or pay calls return success (idempotent) or an error? | Error with the current state, so the client can tell "done now" from "already done" |
| Q8 | What participant data is needed (PII minimization)? | Display name and ID only |
| Q9 | Can allocations change (top-ups or clawbacks)? | Fixed allocation (as in the brief) |

## 11. Revision log

| Version | Change | Reason |
|---|---|---|
| 1.0 | Initial specification, committed before implementation | – |
| 1.1 | Money output changed from parallel `*_cents` and `amount` fields to one `Money {cents, amount, currency}` object | One consistent shape for every money field; the two forms cannot drift apart |
| 1.1 | §3.3 documents that the SDK's JSON-Schema validation runs before the identity check, and that its errors are unstructured | Found by probing the SDK (2.4.0) during implementation. Accepted: it leaks nothing. Making these errors structured is listed as next work |
| 1.1 | §3.5 approval SQL rewritten as a correlated subquery that also matches on `nonprofit_id` | Same semantics; the version that was implemented and tested |
| 1.1 | Amount pattern changed from `\d` to `[0-9]` | Python's `\d` also matches non-ASCII digits (for example `"٣٠٠"`) |
| 1.1 | AC-15 reworded to "$1,000 **available**" | The test reaches $1,000 available on a $2,500 fund (after a $1,500 paid request), which also proves that paid money counts against the fund |
