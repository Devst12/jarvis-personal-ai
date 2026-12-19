from pydantic import BaseModel, ConfigDict, Field, field_validator


class RepositorySearchPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    queries: list[str] = Field(min_length=3, max_length=5)

    @field_validator("queries")
    @classmethod
    def clean_queries(cls, queries: list[str]) -> list[str]:
        result = [query.strip() for query in queries]
        if any(not query or len(query) > 256 for query in result):
            raise ValueError("Repository search queries must be 1 to 256 characters.")
        if len({query.casefold() for query in result}) != len(result):
            raise ValueError("Repository search queries must be unique.")
        return result


class RepositoryVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository: str = Field(min_length=3, max_length=204)
    lines: list[str] = Field(min_length=3, max_length=3)

    @field_validator("lines")
    @classmethod
    def validate_lines(cls, lines: list[str]) -> list[str]:
        normalized = [line.strip() for line in lines]
        if any(not line or len(line) > 300 for line in normalized):
            raise ValueError("Each repository verdict line must be 1 to 300 characters.")
        return normalized


class RepositoryVerdicts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdicts: list[RepositoryVerdict] = Field(min_length=1, max_length=10)
