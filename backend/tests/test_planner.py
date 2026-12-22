import asyncio
from typing import Any

from app.brain.planner import plan_and_execute, request_may_need_tools
from app.tools.registry import ToolRegistry


class FakePlannerLLM:
    def __init__(self, plans: list[str]) -> None:
        self.plans = plans
        self.json_call_count = 0
        self.calls: list[dict[str, Any]] = []

    async def chat(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> str:
        self.calls.append({"messages": messages, "json_mode": json_mode})
        if json_mode:
            response = self.plans[self.json_call_count]
            self.json_call_count += 1
            return response
        return "Here is the direct answer."


def _conversation() -> list[dict[str, str]]:
    return [
        {"role": "system", "content": "Be concise."},
        {"role": "user", "content": "Tell me a simple fact."},
    ]


def test_current_information_cues_may_need_tools() -> None:
    for cue in ("latest", "recent", "today", "news", "current", "search", "price of"):
        assert request_may_need_tools(f"Tell me the {cue} information")


def test_tool_cue_matching_is_case_insensitive_and_collapses_whitespace() -> None:
    assert request_may_need_tools("SEARCH   for this")


def test_invalid_plan_is_retried_once_with_validation_feedback() -> None:
    llm = FakePlannerLLM(
        [
            "not json",
            '{"goal":"answer","steps":[],"needs_clarification":false,"question":null}',
        ]
    )

    result = asyncio.run(plan_and_execute(_conversation(), llm, ToolRegistry(), "test_user"))

    assert result.reply == "Here is the direct answer."
    assert llm.json_call_count == 2
    assert len(llm.calls) == 3
    assert "Validation error" in llm.calls[1]["messages"][-1]["content"]


def test_plan_cannot_call_an_unregistered_tool() -> None:
    llm = FakePlannerLLM(
        [
            '{"goal":"bad","steps":[{"tool":"unknown","args":{},"purpose":"test"}],'
            '"needs_clarification":false,"question":null}',
            '{"goal":"answer","steps":[],"needs_clarification":false,"question":null}',
        ]
    )

    result = asyncio.run(plan_and_execute(_conversation(), llm, ToolRegistry(), "test_user"))

    assert result.reply == "Here is the direct answer."
    assert llm.json_call_count == 2
    assert "unregistered tool" in llm.calls[1]["messages"][-1]["content"]
