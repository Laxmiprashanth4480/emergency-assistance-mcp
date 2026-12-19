"""Persistence, reset and database-level guards: NFR-3, SPEC §4."""

import sqlite3

import pytest

from emergency_assistance.__main__ import main as server_main
from emergency_assistance.db import DatabaseNotInitialized, assert_initialized
from emergency_assistance.reset_db import reset_database
from emergency_assistance.service import AssistanceService

from .conftest import CW, PM, balances, new_request, snapshot


def test_data_persists_across_service_instances(db_path):
    rid = new_request(AssistanceService(db_path))
    AssistanceService(db_path).approve_request(PM, rid)
    assert AssistanceService(db_path).get_request(CW, rid).request.status == "APPROVED"


def test_reset_is_repeatable_and_wipes_requests(db_path, svc):
    seeded = snapshot(db_path)
    new_request(svc)
    reset_database(db_path)
    assert snapshot(db_path) == seeded
    reset_database(db_path)
    assert snapshot(db_path) == seeded
    assert balances(svc) == ("0.00", "0.00", "10000.00", "0.00")


def test_composite_foreign_keys_block_cross_tenant_rows(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    with pytest.raises(sqlite3.IntegrityError):
        # Community Bridge request pointing at a Northside participant
        conn.execute(
            """INSERT INTO assistance_requests (id, nonprofit_id, participant_id, fund_id, purpose, amount_cents,
                   status, created_by, created_at, request_fingerprint)
               VALUES ('req_x', 'np_community_bridge', 'par_nr_001', 'fund_cb_general', 'RENT', 100,
                   'PENDING', 'cb_case_worker', 'now', 'f')"""
        )


@pytest.mark.parametrize(("column", "value"), [("amount_cents", 0), ("amount_cents", -1), ("status", "CANCELLED"), ("purpose", "FOOD")])
def test_check_constraints(db_path, column, value):
    row = {"amount_cents": 100, "status": "PENDING", "purpose": "RENT"} | {column: value}
    conn = sqlite3.connect(db_path)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO assistance_requests (id, nonprofit_id, participant_id, fund_id, purpose, amount_cents,
                   status, created_by, created_at, request_fingerprint)
               VALUES ('req_y', 'np_community_bridge', 'par_cb_001', 'fund_cb_general', ?, ?, ?, 'cb_case_worker', 'now', 'f')""",
            (row["purpose"], row["amount_cents"], row["status"]),
        )


def test_startup_refuses_an_uninitialized_database_and_does_not_create_it(tmp_path, monkeypatch):
    missing = tmp_path / "nope.db"
    with pytest.raises(DatabaseNotInitialized):
        assert_initialized(missing)
    monkeypatch.setenv("EA_DB_PATH", str(missing))
    monkeypatch.setenv("EA_STAFF_ID", CW)
    monkeypatch.setattr("emergency_assistance.__main__.configure_logging", lambda config: None)  # keep pytest's handlers
    assert server_main() == 2
    assert not missing.exists()  # normal startup never creates or seeds data
