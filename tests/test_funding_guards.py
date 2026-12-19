"""Overspending and duplicate-effect protection: FR-6, FR-8, FR-11, FR-12, AC-5..AC-7."""

import sqlite3

import pytest

from emergency_assistance.errors import ErrorCode

from .conftest import CW, FIN, GENERAL, PM, TRANSPORT, balances, expect_error_no_change, new_request


def test_ac5_insufficient_funds_leaves_everything_unchanged(svc, db_path):
    rid = new_request(svc, "2500.01", fund_id=TRANSPORT)  # allocation is 2500.00
    err = expect_error_no_change(db_path, ErrorCode.INSUFFICIENT_FUNDS, lambda: svc.approve_request(PM, rid))
    assert err.details == {"fund_id": TRANSPORT, "available": "2500.00", "requested": "2500.01"}
    assert svc.get_request(CW, rid).request.status == "PENDING"


def test_exact_boundary_can_be_fully_committed_then_one_cent_more_fails(svc, db_path):
    first = new_request(svc, "2499.99", fund_id=TRANSPORT)
    last_cent = new_request(svc, "0.01", fund_id=TRANSPORT)
    one_more = new_request(svc, "0.01", fund_id=TRANSPORT)
    svc.approve_request(PM, first)
    svc.approve_request(PM, last_cent)  # available == amount: allowed
    assert balances(svc, TRANSPORT)[2] == "0.00"
    expect_error_no_change(db_path, ErrorCode.INSUFFICIENT_FUNDS, lambda: svc.approve_request(PM, one_more))


def test_paid_amounts_still_count_against_available(svc, db_path):
    a = new_request(svc, "2000.00", fund_id=TRANSPORT)
    svc.approve_request(PM, a)
    svc.record_payment(FIN, a)  # committed -> paid; still consumed
    b = new_request(svc, "600.00", fund_id=TRANSPORT)
    expect_error_no_change(db_path, ErrorCode.INSUFFICIENT_FUNDS, lambda: svc.approve_request(PM, b))


def test_ac6_repeated_approval_has_no_second_effect(svc, db_path):
    rid = new_request(svc, "300.00")
    svc.approve_request(PM, rid)
    for _ in range(3):  # retries
        err = expect_error_no_change(db_path, ErrorCode.INVALID_STATE_TRANSITION, lambda: svc.approve_request(PM, rid))
        assert err.details["current_status"] == "APPROVED"
    assert balances(svc) == ("300.00", "0.00", "9700.00", "0.00")


def test_ac7_payment_retry_has_no_second_effect(svc, db_path):
    rid = new_request(svc, "300.00")
    svc.approve_request(PM, rid)
    first = svc.record_payment(FIN, rid)
    for _ in range(3):
        err = expect_error_no_change(db_path, ErrorCode.INVALID_STATE_TRANSITION, lambda: svc.record_payment(FIN, rid))
        assert err.details["current_status"] == "PAID"
        assert err.details["payment_id"] == first.payment.id  # lets the client reconcile
    assert balances(svc) == ("0.00", "300.00", "9700.00", "0.00")
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM payments WHERE request_id = ?", (rid,)).fetchone()[0] == 1


def test_database_also_refuses_a_second_payment_row(svc, db_path):
    """Defence in depth: even code that bypassed the state check cannot add a 2nd payment."""
    rid = new_request(svc)
    svc.approve_request(PM, rid)
    svc.record_payment(FIN, rid)
    conn = sqlite3.connect(db_path)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO payments (id, request_id, nonprofit_id, amount_cents, recorded_by, recorded_at) "
            "VALUES ('pay_dup', ?, 'np_community_bridge', 30000, 'cb_finance', 'now')",
            (rid,),
        )


def test_pending_requests_do_not_block_approval_of_others(svc):
    # Submissions reserve nothing: pending total may exceed the allocation.
    big = [new_request(svc, "2000.00", fund_id=TRANSPORT) for _ in range(3)]
    assert balances(svc, TRANSPORT) == ("0.00", "0.00", "2500.00", "6000.00")
    svc.approve_request(PM, big[0])
    assert balances(svc, TRANSPORT)[2] == "500.00"


def test_rejecting_does_not_touch_other_funds(svc):
    rid = new_request(svc, "10.00", fund_id=GENERAL)
    before = svc.get_funding_summary(CW).model_dump()
    svc.reject_request(PM, rid, reason="duplicate submission")
    after = svc.get_funding_summary(CW).model_dump()
    for b, a in zip(before["funds"], after["funds"], strict=True):
        assert (b["committed"], b["paid"], b["available"]) == (a["committed"], a["paid"], a["available"])
