import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.config import PROJECT_ROOT, settings
from app.db import SessionLocal
from app.models import Article, CrawledPage, Monitor, Report

MAX_PER_CATEGORY = 5
TELEGRAM_MAX_LENGTH = 3500


@dataclass(frozen=True)
class BriefingResult:
    report_id: int
    briefing_date: date
    markdown: str
    telegram_text: str
    stats: dict[str, int]
    file_path: str


def _date_bounds(target_date: date) -> tuple[datetime, datetime]:
    zone = ZoneInfo(settings.timezone)
    start = datetime.combine(target_date, time.min, tzinfo=zone).astimezone(timezone.utc)
    end = (datetime.combine(target_date, time.min, tzinfo=zone) + timedelta(days=1)).astimezone(timezone.utc)
    return start, end


def _as_local(value: datetime, zone: ZoneInfo) -> datetime:
    utc_value = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
    return utc_value.astimezone(zone)


def _article_summary(article: Article) -> str:
    value = article.summary or article.raw_summary or article.title
    return " ".join(value.split())[:300]


def _article_line(article: Article, zone: ZoneInfo) -> str:
    title = " ".join(article.title.split())
    published = _as_local(article.published_at or article.fetched_at, zone)
    summary = _article_summary(article)
    importance = f"Importance {article.importance}/5 · " if article.importance else ""
    return (
        f"- [{title}]({article.url or ''}) — {importance}{summary} "
        f"({published:%Y-%m-%d %H:%M}, {article.source or 'Unknown source'})"
    )


def _telegram_text(
    target_date: date,
    top_articles: list[Article],
    grouped: dict[str, list[Article]],
    zone: ZoneInfo,
    watched_repos: list[dict[str, str]],
    crawled_pages: list[CrawledPage],
) -> str:
    lines = [f"JARVIS Briefing · {target_date.isoformat()}", "", "Top 3 today"]
    lines.extend(_article_line(article, zone) for article in top_articles)
    for category, articles in sorted(grouped.items()):
        lines.extend(["", category.replace("_", " ").title()])
        lines.extend(_article_line(article, zone) for article in articles)
    lines.extend(["", "Watched repos"])
    lines.extend(
        f"- {item['repository']}: {item['status']}"
        for item in watched_repos
    )
    if not watched_repos:
        lines.append("- No repositories are being watched.")
    lines.extend(["", "Crawled page summaries"])
    lines.extend(
        f"- [{page.title}]({page.url}): {' '.join((page.summary or '').split())}"
        for page in crawled_pages
    )
    if not crawled_pages:
        lines.append("- No idle summaries saved today.")

    accepted: list[str] = []
    for line in lines:
        candidate = "\n".join([*accepted, line])
        if len(candidate) <= TELEGRAM_MAX_LENGTH:
            accepted.append(line)
    return "\n".join(accepted)


