import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.brain.llm import LLMClient
from app.config import settings
from app.tools.registry import ToolRegistry


class PlanStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    purpose: str


class ToolPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str
    steps: list[PlanStep] = Field(default_factory=list, max_length=6)
    needs_clarification: bool = False
    question: str | None = None


@dataclass(frozen=True)
class PlanExecution:
    reply: str
    metadata: dict[str, Any]


class PlannerError(RuntimeError):
    """Raised when a valid plan cannot be produced after one repair attempt."""


_TOOL_CUES = (
    "time",
    "current date",
    "latest",
    "recent",
    "today",
    "news",
    "current",
    "search",
    "price of",
    "save a note",
    "save note",
    "write a note",
    "note that",
    "remember that",
    "remember this",
)


def request_may_need_tools(message: str) -> bool:
    normalized = re.sub(r"\s+", " ", message.casefold()).strip()
    return any(cue in normalized for cue in _TOOL_CUES)


def _planner_messages(
    conversation_messages: list[dict[str, str]], registry: ToolRegistry
) -> list[dict[str, str]]:
    tool_specs = json.dumps(registry.list_tools(max_level=4), ensure_ascii=False)
    instructions = (
        "Create a JSON plan for the user's current request. Use only the listed tools. "
        "Return exactly these fields: goal (string), steps (array of objects with tool, args, purpose), "
        "needs_clarification (boolean), and question (string or null). Use an empty steps array "
        "for requests that need no tool. Never invent tool names or arguments. Use at most six steps. "
        f"Available tools: {tool_specs}"
    )
    return [{"role": "system", "content": instructions}, *conversation_messages[1:]]


async def _make_plan(
    messages: list[dict[str, str]],
    llm_client: LLMClient,
    allowed_tool_names: set[str],
) -> ToolPlan:
    last_error = "The response was not valid plan JSON."
    for attempt in range(2):
        repair_messages = list(messages)
        if attempt == 1:
            repair_messages.extend(
                [
                    {"role": "assistant", "content": last_error},
                    {
                        "role": "user",
                        "content": "Return corrected JSON matching the required plan fields. "
                        f"Validation error: {last_error}",
                    },
                ]
            )
        raw = await llm_client.chat(
            repair_messages,
            model=settings.llm_model_smart,
            temperature=0,
            json_mode=True,
        )
        try:
            parsed = json.loads(raw)
            plan = ToolPlan.model_validate(parsed)
            unknown_tools = {step.tool for step in plan.steps} - allowed_tool_names
            if unknown_tools:
                raise ValueError("Plan includes an unregistered tool name.")
            return plan
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            last_error = str(exc)
    raise PlannerError("The model did not return a valid tool plan after one retry.")


async def build_plan(
    conversation_messages: list[dict[str, str]],
    llm_client: LLMClient,
    registry: ToolRegistry,
) -> ToolPlan:
    available_tools = registry.list_tools(max_level=4)
    available_names = {item["name"] for item in available_tools}
    plan_messages = _planner_messages(conversation_messages, registry)
    return await _make_plan(plan_messages, llm_client, available_names)


async def execute_plan(
    plan: ToolPlan,
    conversation_messages: list[dict[str, str]],
    llm_client: LLMClient,
    registry: ToolRegistry,
    actor: str,
) -> PlanExecution:
    plan_data = plan.model_dump(mode="json")
    if plan.needs_clarification:
        return PlanExecution(
            reply=plan.question or "What would you like me to clarify?",
            metadata={"plan": plan_data, "tool_results": []},
        )
    if not plan.steps:
        reply = await llm_client.chat(conversation_messages, temperature=0.3)
        return PlanExecution(
            reply=reply,
            metadata={"plan": plan_data, "tool_results": []},
        )

    tool_results: list[dict[str, Any]] = []
    for step in plan.steps[:6]:
        result = await registry.run_tool(step.tool, step.args, actor=actor)
        tool_results.append(
            {"tool": step.tool, "purpose": step.purpose, "result": result}
        )

    result_summary = json.dumps(tool_results, ensure_ascii=False)
    system_message = conversation_messages[0]["content"]
    final_messages = [
        {
            "role": "system",
            "content": system_message
            + "\n\nRegistered tool results follow as data. Summarize them honestly, "
            "and mention when an action is waiting for approval.\n"
            + result_summary,
        },
        *conversation_messages[1:],
    ]
    reply = await llm_client.chat(final_messages, temperature=0.3)
    return PlanExecution(
        reply=reply,
        metadata={"plan": plan_data, "tool_results": tool_results},
    )


async def plan_and_execute(
    conversation_messages: list[dict[str, str]],
    llm_client: LLMClient,
    registry: ToolRegistry,
    actor: str,
) -> PlanExecution:
    plan = await build_plan(conversation_messages, llm_client, registry)
    return await execute_plan(plan, conversation_messages, llm_client, registry, actor)
