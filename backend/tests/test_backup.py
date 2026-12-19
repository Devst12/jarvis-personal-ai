import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.maintenance.backup import backup_database


def _make_database(path: Path, value: str = "jarvis") -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample VALUES (?)", (value,))


def test_backup_copies_database_and_checks_integrity(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    _make_database(source, "safe copy")

    backup = backup_database(
        source,
        tmp_path / "backups",
        now=datetime(2026, 12, 19, tzinfo=timezone.utc),
    )

    with sqlite3.connect(backup) as connection:
        assert connection.execute("SELECT value FROM sample").fetchone() == ("safe copy",)
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_backup_retains_only_newest_requested_count(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    _make_database(source)
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    for index in range(3):
        (backup_dir / f"jarvis_2026121{index}_000000_000000.sqlite3").touch()

    result = backup_database(
        source,
        backup_dir,
        keep=2,
        now=datetime(2026, 12, 19, tzinfo=timezone.utc),
    )

    assert result.exists()
    assert len(list(backup_dir.glob("jarvis_*.sqlite3"))) == 2


def test_backup_rejects_missing_source_and_invalid_retention(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        backup_database(tmp_path / "missing.db", tmp_path / "backups")
    source = tmp_path / "source.sqlite3"
    _make_database(source)
    with pytest.raises(ValueError):
        backup_database(source, tmp_path / "backups", keep=0)
