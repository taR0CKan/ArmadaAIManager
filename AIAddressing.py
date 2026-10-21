"""Compatibility facade for AI-related features used by routers and main.py."""

from ai.agent import task_agent
from ai.ask import ask_openrouter, ask_openrouter_limited, remember_message
from ai.batching import (
    enqueue_incoming_message,
    process_incoming_batch,
    start_message_workers,
    stop_message_workers,
)
from ai.config import OPENROUTER_API_URL
from ai.schemas import IncomingMessage, TaskAgentDeps
from ai.task_repository import get_chat_tasks


__all__ = [
    "IncomingMessage",
    "OPENROUTER_API_URL",
    "TaskAgentDeps",
    "ask_openrouter",
    "ask_openrouter_limited",
    "enqueue_incoming_message",
    "get_chat_tasks",
    "process_incoming_batch",
    "remember_message",
    "start_message_workers",
    "stop_message_workers",
    "task_agent",
]
