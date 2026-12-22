import asyncio
import logging
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.models import LLMUsage

logger = logging.getLogger(__name__)


class LLMConfigurationError(RuntimeError):
    """Raised when the provider URL, key, or requested model is not configured."""


class LLMProviderError(RuntimeError):
    """Raised when the configured model provider rejects or cannot serve a request."""


class AsyncRateLimiter:
    def __init__(self, requests_per_minute: int) -> None:
        self._limit = max(1, requests_per_minute)
        self._timestamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def wait_for_slot(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                while self._timestamps and now - self._timestamps[0] >= 60:
                    self._timestamps.popleft()
                if len(self._timestamps) < self._limit:
                    self._timestamps.append(now)
                    return
                delay = max(0.01, 60 - (now - self._timestamps[0]))
            await asyncio.sleep(delay)


class LLMClient:
    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 600,
    ) -> None:
        self._transport = transport
        self._timeout_seconds = timeout_seconds
        self._rate_limiter = AsyncRateLimiter(settings.llm_max_requests_per_minute)

    def _model(self, requested_model: str | None) -> str:
        if not settings.llm_base_url or not settings.llm_api_key:
            raise LLMConfigurationError(
                "Set LLM_BASE_URL and LLM_API_KEY in the project .env file."
            )
        model = requested_model or settings.llm_model_smart
        if not model:
            raise LLMConfigurationError(
                "Set LLM_MODEL_SMART or pass a model name for this request."
            )
        return model

    async def chat(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> str:
        selected_model = self._model(model)
        payload: dict[str, Any] = {
            "model": selected_model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        result = await self._request(payload, selected_model)
        try:
            return str(result["choices"][0]["message"].get("content") or "")
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError("Provider returned an unexpected chat response.") from exc

    async def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str | None = None,
    ) -> dict[str, Any]:
        selected_model = self._model(model)
        payload = {
            "model": selected_model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0.3,
        }
        result = await self._request(payload, selected_model)
        try:
            return result["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError("Provider returned an unexpected tool response.") from exc

    async def _request(
        self, payload: dict[str, Any], selected_model: str
    ) -> dict[str, Any]:
        base_url = settings.llm_base_url
        api_key = settings.llm_api_key
        if not base_url or not api_key:
            raise LLMConfigurationError(
                "Set LLM_BASE_URL and LLM_API_KEY in the project .env file."
            )
        url = f"{base_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}

        for attempt in range(3):
            await self._rate_limiter.wait_for_slot()
            try:
                async with httpx.AsyncClient(
                    timeout=self._timeout_seconds, transport=self._transport
                ) as client:
                    response = await client.post(url, headers=headers, json=payload)
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt < 2:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                response.raise_for_status()
                result = response.json()
                if not isinstance(result, dict):
                    raise LLMProviderError("Provider returned an unexpected response.")
                self._record_usage(result.get("usage", {}), result.get("model") or selected_model)
                return result
            except httpx.HTTPStatusError as exc:
                raise LLMProviderError(
                    f"LLM provider returned HTTP {exc.response.status_code}."
                ) from exc
            except httpx.RequestError as exc:
                if attempt < 2:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise LLMProviderError("Could not reach the configured LLM provider.") from exc
        raise LLMProviderError("LLM provider retries were exhausted.")

    @staticmethod
    def _record_usage(usage: Any, model: str) -> None:
        if not isinstance(usage, dict):
            usage = {}
        prompt_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        completion_tokens = int(
            usage.get("completion_tokens") or usage.get("output_tokens") or 0
        )
        total_tokens = int(usage.get("total_tokens") or prompt_tokens + completion_tokens)
        try:
            with SessionLocal() as session:
                session.add(
                    LLMUsage(
                        model=model,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        total_tokens=total_tokens,
                        created_at=datetime.now(timezone.utc),
                    )
                )
                session.commit()
        except SQLAlchemyError:
            logger.exception("Unable to save LLM usage metrics")
