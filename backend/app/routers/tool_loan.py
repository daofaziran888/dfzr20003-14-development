"""实操工具领用判定路由：保养回执、可用单、领用单的跨模块操作入口。

路由层只负责参数封装与 HTTP 状态码，所有业务判定都在 services/tool_loan.py。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services import tool_loan

router = APIRouter(prefix="/api/tool-loan", tags=["实操工具领用"])


class _Base(BaseModel):
    class Config:
        extra = "allow"


class MaintenancePayload(_Base):
    tool_id: int
    trial_result: str
    recheck_date: str = ""
    receipt_no: str = ""
    note: str = ""


class RecheckPayload(_Base):
    passed: bool
    note: str = ""


class AvailabilityPayload(_Base):
    tool_id: int
    valid_from: str
    valid_to: str
    maintenance_receipt_no: str = ""
    note: str = ""


class RequisitionPayload(_Base):
    tool_id: int
    training_plan_id: int
    start: str
    end: str
    note: str = ""


class NotePayload(_Base):
    note: str = ""


def _unwrap(result: dict[str, Any]) -> dict[str, Any]:
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message", "业务校验未通过"))
    return result


@router.get("/board")
def board() -> dict[str, Any]:
    """领用工作台：工具复检标记、可用单、领用单与汇总数据。"""
    return tool_loan.loan_board()


@router.get("/requisitions/pending")
def pending(training_plan_id: int | None = None) -> dict[str, Any]:
    """培训方案端的领用待办。"""
    return {"items": tool_loan.pending_requisitions(training_plan_id)}


@router.get("/tools/{tool_id}/occupancy")
def occupancy(tool_id: int) -> dict[str, Any]:
    """查询某工具当前仍占用时段的领用单。"""
    return {"items": tool_loan.tool_occupancy(tool_id)}


# ── 保养端 ──

@router.post("/maintenance")
def register_maintenance(payload: MaintenancePayload) -> dict[str, Any]:
    """登记保养回执；试用不通过带复检安排时给工具打上待复检标记。"""
    return _unwrap(tool_loan.register_maintenance(
        payload.tool_id,
        trial_result=payload.trial_result,
        recheck_date=payload.recheck_date,
        receipt_no=payload.receipt_no,
        note=payload.note,
    ))


@router.post("/maintenance/{maintenance_id}/recheck")
def resolve_recheck(maintenance_id: int, payload: RecheckPayload) -> dict[str, Any]:
    """登记复检结论：通过解除复检标记，不通过保持停用。"""
    return _unwrap(tool_loan.resolve_recheck(maintenance_id, passed=payload.passed, note=payload.note))


# ── 实操器材可用单 ──

@router.post("/availability")
def issue_availability(payload: AvailabilityPayload) -> dict[str, Any]:
    """根据保养回执开实操器材可用单；待复检工具会被拒。"""
    return _unwrap(tool_loan.issue_availability(
        payload.tool_id,
        valid_from=payload.valid_from,
        valid_to=payload.valid_to,
        maintenance_receipt_no=payload.maintenance_receipt_no,
        note=payload.note,
    ))


@router.post("/availability/{availability_id}/void")
def void_availability(availability_id: int) -> dict[str, Any]:
    """作废可用单。"""
    return _unwrap(tool_loan.void_availability(availability_id))


# ── 培训方案端领用流程 ──

@router.post("/requisitions")
def apply_requisition(payload: RequisitionPayload) -> dict[str, Any]:
    """提交领用请求，完成复检/可用单/时段重叠三项判定后签发。"""
    return _unwrap(tool_loan.apply_requisition(
        payload.tool_id,
        payload.training_plan_id,
        start=payload.start,
        end=payload.end,
        note=payload.note,
    ))


@router.post("/requisitions/{requisition_id}/checkout")
def checkout(requisition_id: int) -> dict[str, Any]:
    """实际领出，登记实践环节开设。"""
    return _unwrap(tool_loan.checkout_requisition(requisition_id))


@router.post("/requisitions/{requisition_id}/return")
def return_tool(requisition_id: int) -> dict[str, Any]:
    """按原单归还，解除时段占用且保留复检标记。"""
    return _unwrap(tool_loan.return_requisition(requisition_id))


@router.post("/requisitions/{requisition_id}/replace")
def replace(requisition_id: int, payload: NotePayload) -> dict[str, Any]:
    """按替换规则改办备用工具。"""
    return _unwrap(tool_loan.replace_with_backup(requisition_id, note=payload.note))


@router.post("/requisitions/{requisition_id}/cancel")
def cancel(requisition_id: int) -> dict[str, Any]:
    """撤消未领出的预约。"""
    return _unwrap(tool_loan.cancel_requisition(requisition_id))
