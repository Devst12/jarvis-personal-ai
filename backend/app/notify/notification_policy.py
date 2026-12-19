from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo


def _parse_clock(value: str) -> time:
    try:
        return time.fromisoformat(value)
    except ValueError:
        return time(23, 0)


def is_quiet_time(
    local_now: datetime,
    start_text: str,
    end_text: str,
) -> bool:
    current = local_now.timetz().replace(tzinfo=None)
    start = _parse_clock(start_text)
    end = _parse_clock(end_text)
    if start == end:
        return False
    if start < end:
        return start <= current < end
    return current >= start or current < end


def seconds_until_quiet_end(
    now: datetime,
    zone: ZoneInfo,
    start_text: str,
    end_text: str,
) -> float:
    local_now = now.astimezone(zone)
    end = _parse_clock(end_text)
    end_today = datetime.combine(local_now.date(), end, tzinfo=zone)
    start = _parse_clock(start_text)
    current_clock = local_now.timetz().replace(tzinfo=None)
    overnight = start >= end
    if overnight and current_clock >= start:
        end_today += timedelta(days=1)
    return max(0.0, (end_today - local_now).total_seconds())
