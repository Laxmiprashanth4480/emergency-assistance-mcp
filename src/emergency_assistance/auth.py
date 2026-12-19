"""Caller identity resolution and role permissions (FR-1, FR-3, SPEC §6).

The identity comes from server configuration, never from tool arguments, and is resolved
against the `staff` table on every call. The role -> action map is the only place
permissions are defined.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from enum import StrEnum

from .errors import DomainError, ErrorCode


class Role(StrEnum):
    CASE_WORKER = "CASE_WORKER"
    PROGRAM_MANAGER = "PROGRAM_MANAGER"
    FINANCE = "FINANCE"


class Action(StrEnum):
    READ = "READ"
    CREATE_REQUEST = "CREATE_REQUEST"
    DECIDE_REQUEST = "DECIDE_REQUEST"  # approve or reject
    RECORD_PAYMENT = "RECORD_PAYMENT"


ROLE_PERMISSIONS: dict[Role, frozenset[Action]] = {
    Role.CASE_WORKER: frozenset({Action.READ, Action.CREATE_REQUEST}),
    Role.PROGRAM_MANAGER: frozenset({Action.READ, Action.DECIDE_REQUEST}),
    Role.FINANCE: frozenset({Action.READ, Action.RECORD_PAYMENT}),
}


@dataclass(frozen=True)
class Caller:
    staff_id: str
    display_name: str
    role: Role
    nonprofit_id: str
    nonprofit_name: str

    def can(self, action: Action) -> bool:
        return action in ROLE_PERMISSIONS[self.role]


def resolve_caller(conn: sqlite3.Connection, staff_id: str | None) -> Caller:
    if not staff_id:
        raise DomainError(
            ErrorCode.UNAUTHENTICATED,
            "No staff identity is configured for this server (set EA_STAFF_ID in the client launcher).",
        )
    row = conn.execute(
        """SELECT s.id, s.display_name, s.role, s.nonprofit_id, n.name AS nonprofit_name
             FROM staff s JOIN nonprofits n ON n.id = s.nonprofit_id
            WHERE s.id = ?""",
        (staff_id,),
    ).fetchone()
    if row is None:
        raise DomainError(ErrorCode.UNAUTHENTICATED, "The configured staff identity is not recognised.")
    return Caller(row["id"], row["display_name"], Role(row["role"]), row["nonprofit_id"], row["nonprofit_name"])


def require(caller: Caller, action: Action) -> None:
    if not caller.can(action):
        raise DomainError(
            ErrorCode.FORBIDDEN,
            f"Role {caller.role.value} is not permitted to perform {action.value}.",
            {"role": caller.role.value, "action": action.value},
        )
