import asyncio
import json
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError

from Database.database import SessionFactory
from Database.models import IncomingMessageRecord
from .agent import task_agent
from .ask import remember_message
from .config import (
    AI_WORKER_COUNT,
    CHAT_TIMEZONE_NAME,
    CHAT_TIMEZONES,
    MODEL_SEMAPHORE,
)
from .schemas import IncomingMessage, TaskAgentDeps
from .task_repository import db_write_lock, get_active_task_records, task_data


BATCH_SIZE = 5
MAX_QUEUED_BATCHES = 100
MAX_BATCH_ATTEMPTS = 3
QUEUE_SCAN_INTERVAL_SECONDS = 2
logger = logging.getLogger(__name__)
_chat_processing_locks: dict[int, asyncio.Lock] = {}
_message_batches: asyncio.Queue[int | None] = asyncio.Queue(maxsize=MAX_QUEUED_BATCHES)
_scheduled_chat_ids: set[int] = set()
_queue_wakeup = asyncio.Event()
_worker_tasks: list[asyncio.Task] = []
_scheduler_task: asyncio.Task | None = None


async def enqueue_incoming_message(
    chat_id: int,
    message_id: int,
    speaker: str,
    text: str,
    sent_at: datetime,
    sender_id: int | None = None,
    reply_to_message_id: int | None = None,
) -> None:
    """Persist one message before scheduling any AI work for its chat."""
    if sent_at.tzinfo is None:
        sent_at = sent_at.replace(tzinfo=timezone.utc)
    inserted = False
    for attempt in range(MAX_BATCH_ATTEMPTS):
        try:
            async with db_write_lock:
                async with SessionFactory() as session:
                    existing_id = await session.scalar(
                        select(IncomingMessageRecord.id).where(
                            IncomingMessageRecord.chat_id == chat_id,
                            IncomingMessageRecord.telegram_message_id == message_id,
                        )
                    )
                    if existing_id is not None:
                        break
                    session.add(
                        IncomingMessageRecord(
                            chat_id=chat_id,
                            telegram_message_id=message_id,
                            reply_to_message_id=reply_to_message_id,
                            sender_id=sender_id,
                            sender_name=speaker,
                            text=text,
                            sent_at=sent_at,
                            status="pending",
                        )
                    )
                    await session.commit()
                    inserted = True
            break
        except IntegrityError:
            # The unique chat/message key makes duplicate Telegram deliveries harmless.
            break
        except OperationalError as error:
            if not _is_sqlite_lock_error(error) or attempt == MAX_BATCH_ATTEMPTS - 1:
                raise
            await asyncio.sleep(0.25 * (2**attempt))

    if inserted:
        remember_message(chat_id, speaker, text)
    _queue_wakeup.set()
    await _schedule_chat_if_ready(chat_id)


def _is_sqlite_lock_error(error: OperationalError) -> bool:
    message = str(error).casefold()
    return "database is locked" in message or "database is busy" in message


async def _chat_has_complete_batch(chat_id: int) -> bool:
    async with SessionFactory() as session:
        statement = (
            select(IncomingMessageRecord.id)
            .where(IncomingMessageRecord.chat_id == chat_id, IncomingMessageRecord.status == "pending")
            .order_by(IncomingMessageRecord.telegram_message_id)
            .limit(BATCH_SIZE)
        )
        return len((await session.scalars(statement)).all()) >= BATCH_SIZE


def _queue_chat_nowait(chat_id: int) -> None:
    if chat_id in _scheduled_chat_ids:
        return
    try:
        _message_batches.put_nowait(chat_id)
    except asyncio.QueueFull:
        return
    _scheduled_chat_ids.add(chat_id)


async def _schedule_chat_if_ready(chat_id: int) -> None:
    if chat_id in _scheduled_chat_ids or not await _chat_has_complete_batch(chat_id):
        return
    _queue_chat_nowait(chat_id)


async def _eligible_chat_ids() -> list[int]:
    async with SessionFactory() as session:
        statement = (
            select(IncomingMessageRecord.chat_id)
            .where(IncomingMessageRecord.status == "pending")
            .group_by(IncomingMessageRecord.chat_id)
            .having(func.count(IncomingMessageRecord.id) >= BATCH_SIZE)
            .order_by(func.min(IncomingMessageRecord.id))
        )
        return list((await session.scalars(statement)).all())


async def _schedule_all_ready_chats() -> list[int]:
    ready_chat_ids = await _eligible_chat_ids()
    for chat_id in ready_chat_ids:
        _queue_chat_nowait(chat_id)
    return ready_chat_ids


