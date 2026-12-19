from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from emergency_assistance.errors import DomainError, ErrorCode
from emergency_assistance.reset_db import reset_database
from emergency_assistance.service import AssistanceService

# Fixture identities (see reset_db.STAFF)
CW, PM, FIN = "cb_case_worker", "cb_program_manager", "cb_finance"
NR_CW, NR_PM, NR_FIN = "nr_case_worker", "nr_program_manager", "nr_finance"
GENERAL = "fund_cb_general"  # $10,000.00
TRANSPORT = "fund_cb_transport"  # $2,500.00
NR_FUND = "fund_nr_relief"
ALEX = "par_cb_001"
NR_SAM = "par_nr_001"

BUSINESS_TABLES = ("assistance_requests", "payments", "request_events", "funds", "participants", "staff", "nonprofits")


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "test.db"
    reset_database(path)
    return path


@pytest.fixture
def svc(db_path: Path) -> AssistanceService:
    return AssistanceService(db_path)


def snapshot(db_path: Path) -> dict[str, list[tuple]]:
    """Every row of every business table: used to prove a failed call changed nothing (FR-12)."""
    conn = sqlite3.connect(db_path)
    try:
        return {t: sorted(conn.execute(f"SELECT * FROM {t}").fetchall(), key=repr) for t in BUSINESS_TABLES}
    finally:
        conn.close()


def expect_error(code: ErrorCode, fn: Callable[[], object]) -> DomainError:
    with pytest.raises(DomainError) as info:
        fn()
    assert info.value.code == code, f"expected {code}, got {info.value.code}: {info.value.message}"
    return info.value


def expect_error_no_change(db_path: Path, code: ErrorCode, fn: Callable[[], object]) -> DomainError:
    before = snapshot(db_path)
    err = expect_error(code, fn)
    assert snapshot(db_path) == before, "a failed call changed business state"
    return err


def balances(svc: AssistanceService, fund_id: str = GENERAL, identity: str = CW) -> tuple[str, str, str, str]:
    f = svc.get_funding_summary(identity, fund_id).funds[0]
    return f.committed.amount, f.paid.amount, f.available.amount, f.pending_requested.amount


def new_request(svc: AssistanceService, amount: str = "300.00", fund_id: str = GENERAL, **kw) -> str:
    kw.setdefault("participant_id", ALEX)
    kw.setdefault("purpose", "RENT")
    return svc.create_request(CW, fund_id=fund_id, amount=amount, **kw).request.id
