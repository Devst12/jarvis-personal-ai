from collections.abc import Sequence
from typing import Any

from app.models import Message

MAX_HISTORY_MESSAGES = 20
MAX_PROMPT_TOKENS = 2_500


def approximate_token_count(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def build_chat_messages(
    system_prompt: str, history: Sequence[Message]
) -> list[dict[str, str]]:
    system_tokens = approximate_token_count(system_prompt)
    budget = max(0, MAX_PROMPT_TOKENS - system_tokens)
    selected: list[dict[str, str]] = []

    for stored_message in reversed(history[-MAX_HISTORY_MESSAGES:]):
        content = stored_message.content
        message_tokens = approximate_token_count(content)
        if message_tokens <= budget:
            selected.append({"role": stored_message.role, "content": content})
            budget -= message_tokens
            continue
        if budget > 0 and not selected:
            selected.append({"role": stored_message.role, "content": content[: budget * 4]})
        break

    selected.reverse()
    return [{"role": "system", "content": system_prompt}, *selected]
