from datetime import datetime, timezone
from typing import Literal

from app.db import SessionLocal
from app.models import Notification

Priority = Literal["low", "normal", "high"]


async def notify(
    event_type: str,
    title: str,
    body: str,
    priority: Priority,
    service: object | None = None,
) -> dict[str, int | str]:
    if priority not in {"low", "normal", "high"}:
        raise ValueError("Notification priority must be low, normal, or high.")
    with SessionLocal() as session:
        notification = Notification(
            event_type=event_type[:100],
            title=title[:500],
            body=body,
            priority=priority,
            status="stored" if priority == "low" else "pending",
            created_at=datetime.now(timezone.utc),
        )
        session.add(notification)
        session.commit()
        notification_id = notification.id

    status = "stored" if priority == "low" else "pending"
    dispatch = getattr(service, "dispatch_notification", None)
    if priority != "low" and callable(dispatch):
        status = await dispatch(notification_id)
    return {"id": notification_id, "status": status}
