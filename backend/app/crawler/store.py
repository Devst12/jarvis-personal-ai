from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import Engine, select, text

from app.db import SessionLocal
from app.models import CrawledPage


def ensure_fts(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE VIRTUAL TABLE IF NOT EXISTS crawled_pages_fts "
            "USING fts5(title, text, content='crawled_pages', content_rowid='id')"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS crawled_pages_fts_insert AFTER INSERT ON crawled_pages BEGIN "
            "INSERT INTO crawled_pages_fts(rowid,title,text) VALUES(new.id,new.title,new.text); END"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS crawled_pages_fts_delete AFTER DELETE ON crawled_pages BEGIN "
            "INSERT INTO crawled_pages_fts(crawled_pages_fts,rowid,title,text) "
            "VALUES('delete',old.id,old.title,old.text); END"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS crawled_pages_fts_update AFTER UPDATE OF title,text ON crawled_pages BEGIN "
            "INSERT INTO crawled_pages_fts(crawled_pages_fts,rowid,title,text) "
            "VALUES('delete',old.id,old.title,old.text); "
            "INSERT INTO crawled_pages_fts(rowid,title,text) VALUES(new.id,new.title,new.text); END"
        )


def known_fingerprint(url: str) -> str | None:
    with SessionLocal() as session:
        row = session.scalar(select(CrawledPage).where(CrawledPage.url == url))
        return row.source_fingerprint if row else None


def save_page(url: str, title: str, body: str, fingerprint: str) -> None:
    with SessionLocal() as session:
        page = session.scalar(select(CrawledPage).where(CrawledPage.url == url))
        if page is None:
            page = CrawledPage(url=url, title=title[:500], text=body, source_fingerprint=fingerprint)
            session.add(page)
        else:
            page.title = title[:500]
            page.text = body
            page.fetched_at = datetime.now(timezone.utc)
            page.source_fingerprint = fingerprint
        session.commit()


def search_pages(query: str, limit: int = 10) -> list[CrawledPage]:
    tokens = re.findall(r"[\w]+", query, flags=re.UNICODE)
    if not tokens:
        return []
    fts_query = " OR ".join(f'"{token}"' for token in tokens)
    safe_limit = max(1, min(limit, 100))
    with SessionLocal() as session:
        ids = session.execute(
            text(
                "SELECT rowid FROM crawled_pages_fts WHERE crawled_pages_fts MATCH :query "
                "ORDER BY bm25(crawled_pages_fts) LIMIT :limit"
            ),
            {"query": fts_query, "limit": safe_limit},
        ).scalars().all()
        found = {page.id: page for page in session.scalars(
            select(CrawledPage).where(CrawledPage.id.in_(ids))
        ).all()} if ids else {}
        return [found[int(page_id)] for page_id in ids if int(page_id) in found]


def delete_old_pages(now: datetime | None = None) -> int:
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=30)
    with SessionLocal() as session:
        pages = session.scalars(select(CrawledPage).where(CrawledPage.fetched_at < cutoff)).all()
        count = len(pages)
        for page in pages:
            session.delete(page)
        session.commit()
        return count
