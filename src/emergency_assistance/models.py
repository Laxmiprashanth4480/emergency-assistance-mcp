"""Structured output models. They are published as the tools' output schemas (NFR-7)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .money import CURRENCY, format_cents

Status = Literal["PENDING", "APPROVED", "REJECTED", "PAID"]
Purpose = Literal["RENT", "UTILITIES", "TRANSPORTATION", "OTHER"]
RoleName = Literal["CASE_WORKER", "PROGRAM_MANAGER", "FINANCE"]


class Money(BaseModel):
    """Exact amount: `cents` is authoritative, `amount` is the same value as a decimal string."""

    cents: int = Field(description="Exact amount in integer cents.")
    amount: str = Field(description='Decimal string with two places, e.g. "300.00".')
    currency: Literal["USD"] = CURRENCY

    @classmethod
    def of(cls, cents: int) -> Money:
        return cls(cents=cents, amount=format_cents(cents))


class WhoAmI(BaseModel):
    staff_id: str
    display_name: str
    role: RoleName
    nonprofit_id: str
    nonprofit_name: str
    allowed_actions: list[str]


class Participant(BaseModel):
    id: str
    display_name: str


class ParticipantList(BaseModel):
    participants: list[Participant]


class FundBrief(BaseModel):
    id: str
    name: str
    allocation: Money
    available: Money


class FundList(BaseModel):
    funds: list[FundBrief]


class FundSummary(BaseModel):
    fund_id: str
    fund_name: str
    allocation: Money
    committed: Money = Field(description="Reserved by APPROVED requests, not yet paid.")
    paid: Money = Field(description="Paid out on PAID requests.")
    available: Money = Field(description="allocation - committed - paid. Never negative.")
    pending_requested: Money = Field(description="Sum of PENDING requests. Informational only: not reserved.")


class FundingTotals(BaseModel):
    allocation: Money
    committed: Money
    paid: Money
    available: Money
    pending_requested: Money


class FundingSummary(BaseModel):
    nonprofit_id: str
    funds: list[FundSummary]
    totals: FundingTotals


class AssistanceRequest(BaseModel):
    id: str
    participant_id: str
    participant_name: str
    fund_id: str
    fund_name: str
    purpose: Purpose
    description: str | None
    amount: Money
    status: Status
    created_by: str
    created_at: str
    decided_by: str | None
    decided_at: str | None
    decision_note: str | None
    payment_id: str | None
    paid_at: str | None


class RequestEvent(BaseModel):
    from_status: Status | None
    to_status: Status
    actor_staff_id: str
    at: str
    note: str | None


class Payment(BaseModel):
    id: str
    request_id: str
    amount: Money
    recorded_by: str
    recorded_at: str
    memo: str | None
    simulated: Literal[True] = True


class CreateRequestResult(BaseModel):
    request: AssistanceRequest
    idempotent_replay: bool = Field(
        description="True when an earlier call with the same idempotency_key already created this request."
    )


class ApproveResult(BaseModel):
    request: AssistanceRequest
    fund_summary: FundSummary


class RejectResult(BaseModel):
    request: AssistanceRequest


class PaymentResult(BaseModel):
    request: AssistanceRequest
    payment: Payment
    fund_summary: FundSummary


class RequestDetail(BaseModel):
    request: AssistanceRequest
    events: list[RequestEvent]
    payment: Payment | None


class RequestList(BaseModel):
    requests: list[AssistanceRequest]
    total: int
    limit: int
    offset: int
