from __future__ import annotations

from typing import Any, Protocol

from app.brain.llm import LLMClient
from app.config import settings
from app.agents.research_state import load_research_job, update_research_job

PAGE_LIMITS = {"normal": 25, "deep": 50}
LLM_LIMITS = {"normal": 60, "deep": 120}


class ResearchBudgetExhausted(RuntimeError):
    pass


class ResearchToolRegistry(Protocol):
    async def run_tool(
        self, name: str, args: dict[str, Any], actor: str
    ) -> dict[str, Any]: ...


async def call_model(
    job_id: int,
    client: LLMClient,
    role: str,
    messages: list[dict[str, str]],
    reserve_calls: int = 0,
) -> str:
    job = load_research_job(job_id)
    if job is None:
        raise LookupError("Research job was not found.")
    limit = LLM_LIMITS[job.depth]
    if job.llm_calls + reserve_calls >= limit:
        raise ResearchBudgetExhausted("The research LLM-call limit was reached.")
    update_research_job(job_id, llm_calls=job.llm_calls + 1)
    model = settings.llm_model_fast if role == "fast" else settings.llm_model_smart
    return await client.chat(messages, model=model, json_mode=True)


async def call_research_tool(
    registry: ResearchToolRegistry,
    name: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    result = await registry.run_tool(name, args, actor="research_agent")
    if not result.get("ok") or not isinstance(result.get("data"), dict):
        raise RuntimeError(f"Registered research tool '{name}' failed.")
    data = result["data"]
    if not data.get("ok"):
        raise RuntimeError(str(data.get("error") or f"Registered tool '{name}' failed."))
    return data
