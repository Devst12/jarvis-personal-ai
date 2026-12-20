from datetime import date as Date
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, or_, select

from app.agents.news import collect, score_and_summarize
from app.agents.reporting import build_daily_briefing, get_latest_briefing, spoken_script
from app.db import SessionLocal
from app.models import Article, Report

router = APIRouter()


class BriefingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: Date | None = None


def _briefing_summary(report: Report) -> dict[str, object]:
    meta = report.meta or {}
    return {
        "id": report.id,
        "title": report.title,
        "kind": report.kind,
        "created_at": report.created_at,
        "date": meta.get("date"),
        "stats": meta.get("stats", {}),
    }


def _briefing_detail(report: Report) -> dict[str, object]:
    return {
        **_briefing_summary(report),
        "markdown": report.body_markdown,
        "telegram_text": (report.meta or {}).get("telegram_text", ""),
        "file": (report.meta or {}).get("file"),
    }


@router.post("/news/collect")
async def collect_news_endpoint() -> dict[str, object]:
    collected = await collect()
    collected["scoring"] = await score_and_summarize()
    return collected


@router.get("/news")
def list_news(
    category: Literal[
        "ai_tech",
        "programming_oss",
        "world",
        "cybersecurity",
        "nepal",
        "science_space",
        "business",
    ] | None = None,
    q: str | None = Query(default=None, min_length=1, max_length=300),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> dict[str, object]:
    filters = [Article.duplicate_of.is_(None)]
    if category is not None:
        filters.append(Article.category == category)
    if q:
        search = f"%{q}%"
        filters.append(
            or_(
                Article.title.ilike(search),
                Article.summary.ilike(search),
                Article.raw_summary.ilike(search),
            )
        )
    statement = select(Article).where(*filters)
    with SessionLocal() as session:
        total = session.scalar(
            select(func.count()).select_from(statement.subquery())
        ) or 0
        rows = session.scalars(
            statement.order_by(
                Article.importance.desc(),
                Article.score.desc(),
                Article.published_at.desc(),
                Article.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        ).all()
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": article.id,
                "title": article.title,
                "url": article.url,
                "source": article.source,
                "category": article.category,
                "published_at": article.published_at,
                "summary": article.summary or article.raw_summary,
                "importance": article.importance,
                "importance_reason": article.importance_reason,
                "score": article.score,
                "cluster_count": article.cluster_count,
            }
            for article in rows
        ],
    }


@router.post("/briefings/run", status_code=status.HTTP_201_CREATED)
def run_briefing(payload: BriefingRequest | None = None) -> dict[str, object]:
    result = build_daily_briefing(payload.date if payload else None)
    return {
        "id": result.report_id,
        "date": result.briefing_date,
        "markdown": result.markdown,
        "telegram_text": result.telegram_text,
        "stats": result.stats,
        "file": result.file_path,
    }


@router.get("/briefings")
def list_briefings(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> dict[str, object]:
    statement = select(Report).where(Report.kind == "daily_briefing")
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
        "items": [_briefing_summary(report) for report in rows],
    }


@router.get("/briefings/{briefing_id}")
def get_briefing(briefing_id: int) -> dict[str, object]:
    with SessionLocal() as session:
        report = session.scalar(
            select(Report).where(
                Report.id == briefing_id,
                Report.kind == "daily_briefing",
            )
        )
    if report is None:
        raise HTTPException(status_code=404, detail="Briefing not found")
    return _briefing_detail(report)


@router.post("/briefings/spoken")
def spoken_briefing() -> dict[str, object]:
    latest = get_latest_briefing()
    if latest is None:
        raise HTTPException(status_code=404, detail="No briefing yet")
    script = spoken_script(str(latest.get("markdown", "")))
    words = len(script.split())
    return {
        "briefing_id": latest["id"],
        "date": latest.get("date"),
        "script": script,
        "estimated_seconds": max(1, round(words / 150 * 60)),
    }
