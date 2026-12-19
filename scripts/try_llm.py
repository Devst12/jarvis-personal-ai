import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.brain.llm import LLMClient  # noqa: E402


async def main() -> None:
    reply = await LLMClient().chat(
        [{"role": "user", "content": "Say hello in one sentence."}],
        temperature=0.3,
    )
    print(reply)


if __name__ == "__main__":
    asyncio.run(main())