async def _message_scheduler() -> None:
    while True:
        try:
            await _schedule_all_ready_chats()
        except Exception:
            logger.exception("Failed to scan incoming_messages for complete batches")
        try:
            await asyncio.wait_for(_queue_wakeup.wait(), timeout=QUEUE_SCAN_INTERVAL_SECONDS)
        except TimeoutError:
            pass
        _queue_wakeup.clear()


async def start_message_workers() -> None:
    """Recover claimed inbox rows, then start the scheduler and fixed worker pool."""
    global _scheduler_task
    if _worker_tasks:
        return
    async with db_write_lock:
        async with SessionFactory() as session:
            await session.execute(
                update(IncomingMessageRecord)
                .where(IncomingMessageRecord.status == "processing")
                .values(
                    status="pending",
                    processing_started_at=None,
                    last_error="Возвращено в очередь после перезапуска процесса",
                )
            )
            await session.commit()
    _worker_tasks.extend(
        asyncio.create_task(_message_worker(), name=f"task-ai-worker-{index + 1}")
        for index in range(AI_WORKER_COUNT)
    )
    _scheduler_task = asyncio.create_task(_message_scheduler(), name="incoming-message-scheduler")
    _queue_wakeup.set()


async def stop_message_workers() -> None:
    """Drain queued complete batches and stop workers cleanly."""
    global _scheduler_task
    if not _worker_tasks:
        return
    while True:
        ready_chat_ids = await _schedule_all_ready_chats()
        await _message_batches.join()
        if not await _eligible_chat_ids():
            break
        if not ready_chat_ids:
            await asyncio.sleep(QUEUE_SCAN_INTERVAL_SECONDS)
    if _scheduler_task is not None:
        _scheduler_task.cancel()
        try:
            await _scheduler_task
        except asyncio.CancelledError:
            pass
    for _ in _worker_tasks:
        await _message_batches.put(None)
    await asyncio.gather(*_worker_tasks)
    _worker_tasks.clear()
    _scheduler_task = None


async def _message_worker() -> None:
    while True:
        chat_id = await _message_batches.get()
        try:
            if chat_id is None:
                return
            lock = _chat_processing_locks.setdefault(chat_id, asyncio.Lock())
            async with lock:
                batch = await _claim_next_batch(chat_id)
                if batch:
                    attempts = batch[0].attempts
                    while True:
                        try:
                            async with MODEL_SEMAPHORE:
                                await process_incoming_batch(chat_id, batch)
                            await _mark_batch_processed(chat_id, batch)
                            break
                        except Exception as error:
                            if attempts < MAX_BATCH_ATTEMPTS:
                                logger.warning(
                                    "Retrying incoming batch chat=%s messages=%s attempt=%s: %s",
                                    chat_id,
                                    [message.message_id for message in batch],
                                    attempts,
                                    error,
                                )
                                await asyncio.sleep(0.25 * (2 ** (attempts - 1)))
                                attempts += 1
                                continue
                            await _mark_batch_failed(chat_id, batch, str(error))
                            logger.exception(
                                "Incoming batch failed permanently chat=%s messages=%s",
                                chat_id,
                                [message.message_id for message in batch],
                            )
                            break
        except Exception:
            logger.exception("Failed to process queued Telegram chat %s", chat_id)
        finally:
            if chat_id is not None:
                _scheduled_chat_ids.discard(chat_id)
                try:
                    await _schedule_chat_if_ready(chat_id)
                except Exception:
                    logger.exception("Failed to reschedule pending messages for chat %s", chat_id)
            _message_batches.task_done()


async def _claim_next_batch(chat_id: int) -> tuple[IncomingMessage, ...] | None:
    async with db_write_lock:
        async with SessionFactory() as session:
            statement = (
                select(IncomingMessageRecord)
                .where(IncomingMessageRecord.chat_id == chat_id, IncomingMessageRecord.status == "pending")
                .order_by(IncomingMessageRecord.telegram_message_id)
                .limit(BATCH_SIZE)
            )
            rows = list((await session.scalars(statement)).all())
            if len(rows) < BATCH_SIZE:
                return None
            started_at = datetime.now(timezone.utc)
            if any(row.attempts >= MAX_BATCH_ATTEMPTS for row in rows):
                for row in rows:
                    row.status = "failed"
                    row.processing_started_at = None
                    row.last_error = "Исчерпан лимит попыток обработки"
                await session.commit()
                return None
            for row in rows:
                row.status = "processing"
                row.processing_started_at = started_at
                row.attempts += 1
                row.last_error = None
            await session.commit()
            return tuple(
                IncomingMessage(
                    message_id=row.telegram_message_id,
                    speaker=row.sender_name,
                    text=row.text,
                    sent_at=row.sent_at,
                    reply_to_message_id=row.reply_to_message_id,
                    attempts=row.attempts,
                )
                for row in rows
            )


