import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.config import settings
from app.maintenance.backup import backup_database


def main() -> int:
    path = backup_database(
        settings.db_path,
        settings.data_dir / "backups",
        keep=14,
    )
    print(f"Database backup created: {path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
