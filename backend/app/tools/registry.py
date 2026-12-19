import inspect
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, cast

from pydantic import BaseModel, ValidationError
from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.db import SessionLocal
from app.models import PendingApproval, ToolLog
from app.permissions import permission_allows_automatic_run

logger = logging.getLogger(__name__)
ToolFunction = Callable[..., Any]
ApprovalNotifier = Callable[[int, str, dict[str, Any]], Awaitable[None]]
SchedulerChangeNotifier = Callable[[str, int], None]


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    level: int
    schema: type[BaseModel]
    function: ToolFunction


def tool(
    name: str,
    description: str,
    level: int,
    schema: type[BaseModel],
) -> Callable[[ToolFunction], ToolFunction]:
    if not name or level not in (1, 2, 3, 4):
        raise ValueError("Tools need a name and permission level from 1 to 4.")

    def decorate(function: ToolFunction) -> ToolFunction:
        definition = ToolDefinition(name, description, level, schema, function)
        setattr(function, "__jarvis_tool_definition__", definition)
        return function

    return decorate


def _redact(value: Any) -> Any:
    secret_markers = ("secret", "token", "password", "api_key", "authorization")
    if isinstance(value, dict):
        return {
            str(key): "[REDACTED]"
            if any(marker in str(key).lower() for marker in secret_markers)
            else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


class ToolRegistry:
    def __init__(
        self,
        functions: Sequence[ToolFunction] = (),
        approval_notifier: ApprovalNotifier | None = None,
    ) -> None:
        self._definitions: dict[str, ToolDefinition] = {}
        self._approval_notifier = approval_notifier
        self._scheduler_change_notifier: SchedulerChangeNotifier | None = None
        for function in functions:
            self.register_function(function)

    def set_approval_notifier(
        self, notifier: ApprovalNotifier | None
    ) -> None:
        self._approval_notifier = notifier

    def set_scheduler_change_notifier(
        self, notifier: SchedulerChangeNotifier | None
    ) -> None:
        self._scheduler_change_notifier = notifier

    def register_function(self, function: ToolFunction) -> None:
        definition = getattr(function, "__jarvis_tool_definition__", None)
        if not isinstance(definition, ToolDefinition):
            raise ValueError("Tool function must be decorated with @tool.")
        if definition.name in self._definitions:
            raise ValueError(f"Tool name already registered: {definition.name}")
        self._definitions[definition.name] = definition

    def list_tools(self, max_level: int = 4) -> list[dict[str, Any]]:
        return [
            {
                "name": definition.name,
                "description": definition.description,
                "level": definition.level,
                "parameters": definition.schema.model_json_schema(),
            }
            for definition in self._definitions.values()
            if definition.level <= max_level
        ]

    def get_tool(self, name: str) -> ToolDefinition:
        return self._definitions[name]

    async def run_tool(
        self, name: str, args: dict[str, Any], actor: str
    ) -> dict[str, Any]:
        started_at = time.monotonic()
        definition = self._definitions.get(name)
        if definition is None:
            self._write_log(name, 0, args, "not_found", started_at)
            return self._result(False, "not_found", error="Tool is not registered.")

        try:
            validated = definition.schema.model_validate(args)
        except ValidationError:
            self._write_log(name, definition.level, args, "invalid_args", started_at)
            return self._result(
                False, "invalid_args", error="Arguments do not match the tool schema."
            )

        validated_args = validated.model_dump(mode="json")
        allowed = permission_allows_automatic_run(
            definition.level, definition.name, settings.tool_allowlist
        )
        if definition.level == 4:
            approval_id = self._create_approval(definition, validated_args, actor)
            if self._approval_notifier is not None:
                try:
                    await self._approval_notifier(
                        approval_id, definition.name, validated_args
                    )
                except Exception as exc:
                    logger.warning(
                        "Approval notification failed (%s).", type(exc).__name__
                    )
            self._write_log(
                name, definition.level, validated_args, "needs_approval", started_at
            )
            return self._result(
                False,
                "needs_approval",
                data={"approval_id": approval_id},
                error=None,
            )
        if not allowed:
            self._write_log(name, definition.level, validated_args, "denied", started_at)
            return self._result(False, "denied", error="Tool is not on the execute allowlist.")

        result = await self._execute(definition, validated_args, started_at)
        self._notify_scheduler_change(name, result.get("data"), result.get("ok"))
        return result

    def _notify_scheduler_change(
        self, name: str, data: Any, succeeded: bool
    ) -> None:
        if not succeeded or self._scheduler_change_notifier is None:
            return
        if name not in {"add_monitor", "remove_monitor"} or not isinstance(data, dict):
            return
        try:
            task_id = int(data.get("task_id", 0))
        except (TypeError, ValueError):
            return
        if task_id > 0:
            action = "remove" if name == "remove_monitor" else "reschedule"
            try:
                self._scheduler_change_notifier(action, task_id)
            except Exception as exc:
                logger.warning(
                    "Scheduler update after monitor change failed (%s).",
                    type(exc).__name__,
                )

    async def approve(self, approval_id: int, actor: str) -> dict[str, Any]:
        expire_pending_approvals()
        with SessionLocal() as session:
            claimed = session.execute(
                update(PendingApproval)
                .where(
                    PendingApproval.id == approval_id,
                    PendingApproval.status == "pending",
                )
                .values(status="approved", reviewed_by=actor, reviewed_at=datetime.now(timezone.utc))
            )
            if claimed.rowcount != 1:
                exists = session.get(PendingApproval, approval_id)
                if exists is None:
                    return self._result(False, "not_found", error="Approval was not found.")
                return self._result(False, "already_reviewed", error="Approval is no longer pending.")
            approval = session.get(PendingApproval, approval_id)
            if approval is None:
                return self._result(False, "not_found", error="Approval was not found.")
            tool_name = approval.tool_name
            args = dict(approval.args_json)
            session.commit()

        definition = self._definitions.get(tool_name)
        if definition is None:
            result = self._result(False, "failed", error="The approved tool is no longer registered.")
        else:
            result = await self._execute(definition, args, time.monotonic())

        with SessionLocal() as session:
            approval = session.get(PendingApproval, approval_id)
            if approval is not None:
                approval.status = "completed" if result["ok"] else "failed"
                approval.result_json = _redact(result)
                session.commit()
        return result

    def reject(self, approval_id: int, actor: str) -> dict[str, Any]:
        expire_pending_approvals()
        with SessionLocal() as session:
            rejected = session.execute(
                update(PendingApproval)
                .where(
                    PendingApproval.id == approval_id,
                    PendingApproval.status == "pending",
                )
                .values(status="rejected", reviewed_by=actor, reviewed_at=datetime.now(timezone.utc))
            )
            if rejected.rowcount != 1:
                exists = session.get(PendingApproval, approval_id)
                if exists is None:
                    return self._result(False, "not_found", error="Approval was not found.")
                return self._result(False, "already_reviewed", error="Approval is no longer pending.")
            session.commit()
        return self._result(True, "rejected", data={"approval_id": approval_id})

    async def _execute(
        self,
        definition: ToolDefinition,
        args: dict[str, Any],
        started_at: float,
    ) -> dict[str, Any]:
        try:
            validated = definition.schema.model_validate(args)
            value = definition.function(validated)
            data = await value if inspect.isawaitable(value) else value
            self._write_log(definition.name, definition.level, args, "completed", started_at)
            return self._result(True, "completed", data=data)
        except Exception as exc:
            logger.warning("Tool execution failed (%s)", type(exc).__name__)
            self._write_log(definition.name, definition.level, args, "failed", started_at)
            return self._result(False, "failed", error="Tool execution failed.")

    def _create_approval(
        self, definition: ToolDefinition, args: dict[str, Any], actor: str
    ) -> int:
        with SessionLocal() as session:
            approval = PendingApproval(
                tool_name=definition.name,
                args_json=args,
                requested_by=actor,
                status="pending",
                expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
            )
            session.add(approval)
            session.commit()
            return approval.id

    @staticmethod
    def _result(
        ok: bool,
        status: str,
        data: Any = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        return {"ok": ok, "status": status, "data": data, "error": error}

    @staticmethod
    def _write_log(
        name: str,
        level: int,
        args: dict[str, Any],
        status: str,
        started_at: float,
    ) -> None:
        try:
            with SessionLocal() as session:
                session.add(
                    ToolLog(
                        tool=name,
                        level=level,
                        args_json=_redact(args),
                        status=status,
                        duration_ms=max(0, int((time.monotonic() - started_at) * 1000)),
                    )
                )
                session.commit()
            logger.info(
                "tool execution: name=%s level=%d status=%s duration_ms=%d",
                name,
                level,
                status,
                max(0, int((time.monotonic() - started_at) * 1000)),
            )
        except SQLAlchemyError as exc:
            logger.warning("Unable to save tool log (%s)", type(exc).__name__)


def expire_pending_approvals(now: datetime | None = None) -> int:
    current_time = now or datetime.now(timezone.utc)
    with SessionLocal() as session:
        expired = session.execute(
            update(PendingApproval)
            .where(
                PendingApproval.status == "pending",
                PendingApproval.expires_at.is_not(None),
                PendingApproval.expires_at <= current_time,
            )
            .values(status="expired")
        )
        session.commit()
        return int(expired.rowcount or 0)


def create_default_registry() -> ToolRegistry:
    from app.tools.builtin import BUILTIN_TOOLS

    return ToolRegistry(cast(Sequence[ToolFunction], BUILTIN_TOOLS))
