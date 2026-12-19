import re
from typing import Literal, cast

from sqlalchemy import Engine, select, text

from app.db import SessionLocal
from app.models import MemoryItem

MemoryKind = Literal["preference", "project", "decision", "research", "note"]
_ALLOWED_KINDS = frozenset({"preference", "project", "decision", "research", "note"})


def _kind(value: str) -> MemoryKind:
    if value not in _ALLOWED_KINDS:
        raise ValueError("Memory kind must be preference, project, decision, research, or note.")
    return cast(MemoryKind, value)


def ensure_fts(engine: Engine) -> None:
    with engine.begin() as connection:
        exists = connection.execute(
            text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='memory_items_fts'")
        ).first() is not None
        connection.exec_driver_sql(
            "CREATE VIRTUAL TABLE IF NOT EXISTS memory_items_fts "
            "USING fts5(title, content, tags, content='memory_items', content_rowid='id')"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS memory_items_fts_insert "
            "AFTER INSERT ON memory_items BEGIN "
            "INSERT INTO memory_items_fts(rowid, title, content, tags) "
            "VALUES (new.id, new.title, new.content, new.tags); END"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS memory_items_fts_delete "
            "AFTER DELETE ON memory_items BEGIN "
            "INSERT INTO memory_items_fts(memory_items_fts, rowid, title, content, tags) "
            "VALUES ('delete', old.id, old.title, old.content, old.tags); END"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS memory_items_fts_update "
            "AFTER UPDATE OF title, content, tags ON memory_items BEGIN "
            "INSERT INTO memory_items_fts(memory_items_fts, rowid, title, content, tags) "
            "VALUES ('delete', old.id, old.title, old.content, old.tags); "
            "INSERT INTO memory_items_fts(rowid, title, content, tags) "
            "VALUES (new.id, new.title, new.content, new.tags); END"
        )
        if not exists:
            connection.exec_driver_sql(
                "INSERT INTO memory_items_fts(memory_items_fts) VALUES ('rebuild')"
            )


def add(
    kind: str, title: str, content: str, tags: list[str] | None = None
) -> MemoryItem:
    item = MemoryItem(
        kind=_kind(kind),
        title=title.strip(),
        content=content.strip(),
        tags=tags or [],
    )
    with SessionLocal() as session:
        session.add(item)
        session.commit()
        session.refresh(item)
        return item


def search(
    query: str, limit: int = 5, offset: int = 0, kind: str | None = None
) -> list[MemoryItem]:
    tokens = re.findall(r"[\w]+", query, flags=re.UNICODE)
    if not tokens:
        return []
    fts_query = " OR ".join(chr(34) + token + chr(34) for token in tokens)
    safe_limit = max(1, min(limit, 100))
    with SessionLocal() as session:
        rows = session.execute(
            text(
                "SELECT memory_items_fts.rowid FROM memory_items_fts "
                "JOIN memory_items ON memory_items.id = memory_items_fts.rowid "
                "WHERE memory_items_fts MATCH :query "
                "AND (:kind IS NULL OR memory_items.kind = :kind) "
                "ORDER BY bm25(memory_items_fts) LIMIT :limit OFFSET :offset"
            ),
            {"query": fts_query, "limit": safe_limit, "offset": max(offset, 0), "kind": kind},
        ).all()
        ids = [int(row[0]) for row in rows]
        if not ids:
            return []
        found = {
            item.id: item
            for item in session.scalars(
                select(MemoryItem).where(MemoryItem.id.in_(ids))
            ).all()
        }
        return [found[item_id] for item_id in ids if item_id in found]


def update(
    memory_id: int,
    kind: str,
    title: str,
    content: str,
    tags: list[str] | None = None,
) -> MemoryItem | None:
    with SessionLocal() as session:
        item = session.get(MemoryItem, memory_id)
        if item is None:
            return None
        item.kind = _kind(kind)
        item.title = title.strip()
        item.content = content.strip()
        item.tags = tags or []
        session.commit()
        session.refresh(item)
        return item


def delete(memory_id: int) -> bool:
    with SessionLocal() as session:
        item = session.get(MemoryItem, memory_id)
        if item is None:
            return False
        session.delete(item)
        session.commit()
        return True


def list_recent(
    limit: int = 20, offset: int = 0, kind: str | None = None
) -> list[MemoryItem]:
    safe_limit = max(1, min(limit, 100))
    statement = select(MemoryItem)
    if kind is not None:
        statement = statement.where(MemoryItem.kind == _kind(kind))
    with SessionLocal() as session:
        return list(
            session.scalars(
                statement.order_by(MemoryItem.created_at.desc(), MemoryItem.id.desc())
                .limit(safe_limit)
                .offset(max(offset, 0))
            ).all()
        )
