from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from datetime import datetime
from urllib.parse import urljoin, urlsplit

import httpx
import trafilatura

from app.config import outbound_http_slot
from app.tools.page_cache import get_cached_page, store_cached_page

MAX_PAGE_BYTES = 5_000_000
MAX_PAGE_TEXT = 15_000
MAX_REDIRECTS = 3
PageResolver = Callable[[str, int], Awaitable[set[str]]]


async def _resolve_addresses(host: str, port: int) -> set[str]:
    loop = asyncio.get_running_loop()
    records = await asyncio.wait_for(
        loop.getaddrinfo(host, port, type=socket.SOCK_STREAM), timeout=5.0
    )
    return {record[4][0] for record in records}


def _parse_public_url(url: str) -> tuple[str, int] | None:
    try:
        parts = urlsplit(url.strip())
        hostname = parts.hostname
        port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
    except ValueError:
        return None
    if (
        parts.scheme.lower() not in {"http", "https"}
        or not hostname
        or parts.username is not None
        or parts.password is not None
        or len(url) > 2048
    ):
        return None
    normalized_host = hostname.rstrip(".").lower()
    if (
        normalized_host == "localhost"
        or normalized_host.endswith((".localhost", ".local", ".internal"))
    ):
        return None
    try:
        address = ipaddress.ip_address(normalized_host)
    except ValueError:
        return normalized_host, port
    return (normalized_host, port) if address.is_global else None


async def _is_public_destination(url: str, resolver: PageResolver) -> bool:
    destination = _parse_public_url(url)
    if destination is None:
        return False
    host, port = destination
    try:
        addresses = await resolver(host, port)
        return bool(addresses) and all(ipaddress.ip_address(address).is_global for address in addresses)
    except (OSError, TimeoutError, ValueError):
        return False


async def _read_limited(response: httpx.Response) -> bytes | None:
    content_length = response.headers.get("Content-Length")
    if content_length and content_length.isdigit() and int(content_length) > MAX_PAGE_BYTES:
        return None
    content = bytearray()
    async for chunk in response.aiter_bytes():
        content.extend(chunk)
        if len(content) > MAX_PAGE_BYTES:
            return None
    return bytes(content)


async def _download_page(
    url: str,
    transport: httpx.AsyncBaseTransport | None,
    resolver: PageResolver,
) -> tuple[bytes | None, str | None, str]:
    current_url = url
    async with outbound_http_slot():
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(15.0),
            limits=httpx.Limits(max_connections=5, max_keepalive_connections=5),
            follow_redirects=False,
            transport=transport,
            headers={"User-Agent": "ProjectJARVIS/0.1 (page reader)"},
        ) as client:
            for redirect_count in range(MAX_REDIRECTS + 1):
                if not await _is_public_destination(current_url, resolver):
                    return None, "URL points to a private or invalid destination.", current_url
                redirect_url: str | None = None
                for attempt in range(3):
                    try:
                        async with client.stream("GET", current_url) as response:
                            if response.is_redirect:
                                location = response.headers.get("Location")
                                if not location:
                                    return None, "Page redirect did not include a destination.", current_url
                                redirect_url = urljoin(current_url, location)
                                break
                            if response.status_code == 429 or response.status_code >= 500:
                                if attempt < 2:
                                    await asyncio.sleep(0.25 * (2**attempt))
                                    continue
                            response.raise_for_status()
                            content_type = response.headers.get("Content-Type", "").lower()
                            if content_type and not any(
                                allowed in content_type
                                for allowed in ("text/html", "application/xhtml+xml", "text/plain")
                            ):
                                return None, "Page response is not HTML or text.", current_url
                            body = await _read_limited(response)
                            if body is None:
                                return None, "Page exceeds the 5 MB download limit.", current_url
                            return body, None, str(response.url)
                    except httpx.HTTPStatusError as exc:
                        return None, f"Page returned HTTP {exc.response.status_code}.", current_url
                    except httpx.RequestError as exc:
                        if attempt == 2:
                            return None, f"Page request failed ({type(exc).__name__}).", current_url
                    await asyncio.sleep(0.25 * (2**attempt))
                if redirect_url is None:
                    return None, "Page request retries were exhausted.", current_url
                current_url = redirect_url
                if redirect_count == MAX_REDIRECTS:
                    return None, "Page exceeded the redirect limit.", current_url
    return None, "Page request failed.", current_url


async def fetch_page_text(
    url: str,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: PageResolver = _resolve_addresses,
    now: datetime | None = None,
    force_refresh: bool = False,
) -> dict[str, object]:
    normalized_url = url.strip()
    if _parse_public_url(normalized_url) is None:
        return {"ok": False, "error": "Only public HTTP or HTTPS page URLs are supported."}
    cached = None if force_refresh else get_cached_page(normalized_url, now=now)
    if cached is not None:
        return {
            "ok": True,
            "url": normalized_url,
            "text": cached.text,
            "cached": True,
            "fetched_at": cached.fetched_at.isoformat(),
        }
    body, error, final_url = await _download_page(normalized_url, transport, resolver)
    if body is None:
        return {"ok": False, "error": error or "Page could not be fetched."}
    extracted = trafilatura.extract(body, include_comments=False, include_tables=False)
    if not extracted or not extracted.strip():
        return {"ok": False, "error": "No readable text was found on the page."}
    text = " ".join(extracted.split())[:MAX_PAGE_TEXT]
    cached = store_cached_page(normalized_url, text, now=now)
    return {
        "ok": True,
        "url": final_url,
        "text": cached.text,
        "cached": False,
        "fetched_at": cached.fetched_at.isoformat(),
    }
