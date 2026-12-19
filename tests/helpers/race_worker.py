"""One competing process for the concurrency tests (AC-15).

    python race_worker.py DB_PATH STAFF_ID ACTION REQUEST_ID

Start barrier: the worker imports everything, prints READY, then blocks on stdin. The test
releases all workers only after *every* worker has reported READY, so they genuinely
overlap however slowly the OS starts processes. The worker then performs one action through
the service layer and prints a JSON outcome.
"""

import json
import sys

from emergency_assistance.errors import DomainError
from emergency_assistance.service import AssistanceService


def main() -> None:
    db_path, staff_id, action, request_id = sys.argv[1:5]
    svc = AssistanceService(db_path)
    print("READY", flush=True)
    sys.stdin.readline()  # barrier: wait for GO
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
    print(json.dumps({"request_id": request_id, "action": action, "outcome": outcome}), flush=True)


if __name__ == "__main__":
    main()
