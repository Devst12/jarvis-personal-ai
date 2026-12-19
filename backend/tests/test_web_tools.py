import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.tools import page_cache as page_cache_module
from app.tools.page_reader import MAX_PAGE_BYTES, fetch_page_text
from app.tools.registry import create_default_registry
from app.tools.web_search import DDGSProvider, search_web


@pytest.fixture
def cache_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    from app.db import create_database_engine, init_db

    engine = create_database_engine(tmp_path / "web-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(page_cache_module, "SessionLocal", factory)
    yield
    engine.dispose()


async def _public_resolver(_host: str, _port: int) -> set[str]:
    return {"93.184.216.34"}


def test_search_provider_normalizes_ddgs_rows_and_filters_bad_links() -> None:
    def fake_search(query: str, max_results: int) -> list[dict[str, object]]:
        assert query == "FastAPI lifespan"
        assert max_results == 2
        return [
            {"title": "Docs", "href": "https://example.com/docs", "body": "Official guide"},
            {"title": "Unsafe", "href": "file:///secret", "body": "Skip"},
            {"title": "Second", "href": "https://example.net", "body": "Snippet"},
        ]

    result = asyncio.run(
        search_web(" FastAPI lifespan ", 2, DDGSProvider(raw_search=fake_search))
    )

    assert result == {
        "ok": True,
        "results": [
            {"title": "Docs", "url": "https://example.com/docs", "snippet": "Official guide"},
            {"title": "Second", "url": "https://example.net", "snippet": "Snippet"},
        ],
    }


def test_search_failure_returns_clear_error() -> None:
    def fail(_query: str, _max_results: int) -> list[dict[str, object]]:
        raise RuntimeError("private diagnostic")

    result = asyncio.run(search_web("test", provider=DDGSProvider(raw_search=fail)))
    assert result == {"ok": False, "error": "Web search is temporarily unavailable."}


def test_web_tools_are_registered_at_read_permission() -> None:
    tools = {item["name"]: item for item in create_default_registry().list_tools()}
    assert tools["web_search"]["level"] == 1
    assert tools["fetch_page"]["level"] == 1


def test_page_fetch_extracts_text_then_uses_24_hour_cache(
    cache_database: None,
) -> None:
    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        html = "<html><body><main><p>Useful page text for the reader.</p></main></body></html>"
        return httpx.Response(200, text=html, headers={"Content-Type": "text/html"}, request=request)

    transport = httpx.MockTransport(respond)
    first = asyncio.run(
        fetch_page_text("https://example.test/page", transport, _public_resolver)
    )
    second = asyncio.run(
        fetch_page_text("https://example.test/page", transport, _public_resolver)
    )

    assert first["ok"] is True and first["cached"] is False
    assert "Useful page text" in first["text"]
    assert second["cached"] is True
    assert calls == 1


def test_expired_page_cache_is_refetched(cache_database: None) -> None:
    calls = 0
    now = datetime(2026, 12, 19, tzinfo=timezone.utc)

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            text=f"<html><body><p>Page version {calls} has useful text.</p></body></html>",
            headers={"Content-Type": "text/html"},
            request=request,
        )

    transport = httpx.MockTransport(respond)
    first = asyncio.run(fetch_page_text("https://example.test", transport, _public_resolver, now))
    second = asyncio.run(
        fetch_page_text(
            "https://example.test",
            transport,
            _public_resolver,
            now + timedelta(hours=25),
        )
    )

    assert first["cached"] is False
    assert second["cached"] is False
    assert calls == 2


@pytest.mark.parametrize(
    "url",
    [
        "file:///C:/Windows/win.ini",
        "http://localhost/admin",
        "http://127.0.0.1/",
        "http://192.168.1.1/",
        "http://user:password@example.com/",
        "http://service.local/",
    ],
)
def test_page_fetch_rejects_unsafe_url_without_request(url: str) -> None:
    result = asyncio.run(fetch_page_text(url))
    assert result["ok"] is False


def test_page_fetch_blocks_hostname_resolving_to_private_ip(
    cache_database: None,
) -> None:
    requests = 0

    async def private_resolver(_host: str, _port: int) -> set[str]:
        return {"10.1.2.3"}

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, request=request)

    result = asyncio.run(
        fetch_page_text(
            "https://public-looking.example/",
            httpx.MockTransport(respond),
            private_resolver,
        )
    )
    assert result["ok"] is False
    assert requests == 0


def test_page_fetch_rechecks_redirect_destination_for_ssrf(
    cache_database: None,
) -> None:
    requests = 0

    async def resolver(host: str, _port: int) -> set[str]:
        return {"93.184.216.34" if host == "example.test" else "127.0.0.1"}

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(302, headers={"Location": "http://localhost/admin"}, request=request)

    result = asyncio.run(
        fetch_page_text(
            "https://example.test/redirect",
            httpx.MockTransport(respond),
            resolver,
        )
    )
    assert result["ok"] is False
    assert requests == 1


def test_page_fetch_limits_download_size_and_retries_server_errors(
    cache_database: None,
) -> None:
    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, request=request)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html", "Content-Length": str(MAX_PAGE_BYTES + 1)},
            request=request,
        )

    result = asyncio.run(
        fetch_page_text(
            "https://example.test/large",
            httpx.MockTransport(respond),
            _public_resolver,
        )
    )

    assert result["ok"] is False
    assert "5 MB" in str(result["error"])
    assert calls == 2
