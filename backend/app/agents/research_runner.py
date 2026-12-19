import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.agents.research import run_research
from app.agents.research_state import create_research_job, pending_research_job_ids
from app.brain.llm import LLMClient
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)
CompletionNotifier = Callable[[int], Awaitable[None]]


class ResearchRunner:
    def __init__(self, llm_client: LLMClient, registry: ToolRegistry) -> None:
        self._llm_client = llm_client
        self._registry = registry
        self._pending: list[int] = []
        self._active: set[asyncio.Task[dict[str, object]]] = set()
        self._active_job_id: int | None = None
        self._closing = False
        self._completion_notifier: CompletionNotifier | None = None
        self._notifications: set[asyncio.Task[None]] = set()

    def set_completion_notifier(
        self, notifier: CompletionNotifier | None
    ) -> None:
        self._completion_notifier = notifier

    def start(
        self,
        topic: str,
        depth: str,
        previous_report_id: int | None = None,
    ) -> dict[str, int | str]:
        normalized_topic = " ".join(topic.split())
        if not normalized_topic or len(normalized_topic) > 1000:
            raise ValueError("Research topic must be between 1 and 1,000 characters.")
        if depth not in {"normal", "deep"}:
            raise ValueError("Research depth must be normal or deep.")
        job_id = create_research_job(normalized_topic, depth, previous_report_id)
        self.enqueue(job_id)
        status = "running" if self._active_job_id == job_id else "queued"
        return {"job_id": job_id, "status": status}

    def enqueue(self, job_id: int) -> None:
        if job_id in self._pending or self._active_job_id == job_id:
            return
        self._pending.append(job_id)
        self._launch_next()

    async def resume_pending(self) -> None:
        for job_id in pending_research_job_ids():
            self.enqueue(job_id)

    def _launch_next(self) -> None:
        if self._closing or self._active or not self._pending:
            return
        job_id = self._pending.pop(0)
        task = asyncio.create_task(
            run_research(
                "resume",
                llm_client=self._llm_client,
                tool_registry=self._registry,
                job_id=job_id,
            ),
            name=f"jarvis-research-{job_id}",
        )
        self._active.add(task)
        self._active_job_id = job_id
        task.add_done_callback(self._on_done)

    def _on_done(self, task: asyncio.Task[dict[str, object]]) -> None:
        self._active.discard(task)
        self._active_job_id = None
        if task.cancelled():
            self._launch_next()
            return
        try:
            result = task.result()
        except Exception:
            logger.warning("Background research task ended unexpectedly.")
            self._launch_next()
            return
        report_id = result.get("report_id")
        if result.get("status") == "completed" and isinstance(report_id, int):
            self._notify_completion(report_id)
        self._launch_next()

    def _notify_completion(self, report_id: int) -> None:
        if self._completion_notifier is None:
            return
        task = asyncio.create_task(self._completion_notifier(report_id))
        self._notifications.add(task)
        task.add_done_callback(self._notification_done)

    def _notification_done(self, task: asyncio.Task[None]) -> None:
        self._notifications.discard(task)
        if task.cancelled():
            return
        try:
            task.result()
        except Exception as exc:
            logger.warning("Research completion notification failed (%s).", type(exc).__name__)

    async def close(self) -> None:
        self._closing = True
        tasks = list(self._active)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        notifications = list(self._notifications)
        for task in notifications:
            task.cancel()
        if notifications:
            await asyncio.gather(*notifications, return_exceptions=True)
