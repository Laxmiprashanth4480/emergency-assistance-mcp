# Actual results

All results below come from a **fresh clone** of this repository, installed only from
`requirements.lock` into a new virtualenv, on 2026-12-19. Machine: Windows 11 Pro, Python 3.12.10.
Commands are exactly those in the README.

## Summary

| Check | Command | Result |
|---|---|---|
| Full suite | `python -m pytest -v` | **143 passed, 0 failed, 0 skipped** in about 62 s |
| Fast subset | `python -m pytest -m "not e2e and not concurrency"` | 123 passed, 20 deselected in 9 s |
| MCP demo | `python scripts/demo_client.py` | exit 0; final summary committed 0.00, paid 300.00, available 9700.00 |
| Mutation check | `python scripts/mutation_check.py` | **8/8 injected bugs caught** (about 1.5 min) |
| Race-suite stability | `pytest tests/test_concurrency.py`, repeated 5 times after the barrier fix | 5/5 passed |

| Test file | Passed |
|---|---|
| `test_concurrency.py` | 8 |
| `test_funding_guards.py` | 8 |
| `test_mcp_e2e.py` | 12 |
| `test_money.py` | 37 |
| `test_permissions.py` | 25 |
| `test_storage.py` | 8 |
| `test_validation.py` | 31 |
| `test_workflow.py` | 14 |

## Failures seen during development (not hidden)

