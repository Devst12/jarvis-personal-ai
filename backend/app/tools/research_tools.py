from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.research_runner import ResearchRunner
from app.tools.registry import ToolFunction, tool


class StartResearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=1, max_length=1000)
    depth: Literal["normal", "deep"] = "normal"


def make_start_research_tool(runner: ResearchRunner) -> ToolFunction:
    @tool(
        name="start_research",
        description="Start a sourced web research job in the background.",
        level=2,
        schema=StartResearchArgs,
    )
    async def start_research(args: StartResearchArgs) -> dict[str, int | str]:
        return runner.start(args.topic, args.depth)

    return start_research
