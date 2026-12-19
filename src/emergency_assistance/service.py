"""Business behaviour (SPEC §3). Transport-independent: the MCP layer and the tests both call it.

Every public method takes the configured caller identity as its first argument and resolves
it against the database first, so nothing can run unauthenticated (FR-1). The check order is
identity -> role -> input validation -> tenant-scoped lookup -> state -> funds (SPEC §3.3).
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from . import models as m
from .auth import ROLE_PERMISSIONS, Action, Caller, require, resolve_caller
from .db import PURPOSES, STATUSES, connect, read_transaction, write_transaction
from .errors import DomainError, ErrorCode, not_found, validation
from .money import parse_amount

MAX_TEXT = 500
MAX_LIMIT = 100
DEFAULT_LIMIT = 50
IDEMPOTENCY_KEY_PATTERN = r"^[A-Za-z0-9_.:\-]{1,100}$"
_IDEMPOTENCY_KEY_RE = re.compile(IDEMPOTENCY_KEY_PATTERN)

# Approval as ONE guarded statement (SPEC §3.5): it only changes the row if the request is
# still PENDING *and* the fund's available balance, computed in the same statement under the
# write lock, covers the amount.
_GUARDED_APPROVE_SQL = """
UPDATE assistance_requests
   SET status = 'APPROVED', decided_by = ?, decided_at = ?, decision_note = ?
 WHERE id = ? AND nonprofit_id = ? AND status = 'PENDING'
   AND amount_cents <= (
        SELECT f.allocation_cents - COALESCE((
                   SELECT SUM(r.amount_cents) FROM assistance_requests r
                    WHERE r.fund_id = f.id AND r.status IN ('APPROVED', 'PAID')), 0)
          FROM funds f
         WHERE f.id = assistance_requests.fund_id AND f.nonprofit_id = assistance_requests.nonprofit_id)
"""

_REQUEST_VIEW_SQL = """
SELECT r.*, p.display_name AS participant_name, f.name AS fund_name,
       pay.id AS payment_id, pay.recorded_at AS paid_at
  FROM assistance_requests r
  JOIN participants p ON p.id = r.participant_id
  JOIN funds f        ON f.id = r.fund_id
  LEFT JOIN payments pay ON pay.request_id = r.id
"""

_FUND_SUMMARY_SQL = """
SELECT f.id, f.name, f.allocation_cents,
       COALESCE(SUM(CASE WHEN r.status = 'APPROVED' THEN r.amount_cents END), 0) AS committed_cents,
       COALESCE(SUM(CASE WHEN r.status = 'PAID'     THEN r.amount_cents END), 0) AS paid_cents,
       COALESCE(SUM(CASE WHEN r.status = 'PENDING'  THEN r.amount_cents END), 0) AS pending_cents
  FROM funds f
  LEFT JOIN assistance_requests r ON r.fund_id = f.id
 WHERE f.nonprofit_id = ? {extra}
 GROUP BY f.id
 ORDER BY f.name
