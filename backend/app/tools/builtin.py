from datetime import datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.db import SessionLocal
from app.models import MemoryItem
from app.tools.registry import tool


class EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SaveNoteArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=10_000)


@tool(
    name="current_time",
    description="Return the current local date and time.",
    level=1,
    schema=EmptyArgs,
)
def current_time(_args: EmptyArgs) -> str:
    return datetime.now(ZoneInfo(settings.timezone)).isoformat(timespec="seconds")


@tool(
    name="save_note",
    description="Save a short note in JARVIS memory.",
    level=2,
    schema=SaveNoteArgs,
)
def save_note(args: SaveNoteArgs) -> dict[str, int | str]:
    with SessionLocal() as session:
        note = MemoryItem(kind="note", title=args.title, content=args.content, tags=[])
        session.add(note)
        session.commit()
        return {"id": note.id, "title": note.title}


BUILTIN_TOOLS = (current_time, save_note)
