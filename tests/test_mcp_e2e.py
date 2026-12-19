"""End-to-end through the real MCP protocol over stdio: NFR-4, NFR-6, NFR-7, AC-12, AC-17, AC-19.

Each session spawns `python -m emergency_assistance` as a separate process with its own
EA_STAFF_ID, exactly as an MCP client configuration would.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession, StdioServerParameters, stdio_client

from .conftest import ALEX, CW, FIN, GENERAL, PM

pytestmark = pytest.mark.e2e

EXPECTED_TOOLS = {
    "whoami", "list_participants", "list_funds", "create_assistance_request", "approve_request",
    "reject_request", "record_payment", "get_request", "list_requests", "get_funding_summary",
}


def params(db_path: Path, staff_id: str | None) -> StdioServerParameters:
    env = {"EA_DB_PATH": str(db_path)}
    if staff_id is not None:
        env["EA_STAFF_ID"] = staff_id
    return StdioServerParameters(command=sys.executable, args=["-m", "emergency_assistance"], env=env)


async def session_calls(db_path: Path, staff_id: str | None, calls: list[tuple[str, dict[str, Any]]], errlog=None):
    async with stdio_client(params(db_path, staff_id), errlog=errlog or sys.stderr) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return [await session.call_tool(name, args) for name, args in calls]


def call(db_path: Path, staff_id: str | None, name: str, args: dict[str, Any] | None = None):
    return asyncio.run(session_calls(db_path, staff_id, [(name, args or {})]))[0]


def error_code(result) -> str | None:
    assert result.is_error
    return (result.structured_content or {}).get("error", {}).get("code")


def test_tools_are_discoverable_with_input_and_output_schemas(db_path):
    async def go():
        async with stdio_client(params(db_path, CW)) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                return init, (await session.list_tools()).tools

    init, tools = asyncio.run(go())
    assert init.server_info.name == "emergency-assistance"
    by_name = {t.name: t for t in tools}
    assert set(by_name) == EXPECTED_TOOLS  # no edit/update/delete tool: requests are immutable
    for t in tools:
        assert t.description and t.input_schema["type"] == "object"
        assert t.output_schema and t.output_schema["type"] == "object", t.name
        # NFR-6: no tool lets the caller name an identity, role or nonprofit
        assert not {"staff_id", "role", "nonprofit_id", "identity"} & set(t.input_schema.get("properties", {})), t.name
    amount = by_name["create_assistance_request"].input_schema["properties"]["amount"]
    assert amount["type"] == "string" and "pattern" in amount
    assert by_name["get_request"].annotations.read_only_hint is True
    assert by_name["approve_request"].annotations.read_only_hint is False


def test_ac19_full_workflow_across_three_identities(db_path):
    created = call(db_path, CW, "create_assistance_request",
                   {"participant_id": ALEX, "fund_id": GENERAL, "purpose": "RENT", "amount": "300.00"})
    assert not created.is_error
    rid = created.structured_content["request"]["id"]
    assert created.structured_content["request"]["status"] == "PENDING"

    approved = call(db_path, PM, "approve_request", {"request_id": rid})
    assert not approved.is_error
    assert approved.structured_content["fund_summary"]["available"]["amount"] == "9700.00"

    paid = call(db_path, FIN, "record_payment", {"request_id": rid})
    assert not paid.is_error and paid.structured_content["request"]["status"] == "PAID"

    summary = call(db_path, FIN, "get_funding_summary", {"fund_id": GENERAL}).structured_content["funds"][0]
    assert (summary["committed"]["amount"], summary["paid"]["amount"], summary["available"]["amount"]) == (
        "0.00", "300.00", "9700.00",
    )
    # Text content mirrors the structured content for clients that only read text.
    assert '"status": "PAID"' in paid.content[0].text


def test_business_errors_are_structured_over_mcp(db_path):
    rid = call(db_path, CW, "create_assistance_request",
               {"participant_id": ALEX, "fund_id": "fund_cb_transport", "purpose": "RENT", "amount": "2600.00"}
               ).structured_content["request"]["id"]
    results = asyncio.run(session_calls(db_path, PM, [
        ("approve_request", {"request_id": rid}),             # insufficient
        ("approve_request", {"request_id": "req_missing"}),   # not found
        ("record_payment", {"request_id": rid}),              # role
    ]))
    assert [error_code(r) for r in results] == ["INSUFFICIENT_FUNDS", "NOT_FOUND", "FORBIDDEN"]
    assert results[0].structured_content["error"]["details"]["available"] == "2500.00"
    assert results[0].content[0].text.startswith("INSUFFICIENT_FUNDS:")


@pytest.mark.parametrize("staff_id", [None, "ghost"])
def test_ac12_missing_or_unknown_identity_over_mcp(db_path, staff_id):
    results = asyncio.run(session_calls(db_path, staff_id, [
        ("whoami", {}),
        ("get_funding_summary", {}),
        ("create_assistance_request", {"participant_id": ALEX, "fund_id": GENERAL, "purpose": "RENT", "amount": "1.00"}),
    ]))
    assert [error_code(r) for r in results] == ["UNAUTHENTICATED"] * 3


def test_ac17_extra_identity_arguments_are_ignored(db_path):
    rid = call(db_path, CW, "create_assistance_request",
               {"participant_id": ALEX, "fund_id": GENERAL, "purpose": "RENT", "amount": "10.00"}
               ).structured_content["request"]["id"]
    results = asyncio.run(session_calls(db_path, CW, [
        ("whoami", {"staff_id": PM, "role": "PROGRAM_MANAGER"}),
        ("approve_request", {"request_id": rid, "staff_id": PM, "role": "PROGRAM_MANAGER", "nonprofit_id": "np_northside_relief"}),
    ]))
    assert results[0].structured_content["staff_id"] == CW
    assert error_code(results[1]) == "FORBIDDEN"
    assert call(db_path, PM, "get_request", {"request_id": rid}).structured_content["request"]["status"] == "PENDING"


@pytest.mark.parametrize("amount", [300, 300.5, "1.005", "-1", "abc"])
def test_ac13_schema_rejects_bad_amounts_before_business_logic(db_path, amount):
    result = call(db_path, CW, "create_assistance_request",
                  {"participant_id": ALEX, "fund_id": GENERAL, "purpose": "RENT", "amount": amount})
    assert result.is_error and "amount" in result.content[0].text
    assert call(db_path, CW, "list_requests").structured_content["total"] == 0


def test_stdout_carries_only_protocol_and_logs_go_to_stderr(db_path, tmp_path):
    # If anything other than JSON-RPC reached stdout the client session would fail to parse it.
    log = tmp_path / "stderr.log"
    with open(log, "w+", encoding="utf-8") as errlog:
        results = asyncio.run(session_calls(db_path, CW, [("whoami", {}), ("list_funds", {})], errlog=errlog))
    assert not any(r.is_error for r in results)
    text = log.read_text(encoding="utf-8")
    assert "Starting emergency-assistance MCP server" in text and "tool=whoami" in text
