from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.db import SessionLocal
from app.models import PageCache

CACHE_TTL = timedelta(hours=24)


@dataclass(frozen=True)
class CachedPageText:
    text: str
    fetched_at: datetime


def get_cached_page(url: str, now: datetime | None = None) -> CachedPageText | None:
    current_time = now or datetime.now(timezone.utc)
    with SessionLocal() as session:
        cached = session.scalar(
            select(PageCache).where(
                PageCache.url == url,
                PageCache.expires_at > current_time,
            )
        )
        if cached is not None:
            return CachedPageText(cached.text, cached.fetched_at)
        expired = session.scalar(select(PageCache).where(PageCache.url == url))
        if expired is not None:
            session.delete(expired)
            session.commit()
    return None


def store_cached_page(
    url: str,
    text: str,
    now: datetime | None = None,
) -> CachedPageText:
    fetched_at = now or datetime.now(timezone.utc)
    with SessionLocal() as session:
        cached = session.scalar(select(PageCache).where(PageCache.url == url))
        if cached is None:
            cached = PageCache(url=url, text=text, fetched_at=fetched_at)
            session.add(cached)
        else:
            cached.text = text
            cached.fetched_at = fetched_at
        cached.expires_at = fetched_at + CACHE_TTL
        session.commit()
    return CachedPageText(text, fetched_at)
