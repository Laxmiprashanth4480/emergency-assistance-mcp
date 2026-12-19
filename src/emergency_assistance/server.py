"""MCP binding (SPEC §5): tool names, descriptions, input/output schemas and error mapping.

This layer has no business logic. Each tool resolves nothing itself: it hands the
process-level identity (never a tool argument, FR-1/NFR-6) and the validated arguments to
`AssistanceService`, then turns the result into a structured `CallToolResult`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field

from . import models as m
from .errors import DomainError, ErrorCode
from .money import AMOUNT_PATTERN
from .service import DEFAULT_LIMIT, IDEMPOTENCY_KEY_PATTERN, MAX_LIMIT, MAX_TEXT, AssistanceService

logger = logging.getLogger("emergency_assistance.server")

INSTRUCTIONS = """\
Emergency-assistance funding for one nonprofit. You act as the staff member configured for this
server (see `whoami`); you cannot change identity, role or nonprofit.
Workflow: case worker `create_assistance_request` (PENDING, reserves nothing) -> program manager
`approve_request` (reserves the full amount; fails with INSUFFICIENT_FUNDS) or `reject_request`
-> finance `record_payment` (simulated, full amount, once). Amounts are decimal strings in USD,
e.g. "300.00". Errors return isError=true with structuredContent.error.code.
"""

# Reusable argument types: the constraints become the published JSON Schema.
RequestId = Annotated[str, Field(min_length=1, max_length=100, description="Assistance request id, e.g. req_...")]
OptionalText = Annotated[str | None, Field(max_length=MAX_TEXT)]

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
GUARDED_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
CREATE_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)


def _ok(model: BaseModel) -> CallToolResult:
    data = model.model_dump(mode="json")
    return CallToolResult(
        content=[TextContent(type="text", text=model.model_dump_json(indent=2))],
        structured_content=data,
    )


def _error(err: DomainError) -> CallToolResult:
    return CallToolResult(
        is_error=True,
        content=[TextContent(type="text", text=f"{err.code.value}: {err.message}")],
        structured_content={"error": err.to_dict()},
    )


def build_server(service: AssistanceService, identity: Callable[[], str | None]) -> MCPServer:
    """`identity` returns the trusted caller id for this process (from EA_STAFF_ID)."""
    # log_level=None: keep our logging config (stderr/file); the SDK must not install its own handlers.
    mcp = MCPServer(name="emergency-assistance", instructions=INSTRUCTIONS, version="1.0.0", log_level=None)

    def run(tool: str, call: Callable[[str | None], BaseModel]) -> CallToolResult:
        who = identity()
        try:
            result = call(who)
        except DomainError as err:
            logger.info("tool=%s caller=%s outcome=%s", tool, who, err.code.value)
            return _error(err)
        except Exception:  # never leak internals to the client
            logger.exception("tool=%s caller=%s outcome=INTERNAL_ERROR", tool, who)
            return _error(DomainError(ErrorCode.INTERNAL_ERROR, "Unexpected server error; see server logs."))
        logger.info("tool=%s caller=%s outcome=OK", tool, who)
        return _ok(result)

    @mcp.tool(
        name="whoami",
        description="Show the staff identity this server acts as: role, nonprofit and the actions it may perform.",
        annotations=READ_ONLY,
    )
    def whoami() -> Annotated[CallToolResult, m.WhoAmI]:
        return run("whoami", lambda who: service.whoami(who))

    @mcp.tool(
        name="list_participants",
        description="List or search participants of your nonprofit (by name substring or exact id).",
        annotations=READ_ONLY,
    )
    def list_participants(
        search: Annotated[str | None, Field(max_length=100, description="Name substring or exact participant id.")] = None,
        limit: Annotated[int, Field(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    ) -> Annotated[CallToolResult, m.ParticipantList]:
        return run("list_participants", lambda who: service.list_participants(who, search, limit))

    @mcp.tool(
        name="list_funds",
        description="List your nonprofit's funds with allocation and currently available balance.",
        annotations=READ_ONLY,
    )
    def list_funds() -> Annotated[CallToolResult, m.FundList]:
        return run("list_funds", lambda who: service.list_funds(who))

    @mcp.tool(
        name="create_assistance_request",
        description=(
            "Case workers only. Submit an assistance request for an existing participant against one of your "
            "nonprofit's funds. It starts PENDING and does not reserve money. Requests cannot be edited later. "
            "Pass an idempotency_key to make retries safe: the same key and payload returns the original request."
        ),
        annotations=CREATE_WRITE,
    )
    def create_assistance_request(
        participant_id: Annotated[str, Field(min_length=1, max_length=100)],
        fund_id: Annotated[str, Field(min_length=1, max_length=100)],
        purpose: Literal["RENT", "UTILITIES", "TRANSPORTATION", "OTHER"],
        amount: Annotated[
            str,
            Field(
                pattern=AMOUNT_PATTERN,
                description='Positive USD amount as a decimal string with at most 2 decimals, e.g. "300.00". Max 1000000.00.',
            ),
        ],
        description: Annotated[
            str | None, Field(max_length=MAX_TEXT, description="Details. Required when purpose is OTHER.")
        ] = None,
        idempotency_key: Annotated[
            str | None, Field(pattern=IDEMPOTENCY_KEY_PATTERN, description="Client-chosen key for safe retries.")
        ] = None,
    ) -> Annotated[CallToolResult, m.CreateRequestResult]:
        return run(
            "create_assistance_request",
            lambda who: service.create_request(who, participant_id, fund_id, purpose, amount, description, idempotency_key),
        )

    @mcp.tool(
        name="approve_request",
        description=(
            "Program managers only. Approve a PENDING request, atomically reserving its full amount against its fund. "
            "Fails with INSUFFICIENT_FUNDS if the fund's available balance is too low, and with "
            "INVALID_STATE_TRANSITION if the request is not PENDING (including when it is already approved)."
        ),
        annotations=GUARDED_WRITE,
    )
    def approve_request(request_id: RequestId, note: OptionalText = None) -> Annotated[CallToolResult, m.ApproveResult]:
        return run("approve_request", lambda who: service.approve_request(who, request_id, note))

    @mcp.tool(
        name="reject_request",
        description="Program managers only. Reject a PENDING request with a reason. Funding is unchanged.",
        annotations=GUARDED_WRITE,
    )
    def reject_request(
        request_id: RequestId,
        reason: Annotated[str, Field(min_length=1, max_length=MAX_TEXT, description="Why the request is rejected.")],
    ) -> Annotated[CallToolResult, m.RejectResult]:
        return run("reject_request", lambda who: service.reject_request(who, request_id, reason))

    @mcp.tool(
        name="record_payment",
        description=(
            "Finance staff only. Record a simulated payment for the full amount of an APPROVED request. "
            "Moves the amount from committed to paid; available is unchanged. Succeeds at most once per request."
        ),
        annotations=GUARDED_WRITE,
    )
    def record_payment(request_id: RequestId, memo: OptionalText = None) -> Annotated[CallToolResult, m.PaymentResult]:
        return run("record_payment", lambda who: service.record_payment(who, request_id, memo))

    @mcp.tool(
        name="get_request",
        description="Get one assistance request with its status history and payment (if paid).",
        annotations=READ_ONLY,
    )
    def get_request(request_id: RequestId) -> Annotated[CallToolResult, m.RequestDetail]:
        return run("get_request", lambda who: service.get_request(who, request_id))

    @mcp.tool(
        name="list_requests",
        description="List your nonprofit's assistance requests, newest first, optionally filtered.",
        annotations=READ_ONLY,
    )
    def list_requests(
        status: Literal["PENDING", "APPROVED", "REJECTED", "PAID"] | None = None,
        fund_id: Annotated[str | None, Field(max_length=100)] = None,
        participant_id: Annotated[str | None, Field(max_length=100)] = None,
        limit: Annotated[int, Field(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> Annotated[CallToolResult, m.RequestList]:
        return run("list_requests", lambda who: service.list_requests(who, status, fund_id, participant_id, limit, offset))

    @mcp.tool(
        name="get_funding_summary",
        description=(
            "Funding summary per fund and in total: allocation, committed (approved, unpaid), paid, "
            "available (= allocation - committed - paid) and pending_requested (informational)."
        ),
        annotations=READ_ONLY,
    )
    def get_funding_summary(
        fund_id: Annotated[str | None, Field(max_length=100, description="Limit to one fund.")] = None,
    ) -> Annotated[CallToolResult, m.FundingSummary]:
        return run("get_funding_summary", lambda who: service.get_funding_summary(who, fund_id))

    return mcp
