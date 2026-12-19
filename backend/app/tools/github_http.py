from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import outbound_http_slot, settings
from app.tools.github_cache import (
    CachedGitHubResponse,
    get_cached_response,
    store_response,
)

API_BASE = "https://api.github.com"
API_VERSION = "2026-03-10"
REQUEST_TIMEOUT_SECONDS = 15.0
MAX_RESPONSE_BYTES = 2_000_000
MAX_RATE_WAIT_SECONDS = 30


class GitHubClientError(RuntimeError):
    pass


class GitHubHTTPClient:
    def __init__(
        self,
        token: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        selected_token = token if token is not None else settings.github_token
        self._token = selected_token.strip() if selected_token else ""
        self._transport = transport
        self._sleep = sleep
        self._clock = clock
        self._rate_remaining: int | None = None
        self._rate_reset: float | None = None

    async def get_json(
        self,
        path: str,
        params: dict[str, str | int] | None = None,
        refresh: bool = False,
    ) -> CachedGitHubResponse:
        query = urlencode(sorted((params or {}).items()))
        token_scope = (
            hashlib.sha256(self._token.encode("utf-8")).hexdigest()[:16]
            if self._token
            else "anonymous"
        )
        cache_key = f"{token_scope}:GET:{path}?{query}"
        if not refresh:
            cached = get_cached_response(cache_key)
            if cached is not None:
                return cached
        response = await self._request(path, params or {})
        store_response(
            cache_key,
            response.status_code,
            response.payload,
            response.link_header,
        )
        return response

    async def _request(
        self, path: str, params: dict[str, str | int]
    ) -> CachedGitHubResponse:
        url = f"{API_BASE}{path}"
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "ProjectJARVIS/0.1",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        async with outbound_http_slot():
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(REQUEST_TIMEOUT_SECONDS),
                limits=httpx.Limits(max_connections=5, max_keepalive_connections=5),
                transport=self._transport,
            ) as client:
                for attempt in range(3):
                    await self._wait_for_quota()
                    try:
                        async with client.stream(
                            "GET", url, params=params, headers=headers
                        ) as response:
                            self._update_rate_state(response.headers)
                            if response.status_code in {403, 429}:
                                delay = self._rate_limit_delay(response.headers)
                                if delay is not None:
                                    if delay > MAX_RATE_WAIT_SECONDS or attempt == 2:
                                        raise GitHubClientError(
                                            "GitHub API rate limit is exhausted; try again after it resets."
                                        )
                                    await self._sleep(delay)
                                    self._rate_remaining = None
                                    continue
                            if response.status_code >= 500 or response.status_code == 429:
                                if attempt < 2:
                                    await self._sleep(0.25 * (2**attempt))
                                    continue
                            body = await self._read_body(response)
                            if response.status_code >= 400 and response.status_code != 404:
                                raise GitHubClientError(
                                    f"GitHub returned HTTP {response.status_code}."
                                )
                            try:
                                payload = json.loads(body) if body else {}
                            except json.JSONDecodeError as exc:
                                raise GitHubClientError(
                                    "GitHub returned invalid JSON."
                                ) from exc
                            return CachedGitHubResponse(
                                response.status_code,
                                payload,
                                response.headers.get("Link"),
                            )
                    except httpx.RequestError as exc:
                        if attempt == 2:
                            raise GitHubClientError(
                                f"GitHub request failed ({type(exc).__name__})."
                            ) from exc
                        await self._sleep(0.25 * (2**attempt))
        raise GitHubClientError("GitHub request retries were exhausted.")

    async def _wait_for_quota(self) -> None:
        if self._rate_remaining is None or self._rate_remaining > 1:
            return
        delay = (self._rate_reset or self._clock()) - self._clock()
        if delay < 0:
            self._rate_remaining = None
            return
        if delay > MAX_RATE_WAIT_SECONDS:
            raise GitHubClientError(
                f"GitHub API rate limit is nearly exhausted; retry in {int(delay)} seconds."
            )
        await self._sleep(delay + 1)
        self._rate_remaining = None

    def _update_rate_state(self, headers: httpx.Headers) -> None:
        remaining = headers.get("X-RateLimit-Remaining")
        reset = headers.get("X-RateLimit-Reset")
        if remaining is not None:
            try:
                self._rate_remaining = int(remaining)
            except ValueError:
                self._rate_remaining = None
        if reset is not None:
            try:
                self._rate_reset = float(reset)
            except ValueError:
                self._rate_reset = None

    def _rate_limit_delay(self, headers: httpx.Headers) -> float | None:
        retry_after = headers.get("Retry-After")
        if retry_after:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                pass
        if self._rate_remaining == 0 and self._rate_reset is not None:
            return max(0.0, self._rate_reset - self._clock())
        return None

    @staticmethod
    async def _read_body(response: httpx.Response) -> bytes:
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > MAX_RESPONSE_BYTES:
                raise GitHubClientError("GitHub response exceeded the 2 MB limit.")
        return bytes(body)
