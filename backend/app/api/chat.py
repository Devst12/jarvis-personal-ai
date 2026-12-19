import logging
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.brain.chat import build_chat_messages
from app.brain.llm import LLMClient, LLMConfigurationError, LLMProviderError
from app.config import PROJECT_ROOT
from app.db import SessionLocal
from app.models import Conversation, Message

logger = logging.getLogger(__name__)
router = APIRouter()


class ChatRequest(BaseModel):
    conversation_id: int | None = None
    message: str = Field(min_length=1, max_length=20_000)
    source: Literal["api", "telegram", "dashboard", "voice"] = "api"


def get_llm_client(request: Request) -> LLMClient:
    return request.app.state.llm_client


def _system_prompt() -> str:
    prompt_path = PROJECT_ROOT / "backend" / "app" / "brain" / "prompts" / "system.md"
    return prompt_path.read_text(encoding="utf-8").strip()


@router.post("/chat")
async def chat(
    payload: ChatRequest,
    llm_client: LLMClient = Depends(get_llm_client),
) -> dict[str, int | str]:
    with SessionLocal() as session:
        if payload.conversation_id is None:
            conversation = Conversation()
            session.add(conversation)
            session.flush()
        else:
            conversation = session.get(Conversation, payload.conversation_id)
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found")

        conversation_id = conversation.id
        session.add(
            Message(
                conversation_id=conversation_id,
                role="user",
                content=payload.message,
            )
        )
        session.commit()

        history = list(
            session.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.id.desc())
                .limit(20)
            ).all()
        )
        history.reverse()
        prompt_messages = build_chat_messages(_system_prompt(), history)

    try:
        reply = await llm_client.chat(prompt_messages, temperature=0.3)
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except LLMProviderError as exc:
        logger.warning("LLM chat request failed: %s", exc)
        raise HTTPException(status_code=502, detail="The AI provider could not complete the request") from exc

    with SessionLocal() as session:
        session.add(
            Message(conversation_id=conversation_id, role="assistant", content=reply)
        )
        session.commit()

    return {"conversation_id": conversation_id, "reply": reply}


@router.get("/conversations")
def list_conversations() -> list[dict[str, int | str | datetime]]:
    with SessionLocal() as session:
        rows = session.execute(
            select(
                Conversation.id,
                Conversation.created_at,
                func.count(Message.id).label("message_count"),
            )
            .outerjoin(Message, Message.conversation_id == Conversation.id)
            .group_by(Conversation.id)
            .order_by(Conversation.id.desc())
            .limit(100)
        ).all()
    return [
        {
            "id": row.id,
            "created_at": row.created_at,
            "message_count": row.message_count,
        }
        for row in rows
    ]


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int) -> dict[str, object]:
    with SessionLocal() as session:
        conversation = session.get(Conversation, conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        messages = session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.asc())
        ).all()
        return {
            "id": conversation.id,
            "created_at": conversation.created_at,
            "messages": [
                {
                    "id": message.id,
                    "role": message.role,
                    "content": message.content,
                    "created_at": message.created_at,
                }
                for message in messages
            ],
        }