"""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def _optional_text(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise validation(f"{field} must be a string.", field)
    value = value.strip()
    if not value:
        return None
    if len(value) > MAX_TEXT:
        raise validation(f"{field} must be at most {MAX_TEXT} characters.", field)
    return value


def _required_text(value: str | None, field: str) -> str:
    text = _optional_text(value, field)
    if text is None:
        raise validation(f"{field} is required.", field)
    return text


def _required_id(value: str | None, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 100:
        raise validation(f"{field} is required.", field)
    return value.strip()


class AssistanceService:
    def __init__(
        self,
        db_path: str | Path,
        clock: Callable[[], str] = _utc_now,
        id_factory: Callable[[str], str] = _new_id,
    ):
        self.db_path = Path(db_path)
        self._clock = clock
        self._new_id = id_factory

    # ------------------------------------------------------------------ plumbing
    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        # One short-lived connection per operation: no cross-thread sharing, no stale state.
        conn = connect(self.db_path)
        try:
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _authorize(conn: sqlite3.Connection, identity: str | None, action: Action) -> Caller:
        caller = resolve_caller(conn, identity)
        require(caller, action)
        return caller

    # ------------------------------------------------------------------ reads
    def whoami(self, identity: str | None) -> m.WhoAmI:
        with self._connection() as conn:
            c = self._authorize(conn, identity, Action.READ)
        return m.WhoAmI(
            staff_id=c.staff_id,
            display_name=c.display_name,
            role=c.role.value,
            nonprofit_id=c.nonprofit_id,
            nonprofit_name=c.nonprofit_name,
            allowed_actions=sorted(a.value for a in ROLE_PERMISSIONS[c.role]),
        )

    def list_participants(self, identity: str | None, search: str | None = None, limit: int = DEFAULT_LIMIT) -> m.ParticipantList:
        with self._connection() as conn:
            c = self._authorize(conn, identity, Action.READ)
            limit = self._limit(limit)
            search = _optional_text(search, "search")
            sql = "SELECT id, display_name FROM participants WHERE nonprofit_id = ?"
            params: list[object] = [c.nonprofit_id]
            if search:
                sql += " AND (display_name LIKE ? ESCAPE '\\' OR id = ?)"
                escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                params += [f"%{escaped}%", search]
            sql += " ORDER BY display_name LIMIT ?"
            rows = conn.execute(sql, [*params, limit]).fetchall()
        return m.ParticipantList(participants=[m.Participant(id=r["id"], display_name=r["display_name"]) for r in rows])

    def list_funds(self, identity: str | None) -> m.FundList:
        with self._connection() as conn:
            c = self._authorize(conn, identity, Action.READ)
            summaries = self._fund_summaries(conn, c.nonprofit_id)
        return m.FundList(
            funds=[m.FundBrief(id=s.fund_id, name=s.fund_name, allocation=s.allocation, available=s.available) for s in summaries]
        )

    def get_funding_summary(self, identity: str | None, fund_id: str | None = None) -> m.FundingSummary:
        with self._connection() as conn:
            c = self._authorize(conn, identity, Action.READ)
            if fund_id is not None:
                fund_id = _required_id(fund_id, "fund_id")
            with read_transaction(conn):
                funds = self._fund_summaries(conn, c.nonprofit_id, fund_id)
            if fund_id is not None and not funds:
                raise not_found("Fund", fund_id)

        def total(attr: str) -> m.Money:
            return m.Money.of(sum(getattr(f, attr).cents for f in funds))

        return m.FundingSummary(
            nonprofit_id=c.nonprofit_id,
            funds=funds,
            totals=m.FundingTotals(
                allocation=total("allocation"),
                committed=total("committed"),
                paid=total("paid"),
                available=total("available"),
                pending_requested=total("pending_requested"),
            ),
        )

    def get_request(self, identity: str | None, request_id: str) -> m.RequestDetail:
        with self._connection() as conn:
            c = self._authorize(conn, identity, Action.READ)
            request_id = _required_id(request_id, "request_id")
            with read_transaction(conn):
                request = self._load_request(conn, c, request_id)
                events = conn.execute(
                    """SELECT from_status, to_status, actor_staff_id, at, note FROM request_events
                        WHERE request_id = ? AND nonprofit_id = ? ORDER BY id""",
                    (request_id, c.nonprofit_id),
                ).fetchall()
                payment = self._load_payment(conn, c, request_id)
        return m.RequestDetail(request=request, events=[m.RequestEvent(**dict(e)) for e in events], payment=payment)

    def list_requests(
        self,
        identity: str | None,
        status: str | None = None,
        fund_id: str | None = None,
        participant_id: str | None = None,
        limit: int = DEFAULT_LIMIT,
        offset: int = 0,
    ) -> m.RequestList:
        with self._connection() as conn:
            c = self._authorize(conn, identity, Action.READ)
            limit = self._limit(limit)
            if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
                raise validation("offset must be an integer >= 0.", "offset")
            where, params = ["r.nonprofit_id = ?"], [c.nonprofit_id]
            if status is not None:
                if status not in STATUSES:
                    raise validation(f"status must be one of {', '.join(STATUSES)}.", "status")
                where.append("r.status = ?")
                params.append(status)
            if fund_id is not None:
                where.append("r.fund_id = ?")
                params.append(fund_id)
            if participant_id is not None:
                where.append("r.participant_id = ?")
                params.append(participant_id)
            clause = " AND ".join(where)
            with read_transaction(conn):
                total = conn.execute(f"SELECT COUNT(*) FROM assistance_requests r WHERE {clause}", params).fetchone()[0]
                rows = conn.execute(
                    f"{_REQUEST_VIEW_SQL} WHERE {clause} ORDER BY r.created_at DESC, r.id LIMIT ? OFFSET ?",
                    [*params, limit, offset],
                ).fetchall()
        return m.RequestList(requests=[self._to_request(r) for r in rows], total=total, limit=limit, offset=offset)

    # ------------------------------------------------------------------ writes
    def create_request(
        self,
        identity: str | None,
        participant_id: str,
        fund_id: str,
        purpose: str,
        amount: str,
        description: str | None = None,
        idempotency_key: str | None = None,
    ) -> m.CreateRequestResult:
        with self._connection() as conn:
            c = self._authorize(conn, identity, Action.CREATE_REQUEST)

            # --- validate everything before touching state
            participant_id = _required_id(participant_id, "participant_id")
            fund_id = _required_id(fund_id, "fund_id")
            if purpose not in PURPOSES:
                raise validation(f"purpose must be one of {', '.join(PURPOSES)}.", "purpose")
            amount_cents = parse_amount(amount)
            description = _optional_text(description, "description")
            if purpose == "OTHER" and description is None:
                raise validation("description is required when purpose is OTHER.", "description")
            if idempotency_key is not None and (
                not isinstance(idempotency_key, str) or not _IDEMPOTENCY_KEY_RE.fullmatch(idempotency_key)
            ):
                raise validation("idempotency_key must be 1-100 characters of [A-Za-z0-9_.:-].", "idempotency_key")
            fingerprint = hashlib.sha256(
                json.dumps(
                    [participant_id, fund_id, purpose, description, amount_cents], separators=(",", ":")
                ).encode()
            ).hexdigest()

            with write_transaction(conn):
                if idempotency_key is not None:
                    prior = conn.execute(
                        "SELECT id, request_fingerprint FROM assistance_requests WHERE created_by = ? AND idempotency_key = ?",
                        (c.staff_id, idempotency_key),
                    ).fetchone()
                    if prior is not None:
                        if prior["request_fingerprint"] != fingerprint:
                            raise DomainError(
                                ErrorCode.IDEMPOTENCY_CONFLICT,
                                "This idempotency_key was already used for a different request.",
                                {"idempotency_key": idempotency_key, "request_id": prior["id"]},
                            )
                        return m.CreateRequestResult(request=self._load_request(conn, c, prior["id"]), idempotent_replay=True)

                if not conn.execute(
                    "SELECT 1 FROM participants WHERE id = ? AND nonprofit_id = ?", (participant_id, c.nonprofit_id)
                ).fetchone():
                    raise not_found("Participant", participant_id)
                if not conn.execute(
                    "SELECT 1 FROM funds WHERE id = ? AND nonprofit_id = ?", (fund_id, c.nonprofit_id)
                ).fetchone():
                    raise not_found("Fund", fund_id)

                request_id, now = self._new_id("req"), self._clock()
                conn.execute(
                    """INSERT INTO assistance_requests
                         (id, nonprofit_id, participant_id, fund_id, purpose, description, amount_cents,
                          status, created_by, created_at, idempotency_key, request_fingerprint)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?, ?, ?)""",
                    (request_id, c.nonprofit_id, participant_id, fund_id, purpose, description, amount_cents,
                     c.staff_id, now, idempotency_key, fingerprint),
                )
                self._record_event(conn, c, request_id, None, "PENDING", now, None)
                request = self._load_request(conn, c, request_id)
        return m.CreateRequestResult(request=request, idempotent_replay=False)

    def approve_request(self, identity: str | None, request_id: str, note: str | None = None) -> m.ApproveResult:
        with self._connection() as conn:
            c = self._authorize(conn, identity, Action.DECIDE_REQUEST)
            request_id = _required_id(request_id, "request_id")
            note = _optional_text(note, "note")
            with write_transaction(conn):
                now = self._clock()
                changed = conn.execute(
                    _GUARDED_APPROVE_SQL, (c.staff_id, now, note, request_id, c.nonprofit_id)
                ).rowcount
                if changed != 1:
                    # Explain the refusal; raising rolls back (nothing changed anyway).
                    current = self._load_request(conn, c, request_id)  # NOT_FOUND if absent / other tenant
                    self._require_status(current, "PENDING", "approve")
                    fund = self._fund_summaries(conn, c.nonprofit_id, current.fund_id)[0]
                    raise DomainError(
                        ErrorCode.INSUFFICIENT_FUNDS,
                        f"Fund '{fund.fund_name}' has {fund.available.amount} available; "
                        f"the request needs {current.amount.amount}.",
                        {"fund_id": fund.fund_id, "available": fund.available.amount, "requested": current.amount.amount},
                    )
                self._record_event(conn, c, request_id, "PENDING", "APPROVED", now, note)
                request = self._load_request(conn, c, request_id)
                fund = self._fund_summaries(conn, c.nonprofit_id, request.fund_id)[0]
        return m.ApproveResult(request=request, fund_summary=fund)

    def reject_request(self, identity: str | None, request_id: str, reason: str) -> m.RejectResult:
        with self._connection() as conn:
            c = self._authorize(conn, identity, Action.DECIDE_REQUEST)
            request_id = _required_id(request_id, "request_id")
            reason = _required_text(reason, "reason")
            with write_transaction(conn):
                current = self._load_request(conn, c, request_id)
                self._require_status(current, "PENDING", "reject")
                now = self._clock()
                conn.execute(
                    """UPDATE assistance_requests SET status = 'REJECTED', decided_by = ?, decided_at = ?, decision_note = ?
                        WHERE id = ? AND nonprofit_id = ? AND status = 'PENDING'""",
                    (c.staff_id, now, reason, request_id, c.nonprofit_id),
                )
                self._record_event(conn, c, request_id, "PENDING", "REJECTED", now, reason)
                request = self._load_request(conn, c, request_id)
        return m.RejectResult(request=request)

    def record_payment(self, identity: str | None, request_id: str, memo: str | None = None) -> m.PaymentResult:
        with self._connection() as conn:
            c = self._authorize(conn, identity, Action.RECORD_PAYMENT)
            request_id = _required_id(request_id, "request_id")
            memo = _optional_text(memo, "memo")
            with write_transaction(conn):
                current = self._load_request(conn, c, request_id)
                self._require_status(current, "APPROVED", "pay")
                now, payment_id = self._clock(), self._new_id("pay")
                changed = conn.execute(
                    "UPDATE assistance_requests SET status = 'PAID' WHERE id = ? AND nonprofit_id = ? AND status = 'APPROVED'",
                    (request_id, c.nonprofit_id),
                ).rowcount
                if changed != 1:  # unreachable under the write lock; defence in depth
                    raise DomainError(ErrorCode.INTERNAL_ERROR, "Request changed concurrently; retry.")
                # Full approved amount only (no partial payments). UNIQUE(request_id) is a second guard.
                conn.execute(
                    """INSERT INTO payments (id, request_id, nonprofit_id, amount_cents, recorded_by, recorded_at, memo)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (payment_id, request_id, c.nonprofit_id, current.amount.cents, c.staff_id, now, memo),
                )
                self._record_event(conn, c, request_id, "APPROVED", "PAID", now, memo)
                request = self._load_request(conn, c, request_id)
                payment = self._load_payment(conn, c, request_id)
                fund = self._fund_summaries(conn, c.nonprofit_id, request.fund_id)[0]
        assert payment is not None
        return m.PaymentResult(request=request, payment=payment, fund_summary=fund)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _limit(limit: int) -> int:
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_LIMIT:
            raise validation(f"limit must be an integer between 1 and {MAX_LIMIT}.", "limit")
        return limit

    @staticmethod
    def _require_status(request: m.AssistanceRequest, expected: str, verb: str) -> None:
        if request.status != expected:
            details: dict[str, object] = {"request_id": request.id, "current_status": request.status, "required_status": expected}
            if request.payment_id:
                details["payment_id"] = request.payment_id
            raise DomainError(
                ErrorCode.INVALID_STATE_TRANSITION,
                f"Cannot {verb} request {request.id}: it is {request.status}, not {expected}.",
                details,
            )

    @staticmethod
    def _record_event(conn: sqlite3.Connection, c: Caller, request_id: str, from_status: str | None, to_status: str, at: str, note: str | None) -> None:
        conn.execute(
            """INSERT INTO request_events (request_id, nonprofit_id, actor_staff_id, from_status, to_status, at, note)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (request_id, c.nonprofit_id, c.staff_id, from_status, to_status, at, note),
        )

    def _load_request(self, conn: sqlite3.Connection, c: Caller, request_id: str) -> m.AssistanceRequest:
        row = conn.execute(f"{_REQUEST_VIEW_SQL} WHERE r.id = ? AND r.nonprofit_id = ?", (request_id, c.nonprofit_id)).fetchone()
        if row is None:
            raise not_found("Request", request_id)
        return self._to_request(row)

    @staticmethod
    def _load_payment(conn: sqlite3.Connection, c: Caller, request_id: str) -> m.Payment | None:
        row = conn.execute(
            "SELECT * FROM payments WHERE request_id = ? AND nonprofit_id = ?", (request_id, c.nonprofit_id)
        ).fetchone()
        if row is None:
            return None
        return m.Payment(
            id=row["id"], request_id=row["request_id"], amount=m.Money.of(row["amount_cents"]),
            recorded_by=row["recorded_by"], recorded_at=row["recorded_at"], memo=row["memo"],
        )

    @staticmethod
    def _to_request(row: sqlite3.Row) -> m.AssistanceRequest:
        return m.AssistanceRequest(
            id=row["id"], participant_id=row["participant_id"], participant_name=row["participant_name"],
            fund_id=row["fund_id"], fund_name=row["fund_name"], purpose=row["purpose"], description=row["description"],
            amount=m.Money.of(row["amount_cents"]), status=row["status"], created_by=row["created_by"],
            created_at=row["created_at"], decided_by=row["decided_by"], decided_at=row["decided_at"],
            decision_note=row["decision_note"], payment_id=row["payment_id"], paid_at=row["paid_at"],
        )

    @staticmethod
    def _fund_summaries(conn: sqlite3.Connection, nonprofit_id: str, fund_id: str | None = None) -> list[m.FundSummary]:
        sql = _FUND_SUMMARY_SQL.format(extra="AND f.id = ?" if fund_id is not None else "")
        params = (nonprofit_id, fund_id) if fund_id is not None else (nonprofit_id,)
        out = []
        for r in conn.execute(sql, params).fetchall():
            available = r["allocation_cents"] - r["committed_cents"] - r["paid_cents"]
            out.append(
                m.FundSummary(
                    fund_id=r["id"], fund_name=r["name"], allocation=m.Money.of(r["allocation_cents"]),
                    committed=m.Money.of(r["committed_cents"]), paid=m.Money.of(r["paid_cents"]),
                    available=m.Money.of(available), pending_requested=m.Money.of(r["pending_cents"]),
                )
            )
        return out
