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

    task_columns = {
        column["name"] for column in inspect(database_engine).get_columns("tasks")
    }
    if "catch_up" not in task_columns:
        with database_engine.begin() as connection:
            connection.exec_driver_sql(
                "ALTER TABLE tasks ADD COLUMN catch_up BOOLEAN NOT NULL DEFAULT 1"
            )

    crawl_columns = {
        column["name"] for column in inspect(database_engine).get_columns("crawled_pages")
    }
    with database_engine.begin() as connection:
        if "summary" not in crawl_columns:
            connection.exec_driver_sql("ALTER TABLE crawled_pages ADD COLUMN summary TEXT")
        if "summarized_at" not in crawl_columns:
            connection.exec_driver_sql(
                "ALTER TABLE crawled_pages ADD COLUMN summarized_at DATETIME"
            )
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_crawled_pages_summarized_at "
            "ON crawled_pages (summarized_at)"
        )

    article_columns = {
        column["name"] for column in inspect(database_engine).get_columns("articles")
    }
    migrations = {
        "category": "VARCHAR(64) NOT NULL DEFAULT 'unknown'",
        "published_at": "DATETIME",
        "raw_summary": "TEXT",
        "content_hash": "VARCHAR(64)",
        "body": "TEXT",
        "duplicate_of": "INTEGER REFERENCES articles(id)",
        "cluster_count": "INTEGER NOT NULL DEFAULT 1",
        "score": "FLOAT",
        "importance": "INTEGER",
        "importance_reason": "TEXT",
        "fetched_at": "DATETIME",
    }
    with database_engine.begin() as connection:
        for column_name, column_type in migrations.items():
            if column_name not in article_columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE articles ADD COLUMN {column_name} {column_type}"
                )
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_articles_duplicate_of "
            "ON articles (duplicate_of)"
        )
        connection.exec_driver_sql(
            "UPDATE articles SET fetched_at = created_at WHERE fetched_at IS NULL"
        )

    approval_columns = {
        column["name"]
        for column in inspect(database_engine).get_columns("pending_approvals")
    }
    if "expires_at" not in approval_columns:
        with database_engine.begin() as connection:
            connection.exec_driver_sql(
                "ALTER TABLE pending_approvals ADD COLUMN expires_at DATETIME"
            )
            connection.exec_driver_sql(
                "UPDATE pending_approvals "
                "SET expires_at = datetime(created_at, '+24 hours') "
                "WHERE expires_at IS NULL"
            )

    research_job_columns = {
        column["name"]
        for column in inspect(database_engine).get_columns("research_jobs")
    }
    if "previous_report_id" not in research_job_columns:
        with database_engine.begin() as connection:
            connection.exec_driver_sql(
                "ALTER TABLE research_jobs ADD COLUMN previous_report_id "
                "INTEGER REFERENCES reports(id)"
            )

    from app.memory.store import ensure_fts

    ensure_fts(database_engine)
    from app.crawler.store import ensure_fts as ensure_crawler_fts

    ensure_crawler_fts(database_engine)
