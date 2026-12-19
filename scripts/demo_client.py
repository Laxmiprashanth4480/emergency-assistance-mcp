"""Reproducible MCP client demonstration (no language model involved).

    python scripts/demo_client.py [--db PATH] [--no-reset]

Each step launches the real server over stdio *as a different fixture identity*, exactly as
an MCP client configuration would (EA_STAFF_ID in the launcher env):

  1. discover tools               (as cb_case_worker)
  2. create a $300.00 request     (as cb_case_worker)
  3. approve it                   (as cb_program_manager)
  4. record the payment           (as cb_finance)
  5. read the final funding summary and request history (as cb_finance)

By default it resets the database first so the output is the same on every run.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import textwrap
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[1]


def server_params(staff_id: str, db_path: Path) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "emergency_assistance"],
        env={"EA_STAFF_ID": staff_id, "EA_DB_PATH": str(db_path), "EA_LOG_LEVEL": "WARNING"},
        cwd=str(ROOT),
    )


async def call_as(staff_id: str, db_path: Path, tool: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    async with stdio_client(server_params(staff_id, db_path)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool, args or {})
    if result.is_error:
        raise SystemExit(f"{tool} as {staff_id} failed: {json.dumps(result.structured_content)}")
    return result.structured_content or {}


def compact(value: Any) -> Any:
    """Display only: render Money objects {cents, amount, currency} as "300.00 USD"."""
    if isinstance(value, dict):
        if set(value) == {"cents", "amount", "currency"}:
            return f"{value['amount']} {value['currency']}"
        return {k: compact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [compact(v) for v in value]
    return value


def show(title: str, payload: Any) -> None:
    print(f"\n=== {title} ===")
    print(json.dumps(compact(payload), indent=2) if not isinstance(payload, str) else payload)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=os.environ.get("EA_DB_PATH") or str(ROOT / "data" / "demo.db"))
    parser.add_argument("--no-reset", action="store_true", help="Do not reset the database first.")
    args = parser.parse_args()
    db_path = Path(args.db).resolve()

    if not args.no_reset:
        from emergency_assistance.reset_db import reset_database

        reset_database(db_path)
        print(f"Reset demo database at {db_path}")

    # 1. Discover tools
    async with stdio_client(server_params("cb_case_worker", db_path)) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            tools = (await session.list_tools()).tools
            me = (await session.call_tool("whoami", {})).structured_content
    show(f"Connected to {init.server_info.name} {init.server_info.version}; discovered {len(tools)} tools",
         "\n".join(f"- {t.name}: {textwrap.shorten(t.description or '', 100)}" for t in tools))
    show("whoami (case worker)", me)

    before = await call_as("cb_case_worker", db_path, "get_funding_summary", {"fund_id": "fund_cb_general"})
    show("Funding before", before["funds"][0])

    # 2. Create (case worker)
    created = await call_as(
        "cb_case_worker", db_path, "create_assistance_request",
        {"participant_id": "par_cb_001", "fund_id": "fund_cb_general", "purpose": "RENT",
         "amount": "300.00", "description": "December rent shortfall", "idempotency_key": "demo-rent-001"},
    )
    request_id = created["request"]["id"]
    show("Created (cb_case_worker)", {k: created["request"][k] for k in ("id", "status", "amount")})

    # 3. Approve (program manager)
    approved = await call_as("cb_program_manager", db_path, "approve_request",
                             {"request_id": request_id, "note": "Verified lease and shortfall."})
    show("Approved (cb_program_manager)", {"status": approved["request"]["status"], "fund": approved["fund_summary"]})

    # 4. Pay (finance)
    paid = await call_as("cb_finance", db_path, "record_payment", {"request_id": request_id, "memo": "Simulated ACH"})
    show("Paid (cb_finance)", {"status": paid["request"]["status"], "payment": paid["payment"]})

    # 5. Final funding summary + history
    summary = await call_as("cb_finance", db_path, "get_funding_summary", {"fund_id": "fund_cb_general"})
    show("Final funding summary", summary["funds"][0])
    detail = await call_as("cb_finance", db_path, "get_request", {"request_id": request_id})
    show("Request history", [f"{e['from_status']} -> {e['to_status']} by {e['actor_staff_id']}" for e in detail["events"]])

    fund = summary["funds"][0]
    assert (fund["committed"]["amount"], fund["paid"]["amount"], fund["available"]["amount"]) == ("0.00", "300.00", "9700.00")
    print("\nDemo OK: committed 0.00, paid 300.00, available 9700.00 (of 10000.00).")


if __name__ == "__main__":
    asyncio.run(main())
