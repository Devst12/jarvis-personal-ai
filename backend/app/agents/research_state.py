from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Report, ResearchJob


@dataclass(frozen=True)
class ResearchJobState:
    id: int
    topic: str
    depth: str
    status: str
    stage: str
    progress: int
    objective: str | None
    sub_questions: list[str]
    searches: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    claims: list[dict[str, Any]]
    comparison: dict[str, Any] | None
    limit_notes: list[str]
    llm_calls: int
    pages_fetched: int
    report_id: int | None
    previous_report_id: int | None
    error: str | None


def _snapshot(job: ResearchJob) -> ResearchJobState:
    return ResearchJobState(
        id=job.id,
        topic=job.topic,
        depth=job.depth,
        status=job.status,
        stage=job.stage,
        progress=job.progress,
        objective=job.objective,
        sub_questions=list(job.sub_questions or []),
        searches=list(job.searches or []),
        sources=list(job.sources or []),
        claims=list(job.claims or []),
        comparison=dict(job.comparison) if job.comparison else None,
        limit_notes=list(job.limit_notes or []),
        llm_calls=job.llm_calls,
        pages_fetched=job.pages_fetched,
        report_id=job.report_id,
        previous_report_id=job.previous_report_id,
        error=job.error,
    )


def create_research_job(
    topic: str, depth: str, previous_report_id: int | None = None
) -> int:
    with SessionLocal() as session:
        previous = None
        if previous_report_id is not None:
            previous = session.get(Report, previous_report_id)
            if previous is None or previous.kind != "research":
                raise LookupError("Previous research report was not found.")
        claims = list((previous.meta or {}).get("claims", [])) if previous else []
        sources = list((previous.meta or {}).get("sources", [])) if previous else []
        reused_sources = [
            {
                **source,
                "fetch_status": "fetched",
                "claims_extracted": True,
                "reused_from_report": previous_report_id,
            }
            for source in sources
            if isinstance(source, dict)
        ]
        job = ResearchJob(
            topic=topic,
            depth=depth,
            previous_report_id=previous_report_id,
            claims=claims,
            sources=reused_sources,
        )
        session.add(job)
        session.commit()
        return job.id


def load_research_job(job_id: int) -> ResearchJobState | None:
    with SessionLocal() as session:
        job = session.get(ResearchJob, job_id)
        return _snapshot(job) if job is not None else None


def update_research_job(job_id: int, **values: Any) -> None:
    allowed = {
        "status", "stage", "progress", "objective", "sub_questions", "searches",
        "sources", "claims", "comparison", "limit_notes", "llm_calls",
        "pages_fetched", "report_id", "error",
        "previous_report_id",
    }
    if values.keys() - allowed:
        raise ValueError("Unsupported research job field.")
    with SessionLocal() as session:
        job = session.get(ResearchJob, job_id)
        if job is None:
            raise LookupError("Research job was not found.")
        for name, value in values.items():
            setattr(job, name, value)
        job.updated_at = datetime.now(timezone.utc)
        session.commit()


def pending_research_job_ids() -> list[int]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(ResearchJob.id)
            .where(ResearchJob.status.in_(["queued", "running", "interrupted"]))
            .order_by(ResearchJob.id.asc())
        ).all()
        return list(rows)
