from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.db import SessionLocal
from app.memory.store import add as add_memory
from app.memory.store import search as search_memory
from app.models import MemoryItem
from app.tools.registry import tool


class EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SaveNoteArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=10_000)


class MemorySearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=20)


class MemoryAddArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["preference", "project", "decision", "research", "note"]
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=10_000)
    tags: list[str] = Field(default_factory=list, max_length=20)


class CrawlSearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=10, ge=1, le=100)


@tool(name="crawl_web_now", description="Run one RSS-first web crawl now without using the LLM.", level=2, schema=EmptyArgs)
async def crawl_web_now(_args: EmptyArgs) -> dict[str, int]:
    from app.crawler.runner import crawl

    return await crawl()


@tool(name="search_crawled_pages", description="Search saved crawled pages by keyword.", level=1, schema=CrawlSearchArgs)
def search_crawled_pages(args: CrawlSearchArgs) -> list[dict[str, object]]:
    from app.crawler.store import search_pages

    return [{"url": page.url, "title": page.title, "text": page.text, "fetched_at": page.fetched_at.isoformat()}
            for page in search_pages(args.query, args.limit)]


@tool(
    name="current_time",
    description="Return the current local date and time.",
    level=1,
    schema=EmptyArgs,
)
def current_time(_args: EmptyArgs) -> str:
    return datetime.now(ZoneInfo(settings.timezone)).isoformat(timespec="seconds")


@tool(
    name="save_note",
    description="Save a short note in JARVIS memory.",
    level=2,
    schema=SaveNoteArgs,
)
def save_note(args: SaveNoteArgs) -> dict[str, int | str]:
    with SessionLocal() as session:
        note = MemoryItem(kind="note", title=args.title, content=args.content, tags=[])
        session.add(note)
        session.commit()
        return {"id": note.id, "title": note.title}


@tool(
    name="memory_search",
    description="Search saved JARVIS memories by keyword.",
    level=1,
    schema=MemorySearchArgs,
)
def memory_search(args: MemorySearchArgs) -> list[dict[str, object]]:
    return [
        {
            "id": item.id,
            "kind": item.kind,
            "title": item.title,
            "content": item.content,
            "tags": item.tags,
        }
        for item in search_memory(args.query, args.limit)
    ]


@tool(
    name="memory_add",
    description="Save a fact, preference, project detail, decision, or research note when explicitly asked.",
    level=2,
    schema=MemoryAddArgs,
)
def memory_add(args: MemoryAddArgs) -> dict[str, int | str]:
    item = add_memory(args.kind, args.title, args.content, args.tags)
    return {"id": item.id, "kind": item.kind, "title": item.title}


@tool(
    name="collect_news",
    description="Collect recent articles from the configured RSS feeds.",
    level=2,
    schema=EmptyArgs,
)
async def collect_news(_args: EmptyArgs) -> dict[str, object]:
    from app.agents.news import collect, score_and_summarize

    result = await collect()
    result["scoring"] = await score_and_summarize()
    return result


@tool(
    name="get_briefing",
    description="Read the latest saved JARVIS daily news briefing.",
    level=1,
    schema=EmptyArgs,
)
def get_briefing(_args: EmptyArgs) -> dict[str, object] | str:
    from app.agents.reporting import get_latest_briefing

    return get_latest_briefing() or "No daily briefing has been created yet."


from app.tools.monitor_tools import add_monitor, list_monitors, remove_monitor
from app.tools.web import fetch_page, web_search
from app.tools.github_tools import GITHUB_TOOLS


BUILTIN_TOOLS = (
    current_time,
    save_note,
    memory_search,
    memory_add,
    collect_news,
    crawl_web_now,
    search_crawled_pages,
    get_briefing,
    add_monitor,
    list_monitors,
    remove_monitor,
    web_search,
    fetch_page,
    *GITHUB_TOOLS,
)
