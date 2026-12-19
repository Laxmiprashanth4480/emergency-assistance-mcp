# How I used AI

I did this exercise with **Claude Code** (Anthropic, model Claude Opus 5.5), a coding agent
running in VS Code on my machine with shell access for Python, pytest and git. I gave it the
brief and my constraints: a public GitHub repository, every deliverable present, and work I
could defend in a follow-up interview. Claude drafted the specification, the code, the tests
and the first version of these documents.

My job was to direct the work, make the decisions that reached outside the repository, and
check the results against evidence that did not depend on the model's own claims. Full chat
histories are omitted, as the brief allows.

## What I checked myself

- **Ran the application locally over MCP.** I asked for the server to be run as a reviewer
  would. I checked two outputs:
  - The demo: discover tools → create a request as case worker → approve as program manager
    → pay as finance → funding summary. Expected result: committed 0.00, paid 300.00,
    available 9,700.00.
  - Nine misuse scenarios, each with its expected error code: wrong role, overspending,
    paying twice, paying an unapproved request, approving across nonprofits, missing
    identity, unknown identity, 3-decimal amount, and a smuggled `staff_id` argument. I also
    checked that the balances were unchanged afterwards.
- **Checked CI on a machine I don't control.** GitHub Actions ran on Ubuntu and Windows,
  installing from `requirements.lock`. It ran all tests and the demo. Both jobs passed.
- **Reviewed the deliverables against the brief's submission checklist.** I mapped each
  required item to the file that satisfies it.
- **Reviewed this document critically.** I asked for third-person "the AI did everything"
  wording to be replaced. I asked for every concrete claim to be re-verified against the
  repository: the commit order, the `mcp` version, test counts and names, timings, and the
  links. This version is the result.
- **Published it myself.** I created the GitHub repository; the code was pushed only after that.

## Example 1: requirements analysis and specification

**Prompt excerpt (mine):** *"complete the assessment properly because I will have a follow up
interview on this"*, given together with the brief. The brief says: *"create a specification
before coding … clear enough for another engineer or AI coding agent to implement without
inventing important business behavior."*

**Suggestion:** Claude turned every rule in the brief into a requirement with an ID (FR-1…13,
NFR-1…7) and an acceptance criterion (AC-1…19). It also proposed decisions for the gaps the
brief leaves open. Each one is recorded in SPEC §10 as an assumption:

- **Derive balances** from request states instead of storing counters, so there is no second
  copy of the truth that can drift.
- **Retried approve or pay calls return `INVALID_STATE_TRANSITION`** with the current state,
  rather than pretending to succeed. Create, which is not naturally safe to retry, takes an
  `idempotency_key`.
- **Another nonprofit's records return `NOT_FOUND`**, not `FORBIDDEN`, so their existence
  does not leak.
- **Amounts are decimal strings**, never JSON numbers, so no float enters the money path.

**Evidence:** the spec was committed (`1d45930`, 19:21) before the first code commit
(`5aef8f9`, 19:33). Each AC row has a named test in [TRACEABILITY.md](TRACEABILITY.md).

**Correction:** spec v1.0 said the identity check runs before input validation on every path.
Probing the real SDK (example 2) showed that the SDK's schema validation runs first. The spec
was corrected in v1.1 (§3.3, §11), instead of letting the code drift away from it.

## Example 2: implementation planning and coding

**Prompt excerpt (brief):** *"Build a headless MCP server using your preferred language and a
compatible MCP SDK … validated inputs, defined output schemas and structured results."*

**Context:** `pip install mcp` installed **`mcp==2.4.0`**, a new major version. The v1 API
(`FastMCP`, `mcp.server.fastmcp`) no longer exists: importing it raises `ModuleNotFoundError`.

**Suggestion:** instead of coding from memory, Claude read the installed SDK source first. It
found four things that shaped the server:

- `MCPServer` replaces `FastMCP`.
- A tool declared `-> Annotated[CallToolResult, Model]` publishes `Model` as its output schema.
  It can also return business errors as `isError: true` **with** a structured
  `structuredContent.error`.
- `pre_parse_json` leaves `str` parameters alone, so `"300.10"` is never turned into a number.
- `MCPServer(log_level=...)` calls `logging.basicConfig`. The server passes `log_level=None`
  so the application's own logging setup (stderr or a file) stays in control and stdout
  carries only MCP messages.

**Evidence:** a throwaway probe client started the server over stdio. It printed the raw
results for these cases: wrong role, missing identity, unknown identity, a numeric `amount`, a
badly formatted `amount`, and smuggled `staff_id`/`role` arguments. Each case became a
permanent test in [test_mcp_e2e.py](../tests/test_mcp_e2e.py).

**Correction:** spec v1.0 gave the amount pattern as `^\d{1,7}…`. Python's `\d` also matches
non-ASCII digits such as `"٣٠٠"`. The code uses `[0-9]` instead, a test covers exactly that
input, and the spec was corrected in v1.1.

## Example 3: debugging and verification

**Prompt excerpt (brief):** *"Explain how competing approvals are handled and how you verified
that protection … Report actual results, including failed or unrun checks."*

**Context:** the first full run passed every test: 137 passed, 4 skipped. *(The 4 skips were
not untested behaviour. The role-matrix test generated all 12 role × action pairs and skipped
the 4 allowed ones, because the workflow tests already cover those. The matrix was then
changed to generate only the 8 forbidden pairs, so the current suite runs 143 tests with 0
skipped; see [TEST_RESULTS.md](TEST_RESULTS.md).)* A suite that has
never failed has not shown it can catch anything. So Claude wrote
[scripts/mutation_check.py](../scripts/mutation_check.py). It injects 8 realistic bugs one at
a time, for example a naive approval that reads the balance and then writes, a missing balance
check, a missing nonprofit filter, float money, and a fallback identity. For each one it
checks that the tests fail.

**What happened:** all 8 bugs were caught, but **M7 (identity fallback) was caught by the race
test**, which has nothing to do with identity. When the race tests were re-run alone on the
unchanged code, **2 of 4 runs failed**. The fault was in the test harness, not the business rule.
Workers synchronised on a fixed start time (+3 s), and on Windows, starting 10 Python
processes sometimes took longer than that.

**Fix:** a real barrier. Each worker loads everything, prints `READY` and waits on stdin. The
parent sends `GO` only after every worker is ready ([test_concurrency.py](../tests/test_concurrency.py)).

**Evidence:**

- 5 of 5 consecutive race-suite runs passed, taking 7–10 s instead of about 22 s.
- The mutation check was re-run: 8 of 8 bugs caught, and M7 is now caught by the right test,
  `test_ac12_missing_or_unknown_identity_is_rejected_everywhere[ghost]`.
- Against the naive implementation (bug M1), the race test caught the
  overspend in **8 of 12 rounds**. Rounds per run went from 3 to 5, which cuts the chance of
  missing it from about 4% to about 0.4%.
- Bug M6 (float money) was caught only indirectly, by a boundary test. So `"19.99"`, `"0.29"`
  and `"4.35"` were added to the money unit test, because `float(x)*100` truncates each of them.

**Takeaway:** the AI was most reliable when I made it check its work against something outside
itself: the installed SDK source, a running server, an injected bug, or CI on another
operating system. A green test run on its own would have hidden the flaky race test.
