import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.agents.news import collect, score_and_summarize  # noqa: E402


async def main() -> None:
    result = await collect()
    scoring = await score_and_summarize()
    print(
        f"feeds={result['feeds_checked']} failed={result['feeds_failed']} "
        f"articles_added={result['articles_added']} old_skipped={result['articles_skipped_old']} "
        f"duplicates_linked={result['duplicates_linked']} "
        f"duplicates_skipped={result['duplicates_skipped']} "
        f"articles_scored={scoring['articles_scored']} "
        f"fallback_summaries={scoring['fallback_summaries']} "
        f"article_bodies_fetched={scoring['article_bodies_fetched']}"
    )
    for error in result["errors"]:
        print(f"FAIL {error['feed']}: {error['error']}")


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
