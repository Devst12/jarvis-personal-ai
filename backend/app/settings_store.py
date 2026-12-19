from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.models import Setting
from app.tools.rss import load_feeds

_KEYS = {
    "quiet_hours_start": "dashboard.quiet_hours_start",
    "quiet_hours_end": "dashboard.quiet_hours_end",
    "tool_allowlist": "dashboard.tool_allowlist",
    "feed_enabled": "dashboard.feed_enabled",
}


def _read_values() -> dict[str, Any]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(Setting).where(Setting.key.in_(list(_KEYS.values())))
        ).all()
    values: dict[str, Any] = {}
    for name, key in _KEYS.items():
        row = next((item for item in rows if item.key == key), None)
        if row is not None:
            try:
                values[name] = json.loads(row.value)
            except (ValueError, TypeError):
                continue
    return values


def apply_persisted_settings() -> None:
    values = _read_values()
    if isinstance(values.get("quiet_hours_start"), str):
        settings.quiet_hours_start = values["quiet_hours_start"]
    if isinstance(values.get("quiet_hours_end"), str):
        settings.quiet_hours_end = values["quiet_hours_end"]
    allowlist = values.get("tool_allowlist")
    if isinstance(allowlist, list) and all(isinstance(item, str) for item in allowlist):
        settings.tool_allowlist = list(dict.fromkeys(allowlist))


def save_dashboard_settings(values: dict[str, Any]) -> None:
    with SessionLocal() as session:
        for name, value in values.items():
            key = _KEYS[name]
            row = session.get(Setting, key)
            serialized = json.dumps(value, ensure_ascii=False)
            if row is None:
                session.add(Setting(key=key, value=serialized))
            else:
                row.value = serialized
        session.commit()
    apply_persisted_settings()


def dashboard_values() -> dict[str, Any]:
    values = _read_values()
    feeds = load_feeds()
    overrides = values.get("feed_enabled")
    overrides = overrides if isinstance(overrides, dict) else {}
    return {
        "quiet_hours_start": settings.quiet_hours_start,
        "quiet_hours_end": settings.quiet_hours_end,
        "tool_allowlist": list(settings.tool_allowlist),
        "feed_enabled": {
            feed.name: bool(overrides.get(feed.name, feed.enabled)) for feed in feeds
        },
    }


def disabled_feed_names() -> set[str]:
    enabled = dashboard_values()["feed_enabled"]
    return {name for name, is_enabled in enabled.items() if not is_enabled}
