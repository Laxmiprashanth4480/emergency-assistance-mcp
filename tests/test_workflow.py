"""Request lifecycle and funding calculations: FR-5..FR-10, FR-13, AC-1..AC-4, AC-8, AC-18."""

import pytest

from emergency_assistance.errors import ErrorCode

from .conftest import ALEX, CW, FIN, GENERAL, PM, TRANSPORT, balances, expect_error_no_change, new_request


def test_ac1_create_is_pending_and_reserves_nothing(svc):
    result = svc.create_request(CW, ALEX, GENERAL, "RENT", "300.00", description="Dec rent")
    r = result.request
    assert (r.status, r.amount.cents, r.amount.amount, r.created_by) == ("PENDING", 30000, "300.00", CW)
    assert result.idempotent_replay is False
    # committed, paid, available, pending
    assert balances(svc) == ("0.00", "0.00", "10000.00", "300.00")


def test_ac2_ac3_approve_reserves_then_payment_moves_committed_to_paid(svc):
    rid = new_request(svc, "300.00")

    approved = svc.approve_request(PM, rid, note="ok")
    assert approved.request.status == "APPROVED"
    assert approved.request.decided_by == PM
    assert (approved.fund_summary.committed.amount, approved.fund_summary.available.amount) == ("300.00", "9700.00")
    assert balances(svc) == ("300.00", "0.00", "9700.00", "0.00")

    paid = svc.record_payment(FIN, rid, memo="simulated")
    assert paid.request.status == "PAID"
    assert paid.payment.amount.cents == 30000 and paid.payment.recorded_by == FIN and paid.payment.simulated
    assert paid.request.payment_id == paid.payment.id
    # Payment does not reduce available a second time.
    assert balances(svc) == ("0.00", "300.00", "9700.00", "0.00")


def test_ac4_reject_leaves_funding_unchanged(svc):
    rid = new_request(svc, "450.00")
    before = balances(svc)
    rejected = svc.reject_request(PM, rid, reason="Not eligible this quarter")
    assert rejected.request.status == "REJECTED"
    assert rejected.request.decision_note == "Not eligible this quarter"
    assert balances(svc)[:3] == before[:3]  # committed, paid, available unchanged
    assert balances(svc)[3] == "0.00"  # no longer pending


def test_fr13_history_records_every_transition_with_actor(svc):
    rid = new_request(svc)
    svc.approve_request(PM, rid)
    svc.record_payment(FIN, rid)
    detail = svc.get_request(FIN, rid)
    assert [(e.from_status, e.to_status, e.actor_staff_id) for e in detail.events] == [
        (None, "PENDING", CW), ("PENDING", "APPROVED", PM), ("APPROVED", "PAID", FIN),
    ]
    assert detail.payment is not None and detail.payment.request_id == rid


@pytest.mark.parametrize(
    ("setup", "action", "expected_current"),
    [
        ("pending", "pay", "PENDING"),
        ("rejected", "pay", "REJECTED"),
        ("rejected", "approve", "REJECTED"),
        ("rejected", "reject", "REJECTED"),
        ("approved", "reject", "APPROVED"),
        ("paid", "approve", "PAID"),
        ("paid", "reject", "PAID"),
    ],
)
def test_ac8_only_allowed_transitions(svc, db_path, setup, action, expected_current):
    rid = new_request(svc)
    if setup == "rejected":
        svc.reject_request(PM, rid, reason="no")
    if setup in ("approved", "paid"):
        svc.approve_request(PM, rid)
    if setup == "paid":
        svc.record_payment(FIN, rid)
    call = {
        "pay": lambda: svc.record_payment(FIN, rid),
        "approve": lambda: svc.approve_request(PM, rid),
        "reject": lambda: svc.reject_request(PM, rid, reason="again"),
    }[action]
    err = expect_error_no_change(db_path, ErrorCode.INVALID_STATE_TRANSITION, call)
    assert err.details["current_status"] == expected_current


def test_ac18_cent_exact_totals_across_many_requests(svc):
    amounts = ["0.10", "0.20", "0.30", "19.99", "0.01", "1234.56"]
    for a in amounts:
        svc.approve_request(PM, new_request(svc, a, fund_id=TRANSPORT))
    f = svc.get_funding_summary(CW, TRANSPORT).funds[0]
    assert f.committed.cents == 125516 and f.committed.amount == "1255.16"
    assert f.available.amount == "1244.84"  # 2500.00 - 1255.16
    assert f.allocation.cents == f.committed.cents + f.paid.cents + f.available.cents


def test_summary_totals_and_list_filters(svc):
    a = new_request(svc, "100.00")
    b = new_request(svc, "200.00", fund_id=TRANSPORT)
    new_request(svc, "50.00")
    svc.approve_request(PM, a)
    svc.approve_request(PM, b)
    svc.record_payment(FIN, b)

    summary = svc.get_funding_summary(FIN)
    assert {f.fund_id for f in summary.funds} == {GENERAL, TRANSPORT}
    t = summary.totals
    assert (t.allocation.amount, t.committed.amount, t.paid.amount, t.available.amount, t.pending_requested.amount) == (
        "12500.00", "100.00", "200.00", "12200.00", "50.00",
    )

    assert svc.list_requests(CW).total == 3
    assert [r.id for r in svc.list_requests(CW, status="PAID").requests] == [b]
    assert svc.list_requests(CW, fund_id=GENERAL).total == 2
    page = svc.list_requests(CW, limit=2, offset=0)
    assert (len(page.requests), page.total) == (2, 3)
    assert len(svc.list_requests(CW, limit=2, offset=2).requests) == 1


def test_lookups(svc):
    assert [p.id for p in svc.list_participants(CW, search="alex").participants] == [ALEX]
    assert len(svc.list_participants(CW).participants) == 3
    assert svc.list_participants(CW, search="%").participants == []  # LIKE wildcards are escaped
    funds = {f.id: f for f in svc.list_funds(PM).funds}
    assert set(funds) == {GENERAL, TRANSPORT}
    assert funds[GENERAL].available.amount == "10000.00"
    me = svc.whoami(FIN)
    assert (me.role, me.nonprofit_id, me.allowed_actions) == ("FINANCE", "np_community_bridge", ["READ", "RECORD_PAYMENT"])
