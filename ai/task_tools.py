from datetime import datetime
from typing import Literal

from pydantic_ai import RunContext

from .agent import task_agent
from .schemas import TaskAgentDeps, TaskStatus
from .task_repository import create_task_record, find_task_records, update_task_record


def _valid_source_message(ctx: RunContext[TaskAgentDeps], source_message_id: int) -> bool:
    return source_message_id in ctx.deps.reference_times


@task_agent.tool
async def find_tasks(
    ctx: RunContext[TaskAgentDeps],
    search_text: str | None = None,
    status: TaskStatus | None = None,
) -> list[dict[str, str | int | None]]:
    """Ищет задачи только в текущем чате, при необходимости фильтруя по тексту и статусу."""
    return await find_task_records(ctx.deps.chat_id, search_text, status)


@task_agent.tool
async def create_task(
    ctx: RunContext[TaskAgentDeps],
    object_name: str,
    task: str,
    source_message_id: int,
    executor: str | None = None,
    status: TaskStatus = "активна",
    deadline: datetime | None = None,
    miscellaneous: str | None = None,
) -> dict[str, str | int | None]:
    """Создаёт задачу в текущем чате и предотвращает повторную запись операции."""
    if not _valid_source_message(ctx, source_message_id):
        return {"error": "source_message_id must identify a message in the current batch"}
    if not object_name.strip() or not task.strip():
        return {"error": "object_name and task must not be empty"}
    if status not in ("активна", "завершена"):
        return {"error": "status must be 'активна' or 'завершена'"}

    values = {
        "object_name": object_name.strip(),
        "task": task.strip(),
        "executor": executor.strip() if executor else None,
        "status": status,
        "deadline": deadline,
        "miscellaneous": miscellaneous.strip() if miscellaneous else None,
    }
    return await create_task_record(ctx.deps.chat_id, source_message_id, values)


@task_agent.tool
async def update_task(
    ctx: RunContext[TaskAgentDeps],
    task_id: int,
    source_message_id: int,
    object_name: str | None = None,
    task: str | None = None,
    executor: str | None = None,
    status: TaskStatus | None = None,
    deadline: datetime | None = None,
    miscellaneous: str | None = None,
    additional_miscellaneous: str | None = None,
    clear_fields: list[Literal["executor", "deadline", "miscellaneous"]] | None = None,
) -> dict[str, str | int | None]:
    """Обновляет задачу по ID, только если она принадлежит текущему чату."""
    if not _valid_source_message(ctx, source_message_id):
        return {"error": "source_message_id must identify a message in the current batch"}
    if status is not None and status not in ("активна", "завершена"):
        return {"error": "status must be 'активна' or 'завершена'"}

    changes = {
        "object_name": object_name.strip() if object_name else None,
        "task": task.strip() if task else None,
        "executor": executor.strip() if executor else None,
        "status": status.strip() if status else None,
        "miscellaneous": miscellaneous.strip() if miscellaneous else None,
    }
    changes = {field: value for field, value in changes.items() if value is not None}
    if deadline is not None:
        changes["deadline"] = deadline
    for field in clear_fields or []:
        changes[field] = None

    if not changes and not additional_miscellaneous:
        return {"error": "No changes supplied"}
    if "object_name" in changes and not changes["object_name"]:
        return {"error": "object_name must not be empty"}
    if "task" in changes and not changes["task"]:
        return {"error": "task must not be empty"}

    return await update_task_record(
        chat_id=ctx.deps.chat_id,
        task_id=task_id,
        source_message_id=source_message_id,
        changes=changes,
        additional_miscellaneous=additional_miscellaneous,
        clear_fields=clear_fields or [],
    )