async def _mark_batch_processed(chat_id: int, batch: tuple[IncomingMessage, ...]) -> None:
    async with db_write_lock:
        async with SessionFactory() as session:
            await session.execute(
                update(IncomingMessageRecord)
                .where(
                    IncomingMessageRecord.chat_id == chat_id,
                    IncomingMessageRecord.telegram_message_id.in_([message.message_id for message in batch]),
                    IncomingMessageRecord.status == "processing",
                )
                .values(
                    status="processed",
                    processing_started_at=None,
                    processed_at=datetime.now(timezone.utc),
                    last_error=None,
                )
            )
            await session.commit()


async def _mark_batch_failed(chat_id: int, batch: tuple[IncomingMessage, ...], error: str) -> None:
    async with db_write_lock:
        async with SessionFactory() as session:
            await session.execute(
                update(IncomingMessageRecord)
                .where(
                    IncomingMessageRecord.chat_id == chat_id,
                    IncomingMessageRecord.telegram_message_id.in_([message.message_id for message in batch]),
                    IncomingMessageRecord.status == "processing",
                )
                .values(
                    status="failed",
                    processing_started_at=None,
                    last_error=error[:2000],
                )
            )
            await session.commit()


async def process_incoming_batch(chat_id: int, batch: tuple[IncomingMessage, ...]) -> None:
    """Extract or update tasks from one batch of messages without replying in Telegram."""
    if not batch:
        return
    first_message_id = min(message.message_id for message in batch)
    async with SessionFactory() as session:
        previous_query = (
            select(IncomingMessageRecord)
            .where(
                IncomingMessageRecord.chat_id == chat_id,
                IncomingMessageRecord.telegram_message_id < first_message_id,
            )
            .order_by(IncomingMessageRecord.telegram_message_id.desc())
            .limit(30)
        )
        previous_messages = list((await session.scalars(previous_query)).all())
        reply_ids = {
            message.reply_to_message_id
            for message in batch
            if message.reply_to_message_id is not None
        }
        if reply_ids:
            reply_query = select(IncomingMessageRecord).where(
                IncomingMessageRecord.chat_id == chat_id,
                IncomingMessageRecord.telegram_message_id.in_(reply_ids),
            )
            reply_messages = list((await session.scalars(reply_query)).all())
        else:
            reply_messages = []
    previous_messages.reverse()
    previous_by_id = {item.telegram_message_id: item for item in (*previous_messages, *reply_messages)}
    context_text = "\n".join(
        f"{item.sender_name}: {item.text}" for item in previous_messages
    )
    active_tasks = await get_active_task_records(chat_id)
    task_candidates = []
    for task in active_tasks:
        data = task_data(task)
        data.pop("chat_id", None)
        task_candidates.append(data)

    timezone_name = CHAT_TIMEZONES.get(str(chat_id), CHAT_TIMEZONE_NAME)
    chat_timezone = ZoneInfo(timezone_name)
    reference_times: dict[int, datetime] = {}
    message_lines = []
    for message in batch:
        sent_at = message.sent_at
        if sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=timezone.utc)
        reference_time = sent_at.astimezone(chat_timezone)
        reference_times[message.message_id] = reference_time
        message_lines.append(
            f"message_id={message.message_id}; sent_at={reference_time.isoformat()}; "
            f"speaker={message.speaker}; "
            f"reply_to={_reply_context(message.reply_to_message_id, previous_by_id)}; text={message.text}"
        )

    prompt = (
        f"Часовой пояс чата: {timezone_name}\n"
        f"Недавний контекст до пакета сообщений:\n{context_text or '(нет)'}\n\n"
        "Активные задачи из БД этого чата (кандидаты для смыслового сопоставления):\n"
        f"{json.dumps(task_candidates, ensure_ascii=False)}\n\n"
        "Новые сообщения пакета. Каждое сообщение является отдельным событием; при вызове инструмента "
        "укажи message_id того события, к которому относится действие:\n"
        + "\n".join(message_lines)
    )
    await task_agent.run(
        prompt,
        deps=TaskAgentDeps(
            chat_id=chat_id,
            session_factory=SessionFactory,
            reference_times=reference_times,
        ),
    )


def _reply_context(reply_to_message_id: int | None, messages_by_id: dict[int, IncomingMessageRecord]) -> str:
    if reply_to_message_id is None:
        return "(не является ответом)"
    original = messages_by_id.get(reply_to_message_id)
    if original is None:
        return f"message_id={reply_to_message_id}; исходное сообщение недоступно"
    return (
        f"message_id={reply_to_message_id}; speaker={original.sender_name}; "
        f'text={json.dumps(original.text, ensure_ascii=False)}'
    )


