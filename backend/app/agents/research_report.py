from datetime import datetime, timezone
import re

from app.config import settings
from app.db import SessionLocal
from app.models import MemoryItem, Report
from app.agents.research_schemas import (
    EvidenceComparison,
    ResearchReportDraft,
)
from app.agents.research_state import ResearchJobState
from app.models import ResearchJob


def _render_statement(
    statement: dict[str, object], claims_by_id: dict[int, dict[str, object]],
    source_numbers: dict[str, int],
) -> str:
    urls = list(dict.fromkeys(
        str(claims_by_id[claim_id]["url"]) for claim_id in statement["claim_ids"]
    ))
    citations = " ".join(f"[{source_numbers[url]}]({url})" for url in urls)
    return f"- {statement['text']} {citations}"


def render_research_report(
    job: ResearchJobState,
    draft: ResearchReportDraft,
    comparison: EvidenceComparison,
) -> str:
    claims_by_id = {int(item["id"]): item for item in job.claims}
    source_numbers: dict[str, int] = {}
    for item in job.claims:
        url = str(item["url"])
        if url not in source_numbers:
            source_numbers[url] = len(source_numbers) + 1

    lines = [
        f"# {draft.title}",
        "",
        f"Topic: {job.topic}",
        f"Objective: {job.objective or job.topic}",
        f"Depth: {job.depth}",
        "",
        "## Executive summary",
    ]
    lines.extend(_render_statement(item.model_dump(), claims_by_id, source_numbers) for item in draft.summary)
    lines.extend(["", "## Key findings"])
    lines.extend(_render_statement(item.model_dump(), claims_by_id, source_numbers) for item in draft.findings)
    lines.extend(["", "## Technical explanation"])
    lines.extend(
        _render_statement(item.model_dump(), claims_by_id, source_numbers)
        for item in draft.technical_explanation
    )
    if draft.comparison_table:
        lines.extend(
            [
                "",
                "## Comparison table",
                "| Option | Strengths | Limitations | Evidence |",
                "| --- | --- | --- | --- |",
            ]
        )
        for row in draft.comparison_table:
            urls = list(dict.fromkeys(
                str(claims_by_id[claim_id]["url"]) for claim_id in row.claim_ids
            ))
            citations = " ".join(
                f"[{source_numbers[url]}]({url})" for url in urls
            )
            cells = [row.option, row.strengths, row.limitations, citations]
            lines.append("| " + " | ".join(value.replace("|", "\\|") for value in cells) + " |")
    if comparison.agreements:
        lines.extend(["", "## Where sources agree"])
        lines.extend(
            _render_statement(item.model_dump(), claims_by_id, source_numbers)
            for item in comparison.agreements
        )
    lines.extend(["", "## Conflicting or uncertain claims"])
    uncertain = [*comparison.conflicts, *comparison.weak_evidence]
    if uncertain:
        lines.extend(
            _render_statement(item.model_dump(), claims_by_id, source_numbers)
            for item in uncertain
        )
    else:
        lines.append("- The comparison pass found no conflicts or weak evidence.")
    if job.limit_notes:
        lines.extend(["", "## Research limits"])
        lines.extend(f"- {note}" for note in job.limit_notes)
    lines.extend(["", "## Sources"])
    for url, number in source_numbers.items():
        title = next(
            (str(source.get("title") or url) for source in job.sources
             if source.get("resolved_url", source.get("url")) == url),
            url,
        )
        quote = next(
            (str(claim["quote_under_25_words"]) for claim in job.claims if claim["url"] == url),
            "",
        )
        access_date = datetime.now(timezone.utc).date().isoformat()
        lines.append(f"{number}. [{title}]({url}) — accessed {access_date} UTC")
        if quote:
            lines.append(f'   Evidence excerpt: "{quote}"')
    lines.extend(["", "## Suggested follow-up research"])
    if draft.suggested_followups:
        lines.extend(f"- {question}" for question in draft.suggested_followups)
    else:
        lines.append("- No follow-up questions were suggested.")
    lines.extend([
        "",
        f"Research job {job.id}; {job.pages_fetched} pages opened; {job.llm_calls} model calls.",
    ])
    return "\n".join(lines).strip() + "\n"


def save_research_report(
    job: ResearchJobState,
    draft: ResearchReportDraft,
    comparison: EvidenceComparison,
) -> int:
    valid_claim_ids = {int(item["id"]) for item in job.claims}
    statements = [*draft.summary, *draft.findings, *draft.technical_explanation,
                  *comparison.agreements, *comparison.conflicts, *comparison.weak_evidence]
    if any(set(statement.claim_ids) - valid_claim_ids for statement in statements):
        raise ValueError("Research report referenced a claim without a verified source.")
    if any(set(row.claim_ids) - valid_claim_ids for row in draft.comparison_table):
        raise ValueError("Research comparison table referenced an unsupported claim.")
    markdown = render_research_report(job, draft, comparison)
    slug = re.sub(r"[^a-z0-9]+", "-", job.topic.casefold()).strip("-")[:60] or "research"
    date_stamp = datetime.now(timezone.utc).date().isoformat()
    with SessionLocal() as session:
        job_row = session.get(ResearchJob, job.id)
        if job_row is None:
            raise LookupError("Research job was not found.")
        if job_row.report_id is not None:
            return job_row.report_id
        file_name = f"research-{slug}-{date_stamp}.md"
        file_path = settings.data_dir / "reports" / file_name
        suffix = 1
        while file_path.exists():
            suffix += 1
            file_name = f"research-{slug}-{date_stamp}-{suffix}.md"
            file_path = settings.data_dir / "reports" / file_name
        relative_path = file_path.relative_to(settings.data_dir.parent).as_posix()
        report = Report(
            title=draft.title,
            kind="research",
            body_markdown=markdown,
            created_at=datetime.now(timezone.utc),
            meta={
                "job_id": job.id,
                "topic": job.topic,
                "depth": job.depth,
                "objective": job.objective,
                "claims": job.claims,
                "comparison": comparison.model_dump(),
                "sources": job.sources,
                "limit_notes": job.limit_notes,
                "file": relative_path,
                "summary": [item.text for item in draft.summary],
                "sub_questions": job.sub_questions,
            },
        )
        session.add(report)
        session.flush()
        summary = " ".join(item.text for item in draft.summary)[:1500]
        memory = MemoryItem(
            kind="research",
            title=draft.title[:200],
            content=f"Report {report.id}. Topic: {job.topic}. {summary}",
            tags=["research", slug, f"report:{report.id}"],
        )
        session.add(memory)
        job_row.report_id = report.id
        job_row.status = "completed"
        job_row.stage = "completed"
        job_row.progress = 100
        job_row.error = None
        job_row.updated_at = datetime.now(timezone.utc)
        try:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(markdown, encoding="utf-8")
            session.commit()
        except Exception:
            session.rollback()
            file_path.unlink(missing_ok=True)
            raise
        return report.id
