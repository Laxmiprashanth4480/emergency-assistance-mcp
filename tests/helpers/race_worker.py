"""One competing process for the concurrency tests (AC-15).

    python race_worker.py DB_PATH STAFF_ID ACTION REQUEST_ID START_AT_EPOCH

Busy-waits until START_AT so that every worker fires at (nearly) the same instant, then
performs one action through the service layer and prints a JSON outcome on stdout.
"""

import json
import sys
import time

from emergency_assistance.errors import DomainError
from emergency_assistance.service import AssistanceService


def main() -> None:
    db_path, staff_id, action, request_id, start_at = sys.argv[1:6]
    svc = AssistanceService(db_path)
    ready_before_start = time.time() < float(start_at)
    while time.time() < float(start_at):
        pass
    try:
        if action == "approve":
            svc.approve_request(staff_id, request_id)
        elif action == "reject":
            svc.reject_request(staff_id, request_id, reason="race")
        elif action == "pay":
            svc.record_payment(staff_id, request_id)
        else:
            raise SystemExit(f"unknown action {action}")
        outcome = "OK"
    except DomainError as err:
        outcome = err.code.value
    print(json.dumps({"request_id": request_id, "action": action, "outcome": outcome,
                      "ready_before_start": ready_before_start}))


if __name__ == "__main__":
    main()
