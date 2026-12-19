"""Competing writers in separate OS processes: NFR-2, FR-11, AC-15.

In production each staff member's MCP client launches its own server process, and all of
them share one SQLite file. These tests reproduce that: N processes are started, wait at a
barrier until all are ready, then race. Protection comes from `BEGIN IMMEDIATE` (writers are
serialized on the database write lock) plus the guarded single-statement approval.
"""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from emergency_assistance.service import AssistanceService

from .conftest import FIN, PM, TRANSPORT, balances, new_request

pytestmark = pytest.mark.concurrency
WORKER = Path(__file__).parent / "helpers" / "race_worker.py"


def race(db_path: Path, jobs: list[tuple[str, str, str]]) -> list[dict]:
    """Run (staff_id, action, request_id) jobs in parallel processes; return their outcomes.

    Barrier: every worker must print READY (fully imported, connection-ready) before any is
    released, so the actions genuinely overlap regardless of process start-up time.
    """
    procs = [
        subprocess.Popen(
            [sys.executable, str(WORKER), str(db_path), staff, action, rid],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        for staff, action, rid in jobs
    ]
    try:
        for p in procs:
            line = p.stdout.readline().strip()
            assert line == "READY", f"worker failed to start: {line!r} {p.stderr.read() if p.poll() is not None else ''}"
        for p in procs:  # release everyone as close together as possible
            p.stdin.write("GO\n")
            p.stdin.flush()
        results = []
        for p in procs:
            out, err = p.communicate(timeout=120)
            assert p.returncode == 0, err
            results.append(json.loads(out))
        return results
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()


@pytest.mark.parametrize("round_", range(5))
def test_ac15_competing_approvals_never_overspend(tmp_path, round_):
    from emergency_assistance.reset_db import reset_database

    db_path = tmp_path / f"race{round_}.db"
    reset_database(db_path)
    svc = AssistanceService(db_path)
    # Transportation fund: $2,500.00. Ten pending $300.00 requests = $3,000.00 demanded.
    # Leave exactly $1,000.00 available by approving + paying $1,500.00 first.
    seed = new_request(svc, "1500.00", fund_id=TRANSPORT)
    svc.approve_request(PM, seed)
    svc.record_payment(FIN, seed)
    rids = [new_request(svc, "300.00", fund_id=TRANSPORT) for _ in range(10)]

    results = race(db_path, [(PM, "approve", rid) for rid in rids])

    outcomes = Counter(r["outcome"] for r in results)
    assert outcomes == {"OK": 3, "INSUFFICIENT_FUNDS": 7}, outcomes
    committed, paid, available, pending = balances(svc, TRANSPORT)
    assert (committed, paid, available, pending) == ("900.00", "1500.00", "100.00", "2100.00")
    approved = {r.id for r in svc.list_requests(PM, status="APPROVED").requests}
    assert approved == {r["request_id"] for r in results if r["outcome"] == "OK"}


def test_same_request_approved_by_many_processes_is_committed_once(db_path):
    svc = AssistanceService(db_path)
    rid = new_request(svc, "700.00", fund_id=TRANSPORT)
    results = race(db_path, [(PM, "approve", rid)] * 6)
    assert Counter(r["outcome"] for r in results) == {"OK": 1, "INVALID_STATE_TRANSITION": 5}
    assert balances(svc, TRANSPORT)[:3] == ("700.00", "0.00", "1800.00")
    assert len(svc.get_request(PM, rid).events) == 2  # created + one approval


def test_concurrent_payment_retries_pay_once(db_path):
    svc = AssistanceService(db_path)
    rid = new_request(svc, "250.00", fund_id=TRANSPORT)
    svc.approve_request(PM, rid)
    results = race(db_path, [(FIN, "pay", rid)] * 6)
    assert Counter(r["outcome"] for r in results) == {"OK": 1, "INVALID_STATE_TRANSITION": 5}
    assert balances(svc, TRANSPORT)[:3] == ("0.00", "250.00", "2250.00")


def test_approve_and_reject_race_has_exactly_one_winner(db_path):
    svc = AssistanceService(db_path)
    rid = new_request(svc, "100.00", fund_id=TRANSPORT)
    results = race(db_path, [(PM, "approve", rid), (PM, "reject", rid)] * 3)
    assert Counter(r["outcome"] for r in results)["OK"] == 1
    final = svc.get_request(PM, rid).request.status
    expected_committed = "100.00" if final == "APPROVED" else "0.00"
    assert balances(svc, TRANSPORT)[0] == expected_committed
