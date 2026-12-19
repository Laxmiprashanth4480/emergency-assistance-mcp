"""Input validation and idempotent creation: SPEC §3.3, §3.4, AC-13, AC-14, AC-16."""

import pytest

from emergency_assistance.errors import ErrorCode

from .conftest import ALEX, CW, GENERAL, PM, expect_error_no_change, new_request


@pytest.mark.parametrize("amount", ["0", "0.00", "-5", "1.005", "abc", "1000000.01", "", 300, 300.5, None])
def test_ac13_invalid_amount_creates_nothing(svc, db_path, amount):
    err = expect_error_no_change(
        db_path, ErrorCode.VALIDATION_ERROR, lambda: svc.create_request(CW, ALEX, GENERAL, "RENT", amount)
    )
    assert err.details["field"] == "amount"


@pytest.mark.parametrize(
    ("kwargs", "field"),
    [
        ({"purpose": "FOOD"}, "purpose"),
        ({"purpose": "rent"}, "purpose"),
        ({"purpose": "OTHER"}, "description"),  # AC-14: OTHER needs a description
        ({"purpose": "OTHER", "description": "   "}, "description"),
        ({"description": "x" * 501}, "description"),
        ({"participant_id": ""}, "participant_id"),
        ({"fund_id": "  "}, "fund_id"),
        ({"idempotency_key": "has space"}, "idempotency_key"),
        ({"idempotency_key": "k" * 101}, "idempotency_key"),
    ],
)
def test_ac14_field_validation(svc, db_path, kwargs, field):
    args = {"participant_id": ALEX, "fund_id": GENERAL, "purpose": "RENT", "amount": "10.00"} | kwargs
    err = expect_error_no_change(db_path, ErrorCode.VALIDATION_ERROR, lambda: svc.create_request(CW, **args))
    assert err.details["field"] == field


@pytest.mark.parametrize("reason", ["", "   ", None, "r" * 501])
def test_ac14_reject_requires_a_reason(svc, db_path, reason):
    rid = new_request(svc)
    expect_error_no_change(db_path, ErrorCode.VALIDATION_ERROR, lambda: svc.reject_request(PM, rid, reason=reason))


def test_unknown_ids_are_not_found(svc, db_path):
    expect_error_no_change(db_path, ErrorCode.NOT_FOUND, lambda: svc.create_request(CW, "par_nope", GENERAL, "RENT", "1.00"))
    expect_error_no_change(db_path, ErrorCode.NOT_FOUND, lambda: svc.create_request(CW, ALEX, "fund_nope", "RENT", "1.00"))
    expect_error_no_change(db_path, ErrorCode.NOT_FOUND, lambda: svc.approve_request(PM, "req_nope"))


@pytest.mark.parametrize(("kwargs", "field"), [({"limit": 0}, "limit"), ({"limit": 101}, "limit"), ({"offset": -1}, "offset"), ({"status": "DONE"}, "status")])
def test_list_parameter_validation(svc, kwargs, field):
    from .conftest import expect_error

    err = expect_error(ErrorCode.VALIDATION_ERROR, lambda: svc.list_requests(CW, **kwargs))
    assert err.details["field"] == field


def test_ac16_idempotent_create_replays_without_duplicating(svc, db_path):
    args = dict(participant_id=ALEX, fund_id=GENERAL, purpose="RENT", amount="300.00", idempotency_key="cw-2026-12-19-001")
    first = svc.create_request(CW, **args)
    retry = svc.create_request(CW, **args)
    assert retry.idempotent_replay is True and retry.request.id == first.request.id
    assert svc.list_requests(CW).total == 1

    # Same key, different payload -> conflict, nothing written.
    err = expect_error_no_change(
        db_path, ErrorCode.IDEMPOTENCY_CONFLICT, lambda: svc.create_request(CW, **(args | {"amount": "301.00"}))
    )
    assert err.details["request_id"] == first.request.id

    # Equivalent amount spelling is the same payload (compared in cents).
    assert svc.create_request(CW, **(args | {"amount": "300"})).idempotent_replay is True


def test_ac16_replay_still_returns_current_state(svc):
    args = dict(participant_id=ALEX, fund_id=GENERAL, purpose="RENT", amount="5.00", idempotency_key="k1")
    rid = svc.create_request(CW, **args).request.id
    svc.approve_request(PM, rid)
    replay = svc.create_request(CW, **args)
    assert (replay.request.id, replay.request.status, replay.idempotent_replay) == (rid, "APPROVED", True)


def test_without_key_each_call_is_a_new_request(svc):
    new_request(svc)
    new_request(svc)
    assert svc.list_requests(CW).total == 2
