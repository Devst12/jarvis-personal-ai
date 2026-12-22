import argparse
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.crawler.runner import crawl  # noqa: E402
from app.crawler.store import search_pages  # noqa: E402
from app.db import init_db  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Run or search the JARVIS web crawler.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("now", help="Run one crawl now.")
    search = commands.add_parser("search", help="Search crawled pages by keyword.")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    init_db()
    if args.command == "now":
        result = asyncio.run(crawl())
        print(" ".join(f"{key}={value}" for key, value in result.items()))
        return
    for page in search_pages(args.query, args.limit):
        print(f"{page.title}\n{page.url}\n{page.fetched_at.isoformat()}\n{page.text[:500]}\n")


if __name__ == "__main__":
    main()