def build_daily_briefing(target_date: date | None = None) -> BriefingResult:
    zone = ZoneInfo(settings.timezone)
    briefing_date = target_date or datetime.now(zone).date()
    start, end = _date_bounds(briefing_date)
    day_filter = func.coalesce(Article.published_at, Article.fetched_at)
    with SessionLocal() as session:
        rows = session.scalars(
            select(Article)
            .where(day_filter >= start, day_filter < end)
            .order_by(Article.importance.desc(), Article.score.desc(), day_filter.desc())
        ).all()
        canonical_rows = [article for article in rows if article.duplicate_of is None]
        grouped_all: dict[str, list[Article]] = {}
        for article in canonical_rows:
            grouped_all.setdefault(article.category, []).append(article)
        grouped = {
            category: articles[:MAX_PER_CATEGORY]
            for category, articles in grouped_all.items()
        }
        monitors = session.scalars(
            select(Monitor)
            .where(
                Monitor.enabled.is_(True),
                Monitor.monitor_type.in_(["github_release", "github_activity"]),
            )
            .order_by(Monitor.target.asc(), Monitor.monitor_type.asc())
        ).all()
        watched_repos = [
            {
                "repository": monitor.target,
                "status": (
                    f"latest release {monitor.last_state.get('tag')}"
                    if monitor.monitor_type == "github_release" and monitor.last_state.get("tag")
                    else "release and activity monitoring"
                ),
            }
            for monitor in monitors
        ]
        crawled_pages = session.scalars(
            select(CrawledPage)
            .where(
                CrawledPage.summarized_at >= start,
                CrawledPage.summarized_at < end,
                CrawledPage.summary.is_not(None),
            )
            .order_by(CrawledPage.summarized_at.desc(), CrawledPage.id.desc())
        ).all()
        top_articles = sorted(
            (article for articles in grouped.values() for article in articles),
            key=lambda article: (
                article.importance or 0,
                article.score or 0.0,
                _as_local(article.published_at or article.fetched_at, zone),
            ),
            reverse=True,
        )[:3]

        fetched_filter = Article.fetched_at >= start, Article.fetched_at < end
        stats = {
            "articles_collected": session.scalar(
                select(func.count(Article.id)).where(*fetched_filter)
            ) or 0,
            "duplicates_removed": session.scalar(
                select(func.count(Article.id)).where(
                    *fetched_filter, Article.duplicate_of.is_not(None)
                )
            ) or 0,
            "items_scored": session.scalar(
                select(func.count(Article.id)).where(
                    *fetched_filter, Article.importance.is_not(None)
                )
            ) or 0,
            "crawled_pages_summarized": len(crawled_pages),
        }

        generated_at = datetime.now(timezone.utc)
        markdown_lines = [
            f"# JARVIS Daily Briefing — {briefing_date.isoformat()}",
            f"Generated: {_as_local(generated_at, zone):%Y-%m-%d %H:%M %Z}",
            "",
            "## Top 3 today",
        ]
        if top_articles:
            markdown_lines.extend(_article_line(article, zone) for article in top_articles)
        else:
            markdown_lines.append("No articles were published for this date.")
        for category, articles in sorted(grouped.items()):
            markdown_lines.extend(["", f"## {category.replace('_', ' ').title()}"])
            markdown_lines.extend(_article_line(article, zone) for article in articles)
        markdown_lines.extend(["", "## Watched repos"])
        markdown_lines.extend(
            f"- {item['repository']}: {item['status']}"
            for item in watched_repos
        )
        if not watched_repos:
            markdown_lines.append("No repositories are being watched.")
        markdown_lines.extend(["", "## Crawled page summaries"])
        if crawled_pages:
            markdown_lines.extend(
                f"- [{page.title}]({page.url}) — {' '.join((page.summary or '').split())} "
                f"(fetched {_as_local(page.fetched_at, zone):%Y-%m-%d %H:%M})"
                for page in crawled_pages
            )
        else:
            markdown_lines.append("No idle summaries were saved today.")
        markdown_lines.extend(
            [
                "",
                "## Collection stats",
                f"- Articles collected: {stats['articles_collected']}",
                f"- Duplicate articles linked: {stats['duplicates_removed']}",
                f"- Items scored: {stats['items_scored']}",
            ]
        )
        markdown = "\n".join(markdown_lines).strip() + "\n"
        telegram = _telegram_text(
            briefing_date,
            top_articles,
            grouped,
            zone,
            watched_repos,
            crawled_pages,
        )
        report_path = settings.data_dir / "reports" / f"briefing-{briefing_date.isoformat()}.md"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(markdown, encoding="utf-8")
        try:
            relative_path = report_path.relative_to(PROJECT_ROOT).as_posix()
        except ValueError:
            relative_path = report_path.name

        report = Report(
            title=f"Daily briefing {briefing_date.isoformat()}",
            kind="daily_briefing",
            body_markdown=markdown,
            created_at=generated_at,
            meta={
                "date": briefing_date.isoformat(),
                "telegram_text": telegram,
                "stats": stats,
                "file": relative_path,
            },
        )
        session.add(report)
        session.commit()
        return BriefingResult(
            report_id=report.id,
            briefing_date=briefing_date,
            markdown=markdown,
            telegram_text=telegram,
            stats={key: int(value) for key, value in stats.items()},
            file_path=relative_path,
        )


_LINK_PATTERN = re.compile(r"\[([^\]]+)\]\([^)]*\)")


def _spoken_inline(text: str) -> str:
    text = _LINK_PATTERN.sub(r"\1", text)
    text = text.replace("**", "").replace("*", "").replace("`", "")
    return " ".join(text.split())


def spoken_script(markdown: str, max_words: int = 220) -> str:
    parts: list[str] = ["Here is your latest JARVIS briefing."]
    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("## "):
            heading = _spoken_inline(line[3:]).rstrip(".")
            if heading.lower().startswith("collection stats"):
                continue
            parts.append(f"{heading}.")
            continue
        if line.startswith("# "):
            continue
        if line.startswith("- "):
            content = _spoken_inline(line[2:]).rstrip(".")
            lowered = content.lower()
            if lowered.startswith(
                ("articles collected", "duplicate articles linked", "items scored")
            ):
                continue
            if content:
                parts.append(content)
            continue
        if line.lower().startswith("generated:"):
            continue
        content = _spoken_inline(line).rstrip(".")
        if content:
            parts.append(content)
    script = " ".join(parts)
    words = script.split()
    if len(words) > max_words:
        words = words[:max_words]
        script = " ".join(words) + " The full briefing is available in the dashboard."
    return re.sub(r"\s+", " ", script).strip()


def get_latest_briefing() -> dict[str, Any] | None:
    with SessionLocal() as session:
        report = session.scalar(
            select(Report)
            .where(Report.kind == "daily_briefing")
            .order_by(Report.created_at.desc(), Report.id.desc())
            .limit(1)
        )
        if report is None:
            return None
        return {
            "id": report.id,
            "title": report.title,
            "created_at": report.created_at,
            "markdown": report.body_markdown,
            "telegram_text": (report.meta or {}).get("telegram_text", ""),
            "stats": (report.meta or {}).get("stats", {}),
        }
