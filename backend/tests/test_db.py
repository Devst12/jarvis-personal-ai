from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import create_database_engine, init_db
from app.models import Task, TaskRun


def test_task_and_task_run_round_trip(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "jarvis-test.db")
    init_db(engine)
    try:
        with Session(engine) as session:
            task = Task(name="Daily check", kind="test", params={"limit": 2})
            session.add(task)
            session.flush()
            run = TaskRun(
                task_id=task.id,
                status="completed",
                started_at=datetime.now(timezone.utc),
                result_summary="finished",
            )
            session.add(run)
            session.commit()
            task_id = task.id
            run_id = run.id

        with Session(engine) as session:
            stored_task = session.scalar(select(Task).where(Task.id == task_id))
            stored_run = session.scalar(select(TaskRun).where(TaskRun.id == run_id))
            assert stored_task is not None
            assert stored_task.params == {"limit": 2}
            assert stored_run is not None
            assert stored_run.status == "completed"
            assert stored_run.result_summary == "finished"
    finally:
        engine.dispose()


def test_init_db_adds_catch_up_to_existing_tasks_table(tmp_path: Path) -> None:
    from sqlalchemy import inspect

    engine = create_database_engine(tmp_path / "old-tasks.db")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE tasks ("
                "id INTEGER PRIMARY KEY, name VARCHAR(200) NOT NULL, "
                "kind VARCHAR(100) NOT NULL, schedule VARCHAR(200), "
                "enabled BOOLEAN NOT NULL DEFAULT 1, params JSON NOT NULL DEFAULT '{}', "
                "next_run_at DATETIME)"
            )
            connection.exec_driver_sql(
                "INSERT INTO tasks (name, kind, enabled, params) "
                "VALUES ('Old collection', 'collect_news', 1, '{}')"
            )

        init_db(engine)

        columns = {column["name"] for column in inspect(engine).get_columns("tasks")}
        assert "catch_up" in columns
        with Session(engine) as session:
            old_task = session.get(Task, 1)
            assert old_task is not None and old_task.catch_up is True
    finally:
        engine.dispose()


def test_init_db_adds_summary_columns_to_existing_crawled_pages(
    tmp_path: Path,
) -> None:
    from sqlalchemy import inspect

    engine = create_database_engine(tmp_path / "old-crawl.db")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE crawled_pages ("
                "id INTEGER PRIMARY KEY, url VARCHAR(2048) NOT NULL UNIQUE, "
                "title VARCHAR(500) NOT NULL, text TEXT NOT NULL, "
                "fetched_at DATETIME NOT NULL, source_fingerprint VARCHAR(64) NOT NULL)"
            )

        init_db(engine)

        columns = {
            column["name"] for column in inspect(engine).get_columns("crawled_pages")
        }
        assert {"summary", "summarized_at"} <= columns
    finally:
        engine.dispose()
