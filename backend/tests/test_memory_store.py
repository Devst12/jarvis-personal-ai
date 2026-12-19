from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db import create_database_engine, init_db
from app.memory import store


@pytest.fixture
def memory_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    engine = create_database_engine(tmp_path / "memory-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(store, "SessionLocal", factory)
    yield factory
    engine.dispose()


def test_fts_tracks_add_update_delete_and_recent_list(
    memory_database: sessionmaker[Session],
) -> None:
    item = store.add(
        "preference",
        "Frontend framework",
        "I prefer Next.js for dashboard projects.",
        ["web", "javascript"],
    )

    found = store.search("What framework do I prefer Next.js?", limit=3)
    assert [result.id for result in found] == [item.id]
    assert store.list_recent()[0].title == "Frontend framework"

    updated = store.update(
        item.id,
        "preference",
        "Frontend framework",
        "I prefer React for dashboard projects.",
        ["web", "javascript"],
    )
    assert updated is not None
    assert store.search("Next.js") == []
    assert store.search("React")

    assert store.delete(item.id) is True
    assert store.search("React") == []
    assert store.delete(item.id) is False


def test_memory_kinds_are_restricted(memory_database: sessionmaker[Session]) -> None:
    with pytest.raises(ValueError, match="Memory kind"):
        store.add("secret", "Not a memory kind", "Content.")
