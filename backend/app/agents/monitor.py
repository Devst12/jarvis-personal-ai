from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import trafilatura
from sqlalchemy import or_, select

from app.config import outbound_http_slot, settings
from app.db import SessionLocal
from app.models import Article, Monitor

logger = logging.getLogger(__name__)
MAX_PAGE_BYTES = 2_000_000
MAX_PAGE_TEXT = 200_000
MAX_ALERT_ARTICLES = 10


@dataclass(frozen=True)
class HttpResult:
    status_code: int
    body: bytes
    response_ms: int


async def _request(
    url: str, transport: httpx.AsyncBaseTransport | None, read_body: bool
) -> tuple[HttpResult | None, str | None]:
    last_error = "HTTP request failed."
    for attempt in range(3):
        started = time.monotonic()
        try:
            async with outbound_http_slot():
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(15.0),
                    limits=httpx.Limits(max_connections=5, max_keepalive_connections=5),
                    follow_redirects=True,
                    transport=transport,
                    headers={"User-Agent": "JARVIS-monitor/1.0"},
                ) as client:
                    async with client.stream("GET", url) as response:
                        content = bytearray()
                        if read_body:
                            async for chunk in response.aiter_bytes():
                                content.extend(chunk)
                                if len(content) > MAX_PAGE_BYTES:
                                    return None, "Page exceeded the 2 MB monitor limit."
                        result = HttpResult(
                            status_code=response.status_code,
                            body=bytes(content),
                            response_ms=max(0, int((time.monotonic() - started) * 1000)),
                        )
            if result.status_code < 500 or attempt == 2:
                return result, None
            last_error = f"Server returned HTTP {result.status_code}."
        except httpx.HTTPError as exc:
            last_error = f"Network request failed ({type(exc).__name__})."
            if attempt == 2:
                break
        await asyncio.sleep(0.2 * (2**attempt))
    return None, last_error


def _load_monitor(monitor_id: int) -> Monitor | None:
    with SessionLocal() as session:
        monitor = session.get(Monitor, monitor_id)
        if monitor is None:
            return None
        session.expunge(monitor)
        return monitor


def _save_monitor_state(
    monitor_id: int, state: dict[str, Any], checked_at: datetime
) -> None:
    with SessionLocal() as session:
        monitor = session.get(Monitor, monitor_id)
        if monitor is not None:
            monitor.last_state = state
            monitor.last_checked = checked_at
            session.commit()


