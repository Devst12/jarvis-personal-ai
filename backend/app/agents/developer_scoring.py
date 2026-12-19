from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import settings

_INSTALL_TERMS = ("install", "installation", "getting started", "quickstart", "quick start")
_EXAMPLE_TERMS = ("example", "examples", "usage", "demo", "tutorial")


def parse_github_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def repository_is_eligible(
    repository: dict[str, Any],
    now: datetime | None = None,
    max_inactive_days: int | None = None,
) -> bool:
    if repository.get("archived") or not repository.get("license"):
        return False
    pushed_at = parse_github_datetime(repository.get("pushed_at"))
    if pushed_at is None:
        return False
    current = now or datetime.now(timezone.utc)
    current = current.replace(tzinfo=timezone.utc) if current.tzinfo is None else current.astimezone(timezone.utc)
    inactive_days = max_inactive_days or settings.github_max_inactive_days
    return pushed_at >= current - timedelta(days=inactive_days)


def score_repository(
    repository: dict[str, Any],
    now: datetime | None = None,
    max_inactive_days: int | None = None,
) -> dict[str, Any] | None:
    if not repository_is_eligible(repository, now, max_inactive_days):
        return None
    current = now or datetime.now(timezone.utc)
    current = current.replace(tzinfo=timezone.utc) if current.tzinfo is None else current.astimezone(timezone.utc)
    pushed_at = parse_github_datetime(repository.get("pushed_at"))
    assert pushed_at is not None
    allowed_days = max_inactive_days or settings.github_max_inactive_days
    inactive_days = max(0, (current - pushed_at).days)
    stars = max(0, int(repository.get("stars") or 0))
    forks = max(0, int(repository.get("forks") or 0))
    open_issues = max(0, int(repository.get("open_issues_count") or 0))
    readme = str(repository.get("readme") or "")
    normalized_readme = readme.casefold()

    star_score = min(25.0, 25.0 * math.log10(stars + 1) / 6.0)
    activity_score = 20.0 * max(0.0, 1.0 - inactive_days / allowed_days)
    length_score = min(10.0, len(readme) / 1000.0)
    install_score = 8.0 if any(term in normalized_readme for term in _INSTALL_TERMS) else 0.0
    example_score = 7.0 if any(term in normalized_readme for term in _EXAMPLE_TERMS) else 0.0
    readme_score = min(25.0, length_score + install_score + example_score)
    license_score = 10.0 if _license_spdx(repository.get("license")) else 7.0
    issue_ratio = open_issues / max(1, stars)
    if issue_ratio <= 0.1:
        issue_score = 10.0
    elif issue_ratio <= 0.5:
        issue_score = 8.0
    elif issue_ratio <= 1.0:
        issue_score = 5.0
    else:
        issue_score = 2.0
    fork_ratio = forks / max(1, stars)
    if 0.05 <= fork_ratio <= 0.5:
        fork_score = 10.0
    elif fork_ratio <= 1.0:
        fork_score = 6.0
    else:
        fork_score = 2.0
    score = round(
        star_score + activity_score + readme_score + license_score + issue_score + fork_score
    )
    description = str(repository.get("description") or "").strip()
    purpose = description or _readme_purpose(readme)
    license_data = repository.get("license")
    if isinstance(license_data, dict):
        license_name = str(license_data.get("spdx_id") or license_data.get("name") or license_data.get("key") or "Unknown")
    else:
        license_name = str(license_data)
    return {
        "name": str(repository.get("full_name") or "Unknown repository"),
        "purpose": purpose[:220],
        "stars": stars,
        "last_push": pushed_at.date().isoformat(),
        "license": license_name[:100],
        "score": max(0, min(100, score)),
        "url": str(repository.get("url") or ""),
        "readme_quality": round(readme_score, 1),
        "score_breakdown": {
            "stars": round(star_score, 1),
            "activity": round(activity_score, 1),
            "readme": round(readme_score, 1),
            "license": license_score,
            "issue_health": issue_score,
            "fork_star_ratio": fork_score,
        },
        "_readme": readme[:20_000],
    }


def _license_spdx(value: object) -> str | None:
    if isinstance(value, dict):
        return str(value.get("spdx_id") or "").strip() or None
    if isinstance(value, str):
        return value.strip() or None
    return None


def _readme_purpose(readme: str) -> str:
    for line in readme.splitlines():
        clean = re.sub(r"^[#>*\s-]+", "", line).strip()
        if clean and not clean.startswith(("[", "!")):
            return clean
    return "Purpose not stated in the repository description or README."
