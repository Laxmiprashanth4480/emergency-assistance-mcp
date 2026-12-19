# Emergency Assistance Funding: MCP server

A headless [Model Context Protocol](https://modelcontextprotocol.io) server that lets AI
assistants and other MCP clients run a nonprofit's emergency-assistance workflow. Case workers
submit requests, program managers approve or reject them, finance staff record simulated
payments, and all staff read requests and fund balances. It guarantees no overspending, no
duplicate financial effects, and no access outside the caller's role and nonprofit.

Python 3.12 · official MCP Python SDK (`mcp==2.4.0`) · SQLite · stdio transport.

| Deliverable | Where |
|---|---|
| Specification (v1.0 committed before code; revisions in §11) | [docs/SPEC.md](docs/SPEC.md) |
| Implementation plan, delegation and review approach | [SPEC §8](docs/SPEC.md#8-implementation-methodology) |
| Production security (OAuth for an HTTP-hosted MCP server) | [SPEC §9](docs/SPEC.md#9-production-security-http-hosted-mcp) |
| Requirement → code → test mapping | [docs/TRACEABILITY.md](docs/TRACEABILITY.md) |
| Actual test, demo and mutation results | [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md) |
| AI workflow evidence | [docs/AI_WORKFLOW.md](docs/AI_WORKFLOW.md) |
| Machine-readable tool contract | [docs/tool-schemas.json](docs/tool-schemas.json) |
| MCP client demonstration | [scripts/demo_client.py](scripts/demo_client.py) |
| MCP client configuration example | [examples/mcp-client-config.json](examples/mcp-client-config.json) |

## Setup and run

Requires Python 3.11+ (developed and tested on 3.12). The commands are for macOS and Linux.
On Windows, use `.venv\Scripts\python` instead of `.venv/bin/python`.

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.lock        # exact pinned versions
.venv/bin/python -m pip install -e . --no-deps

# Setup / reset (separate from startup): wipes and re-seeds ./data/assistance.db
.venv/bin/python -m emergency_assistance.reset_db

# Run the server over stdio as one fixture identity (normally an MCP client launches this)
EA_STAFF_ID=cb_case_worker .venv/bin/python -m emergency_assistance

# Tests (about 60-80 s; the e2e and concurrency tests start real processes)
.venv/bin/python -m pytest -v
.venv/bin/python -m pytest -m "not e2e and not concurrency"   # fast subset, about 10 s

# End-to-end demo over MCP: discover -> create (CW) -> approve (PM) -> pay (FIN) -> summary
.venv/bin/python scripts/demo_client.py

# Optional: prove the tests catch real bugs (injects 8 bugs, about 2 min)
.venv/bin/python scripts/mutation_check.py
```

**Configuration (environment, set by the launcher):** `EA_STAFF_ID` is the fixture identity
(required for any tool call). `EA_DB_PATH` defaults to `./data/assistance.db`. `EA_LOG_FILE`
is optional; logs go to stderr by default, because stdout is reserved for MCP. `EA_LOG_LEVEL`
defaults to `INFO`. To use the server from an MCP client such as Claude Desktop, copy
[examples/mcp-client-config.json](examples/mcp-client-config.json) and fix the paths. It
defines one server entry per staff identity.

**Seed data** (`reset_db`), all synthetic:

| Nonprofit | Staff (`EA_STAFF_ID`) | Participants | Funds |
|---|---|---|---|
| Community Bridge | `cb_case_worker`, `cb_program_manager`, `cb_finance` | `par_cb_001..003` | `fund_cb_general` $10,000; `fund_cb_transport` $2,500 |
| Northside Relief | `nr_case_worker`, `nr_program_manager`, `nr_finance` | `par_nr_001..002` | `fund_nr_relief` $5,000 |

**Tools:** `whoami`, `list_participants`, `list_funds`, `create_assistance_request`,
`approve_request`, `reject_request`, `record_payment`, `get_request`, `list_requests`,
`get_funding_summary`. See [SPEC §5](docs/SPEC.md#5-mcp-interface) for details.

## Design decisions

* **Layering:** `server.py` (MCP binding, no business logic) → `service.py` (rules, the check
  order, transactions) → SQLite. Tests drive the service directly for speed and exactness, and
  drive the real stdio server for the end-to-end paths.
* **Identity is process configuration, not a tool argument.** It is resolved against the
  `staff` table on every call. No tool schema contains an identity, role or nonprofit field, so
  a model or a prompt injection has nothing to set.
* **Competing approvals:** each write runs in a `BEGIN IMMEDIATE` transaction, which takes
  SQLite's single write lock before reading. Approval is one guarded `UPDATE … WHERE
  status='PENDING' AND amount <= available`, with `available` computed in the same statement.
  Writers are serialized across processes, so two approvals can never both see the same
  balance. **Verification:** separate OS processes are released together through a READY/GO
  barrier, for example ten $300 approvals against $1,000. The result is always exactly 3
  approved, 7 `INSUFFICIENT_FUNDS`, and $100.00 left. The test is run for 5 rounds. A
  deliberately naive mutant (read the balance, then write) fails this test in about 2 of 3
  rounds ([AI_WORKFLOW, example 3](docs/AI_WORKFLOW.md#example-3-debugging-and-verification)).
* **Balances are derived** from request states, not stored counters. Paid requests keep
  counting against the fund. Payments also have `UNIQUE(request_id)` as a database-level
  guard against a second payment.
* **Money** is integer cents. Input is a decimal string (`"300.00"`) and anything with more
  than 2 decimals is rejected, never rounded. Output is a `{cents, amount, currency}` object.
* **Errors** are `isError: true` results with a stable `structuredContent.error.code`.
  Records of another nonprofit get `NOT_FOUND`, the same as missing ones.

## Assumptions, limitations and next priorities

The main assumptions are in [SPEC §10](docs/SPEC.md#10-open-questions-and-the-assumptions-we-used):
one role per staff member, no availability check at submission, a mandatory rejection
reason, a $1M cap per request, and repeated approve or pay calls return errors instead of
replaying.

**Known limitations**
* Arguments that break the JSON Schema are rejected by the SDK **before** our handler runs.
  So they get a plain-text error without `structuredContent`, and this happens before the
  identity check. It leaks nothing, because the schema is public. The service re-validates the
  same rules anyway (SPEC v1.1).
* One identity per server process (one stdio client = one staff member). There are no
  sessions or tokens; that is the production design in SPEC §9.
* SQLite serializes all writers. That is correct and fast enough for one organization's local
  use, but not a multi-tenant production database.
* The race tests give strong evidence, not proof. Correctness rests on SQLite's documented
  locking. A naive implementation is caught about 99.6% of the time over 5 rounds.
* The mutation check runs the service-level suite, not the MCP e2e tests, because the SDK
  starts the server with a minimal environment and does not pass `PYTHONPATH`.
* Developed and run on Windows 11 with Python 3.12. The CI workflow adds Ubuntu; its results
  are visible on the repository's Actions tab.

**Next priorities:** (1) structured errors for schema failures as well, using SDK middleware;
(2) Streamable HTTP + OAuth resource-server integration (SPEC §9); (3) PostgreSQL with
migrations and row-level locking on the fund (`SELECT … FOR UPDATE`); (4) property-based tests
of the invariant `committed + paid ≤ allocation` over random operation sequences; (5)
answers to the open questions (fund restrictions, allocation changes, separation of duties).

## Time spent

About **2 hours 10 minutes** in total (19:05–21:15 IST, 2026-12-19), within the 3-hour
limit. All of it was AI-assisted. The phase boundaries match the commit timestamps in the git
history.

| Phase | Time | What was done |
|---|---|---|
| Understanding and design | 19:05–19:21 (~15 min) | Read the brief; checked the MCP SDK 2.4 API; wrote and committed the specification |
| Implementation | 19:21–19:33 (~12 min) | Money, schema, auth, service layer, MCP binding, seed/reset, demo client |
| Testing and verification | 19:33–19:47 (~15 min) | 143 tests; mutation check; diagnosing and fixing the flaky race harness |
| Documentation | 19:47–20:01 (~15 min) | Spec v1.1 revisions, traceability, AI workflow, README; fresh-clone verification |
| Publishing and CI | 20:01–20:35 (~35 min) | GitHub repository, CI on Ubuntu and Windows (green), local end-to-end and failure-scenario testing over MCP |
| Review | 20:35–21:15 (~40 min) | Reviewed the deliverables against the submission checklist |

[AI_WORKFLOW.md](docs/AI_WORKFLOW.md) describes how the work was split between the
candidate and the AI.

## Layout

```
src/emergency_assistance/  __main__.py (startup)  server.py (MCP)  service.py (rules)
                           auth.py  money.py  db.py (schema/tx)  models.py  errors.py
                           config.py  reset_db.py (seed/reset)
tests/                     unit, service, permission, concurrency (multi-process), MCP e2e
scripts/                   demo_client.py  dump_schemas.py  mutation_check.py
docs/                      SPEC.md  TRACEABILITY.md  TEST_RESULTS.md  AI_WORKFLOW.md  tool-schemas.json
```
