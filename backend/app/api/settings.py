from __future__ import annotations

from datetime import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.settings_store import dashboard_values, save_dashboard_settings
from app.tools.registry import ToolRegistry
from app.tools.rss import load_feeds

router = APIRouter()


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quiet_hours_start: str | None = Field(default=None, max_length=8)
    quiet_hours_end: str | None = Field(default=None, max_length=8)
    feed_enabled: dict[str, bool] | None = None
    tool_allowlist: list[str] | None = Field(default=None, max_length=100)

    @field_validator("quiet_hours_start", "quiet_hours_end")
    @classmethod
    def validate_clock(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            parsed = time.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("Quiet hours must use HH:MM format.") from exc
        if parsed.tzinfo is not None or len(value) not in {5, 8}:
            raise ValueError("Quiet hours must use HH:MM or HH:MM:SS format.")
        return value


def get_registry(request: Request) -> ToolRegistry:
    return request.app.state.tool_registry


def _snapshot(registry: ToolRegistry) -> dict[str, Any]:
    values = dashboard_values()
    tools = registry.list_tools()
    return {
        "quiet_hours_start": values["quiet_hours_start"],
        "quiet_hours_end": values["quiet_hours_end"],
        "feeds": [
            {
                "name": feed.name,
                "category": feed.category,
                "enabled": values["feed_enabled"][feed.name],
            }
            for feed in load_feeds()
        ],
        "tool_allowlist": values["tool_allowlist"],
        "tools": [
            {"name": item["name"], "description": item["description"], "level": item["level"]}
            for item in tools
        ],
    }


@router.get("/settings")
def get_settings(registry: ToolRegistry = Depends(get_registry)) -> dict[str, Any]:
    return _snapshot(registry)


@router.patch("/settings")
def update_settings(
    payload: SettingsUpdate,
    registry: ToolRegistry = Depends(get_registry),
) -> dict[str, Any]:
    updates = payload.model_dump(exclude_unset=True, exclude_none=True)
    if not updates:
        raise HTTPException(status_code=422, detail="Provide at least one setting.")
    known_feeds = {feed.name for feed in load_feeds()}
    if "feed_enabled" in updates:
        unknown = set(updates["feed_enabled"]) - known_feeds
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown feed name: {sorted(unknown)[0]}",
            )
        current = dashboard_values()["feed_enabled"]
        current.update(updates["feed_enabled"])
        updates["feed_enabled"] = current
    if "tool_allowlist" in updates:
        level_three = {
            item["name"] for item in registry.list_tools() if item["level"] == 3
        }
        invalid = set(updates["tool_allowlist"]) - level_three
        if invalid:
            raise HTTPException(
                status_code=422,
                detail="Only registered level 3 tools can be added to the execute allowlist.",
            )
        updates["tool_allowlist"] = list(dict.fromkeys(updates["tool_allowlist"]))
    save_dashboard_settings(updates)
    return _snapshot(registry)
