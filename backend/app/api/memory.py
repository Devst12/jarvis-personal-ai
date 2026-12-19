from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.memory import store
from app.models import MemoryItem

router = APIRouter()


class MemoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["preference", "project", "decision", "research", "note"]
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=10_000)
    tags: list[str] = Field(default_factory=list, max_length=20)


def _serialize(item: MemoryItem) -> dict[str, object]:
    return {
        "id": item.id,
        "kind": item.kind,
        "title": item.title,
        "content": item.content,
        "tags": item.tags,
        "created_at": item.created_at,
    }


@router.get("/memory")
def list_memory(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
    kind: Literal["preference", "project", "decision", "research", "note"] | None = None,
    q: str | None = Query(default=None, min_length=1, max_length=500),
) -> list[dict[str, object]]:
    items = (
        store.search(q, limit=limit, offset=offset, kind=kind)
        if q
        else store.list_recent(limit=limit, offset=offset, kind=kind)
    )
    return [_serialize(item) for item in items]


@router.get("/memory/search")
def search_memory(
    q: str = Query(min_length=1, max_length=500),
    limit: int = Query(default=10, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
    kind: Literal["preference", "project", "decision", "research", "note"] | None = None,
) -> list[dict[str, object]]:
    return [_serialize(item) for item in store.search(q, limit, offset, kind)]


@router.post("/memory", status_code=status.HTTP_201_CREATED)
def add_memory(payload: MemoryRequest) -> dict[str, object]:
    item = store.add(payload.kind, payload.title, payload.content, payload.tags)
    return _serialize(item)


@router.put("/memory/{memory_id}")
def update_memory(memory_id: int, payload: MemoryRequest) -> dict[str, object]:
    item = store.update(
        memory_id,
        payload.kind,
        payload.title,
        payload.content,
        payload.tags,
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Memory item not found")
    return _serialize(item)


@router.delete("/memory/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(memory_id: int) -> Response:
    if not store.delete(memory_id):
        raise HTTPException(status_code=404, detail="Memory item not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
