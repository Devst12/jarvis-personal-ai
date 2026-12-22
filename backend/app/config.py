import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from weakref import WeakKeyDictionary

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: str = "development"
    data_dir: Path = PROJECT_ROOT / "data"
    db_path: Path | None = None
    log_level: str = "INFO"
    api_token: str = Field(min_length=1)
    timezone: str = "Asia/Kathmandu"
    quiet_hours_start: str = "23:00"
    quiet_hours_end: str = "06:00"
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model_fast: str | None = None
    llm_model_smart: str | None = None
    llm_max_requests_per_minute: int = Field(default=10, ge=1)
    tool_allowlist: list[str] = Field(default_factory=list)
    telegram_bot_token: str | None = None
    telegram_allowed_chat_id: str | None = None
    github_token: str | None = None
    github_max_inactive_days: int = Field(default=365, ge=30, le=3650)
    voice_offline: bool = False
    voice_stt_model: str = "base"
    idle_summaries: bool = True
    idle_summaries_min_free_ram_mb: int = Field(default=1024, ge=256, le=65536)

    @model_validator(mode="after")
    def prepare_paths(self) -> "Settings":
        self.data_dir = self.data_dir.expanduser()
        if not self.data_dir.is_absolute():
            self.data_dir = PROJECT_ROOT / self.data_dir
        if self.db_path is None:
            self.db_path = self.data_dir / "jarvis.db"
        else:
            self.db_path = self.db_path.expanduser()
            if not self.db_path.is_absolute():
                self.db_path = PROJECT_ROOT / self.db_path
        for directory in (
            self.data_dir,
            self.data_dir / "logs",
            self.data_dir / "reports",
            self.data_dir / "backups",
        ):
            directory.mkdir(parents=True, exist_ok=True)
        return self


settings = Settings()


_http_semaphores: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    WeakKeyDictionary()
)
_search_semaphores: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    WeakKeyDictionary()
)


@asynccontextmanager
async def outbound_http_slot() -> AsyncIterator[None]:
    """Limit concurrent monitor HTTP requests to five per running event loop."""
    loop = asyncio.get_running_loop()
    semaphore = _http_semaphores.get(loop)
    if semaphore is None:
        semaphore = asyncio.Semaphore(5)
        _http_semaphores[loop] = semaphore
    async with semaphore:
        yield


@asynccontextmanager
async def outbound_search_slot() -> AsyncIterator[None]:
    """Keep DDGS's two-engine calls within four concurrent requests total."""
    loop = asyncio.get_running_loop()
    semaphore = _search_semaphores.get(loop)
    if semaphore is None:
        semaphore = asyncio.Semaphore(2)
        _search_semaphores[loop] = semaphore
    async with semaphore:
        yield
