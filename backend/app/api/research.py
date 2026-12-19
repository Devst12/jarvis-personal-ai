from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.agents.research_state import load_research_job
from app.db import SessionLocal
from app.models import Report

router = APIRouter()


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=1, max_length=1000)
    depth: Literal["normal", "deep"] = "normal"
    previous_report_id: int | None = Field(default=None, ge=1)


def _report_summary(report: Report) -> dict[str, object]:
    return {
        "id": report.id,
        "title": report.title,
        "kind": report.kind,
        "created_at": report.created_at,
        "file": (report.meta or {}).get("file"),
    }


@router.post("/research", status_code=status.HTTP_202_ACCEPTED)
async def start_research(payload: ResearchRequest, request: Request) -> dict[str, object]:
    runner = request.app.state.research_runner
    if payload.previous_report_id is not None:
        with SessionLocal() as session:
            previous = session.get(Report, payload.previous_report_id)
            if previous is None or previous.kind != "research":
                raise HTTPException(
                    status_code=404, detail="Previous research report was not found."
                )
    try:
        result = runner.start(
            " ".join(payload.topic.split()),
            payload.depth,
            payload.previous_report_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return result


@router.get("/research/{research_id}")
def get_research(research_id: int) -> dict[str, object]:
    job = load_research_job(research_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Research job not found.")
    report_file = None
    if job.report_id is not None:
        with SessionLocal() as session:
            report = session.get(Report, job.report_id)
            if report is not None:
                report_file = (report.meta or {}).get("file")
    return {
        "id": job.id,
        "topic": job.topic,
        "depth": job.depth,
        "status": job.status,
        "stage": job.stage,
        "progress": job.progress,
        "report_id": job.report_id,
        "file": report_file,
        "error": job.error,
        "updated_at": _research_updated_at(research_id),
    }


def _research_updated_at(research_id: int) -> object:
    from app.models import ResearchJob

    with SessionLocal() as session:
        job = session.get(ResearchJob, research_id)
        return job.updated_at if job is not None else None


@router.get("/reports")
def list_reports(
    kind: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> dict[str, Any]:
    statement = select(Report)
    if kind:
        statement = statement.where(Report.kind == kind[:100])
    with SessionLocal() as session:
        total = session.scalar(
            select(func.count()).select_from(statement.subquery())
        ) or 0
        rows = session.scalars(
            statement.order_by(Report.created_at.desc(), Report.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [_report_summary(report) for report in rows],
        }
