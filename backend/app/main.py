import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.chat import router as chat_router
from app.api.memory import router as memory_router
from app.api.news import router as news_router
from app.api.research import router as research_router
from app.api.tools import router as tools_router
from app.api.tasks import router as tasks_router
from app.api.dashboard import router as dashboard_router
from app.api.settings import router as settings_router
from app.api.voice import router as voice_router
from app.api.autostart import router as autostart_router
from app.brain.llm import LLMClient
from app.agents.research_runner import ResearchRunner
from app.agents.developer import find_projects
from app.agents.idle_summaries import IdleSummaryService
from app.config import settings
from app.db import engine, init_db
from app.logging_setup import configure_logging
from app.notify.telegram import TelegramBot
from app.scheduler.engine import SchedulerEngine
from app.tools.registry import create_default_registry
from app.tools.research_tools import make_start_research_tool
from app.settings_store import apply_persisted_settings

APP_VERSION = "0.1.0"
_STARTED_AT = time.monotonic()


async def require_api_token(
    authorization: str | None = Header(default=None),
) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    supplied_token = authorization.removeprefix("Bearer ").strip()
    if not supplied_token or not secrets.compare_digest(supplied_token, settings.api_token):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    configure_logging(settings.data_dir / "logs" / "jarvis.log", settings.log_level)
    init_db()
    apply_persisted_settings()
    _app.state.llm_client = LLMClient()
    idle_summary_service = IdleSummaryService(_app.state.llm_client)
    _app.state.idle_summary_service = idle_summary_service
    _app.state.tool_registry = create_default_registry()
    research_runner = ResearchRunner(
        _app.state.llm_client, _app.state.tool_registry
    )
    _app.state.research_runner = research_runner
    _app.state.tool_registry.register_function(
        make_start_research_tool(research_runner)
    )

    async def telegram_chat_handler(
        message: str, conversation_id: int
    ) -> dict[str, object]:
        from app.api.chat import ChatRequest, chat as chat_endpoint

        return await chat_endpoint(
            ChatRequest(
                conversation_id=conversation_id,
                message=message,
                source="telegram",
            ),
            llm_client=_app.state.llm_client,
            registry=_app.state.tool_registry,
            idle_summary_service=idle_summary_service,
        )

    async def project_finder(goal: str) -> dict[str, object]:
        return await find_projects(
            goal,
            llm_client=_app.state.llm_client,
            tool_registry=_app.state.tool_registry,
        )

    telegram_bot = TelegramBot(
        settings.telegram_bot_token,
        settings.telegram_allowed_chat_id,
        chat_handler=telegram_chat_handler,
        tool_registry=_app.state.tool_registry,
        research_runner=research_runner,
        project_finder=project_finder,
    )
    research_runner.set_completion_notifier(telegram_bot.send_research_completion)
    _app.state.telegram_bot = telegram_bot
    _app.state.tool_registry.set_approval_notifier(
        telegram_bot.send_approval_request
    )
    scheduler = SchedulerEngine(
        notification_service=telegram_bot,
        idle_summary_service=idle_summary_service,
    )
    _app.state.scheduler = scheduler
    _app.state.tool_registry.set_scheduler_change_notifier(
        scheduler.apply_monitor_task_change
    )
    await scheduler.start()
    await research_runner.resume_pending()
    await telegram_bot.start()
    try:
        yield
    finally:
        scheduler.shutdown()
        await research_runner.close()
        await telegram_bot.stop()


app = FastAPI(title="JARVIS API", version=APP_VERSION, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
api_router = APIRouter(prefix="/api", dependencies=[Depends(require_api_token)])
api_router.include_router(chat_router)
api_router.include_router(memory_router)
api_router.include_router(news_router)
api_router.include_router(tools_router)
api_router.include_router(tasks_router)
api_router.include_router(research_router)
api_router.include_router(dashboard_router)
api_router.include_router(settings_router)
api_router.include_router(voice_router)
api_router.include_router(autostart_router)


@app.get("/health")
def health() -> dict[str, object]:
    database_ok = False
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        database_ok = True
    except Exception:
        database_ok = False

    return {
        "status": "ok" if database_ok else "degraded",
        "version": APP_VERSION,
        "utc_time": datetime.now(timezone.utc).isoformat(),
        "database_ok": database_ok,
        "uptime_seconds": round(time.monotonic() - _STARTED_AT, 2),
    }


@api_router.get("/ping")
def ping() -> dict[str, bool]:
    return {"ok": True}


app.include_router(api_router)