def _result(
    changed: bool,
    summary: str,
    alerts: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    return {"changed": changed, "summary": summary, "alerts": alerts or []}


async def _check_website(
    monitor: Monitor,
    transport: httpx.AsyncBaseTransport | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    previous = dict(monitor.last_state or {})
    previous_status = previous.get("state", "unknown")
    failures = int(previous.get("consecutive_failures", 0))
    response, error = await _request(monitor.target, transport, read_body=False)
    checked_at = datetime.now(timezone.utc)

    if response is None or response.status_code >= 400:
        failures += 1
        state = "down" if failures >= 2 else previous_status
        alerts: list[dict[str, str]] = []
        if state == "down" and previous_status != "down":
            detail = error or f"HTTP {response.status_code}"
            alerts.append(
                {
                    "priority": "high",
                    "title": f"Website down: {monitor.target}",
                    "body": f"The monitor failed twice in a row. Latest result: {detail}",
                }
            )
        last_state = {"state": state, "consecutive_failures": failures}
        summary = f"{monitor.target} failed ({failures} consecutive check(s))."
        return last_state, _result(state != previous_status, summary, alerts)

    recovered = previous_status == "down"
    last_state = {
        "state": "up",
        "consecutive_failures": 0,
        "status_code": response.status_code,
        "response_ms": response.response_ms,
    }
    alerts = (
        [
            {
                "priority": "normal",
                "title": f"Website recovered: {monitor.target}",
                "body": f"The site is responding again with HTTP {response.status_code}.",
            }
        ]
        if recovered
        else []
    )
    return last_state, _result(
        recovered,
        f"{monitor.target} is up: HTTP {response.status_code} in {response.response_ms} ms.",
        alerts,
    )


async def _check_page_change(
    monitor: Monitor,
    transport: httpx.AsyncBaseTransport | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    response, error = await _request(monitor.target, transport, read_body=True)
    if response is None or response.status_code >= 400:
        return dict(monitor.last_state or {}), _result(
            False,
            f"Could not check page {monitor.target}: {error or f'HTTP {response.status_code}'}",
        )
    extracted = trafilatura.extract(response.body.decode("utf-8", errors="replace"))
    if not extracted:
        return dict(monitor.last_state or {}), _result(
            False, f"No readable page text was found at {monitor.target}."
        )
    page_text = " ".join(extracted.split())[:MAX_PAGE_TEXT]
    digest = hashlib.sha256(page_text.encode("utf-8")).hexdigest()
    old_digest = (monitor.last_state or {}).get("sha256")
    state = {"sha256": digest, "text_length": len(page_text)}
    if old_digest and old_digest != digest:
        alert = {
            "priority": "normal",
            "title": f"Page changed: {monitor.target}",
            "body": f"Extracted page text changed at {monitor.target}.",
        }
        return state, _result(True, alert["body"], [alert])
    changed = old_digest != digest
    return state, _result(changed, f"Page baseline {'saved' if changed else 'unchanged'}: {monitor.target}.")


def _check_rss_keyword(monitor: Monitor, checked_at: datetime) -> tuple[dict[str, Any], dict[str, Any]]:
    raw_keywords = (monitor.params or {}).get("keywords") or monitor.target.split(",")
    keywords = [str(value).strip() for value in raw_keywords if str(value).strip()]
    if not keywords:
        return dict(monitor.last_state or {}), _result(False, "RSS monitor has no keywords.")
    last_checked = monitor.last_checked
    if last_checked is None:
        last_checked = checked_at - timedelta(hours=1)
    elif last_checked.tzinfo is None:
        last_checked = last_checked.replace(tzinfo=timezone.utc)
    clauses = []
    for keyword in keywords:
        pattern = f"%{keyword}%"
        clauses.extend(
            [Article.title.ilike(pattern), Article.summary.ilike(pattern), Article.raw_summary.ilike(pattern)]
        )
    with SessionLocal() as session:
        articles = session.scalars(
            select(Article)
            .where(Article.fetched_at > last_checked, Article.duplicate_of.is_(None), or_(*clauses))
            .order_by(Article.fetched_at.asc(), Article.id.asc())
            .limit(MAX_ALERT_ARTICLES)
        ).all()
        items = [
            {"title": item.title, "url": item.url or "", "source": item.source or ""}
            for item in articles
        ]
    state = {
        "keywords": keywords,
        "last_match_id": articles[-1].id if articles else (monitor.last_state or {}).get("last_match_id"),
    }
    if not items:
        return state, _result(False, "No new RSS items matched the monitored keywords.")
    lines = [f"- {item['title']} ({item['source']}) {item['url']}" for item in items]
    alert = {
        "priority": "normal",
        "title": f"RSS keyword match: {', '.join(keywords[:5])}",
        "body": "New feed items matched:\n" + "\n".join(lines),
    }
    return state, _result(True, f"Found {len(items)} new RSS keyword match(es).", [alert])


async def check_monitor(
    monitor_id: int,
    transport: httpx.AsyncBaseTransport | None = None,
    tool_registry: Any | None = None,
    llm_client: Any | None = None,
) -> dict[str, Any]:
    monitor = _load_monitor(monitor_id)
    if monitor is None:
        return _result(False, "Monitor no longer exists.")
    if not monitor.enabled:
        return _result(False, f"Monitor {monitor_id} is disabled.")
    checked_at = datetime.now(timezone.utc)
    if monitor.monitor_type == "website_up":
        state, result = await _check_website(monitor, transport)
    elif monitor.monitor_type == "page_change":
        state, result = await _check_page_change(monitor, transport)
    elif monitor.monitor_type == "rss_keyword":
        state, result = _check_rss_keyword(monitor, checked_at)
    elif monitor.monitor_type in {"github_release", "github_activity"}:
        from app.agents.github_monitor import check_github_monitor

        state, result = await check_github_monitor(
            monitor,
            registry=tool_registry,
            llm_client=llm_client,
            now=checked_at,
        )
    else:
        return _result(False, f"Unknown monitor type: {monitor.monitor_type}.")
    _save_monitor_state(monitor_id, state, checked_at)
    logger.info(
        "monitor checked: id=%d type=%s changed=%s",
        monitor_id,
        monitor.monitor_type,
        result["changed"],
    )
    return result
