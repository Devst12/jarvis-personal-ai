from pathlib import Path

from sqlalchemy import Engine, URL, create_engine, event, inspect
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.models import Base


def create_database_engine(database_path: Path) -> Engine:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        URL.create("sqlite", database=str(database_path)),
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def configure_sqlite(dbapi_connection: object, _connection_record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


engine = create_database_engine(settings.db_path)
SessionLocal = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)


def init_db(target_engine: Engine | None = None) -> None:
    database_engine = target_engine or engine
    Base.metadata.create_all(database_engine)
    message_columns = {
        column["name"] for column in inspect(database_engine).get_columns("messages")
    }
    if "meta" not in message_columns:
        with database_engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE messages ADD COLUMN meta JSON")

    from app.memory.store import ensure_fts

    ensure_fts(database_engine)
