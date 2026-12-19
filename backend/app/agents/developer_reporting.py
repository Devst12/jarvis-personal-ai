from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.agents.developer import find_projects
from app.brain.llm import LLMClient
from app.config import PROJECT_ROOT, settings
from app.db import SessionLocal
from app.models import MemoryItem, Monitor, Report
from app.tools.registry import ToolRegistry, create_default_registry

logger = logging.getLogger(__name__)
DEFAULT_DEVELOPER_GOALS = ("AI agents", "Python developer tools", "React", "Next.js")


class ReportToolRegistry(Protocol):
    async def run_tool(
        self, name: str, args: dict[str, Any], actor: str
    ) -> dict[str, Any]: ...


def _developer_goals() -> list[str]:
    with SessionLocal() as session:
        preferences = session.scalars(
            select(MemoryItem).where(MemoryItem.kind == "preference")
        ).all()
        goals: list[str] = []
        for preference in preferences:
            tags = {str(tag).casefold() for tag in (preference.tags or [])}
            if not tags.intersection({"developer_goal", "developer_goals", "github_interest"}):
                continue
            content_lines = [line.strip(" -*\t") for line in preference.content.splitlines()]
            goals.extend(line[:300] for line in content_lines if line)
        return list(dict.fromkeys(goals)) or list(DEFAULT_DEVELOPER_GOALS)


def _previously_recommended() -> set[str]:
    with SessionLocal() as session:
        reports = session.scalars(
            select(Report).where(Report.kind == "developer_discovery")
        ).all()
        return {
            str(repository).casefold()
            for report in reports
            for repository in (report.meta or {}).get("recommended_repositories", [])
        }


def _write_report(title: str, kind: str, markdown: str, metadata: dict[str, Any]) -> dict[str, Any]:
    today = datetime.now(ZoneInfo(settings.timezone)).date().isoformat()
    slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:50] or kind
    report_path = settings.data_dir / "reports" / f"{slug}-{today}.md"
    suffix = 1
    while report_path.exists():
        suffix += 1
        report_path = settings.data_dir / "reports" / f"{slug}-{today}-{suffix}.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(markdown, encoding="utf-8")
    try:
        relative_path = report_path.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        relative_path = report_path.name
    metadata["file"] = relative_path
    with SessionLocal() as session:
        report = Report(
            title=title,
            kind=kind,
            body_markdown=markdown,
            created_at=datetime.now(timezone.utc),
            meta=metadata,
        )
        session.add(report)
        session.commit()
        report_id = report.id
    return {
        "report_id": report_id,
        "title": title,
        "file": relative_path,
        "summary": markdown[:700],
    }


async def build_developer_discovery_report(
    llm_client: LLMClient | None = None,
    tool_registry: ReportToolRegistry | None = None,
) -> dict[str, Any]:
    client = llm_client or LLMClient()
    registry = tool_registry or create_default_registry()
    excluded = _previously_recommended()
    projects: list[dict[str, Any]] = []
    goals = _developer_goals()
    for goal in goals:
        result = await find_projects(
            goal,
            count=3,
            llm_client=client,
            tool_registry=registry,
            excluded_repositories=excluded,
        )
        for project in result.get("items", []):
            name = str(project.get("name") or "").casefold()
            if name and name not in excluded:
                excluded.add(name)
                projects.append(project)
    lines = [
        "# New developer tools worth a look",
        "",
        f"Generated: {datetime.now(ZoneInfo(settings.timezone)):%Y-%m-%d %H:%M %Z}",
        "",
        "Stars are a popularity signal, not a measure of software quality.",
        "",
    ]
    for project in projects:
        lines.extend(
            [
                f"## {project['name']} — score {project['score']}/100",
                f"Purpose: {project['purpose']}",
                f"Stars: {project['stars']} | Last push: {project['last_push']} | License: {project['license']}",
                f"Link: {project['url']}",
                *[f"- {line}" for line in project.get("verdict", [])],
                "",
            ]
        )
    if not projects:
        lines.append("No new qualifying repositories were found for the saved developer goals.")
    markdown = "\n".join(lines).rstrip() + "\n"
    saved = _write_report(
        "New developer tools worth a look",
        "developer_discovery",
        markdown,
        {
            "goals": goals,
            "recommended_repositories": [str(project["name"]) for project in projects],
        },
    )
    return {
        **saved,
        "summary": f"New developer tools report #{saved['report_id']} has {len(projects)} project(s).",
        "notification": {
            "priority": "normal",
            "title": saved["title"],
            "body": f"{len(projects)} new developer project(s) were reviewed. Report: {saved['file']}",
        },
    }


async def build_framework_updates_report(
    tool_registry: ReportToolRegistry | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    registry = tool_registry or create_default_registry()
    current = now or datetime.now(timezone.utc)
    since = current - timedelta(days=7)
    with SessionLocal() as session:
        monitors = session.scalars(
            select(Monitor)
            .where(
                Monitor.enabled.is_(True),
                Monitor.monitor_type.in_(["github_release", "github_activity"]),
            )
            .order_by(Monitor.target.asc())
        ).all()
        repositories = list(dict.fromkeys(monitor.target for monitor in monitors))
    lines = ["# Watched framework updates", "", f"Window: {since:%Y-%m-%d} to {current:%Y-%m-%d}", ""]
    changed_repositories: list[str] = []
    for repository in repositories:
        lines.extend([f"## {repository}", ""])
        release_result = await registry.run_tool(
            "github_latest_release",
            {"repository": repository, "refresh": True},
            actor="developer_report_agent",
        )
        release_data = _tool_data(release_result)
        release = release_data.get("release")
        if isinstance(release, dict) and release.get("tag_name"):
            lines.append(
                f"- Latest release: [{release.get('tag_name')}]({release.get('url') or ''})"
            )
        activity_result = await registry.run_tool(
            "github_activity",
            {
                "repository": repository,
                "since": since.isoformat(timespec="seconds").replace("+00:00", "Z"),
            },
            actor="developer_report_agent",
        )
        activity = _tool_data(activity_result)
        events = [
            *[item for item in activity.get("commits", []) if isinstance(item, dict)],
            *[item for item in activity.get("issues", []) if isinstance(item, dict)],
        ]
        if events:
            changed_repositories.append(repository)
            for event in events[:10]:
                text = event.get("message") or event.get("title") or "Repository activity"
                lines.append(f"- {text} ({event.get('url') or ''})")
        else:
            lines.append("- No commit or issue updates were found in this period.")
        lines.append("")
    if not repositories:
        lines.append("No GitHub repositories are on the watch list.")
    saved = _write_report(
        "Weekly framework updates",
        "framework_updates",
        "\n".join(lines).rstrip() + "\n",
        {"repositories": repositories, "since": since.isoformat()},
    )
    return {
        **saved,
        "summary": f"Framework updates report #{saved['report_id']} covers {len(repositories)} watched repository/repositories.",
        "notification": {
            "priority": "normal",
            "title": saved["title"],
            "body": f"Weekly updates for {len(repositories)} watched repository/repositories ({len(changed_repositories)} with activity). Report: {saved['file']}",
        },
    }


def _tool_data(result: dict[str, Any]) -> dict[str, Any]:
    data = result.get("data")
    if not result.get("ok") or not isinstance(data, dict) or not data.get("ok"):
        error = data.get("error") if isinstance(data, dict) else None
        raise RuntimeError(str(error or "Registered GitHub report tool failed."))
    return data
