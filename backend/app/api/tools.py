from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select

from app.db import SessionLocal
from app.models import PendingApproval
from app.tools.registry import ToolRegistry, expire_pending_approvals

router = APIRouter()


def get_tool_registry(request: Request) -> ToolRegistry:
    return request.app.state.tool_registry


@router.get("/tools")
def list_tools(
    max_level: int = Query(default=4, ge=1, le=4),
    registry: ToolRegistry = Depends(get_tool_registry),
) -> list[dict[str, object]]:
    return registry.list_tools(max_level=max_level)


@router.get("/approvals")
def list_approvals(
    status: Literal["pending", "approved", "rejected", "completed", "failed", "expired"] | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> list[dict[str, object]]:
    expire_pending_approvals()
    statement = select(PendingApproval).order_by(PendingApproval.id.desc())
    if status is not None:
        statement = statement.where(PendingApproval.status == status)
    with SessionLocal() as session:
        approvals = session.scalars(statement.limit(limit).offset(offset)).all()
        return [
            {
                "id": item.id,
                "tool": item.tool_name,
                "arguments": item.args_json,
                "requested_by": item.requested_by,
                "status": item.status,
                "created_at": item.created_at,
                "expires_at": item.expires_at,
                "reviewed_by": item.reviewed_by,
                "reviewed_at": item.reviewed_at,
            }
            for item in approvals
        ]


@router.post("/approvals/{approval_id}/approve")
async def approve_tool(
    approval_id: int,
    registry: ToolRegistry = Depends(get_tool_registry),
) -> dict[str, object]:
    result = await registry.approve(approval_id, actor="local_user")
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail=result["error"])
    if result["status"] == "already_reviewed":
        raise HTTPException(status_code=409, detail=result["error"])
    return result


@router.post("/approvals/{approval_id}/reject")
def reject_tool(approval_id: int, registry: ToolRegistry = Depends(get_tool_registry)) -> dict[str, object]:
    result = registry.reject(approval_id, actor="local_user")
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail=result["error"])
    if result["status"] == "already_reviewed":
        raise HTTPException(status_code=409, detail=result["error"])
    return result
