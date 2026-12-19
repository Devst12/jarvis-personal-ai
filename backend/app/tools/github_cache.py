from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from app.db import SessionLocal
from app.models import GitHubCache

CACHE_TTL = timedelta(hours=1)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


@dataclass(frozen=True)
class CachedGitHubResponse:
    status_code: int
    payload: Any
    link_header: str | None


def get_cached_response(
    cache_key: str, now: datetime | None = None
) -> CachedGitHubResponse | None:
    current_time = _utc(now or datetime.now(timezone.utc))
    with SessionLocal() as session:
        cached = session.get(GitHubCache, cache_key)
        if cached is None:
            return None
        if _utc(cached.expires_at) <= current_time:
            session.delete(cached)
            session.commit()
            return None
        return CachedGitHubResponse(
            cached.status_code, cached.payload, cached.link_header
        )


def store_response(
    cache_key: str,
    status_code: int,
    payload: Any,
    link_header: str | None,
    now: datetime | None = None,
) -> None:
    cached_at = _utc(now or datetime.now(timezone.utc))
    with SessionLocal() as session:
        cached = session.get(GitHubCache, cache_key)
        if cached is None:
            cached = GitHubCache(cache_key=cache_key)
            session.add(cached)
        cached.status_code = status_code
        cached.payload = payload
        cached.link_header = link_header
        cached.cached_at = cached_at
        cached.expires_at = cached_at + CACHE_TTL
        session.commit()
