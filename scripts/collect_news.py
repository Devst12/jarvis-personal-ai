import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.agents.news import collect  # noqa: E402


async def main() -> None:
    result = await collect()
    print(
        f"feeds={result['feeds_checked']} failed={result['feeds_failed']} "
        f"articles_added={result['articles_added']} old_skipped={result['articles_skipped_old']} "
        f"duplicates_linked={result['duplicates_linked']} "
        f"duplicates_skipped={result['duplicates_skipped']}"
    )
    for error in result["errors"]:
        print(f"FAIL {error['feed']}: {error['error']}")


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
