from __future__ import annotations

from ipaddress import ip_address
import re
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Monitor, Task
from app.tools.registry import tool

MonitorType = Literal[
    "website_up", "rss_keyword", "page_change", "github_release", "github_activity"
]


class MonitorArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monitor_type: MonitorType
    target: str = Field(min_length=1, max_length=2048)
    keywords: list[str] = Field(default_factory=list, max_length=20)
    check_interval_minutes: int = Field(default=5, ge=1, le=1440)
    major_only: bool = False
    threshold: int = Field(default=1, ge=1, le=100)

    @field_validator("target")
    @classmethod
    def validate_target(cls, value: str) -> str:
        target = value.strip()
        if not target:
            raise ValueError("Monitor target cannot be empty.")
        return target

    @model_validator(mode="after")
    def validate_github_target(self) -> "MonitorArgs":
        if self.monitor_type.startswith("github_") and not re.fullmatch(
            r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}", self.target
        ):
            raise ValueError("GitHub monitor targets must use owner/repository format.")
        return self


class MonitorIdArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monitor_id: int = Field(ge=1)


class EmptyMonitorArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _validate_public_url(value: str) -> None:
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Website monitors require an http or https URL.")
    if parsed.username or parsed.password:
        raise ValueError("Monitor URLs cannot contain credentials.")
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith(".localhost"):
        raise ValueError("Localhost monitor targets are not allowed.")
    try:
        address = ip_address(host)
    except ValueError:
        return
    if not address.is_global:
        raise ValueError("Private or local IP monitor targets are not allowed.")


@tool(
    name="add_monitor",
    description="Add a website_up, rss_keyword, or page_change monitor checked on a schedule.",
    level=2,
    schema=MonitorArgs,
)
def add_monitor(args: MonitorArgs) -> dict[str, Any]:
    if args.monitor_type in {"website_up", "page_change"}:
        _validate_public_url(args.target)
    keywords = args.keywords
    if args.monitor_type == "rss_keyword" and not keywords:
        keywords = [item.strip() for item in args.target.split(",") if item.strip()]
    if args.monitor_type == "rss_keyword" and not keywords:
        raise ValueError("RSS keyword monitors need at least one keyword.")
    params = {
        "keywords": keywords,
        "check_interval_minutes": args.check_interval_minutes,
        "major_only": args.major_only,
        "threshold": args.threshold,
    }
    with SessionLocal() as session:
        monitor = Monitor(
            monitor_type=args.monitor_type,
            target=args.target,
            params=params,
            last_state={},
            enabled=True,
        )
        session.add(monitor)
        session.flush()
        task = Task(
            name=f"Monitor: {args.monitor_type} {args.target[:120]}",
            kind="monitor",
            schedule=f"interval: minutes={args.check_interval_minutes}",
            enabled=True,
            catch_up=False,
            params={"monitor_id": monitor.id},
        )
        session.add(task)
        session.commit()
        return {"id": monitor.id, "task_id": task.id, "type": monitor.monitor_type, "target": monitor.target}


@tool(
    name="list_monitors",
    description="List configured monitors and their latest check state.",
    level=1,
    schema=EmptyMonitorArgs,
)
def list_monitors(_args: EmptyMonitorArgs) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        monitors = session.scalars(select(Monitor).order_by(Monitor.id.asc())).all()
        scheduled_tasks = session.scalars(
            select(Task).where(Task.kind == "monitor")
        ).all()
        task_by_monitor = {
            int((task.params or {}).get("monitor_id", 0)): task.id
            for task in scheduled_tasks
        }
        return [
            {
                "id": item.id,
                "type": item.monitor_type,
                "target": item.target,
                "enabled": item.enabled,
                "last_state": item.last_state,
                "last_checked": item.last_checked,
                "task_id": task_by_monitor.get(item.id),
            }
            for item in monitors
        ]


@tool(
    name="remove_monitor",
    description="Remove a configured monitor and its scheduled task by monitor id.",
    level=2,
    schema=MonitorIdArgs,
)
def remove_monitor(args: MonitorIdArgs) -> dict[str, Any]:
    with SessionLocal() as session:
        monitor = session.get(Monitor, args.monitor_id)
        if monitor is None:
            raise ValueError("Monitor was not found.")
        task = next(
            (
                task
                for task in session.scalars(
                    select(Task).where(Task.kind == "monitor")
                ).all()
                if (task.params or {}).get("monitor_id") == monitor.id
            ),
            None,
        )
        task_id = task.id if task is not None else 0
        if task is not None:
            session.delete(task)
        session.delete(monitor)
        session.commit()
        return {"id": args.monitor_id, "task_id": task_id, "removed": True}
