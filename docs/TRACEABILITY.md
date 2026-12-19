# Requirement → implementation → test mapping

Requirement and acceptance-criteria IDs come from [SPEC.md](SPEC.md). Paths are relative to the
repository root. Every listed test passes in the recorded run ([TEST_RESULTS.md](TEST_RESULTS.md)).

| Req | Implementation | Tests |
|---|---|---|
| **FR-1** Identity | [config.py `Config.from_env`](../src/emergency_assistance/config.py#L29) reads `EA_STAFF_ID`; [auth.py `resolve_caller`](../src/emergency_assistance/auth.py#L49), called on every operation by [service.py `_authorize`](../src/emergency_assistance/service.py#L125) | `test_permissions::test_ac12_missing_or_unknown_identity_is_rejected_everywhere`, `::test_identity_is_resolved_per_call_so_removal_revokes_access`, `test_mcp_e2e::test_ac12_missing_or_unknown_identity_over_mcp` |
| **FR-2** Tenant isolation | Every query filters on `nonprofit_id = caller.nonprofit_id`, e.g. [`_load_request`](../src/emergency_assistance/service.py#L409); composite FKs in [db.py](../src/emergency_assistance/db.py#L63); [`not_found`](../src/emergency_assistance/errors.py#L40) gives the same error for a foreign record as for a missing one | `test_permissions::test_ac10_*` (2 tests), `::test_ac11_*`, `test_storage::test_composite_foreign_keys_block_cross_tenant_rows` |
| **FR-3** Roles | [auth.py `ROLE_PERMISSIONS`](../src/emergency_assistance/auth.py#L30), [`require`](../src/emergency_assistance/auth.py#L66) | `test_permissions::test_ac9_role_matrix_forbidden_actions_change_nothing` (all 8 forbidden pairs), `::test_role_matrix_is_complete`, `::test_all_roles_can_read` |
| **FR-4** Lookup | [`list_participants`](../src/emergency_assistance/service.py#L143), [`list_funds`](../src/emergency_assistance/service.py#L158) | `test_workflow::test_lookups` |
| **FR-5** Submit | [`create_request`](../src/emergency_assistance/service.py#L241) | `test_workflow::test_ac1_create_is_pending_and_reserves_nothing`, `test_funding_guards::test_pending_requests_do_not_block_approval_of_others` |
| **FR-6** Approve (atomic) | [`approve_request`](../src/emergency_assistance/service.py#L310) + [`_GUARDED_APPROVE_SQL`](../src/emergency_assistance/service.py#L35) inside [`write_transaction`](../src/emergency_assistance/db.py#L128) | `test_workflow::test_ac2_ac3_*`, `test_funding_guards::test_ac5_*`, `::test_exact_boundary_*`, `::test_paid_amounts_still_count_against_available` |
| **FR-7** Reject | [`reject_request`](../src/emergency_assistance/service.py#L336) | `test_workflow::test_ac4_reject_leaves_funding_unchanged`, `test_funding_guards::test_rejecting_does_not_touch_other_funds`, `test_validation::test_ac14_reject_requires_a_reason` |
| **FR-8** Pay once | [`record_payment`](../src/emergency_assistance/service.py#L354); `payments.request_id UNIQUE` ([db.py](../src/emergency_assistance/db.py#L72)) | `test_workflow::test_ac2_ac3_*`, `test_funding_guards::test_ac7_*`, `::test_database_also_refuses_a_second_payment_row` |
| **FR-9** Retrieve | [`get_request`](../src/emergency_assistance/service.py#L191), [`list_requests`](../src/emergency_assistance/service.py#L205) | `test_workflow::test_summary_totals_and_list_filters`, `test_validation::test_list_parameter_validation` |
| **FR-10** Summary | [`get_funding_summary`](../src/emergency_assistance/service.py#L166), [`_fund_summaries`](../src/emergency_assistance/service.py#L438) | `test_workflow::test_summary_totals_and_list_filters`, `::test_ac18_*` |
| **FR-11** Retry safety | State guard [`_require_status`](../src/emergency_assistance/service.py#L390); idempotency key + fingerprint in `create_request` | `test_funding_guards::test_ac6_*`, `::test_ac7_*`, `test_validation::test_ac16_*` (2 tests), `test_concurrency::test_same_request_approved_*`, `::test_concurrent_payment_retries_pay_once` |
| **FR-12** No partial effects | `write_transaction` rolls back on any exception; validation runs before writes | Every negative test uses `expect_error_no_change`, which compares a full snapshot of all business tables before and after the call ([conftest.py](../tests/conftest.py)) |
| **FR-13** Audit | [`_record_event`](../src/emergency_assistance/service.py#L402) inside the same transaction | `test_workflow::test_fr13_history_records_every_transition_with_actor`, `test_concurrency::test_same_request_approved_*` (exactly 2 events) |
| **NFR-1** Exact money | [money.py](../src/emergency_assistance/money.py) (integer cents, `Decimal`, ASCII-only pattern); `Money` model | `test_money::*`, `test_workflow::test_ac18_*`, `test_validation::test_ac13_*`, `test_mcp_e2e::test_ac13_*` |
| **NFR-2** Concurrency | `BEGIN IMMEDIATE` + WAL + `busy_timeout` ([db.py](../src/emergency_assistance/db.py#L100)); guarded UPDATE | `test_concurrency::*` (separate OS processes started behind a READY/GO barrier); mutation M1 in [scripts/mutation_check.py](../scripts/mutation_check.py) |
| **NFR-3** Persistence and reset | [reset_db.py](../src/emergency_assistance/reset_db.py); startup only checks the DB ([`assert_initialized`](../src/emergency_assistance/db.py#L111)) | `test_storage::*` |
| **NFR-4** stdio and logs | [`configure_logging`](../src/emergency_assistance/config.py#L39) (stderr or file); `MCPServer(log_level=None)` | `test_mcp_e2e::test_stdout_carries_only_protocol_and_logs_go_to_stderr` |
| **NFR-5** Reproducible | [requirements.lock](../requirements.lock), [pyproject.toml](../pyproject.toml), [README](../README.md) commands | Fresh-clone install, test and demo run (see TEST_RESULTS.md) |
| **NFR-6** No privilege from content | Tools take no identity arguments ([server.py](../src/emergency_assistance/server.py#L59)); text is stored verbatim | `test_permissions::test_ac17_*`, `test_mcp_e2e::test_ac17_extra_identity_arguments_are_ignored`, `::test_tools_are_discoverable_*` (no identity fields in any schema) |
| **NFR-7** Contract | [server.py](../src/emergency_assistance/server.py) `Annotated[CallToolResult, Model]`; [`_error`](../src/emergency_assistance/server.py#L51); [tool-schemas.json](tool-schemas.json) | `test_mcp_e2e::test_tools_are_discoverable_with_input_and_output_schemas`, `::test_business_errors_are_structured_over_mcp` |

## Acceptance criteria → tests

| AC | Test(s) |
|---|---|
| AC-1 | `test_workflow::test_ac1_create_is_pending_and_reserves_nothing` |
| AC-2, AC-3 | `test_workflow::test_ac2_ac3_approve_reserves_then_payment_moves_committed_to_paid` |
| AC-4 | `test_workflow::test_ac4_reject_leaves_funding_unchanged` |
| AC-5 | `test_funding_guards::test_ac5_insufficient_funds_leaves_everything_unchanged`, `::test_exact_boundary_*` |
| AC-6 | `test_funding_guards::test_ac6_repeated_approval_has_no_second_effect` |
| AC-7 | `test_funding_guards::test_ac7_payment_retry_has_no_second_effect` |
| AC-8 | `test_workflow::test_ac8_only_allowed_transitions` (7 cases) |
| AC-9 | `test_permissions::test_ac9_role_matrix_forbidden_actions_change_nothing` (8 cases) |
| AC-10, AC-11 | `test_permissions::test_ac10_*`, `::test_ac11_*` |
| AC-12 | `test_permissions::test_ac12_*` (6 identities × 10 operations), `test_mcp_e2e::test_ac12_*` |
| AC-13 | `test_money::test_parse_rejects_invalid_amounts`, `test_validation::test_ac13_*`, `test_mcp_e2e::test_ac13_*` |
| AC-14 | `test_validation::test_ac14_field_validation`, `::test_ac14_reject_requires_a_reason` |
| AC-15 | `test_concurrency::test_ac15_competing_approvals_never_overspend` (5 rounds) and 3 more race tests |
| AC-16 | `test_validation::test_ac16_*` |
| AC-17 | `test_permissions::test_ac17_*`, `test_mcp_e2e::test_ac17_*` |
| AC-18 | `test_money::test_round_trip_has_no_float_drift`, `test_workflow::test_ac18_*` |
| AC-19 | `test_mcp_e2e::test_ac19_full_workflow_across_three_identities`, and [scripts/demo_client.py](../scripts/demo_client.py) |
