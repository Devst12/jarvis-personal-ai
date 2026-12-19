import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.tools.rss import fetch_feed, load_feeds  # noqa: E402


async def main() -> int:
    feeds = [feed for feed in load_feeds() if feed.enabled]
    semaphore = asyncio.Semaphore(5)

    async def check(feed):
        result = await fetch_feed(feed, semaphore=semaphore)
        if result.error:
            return feed, False, result.error
        if not result.entries:
            return feed, False, "No feed entries returned."
        return feed, True, f"{len(result.entries)} entries"

    results = await asyncio.gather(*(check(feed) for feed in feeds))
    failures = 0
    for feed, ok, detail in results:
        status = "OK" if ok else "FAIL"
        print(f"{status} [{feed.category}] {feed.name}: {detail}")
        if not ok:
            failures += 1
    print(f"Checked {len(results)} feeds; {failures} failed.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
