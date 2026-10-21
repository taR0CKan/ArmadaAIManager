from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


TaskStatus = Literal["активна", "завершена"]


@dataclass
class TaskAgentDeps:
    chat_id: int
    session_factory: async_sessionmaker[AsyncSession]
    reference_times: dict[int, datetime]


@dataclass(frozen=True)
class IncomingMessage:
    message_id: int
    speaker: str
    text: str
    sent_at: datetime
    attempts: int = 1
