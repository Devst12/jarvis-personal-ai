from app.brain.chat import MAX_HISTORY_MESSAGES, build_chat_messages
from app.models import Message


def test_prompt_keeps_only_the_most_recent_twenty_messages() -> None:
    history = [
        Message(role="user", content=f"message-{index}")
        for index in range(MAX_HISTORY_MESSAGES + 2)
    ]

    prompt = build_chat_messages("Be concise.", history)
    contents = [message["content"] for message in prompt]

    assert prompt[0] == {"role": "system", "content": "Be concise."}
    assert len(prompt) == MAX_HISTORY_MESSAGES + 1
    assert "message-0" not in contents
    assert "message-1" not in contents
    assert "message-2" in contents
    assert "message-21" in contents
