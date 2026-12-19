"""Setup/reset command, separate from normal server startup (NFR-3).

    python -m emergency_assistance.reset_db [--db PATH]

Deletes the database file (if any), creates the schema and loads synthetic seed data for two
nonprofits. Running it again always gives the same starting state.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import default_db_path
from .db import SCHEMA, connect

NONPROFITS = [
    ("np_community_bridge", "Community Bridge"),
    ("np_northside_relief", "Northside Relief"),
]

# Fixture staff identities. Select one per server process with EA_STAFF_ID.
STAFF = [
    ("cb_case_worker", "np_community_bridge", "Casey Rivera", "CASE_WORKER"),
    ("cb_program_manager", "np_community_bridge", "Morgan Lee", "PROGRAM_MANAGER"),
    ("cb_finance", "np_community_bridge", "Frankie Diaz", "FINANCE"),
    ("nr_case_worker", "np_northside_relief", "Avery Brooks", "CASE_WORKER"),
    ("nr_program_manager", "np_northside_relief", "Jamie Park", "PROGRAM_MANAGER"),
    ("nr_finance", "np_northside_relief", "Robin Ortiz", "FINANCE"),
]

PARTICIPANTS = [
    ("par_cb_001", "np_community_bridge", "Alex Johnson"),
    ("par_cb_002", "np_community_bridge", "Jordan Smith"),
    ("par_cb_003", "np_community_bridge", "Taylor Nguyen"),
    ("par_nr_001", "np_northside_relief", "Sam Patel"),
    ("par_nr_002", "np_northside_relief", "Riley Chen"),
]

FUNDS = [
    ("fund_cb_general", "np_community_bridge", "Emergency Housing & Utilities Grant", 1_000_000),  # $10,000.00
    ("fund_cb_transport", "np_community_bridge", "Transportation Assistance Fund", 250_000),  # $2,500.00
    ("fund_nr_relief", "np_northside_relief", "Community Relief Fund", 500_000),  # $5,000.00
]


def reset_database(path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        conn.execute("BEGIN")
        conn.executemany("INSERT INTO nonprofits (id, name) VALUES (?, ?)", NONPROFITS)
        conn.executemany("INSERT INTO staff (id, nonprofit_id, display_name, role) VALUES (?, ?, ?, ?)", STAFF)
        conn.executemany("INSERT INTO participants (id, nonprofit_id, display_name) VALUES (?, ?, ?)", PARTICIPANTS)
        conn.executemany(
            "INSERT INTO funds (id, nonprofit_id, name, allocation_cents) VALUES (?, ?, ?, ?)", FUNDS
        )
        conn.execute("COMMIT")
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create (or wipe and recreate) the database with seed data.")
    parser.add_argument("--db", default=None, help="Database path (default: $EA_DB_PATH or ./data/assistance.db)")
    args = parser.parse_args(argv)
    path = Path(args.db) if args.db else default_db_path()
    reset_database(path)
    print(
        f"Database reset at {path.resolve()}: {len(NONPROFITS)} nonprofits, {len(STAFF)} staff, "
        f"{len(PARTICIPANTS)} participants, {len(FUNDS)} funds, 0 requests.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
