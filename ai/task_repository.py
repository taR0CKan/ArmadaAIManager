import asyncio
import hashlib
import json
from datetime import timezone

from sqlalchemy import or_, select

from Database.database import SessionFactory
from Database.models import Task, TaskOperation


db_write_lock = asyncio.Lock()


def task_operation_key(chat_id: int, source_message_id: int, operation_type: str, payload: dict) -> str:
    canonical_payload = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    value = f"{chat_id}:{source_message_id}:{operation_type}:{canonical_payload}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def append_miscellaneous(existing: str | None, additional: str) -> str:
    additional = additional.strip()
    if not additional:
        return existing or ""
    if not existing:
        return additional
    if additional.casefold() in existing.casefold():
        return existing
    return f"{existing.rstrip()}\n{additional}"


def task_data(task: Task) -> dict[str, str | int | None]:
    deadline = task.deadline
    if deadline is not None and deadline.tzinfo is None:
        # SQLite drops tzinfo for DateTime(timezone=True); stored naive values are UTC.
        deadline = deadline.replace(tzinfo=timezone.utc)
    return {
        "id": task.id,
        "chat_id": task.chat_id,
        "object_name": task.object_name,
        "task": task.task,
        "executor": task.executor,
        "status": task.status,
        "deadline": deadline.isoformat() if deadline else None,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
        "miscellaneous": task.miscellaneous,
    }


async def find_task_records(
    chat_id: int,
    search_text: str | None = None,
    status: str | None = None,
) -> list[dict[str, str | int | None]]:
    async with SessionFactory() as session:
        statement = select(Task).where(Task.chat_id == chat_id)
        if search_text and search_text.strip():
            pattern = f"%{search_text.strip()}%"
            statement = statement.where(
                or_(Task.object_name.ilike(pattern), Task.task.ilike(pattern), Task.executor.ilike(pattern))
            )
        if status:
            statement = statement.where(Task.status == status)
        statement = statement.order_by(Task.updated_at.desc()).limit(25)
        tasks = (await session.scalars(statement)).all()
    return [{key: value for key, value in task_data(task).items() if key != "chat_id"} for task in tasks]


async def get_chat_tasks(chat_id: int) -> list[dict[str, str | int | None]]:
    async with SessionFactory() as session:
        statement = select(Task).where(Task.chat_id == chat_id).order_by(Task.updated_at.desc())
        tasks = (await session.scalars(statement)).all()
    result = []
    for task in tasks:
        data = task_data(task)
        data.pop("chat_id", None)
        result.append(data)
    return result


async def get_active_task_records(chat_id: int) -> list[Task]:
    async with SessionFactory() as session:
        statement = (
            select(Task)
            .where(Task.chat_id == chat_id, Task.status == "активна")
            .order_by(Task.updated_at.desc())
        )
        return list((await session.scalars(statement)).all())


async def create_task_record(
    chat_id: int,
    source_message_id: int,
    values: dict,
) -> dict[str, str | int | None]:
    idempotency_key = task_operation_key(
        chat_id,
        source_message_id,
        "create",
        {**values, "deadline": values["deadline"].isoformat() if values["deadline"] else None},
    )
    async with db_write_lock:
        async with SessionFactory() as session:
            previous_operation = await session.get(TaskOperation, idempotency_key)
            if previous_operation is not None:
                previous_task = await session.get(Task, previous_operation.task_id)
                if previous_task is not None:
                    return task_data(previous_task)

            new_task = Task(chat_id=chat_id, **values)
            session.add(new_task)
            await session.flush()
            session.add(
                TaskOperation(
                    idempotency_key=idempotency_key,
                    chat_id=chat_id,
                    source_message_id=source_message_id,
                    operation_type="create",
                    task_id=new_task.id,
                )
            )
            await session.commit()
            await session.refresh(new_task)
            return task_data(new_task)


async def update_task_record(
    chat_id: int,
    task_id: int,
    source_message_id: int,
    changes: dict,
    additional_miscellaneous: str | None,
    clear_fields: list[str],
) -> dict[str, str | int | None]:
    async with db_write_lock:
        async with SessionFactory() as session:
            existing_task = await session.scalar(
                select(Task).where(Task.id == task_id, Task.chat_id == chat_id)
            )
            if existing_task is None:
                return {"error": "Task not found in the current chat"}
            if existing_task.status not in ("активна", "завершена") and "status" not in changes:
                changes["status"] = "активна"

            operation_payload = {
                "task_id": task_id,
                "changes": changes,
                "additional_miscellaneous": additional_miscellaneous,
                "clear_fields": sorted(clear_fields),
            }
            key = task_operation_key(chat_id, source_message_id, "update", operation_payload)
            if await session.get(TaskOperation, key) is not None:
                return task_data(existing_task)

            if additional_miscellaneous:
                changes["miscellaneous"] = append_miscellaneous(
                    changes.get("miscellaneous", existing_task.miscellaneous),
                    additional_miscellaneous,
                )
            for field, value in changes.items():
                setattr(existing_task, field, value)
            session.add(
                TaskOperation(
                    idempotency_key=key,
                    chat_id=chat_id,
                    source_message_id=source_message_id,
                    operation_type="update",
                    task_id=task_id,
                )
            )
            await session.commit()
            await session.refresh(existing_task)
            return task_data(existing_task)
