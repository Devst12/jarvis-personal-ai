import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agents import research_report, research_state
from app.agents.research import run_research
from app.models import MemoryItem, Report, ResearchJob


@pytest.fixture
def research_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    from app.db import create_database_engine, init_db

    engine = create_database_engine(tmp_path / "research-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(research_state, "SessionLocal", factory)
    monkeypatch.setattr(research_report, "SessionLocal", factory)
    yield factory
    engine.dispose()


class FakeRegistry:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any], str]] = []

    async def run_tool(
        self, name: str, args: dict[str, Any], actor: str
    ) -> dict[str, Any]:
        self.calls.append((name, args, actor))
        if name == "web_search":
            results = [
                {
                    "title": f"Source {index}",
                    "url": f"https://source{index}.example/research",
                    "snippet": "A searchable source.",
                }
                for index in range(1, 4)
            ]
            data = {"ok": True, "results": results}
        else:
            data = {
                "ok": True,
                "url": args["url"],
                "text": "The test source states a supported fact. More context follows.",
                "cached": False,
            }
        return {"ok": True, "status": "completed", "data": data}


class FakeLLM:
    def __init__(self) -> None:
        self.calls: list[tuple[str | None, str]] = []
        self.cancel_first_extraction = False

    async def chat(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> str:
        instruction = messages[0]["content"]
        user_text = messages[-1]["content"]
        self.calls.append((model, instruction))
        if "Create a research plan" in instruction:
            return json.dumps(
                {
                    "objective": "Understand the example topic using current sources.",
                    "sub_questions": [f"Question {index}" for index in range(1, 5)],
                }
            )
        if "Extract factual claims" in instruction:
            if self.cancel_first_extraction:
                self.cancel_first_extraction = False
                raise asyncio.CancelledError
            page = json.loads(user_text)
            return json.dumps(
                {
                    "claims": [
                        {
                            "claim": "The source supports a testable research fact.",
                            "quote_under_25_words": "The test source states a supported fact.",
                            "url": page["url"],
                        }
                    ]
                }
            )
        claims = json.loads(user_text) if "Compare only" in instruction else None
        if claims is not None:
            ids = [claim["id"] for claim in claims]
            return json.dumps(
                {
                    "agreements": [],
                    "conflicts": [],
                    "weak_evidence": [
                        {"text": "The available sources need further corroboration.", "claim_ids": ids[:1]}
                    ],
                }
            )
        return json.dumps(
            {
                "title": "Research: Example topic",
                "summary": [{"text": "The sources support the stated finding.", "claim_ids": [1]}],
                "findings": [{"text": "The source contains a supported research fact.", "claim_ids": [1]}],
                "technical_explanation": [],
            }
        )


def test_pipeline_persists_stages_and_source_linked_report(
    research_database: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "llm_model_fast", "test-fast")
    monkeypatch.setattr(settings, "llm_model_smart", "test-smart")
    registry = FakeRegistry()
    llm = FakeLLM()

    result = asyncio.run(
        run_research(
            "Example research topic",
            llm_client=llm,  # type: ignore[arg-type]
            tool_registry=registry,  # type: ignore[arg-type]
        )
    )

    assert result["status"] == "completed"
    with research_database() as session:
        job = session.get(ResearchJob, result["job_id"])
        report = session.get(Report, result["report_id"])
        assert job is not None and job.stage == "completed" and job.progress == 100
        assert job.llm_calls == 6
        assert job.pages_fetched == 3
        assert len(job.sub_questions) == 4
        assert report is not None and report.kind == "research"
        assert "## Sources" in report.body_markdown
        assert "https://source1.example/research" in report.body_markdown
        assert all(claim["url"].startswith("https://") for claim in job.claims)
        report_file = tmp_path / report.meta["file"]
        assert report_file.is_file()
        assert report_file.read_text(encoding="utf-8") == report.body_markdown
        memory = session.scalar(
            select(MemoryItem).where(MemoryItem.kind == "research")
        )
        assert memory is not None and str(report.id) in memory.content
    assert [name for name, _, _ in registry.calls].count("web_search") == 4
    assert [name for name, _, _ in registry.calls].count("fetch_page") == 3
    assert all(actor == "research_agent" for _, _, actor in registry.calls)
    assert llm.calls[0][0] == "test-smart"
    assert any(model == "test-fast" for model, _ in llm.calls)


def test_interrupted_job_resumes_from_saved_plan(
    research_database: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.config import settings

    monkeypatch.setattr(settings, "llm_model_fast", "test-fast")
    monkeypatch.setattr(settings, "llm_model_smart", "test-smart")
    registry = FakeRegistry()
    first_llm = FakeLLM()
    first_llm.cancel_first_extraction = True
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            run_research(
                "Example research topic",
                llm_client=first_llm,  # type: ignore[arg-type]
                tool_registry=registry,  # type: ignore[arg-type]
            )
        )
    with research_database() as session:
        job_id = session.scalar(select(ResearchJob.id))
        job = session.get(ResearchJob, job_id)
        assert job is not None and job.status == "interrupted"
        assert job.objective is not None and job.sub_questions

    resumed_llm = FakeLLM()
    result = asyncio.run(
        run_research(
            "Example research topic",
            llm_client=resumed_llm,  # type: ignore[arg-type]
            tool_registry=registry,  # type: ignore[arg-type]
            job_id=job_id,
        )
    )

    assert result["status"] == "completed"
    assert not any("Create a research plan" in instruction for _, instruction in resumed_llm.calls)


def test_report_schema_rejects_claims_that_exceed_quote_limit() -> None:
    from app.agents.research_schemas import ExtractedClaim

    with pytest.raises(ValueError):
        ExtractedClaim(
            claim="A long source claim.",
            quote_under_25_words=" ".join(["word"] * 26),
            url="https://example.com",
        )


def test_default_tool_registry_rejects_unsupported_research_depth() -> None:
    from app.agents.research import run_research

    with pytest.raises(ValueError, match="depth"):
        asyncio.run(run_research("A topic", depth="ultra"))


def test_continuation_job_reuses_prior_claims_and_sources(
    research_database: sessionmaker[Session],
) -> None:
    with research_database() as session:
        prior = Report(
            title="Earlier report",
            kind="research",
            body_markdown="# Earlier report",
            meta={
                "claims": [
                    {
                        "id": 1,
                        "claim": "A supported earlier claim.",
                        "quote_under_25_words": "An exact source quote.",
                        "url": "https://source.example/page",
                        "source_url": "https://source.example/page",
                        "title": "Prior source",
                    }
                ],
                "sources": [
                    {
                        "url": "https://source.example/page",
                        "resolved_url": "https://source.example/page",
                        "title": "Prior source",
                    }
                ],
            },
        )
        session.add(prior)
        session.commit()
        prior_id = prior.id

    job_id = research_state.create_research_job(
        "Continue prior research", "normal", prior_id
    )
    job = research_state.load_research_job(job_id)
    assert job is not None
    assert job.previous_report_id == prior_id
    assert job.claims[0]["claim"] == "A supported earlier claim."
    assert job.sources[0]["reused_from_report"] == prior_id
    assert job.sources[0]["claims_extracted"] is True
