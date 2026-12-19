from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.tools.page_reader import fetch_page_text as _fetch_page_text
from app.tools.registry import tool
from app.tools.web_search import search_web as _search_web


class WebSearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=400)
    max_results: int = Field(default=5, ge=1, le=10)


class FetchPageArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=2048)


@tool(
    name="web_search",
    description="Search the public web and return result titles, links, and snippets.",
    level=1,
    schema=WebSearchArgs,
)
async def web_search(args: WebSearchArgs) -> dict[str, Any]:
    return await _search_web(args.query, args.max_results)


@tool(
    name="fetch_page",
    description="Fetch and extract up to 15,000 characters from a public web page.",
    level=1,
    schema=FetchPageArgs,
)
async def fetch_page(args: FetchPageArgs) -> dict[str, object]:
    return await _fetch_page_text(args.url)
