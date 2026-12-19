# How AI was used

**Tool:** Claude Code (Anthropic, model Claude Opus 5.5), run as a coding agent in VS Code on
the candidate's machine. It had shell access to run Python, pytest and git. The candidate
supplied the brief and the constraints (a public GitHub repository and complete deliverables).
The agent read the brief, then drafted the specification, the implementation, the tests and
these documents. It ran every check itself. The evidence below comes from those checks
(installed SDK source, test runs, deliberately injected bugs), not from the model saying the
work was correct. Full chat histories are omitted, as the brief allows.

## 1. Requirements analysis and specification

* **Context / prompt excerpt:** the brief's business case and rule list (*"Approval reserves the
  full requested amount… Payment moves that amount from committed to paid without reducing
  available funding a second time… prevent overspending, duplicate financial effects and
  unauthorized access"*), plus: *"create a specification before coding."*
* **What the AI proposed:** turn every rule in the brief into an ID'd requirement (FR-1…13,
  NFR-1…7) and a concrete acceptance criterion (AC-1…19). Plus design decisions that the brief
  leaves open, each written down as an assumption or open question (§10):
  * **Derive balances** from request rows instead of keeping counters, so there is no second
    copy of the truth that can drift.
  * **Retries of approve or pay return `INVALID_STATE_TRANSITION`** with the current state,
    rather than pretending to succeed (Q7). Create, which is not naturally idempotent, takes an
    `idempotency_key`.
  * **Records of another nonprofit return `NOT_FOUND`**, not `FORBIDDEN`, so their existence
    does not leak.
  * **Amounts are decimal strings**, never JSON numbers, so no float ever enters the money path.
* **Independent check:** the spec was committed (`1d45930`) before any code. Each brief rule
  was ticked off against an AC row, and each AC row has a named test ([TRACEABILITY.md](TRACEABILITY.md)).
* **Correction:** spec v1.0 claimed that the identity check runs before input validation on
  every path. Probing the real SDK (example 2) showed that schema validation runs first. The
  spec was corrected in v1.1 (§3.3, §11) instead of the code quietly drifting away from it.

## 2. Implementation planning and coding

* **Context:** `pip install mcp` resolved to **`mcp==2.4.0`**, a new major version. The model's
  memory of the v1 API (`FastMCP`, `mcp.server.fastmcp`) is wrong for v2: that import now
  raises `ModuleNotFoundError` with a migration message.
* **What the AI did:** it read the installed SDK source before writing the binding, instead of
  coding from memory. It found:
  * `MCPServer` replaces `FastMCP`.
  * A tool annotated `-> Annotated[CallToolResult, Model]` publishes `Model` as its
    `outputSchema` and checks successful results against it. That made it possible to return
    business errors as `isError: true` **with** `structuredContent.error`.
  * `pre_parse_json` leaves `str` parameters alone, so `"300.10"` is never coerced to a number.
  * `MCPServer(log_level=...)` calls `logging.basicConfig`. The server passes `log_level=None`
    so our stderr or file logging stays in charge of stdout hygiene.
* **Independent check:** a throwaway probe client
  launched the server over stdio and printed the raw results for FORBIDDEN, UNAUTHENTICATED
  (missing and unknown identity), a numeric `amount`, a bad pattern, and smuggled
  `staff_id`/`role` arguments. Each probe became a permanent test in
  [test_mcp_e2e.py](../tests/test_mcp_e2e.py).
* **A correction made while coding:** spec v1.0 gave the amount pattern as `^\d{1,7}…`. While
  implementing it, the AI noticed that Python's `\d` also matches non-ASCII digits such as
  `"٣٠٠"`. The code used `[0-9]`, a test case for exactly that input was added, and the spec
  pattern was corrected in v1.1.

## 3. Debugging and verification

* **Context:** all 137 tests passed on the first run. A suite that has never failed has not
  shown it can catch anything, so the AI wrote [scripts/mutation_check.py](../scripts/mutation_check.py).
  It injects 8 realistic bugs one at a time, for example a naive read-then-write approval,
  no balance guard, a missing nonprofit filter, float money, and a default identity, and
  checks that the suite fails.
* **What happened:** all 8 mutants were "killed", but **M7 (identity fallback) was killed by
  the race test**, which has nothing to do with identity. Re-running the race tests alone on
  unchanged code: **2 of 4 runs failed**. The failing assertion was in the test harness, not
  the business rule. Workers synchronised on a fixed start time (+3 s), and on Windows,
  starting 10 Python processes sometimes took longer, so the "workers overlapped" check
  tripped.
* **Fix:** a real barrier. Each worker imports everything, prints `READY` and blocks on stdin.
  The parent sends `GO` only after all workers are ready
  ([test_concurrency.py](../tests/test_concurrency.py)).
* **Independent evidence:**
  * 5 of 5 consecutive race-suite runs passed, in about 9 s instead of 22 s.
  * The mutation check was re-run: 8/8 killed, and M7 is now caught by the right test
    (`test_ac12_…[ghost]`).
  * The race test's power was measured against the naive mutant M1. It detected the
    overspend in **8 of 12 rounds**, so it was raised from 3 to 5 rounds per run. The odds of
    missing a naive implementation went from about 4% to about 0.4%.
  * Mutant M6 (float money) was caught only indirectly, by a boundary test. Cases such as
    `"19.99"`, `"0.29"` and `"4.35"` were added to the money unit test, because `float(x)*100`
    truncates them.

**Takeaway:** the AI was most useful when it was made to check itself against something
external: the installed SDK source, a running server, or an injected bug. The mutation check
caught a false sense of security that a green test run would have hidden.