* **Concurrency harness flake (fixed).** The first harness started workers at a fixed time
  (+3 s). On Windows it failed **2 of 4** repeated runs with `a worker started late; race not
  exercised`. The business assertions never failed. It was replaced with a READY/GO barrier;
  details in [AI_WORKFLOW.md, example 3](AI_WORKFLOW.md#example-3-debugging-and-verification).
* **Mutation M7 false kill.** Before that fix, the identity mutant was "caught" by the flaky
  race test. After the fix it is caught by `test_ac12_…[ghost]`.
* **Detection rate of the race test against a naive implementation (M1):** 8 of 12 rounds
  per measurement. The suite therefore runs 5 rounds.

## Checks not run

* No CI result is recorded here: the GitHub Actions workflow (Ubuntu + Windows) runs on push,
  and its results are on the repository's **Actions** tab. Locally, only Windows was used.
* The server was not connected to an interactive LLM client (for example Claude Desktop) during
  the exercise. MCP behaviour is verified by the SDK's own client in the e2e tests and the demo.
* No load or soak testing, no fuzzing or property-based testing (listed as next work).
* The mutation check covers the service-level and race tests, not the MCP e2e tests (see README limitations).

## Mutation check output

```
KILLED   M1-race              Naive approval: read the balance, then UPDATE in separate autocommit statements (no lock, no guard)
         FAILED tests/test_concurrency.py::test_ac15_competing_approvals_never_overspend[0]
KILLED   M2-no-funds-guard    Approval ignores the fund balance
         FAILED tests/test_concurrency.py::test_ac15_competing_approvals_never_overspend[0]
KILLED   M3-tenant-leak       Request lookup forgets the nonprofit filter
         FAILED tests/test_permissions.py::test_ac10_other_nonprofit_records_are_invisible
KILLED   M4-role              Program managers may also record payments
         FAILED tests/test_permissions.py::test_ac9_role_matrix_forbidden_actions_change_nothing[cb_program_manager-pay]
KILLED   M5-pay-any-state     Payment skips the APPROVED-state check
         FAILED tests/test_concurrency.py::test_concurrent_payment_retries_pay_once - ...
KILLED   M6-float-money       Amounts parsed through float
         FAILED tests/test_funding_guards.py::test_exact_boundary_can_be_fully_committed_then_one_cent_more_fails
KILLED   M7-unknown-identity  Unknown identity falls back to a default staff member
         FAILED tests/test_permissions.py::test_ac12_missing_or_unknown_identity_is_rejected_everywhere[ghost]
KILLED   M8-idempotency       Idempotency replay ignores a changed payload
         FAILED tests/test_validation.py::test_ac16_idempotent_create_replays_without_duplicating

8/8 mutants killed

real	1m36.444s
user	0m0.015s
sys	0m0.045s
```

## Demo output (`scripts/demo_client.py`)

```
Reset demo database at <repo>/data/demo.db

=== Connected to emergency-assistance 1.0.0; discovered 10 tools ===
- whoami: Show the staff identity this server acts as: role, nonprofit and the actions it may perform.
- list_participants: List or search participants of your nonprofit (by name substring or exact id).
- list_funds: List your nonprofit's funds with allocation and currently available balance.
- create_assistance_request: Case workers only. Submit an assistance request for an existing participant against one of [...]
- approve_request: Program managers only. Approve a PENDING request, atomically reserving its full amount against [...]
- reject_request: Program managers only. Reject a PENDING request with a reason. Funding is unchanged.
- record_payment: Finance staff only. Record a simulated payment for the full amount of an APPROVED request. [...]
- get_request: Get one assistance request with its status history and payment (if paid).
- list_requests: List your nonprofit's assistance requests, newest first, optionally filtered.
- get_funding_summary: Funding summary per fund and in total: allocation, committed (approved, unpaid), paid, [...]

=== whoami (case worker) ===
{
  "staff_id": "cb_case_worker",
  "display_name": "Casey Rivera",
  "role": "CASE_WORKER",
  "nonprofit_id": "np_community_bridge",
  "nonprofit_name": "Community Bridge",
  "allowed_actions": [
    "CREATE_REQUEST",
    "READ"
  ]
}

=== Funding before ===
{
  "fund_id": "fund_cb_general",
  "fund_name": "Emergency Housing & Utilities Grant",
  "allocation": "10000.00 USD",
  "committed": "0.00 USD",
  "paid": "0.00 USD",
  "available": "10000.00 USD",
  "pending_requested": "0.00 USD"
}

=== Created (cb_case_worker) ===
{
  "id": "req_82b74e6fc80d93b9",
  "status": "PENDING",
  "amount": "300.00 USD"
}

=== Approved (cb_program_manager) ===
{
  "status": "APPROVED",
  "fund": {
    "fund_id": "fund_cb_general",
    "fund_name": "Emergency Housing & Utilities Grant",
    "allocation": "10000.00 USD",
    "committed": "300.00 USD",
    "paid": "0.00 USD",
    "available": "9700.00 USD",
    "pending_requested": "0.00 USD"
  }
}

=== Paid (cb_finance) ===
{
  "status": "PAID",
  "payment": {
    "id": "pay_4100a1fbbb6d4132",
    "request_id": "req_82b74e6fc80d93b9",
    "amount": "300.00 USD",
    "recorded_by": "cb_finance",
    "recorded_at": "2026-12-19T14:22:49.848941Z",
    "memo": "Simulated ACH",
    "simulated": true
  }
}

=== Final funding summary ===
{
  "fund_id": "fund_cb_general",
  "fund_name": "Emergency Housing & Utilities Grant",
  "allocation": "10000.00 USD",
  "committed": "0.00 USD",
  "paid": "300.00 USD",
  "available": "9700.00 USD",
  "pending_requested": "0.00 USD"
}

=== Request history ===
[
  "None -> PENDING by cb_case_worker",
  "PENDING -> APPROVED by cb_program_manager",
  "APPROVED -> PAID by cb_finance"
]

Demo OK: committed 0.00, paid 300.00, available 9700.00 (of 10000.00).
exit=0
```

## Full test output (`pytest -v`)

```
============================= test session starts =============================
platform win32 -- Python 3.12.10, pytest-9.2.0, pluggy-1.7.0
tests/test_concurrency.py::test_ac15_competing_approvals_never_overspend[0] PASSED [  0%]
tests/test_concurrency.py::test_ac15_competing_approvals_never_overspend[1] PASSED [  1%]
tests/test_concurrency.py::test_ac15_competing_approvals_never_overspend[2] PASSED [  2%]
tests/test_concurrency.py::test_ac15_competing_approvals_never_overspend[3] PASSED [  2%]
tests/test_concurrency.py::test_ac15_competing_approvals_never_overspend[4] PASSED [  3%]
tests/test_concurrency.py::test_same_request_approved_by_many_processes_is_committed_once PASSED [  4%]
tests/test_concurrency.py::test_concurrent_payment_retries_pay_once PASSED [  4%]
tests/test_concurrency.py::test_approve_and_reject_race_has_exactly_one_winner PASSED [  5%]
tests/test_funding_guards.py::test_ac5_insufficient_funds_leaves_everything_unchanged PASSED [  6%]
tests/test_funding_guards.py::test_exact_boundary_can_be_fully_committed_then_one_cent_more_fails PASSED [  6%]
tests/test_funding_guards.py::test_paid_amounts_still_count_against_available PASSED [  7%]
tests/test_funding_guards.py::test_ac6_repeated_approval_has_no_second_effect PASSED [  8%]
tests/test_funding_guards.py::test_ac7_payment_retry_has_no_second_effect PASSED [  9%]
tests/test_funding_guards.py::test_database_also_refuses_a_second_payment_row PASSED [  9%]
tests/test_funding_guards.py::test_pending_requests_do_not_block_approval_of_others PASSED [ 10%]
tests/test_funding_guards.py::test_rejecting_does_not_touch_other_funds PASSED [ 11%]
tests/test_mcp_e2e.py::test_tools_are_discoverable_with_input_and_output_schemas PASSED [ 11%]
tests/test_mcp_e2e.py::test_ac19_full_workflow_across_three_identities PASSED [ 12%]
tests/test_mcp_e2e.py::test_business_errors_are_structured_over_mcp PASSED [ 13%]
tests/test_mcp_e2e.py::test_ac12_missing_or_unknown_identity_over_mcp[None] PASSED [ 13%]
tests/test_mcp_e2e.py::test_ac12_missing_or_unknown_identity_over_mcp[ghost] PASSED [ 14%]
tests/test_mcp_e2e.py::test_ac17_extra_identity_arguments_are_ignored PASSED [ 15%]
tests/test_mcp_e2e.py::test_ac13_schema_rejects_bad_amounts_before_business_logic[300] PASSED [ 16%]
tests/test_mcp_e2e.py::test_ac13_schema_rejects_bad_amounts_before_business_logic[300.5] PASSED [ 16%]
tests/test_mcp_e2e.py::test_ac13_schema_rejects_bad_amounts_before_business_logic[1.005] PASSED [ 17%]
tests/test_mcp_e2e.py::test_ac13_schema_rejects_bad_amounts_before_business_logic[-1] PASSED [ 18%]
tests/test_mcp_e2e.py::test_ac13_schema_rejects_bad_amounts_before_business_logic[abc] PASSED [ 18%]
tests/test_mcp_e2e.py::test_stdout_carries_only_protocol_and_logs_go_to_stderr PASSED [ 19%]
tests/test_money.py::test_parse_valid_amounts_exactly[300-30000] PASSED  [ 20%]
tests/test_money.py::test_parse_valid_amounts_exactly[300.1-30010] PASSED [ 20%]
tests/test_money.py::test_parse_valid_amounts_exactly[300.10-30010] PASSED [ 21%]
tests/test_money.py::test_parse_valid_amounts_exactly[0.01-1] PASSED     [ 22%]
tests/test_money.py::test_parse_valid_amounts_exactly[0.10-10] PASSED    [ 23%]
tests/test_money.py::test_parse_valid_amounts_exactly[1000000.00-100000000] PASSED [ 23%]
tests/test_money.py::test_parse_valid_amounts_exactly[007.5-750] PASSED  [ 24%]
tests/test_money.py::test_parse_valid_amounts_exactly[19.99-1999] PASSED [ 25%]
tests/test_money.py::test_parse_valid_amounts_exactly[0.29-29] PASSED    [ 25%]
tests/test_money.py::test_parse_valid_amounts_exactly[4.35-435] PASSED   [ 26%]
tests/test_money.py::test_parse_rejects_invalid_amounts[0] PASSED        [ 27%]
tests/test_money.py::test_parse_rejects_invalid_amounts[0.00] PASSED     [ 27%]
tests/test_money.py::test_parse_rejects_invalid_amounts[-5] PASSED       [ 28%]
tests/test_money.py::test_parse_rejects_invalid_amounts[-0.01] PASSED    [ 29%]
tests/test_money.py::test_parse_rejects_invalid_amounts[1.005] PASSED    [ 30%]
tests/test_money.py::test_parse_rejects_invalid_amounts[abc] PASSED      [ 30%]
tests/test_money.py::test_parse_rejects_invalid_amounts[] PASSED         [ 31%]
tests/test_money.py::test_parse_rejects_invalid_amounts[ 300] PASSED     [ 32%]
tests/test_money.py::test_parse_rejects_invalid_amounts[300 ] PASSED     [ 32%]
tests/test_money.py::test_parse_rejects_invalid_amounts[1e3] PASSED      [ 33%]
tests/test_money.py::test_parse_rejects_invalid_amounts[1,000.00] PASSED [ 34%]
tests/test_money.py::test_parse_rejects_invalid_amounts[.50] PASSED      [ 34%]
tests/test_money.py::test_parse_rejects_invalid_amounts[5.] PASSED       [ 35%]
tests/test_money.py::test_parse_rejects_invalid_amounts[1000000.01] PASSED [ 36%]
tests/test_money.py::test_parse_rejects_invalid_amounts[99999999] PASSED [ 37%]
tests/test_money.py::test_parse_rejects_invalid_amounts[\u0663\u0660\u0660] PASSED [ 37%]
tests/test_money.py::test_parse_rejects_invalid_amounts[300] PASSED      [ 38%]
tests/test_money.py::test_parse_rejects_invalid_amounts[300.0] PASSED    [ 39%]
tests/test_money.py::test_parse_rejects_invalid_amounts[0.1] PASSED      [ 39%]
tests/test_money.py::test_parse_rejects_invalid_amounts[None] PASSED     [ 40%]
tests/test_money.py::test_parse_rejects_invalid_amounts[True] PASSED     [ 41%]
tests/test_money.py::test_format_cents[0-0.00] PASSED                    [ 41%]
tests/test_money.py::test_format_cents[1-0.01] PASSED                    [ 42%]
tests/test_money.py::test_format_cents[30010-300.10] PASSED              [ 43%]
tests/test_money.py::test_format_cents[100000000-1000000.00] PASSED      [ 44%]
tests/test_money.py::test_format_cents[-150--1.50] PASSED                [ 44%]
tests/test_money.py::test_round_trip_has_no_float_drift PASSED           [ 45%]
tests/test_permissions.py::test_role_matrix_is_complete PASSED           [ 46%]
tests/test_permissions.py::test_ac9_role_matrix_forbidden_actions_change_nothing[cb_program_manager-create] PASSED [ 46%]
tests/test_permissions.py::test_ac9_role_matrix_forbidden_actions_change_nothing[cb_finance-create] PASSED [ 47%]
tests/test_permissions.py::test_ac9_role_matrix_forbidden_actions_change_nothing[cb_case_worker-approve] PASSED [ 48%]
tests/test_permissions.py::test_ac9_role_matrix_forbidden_actions_change_nothing[cb_finance-approve] PASSED [ 48%]
tests/test_permissions.py::test_ac9_role_matrix_forbidden_actions_change_nothing[cb_case_worker-reject] PASSED [ 49%]
tests/test_permissions.py::test_ac9_role_matrix_forbidden_actions_change_nothing[cb_finance-reject] PASSED [ 50%]
tests/test_permissions.py::test_ac9_role_matrix_forbidden_actions_change_nothing[cb_case_worker-pay] PASSED [ 51%]
tests/test_permissions.py::test_ac9_role_matrix_forbidden_actions_change_nothing[cb_program_manager-pay] PASSED [ 51%]
tests/test_permissions.py::test_all_roles_can_read[cb_case_worker] PASSED [ 52%]
tests/test_permissions.py::test_all_roles_can_read[cb_program_manager] PASSED [ 53%]
tests/test_permissions.py::test_all_roles_can_read[cb_finance] PASSED    [ 53%]
tests/test_permissions.py::test_ac10_other_nonprofit_records_are_invisible PASSED [ 54%]
tests/test_permissions.py::test_ac10_missing_and_foreign_ids_give_identical_errors PASSED [ 55%]
tests/test_permissions.py::test_ac11_cannot_create_with_other_nonprofits_participant_or_fund[par_nr_001-fund_cb_general] PASSED [ 55%]
tests/test_permissions.py::test_ac11_cannot_create_with_other_nonprofits_participant_or_fund[par_cb_001-fund_nr_relief] PASSED [ 56%]
tests/test_permissions.py::test_ac11_cannot_create_with_other_nonprofits_participant_or_fund[par_nr_001-fund_nr_relief] PASSED [ 57%]
tests/test_permissions.py::test_ac12_missing_or_unknown_identity_is_rejected_everywhere[None] PASSED [ 58%]
tests/test_permissions.py::test_ac12_missing_or_unknown_identity_is_rejected_everywhere[] PASSED [ 58%]
tests/test_permissions.py::test_ac12_missing_or_unknown_identity_is_rejected_everywhere[ghost] PASSED [ 59%]
tests/test_permissions.py::test_ac12_missing_or_unknown_identity_is_rejected_everywhere[CB_CASE_WORKER] PASSED [ 60%]
tests/test_permissions.py::test_ac12_missing_or_unknown_identity_is_rejected_everywhere[cb_case_worker ] PASSED [ 60%]
tests/test_permissions.py::test_ac12_missing_or_unknown_identity_is_rejected_everywhere[' OR 1=1 --] PASSED [ 61%]
tests/test_permissions.py::test_identity_is_resolved_per_call_so_removal_revokes_access PASSED [ 62%]
tests/test_permissions.py::test_ac17_stored_text_grants_nothing_and_is_kept_verbatim PASSED [ 62%]
tests/test_storage.py::test_data_persists_across_service_instances PASSED [ 63%]
tests/test_storage.py::test_reset_is_repeatable_and_wipes_requests PASSED [ 64%]
tests/test_storage.py::test_composite_foreign_keys_block_cross_tenant_rows PASSED [ 65%]
tests/test_storage.py::test_check_constraints[amount_cents-0] PASSED     [ 65%]
tests/test_storage.py::test_check_constraints[amount_cents--1] PASSED    [ 66%]
tests/test_storage.py::test_check_constraints[status-CANCELLED] PASSED   [ 67%]
tests/test_storage.py::test_check_constraints[purpose-FOOD] PASSED       [ 67%]
tests/test_storage.py::test_startup_refuses_an_uninitialized_database_and_does_not_create_it PASSED [ 68%]
tests/test_validation.py::test_ac13_invalid_amount_creates_nothing[0] PASSED [ 69%]
tests/test_validation.py::test_ac13_invalid_amount_creates_nothing[0.00] PASSED [ 69%]
tests/test_validation.py::test_ac13_invalid_amount_creates_nothing[-5] PASSED [ 70%]
tests/test_validation.py::test_ac13_invalid_amount_creates_nothing[1.005] PASSED [ 71%]
tests/test_validation.py::test_ac13_invalid_amount_creates_nothing[abc] PASSED [ 72%]
tests/test_validation.py::test_ac13_invalid_amount_creates_nothing[1000000.01] PASSED [ 72%]
tests/test_validation.py::test_ac13_invalid_amount_creates_nothing[] PASSED [ 73%]
tests/test_validation.py::test_ac13_invalid_amount_creates_nothing[300] PASSED [ 74%]
tests/test_validation.py::test_ac13_invalid_amount_creates_nothing[300.5] PASSED [ 74%]
tests/test_validation.py::test_ac13_invalid_amount_creates_nothing[None] PASSED [ 75%]
tests/test_validation.py::test_ac14_field_validation[kwargs0-purpose] PASSED [ 76%]
tests/test_validation.py::test_ac14_field_validation[kwargs1-purpose] PASSED [ 76%]
tests/test_validation.py::test_ac14_field_validation[kwargs2-description] PASSED [ 77%]
tests/test_validation.py::test_ac14_field_validation[kwargs3-description] PASSED [ 78%]
tests/test_validation.py::test_ac14_field_validation[kwargs4-description] PASSED [ 79%]
tests/test_validation.py::test_ac14_field_validation[kwargs5-participant_id] PASSED [ 79%]
tests/test_validation.py::test_ac14_field_validation[kwargs6-fund_id] PASSED [ 80%]
tests/test_validation.py::test_ac14_field_validation[kwargs7-idempotency_key] PASSED [ 81%]
tests/test_validation.py::test_ac14_field_validation[kwargs8-idempotency_key] PASSED [ 81%]
tests/test_validation.py::test_ac14_reject_requires_a_reason[] PASSED    [ 82%]
tests/test_validation.py::test_ac14_reject_requires_a_reason[   ] PASSED [ 83%]
tests/test_validation.py::test_ac14_reject_requires_a_reason[None] PASSED [ 83%]
tests/test_validation.py::test_ac14_reject_requires_a_reason[reason3] PASSED [ 84%]
tests/test_validation.py::test_unknown_ids_are_not_found PASSED          [ 85%]
tests/test_validation.py::test_list_parameter_validation[kwargs0-limit] PASSED [ 86%]
tests/test_validation.py::test_list_parameter_validation[kwargs1-limit] PASSED [ 86%]
tests/test_validation.py::test_list_parameter_validation[kwargs2-offset] PASSED [ 87%]
tests/test_validation.py::test_list_parameter_validation[kwargs3-status] PASSED [ 88%]
tests/test_validation.py::test_ac16_idempotent_create_replays_without_duplicating PASSED [ 88%]
tests/test_validation.py::test_ac16_replay_still_returns_current_state PASSED [ 89%]
tests/test_validation.py::test_without_key_each_call_is_a_new_request PASSED [ 90%]
tests/test_workflow.py::test_ac1_create_is_pending_and_reserves_nothing PASSED [ 90%]
tests/test_workflow.py::test_ac2_ac3_approve_reserves_then_payment_moves_committed_to_paid PASSED [ 91%]
tests/test_workflow.py::test_ac4_reject_leaves_funding_unchanged PASSED  [ 92%]
tests/test_workflow.py::test_fr13_history_records_every_transition_with_actor PASSED [ 93%]
tests/test_workflow.py::test_ac8_only_allowed_transitions[pending-pay-PENDING] PASSED [ 93%]
tests/test_workflow.py::test_ac8_only_allowed_transitions[rejected-pay-REJECTED] PASSED [ 94%]
tests/test_workflow.py::test_ac8_only_allowed_transitions[rejected-approve-REJECTED] PASSED [ 95%]
tests/test_workflow.py::test_ac8_only_allowed_transitions[rejected-reject-REJECTED] PASSED [ 95%]
tests/test_workflow.py::test_ac8_only_allowed_transitions[approved-reject-APPROVED] PASSED [ 96%]
tests/test_workflow.py::test_ac8_only_allowed_transitions[paid-approve-PAID] PASSED [ 97%]
tests/test_workflow.py::test_ac8_only_allowed_transitions[paid-reject-PAID] PASSED [ 97%]
tests/test_workflow.py::test_ac18_cent_exact_totals_across_many_requests PASSED [ 98%]
tests/test_workflow.py::test_summary_totals_and_list_filters PASSED      [ 99%]
tests/test_workflow.py::test_lookups PASSED                              [100%]
======================= 143 passed in 61.86s (0:01:01) ========================
exit=0
```
