from __future__ import annotations

import re
from zoneinfo import ZoneInfo

from apscheduler.triggers.base import BaseTrigger
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

_FIELD_PATTERN = re.compile(r"^(weeks|days|hours|minutes|seconds)=([1-9][0-9]*)$")


def parse_schedule(value: str, timezone: ZoneInfo) -> BaseTrigger:
    """Parse 'cron: minute hour day month weekday' or 'interval: hours=3'."""
    kind, separator, expression = value.partition(":")
    if not separator or not expression.strip():
        raise ValueError("Schedule must start with 'cron:' or 'interval:'.")
    expression = expression.strip()
    if kind.strip().lower() == "cron":
        try:
            return CronTrigger.from_crontab(expression, timezone=timezone)
        except ValueError as exc:
            raise ValueError("Cron schedule must contain five valid fields.") from exc
    if kind.strip().lower() != "interval":
        raise ValueError("Schedule type must be 'cron' or 'interval'.")

    fields: dict[str, int] = {}
    for raw_field in expression.split(","):
        match = _FIELD_PATTERN.fullmatch(raw_field.strip())
        if match is None or match.group(1) in fields:
            raise ValueError("Interval fields use unique positive units, such as hours=3.")
        fields[match.group(1)] = int(match.group(2))
    if not fields:
        raise ValueError("Interval schedule needs at least one positive unit.")
    try:
        return IntervalTrigger(timezone=timezone, **fields)
    except (TypeError, ValueError) as exc:
        raise ValueError("Interval schedule is invalid.") from exc
