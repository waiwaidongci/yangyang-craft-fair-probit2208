from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SplitInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(min_length=2, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    label: str = Field(min_length=2, max_length=120)


class SplitItem(BaseModel):
    code: str
    label: str
    created_at: datetime


class BoardRegisterInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: UUID
    scope: Literal["east_only", "west_only", "co_trained_pool"]


class BoardSelectInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=8, max_length=600)


class BoardItem(BaseModel):
    id: UUID
    split_code: str
    run_id: UUID
    scope: str
    status: str
    selection_reason: str | None
    selected_at: datetime | None
    created_at: datetime


class CallPlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    round_no: int = Field(1, ge=1, le=999)
    limit: int | None = Field(None, ge=1, le=500)


class CallItem(BaseModel):
    id: UUID | None = None
    split_code: str | None = None
    stall_id: str
    venue: str
    position: int
    call_round: int | None = None
    status: str | None = None
    standby_probability: float
    training_scope: str
    created_at: datetime | None = None


class CallRecord(CallItem):
    board_version_id: UUID
    called_by: UUID | None = None


class StallReadback(BaseModel):
    stall_id: str
    venue: str
    position: int | None
    call_status: str | None
    standby_probability: float
    venue_view_probability: float
    training_scope: str
    training_venues: list[str]
    convergence_within_tolerance: bool


class Readback(BaseModel):
    split: SplitItem
    selected_board: BoardItem | None
    boards: list[BoardItem]
    stalls: list[StallReadback]
    calls: list[CallRecord]
