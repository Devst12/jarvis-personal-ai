from pydantic import BaseModel, ConfigDict, Field, field_validator


class ResearchPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective: str = Field(min_length=10, max_length=1000)
    sub_questions: list[str] = Field(min_length=4, max_length=8)

    @field_validator("sub_questions")
    @classmethod
    def unique_questions(cls, questions: list[str]) -> list[str]:
        normalized = [question.strip() for question in questions]
        if any(not question or len(question) > 500 for question in normalized):
            raise ValueError("Sub-questions must be non-empty and at most 500 characters.")
        if len({question.casefold() for question in normalized}) != len(normalized):
            raise ValueError("Sub-questions must be unique.")
        return normalized


class ExtractedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim: str = Field(min_length=5, max_length=500)
    quote_under_25_words: str = Field(min_length=1, max_length=250)
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("quote_under_25_words")
    @classmethod
    def quote_is_short(cls, quote: str) -> str:
        if len(quote.split()) > 25:
            raise ValueError("Evidence quotes must contain 25 words or fewer.")
        return quote


class PageClaims(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[ExtractedClaim] = Field(max_length=3)


class LinkedStatement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=5, max_length=1500)
    claim_ids: list[int] = Field(min_length=1, max_length=20)

    @field_validator("claim_ids")
    @classmethod
    def unique_claim_ids(cls, claim_ids: list[int]) -> list[int]:
        if any(claim_id < 1 for claim_id in claim_ids):
            raise ValueError("Claim ids must be positive.")
        return list(dict.fromkeys(claim_ids))


class EvidenceComparison(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agreements: list[LinkedStatement] = Field(max_length=12)
    conflicts: list[LinkedStatement] = Field(max_length=12)
    weak_evidence: list[LinkedStatement] = Field(max_length=12)


class ComparisonRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    option: str = Field(min_length=1, max_length=200)
    strengths: str = Field(min_length=1, max_length=500)
    limitations: str = Field(min_length=1, max_length=500)
    claim_ids: list[int] = Field(min_length=1, max_length=12)


class ResearchReportDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=5, max_length=300)
    summary: list[LinkedStatement] = Field(min_length=1, max_length=5)
    findings: list[LinkedStatement] = Field(min_length=1, max_length=12)
    technical_explanation: list[LinkedStatement] = Field(max_length=12)
    comparison_table: list[ComparisonRow] = Field(default_factory=list, max_length=12)
    suggested_followups: list[str] = Field(default_factory=list, max_length=8)
