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
