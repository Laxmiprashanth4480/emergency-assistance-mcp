"""Prove the tests can fail: inject one deliberate bug at a time and check that the suite
catches it ("kills the mutant").

    python scripts/mutation_check.py

Each mutant is a copy of src/ with one textual change, put first on PYTHONPATH. The
service-level tests and the multi-process race workers then run against it. (The MCP e2e
tests start the server with a minimal environment that does not carry PYTHONPATH, so they
are excluded here.) A mutant that survives means a gap in the tests.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SVC = "emergency_assistance/service.py"

MUTANTS: list[tuple[str, str, str, str, str]] = [
    # (id, description, file, original text, replacement)
    (
        "M1-race",
        "Naive approval: read the balance, then UPDATE in separate autocommit statements (no lock, no guard)",
        SVC,
        "            with write_transaction(conn):\n                now = self._clock()\n                changed = conn.execute(\n"
        "                    _GUARDED_APPROVE_SQL, (c.staff_id, now, note, request_id, c.nonprofit_id)\n                ).rowcount",
        "            import contextlib\n            with contextlib.nullcontext():\n                now = self._clock()\n"
        "                cur = self._load_request(conn, c, request_id)\n"
        "                avail = self._fund_summaries(conn, c.nonprofit_id, cur.fund_id)[0].available.cents\n"
        "                changed = conn.execute(\n"
        "                    \"UPDATE assistance_requests SET status='APPROVED', decided_by=?, decided_at=?, decision_note=? \"\n"
        "                    \"WHERE id=? AND nonprofit_id=? AND status='PENDING' AND ? >= amount_cents\",\n"
        "                    (c.staff_id, now, note, request_id, c.nonprofit_id, avail)\n                ).rowcount",
    ),
    (
        "M2-no-funds-guard",
        "Approval ignores the fund balance",
        SVC,
        "   AND amount_cents <= (",
        "   AND 0 * amount_cents <= (",
    ),
    (
        "M3-tenant-leak",
        "Request lookup forgets the nonprofit filter",
        SVC,
        '_REQUEST_VIEW_SQL} WHERE r.id = ? AND r.nonprofit_id = ?", (request_id, c.nonprofit_id))',
        '_REQUEST_VIEW_SQL} WHERE r.id = ? AND ? IS NOT NULL", (request_id, c.nonprofit_id))',
    ),
    (
        "M4-role",
        "Program managers may also record payments",
        "emergency_assistance/auth.py",
        "Role.PROGRAM_MANAGER: frozenset({Action.READ, Action.DECIDE_REQUEST}),",
        "Role.PROGRAM_MANAGER: frozenset({Action.READ, Action.DECIDE_REQUEST, Action.RECORD_PAYMENT}),",
    ),
    (
        "M5-pay-any-state",
        "Payment skips the APPROVED-state check",
        SVC,
        '                self._require_status(current, "APPROVED", "pay")\n',
        "",
    ),
    (
        "M6-float-money",
        "Amounts parsed through float",
        "emergency_assistance/money.py",
        "cents = int(Decimal(value) * 100)",
        "cents = int(float(value) * 100)",
    ),
    (
        "M7-unknown-identity",
        "Unknown identity falls back to a default staff member",
        "emergency_assistance/auth.py",
        '            WHERE s.id = ?""",\n        (staff_id,),',
        '            WHERE s.id = ? OR s.id = \'cb_case_worker\' ORDER BY s.id = ? DESC LIMIT 1""",\n        (staff_id, staff_id),',
    ),
    (
        "M8-idempotency",
        "Idempotency replay ignores a changed payload",
        SVC,
        'if prior["request_fingerprint"] != fingerprint:',
        "if False:",
    ),
]


def run(mutant_id: str, desc: str, rel: str, old: str, new: str) -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        shutil.copytree(ROOT / "src" / "emergency_assistance", src / "emergency_assistance")
        target = src / rel
        text = target.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise SystemExit(f"{mutant_id}: mutation anchor not found exactly once in {rel}")
        target.write_text(text.replace(old, new), encoding="utf-8")
        env = os.environ | {"PYTHONPATH": str(src)}
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "-m", "not e2e"],
            cwd=ROOT, env=env, capture_output=True, text=True,
        )
        killed = proc.returncode != 0
        first_fail = next((ln for ln in proc.stdout.splitlines() if ln.startswith("FAILED")), "")
        print(f"{'KILLED  ' if killed else 'SURVIVED'} {mutant_id:20} {desc}\n         {first_fail[:150]}")
        return killed


def main() -> int:
    results = [run(*m) for m in MUTANTS]
    print(f"\n{sum(results)}/{len(results)} mutants killed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
