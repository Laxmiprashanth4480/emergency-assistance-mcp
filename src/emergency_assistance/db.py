"""SQLite persistence: schema, connections and write transactions (SPEC §4, §3.5)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1

ROLES = ("CASE_WORKER", "PROGRAM_MANAGER", "FINANCE")
STATUSES = ("PENDING", "APPROVED", "REJECTED", "PAID")
PURPOSES = ("RENT", "UTILITIES", "TRANSPORTATION", "OTHER")

SCHEMA = f"""
CREATE TABLE nonprofits (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL
);

CREATE TABLE staff (
    id            TEXT PRIMARY KEY,
    nonprofit_id  TEXT NOT NULL REFERENCES nonprofits(id),
    display_name  TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN {ROLES!r})
);

CREATE TABLE participants (
    id            TEXT PRIMARY KEY,
    nonprofit_id  TEXT NOT NULL REFERENCES nonprofits(id),
    display_name  TEXT NOT NULL,
    UNIQUE (id, nonprofit_id)
);

CREATE TABLE funds (
    id                TEXT PRIMARY KEY,
    nonprofit_id      TEXT NOT NULL REFERENCES nonprofits(id),
    name              TEXT NOT NULL,
    currency          TEXT NOT NULL DEFAULT 'USD' CHECK (currency = 'USD'),
    allocation_cents  INTEGER NOT NULL CHECK (allocation_cents > 0),
    UNIQUE (id, nonprofit_id)
);

CREATE TABLE assistance_requests (
    id                   TEXT PRIMARY KEY,
    nonprofit_id         TEXT NOT NULL REFERENCES nonprofits(id),
    participant_id       TEXT NOT NULL,
    fund_id              TEXT NOT NULL,
    purpose              TEXT NOT NULL CHECK (purpose IN {PURPOSES!r}),
    description          TEXT,
    amount_cents         INTEGER NOT NULL CHECK (amount_cents > 0),
    currency             TEXT NOT NULL DEFAULT 'USD' CHECK (currency = 'USD'),
    status               TEXT NOT NULL CHECK (status IN {STATUSES!r}),
    created_by           TEXT NOT NULL REFERENCES staff(id),
    created_at           TEXT NOT NULL,
    decided_by           TEXT REFERENCES staff(id),
    decided_at           TEXT,
    decision_note        TEXT,
    idempotency_key      TEXT,
    request_fingerprint  TEXT NOT NULL,
    -- Composite FKs: a request can only reference its own nonprofit's participant and fund.
    FOREIGN KEY (participant_id, nonprofit_id) REFERENCES participants(id, nonprofit_id),
    FOREIGN KEY (fund_id, nonprofit_id)        REFERENCES funds(id, nonprofit_id),
    UNIQUE (created_by, idempotency_key)
);
CREATE INDEX ix_requests_fund_status ON assistance_requests(fund_id, status);
CREATE INDEX ix_requests_np_created ON assistance_requests(nonprofit_id, created_at);

CREATE TABLE payments (
    id            TEXT PRIMARY KEY,
    request_id    TEXT NOT NULL UNIQUE REFERENCES assistance_requests(id),  -- at most one payment
    nonprofit_id  TEXT NOT NULL REFERENCES nonprofits(id),
    amount_cents  INTEGER NOT NULL CHECK (amount_cents > 0),
    currency      TEXT NOT NULL DEFAULT 'USD' CHECK (currency = 'USD'),
    recorded_by   TEXT NOT NULL REFERENCES staff(id),
    recorded_at   TEXT NOT NULL,
    memo          TEXT
);

CREATE TABLE request_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id      TEXT NOT NULL REFERENCES assistance_requests(id),
    nonprofit_id    TEXT NOT NULL REFERENCES nonprofits(id),
    actor_staff_id  TEXT NOT NULL REFERENCES staff(id),
    from_status     TEXT,
    to_status       TEXT NOT NULL,
    at              TEXT NOT NULL,
    note            TEXT
);

PRAGMA user_version = {SCHEMA_VERSION};
"""


class DatabaseNotInitialized(RuntimeError):
    pass


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a connection configured for safe concurrent use by several processes."""
    conn = sqlite3.connect(str(path), timeout=30, isolation_level=None)  # manual transactions
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")  # wait for the write lock instead of failing
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def assert_initialized(path: str | Path) -> None:
    """Normal startup never creates or seeds data (NFR-3); it only checks."""
    if not Path(path).exists():
        raise DatabaseNotInitialized(f"Database {path} does not exist. Run `python -m emergency_assistance.reset_db`.")
    conn = sqlite3.connect(str(path))
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()
    if version != SCHEMA_VERSION:
        raise DatabaseNotInitialized(
            f"Database {path} has schema version {version}, expected {SCHEMA_VERSION}. "
            "Run `python -m emergency_assistance.reset_db`."
        )


@contextmanager
def write_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE takes the database write lock *before* any read, so every
    read-decide-write sequence inside is serialized against other writers, including
    writers in other processes. Any exception rolls everything back (FR-12)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


@contextmanager
def read_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """A consistent snapshot for multi-query reads."""
    conn.execute("BEGIN")
    try:
        yield conn
    finally:
        conn.execute("COMMIT")
