from uuid import UUID

from fastapi import APIRouter, Depends

from src.enums import Role
from src.principal import current_user, require
from src.schemas.market import (
    BoardItem,
    BoardRegisterInput,
    BoardSelectInput,
    CallItem,
    CallPlanInput,
    Readback,
    SplitInput,
    SplitItem,
)
from src.services import market


router = APIRouter(prefix="/market-splits", tags=["Two-session market board"])


@router.post("", response_model=SplitItem, status_code=201)
def create_split(data: SplitInput, user=Depends(require(Role.ANALYST))):
    return market.create_split(data, user["id"])


@router.get("/{code}/boards", response_model=list[BoardItem])
def list_boards(code: str, _user=Depends(current_user)):
    return market.list_boards(code)


@router.post("/{code}/boards", response_model=BoardItem, status_code=201)
def register_board(code: str, data: BoardRegisterInput, user=Depends(require(Role.ANALYST))):
    return market.register_board(code, data, user["id"])


@router.put("/{code}/boards/{board_id}/select", response_model=BoardItem)
def select_board(code: str, board_id: UUID, data: BoardSelectInput,
                 user=Depends(require(Role.REVIEWER))):
    return market.select_board(code, board_id, data, user["id"])


@router.post("/{code}/calls")
def issue_calls(code: str, data: CallPlanInput, user=Depends(require(Role.REVIEWER))):
    return market.issue_calls(code, data, user["id"])


@router.get("/{code}/calls", response_model=list[CallItem])
def list_calls(code: str, _user=Depends(current_user)):
    return market.list_calls(code)


@router.get("/{code}/readback", response_model=Readback)
def readback(code: str, _user=Depends(current_user)):
    return market.readback(code)
