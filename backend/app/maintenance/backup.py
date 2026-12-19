import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def backup_database(
    source_path: Path,
    backup_dir: Path,
    keep: int = 14,
    now: datetime | None = None,
) -> Path:
    """Create a consistent SQLite backup and retain the newest ``keep`` files."""
    if keep < 1:
        raise ValueError("At least one database backup must be retained.")
    if not source_path.is_file():
        raise FileNotFoundError(f"Database not found: {source_path}")

    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%d_%H%M%S_%f")
    destination_path = backup_dir / f"jarvis_{timestamp}.sqlite3"
    source_uri = f"{source_path.resolve().as_uri()}?mode=ro"
    try:
        with closing(sqlite3.connect(source_uri, uri=True)) as source:
            with closing(sqlite3.connect(destination_path)) as destination:
                source.backup(destination)
                result = destination.execute("PRAGMA integrity_check").fetchone()
                if result is None or result[0] != "ok":
                    raise sqlite3.DatabaseError("Backup integrity check failed.")
    except Exception:
        destination_path.unlink(missing_ok=True)
        raise

    backups = sorted(backup_dir.glob("jarvis_*.sqlite3"), reverse=True)
    for expired_path in backups[keep:]:
        expired_path.unlink()
    return destination_path
